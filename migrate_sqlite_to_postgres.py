#!/usr/bin/env python3
"""Migrate data from SQLite to PostgreSQL."""

import sqlite3
import os
from urllib.parse import urlparse

# PostgreSQL connection
DATABASE_URL = os.environ.get("DATABASE_URL", "")
SQLITE_PATH = os.path.join(os.path.dirname(__file__), "stocks.db")

if not DATABASE_URL:
    print("ERROR: DATABASE_URL environment variable not set")
    exit(1)

import psycopg2
import psycopg2.extras

# Connect to SQLite
sqlite_conn = sqlite3.connect(SQLITE_PATH)
sqlite_conn.row_factory = sqlite3.Row

# Connect to PostgreSQL
url = urlparse(DATABASE_URL)
sslmode = 'disable' if url.hostname in ('localhost', '127.0.0.1') else 'require'
pg_conn = psycopg2.connect(
    host=url.hostname,
    port=url.port or 5432,
    database=url.path[1:],
    user=url.username,
    password=url.password,
    sslmode=sslmode
)
pg_cursor = pg_conn.cursor()

def migrate_table(table_name, columns, id_column='id'):
    """Migrate a table from SQLite to PostgreSQL."""
    print(f"\nMigrating {table_name}...")

    # Get data from SQLite
    sqlite_cursor = sqlite_conn.execute(f"SELECT * FROM {table_name}")
    rows = sqlite_cursor.fetchall()

    if not rows:
        print(f"  No data in {table_name}")
        return 0

    # Get column names from the first row
    col_names = [desc[0] for desc in sqlite_cursor.description]

    # Build insert query with ON CONFLICT for upsert
    placeholders = ', '.join(['%s'] * len(col_names))
    col_list = ', '.join(col_names)

    # Use ON CONFLICT DO UPDATE for tables with id
    update_cols = [c for c in col_names if c != id_column]
    if update_cols:
        update_clause = ', '.join([f"{c} = EXCLUDED.{c}" for c in update_cols])
        query = f"""
            INSERT INTO {table_name} ({col_list})
            VALUES ({placeholders})
            ON CONFLICT ({id_column}) DO UPDATE SET {update_clause}
        """
    else:
        query = f"""
            INSERT INTO {table_name} ({col_list})
            VALUES ({placeholders})
            ON CONFLICT ({id_column}) DO NOTHING
        """

    # Insert each row
    count = 0
    for row in rows:
        try:
            values = tuple(row)
            pg_cursor.execute(query, values)
            count += 1
        except Exception as e:
            print(f"  Error inserting row: {e}")
            print(f"  Row: {dict(row)}")

    print(f"  Migrated {count} rows")
    return count

def reset_sequence(table_name, id_column='id'):
    """Reset PostgreSQL sequence to max id + 1."""
    try:
        pg_cursor.execute(f"""
            SELECT setval(pg_get_serial_sequence('{table_name}', '{id_column}'),
                   COALESCE((SELECT MAX({id_column}) FROM {table_name}), 0) + 1, false)
        """)
    except Exception as e:
        print(f"  Could not reset sequence for {table_name}: {e}")

# Tables to migrate (in order to respect foreign keys)
tables = [
    ('users', 'id'),
    ('portfolio_categories', 'id'),
    ('portfolio', 'id'),
    ('real_estate', 'id'),
    ('liabilities', 'id'),
    ('income_sources', 'id'),
    ('journal_entries', 'id'),
    ('expenses', 'id'),
    ('analysis_history', 'id'),
    ('stock_dividends', 'symbol'),
]

print("=" * 50)
print("SQLite to PostgreSQL Migration")
print("=" * 50)
print(f"Source: {SQLITE_PATH}")
print(f"Target: {DATABASE_URL}")

total = 0
for table_name, id_col in tables:
    try:
        count = migrate_table(table_name, None, id_col)
        total += count
        reset_sequence(table_name, id_col)
    except Exception as e:
        print(f"  Error migrating {table_name}: {e}")

# Commit all changes
pg_conn.commit()

print("\n" + "=" * 50)
print(f"Migration complete! Total rows migrated: {total}")
print("=" * 50)

# Close connections
sqlite_conn.close()
pg_conn.close()
