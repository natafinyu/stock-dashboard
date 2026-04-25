import os
import sqlite3
import threading
import time
import json
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from urllib.parse import urlparse, urlencode
from typing import Optional

import requests
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request, UploadFile, File, Depends, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import bcrypt
from authlib.integrations.starlette_client import OAuth
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail, Email, To, Content

# Load environment variables from .env file
load_dotenv()

app = FastAPI(title="Stock Dashboard")
templates = Jinja2Templates(directory="templates")

# Serve static files (CSS, JS, etc.)
app.mount("/static", StaticFiles(directory="templates"), name="static")

# Favicon route
@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse("templates/favicon.ico", media_type="image/x-icon")

# Configuration
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
ANALYST_AGENT_URL = os.environ.get("ANALYST_AGENT_URL", "http://localhost:8001")
OPPORTUNITY_ANALYZER_URL = os.environ.get("OPPORTUNITY_ANALYZER_URL", "http://localhost:8002")
DB_PATH = os.path.join(os.path.dirname(__file__), "stocks.db")

# Auth Configuration
SECRET_KEY = os.environ.get("SECRET_KEY", secrets.token_hex(32))
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
FACEBOOK_APP_ID = os.environ.get("FACEBOOK_APP_ID", "")
FACEBOOK_APP_SECRET = os.environ.get("FACEBOOK_APP_SECRET", "")
SENDGRID_API_KEY = os.environ.get("SENDGRID_API_KEY", "")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000")

# Session settings
SESSION_COOKIE_NAME = "session_token"
SHADOW_COOKIE_NAME = "shadow_user_id"
SESSION_EXPIRY_DAYS = 30

# Determine database type
USE_POSTGRES = bool(DATABASE_URL)

# Password hashing uses bcrypt directly

# MAG7 + TSMC symbols
STOCKS = {
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "GOOGL": "Alphabet (Google)",
    "AMZN": "Amazon",
    "META": "Meta",
    "NVDA": "Nvidia",
    "TSLA": "Tesla",
    "TSM": "TSMC",
}

DEMO_USER_EMAIL = "demo@wealthos.money"
DEMO_USER_NAME = "David Cohen"
DEMO_USERNAME = "david-cohen-demo"
DEMO_ENTRY_PATH = "/demo/david-cohen"
EMPLOYEE_EQUITY_OWNER_EMAIL = "matan@rapydo.io"

DEMO_CATEGORIES = [
    {"name": "Core Indexes", "color": "#4ADE80", "sort_order": 1},
    {"name": "US Large Cap", "color": "#60A5FA", "sort_order": 2},
    {"name": "Dividend & Income", "color": "#F59E0B", "sort_order": 3},
    {"name": "Satellite", "color": "#A78BFA", "sort_order": 4},
]

DEMO_HOLDINGS = [
    {"symbol": "VTI", "name": "Vanguard Total Stock Market ETF", "exchange": "US", "category": "Core Indexes", "quantity": 900, "purchase_price": 236.0, "assumed_current_price": 290.0, "purchase_date": "2020-03-18", "custom_dividend_yield": 1.35},
    {"symbol": "VXUS", "name": "Vanguard Total International Stock ETF", "exchange": "US", "category": "Core Indexes", "quantity": 2800, "purchase_price": 52.0, "assumed_current_price": 63.0, "purchase_date": "2020-03-18", "custom_dividend_yield": 2.85},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "exchange": "US", "category": "Core Indexes", "quantity": 260, "purchase_price": 388.0, "assumed_current_price": 500.0, "purchase_date": "2021-06-14", "custom_dividend_yield": 0.65},
    {"symbol": "IWM", "name": "iShares Russell 2000 ETF", "exchange": "US", "category": "Core Indexes", "quantity": 420, "purchase_price": 182.0, "assumed_current_price": 220.0, "purchase_date": "2022-09-22", "custom_dividend_yield": 1.45},
    {"symbol": "AAPL", "name": "Apple", "exchange": "US", "category": "US Large Cap", "quantity": 600, "purchase_price": 168.0, "assumed_current_price": 230.0, "purchase_date": "2021-11-08", "custom_dividend_yield": 0.52},
    {"symbol": "MSFT", "name": "Microsoft", "exchange": "US", "category": "US Large Cap", "quantity": 260, "purchase_price": 305.0, "assumed_current_price": 420.0, "purchase_date": "2022-01-24", "custom_dividend_yield": 0.72},
    {"symbol": "GOOGL", "name": "Alphabet", "exchange": "US", "category": "US Large Cap", "quantity": 700, "purchase_price": 122.0, "assumed_current_price": 175.0, "purchase_date": "2023-03-10", "custom_dividend_yield": 0.35},
    {"symbol": "AMZN", "name": "Amazon", "exchange": "US", "category": "US Large Cap", "quantity": 540, "purchase_price": 128.0, "assumed_current_price": 210.0, "purchase_date": "2023-04-04", "custom_dividend_yield": 0.0},
    {"symbol": "META", "name": "Meta", "exchange": "US", "category": "US Large Cap", "quantity": 110, "purchase_price": 340.0, "assumed_current_price": 650.0, "purchase_date": "2023-02-02", "custom_dividend_yield": 0.42},
    {"symbol": "NVDA", "name": "NVIDIA", "exchange": "US", "category": "US Large Cap", "quantity": 700, "purchase_price": 71.0, "assumed_current_price": 140.0, "purchase_date": "2023-05-18", "custom_dividend_yield": 0.05},
    {"symbol": "SCHD", "name": "Schwab US Dividend Equity ETF", "exchange": "US", "category": "Dividend & Income", "quantity": 3200, "purchase_price": 24.0, "assumed_current_price": 28.0, "purchase_date": "2021-02-09", "custom_dividend_yield": 3.65},
    {"symbol": "VNQ", "name": "Vanguard Real Estate ETF", "exchange": "US", "category": "Dividend & Income", "quantity": 1200, "purchase_price": 78.0, "assumed_current_price": 92.0, "purchase_date": "2022-10-17", "custom_dividend_yield": 3.85},
    {"symbol": "JPM", "name": "JPMorgan Chase", "exchange": "US", "category": "Dividend & Income", "quantity": 420, "purchase_price": 152.0, "assumed_current_price": 240.0, "purchase_date": "2022-07-15", "custom_dividend_yield": 2.15},
    {"symbol": "BRK-B", "name": "Berkshire Hathaway B", "exchange": "US", "category": "Satellite", "quantity": 180, "purchase_price": 332.0, "assumed_current_price": 470.0, "purchase_date": "2021-09-20", "custom_dividend_yield": 0.0},
    {"symbol": "COST", "name": "Costco", "exchange": "US", "category": "Satellite", "quantity": 90, "purchase_price": 620.0, "assumed_current_price": 950.0, "purchase_date": "2022-12-12", "custom_dividend_yield": 0.58},
]

DEMO_REAL_ESTATE = [
    {"key": "primary_home", "name": "Herzliya Family Home", "address": "Herzliya Pituach, Israel", "property_type": "House", "purchase_price": 1050000, "current_value": 1450000, "purchase_date": "2018-06-15", "notes": "Primary residence renovated in 2023."},
    {"key": "tel_aviv_condo", "name": "Tel Aviv Rental Condo", "address": "Old North, Tel Aviv, Israel", "property_type": "Condo", "purchase_price": 720000, "current_value": 980000, "purchase_date": "2019-09-01", "notes": "Long-term rental producing stable cash flow."},
    {"key": "austin_duplex", "name": "Austin Duplex", "address": "Austin, TX", "property_type": "Investment Property", "purchase_price": 510000, "current_value": 690000, "purchase_date": "2021-05-20", "notes": "US dollar rental exposure and short renovation cycle."},
]

DEMO_LIABILITIES = [
    {"name": "Primary Home Mortgage", "liability_type": "mortgage", "original_amount": 690000, "current_balance": 520000, "interest_rate": 3.2, "monthly_payment": 3200, "start_date": "2018-06-15", "end_date": "2048-06-15", "lender": "Bank Leumi", "notes": "30-year fixed mortgage", "linked_asset_key": "primary_home"},
    {"name": "Rental Condo Mortgage", "liability_type": "mortgage", "original_amount": 420000, "current_balance": 310000, "interest_rate": 3.8, "monthly_payment": 2200, "start_date": "2019-09-01", "end_date": "2044-09-01", "lender": "Mizrahi Tefahot", "notes": "Linked to Tel Aviv rental property", "linked_asset_key": "tel_aviv_condo"},
    {"name": "Tesla Model Y Loan", "liability_type": "car_loan", "original_amount": 62000, "current_balance": 24000, "interest_rate": 5.1, "monthly_payment": 540, "start_date": "2023-08-01", "end_date": "2028-08-01", "lender": "Capital Motors Finance", "notes": "Family car financing"},
    {"name": "Travel Rewards Card", "liability_type": "credit_card", "original_amount": 8000, "current_balance": 6200, "interest_rate": 17.9, "monthly_payment": 350, "start_date": "2025-11-01", "end_date": "2026-06-01", "lender": "American Express", "notes": "Short-term revolving balance"},
]

DEMO_INCOME_SOURCES = [
    {"name": "Executive Salary", "income_type": "salary", "amount": 22000, "frequency": "monthly", "start_date": "2021-01-01", "source_details": "VP Product compensation", "notes": "Base salary after recent promotion."},
    {"name": "Rental Income", "income_type": "rental", "amount": 4600, "frequency": "monthly", "start_date": "2019-10-01", "source_details": "Tel Aviv + Austin rentals", "notes": "Net rent before maintenance reserves."},
    {"name": "Annual Bonus", "income_type": "salary", "amount": 60000, "frequency": "annually", "start_date": "2021-12-31", "source_details": "Performance bonus", "notes": "Paid each December."},
    {"name": "Advisory Projects", "income_type": "freelance", "amount": 3000, "frequency": "monthly", "start_date": "2024-04-01", "source_details": "Early-stage fintech advisory", "notes": "Side consulting retained for 2-3 clients."},
]

DEMO_EXPENSES = [
    {"name": "Household & Schools", "expense_type": "fixed", "category": "childcare", "amount": 4800, "frequency": "monthly", "start_date": "2023-09-01", "notes": "Private school and after-school programs."},
    {"name": "Utilities", "expense_type": "fixed", "category": "utilities", "amount": 780, "frequency": "monthly", "start_date": "2018-06-15", "notes": "Electric, water, municipal fees."},
    {"name": "Insurance Bundle", "expense_type": "fixed", "category": "insurance", "amount": 920, "frequency": "monthly", "start_date": "2018-06-15", "notes": "Home, health, life, auto."},
    {"name": "Internet & Mobile", "expense_type": "fixed", "category": "internet_phone", "amount": 240, "frequency": "monthly", "start_date": "2018-06-15", "notes": "Family mobile plan plus fiber internet."},
    {"name": "Groceries", "expense_type": "variable", "category": "groceries", "amount": 1450, "frequency": "monthly", "start_date": "2018-06-15", "notes": "Family grocery budget."},
    {"name": "Dining & Entertainment", "expense_type": "variable", "category": "dining", "amount": 950, "frequency": "monthly", "start_date": "2018-06-15", "notes": "Restaurants and weekend outings."},
    {"name": "Travel Fund", "expense_type": "variable", "category": "travel", "amount": 1200, "frequency": "monthly", "start_date": "2024-01-01", "notes": "Set aside for quarterly family trips."},
]


# Finnhub API Rate Limit Tracker
class FinnhubRateLimitTracker:
    """Track Finnhub API calls to monitor rate limit usage."""

    def __init__(self, limit_per_minute: int = 60):
        self.limit_per_minute = limit_per_minute
        self.calls = []  # List of timestamps
        self.total_calls = 0
        self.successful_calls = 0
        self.failed_calls = 0
        self.lock = threading.Lock()

    def record_call(self, success: bool = True):
        """Record an API call."""
        with self.lock:
            now = time.time()
            self.calls.append(now)
            self.total_calls += 1
            if success:
                self.successful_calls += 1
            else:
                self.failed_calls += 1
            # Clean up old calls (older than 1 minute)
            self.calls = [t for t in self.calls if now - t < 60]

    def get_status(self):
        """Get current rate limit status."""
        with self.lock:
            now = time.time()
            # Clean up old calls
            self.calls = [t for t in self.calls if now - t < 60]
            calls_last_minute = len(self.calls)

            # Calculate when the oldest call will expire
            if self.calls:
                oldest_call = min(self.calls)
                seconds_until_reset = max(0, 60 - (now - oldest_call))
            else:
                seconds_until_reset = 0

            return {
                "calls_last_minute": calls_last_minute,
                "limit_per_minute": self.limit_per_minute,
                "remaining": max(0, self.limit_per_minute - calls_last_minute),
                "usage_pct": round(calls_last_minute / self.limit_per_minute * 100, 1),
                "seconds_until_reset": round(seconds_until_reset, 1),
                "total_calls": self.total_calls,
                "successful_calls": self.successful_calls,
                "failed_calls": self.failed_calls,
                "success_rate": round(self.successful_calls / self.total_calls * 100, 1) if self.total_calls > 0 else 100
            }

finnhub_tracker = FinnhubRateLimitTracker(limit_per_minute=60)


# Database Query Logger
class QueryLogger:
    """Track database queries with timing and source information."""

    def __init__(self, max_queries: int = 100):
        self.max_queries = max_queries
        self.queries = []
        self.lock = threading.Lock()

    def log(self, sql: str, params: tuple = None, duration_ms: float = 0, source: str = "unknown"):
        """Log a query execution."""
        with self.lock:
            # Truncate SQL if too long
            sql_display = sql.strip()[:500] + ('...' if len(sql.strip()) > 500 else '')

            self.queries.append({
                "timestamp": datetime.now().isoformat(),
                "sql": sql_display,
                "params": str(params)[:200] if params else None,
                "duration_ms": round(duration_ms, 2),
                "source": source
            })

            # Keep only last N queries
            if len(self.queries) > self.max_queries:
                self.queries = self.queries[-self.max_queries:]

    def get_logs(self, limit: int = 100):
        """Get recent query logs."""
        with self.lock:
            return list(reversed(self.queries[-limit:]))

    def get_stats(self):
        """Get query statistics."""
        with self.lock:
            if not self.queries:
                return {"total": 0, "avg_duration_ms": 0, "max_duration_ms": 0, "by_source": {}}

            durations = [q["duration_ms"] for q in self.queries]
            by_source = {}
            for q in self.queries:
                src = q["source"]
                if src not in by_source:
                    by_source[src] = {"count": 0, "total_ms": 0}
                by_source[src]["count"] += 1
                by_source[src]["total_ms"] += q["duration_ms"]

            return {
                "total": len(self.queries),
                "avg_duration_ms": round(sum(durations) / len(durations), 2),
                "max_duration_ms": round(max(durations), 2),
                "min_duration_ms": round(min(durations), 2),
                "by_source": {k: {"count": v["count"], "avg_ms": round(v["total_ms"] / v["count"], 2)}
                              for k, v in by_source.items()}
            }

    def clear(self):
        """Clear all logs."""
        with self.lock:
            self.queries = []


query_logger = QueryLogger(max_queries=100)


def get_caller_source():
    """Get the calling function/endpoint name for query logging."""
    import traceback
    stack = traceback.extract_stack()
    # Walk up the stack to find the first non-database function
    for frame in reversed(stack[:-3]):  # Skip the last 3 frames (this function, execute, get_db)
        filename = frame.filename.split('/')[-1]
        if 'main.py' in filename:
            func_name = frame.name
            # Skip internal functions
            if func_name not in ('get_db', 'execute', 'log', 'get_caller_source', '__enter__', '__exit__'):
                return f"{func_name}:{frame.lineno}"
    return "unknown"


class DictRow:
    """Wrapper to make psycopg2 rows behave like sqlite3.Row"""
    def __init__(self, cursor, row):
        self._data = dict(zip([col[0] for col in cursor.description], row))

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self._data.values())[key]
        return self._data[key]

    def keys(self):
        return self._data.keys()


def dict_row_factory(cursor):
    """Factory for psycopg2 to return dict-like rows"""
    def make_row(row):
        return DictRow(cursor, row)
    return make_row


@contextmanager
def get_db():
    """Context manager for database connections. Supports SQLite and PostgreSQL."""
    if USE_POSTGRES:
        import psycopg2
        import psycopg2.extras

        # Parse DATABASE_URL
        url = urlparse(DATABASE_URL)
        # Check if sslmode is in query string, otherwise use defaults
        query_params = dict(param.split('=') for param in url.query.split('&') if '=' in param)
        # Use SSL for cloud databases, skip for localhost/docker
        sslmode = query_params.get('sslmode', 'disable' if url.hostname in ('localhost', '127.0.0.1', 'db') else 'require')
        conn = psycopg2.connect(
            host=url.hostname,
            port=url.port or 5432,
            database=url.path[1:],
            user=url.username,
            password=url.password,
            sslmode=sslmode
        )
        conn.autocommit = False
        try:
            # Create a cursor that returns dict-like rows
            cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            # Wrap connection to provide execute method that uses cursor
            class PgConnection:
                def __init__(self, conn, cursor):
                    self._conn = conn
                    self._cursor = cursor

                def execute(self, sql, params=None):
                    # Convert SQLite placeholders (?) to PostgreSQL (%s)
                    sql_converted = sql.replace('?', '%s')
                    # Log query with timing
                    source = get_caller_source()
                    start_time = time.time()
                    try:
                        self._cursor.execute(sql_converted, params)
                        return self._cursor
                    finally:
                        duration_ms = (time.time() - start_time) * 1000
                        query_logger.log(sql.strip(), params, duration_ms, source)

                def commit(self):
                    self._conn.commit()

                def rollback(self):
                    self._conn.rollback()

                @property
                def cursor(self):
                    return self._cursor

            yield PgConnection(conn, cursor)
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row

        # Wrap SQLite connection to add query logging
        class SqliteConnectionWrapper:
            def __init__(self, conn):
                self._conn = conn

            def execute(self, sql, params=None):
                source = get_caller_source()
                start_time = time.time()
                try:
                    if params:
                        result = self._conn.execute(sql, params)
                    else:
                        result = self._conn.execute(sql)
                    return result
                finally:
                    duration_ms = (time.time() - start_time) * 1000
                    query_logger.log(sql.strip(), params, duration_ms, source)

            def commit(self):
                self._conn.commit()

            def rollback(self):
                self._conn.rollback()

            def __getattr__(self, name):
                return getattr(self._conn, name)

        try:
            yield SqliteConnectionWrapper(conn)
        finally:
            conn.close()


def table_exists(conn, table_name):
    """Check if a table exists in the database."""
    if USE_POSTGRES:
        result = conn.execute(
            "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = %s)",
            (table_name,)
        ).fetchone()
        return result['exists'] if result else False
    else:
        result = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,)
        ).fetchone()
        return result is not None


def column_exists(conn, table_name, column_name):
    """Check if a column exists in a table."""
    if USE_POSTGRES:
        result = conn.execute(
            "SELECT EXISTS (SELECT FROM information_schema.columns WHERE table_name = %s AND column_name = %s)",
            (table_name, column_name)
        ).fetchone()
        return result['exists'] if result else False
    else:
        columns = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        column_names = [col[1] for col in columns]
        return column_name in column_names


def migrate_db():
    """Run database migrations for schema changes."""
    with get_db() as conn:
        # Check portfolio_categories table
        if table_exists(conn, 'portfolio_categories'):
            if not column_exists(conn, 'portfolio_categories', 'user_id'):
                print("Migrating portfolio_categories: adding user_id column...")
                conn.execute("ALTER TABLE portfolio_categories ADD COLUMN user_id INTEGER DEFAULT 1")
                conn.commit()

        # Check portfolio table
        if table_exists(conn, 'portfolio'):
            if not column_exists(conn, 'portfolio', 'user_id'):
                print("Migrating portfolio: adding user_id column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN user_id INTEGER DEFAULT 1")
                conn.commit()

            if not column_exists(conn, 'portfolio', 'category_id'):
                print("Migrating portfolio: adding category_id column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN category_id INTEGER")
                conn.commit()

            if not column_exists(conn, 'portfolio', 'custom_dividend_yield'):
                print("Migrating portfolio: adding custom_dividend_yield column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN custom_dividend_yield REAL")
                conn.commit()

        # Check portfolio_snapshots table
        if table_exists(conn, 'portfolio_snapshots'):
            if not column_exists(conn, 'portfolio_snapshots', 'stocks_value'):
                print("Migrating portfolio_snapshots: adding stocks_value column...")
                conn.execute("ALTER TABLE portfolio_snapshots ADD COLUMN stocks_value REAL DEFAULT 0")
                conn.commit()

            if not column_exists(conn, 'portfolio_snapshots', 'real_estate_value'):
                print("Migrating portfolio_snapshots: adding real_estate_value column...")
                conn.execute("ALTER TABLE portfolio_snapshots ADD COLUMN real_estate_value REAL DEFAULT 0")
                conn.commit()

        # Add tax_exempt column to portfolio (default FALSE = taxable)
        if table_exists(conn, 'portfolio'):
            if not column_exists(conn, 'portfolio', 'tax_exempt'):
                print("Migrating portfolio: adding tax_exempt column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN tax_exempt INTEGER DEFAULT 0")
                conn.commit()
            if not column_exists(conn, 'portfolio', 'pe_ratio'):
                print("Migrating portfolio: adding pe_ratio column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN pe_ratio REAL")
                conn.commit()
            if not column_exists(conn, 'portfolio', 'ps_ratio'):
                print("Migrating portfolio: adding ps_ratio column...")
                conn.execute("ALTER TABLE portfolio ADD COLUMN ps_ratio REAL")
                conn.commit()

        # Add tax_exempt column to real_estate (default FALSE = taxable)
        if table_exists(conn, 'real_estate'):
            if not column_exists(conn, 'real_estate', 'tax_exempt'):
                print("Migrating real_estate: adding tax_exempt column...")
                conn.execute("ALTER TABLE real_estate ADD COLUMN tax_exempt INTEGER DEFAULT 0")
                conn.commit()

        # ========== AUTH MIGRATIONS ==========
        # Add auth columns to users table
        if table_exists(conn, 'users'):
            auth_columns = [
                ('password_hash', 'TEXT'),
                ('role', "TEXT DEFAULT 'user'"),
                ('email_verified', 'INTEGER DEFAULT 0'),
                ('google_id', 'TEXT'),
                ('avatar_url', 'TEXT'),
                ('verification_token', 'TEXT'),
                ('verification_expires', 'TIMESTAMP'),
                ('reset_token', 'TEXT'),
                ('reset_expires', 'TIMESTAMP'),
                ('last_login', 'TIMESTAMP'),
                ('is_active', 'INTEGER DEFAULT 1'),
                ('country', 'TEXT'),
                ('theme', "TEXT DEFAULT 'dark'"),
                ('onboarding_completed', 'INTEGER DEFAULT 0'),
                ('facebook_id', 'TEXT'),
            ]
            for col_name, col_type in auth_columns:
                if not column_exists(conn, 'users', col_name):
                    print(f"Migrating users: adding {col_name} column...")
                    conn.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}")
                    conn.commit()

            # Add unique index for facebook_id
            try:
                conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_facebook_id ON users(facebook_id)")
                conn.commit()
            except:
                pass

            # Set existing user (id=1) as admin
            conn.execute("UPDATE users SET role = 'admin' WHERE id = 1 AND role IS NULL")
            conn.commit()

        # Add environment_id to asset tables
        asset_tables = [
            'portfolio', 'portfolio_categories', 'portfolio_snapshots',
            'real_estate', 'liabilities', 'income_sources', 'expenses',
            'journal_entries', 'analysis_history', 'rsu_grants', 'stock_options', 'portfolio_uploads'
        ]
        for table in asset_tables:
            if table_exists(conn, table):
                if not column_exists(conn, table, 'environment_id'):
                    print(f"Migrating {table}: adding environment_id column...")
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN environment_id INTEGER DEFAULT 1")
                    conn.commit()

        # Add next_earnings_date to company_market_data
        if table_exists(conn, 'company_market_data'):
            if not column_exists(conn, 'company_market_data', 'next_earnings_date'):
                print("Migrating company_market_data: adding next_earnings_date column...")
                conn.execute("ALTER TABLE company_market_data ADD COLUMN next_earnings_date TEXT")
                conn.commit()

        # ========== PORTFOLIO LOTS MIGRATION ==========
        # Seed existing holdings as single lots if portfolio_lots table exists
        if table_exists(conn, 'portfolio_lots') and table_exists(conn, 'portfolio'):
            placeholder = "%s" if USE_POSTGRES else "?"
            rows = conn.execute(f"""
                SELECT p.id, p.user_id, p.quantity, p.purchase_price, p.added_at
                FROM portfolio p
                WHERE NOT EXISTS (
                    SELECT 1 FROM portfolio_lots l WHERE l.portfolio_id = p.id
                ) AND p.quantity > 0
            """).fetchall()
            if rows:
                for row in rows:
                    added_at = row['added_at'] if isinstance(row, dict) else row[4]
                    purchase_date = str(added_at)[:10] if added_at else None
                    user_id = row['user_id'] if isinstance(row, dict) else row[1]
                    pid = row['id'] if isinstance(row, dict) else row[0]
                    qty = row['quantity'] if isinstance(row, dict) else row[2]
                    pp = row['purchase_price'] if isinstance(row, dict) else row[3]
                    conn.execute(f"""
                        INSERT INTO portfolio_lots (user_id, portfolio_id, quantity, purchase_price, purchase_date, created_at)
                        VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                    """, (user_id, pid, qty, pp, purchase_date, added_at))
                conn.commit()
                print(f"Migrated {len(rows)} existing holdings to portfolio_lots")


def sql_for_db(sql):
    """Convert SQLite SQL to PostgreSQL if needed."""
    if USE_POSTGRES:
        # Replace AUTOINCREMENT with SERIAL
        sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY')
        # Replace INSERT OR IGNORE with INSERT ... ON CONFLICT DO NOTHING
        sql = sql.replace('INSERT OR IGNORE', 'INSERT')
        # Replace INSERT OR REPLACE with proper upsert
        sql = sql.replace('INSERT OR REPLACE', 'INSERT')
        # datetime functions
        sql = sql.replace("datetime('now')", "NOW()")
        sql = sql.replace("datetime('now', '+14 days')", "NOW() + INTERVAL '14 days'")
        sql = sql.replace("datetime('now', '-24 hours')", "NOW() - INTERVAL '24 hours'")
    return sql


def init_db():
    """Initialize the database schema."""
    # Run migrations first (only if tables exist)
    try:
        migrate_db()
    except:
        pass  # Tables don't exist yet

    with get_db() as conn:
        # ========== STOCK HISTORY ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                price REAL,
                change REAL,
                change_pct REAL,
                volume TEXT,
                fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_history_symbol_time
            ON stock_history(symbol, fetched_at DESC)
        """)

        # ========== USERS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                email TEXT UNIQUE,
                display_name TEXT,
                password_hash TEXT,
                role TEXT DEFAULT 'user',
                email_verified INTEGER DEFAULT 0,
                google_id TEXT UNIQUE,
                facebook_id TEXT UNIQUE,
                avatar_url TEXT,
                verification_token TEXT,
                verification_expires TIMESTAMP,
                reset_token TEXT,
                reset_expires TIMESTAMP,
                last_login TIMESTAMP,
                is_active INTEGER DEFAULT 1,
                investment_start_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # Add investment_start_date column if it doesn't exist (migration)
        try:
            if USE_POSTGRES:
                conn.execute("""
                    ALTER TABLE users ADD COLUMN IF NOT EXISTS investment_start_date DATE
                """)
            else:
                # SQLite doesn't support IF NOT EXISTS for columns, check first
                cursor = conn.execute("PRAGMA table_info(users)")
                columns = [row[1] for row in cursor.fetchall()]
                if 'investment_start_date' not in columns:
                    conn.execute("ALTER TABLE users ADD COLUMN investment_start_date DATE")
        except Exception as e:
            print(f"Migration note: {e}")

        # Create default user if not exists (as admin)
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO users (id, username, display_name, role, email_verified, is_active)
                VALUES (1, 'default', 'Default User', 'admin', 1, 1)
                ON CONFLICT (id) DO NOTHING
            """)
        else:
            conn.execute("""
                INSERT OR IGNORE INTO users (id, username, display_name, role, email_verified, is_active)
                VALUES (1, 'default', 'Default User', 'admin', 1, 1)
            """)

        # ========== SESSIONS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token TEXT NOT NULL UNIQUE,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                expires_at TIMESTAMP NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)
        """)

        # ========== ENVIRONMENTS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS environments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_environments_owner ON environments(owner_id)
        """)

        # Create default environment for default user if not exists
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO environments (id, name, owner_id)
                VALUES (1, 'Default Environment', 1)
                ON CONFLICT (id) DO NOTHING
            """)
        else:
            conn.execute("""
                INSERT OR IGNORE INTO environments (id, name, owner_id)
                VALUES (1, 'Default Environment', 1)
            """)

        # ========== PORTFOLIO CATEGORIES ==========
        if not table_exists(conn, 'portfolio_categories'):
            conn.execute(sql_for_db("""
                CREATE TABLE portfolio_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 1,
                    name TEXT NOT NULL,
                    color TEXT DEFAULT '#58a6ff',
                    icon TEXT,
                    sort_order INTEGER DEFAULT 0,
                    UNIQUE(user_id, name)
                )
            """))

        # ========== PORTFOLIO ==========
        if not table_exists(conn, 'portfolio'):
            conn.execute(sql_for_db("""
                CREATE TABLE portfolio (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 1,
                    symbol TEXT NOT NULL,
                    name TEXT NOT NULL,
                    exchange TEXT,
                    quantity REAL NOT NULL DEFAULT 0,
                    purchase_price REAL,
                    category_id INTEGER,
                    custom_dividend_yield REAL,
                    tax_exempt INTEGER DEFAULT 0,
                    pe_ratio REAL,
                    ps_ratio REAL,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, symbol, category_id)
                )
            """))

        # ========== PORTFOLIO LOTS (Purchase Layers) ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS portfolio_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                portfolio_id INTEGER NOT NULL,
                quantity REAL NOT NULL,
                purchase_price REAL NOT NULL,
                purchase_date TEXT,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (portfolio_id) REFERENCES portfolio(id) ON DELETE CASCADE
            )
        """))

        # ========== REAL ESTATE ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS real_estate (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                address TEXT,
                property_type TEXT,
                purchase_price REAL,
                purchase_date TEXT,
                current_value REAL,
                value_updated_at TIMESTAMP,
                notes TEXT,
                tax_exempt INTEGER DEFAULT 0,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== LIABILITIES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS liabilities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                liability_type TEXT NOT NULL,
                original_amount REAL,
                current_balance REAL NOT NULL,
                interest_rate REAL,
                monthly_payment REAL,
                start_date TEXT,
                end_date TEXT,
                lender TEXT,
                notes TEXT,
                linked_asset_type TEXT,
                linked_asset_id INTEGER,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== INCOME SOURCES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS income_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                income_type TEXT NOT NULL,
                amount REAL NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'monthly',
                is_active INTEGER DEFAULT 1,
                start_date TEXT,
                end_date TEXT,
                source_details TEXT,
                notes TEXT,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== EXPENSES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                expense_type TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'monthly',
                is_active INTEGER DEFAULT 1,
                start_date TEXT,
                end_date TEXT,
                notes TEXT,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== PORTFOLIO SNAPSHOTS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS portfolio_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                total_value REAL NOT NULL,
                total_cost REAL,
                total_gain REAL,
                total_gain_pct REAL,
                holdings_count INTEGER,
                stocks_value REAL,
                real_estate_value REAL,
                snapshot_data TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_portfolio_snapshots_user_time
            ON portfolio_snapshots(user_id, created_at DESC)
        """)

        # ========== STOCK SYMBOLS CACHE ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_symbols (
                symbol TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                exchange TEXT NOT NULL,
                type TEXT,
                cached_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_symbols_name
            ON stock_symbols(name)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_symbols_exchange
            ON stock_symbols(exchange)
        """)

        # ========== DIVIDEND CACHE ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_dividends (
                symbol TEXT PRIMARY KEY,
                dividend_yield REAL,
                annual_dividend REAL,
                dividend_frequency TEXT,
                last_dividend_date TEXT,
                last_dividend_amount REAL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # Analyst recommendations cache
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS analyst_recommendations (
                symbol TEXT PRIMARY KEY,
                rating TEXT,
                rating_color TEXT,
                score REAL,
                strong_buy INTEGER,
                buy INTEGER,
                hold INTEGER,
                sell INTEGER,
                strong_sell INTEGER,
                total_analysts INTEGER,
                period TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== COMPANY MARKET DATA ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS company_market_data (
                symbol TEXT PRIMARY KEY,
                name TEXT,
                current_price REAL,
                market_cap REAL,
                pe_ratio REAL,
                forward_pe REAL,
                ps_ratio REAL,
                forward_ps REAL,
                peg_ratio REAL,
                price_to_book REAL,
                dividend_yield REAL,
                dividend_rate REAL,
                beta REAL,
                fifty_two_week_high REAL,
                fifty_two_week_low REAL,
                avg_volume REAL,
                shares_outstanding REAL,
                eps REAL,
                revenue REAL,
                profit_margin REAL,
                operating_margin REAL,
                sector TEXT,
                industry TEXT,
                next_earnings_date TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # ========== APP CONFIGURATION ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS app_config (
                key TEXT PRIMARY KEY,
                value TEXT,
                description TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # Insert default config values
        default_configs = [
            ('analyst_ai_enabled', '0', 'Enable/disable AI analysis in analyst agent (0=disabled, 1=enabled)'),
        ]
        for key, value, description in default_configs:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO app_config (key, value, description)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (key) DO NOTHING
                """, (key, value, description))
            else:
                conn.execute("""
                    INSERT OR IGNORE INTO app_config (key, value, description)
                    VALUES (?, ?, ?)
                """, (key, value, description))

        # ========== JOURNAL ENTRIES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS journal_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                entry_type TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT,
                related_symbol TEXT,
                decision_reasoning TEXT,
                expected_outcome TEXT,
                actual_outcome TEXT,
                outcome_updated_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_journal_user_date
            ON journal_entries(user_id, created_at DESC)
        """)

        # ========== REPORT SHARES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS report_shares (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                share_token TEXT NOT NULL UNIQUE,
                journal_entry_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                view_count INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_report_shares_entry
            ON report_shares(journal_entry_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_report_shares_token
            ON report_shares(share_token)
        """)

        # ========== ANALYSIS HISTORY ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS analysis_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                page_name TEXT NOT NULL,
                analysis_type TEXT NOT NULL,
                title TEXT,
                content TEXT NOT NULL,
                metadata TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_analysis_history_page
            ON analysis_history(user_id, page_name, analysis_type, created_at DESC)
        """)

        # ========== STOCK ANALYSES CACHE ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                ticker TEXT NOT NULL,
                analysis_html TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                UNIQUE(user_id, ticker)
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_analyses_user_ticker
            ON stock_analyses(user_id, ticker)
        """)

        # ========== STOCK ANALYSES JSON CACHE (for iOS app) ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_analyses_json (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                ticker TEXT NOT NULL,
                analysis_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                UNIQUE(user_id, ticker)
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_analyses_json_user_ticker
            ON stock_analyses_json(user_id, ticker)
        """)

        # ========== EXPENSES ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                expense_type TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'monthly',
                is_active INTEGER DEFAULT 1,
                start_date TEXT,
                end_date TEXT,
                notes TEXT,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_expenses_user
            ON expenses(user_id, expense_type, is_active)
        """)

        # ========== RSU GRANTS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS rsu_grants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                company_symbol TEXT NOT NULL,
                company_name TEXT,
                grant_date TEXT NOT NULL,
                total_shares INTEGER NOT NULL,
                vested_shares INTEGER DEFAULT 0,
                cliff_months INTEGER DEFAULT 12,
                vesting_months INTEGER DEFAULT 48,
                vesting_frequency TEXT DEFAULT 'monthly',
                grant_price REAL,
                tax_treatment TEXT DEFAULT '102_capital',
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_rsu_grants_user
            ON rsu_grants(user_id, company_symbol)
        """)

        # ========== STOCK OPTIONS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS stock_options (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                company_symbol TEXT NOT NULL,
                company_name TEXT,
                grant_date TEXT NOT NULL,
                total_options INTEGER NOT NULL,
                exercised_options INTEGER DEFAULT 0,
                strike_price REAL NOT NULL,
                expiration_date TEXT,
                cliff_months INTEGER DEFAULT 12,
                vesting_months INTEGER DEFAULT 48,
                vesting_frequency TEXT DEFAULT 'monthly',
                tax_treatment TEXT DEFAULT '102_capital',
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_options_user
            ON stock_options(user_id, company_symbol)
        """)

        # ========== PORTFOLIO UPLOADS ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS portfolio_uploads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER DEFAULT 1,
                filename TEXT NOT NULL,
                rows_imported INTEGER DEFAULT 0,
                rows_failed INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                error_message TEXT,
                uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_portfolio_uploads_user
            ON portfolio_uploads(user_id, uploaded_at DESC)
        """)

        # ========== WATCHLIST ==========
        conn.execute(sql_for_db("""
            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT,
                exchange TEXT,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, symbol)
            )
        """))
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_watchlist_user
            ON watchlist(user_id)
        """)

        conn.commit()

        # ========== SEED EXISTING HOLDINGS INTO PORTFOLIO_LOTS ==========
        # This runs AFTER portfolio_lots table is created, so the table exists
        if table_exists(conn, 'portfolio_lots') and table_exists(conn, 'portfolio'):
            placeholder = "%s" if USE_POSTGRES else "?"
            rows = conn.execute(f"""
                SELECT p.id, p.user_id, p.quantity, p.purchase_price, p.added_at
                FROM portfolio p
                WHERE NOT EXISTS (
                    SELECT 1 FROM portfolio_lots l WHERE l.portfolio_id = p.id
                ) AND p.quantity > 0
            """).fetchall()
            if rows:
                for row in rows:
                    added_at = row['added_at'] if isinstance(row, dict) else row[4]
                    purchase_date = str(added_at)[:10] if added_at else None
                    user_id = row['user_id'] if isinstance(row, dict) else row[1]
                    pid = row['id'] if isinstance(row, dict) else row[0]
                    qty = row['quantity'] if isinstance(row, dict) else row[2]
                    pp = row['purchase_price'] if isinstance(row, dict) else row[3]
                    conn.execute(f"""
                        INSERT INTO portfolio_lots (user_id, portfolio_id, quantity, purchase_price, purchase_date, created_at)
                        VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                    """, (user_id, pid, qty, pp, purchase_date, added_at))
                conn.commit()
                print(f"[init_db] Migrated {len(rows)} existing holdings to portfolio_lots")


# ========== AUTHENTICATION HELPERS ==========

def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    password_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password_bytes, salt).decode('utf-8')


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    try:
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
    except Exception:
        return False


def generate_token() -> str:
    """Generate a secure random token."""
    return secrets.token_urlsafe(32)


def create_session(user_id: int) -> str:
    """Create a new session for a user and return the token."""
    token = generate_token()
    expires_at = datetime.now() + timedelta(days=SESSION_EXPIRY_DAYS)

    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO sessions (token, user_id, expires_at)
                VALUES (%s, %s, %s)
            """, (token, user_id, expires_at))
        else:
            conn.execute("""
                INSERT INTO sessions (token, user_id, expires_at)
                VALUES (?, ?, ?)
            """, (token, user_id, expires_at))
        conn.commit()

    return token


def get_session_user(token: str) -> Optional[dict]:
    """Get the user for a session token, or None if invalid/expired."""
    if not token:
        return None

    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT u.id, u.username, u.email, u.display_name, u.role,
                       u.avatar_url, u.email_verified, u.is_active, u.country,
                       u.theme, u.onboarding_completed, e.id as environment_id
                FROM sessions s
                JOIN users u ON s.user_id = u.id
                LEFT JOIN environments e ON e.owner_id = u.id
                WHERE s.token = %s AND s.expires_at > NOW() AND u.is_active = 1
            """, (token,)).fetchone()
        else:
            row = conn.execute("""
                SELECT u.id, u.username, u.email, u.display_name, u.role,
                       u.avatar_url, u.email_verified, u.is_active, u.country,
                       u.theme, u.onboarding_completed, e.id as environment_id
                FROM sessions s
                JOIN users u ON s.user_id = u.id
                LEFT JOIN environments e ON e.owner_id = u.id
                WHERE s.token = ? AND s.expires_at > datetime('now') AND u.is_active = 1
            """, (token,)).fetchone()

        if row:
            return dict(row)
    return None


def get_user_for_shadow(user_id: int) -> Optional[dict]:
    """Get user data for shadow mode (admin viewing as another user)."""
    with get_db() as conn:
        placeholder = "%s" if USE_POSTGRES else "?"
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT u.id, u.username, u.email, u.display_name, u.role,
                       u.avatar_url, u.email_verified, u.is_active, u.country,
                       u.theme, u.onboarding_completed, e.id as environment_id
                FROM users u
                LEFT JOIN environments e ON e.owner_id = u.id
                WHERE u.id = %s AND u.is_active = 1
            """, (user_id,)).fetchone()
        else:
            row = conn.execute("""
                SELECT u.id, u.username, u.email, u.display_name, u.role,
                       u.avatar_url, u.email_verified, u.is_active, u.country,
                       u.theme, u.onboarding_completed, e.id as environment_id
                FROM users u
                LEFT JOIN environments e ON e.owner_id = u.id
                WHERE u.id = ? AND u.is_active = 1
            """, (user_id,)).fetchone()

        if row:
            return dict(row)
    return None


def revoke_session(token: str):
    """Delete a session by token."""
    with get_db() as conn:
        placeholder = "%s" if USE_POSTGRES else "?"
        conn.execute(f"DELETE FROM sessions WHERE token = {placeholder}", (token,))
        conn.commit()


def cleanup_expired_sessions():
    """Remove expired sessions from the database."""
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("DELETE FROM sessions WHERE expires_at < NOW()")
        else:
            conn.execute("DELETE FROM sessions WHERE expires_at < datetime('now')")
        conn.commit()


def get_user_by_email(email: str) -> Optional[dict]:
    """Get a user by email address."""
    with get_db() as conn:
        placeholder = "%s" if USE_POSTGRES else "?"
        row = conn.execute(
            f"SELECT * FROM users WHERE email = {placeholder}", (email,)
        ).fetchone()
        if row:
            return dict(row)
    return None


def get_user_by_google_id(google_id: str) -> Optional[dict]:
    """Get a user by Google ID."""
    with get_db() as conn:
        placeholder = "%s" if USE_POSTGRES else "?"
        row = conn.execute(
            f"SELECT * FROM users WHERE google_id = {placeholder}", (google_id,)
        ).fetchone()
        if row:
            return dict(row)
    return None


def get_user_by_facebook_id(facebook_id: str) -> Optional[dict]:
    """Get a user by Facebook ID."""
    with get_db() as conn:
        placeholder = "%s" if USE_POSTGRES else "?"
        row = conn.execute(
            f"SELECT * FROM users WHERE facebook_id = {placeholder}", (facebook_id,)
        ).fetchone()
        if row:
            return dict(row)
    return None


def create_user_account(username: str, email: str, display_name: str,
                password_hash: str = None, google_id: str = None,
                facebook_id: str = None,
                avatar_url: str = None, email_verified: bool = False) -> int:
    """Create a new user and return their ID."""
    with get_db() as conn:
        if USE_POSTGRES:
            cursor = conn.execute("""
                INSERT INTO users (username, email, display_name, password_hash,
                                   google_id, facebook_id, avatar_url, email_verified, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1)
                RETURNING id
            """, (username, email, display_name, password_hash, google_id,
                  facebook_id, avatar_url, 1 if email_verified else 0))
            user_id = cursor.fetchone()['id']
        else:
            conn.execute("""
                INSERT INTO users (username, email, display_name, password_hash,
                                   google_id, facebook_id, avatar_url, email_verified, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """, (username, email, display_name, password_hash, google_id,
                  facebook_id, avatar_url, 1 if email_verified else 0))
            conn.commit()
            user_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

        # Create environment for the new user
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO environments (name, owner_id)
                VALUES (%s, %s)
            """, (f"{display_name}'s Environment", user_id))
        else:
            conn.execute("""
                INSERT INTO environments (name, owner_id)
                VALUES (?, ?)
            """, (f"{display_name}'s Environment", user_id))

        # Create default portfolio categories for new user
        default_categories = [
            ('Long Term', '#3fb950', 1),
            ('Speculative', '#f0883e', 2),
            ('Crypto', '#a371f7', 3),
            ('Kids', '#f85149', 4),
            ('Cash', '#8b949e', 5),
        ]
        placeholder = "%s" if USE_POSTGRES else "?"
        for name, color, order in default_categories:
            conn.execute(f"""
                INSERT INTO portfolio_categories (user_id, name, color, sort_order)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (user_id, name, color, order))

        conn.commit()
        return user_id


def _insert_row_and_get_id(conn, table: str, columns: list[str], values: list):
    """Insert a row and return its ID for both SQLite and PostgreSQL."""
    if USE_POSTGRES:
        placeholders = ", ".join(["%s"] * len(values))
        columns_sql = ", ".join(columns)
        row = conn.execute(
            f"INSERT INTO {table} ({columns_sql}) VALUES ({placeholders}) RETURNING id",
            tuple(values)
        ).fetchone()
        return row["id"] if hasattr(row, "keys") else row[0]

    placeholders = ", ".join(["?"] * len(values))
    columns_sql = ", ".join(columns)
    cursor = conn.execute(
        f"INSERT INTO {table} ({columns_sql}) VALUES ({placeholders})",
        tuple(values)
    )
    return cursor.lastrowid


def _seed_demo_snapshots(conn, user_id: int):
    """Create a plausible portfolio history so the demo charts are populated."""
    now = datetime.now()
    holdings_count = len(DEMO_HOLDINGS) + len(DEMO_REAL_ESTATE)
    total_cost = sum(h["quantity"] * h["purchase_price"] for h in DEMO_HOLDINGS) + \
        sum(r["purchase_price"] for r in DEMO_REAL_ESTATE)
    stocks_current = sum(h["quantity"] * h["assumed_current_price"] for h in DEMO_HOLDINGS)
    real_estate_current = sum(r["current_value"] for r in DEMO_REAL_ESTATE)

    current_holdings = []
    for holding in DEMO_HOLDINGS:
        current_holdings.append({
            "type": "stock",
            "symbol": holding["symbol"],
            "name": holding["name"],
            "quantity": holding["quantity"],
            "price": holding["assumed_current_price"],
            "market_value": round(holding["quantity"] * holding["assumed_current_price"], 2),
            "cost_basis": round(holding["quantity"] * holding["purchase_price"], 2),
            "change_pct": 0
        })
    for asset in DEMO_REAL_ESTATE:
        current_holdings.append({
            "type": "real_estate",
            "symbol": asset["name"],
            "name": asset["name"],
            "market_value": round(asset["current_value"], 2),
            "cost_basis": round(asset["purchase_price"], 2),
            "change_pct": 0
        })

    stock_factors = [
        0.82, 0.835, 0.845, 0.858, 0.872, 0.887, 0.902, 0.916, 0.931,
        0.944, 0.952, 0.961, 0.969, 0.978, 0.985, 0.992, 0.997, 1.0
    ]
    real_estate_factors = [
        0.93, 0.935, 0.939, 0.944, 0.949, 0.953, 0.958, 0.963, 0.968,
        0.972, 0.976, 0.98, 0.984, 0.988, 0.991, 0.994, 0.997, 1.0
    ]

    placeholder = "%s" if USE_POSTGRES else "?"
    for idx, (stock_factor, re_factor) in enumerate(zip(stock_factors, real_estate_factors)):
        created_at = now - timedelta(days=(len(stock_factors) - idx - 1) * 14)
        snapshot_holdings = []
        for item in current_holdings:
            factor = stock_factor if item["type"] == "stock" else re_factor
            market_value = round(item["market_value"] * factor, 2)
            snapshot_holdings.append({
                **item,
                "market_value": market_value,
                "change_pct": round((factor - 1) * 100, 2)
            })

        total_value = round(stocks_current * stock_factor + real_estate_current * re_factor, 2)
        total_gain = round(total_value - total_cost, 2)
        total_gain_pct = round((total_gain / total_cost) * 100, 2) if total_cost else 0

        if USE_POSTGRES:
            conn.execute(f"""
                INSERT INTO portfolio_snapshots
                (user_id, total_value, total_cost, total_gain, total_gain_pct,
                 holdings_count, stocks_value, real_estate_value, snapshot_data, created_at)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, total_value, round(total_cost, 2), total_gain, total_gain_pct,
                holdings_count, round(stocks_current * stock_factor, 2),
                round(real_estate_current * re_factor, 2),
                json.dumps(snapshot_holdings), created_at
            ))
        else:
            conn.execute(f"""
                INSERT INTO portfolio_snapshots
                (user_id, total_value, total_cost, total_gain, total_gain_pct,
                 holdings_count, stocks_value, real_estate_value, snapshot_data, created_at)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, total_value, round(total_cost, 2), total_gain, total_gain_pct,
                holdings_count, round(stocks_current * stock_factor, 2),
                round(real_estate_current * re_factor, 2),
                json.dumps(snapshot_holdings), created_at.isoformat(sep=" ")
            ))


def ensure_demo_account_seeded() -> int:
    """Create or reset the public demo account to a curated baseline."""
    demo_user = get_user_by_email(DEMO_USER_EMAIL)
    if demo_user:
        user_id = demo_user["id"]
    else:
        user_id = create_user_account(
            DEMO_USERNAME,
            DEMO_USER_EMAIL,
            DEMO_USER_NAME,
            password_hash=hash_password(generate_token()),
            email_verified=True
        )

    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        conn.execute(f"""
            UPDATE users
            SET username = {placeholder},
                display_name = {placeholder},
                email_verified = 1,
                is_active = 1,
                onboarding_completed = 1,
                investment_start_date = {placeholder}
            WHERE id = {placeholder}
        """, (DEMO_USERNAME, DEMO_USER_NAME, "2018-01-15", user_id))

        env_row = conn.execute(
            f"SELECT id FROM environments WHERE owner_id = {placeholder} ORDER BY id LIMIT 1",
            (user_id,)
        ).fetchone()
        if env_row:
            environment_id = env_row["id"] if hasattr(env_row, "keys") else env_row[0]
        else:
            environment_id = _insert_row_and_get_id(
                conn,
                "environments",
                ["name", "owner_id"],
                [f"{DEMO_USER_NAME}'s Environment", user_id]
            )

        reset_tables = [
            "watchlist", "portfolio_uploads", "stock_analyses", "stock_analyses_json",
            "analysis_history", "journal_entries", "expenses", "income_sources",
            "liabilities", "real_estate", "portfolio_snapshots", "portfolio_lots",
            "portfolio", "portfolio_categories", "rsu_grants", "stock_options"
        ]
        for table in reset_tables:
            conn.execute(f"DELETE FROM {table} WHERE user_id = {placeholder}", (user_id,))

        category_ids = {}
        for category in DEMO_CATEGORIES:
            category_id = _insert_row_and_get_id(
                conn,
                "portfolio_categories",
                ["user_id", "name", "color", "sort_order"],
                [user_id, category["name"], category["color"], category["sort_order"]]
            )
            category_ids[category["name"]] = category_id

        for holding in DEMO_HOLDINGS:
            portfolio_id = _insert_row_and_get_id(
                conn,
                "portfolio",
                [
                    "user_id", "symbol", "name", "exchange", "quantity", "purchase_price",
                    "category_id", "custom_dividend_yield", "tax_exempt", "environment_id"
                ],
                [
                    user_id, holding["symbol"], holding["name"], holding["exchange"], holding["quantity"],
                    holding["purchase_price"], category_ids[holding["category"]],
                    holding["custom_dividend_yield"], 0, environment_id
                ]
            )
            conn.execute(f"""
                INSERT INTO portfolio_lots
                (user_id, portfolio_id, quantity, purchase_price, purchase_date, created_at)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, portfolio_id, holding["quantity"], holding["purchase_price"],
                holding["purchase_date"], f"{holding['purchase_date']} 09:30:00"
            ))

        real_estate_ids = {}
        for asset in DEMO_REAL_ESTATE:
            property_id = _insert_row_and_get_id(
                conn,
                "real_estate",
                [
                    "user_id", "name", "address", "property_type", "purchase_price",
                    "purchase_date", "current_value", "value_updated_at", "notes",
                    "tax_exempt", "environment_id"
                ],
                [
                    user_id, asset["name"], asset["address"], asset["property_type"],
                    asset["purchase_price"], asset["purchase_date"], asset["current_value"],
                    datetime.now(), asset["notes"], 0, environment_id
                ]
            )
            real_estate_ids[asset["key"]] = property_id

        for liability in DEMO_LIABILITIES:
            linked_asset_key = liability.get("linked_asset_key")
            linked_asset_id = real_estate_ids.get(linked_asset_key) if linked_asset_key else None
            linked_asset_type = "real_estate" if linked_asset_id else None
            conn.execute(f"""
                INSERT INTO liabilities
                (user_id, name, liability_type, original_amount, current_balance, interest_rate,
                 monthly_payment, start_date, end_date, lender, notes, linked_asset_type,
                 linked_asset_id, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, liability["name"], liability["liability_type"], liability["original_amount"],
                liability["current_balance"], liability["interest_rate"], liability["monthly_payment"],
                liability["start_date"], liability["end_date"], liability["lender"], liability["notes"],
                linked_asset_type, linked_asset_id, environment_id
            ))

        for income in DEMO_INCOME_SOURCES:
            conn.execute(f"""
                INSERT INTO income_sources
                (user_id, name, income_type, amount, frequency, is_active, start_date,
                 source_details, notes, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, income["name"], income["income_type"], income["amount"], income["frequency"],
                1, income["start_date"], income["source_details"], income["notes"], environment_id
            ))

        for expense in DEMO_EXPENSES:
            conn.execute(f"""
                INSERT INTO expenses
                (user_id, name, expense_type, category, amount, frequency, is_active,
                 start_date, notes, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                        {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id, expense["name"], expense["expense_type"], expense["category"],
                expense["amount"], expense["frequency"], 1, expense["start_date"],
                expense["notes"], environment_id
            ))

        _seed_demo_snapshots(conn, user_id)
        conn.commit()

    return user_id


def set_verification_token(user_id: int) -> str:
    """Set a verification token for a user and return it."""
    token = generate_token()
    expires = datetime.now() + timedelta(hours=24)

    with get_db() as conn:
        conn.execute("""
            UPDATE users SET verification_token = ?, verification_expires = ?
            WHERE id = ?
        """, (token, expires, user_id))
        conn.commit()

    return token


def verify_email_token(token: str) -> Optional[int]:
    """Verify an email token and return the user ID if valid."""
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT id FROM users
                WHERE verification_token = %s AND verification_expires > NOW()
            """, (token,)).fetchone()
        else:
            row = conn.execute("""
                SELECT id FROM users
                WHERE verification_token = ? AND verification_expires > datetime('now')
            """, (token,)).fetchone()

        if row:
            user_id = row['id'] if isinstance(row, dict) else row[0]
            conn.execute("""
                UPDATE users SET email_verified = 1, verification_token = NULL,
                                 verification_expires = NULL
                WHERE id = ?
            """, (user_id,))
            conn.commit()
            return user_id
    return None


def set_reset_token(user_id: int) -> str:
    """Set a password reset token for a user and return it."""
    token = generate_token()
    expires = datetime.now() + timedelta(hours=1)

    with get_db() as conn:
        conn.execute("""
            UPDATE users SET reset_token = ?, reset_expires = ?
            WHERE id = ?
        """, (token, expires, user_id))
        conn.commit()

    return token


def verify_reset_token(token: str) -> Optional[int]:
    """Verify a reset token and return the user ID if valid."""
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT id FROM users
                WHERE reset_token = %s AND reset_expires > NOW()
            """, (token,)).fetchone()
        else:
            row = conn.execute("""
                SELECT id FROM users
                WHERE reset_token = ? AND reset_expires > datetime('now')
            """, (token,)).fetchone()

        if row:
            return row['id'] if isinstance(row, dict) else row[0]
    return None


def reset_password(user_id: int, new_password: str):
    """Reset a user's password and clear the reset token."""
    password_hash = hash_password(new_password)

    with get_db() as conn:
        conn.execute("""
            UPDATE users SET password_hash = ?, reset_token = NULL, reset_expires = NULL
            WHERE id = ?
        """, (password_hash, user_id))
        conn.commit()


def update_last_login(user_id: int):
    """Update the last login timestamp for a user."""
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("UPDATE users SET last_login = NOW() WHERE id = %s", (user_id,))
        else:
            conn.execute("UPDATE users SET last_login = datetime('now') WHERE id = ?", (user_id,))
        conn.commit()


# ========== EMAIL SERVICE ==========

def send_verification_email(email: str, token: str, display_name: str):
    """Send a verification email using SendGrid."""
    if not SENDGRID_API_KEY or SENDGRID_API_KEY.startswith('your-'):
        print(f"[DEV] Verification email for {email}: {BASE_URL}/auth/verify/{token}")
        return

    verify_url = f"{BASE_URL}/auth/verify/{token}"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0d1117; color: #c9d1d9; padding: 40px; }}
            .container {{ max-width: 500px; margin: 0 auto; background: #161b22; border-radius: 12px; padding: 40px; }}
            h1 {{ color: #7C5CFF; margin-bottom: 24px; }}
            p {{ line-height: 1.6; margin-bottom: 16px; }}
            .button {{ display: inline-block; background: #7C5CFF; color: white; padding: 12px 24px; border-radius: 8px; text-decoration: none; font-weight: 500; }}
            .footer {{ margin-top: 32px; font-size: 12px; color: #8b949e; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Welcome to wealthOS</h1>
            <p>Hi {display_name},</p>
            <p>Thanks for signing up! Please verify your email address by clicking the button below:</p>
            <p><a href="{verify_url}" class="button">Verify Email</a></p>
            <p>Or copy and paste this link into your browser:</p>
            <p style="word-break: break-all; font-size: 14px; color: #58a6ff;">{verify_url}</p>
            <p>This link will expire in 24 hours.</p>
            <div class="footer">
                <p>If you didn't create an account, you can safely ignore this email.</p>
                <p>wealthOS by IDK Corp</p>
            </div>
        </div>
    </body>
    </html>
    """

    try:
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        message = Mail(
            from_email=Email("noreply@wealthos.app", "wealthOS"),
            to_emails=To(email),
            subject="Verify your wealthOS account",
            html_content=Content("text/html", html_content)
        )
        sg.send(message)
        print(f"Verification email sent to {email}")
    except Exception as e:
        print(f"Error sending verification email: {e}")


def send_reset_email(email: str, token: str, display_name: str):
    """Send a password reset email using SendGrid."""
    if not SENDGRID_API_KEY or SENDGRID_API_KEY.startswith('your-'):
        print(f"[DEV] Reset email for {email}: {BASE_URL}/auth/reset-password/{token}")
        return

    reset_url = f"{BASE_URL}/auth/reset-password/{token}"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0d1117; color: #c9d1d9; padding: 40px; }}
            .container {{ max-width: 500px; margin: 0 auto; background: #161b22; border-radius: 12px; padding: 40px; }}
            h1 {{ color: #7C5CFF; margin-bottom: 24px; }}
            p {{ line-height: 1.6; margin-bottom: 16px; }}
            .button {{ display: inline-block; background: #7C5CFF; color: white; padding: 12px 24px; border-radius: 8px; text-decoration: none; font-weight: 500; }}
            .footer {{ margin-top: 32px; font-size: 12px; color: #8b949e; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Reset Your Password</h1>
            <p>Hi {display_name},</p>
            <p>We received a request to reset your password. Click the button below to set a new password:</p>
            <p><a href="{reset_url}" class="button">Reset Password</a></p>
            <p>Or copy and paste this link into your browser:</p>
            <p style="word-break: break-all; font-size: 14px; color: #58a6ff;">{reset_url}</p>
            <p>This link will expire in 1 hour.</p>
            <div class="footer">
                <p>If you didn't request a password reset, you can safely ignore this email.</p>
                <p>wealthOS by IDK Corp</p>
            </div>
        </div>
    </body>
    </html>
    """

    try:
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        message = Mail(
            from_email=Email("noreply@wealthos.app", "wealthOS"),
            to_emails=To(email),
            subject="Reset your wealthOS password",
            html_content=Content("text/html", html_content)
        )
        sg.send(message)
        print(f"Reset email sent to {email}")
    except Exception as e:
        print(f"Error sending reset email: {e}")


ADMIN_EMAIL = "matan@rapydo.io"  # Admin notification recipient


def send_new_user_notification(new_user_email: str, display_name: str):
    """Send notification to admin when a new user signs up."""
    print(f"[NEW USER] {new_user_email} ({display_name}) just signed up!")

    if not SENDGRID_API_KEY or SENDGRID_API_KEY.startswith('your-'):
        print(f"[DEV] Admin notification skipped (no SendGrid configured)")
        return

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0d1117; color: #c9d1d9; padding: 40px; }}
            .container {{ max-width: 500px; margin: 0 auto; background: #161b22; border-radius: 12px; padding: 40px; }}
            h1 {{ color: #7C5CFF; margin-bottom: 24px; }}
            p {{ line-height: 1.6; margin-bottom: 16px; }}
            .highlight {{ background: #21262d; padding: 16px; border-radius: 8px; margin: 16px 0; }}
            .footer {{ margin-top: 32px; font-size: 12px; color: #8b949e; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h1>New User Signup</h1>
            <p>A new user has registered on wealthOS:</p>
            <div class="highlight">
                <p><strong>Name:</strong> {display_name}</p>
                <p><strong>Email:</strong> {new_user_email}</p>
                <p><strong>Time:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
            </div>
            <div class="footer">
                <p>wealthOS Admin Notification</p>
            </div>
        </div>
    </body>
    </html>
    """

    try:
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        message = Mail(
            from_email=Email("noreply@wealthos.app", "wealthOS"),
            to_emails=To(ADMIN_EMAIL),
            subject=f"New wealthOS User: {display_name}",
            html_content=Content("text/html", html_content)
        )
        sg.send(message)
        print(f"Admin notification sent for new user: {new_user_email}")
    except Exception as e:
        print(f"Error sending admin notification: {e}")


# ========== AUTH DEPENDENCIES ==========

async def get_current_user(request: Request) -> Optional[dict]:
    """Get the current user from the session cookie."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    return get_session_user(token)


@app.middleware("http")
async def block_demo_account_mutations(request: Request, call_next):
    """Keep the public demo account read-only for external users."""
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not request.url.path.startswith("/demo"):
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if token:
            user = get_session_user(token)
            if user and user.get("email") == DEMO_USER_EMAIL:
                allowed_paths = {"/auth/logout", "/api/auth/logout"}
                if request.url.path not in allowed_paths:
                    message = "The demo account is read-only."
                    if request.url.path.startswith("/api/"):
                        return JSONResponse(status_code=403, content={"success": False, "message": message})
                    return RedirectResponse(url="/?demo_read_only=1", status_code=302)

    return await call_next(request)


async def require_auth(request: Request) -> dict:
    """Dependency that requires authentication."""
    user = await get_current_user(request)
    if not user:
        # For API routes, return 401
        if request.url.path.startswith("/api/"):
            raise HTTPException(status_code=401, detail="Not authenticated")
        # For page routes, redirect to login
        raise HTTPException(
            status_code=307,
            headers={"Location": f"/login?next={request.url.path}"}
        )

    # Check for shadow mode (admin viewing as another user)
    shadow_user_id = request.cookies.get(SHADOW_COOKIE_NAME)
    if shadow_user_id and user.get('role') == 'admin':
        try:
            shadow_id = int(shadow_user_id)
            shadow_user = get_user_for_shadow(shadow_id)
            if shadow_user:
                # Return the shadowed user's data, but mark that we're in shadow mode
                shadow_user['is_shadow_mode'] = True
                shadow_user['shadow_admin'] = {
                    'id': user['id'],
                    'display_name': user.get('display_name', user.get('username')),
                    'email': user.get('email')
                }
                # Store in request state
                request.state.user = shadow_user
                request.state.environment_id = shadow_user.get('environment_id', 1)
                request.state.is_shadow_mode = True
                request.state.shadow_admin = user
                return shadow_user
        except (ValueError, TypeError):
            pass  # Invalid shadow user ID, continue as normal

    # Normal mode - store environment_id in request state for easy access
    user['is_shadow_mode'] = False
    request.state.user = user
    request.state.environment_id = user.get('environment_id', 1)
    request.state.is_shadow_mode = False

    # Check for onboarding completion (skip for API routes, onboarding, settings, and admin pages)
    skip_onboarding_paths = ['/api/', '/onboarding', '/settings', '/admin', '/login', '/signup', '/auth/']
    if not user.get('onboarding_completed'):
        should_redirect = True
        for skip_path in skip_onboarding_paths:
            if request.url.path.startswith(skip_path):
                should_redirect = False
                break
        if should_redirect and request.url.path != '/':
            # Redirect non-home pages to onboarding
            raise HTTPException(
                status_code=307,
                headers={"Location": "/onboarding"}
            )

    return user


async def require_admin(request: Request) -> dict:
    """Dependency that requires admin role."""
    user = await require_auth(request)
    if user.get('role') != 'admin':
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


# ========== ISRAEL TAX TREATMENTS ==========
TAX_TREATMENTS = [
    {"id": "102_capital", "name": "Section 102 (Capital Gains)", "description": "25% capital gains tax", "rate": 0.25},
    {"id": "102_regular", "name": "Section 102 (Regular Income)", "description": "25-50% marginal tax rate", "rate": 0.47},
    {"id": "3i", "name": "Section 3(i)", "description": "25-50% marginal tax rate", "rate": 0.47},
]

VESTING_FREQUENCIES = [
    {"id": "monthly", "name": "Monthly", "periods_per_year": 12},
    {"id": "quarterly", "name": "Quarterly", "periods_per_year": 4},
]


def calculate_vesting(grant_date_str, total_shares, cliff_months=12, vesting_months=48, vesting_frequency='monthly'):
    """
    Calculate vested shares based on grant parameters.

    Returns: {
        'vested_shares': int,
        'unvested_shares': int,
        'vesting_percent': float,
        'next_vest_date': str or None,
        'next_vest_amount': int,
        'fully_vested_date': str,
        'cliff_passed': bool,
        'cliff_date': str
    }
    """
    from datetime import datetime
    from dateutil.relativedelta import relativedelta

    try:
        grant_date = datetime.strptime(grant_date_str, '%Y-%m-%d')
    except (ValueError, TypeError):
        # Return default values if date parsing fails
        return {
            'vested_shares': 0,
            'unvested_shares': total_shares,
            'vesting_percent': 0.0,
            'next_vest_date': None,
            'next_vest_amount': 0,
            'fully_vested_date': None,
            'cliff_passed': False,
            'cliff_date': None
        }

    today = datetime.now()
    cliff_date = grant_date + relativedelta(months=cliff_months)
    fully_vested_date = grant_date + relativedelta(months=vesting_months)

    # Check if cliff has passed
    if today < cliff_date:
        return {
            'vested_shares': 0,
            'unvested_shares': total_shares,
            'vesting_percent': 0.0,
            'next_vest_date': cliff_date.strftime('%Y-%m-%d'),
            'next_vest_amount': int(total_shares * cliff_months / vesting_months),
            'fully_vested_date': fully_vested_date.strftime('%Y-%m-%d'),
            'cliff_passed': False,
            'cliff_date': cliff_date.strftime('%Y-%m-%d')
        }

    # Check if fully vested
    if today >= fully_vested_date:
        return {
            'vested_shares': total_shares,
            'unvested_shares': 0,
            'vesting_percent': 100.0,
            'next_vest_date': None,
            'next_vest_amount': 0,
            'fully_vested_date': fully_vested_date.strftime('%Y-%m-%d'),
            'cliff_passed': True,
            'cliff_date': cliff_date.strftime('%Y-%m-%d')
        }

    # Calculate vesting based on frequency
    months_since_grant = (today.year - grant_date.year) * 12 + (today.month - grant_date.month)

    if vesting_frequency == 'quarterly':
        # Quarterly vesting: vest every 3 months after cliff
        quarters_since_cliff = (months_since_grant - cliff_months) // 3
        shares_per_quarter = total_shares / (vesting_months // 3)
        cliff_shares = int(total_shares * cliff_months / vesting_months)
        vested_shares = min(total_shares, cliff_shares + int(quarters_since_cliff * shares_per_quarter))

        # Next vest date is the next quarter
        quarters_vested = quarters_since_cliff + 1
        next_vest_month = cliff_months + (quarters_vested * 3)
        next_vest_date = grant_date + relativedelta(months=next_vest_month)
        next_vest_amount = int(shares_per_quarter)
    else:
        # Monthly vesting
        shares_per_month = total_shares / vesting_months
        vested_shares = min(total_shares, int(months_since_grant * shares_per_month))

        # Next vest date is the next month
        next_vest_date = grant_date + relativedelta(months=months_since_grant + 1)
        next_vest_amount = int(shares_per_month)

    vesting_percent = (vested_shares / total_shares) * 100 if total_shares > 0 else 0

    return {
        'vested_shares': vested_shares,
        'unvested_shares': total_shares - vested_shares,
        'vesting_percent': round(vesting_percent, 1),
        'next_vest_date': next_vest_date.strftime('%Y-%m-%d') if next_vest_date < fully_vested_date else None,
        'next_vest_amount': next_vest_amount if next_vest_date < fully_vested_date else 0,
        'fully_vested_date': fully_vested_date.strftime('%Y-%m-%d'),
        'cliff_passed': True,
        'cliff_date': cliff_date.strftime('%Y-%m-%d')
    }


def calculate_tax_impact(gain, tax_treatment):
    """Calculate estimated tax based on Israel tax treatment."""
    tax_rates = {
        '102_capital': 0.25,
        '102_regular': 0.47,  # Assume high marginal rate
        '3i': 0.47,
    }
    rate = tax_rates.get(tax_treatment, 0.25)
    estimated_tax = max(0, gain * rate)
    return {
        'tax_rate': rate,
        'estimated_tax': round(estimated_tax, 2),
        'net_after_tax': round(gain - estimated_tax, 2)
    }


def fetch_single_stock(symbol, name):
    """Fetch a single stock quote using fetch_quote (handles crypto, TLV, US stocks)."""
    try:
        quote = fetch_quote(symbol)
        if not quote or not quote.get("price"):
            return None

        return {
            "symbol": symbol,
            "name": name,
            "price": quote["price"],
            "change": quote.get("change", 0),
            "change_pct": quote.get("change_pct", 0),
            "volume": "N/A",
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")
        return None


DIVIDEND_CACHE_HOURS = 24 * 7  # Refresh dividends older than 7 days (dividends don't change often)


def fetch_dividend_info(symbol):
    """Fetch dividend information for a stock from Finnhub API."""
    if not FINNHUB_API_KEY:
        return None

    # Skip crypto symbols - they don't have dividends
    if symbol.endswith("-USD") or "BTC" in symbol or "ETH" in symbol:
        return None

    try:
        # Use Finnhub's metric endpoint which includes dividend data
        url = f"https://finnhub.io/api/v1/stock/metric?symbol={symbol}&metric=all&token={FINNHUB_API_KEY}"
        response = requests.get(url, timeout=5)
        finnhub_tracker.record_call(success=response.ok)

        if not response.ok:
            return None

        data = response.json()
        metric = data.get("metric", {})

        # Use indicated annual yield, but fallback to TTM yield if indicated is 0
        # Some stocks (like JPM) have 0 for dividendYieldIndicatedAnnual but valid currentDividendYieldTTM
        dividend_yield = metric.get("dividendYieldIndicatedAnnual", 0) or 0
        if dividend_yield == 0:
            dividend_yield = metric.get("currentDividendYieldTTM", 0) or 0

        # Use annual dividend, but fallback to TTM if annual is missing
        annual_dividend = metric.get("dividendPerShareAnnual", 0) or 0
        if annual_dividend == 0:
            annual_dividend = metric.get("dividendPerShareTTM", 0) or 0

        dividend_growth_5y = metric.get("dividendGrowthRate5Y", 0) or 0
        payout_ratio = metric.get("payoutRatioAnnual", 0) or metric.get("payoutRatioTTM", 0) or 0

        # Determine dividend frequency based on yield
        # Most US stocks pay quarterly, some monthly, some annually
        dividend_frequency = "quarterly" if dividend_yield > 0 else None

        # Cache in database
        with get_db() as conn:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO stock_dividends (symbol, dividend_yield, annual_dividend, dividend_frequency, updated_at)
                    VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (symbol) DO UPDATE SET
                        dividend_yield = EXCLUDED.dividend_yield,
                        annual_dividend = EXCLUDED.annual_dividend,
                        dividend_frequency = EXCLUDED.dividend_frequency,
                        updated_at = CURRENT_TIMESTAMP
                """, (symbol, dividend_yield, annual_dividend, dividend_frequency))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO stock_dividends
                    (symbol, dividend_yield, annual_dividend, dividend_frequency, updated_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (symbol, dividend_yield, annual_dividend, dividend_frequency))
            conn.commit()

        return {
            "symbol": symbol,
            "dividend_yield": dividend_yield,
            "annual_dividend": annual_dividend,
            "dividend_frequency": dividend_frequency,
            "dividend_growth_5y": dividend_growth_5y,
            "payout_ratio": payout_ratio
        }
    except Exception as e:
        print(f"Error fetching dividend for {symbol}: {e}")
        return None


def get_cached_dividends(symbols, fetch_missing=True):
    """Get cached dividend info for multiple symbols.

    If fetch_missing=True, will fetch dividends for:
    - Symbols not in the cache
    - Symbols with stale data (older than DIVIDEND_CACHE_HOURS)

    This ensures all users see dividend data regardless of who added the stock first.
    """
    if not symbols:
        return {}

    # Filter to only stocks that could have dividends (not crypto)
    eligible_symbols = [s for s in symbols if not s.endswith("-USD") and "BTC" not in s and "ETH" not in s]

    dividends = {}
    symbols_to_fetch = []

    with get_db() as conn:
        placeholders = ','.join(['%s' if USE_POSTGRES else '?' for _ in eligible_symbols]) if eligible_symbols else "''"

        if eligible_symbols:
            if USE_POSTGRES:
                rows = conn.execute(f"""
                    SELECT symbol, dividend_yield, annual_dividend, dividend_frequency,
                           last_dividend_date, last_dividend_amount, updated_at
                    FROM stock_dividends
                    WHERE symbol IN ({placeholders})
                """, tuple(eligible_symbols)).fetchall()
            else:
                rows = conn.execute(f"""
                    SELECT symbol, dividend_yield, annual_dividend, dividend_frequency,
                           last_dividend_date, last_dividend_amount, updated_at
                    FROM stock_dividends
                    WHERE symbol IN ({placeholders})
                """, eligible_symbols).fetchall()

            cached_symbols = set()
            stale_threshold = datetime.now() - timedelta(hours=DIVIDEND_CACHE_HOURS)

            for row in rows:
                symbol = row["symbol"]
                cached_symbols.add(symbol)

                # Check if data is stale
                updated_at = row["updated_at"]
                if updated_at:
                    if isinstance(updated_at, str):
                        try:
                            updated_at = datetime.fromisoformat(updated_at.replace('Z', '+00:00'))
                        except:
                            updated_at = datetime.now()

                    if updated_at < stale_threshold:
                        symbols_to_fetch.append(symbol)

                dividends[symbol] = {
                    "dividend_yield": row["dividend_yield"] or 0,
                    "annual_dividend": row["annual_dividend"] or 0,
                    "dividend_frequency": row["dividend_frequency"],
                    "last_dividend_date": row["last_dividend_date"],
                    "last_dividend_amount": row["last_dividend_amount"]
                }

            # Find missing symbols
            missing_symbols = [s for s in eligible_symbols if s not in cached_symbols]
            symbols_to_fetch.extend(missing_symbols)

    # Fetch missing/stale dividends
    if fetch_missing and symbols_to_fetch:
        # Limit to prevent too many API calls
        symbols_to_fetch = list(set(symbols_to_fetch))[:20]

        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_dividend_info, sym): sym for sym in symbols_to_fetch}
            for future in as_completed(futures, timeout=15):
                symbol = futures[future]
                try:
                    div = future.result()
                    if div:
                        dividends[symbol] = {
                            "dividend_yield": div.get("dividend_yield", 0),
                            "annual_dividend": div.get("annual_dividend", 0),
                            "dividend_frequency": div.get("dividend_frequency"),
                            "last_dividend_date": None,
                            "last_dividend_amount": None
                        }
                except Exception:
                    pass  # Silently skip failures

    return dividends


def fetch_and_cache_dividends(symbols):
    """Fetch and cache dividend data for symbols (stocks only, not crypto)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Filter to only stocks (no crypto)
    stock_symbols = [s for s in symbols if not s.endswith("-USD") and "BTC" not in s and "ETH" not in s]

    if not stock_symbols:
        return

    cached_count = 0
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fetch_dividend_info, sym): sym for sym in stock_symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                div = future.result()
                if div:
                    cached_count += 1
            except Exception as e:
                print(f"Error caching dividend for {symbol}: {e}")

    if cached_count > 0:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] Cached {cached_count} dividend records")


def refresh_all_dividends():
    """Refresh dividend data for all unique stocks across all users.

    Called every 24 hours by the background fetcher to ensure dividends stay fresh.
    """
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Starting full dividend refresh...")

    # Get all unique stocks from all users' portfolios (exclude crypto)
    with get_db() as conn:
        rows = conn.execute("""
            SELECT DISTINCT symbol FROM portfolio
            WHERE symbol NOT LIKE '%-USD'
        """).fetchall()

    symbols = [row['symbol'] if isinstance(row, dict) else row[0] for row in rows]

    if not symbols:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] No stocks to refresh dividends")
        return

    print(f"[{datetime.now().strftime('%H:%M:%S')}] Refreshing dividends for {len(symbols)} unique stocks")
    fetch_and_cache_dividends(symbols)
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Dividend refresh complete")


def fetch_stock_data():
    """Fetch current stock data for all portfolio symbols (parallel)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Get all unique symbols from user portfolios (dynamic, not hardcoded)
    with get_db() as conn:
        rows = conn.execute("SELECT DISTINCT symbol, name FROM portfolio").fetchall()
        portfolio_symbols = {row["symbol"]: row["name"] for row in rows}

    # Merge with default STOCKS for backwards compatibility
    all_symbols = {**STOCKS, **portfolio_symbols}

    if not all_symbols:
        return []

    data = []
    # Fetch all stocks in parallel (max 8 concurrent)
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(fetch_single_stock, symbol, name): symbol
            for symbol, name in all_symbols.items()
        }
        for future in as_completed(futures):
            result = future.result()
            if result:
                data.append(result)

    return data


def save_stock_data(data):
    """Save stock data to the database."""
    if not data:
        return

    with get_db() as conn:
        for stock in data:
            conn.execute("""
                INSERT INTO stock_history (symbol, name, price, change, change_pct, volume)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (stock["symbol"], stock["name"], stock["price"],
                  stock["change"], stock["change_pct"], stock["volume"]))
        conn.commit()
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Saved {len(data)} stock records to database")

    # Also fetch and cache analyst recommendations for US stocks
    fetch_and_cache_recommendations([s["symbol"] for s in data])


def fetch_and_cache_recommendations(symbols):
    """Fetch and cache analyst recommendations for symbols (US stocks only)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Filter to only US stocks (no crypto, no TLV)
    us_symbols = [s for s in symbols if not s.endswith("-USD") and not s.endswith(".TA")]

    if not us_symbols:
        return

    cached_count = 0
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fetch_analyst_recommendation, sym): sym for sym in us_symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                rec = future.result()
                if rec:
                    cache_analyst_recommendation(symbol, rec)
                    cached_count += 1
            except Exception as e:
                print(f"Error caching recommendation for {symbol}: {e}")

    if cached_count > 0:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] Cached {cached_count} analyst recommendations")


def refresh_all_recommendations():
    """Refresh analyst recommendations for all unique US stocks across all users.

    Called every 12 hours by the background fetcher to ensure recommendations stay fresh.
    """
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Starting full recommendation refresh...")

    # Get all unique US stocks from all users' portfolios
    with get_db() as conn:
        rows = conn.execute("""
            SELECT DISTINCT symbol FROM portfolio
            WHERE symbol NOT LIKE '%-USD' AND symbol NOT LIKE '%.TA'
        """).fetchall()

    symbols = [row['symbol'] if isinstance(row, dict) else row[0] for row in rows]

    if not symbols:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] No US stocks to refresh")
        return

    print(f"[{datetime.now().strftime('%H:%M:%S')}] Refreshing recommendations for {len(symbols)} unique stocks")
    fetch_and_cache_recommendations(symbols)
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Recommendation refresh complete")


def get_latest_stocks():
    """Get the most recent stock data from database."""
    with get_db() as conn:
        # Get the latest record for each symbol
        rows = conn.execute("""
            SELECT symbol, name, price, change, change_pct, volume, fetched_at
            FROM stock_history
            WHERE (symbol, fetched_at) IN (
                SELECT symbol, MAX(fetched_at)
                FROM stock_history
                GROUP BY symbol
            )
            ORDER BY symbol
        """).fetchall()

        if not rows:
            return None

        return [
            {
                "symbol": row["symbol"],
                "name": row["name"],
                "price": row["price"] if row["price"] else "N/A",
                "change": row["change"],
                "change_pct": row["change_pct"],
                "volume": row["volume"],
                "fetched_at": row["fetched_at"],
            }
            for row in rows
        ]


def get_stock_history(symbol, limit=50):
    """Get historical data for a specific stock."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT price, change, change_pct, fetched_at
            FROM stock_history
            WHERE symbol = ?
            ORDER BY fetched_at DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

        return [dict(row) for row in rows]


def get_cached_quotes(symbols):
    """Get the most recent cached quotes for multiple symbols from stock_history.
    This is much faster than making live API calls.
    Returns a dict of {symbol: {price, change, change_pct}} or None if no cache.
    """
    if not symbols:
        return {}

    quotes = {}
    with get_db() as conn:
        # Get the latest price for each symbol using a single efficient query
        placeholders = ','.join(['?' for _ in symbols])
        rows = conn.execute(f"""
            SELECT sh.symbol, sh.price, sh.change, sh.change_pct, sh.fetched_at
            FROM stock_history sh
            INNER JOIN (
                SELECT symbol, MAX(fetched_at) as max_time
                FROM stock_history
                WHERE symbol IN ({placeholders})
                GROUP BY symbol
            ) latest ON sh.symbol = latest.symbol AND sh.fetched_at = latest.max_time
        """, symbols).fetchall()

        for row in rows:
            quotes[row["symbol"]] = {
                "price": row["price"],
                "change": row["change"],
                "change_pct": row["change_pct"],
                "cached_at": row["fetched_at"]
            }

    return quotes


def get_cached_market_data(symbols):
    """Get cached market data (P/E, market cap, etc.) for multiple symbols from company_market_data.
    Returns a dict of {symbol: {market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps, revenue, sector, industry}}.
    """
    if not symbols:
        return {}

    market_data = {}
    with get_db() as conn:
        if USE_POSTGRES:
            placeholders = ','.join(['%s' for _ in symbols])
            rows = conn.execute(f"""
                SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                       revenue, sector, industry
                FROM company_market_data
                WHERE symbol IN ({placeholders})
            """, tuple(symbols)).fetchall()
        else:
            placeholders = ','.join(['?' for _ in symbols])
            rows = conn.execute(f"""
                SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                       revenue, sector, industry
                FROM company_market_data
                WHERE symbol IN ({placeholders})
            """, symbols).fetchall()

        for row in rows:
            market_data[row["symbol"]] = {
                "market_cap": row["market_cap"],
                "pe_ratio": row["pe_ratio"],
                "forward_pe": row["forward_pe"],
                "ps_ratio": row["ps_ratio"],
                "forward_ps": row["forward_ps"],
                "revenue": row["revenue"],
                "sector": row["sector"],
                "industry": row["industry"]
            }

    return market_data


# ========== PORTFOLIO SNAPSHOT FUNCTIONS ==========

def calculate_portfolio_value(user_id=1):
    """Calculate current portfolio value for a user (stocks + real estate)."""
    import json

    # Get stock holdings
    with get_db() as conn:
        rows = conn.execute("""
            SELECT p.id, p.symbol, p.name, p.quantity, p.purchase_price,
                   p.category_id, c.name as category_name
            FROM portfolio p
            LEFT JOIN portfolio_categories c ON p.category_id = c.id
            WHERE p.user_id = ?
        """, (user_id,)).fetchall()

        # Get real estate
        re_rows = conn.execute("""
            SELECT id, name, purchase_price, current_value
            FROM real_estate
            WHERE user_id = ?
        """, (user_id,)).fetchall()

    holdings = []
    stocks_value = 0
    stocks_cost = 0

    # Fetch all quotes in parallel
    from concurrent.futures import ThreadPoolExecutor, as_completed

    items = [dict(row) for row in rows]
    quotes = {}

    if items:
        with ThreadPoolExecutor(max_workers=10) as executor:
            future_to_symbol = {
                executor.submit(fetch_quote, item['symbol']): item['symbol']
                for item in items
            }
            for future in as_completed(future_to_symbol):
                symbol = future_to_symbol[future]
                quotes[symbol] = future.result()

    for item in items:
        quote = quotes.get(item['symbol'])

        if quote and quote["price"]:
            current_price = quote["price"]
            market_value = current_price * item["quantity"]
            cost_basis = (item["purchase_price"] or 0) * item["quantity"]

            holdings.append({
                "type": "stock",
                "symbol": item["symbol"],
                "name": item["name"],
                "quantity": item["quantity"],
                "price": current_price,
                "market_value": round(market_value, 2),
                "cost_basis": round(cost_basis, 2),
                "category": item["category_name"]
            })

            stocks_value += market_value
            stocks_cost += cost_basis
        else:
            print(f"Could not fetch price for {item['symbol']}")

    # Calculate real estate totals
    real_estate_value = 0
    real_estate_cost = 0
    for re in re_rows:
        real_estate_value += re["current_value"] or 0
        real_estate_cost += re["purchase_price"] or 0
        holdings.append({
            "type": "real_estate",
            "name": re["name"],
            "market_value": re["current_value"] or 0,
            "cost_basis": re["purchase_price"] or 0
        })

    total_value = stocks_value + real_estate_value
    total_cost = stocks_cost + real_estate_cost
    total_gain = total_value - total_cost
    total_gain_pct = (total_gain / total_cost * 100) if total_cost else 0

    if not holdings:
        return None

    return {
        "total_value": round(total_value, 2),
        "total_cost": round(total_cost, 2),
        "total_gain": round(total_gain, 2),
        "total_gain_pct": round(total_gain_pct, 2),
        "holdings_count": len(holdings),
        "stocks_value": round(stocks_value, 2),
        "real_estate_value": round(real_estate_value, 2),
        "holdings": holdings
    }


def save_portfolio_snapshot(user_id=1):
    """Save a snapshot of the portfolio value."""
    import json

    portfolio_data = calculate_portfolio_value(user_id)
    if not portfolio_data or portfolio_data["holdings_count"] == 0:
        return False

    with get_db() as conn:
        conn.execute("""
            INSERT INTO portfolio_snapshots
            (user_id, total_value, total_cost, total_gain, total_gain_pct, holdings_count, stocks_value, real_estate_value, snapshot_data)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            portfolio_data["total_value"],
            portfolio_data["total_cost"],
            portfolio_data["total_gain"],
            portfolio_data["total_gain_pct"],
            portfolio_data["holdings_count"],
            portfolio_data.get("stocks_value", 0),
            portfolio_data.get("real_estate_value", 0),
            json.dumps(portfolio_data["holdings"])
        ))
        conn.commit()

    print(f"[{datetime.now().strftime('%H:%M:%S')}] Saved portfolio snapshot: ${portfolio_data['total_value']:,.2f} (Stocks: ${portfolio_data.get('stocks_value', 0):,.2f}, Real Estate: ${portfolio_data.get('real_estate_value', 0):,.2f})")
    return True


# Background data fetcher
class DataFetcher:
    def __init__(self):
        self.fetch_count = 0
        self.snapshot_count = 0
        self.running = False
        self.thread = None
        self.interval = 180  # Default: 3 minutes
        self.initial_interval = 10  # For first 2 fetches
        self.initial_fetches = 2
        self.paused = False
        self.wake_event = threading.Event()  # Used to interrupt sleep on interval change
        self.last_fetch_time = None
        self.next_fetch_time = None
        self.last_fetch_duration = 0  # Track how long fetches take
        self.last_cycle_start = None

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        print("Background data fetcher started")

    def set_interval(self, seconds: int):
        """Update the fetch interval. Takes effect after current sleep."""
        old_interval = self.interval
        self.interval = max(10, min(seconds, 3600))  # Clamp between 10s and 1 hour
        print(f"Fetch interval changed: {old_interval}s -> {self.interval}s")
        # Wake up the thread to apply new interval immediately
        self.wake_event.set()

    def set_paused(self, paused: bool):
        """Pause or resume fetching."""
        self.paused = paused
        if not paused:
            self.wake_event.set()  # Wake up if resuming
        print(f"Data fetcher {'paused' if paused else 'resumed'}")

    def trigger_fetch(self):
        """Trigger an immediate fetch."""
        self.wake_event.set()

    def get_status(self):
        """Get current fetcher status."""
        now = time.time()
        time_until_next = 0
        if self.next_fetch_time and self.next_fetch_time > now:
            time_until_next = self.next_fetch_time - now

        return {
            "running": self.running,
            "paused": self.paused,
            "interval": self.interval,
            "fetch_count": self.fetch_count,
            "snapshot_count": self.snapshot_count,
            "last_fetch_time": self.last_fetch_time,
            "last_fetch_duration": round(self.last_fetch_duration, 1),
            "seconds_until_next_fetch": round(time_until_next, 1),
            "in_initial_phase": self.fetch_count < self.initial_fetches
        }

    def _run(self):
        last_recommendation_refresh = 0  # Track when we last did a full recommendation refresh
        last_dividend_refresh = 0  # Track when we last did a full dividend refresh

        while self.running:
            if not self.paused:
                # Track fetch start time
                self.last_cycle_start = time.time()

                # Fetch and save stock data
                self.last_fetch_time = time.time()
                data = fetch_stock_data()
                if data:
                    save_stock_data(data)
                    self.fetch_count += 1

                # Save portfolio snapshot for ALL active users
                try:
                    with get_db() as conn:
                        users = conn.execute("SELECT id FROM users WHERE is_active = 1").fetchall()
                        for user_row in users:
                            user_id = user_row['id'] if isinstance(user_row, dict) else user_row[0]
                            if save_portfolio_snapshot(user_id=user_id):
                                self.snapshot_count += 1
                except Exception as e:
                    print(f"Error saving snapshots for users: {e}")

                # Every 12 hours, refresh all analyst recommendations
                hours_since_rec_refresh = (time.time() - last_recommendation_refresh) / 3600
                if hours_since_rec_refresh >= 12:
                    try:
                        refresh_all_recommendations()
                        last_recommendation_refresh = time.time()
                    except Exception as e:
                        print(f"Error refreshing recommendations: {e}")

                # Every 24 hours, refresh all dividend data
                hours_since_div_refresh = (time.time() - last_dividend_refresh) / 3600
                if hours_since_div_refresh >= 24:
                    try:
                        refresh_all_dividends()
                        last_dividend_refresh = time.time()
                    except Exception as e:
                        print(f"Error refreshing dividends: {e}")

                # Track how long the fetch cycle took
                self.last_fetch_duration = time.time() - self.last_cycle_start

            # Determine next interval: initial_interval for first N fetches, then regular interval
            if self.fetch_count < self.initial_fetches:
                current_interval = self.initial_interval
                print(f"Next fetch in {current_interval}s (initial {self.fetch_count}/{self.initial_fetches}) | Last fetch took {self.last_fetch_duration:.1f}s")
            else:
                current_interval = self.interval
                print(f"Next fetch in {current_interval}s | Last fetch took {self.last_fetch_duration:.1f}s")

            # Calculate next fetch time
            self.next_fetch_time = time.time() + current_interval

            # Use event-based waiting so we can interrupt on interval change
            self.wake_event.clear()
            self.wake_event.wait(timeout=current_interval)

    def stop(self):
        self.running = False
        self.wake_event.set()  # Wake up thread to exit


fetcher = DataFetcher()


@app.on_event("startup")
async def startup_event():
    """Initialize database and start background fetcher on app startup."""
    init_db()
    init_crypto_symbols()
    init_tlv_symbols()
    fetcher.start()


@app.on_event("shutdown")
async def shutdown_event():
    """Stop background fetcher on app shutdown."""
    fetcher.stop()


@app.get("/health")
async def health_check():
    """Health check endpoint for load balancers and container orchestration."""
    try:
        with get_db() as conn:
            conn.execute("SELECT 1").fetchone()
        db_status = "healthy"
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    return {
        "status": "healthy" if db_status == "healthy" else "degraded",
        "database": db_status,
        "database_type": "postgresql" if USE_POSTGRES else "sqlite"
    }


def _resolve_demo_destination(target_path: str = "") -> str:
    """Map demo URL suffixes to safe in-app destinations."""
    normalized = (target_path or "").strip("/")
    if normalized in ("", "dashboard", "home"):
        return "/"

    allowed_paths = {
        "portfolio",
        "real-estate",
        "liabilities",
        "income",
        "expenses",
        "journal",
        "settings",
        "employee-equity",
    }
    return f"/{normalized}" if normalized in allowed_paths else "/"


@app.get("/demo", include_in_schema=False)
@app.get(DEMO_ENTRY_PATH, include_in_schema=False)
@app.get(f"{DEMO_ENTRY_PATH}" + "/{target_path:path}", include_in_schema=False)
async def demo_login(target_path: str = ""):
    """Public entrypoint that resets and signs into the curated demo account."""
    user_id = ensure_demo_account_seeded()
    token = create_session(user_id)
    update_last_login(user_id)

    response = RedirectResponse(url=_resolve_demo_destination(target_path), status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
        samesite="lax"
    )
    response.delete_cookie(key=SHADOW_COOKIE_NAME, path="/", samesite="lax")
    return response


# ========== AUTH ROUTES ==========

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = "/"):
    """Render the login page."""
    user = await get_current_user(request)
    if user:
        return RedirectResponse(url=next, status_code=302)
    return templates.TemplateResponse("login.html", {
        "request": request,
        "next": next,
        "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
        "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
    })


@app.get("/signup", response_class=HTMLResponse)
async def signup_page(request: Request):
    """Redirect to login page with signup tab active."""
    user = await get_current_user(request)
    if user:
        return RedirectResponse(url="/", status_code=302)
    return RedirectResponse(url="/login#signup", status_code=302)


@app.post("/auth/register")
async def auth_register(request: Request):
    """Register a new user with email/password."""
    form = await request.form()
    email = form.get("email", "").strip().lower()
    password = form.get("password", "")
    display_name = form.get("display_name", "").strip()

    # Validation
    if not email or not password or not display_name:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": "All fields are required",
            "show_signup": True,
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    if len(password) < 8:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": "Password must be at least 8 characters",
            "show_signup": True,
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    # Check if email already exists
    existing = get_user_by_email(email)
    if existing:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": "An account with this email already exists",
            "show_signup": True,
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    # Create user
    try:
        # Use email as username (sanitized)
        username = email.replace("@", "_at_").replace(".", "_")
        password_hash = hash_password(password)
        user_id = create_user_account(
            username=username,
            email=email,
            display_name=display_name,
            password_hash=password_hash,
            email_verified=True  # Auto-verify for now (no email service)
        )

        # Send admin notification about new user
        send_new_user_notification(email, display_name)

        # Auto-login after registration
        token = create_session(user_id)
        update_last_login(user_id)

        response = RedirectResponse(url="/", status_code=302)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
            samesite="lax"
        )
        return response

    except Exception as e:
        print(f"Registration error: {e}")
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": "Failed to create account. Please try again.",
            "show_signup": True,
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })


@app.post("/auth/login")
async def auth_login(request: Request):
    """Authenticate user with email/password."""
    form = await request.form()
    email = form.get("email", "").strip().lower()
    password = form.get("password", "")
    next_url = form.get("next", "/")

    # Get user
    user = get_user_by_email(email)

    if not user or not user.get('password_hash'):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": next_url,
            "error": "Invalid email or password",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    if not verify_password(password, user['password_hash']):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": next_url,
            "error": "Invalid email or password",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    if not user.get('is_active'):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": next_url,
            "error": "Your account has been deactivated",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    # Create session
    token = create_session(user['id'])
    update_last_login(user['id'])

    response = RedirectResponse(url=next_url, status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
        samesite="lax"
    )
    return response


@app.post("/auth/logout")
async def auth_logout(request: Request):
    """Log out the current user."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        revoke_session(token)

    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie(SESSION_COOKIE_NAME)
    # Also clear shadow cookie if present
    response.delete_cookie(key=SHADOW_COOKIE_NAME, path="/", samesite="lax")
    return response


# =============================================================================
# JSON API Auth Endpoints (for mobile apps)
# =============================================================================

@app.post("/api/auth/login")
async def api_auth_login(request: Request):
    """JSON API: Authenticate user with email/password."""
    try:
        data = await request.json()
    except:
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON"})

    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    if not email or not password:
        return JSONResponse(status_code=400, content={"success": False, "message": "Email and password required"})

    # Get user
    user = get_user_by_email(email)

    if not user or not user.get('password_hash'):
        return JSONResponse(status_code=401, content={"success": False, "message": "Invalid email or password"})

    if not verify_password(password, user['password_hash']):
        return JSONResponse(status_code=401, content={"success": False, "message": "Invalid email or password"})

    if not user.get('is_active'):
        return JSONResponse(status_code=401, content={"success": False, "message": "Your account has been deactivated"})

    # Create session
    token = create_session(user['id'])
    update_last_login(user['id'])

    # Build user response
    created_at = user.get('created_at')
    if created_at and hasattr(created_at, 'isoformat'):
        created_at = created_at.isoformat()

    user_data = {
        "id": user['id'],
        "email": user['email'],
        "display_name": user.get('display_name'),
        "avatar_url": user.get('avatar_url'),
        "created_at": str(created_at) if created_at else None
    }

    response = JSONResponse(content={"success": True, "user": user_data, "message": "Login successful"})
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
        samesite="lax"
    )
    return response


@app.post("/api/auth/signup")
async def api_auth_signup(request: Request):
    """JSON API: Register a new user."""
    try:
        data = await request.json()
    except:
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON"})

    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    display_name = data.get("display_name", "").strip() or None

    if not email or not password:
        return JSONResponse(status_code=400, content={"success": False, "message": "Email and password required"})

    if len(password) < 8:
        return JSONResponse(status_code=400, content={"success": False, "message": "Password must be at least 8 characters"})

    # Check if email already exists
    existing = get_user_by_email(email)
    if existing:
        return JSONResponse(status_code=400, content={"success": False, "message": "Email already registered"})

    # Create user
    password_hash = hash_password(password)
    try:
        user_id = create_user(email, password_hash, display_name)

        # Auto-login after registration
        token = create_session(user_id)
        update_last_login(user_id)

        user_data = {
            "id": user_id,
            "email": email,
            "display_name": display_name,
            "avatar_url": None,
            "created_at": None
        }

        response = JSONResponse(content={"success": True, "user": user_data, "message": "Account created successfully"})
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
            samesite="lax"
        )
        return response
    except Exception as e:
        return JSONResponse(status_code=500, content={"success": False, "message": f"Registration failed: {str(e)}"})


@app.post("/api/auth/logout")
async def api_auth_logout(request: Request):
    """JSON API: Log out the current user."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        revoke_session(token)

    response = JSONResponse(content={"success": True, "message": "Logged out successfully"})
    response.delete_cookie(SESSION_COOKIE_NAME)
    response.delete_cookie(key=SHADOW_COOKIE_NAME, path="/", samesite="lax")
    return response


@app.get("/api/auth/me")
async def api_auth_me(request: Request):
    """JSON API: Get current authenticated user."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return JSONResponse(status_code=401, content={"error": "Not authenticated"})

    user = get_session_user(token)
    if not user:
        return JSONResponse(status_code=401, content={"error": "Session expired"})

    created_at = user.get('created_at')
    if created_at and hasattr(created_at, 'isoformat'):
        created_at = created_at.isoformat()

    return {
        "id": user['id'],
        "email": user['email'],
        "display_name": user.get('display_name'),
        "avatar_url": user.get('avatar_url'),
        "created_at": str(created_at) if created_at else None
    }


@app.get("/auth/verify/{token}")
async def auth_verify_email(request: Request, token: str):
    """Verify email address from link."""
    user_id = verify_email_token(token)

    if user_id:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": "/",
            "message": "Email verified successfully! You can now log in.",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })
    else:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": "/",
            "error": "Invalid or expired verification link. Please request a new one.",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })


@app.get("/auth/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    """Render the forgot password page."""
    return templates.TemplateResponse("forgot-password.html", {"request": request})


@app.post("/auth/forgot-password")
async def forgot_password_submit(request: Request):
    """Handle forgot password form submission."""
    form = await request.form()
    email = form.get("email", "").strip().lower()

    # Always show success to prevent email enumeration
    user = get_user_by_email(email)
    if user and user.get('email_verified'):
        token = set_reset_token(user['id'])
        send_reset_email(email, token, user.get('display_name', 'User'))

    return templates.TemplateResponse("forgot-password.html", {
        "request": request,
        "message": "If an account with that email exists, we've sent password reset instructions."
    })


@app.get("/auth/reset-password/{token}", response_class=HTMLResponse)
async def reset_password_page(request: Request, token: str):
    """Render the reset password page."""
    user_id = verify_reset_token(token)
    if not user_id:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": "/",
            "error": "Invalid or expired reset link. Please request a new one.",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    return templates.TemplateResponse("reset-password.html", {
        "request": request,
        "token": token
    })


@app.post("/auth/reset-password/{token}")
async def reset_password_submit(request: Request, token: str):
    """Handle password reset form submission."""
    user_id = verify_reset_token(token)
    if not user_id:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "next": "/",
            "error": "Invalid or expired reset link. Please request a new one.",
            "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "facebook_enabled": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)
        })

    form = await request.form()
    password = form.get("password", "")
    confirm = form.get("confirm_password", "")

    if len(password) < 8:
        return templates.TemplateResponse("reset-password.html", {
            "request": request,
            "token": token,
            "error": "Password must be at least 8 characters"
        })

    if password != confirm:
        return templates.TemplateResponse("reset-password.html", {
            "request": request,
            "token": token,
            "error": "Passwords do not match"
        })

    reset_password(user_id, password)

    return templates.TemplateResponse("login.html", {
        "request": request,
        "next": "/",
        "message": "Password reset successfully! You can now log in.",
        "google_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)
    })


@app.get("/auth/google")
async def auth_google(request: Request, next: str = "/", source: str = "web"):
    """Redirect to Google OAuth."""
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        return RedirectResponse(url="/login?error=Google+OAuth+not+configured", status_code=302)

    # Encode source into state so callback knows where to redirect
    state = f"{secrets.token_urlsafe(16)}:{source}"

    # Build Google OAuth URL
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": f"{BASE_URL}/auth/google/callback",
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "offline",
        "prompt": "select_account"
    }
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    return RedirectResponse(url=auth_url, status_code=302)


@app.get("/auth/google/callback")
async def auth_google_callback(request: Request, code: str = None, error: str = None, state: str = ""):
    """Handle Google OAuth callback."""
    # Parse source from state
    source = "web"
    if ":" in state:
        source = state.split(":", 1)[1]

    def error_redirect(msg: str):
        if source == "ios":
            return RedirectResponse(url=f"wealthos://auth/callback?success=false&error={msg}", status_code=302)
        return RedirectResponse(url=f"/login?error={msg}", status_code=302)

    if error:
        return error_redirect(error)

    if not code:
        return error_redirect("No+authorization+code")

    try:
        # Exchange code for tokens
        async with httpx.AsyncClient() as client:
            token_response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": GOOGLE_CLIENT_ID,
                    "client_secret": GOOGLE_CLIENT_SECRET,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": f"{BASE_URL}/auth/google/callback"
                }
            )

            if token_response.status_code != 200:
                print(f"Token exchange failed: {token_response.text}")
                return error_redirect("OAuth+failed")

            tokens = token_response.json()
            access_token = tokens.get("access_token")

            # Get user info
            userinfo_response = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"}
            )

            if userinfo_response.status_code != 200:
                return error_redirect("Failed+to+get+user+info")

            userinfo = userinfo_response.json()
            google_id = userinfo.get("id")
            email = userinfo.get("email", "").lower()
            name = userinfo.get("name", "")
            picture = userinfo.get("picture")

            # Check if user exists by Google ID
            user = get_user_by_google_id(google_id)

            if not user:
                # Check if user exists by email
                user = get_user_by_email(email)

                if user:
                    # Link Google ID to existing account
                    placeholder = "%s" if USE_POSTGRES else "?"
                    with get_db() as conn:
                        conn.execute(f"""
                            UPDATE users SET google_id = {placeholder}, avatar_url = {placeholder}, email_verified = 1
                            WHERE id = {placeholder}
                        """, (google_id, picture, user['id']))
                        conn.commit()
                else:
                    # Create new user
                    username = email.replace("@", "_at_").replace(".", "_")
                    user_id = create_user_account(
                        username=username,
                        email=email,
                        display_name=name,
                        google_id=google_id,
                        avatar_url=picture,
                        email_verified=True
                    )
                    user = {"id": user_id}
                    send_new_user_notification(email, name)

            # Create session
            token = create_session(user['id'])
            update_last_login(user['id'])

            # iOS: redirect to app with token
            if source == "ios":
                return RedirectResponse(
                    url=f"wealthos://auth/callback?token={token}&success=true",
                    status_code=302
                )

            # Web: set cookie and redirect
            response = RedirectResponse(url="/", status_code=302)
            response.set_cookie(
                key=SESSION_COOKIE_NAME,
                value=token,
                httponly=True,
                max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
                samesite="lax"
            )
            return response

    except Exception as e:
        print(f"Google OAuth error: {e}")
        return error_redirect("OAuth+failed")


@app.get("/auth/facebook")
async def auth_facebook(request: Request, source: str = "web"):
    """Redirect to Facebook OAuth."""
    if not FACEBOOK_APP_ID or not FACEBOOK_APP_SECRET:
        return RedirectResponse(url="/login?error=Facebook+OAuth+not+configured", status_code=302)

    # Encode source into state so callback knows where to redirect
    state = f"{secrets.token_urlsafe(16)}:{source}"

    params = {
        "client_id": FACEBOOK_APP_ID,
        "redirect_uri": f"{BASE_URL}/auth/facebook/callback",
        "response_type": "code",
        "scope": "email,public_profile",
        "state": state,
    }
    auth_url = f"https://www.facebook.com/v18.0/dialog/oauth?{urlencode(params)}"
    return RedirectResponse(url=auth_url, status_code=302)


@app.get("/auth/facebook/callback")
async def auth_facebook_callback(request: Request, code: str = None, error: str = None, state: str = ""):
    """Handle Facebook OAuth callback."""
    # Parse source from state
    source = "web"
    if ":" in state:
        source = state.split(":", 1)[1]

    def error_redirect(msg: str):
        if source == "ios":
            return RedirectResponse(url=f"wealthos://auth/callback?success=false&error={msg}", status_code=302)
        return RedirectResponse(url=f"/login?error={msg}", status_code=302)

    if error:
        return error_redirect(error)

    if not code:
        return error_redirect("No+authorization+code")

    try:
        async with httpx.AsyncClient() as client:
            # Exchange code for access token
            token_response = await client.get(
                "https://graph.facebook.com/v18.0/oauth/access_token",
                params={
                    "client_id": FACEBOOK_APP_ID,
                    "client_secret": FACEBOOK_APP_SECRET,
                    "code": code,
                    "redirect_uri": f"{BASE_URL}/auth/facebook/callback"
                }
            )

            if token_response.status_code != 200:
                print(f"Facebook token exchange failed: {token_response.text}")
                return error_redirect("OAuth+failed")

            tokens = token_response.json()
            access_token = tokens.get("access_token")

            # Get user info
            userinfo_response = await client.get(
                "https://graph.facebook.com/me",
                params={
                    "fields": "id,name,email,picture.type(large)",
                    "access_token": access_token
                }
            )

            if userinfo_response.status_code != 200:
                return error_redirect("Failed+to+get+user+info")

            userinfo = userinfo_response.json()
            facebook_id = userinfo.get("id")
            email = (userinfo.get("email") or "").lower()
            name = userinfo.get("name", "")
            picture = userinfo.get("picture", {}).get("data", {}).get("url")

            # Facebook phone-only users may not have an email
            if not email:
                return error_redirect("No+email+associated+with+this+Facebook+account.+Please+sign+up+with+email+first.")

            # Check if user exists by Facebook ID
            user = get_user_by_facebook_id(facebook_id)

            if not user:
                # Check if user exists by email
                user = get_user_by_email(email)

                if user:
                    # Link Facebook ID to existing account
                    placeholder = "%s" if USE_POSTGRES else "?"
                    with get_db() as conn:
                        conn.execute(f"""
                            UPDATE users SET facebook_id = {placeholder}, avatar_url = COALESCE(avatar_url, {placeholder}), email_verified = 1
                            WHERE id = {placeholder}
                        """, (facebook_id, picture, user['id']))
                        conn.commit()
                else:
                    # Create new user
                    username = email.replace("@", "_at_").replace(".", "_")
                    user_id = create_user_account(
                        username=username,
                        email=email,
                        display_name=name,
                        facebook_id=facebook_id,
                        avatar_url=picture,
                        email_verified=True
                    )
                    user = {"id": user_id}
                    send_new_user_notification(email, name)

            # Create session
            token = create_session(user['id'])
            update_last_login(user['id'])

            # iOS: redirect to app with token
            if source == "ios":
                return RedirectResponse(
                    url=f"wealthos://auth/callback?token={token}&success=true",
                    status_code=302
                )

            # Web: set cookie and redirect
            response = RedirectResponse(url="/", status_code=302)
            response.set_cookie(
                key=SESSION_COOKIE_NAME,
                value=token,
                httponly=True,
                max_age=SESSION_EXPIRY_DAYS * 24 * 60 * 60,
                samesite="lax"
            )
            return response

    except Exception as e:
        print(f"Facebook OAuth error: {e}")
        return error_redirect("OAuth+failed")


# ========== MAIN ROUTES ==========

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, user: dict = Depends(require_auth)):
    """Render the master dashboard (main page)."""
    # Redirect new users to onboarding wizard
    if not user.get('onboarding_completed'):
        return RedirectResponse(url="/onboarding", status_code=302)
    return templates.TemplateResponse("dashboard.html", {"request": request, "user": user})


@app.get("/stocks", response_class=HTMLResponse)
async def stocks_page(request: Request, user: dict = Depends(require_auth)):
    """Render the stocks dashboard with chart."""
    stocks = get_latest_stocks() or fetch_stock_data()
    return templates.TemplateResponse("index.html", {"request": request, "stocks": stocks, "user": user})


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, user: dict = Depends(require_auth)):
    """Render the user settings page."""
    return templates.TemplateResponse("settings.html", {"request": request, "user": user})


@app.post("/api/user/settings")
async def update_user_settings(request: Request, user: dict = Depends(require_auth)):
    """Update user settings (theme, etc.)."""
    data = await request.json()
    theme = data.get('theme')

    if theme and theme not in ('dark', 'light'):
        return JSONResponse(status_code=400, content={"success": False, "error": "Invalid theme"})

    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        if theme:
            conn.execute(f"UPDATE users SET theme = {placeholder} WHERE id = {placeholder}", (theme, user['id']))
            conn.commit()

    return {"success": True, "message": "Settings updated"}


@app.post("/api/user/investment-start-date")
async def set_investment_start_date(request: Request, user: dict = Depends(require_auth)):
    """Set the user's investment start date for accurate CAGR calculation."""
    data = await request.json()
    start_date = data.get('start_date')  # Expected format: YYYY-MM-DD

    if not start_date:
        return JSONResponse(status_code=400, content={"success": False, "error": "start_date is required"})

    # Validate date format
    try:
        parsed_date = datetime.strptime(start_date, "%Y-%m-%d")
        # Don't allow future dates
        if parsed_date > datetime.now():
            return JSONResponse(status_code=400, content={"success": False, "error": "Start date cannot be in the future"})
    except ValueError:
        return JSONResponse(status_code=400, content={"success": False, "error": "Invalid date format. Use YYYY-MM-DD"})

    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        conn.execute(f"""
            UPDATE users SET investment_start_date = {placeholder} WHERE id = {placeholder}
        """, (start_date, user['id']))
        conn.commit()

    return {"success": True, "message": "Investment start date updated", "start_date": start_date}


@app.get("/api/user/investment-start-date")
async def get_investment_start_date(user: dict = Depends(require_auth)):
    """Get the user's investment start date."""
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        row = conn.execute(f"""
            SELECT investment_start_date FROM users WHERE id = {placeholder}
        """, (user['id'],)).fetchone()

    start_date = None
    if row and row['investment_start_date']:
        start_date = str(row['investment_start_date'])[:10]

    return {"start_date": start_date}


# ========== ONBOARDING ROUTES ==========

@app.get("/onboarding", response_class=HTMLResponse)
async def onboarding_page(request: Request, user: dict = Depends(require_auth)):
    """Render the FTU onboarding wizard."""
    return templates.TemplateResponse("onboarding.html", {"request": request, "user": user})


@app.get("/api/onboarding/status")
async def get_onboarding_status(user: dict = Depends(require_auth)):
    """Get onboarding status and step completion counts."""
    placeholder = "%s" if USE_POSTGRES else "?"
    user_id = user['id']
    env_id = user.get('environment_id', 1)

    with get_db() as conn:
        # Count items in each category
        income_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM income_sources WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        expenses_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM expenses WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        portfolio_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM portfolio WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        real_estate_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM real_estate WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        liabilities_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM liabilities WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        rsu_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM rsu_grants WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

        options_count = conn.execute(
            f"SELECT COUNT(*) as cnt FROM stock_options WHERE user_id = {placeholder} AND environment_id = {placeholder}",
            (user_id, env_id)
        ).fetchone()

    return {
        "onboarding_completed": bool(user.get('onboarding_completed')),
        "counts": {
            "income": income_count['cnt'] if USE_POSTGRES else income_count[0],
            "expenses": expenses_count['cnt'] if USE_POSTGRES else expenses_count[0],
            "portfolio": portfolio_count['cnt'] if USE_POSTGRES else portfolio_count[0],
            "real_estate": real_estate_count['cnt'] if USE_POSTGRES else real_estate_count[0],
            "liabilities": liabilities_count['cnt'] if USE_POSTGRES else liabilities_count[0],
            "employee_equity": (rsu_count['cnt'] if USE_POSTGRES else rsu_count[0]) + (options_count['cnt'] if USE_POSTGRES else options_count[0])
        }
    }


@app.post("/api/onboarding/complete")
async def complete_onboarding(user: dict = Depends(require_auth)):
    """Mark onboarding as completed."""
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        conn.execute(
            f"UPDATE users SET onboarding_completed = 1 WHERE id = {placeholder}",
            (user['id'],)
        )
        conn.commit()

    return {"success": True, "message": "Onboarding completed"}


@app.post("/api/user/reset-onboarding")
async def reset_onboarding(user: dict = Depends(require_auth)):
    """Reset onboarding to re-trigger FTU wizard."""
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        conn.execute(
            f"UPDATE users SET onboarding_completed = 0 WHERE id = {placeholder}",
            (user['id'],)
        )
        conn.commit()

    return {"success": True, "message": "Onboarding reset"}


@app.post("/api/user/reset-all-data")
async def reset_all_data(request: Request, user: dict = Depends(require_auth)):
    """Delete all user data and reset onboarding (legacy endpoint)."""
    data = await request.json()
    confirmation = data.get('confirmation', '')

    if confirmation != "DELETE ALL MY DATA":
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": "Please type 'DELETE ALL MY DATA' to confirm"}
        )

    placeholder = "%s" if USE_POSTGRES else "?"
    user_id = user['id']

    # Tables to clear — portfolio_lots first (FK to portfolio), then portfolio, then rest
    tables_to_clear = [
        'portfolio_lots',
        'portfolio',
        'portfolio_categories',
        'portfolio_uploads',
        'real_estate',
        'liabilities',
        'income_sources',
        'expenses',
        'journal_entries',
        'rsu_grants',
        'stock_options',
        'portfolio_snapshots',
        'analysis_history',
        'watchlist'
    ]

    with get_db() as conn:
        for table in tables_to_clear:
            try:
                conn.execute(
                    f"DELETE FROM {table} WHERE user_id = {placeholder}",
                    (user_id,)
                )
            except Exception as e:
                print(f"Error clearing {table}: {e}")

        # Reset onboarding status
        conn.execute(
            f"UPDATE users SET onboarding_completed = 0 WHERE id = {placeholder}",
            (user_id,)
        )
        conn.commit()

    return {"success": True, "message": "All data deleted and onboarding reset"}


@app.post("/api/user/reset-data")
async def reset_selected_data(request: Request, user: dict = Depends(require_auth)):
    """Delete selected categories of user data."""
    data = await request.json()
    confirmation = data.get('confirmation', '')
    categories = data.get('categories', [])

    if confirmation != "CONFIRM DELETE":
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": "Please type 'CONFIRM DELETE' to confirm"}
        )

    if not categories:
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": "No categories selected"}
        )

    placeholder = "%s" if USE_POSTGRES else "?"
    user_id = user['id']

    # Map category names to database tables (order matters for FK constraints)
    category_to_tables = {
        'portfolio': ['portfolio_lots', 'portfolio', 'portfolio_categories', 'portfolio_uploads'],
        'real_estate': ['real_estate'],
        'liabilities': ['liabilities'],
        'income_sources': ['income_sources'],
        'expenses': ['expenses'],
        'journal_entries': ['journal_entries'],
        'rsu_stock_options': ['rsu_grants', 'stock_options'],
        'portfolio_snapshots': ['portfolio_snapshots', 'analysis_history']
    }

    # Human-readable category names for response
    category_names = {
        'portfolio': 'Portfolio holdings',
        'real_estate': 'Real estate properties',
        'liabilities': 'Liabilities and debts',
        'income_sources': 'Income sources',
        'expenses': 'Expenses',
        'journal_entries': 'Journal entries',
        'rsu_stock_options': 'RSU grants and stock options',
        'portfolio_snapshots': 'Portfolio snapshots and history'
    }

    deleted_categories = []

    with get_db() as conn:
        for category in categories:
            if category in category_to_tables:
                tables = category_to_tables[category]
                for table in tables:
                    try:
                        conn.execute(
                            f"DELETE FROM {table} WHERE user_id = {placeholder}",
                            (user_id,)
                        )
                    except Exception as e:
                        print(f"Error clearing {table}: {e}")
                deleted_categories.append(category_names.get(category, category))
        conn.commit()

    return {
        "success": True,
        "message": f"Deleted {len(deleted_categories)} categories",
        "deleted_categories": deleted_categories
    }


@app.post("/api/user/delete-account")
async def delete_account(request: Request, user: dict = Depends(require_auth)):
    """Permanently delete user account and all associated data."""
    data = await request.json()
    confirmation = data.get('confirmation', '')

    if confirmation != "DELETE MY ACCOUNT":
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": "Please type 'DELETE MY ACCOUNT' to confirm"}
        )

    placeholder = "%s" if USE_POSTGRES else "?"
    user_id = user['id']

    # Delete ALL user data from every table
    tables_to_clear = [
        'portfolio_lots',
        'portfolio',
        'portfolio_categories',
        'portfolio_uploads',
        'real_estate',
        'liabilities',
        'income_sources',
        'expenses',
        'journal_entries',
        'rsu_grants',
        'stock_options',
        'portfolio_snapshots',
        'analysis_history',
        'watchlist'
    ]

    with get_db() as conn:
        for table in tables_to_clear:
            try:
                conn.execute(
                    f"DELETE FROM {table} WHERE user_id = {placeholder}",
                    (user_id,)
                )
            except Exception as e:
                print(f"Error clearing {table} for account deletion: {e}")

        # Delete sessions
        try:
            conn.execute(
                f"DELETE FROM sessions WHERE user_id = {placeholder}",
                (user_id,)
            )
        except Exception as e:
            print(f"Error clearing sessions: {e}")

        # Delete environment
        try:
            conn.execute(
                f"DELETE FROM environments WHERE owner_id = {placeholder}",
                (user_id,)
            )
        except Exception as e:
            print(f"Error clearing environments: {e}")

        # Delete the user account itself
        conn.execute(
            f"DELETE FROM users WHERE id = {placeholder}",
            (user_id,)
        )
        conn.commit()

    return {"success": True, "message": "Account permanently deleted"}


@app.get("/api/stocks")
async def api_stocks():
    """API endpoint for current stock data."""
    # Try to get from database first
    db_data = get_latest_stocks()
    if db_data:
        return db_data

    # Fall back to live fetch if database is empty
    return fetch_stock_data()


@app.get("/api/stocks/{symbol}/history")
async def api_stock_history(symbol: str, limit: int = 50):
    """API endpoint for historical stock data."""
    return get_stock_history(symbol.upper(), limit)


@app.get("/api/stats")
async def api_stats():
    """API endpoint for database stats."""
    with get_db() as conn:
        row = conn.execute("SELECT COUNT(*) as cnt FROM stock_history").fetchone()
        total_records = row["cnt"] if USE_POSTGRES else row[0]
        row = conn.execute("SELECT MIN(fetched_at) as val FROM stock_history").fetchone()
        oldest = row["val"] if USE_POSTGRES else row[0]
        row = conn.execute("SELECT MAX(fetched_at) as val FROM stock_history").fetchone()
        newest = row["val"] if USE_POSTGRES else row[0]

    return {
        "total_records": total_records,
        "oldest_record": oldest,
        "newest_record": newest,
        "fetch_count": fetcher.fetch_count,
    }


# ============== ADMIN MODE ==============

@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request, user: dict = Depends(require_admin)):
    """Render the admin page with SQL query engine."""
    return templates.TemplateResponse("admin.html", {"request": request, "user": user})


@app.post("/api/admin/query")
async def execute_query(request: Request):
    """Execute a SQL query and return results."""
    body = await request.json()
    query = body.get("query", "").strip()

    if not query:
        return {"error": "No query provided", "success": False}

    try:
        with get_db() as conn:
            cursor = conn.execute(query)

            # Check if it's a SELECT query (returns results)
            if query.upper().startswith("SELECT") or query.upper().startswith("PRAGMA"):
                columns = [description[0] for description in cursor.description]
                rows = cursor.fetchall()
                data = [dict(zip(columns, row)) for row in rows]
                return {
                    "success": True,
                    "columns": columns,
                    "rows": data,
                    "row_count": len(data)
                }
            else:
                # For INSERT, UPDATE, DELETE, etc.
                conn.commit()
                return {
                    "success": True,
                    "message": f"Query executed successfully. Rows affected: {cursor.rowcount}",
                    "rows_affected": cursor.rowcount
                }

    except Exception as e:
        return {"error": str(e), "success": False}


@app.get("/api/admin/schema")
async def get_schema():
    """Get database schema information."""
    with get_db() as conn:
        if USE_POSTGRES:
            # PostgreSQL schema query
            tables = conn.execute("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' ORDER BY table_name
            """).fetchall()

            schema = {}
            for table in tables:
                table_name = table['table_name']
                columns = conn.execute("""
                    SELECT c.column_name, c.data_type, c.is_nullable,
                           CASE WHEN pk.column_name IS NOT NULL THEN true ELSE false END as is_primary
                    FROM information_schema.columns c
                    LEFT JOIN (
                        SELECT ku.column_name
                        FROM information_schema.table_constraints tc
                        JOIN information_schema.key_column_usage ku
                            ON tc.constraint_name = ku.constraint_name
                        WHERE tc.table_name = %s AND tc.constraint_type = 'PRIMARY KEY'
                    ) pk ON c.column_name = pk.column_name
                    WHERE c.table_name = %s AND c.table_schema = 'public'
                    ORDER BY c.ordinal_position
                """, (table_name, table_name)).fetchall()
                schema[table_name] = [
                    {
                        "name": col['column_name'],
                        "type": col['data_type'],
                        "nullable": col['is_nullable'] == 'YES',
                        "primary_key": col['is_primary']
                    }
                    for col in columns
                ]

            # Get indexes
            indexes = conn.execute("""
                SELECT indexname, tablename, indexdef
                FROM pg_indexes
                WHERE schemaname = 'public'
            """).fetchall()

            return {
                "tables": schema,
                "indexes": [{"name": idx['indexname'], "table": idx['tablename'], "sql": idx['indexdef']} for idx in indexes]
            }
        else:
            # SQLite schema query
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()

            schema = {}
            for table in tables:
                table_name = table[0]
                columns = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
                schema[table_name] = [
                    {
                        "name": col[1],
                        "type": col[2],
                        "nullable": not col[3],
                        "primary_key": bool(col[5])
                    }
                    for col in columns
                ]

            # Get indexes
            indexes = conn.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
            ).fetchall()

            return {
                "tables": schema,
                "indexes": [{"name": idx[0], "table": idx[1], "sql": idx[2]} for idx in indexes]
            }


@app.get("/api/config/{key}")
async def get_config(key: str):
    """Get a configuration value."""
    with get_db() as conn:
        if USE_POSTGRES:
            result = conn.execute(
                "SELECT value, description FROM app_config WHERE key = %s", (key,)
            ).fetchone()
        else:
            result = conn.execute(
                "SELECT value, description FROM app_config WHERE key = ?", (key,)
            ).fetchone()
        if result:
            return {"key": key, "value": result["value"], "description": result["description"]}
        return {"key": key, "value": None, "error": "Config key not found"}


@app.put("/api/config/{key}")
async def set_config(key: str, request: Request):
    """Set a configuration value."""
    body = await request.json()
    value = body.get("value")
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute(
                "UPDATE app_config SET value = %s, updated_at = NOW() WHERE key = %s",
                (str(value), key)
            )
        else:
            conn.execute(
                "UPDATE app_config SET value = ?, updated_at = CURRENT_TIMESTAMP WHERE key = ?",
                (str(value), key)
            )
        conn.commit()
    return {"key": key, "value": value, "success": True}


@app.get("/api/market-data/{symbol}")
async def get_market_data(symbol: str):
    """Get market data for a symbol from the database."""
    with get_db() as conn:
        if USE_POSTGRES:
            result = conn.execute(
                "SELECT * FROM company_market_data WHERE symbol = %s", (symbol.upper(),)
            ).fetchone()
        else:
            result = conn.execute(
                "SELECT * FROM company_market_data WHERE symbol = ?", (symbol.upper(),)
            ).fetchone()
        if result:
            return {
                "symbol": result["symbol"],
                "name": result["name"],
                "current_price": result["current_price"],
                "market_cap": result["market_cap"],
                "pe_ratio": result["pe_ratio"],
                "forward_pe": result["forward_pe"],
                "ps_ratio": result["ps_ratio"],
                "forward_ps": result["forward_ps"],
                "peg_ratio": result["peg_ratio"],
                "price_to_book": result["price_to_book"],
                "dividend_yield": result["dividend_yield"],
                "dividend_rate": result["dividend_rate"],
                "beta": result["beta"],
                "fifty_two_week_high": result["fifty_two_week_high"],
                "fifty_two_week_low": result["fifty_two_week_low"],
                "avg_volume": result["avg_volume"],
                "shares_outstanding": result["shares_outstanding"],
                "eps": result["eps"],
                "revenue": result["revenue"],
                "profit_margin": result["profit_margin"],
                "operating_margin": result["operating_margin"],
                "sector": result["sector"],
                "industry": result["industry"],
                "next_earnings_date": result["next_earnings_date"] if "next_earnings_date" in result.keys() else None,
                "updated_at": str(result["updated_at"]) if result["updated_at"] else None
            }
        return {"symbol": symbol.upper(), "error": "No data found"}


@app.post("/api/market-data/{symbol}/refresh")
async def refresh_market_data(symbol: str):
    """Refresh market data for a symbol using Finnhub and Yahoo Finance APIs."""
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        sym = symbol.upper()

        # Get price data from Yahoo Finance v8 chart API (most reliable)
        price_data = {}
        try:
            chart_url = f'https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1d'
            chart_response = requests.get(chart_url, headers=headers, timeout=10)
            if chart_response.status_code == 200:
                chart_json = chart_response.json()
                meta = chart_json.get('chart', {}).get('result', [{}])[0].get('meta', {})
                price_data = {
                    'price': meta.get('regularMarketPrice'),
                    'fifty_two_week_high': meta.get('fiftyTwoWeekHigh'),
                    'fifty_two_week_low': meta.get('fiftyTwoWeekLow'),
                    'name': meta.get('longName') or meta.get('shortName') or sym,
                }
        except Exception as e:
            print(f"Yahoo chart API error for {sym}: {e}")

        # Get detailed metrics from Finnhub (P/E, P/S, Market Cap, etc.)
        finnhub_data = {}
        if FINNHUB_API_KEY:
            try:
                # Get basic metrics
                metrics_url = f'https://finnhub.io/api/v1/stock/metric?symbol={sym}&metric=all&token={FINNHUB_API_KEY}'
                metrics_response = requests.get(metrics_url, timeout=10)
                if metrics_response.status_code == 200:
                    metrics = metrics_response.json().get('metric', {})
                    finnhub_data = {
                        'pe_ratio': metrics.get('peBasicExclExtraTTM'),
                        'forward_pe': metrics.get('peNormalizedAnnual'),
                        'ps_ratio': metrics.get('psTTM'),
                        'peg_ratio': metrics.get('pegAnnual'),
                        'price_to_book': metrics.get('pbQuarterly'),
                        'dividend_yield': metrics.get('dividendYieldIndicatedAnnual'),
                        'beta': metrics.get('beta'),
                        'eps': metrics.get('epsBasicExclExtraItemsTTM'),
                        'market_cap': metrics.get('marketCapitalization'),  # In millions
                        'revenue': metrics.get('revenueTTM'),  # In millions
                        'profit_margin': metrics.get('netProfitMarginTTM'),
                        'operating_margin': metrics.get('operatingMarginTTM'),
                    }
                    # Convert market cap from millions to actual value
                    if finnhub_data.get('market_cap'):
                        finnhub_data['market_cap'] = finnhub_data['market_cap'] * 1_000_000

                # Get company profile for sector/industry
                profile_url = f'https://finnhub.io/api/v1/stock/profile2?symbol={sym}&token={FINNHUB_API_KEY}'
                profile_response = requests.get(profile_url, timeout=10)
                if profile_response.status_code == 200:
                    profile = profile_response.json()
                    finnhub_data['name'] = profile.get('name') or finnhub_data.get('name')
                    finnhub_data['sector'] = profile.get('finnhubIndustry')
                    finnhub_data['industry'] = profile.get('finnhubIndustry')
                    finnhub_data['shares_outstanding'] = profile.get('shareOutstanding')
                    if finnhub_data.get('shares_outstanding'):
                        finnhub_data['shares_outstanding'] = finnhub_data['shares_outstanding'] * 1_000_000
            except Exception as e:
                print(f"Finnhub API error for {sym}: {e}")

        # Merge data (prefer Finnhub for metrics, Yahoo for price)
        final_data = {
            'symbol': sym,
            'name': price_data.get('name') or finnhub_data.get('name') or sym,
            'current_price': price_data.get('price'),
            'market_cap': finnhub_data.get('market_cap'),
            'pe_ratio': finnhub_data.get('pe_ratio'),
            'forward_pe': finnhub_data.get('forward_pe'),
            'ps_ratio': finnhub_data.get('ps_ratio'),
            'peg_ratio': finnhub_data.get('peg_ratio'),
            'price_to_book': finnhub_data.get('price_to_book'),
            'dividend_yield': finnhub_data.get('dividend_yield'),
            'beta': finnhub_data.get('beta'),
            'fifty_two_week_high': price_data.get('fifty_two_week_high'),
            'fifty_two_week_low': price_data.get('fifty_two_week_low'),
            'shares_outstanding': finnhub_data.get('shares_outstanding'),
            'eps': finnhub_data.get('eps'),
            'revenue': finnhub_data.get('revenue'),
            'profit_margin': finnhub_data.get('profit_margin'),
            'operating_margin': finnhub_data.get('operating_margin'),
            'sector': finnhub_data.get('sector'),
            'industry': finnhub_data.get('industry'),
        }

        with get_db() as conn:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO company_market_data (
                        symbol, name, current_price, market_cap, pe_ratio, forward_pe,
                        ps_ratio, forward_ps, peg_ratio, price_to_book, dividend_yield,
                        dividend_rate, beta, fifty_two_week_high, fifty_two_week_low,
                        avg_volume, shares_outstanding, eps, revenue, profit_margin,
                        operating_margin, sector, industry, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (symbol) DO UPDATE SET
                        name = EXCLUDED.name,
                        current_price = EXCLUDED.current_price,
                        market_cap = EXCLUDED.market_cap,
                        pe_ratio = EXCLUDED.pe_ratio,
                        forward_pe = EXCLUDED.forward_pe,
                        ps_ratio = EXCLUDED.ps_ratio,
                        forward_ps = EXCLUDED.forward_ps,
                        peg_ratio = EXCLUDED.peg_ratio,
                        price_to_book = EXCLUDED.price_to_book,
                        dividend_yield = EXCLUDED.dividend_yield,
                        dividend_rate = EXCLUDED.dividend_rate,
                        beta = EXCLUDED.beta,
                        fifty_two_week_high = EXCLUDED.fifty_two_week_high,
                        fifty_two_week_low = EXCLUDED.fifty_two_week_low,
                        avg_volume = EXCLUDED.avg_volume,
                        shares_outstanding = EXCLUDED.shares_outstanding,
                        eps = EXCLUDED.eps,
                        revenue = EXCLUDED.revenue,
                        profit_margin = EXCLUDED.profit_margin,
                        operating_margin = EXCLUDED.operating_margin,
                        sector = EXCLUDED.sector,
                        industry = EXCLUDED.industry,
                        updated_at = NOW()
                """, (
                    final_data['symbol'],
                    final_data['name'],
                    final_data['current_price'],
                    final_data['market_cap'],
                    final_data['pe_ratio'],
                    final_data['forward_pe'],
                    final_data['ps_ratio'],
                    None,  # forward_ps
                    final_data['peg_ratio'],
                    final_data['price_to_book'],
                    final_data['dividend_yield'],
                    None,  # dividend_rate
                    final_data['beta'],
                    final_data['fifty_two_week_high'],
                    final_data['fifty_two_week_low'],
                    None,  # avg_volume
                    final_data['shares_outstanding'],
                    final_data['eps'],
                    final_data['revenue'],
                    final_data['profit_margin'],
                    final_data['operating_margin'],
                    final_data['sector'],
                    final_data['industry']
                ))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO company_market_data (
                        symbol, name, current_price, market_cap, pe_ratio, forward_pe,
                        ps_ratio, forward_ps, peg_ratio, price_to_book, dividend_yield,
                        dividend_rate, beta, fifty_two_week_high, fifty_two_week_low,
                        avg_volume, shares_outstanding, eps, revenue, profit_margin,
                        operating_margin, sector, industry, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    final_data['symbol'],
                    final_data['name'],
                    final_data['current_price'],
                    final_data['market_cap'],
                    final_data['pe_ratio'],
                    final_data['forward_pe'],
                    final_data['ps_ratio'],
                    None,  # forward_ps
                    final_data['peg_ratio'],
                    final_data['price_to_book'],
                    final_data['dividend_yield'],
                    None,  # dividend_rate
                    final_data['beta'],
                    final_data['fifty_two_week_high'],
                    final_data['fifty_two_week_low'],
                    None,  # avg_volume
                    final_data['shares_outstanding'],
                    final_data['eps'],
                    final_data['revenue'],
                    final_data['profit_margin'],
                    final_data['operating_margin'],
                    final_data['sector'],
                    final_data['industry']
                ))
            conn.commit()

        # Also fetch and update next earnings date
        earnings_date = fetch_next_earnings_date(sym)
        if earnings_date:
            update_earnings_date_in_db(sym, earnings_date)
            final_data['next_earnings_date'] = earnings_date

        return {"symbol": sym, "success": True, "message": "Market data refreshed", "data": final_data}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"symbol": symbol.upper(), "success": False, "error": str(e)}


@app.post("/api/earnings-calendar/refresh")
async def refresh_all_earnings_dates(user: dict = Depends(require_auth)):
    """Refresh next earnings dates for all symbols in portfolio."""
    results = {"updated": [], "failed": [], "skipped": []}

    with get_db() as conn:
        # Get all unique symbols from portfolio
        rows = conn.execute("SELECT DISTINCT symbol FROM portfolio").fetchall()
        symbols = [row["symbol"] for row in rows]

    for symbol in symbols:
        # Skip crypto and TLV stocks
        if symbol.endswith("-USD") or symbol.endswith(".TA"):
            results["skipped"].append({"symbol": symbol, "reason": "Not supported"})
            continue

        try:
            earnings_date = fetch_next_earnings_date(symbol)
            if earnings_date:
                update_earnings_date_in_db(symbol, earnings_date)
                results["updated"].append({"symbol": symbol, "next_earnings_date": earnings_date})
            else:
                results["skipped"].append({"symbol": symbol, "reason": "No upcoming earnings found"})
        except Exception as e:
            results["failed"].append({"symbol": symbol, "error": str(e)})

    return {
        "success": True,
        "total_symbols": len(symbols),
        "updated_count": len(results["updated"]),
        "results": results
    }


@app.get("/api/earnings-calendar")
async def get_earnings_calendar(user: dict = Depends(require_auth)):
    """Get next earnings dates for all symbols with data."""
    with get_db() as conn:
        if USE_POSTGRES:
            rows = conn.execute("""
                SELECT symbol, name, next_earnings_date, updated_at
                FROM company_market_data
                WHERE next_earnings_date IS NOT NULL
                ORDER BY next_earnings_date ASC
            """).fetchall()
        else:
            rows = conn.execute("""
                SELECT symbol, name, next_earnings_date, updated_at
                FROM company_market_data
                WHERE next_earnings_date IS NOT NULL
                ORDER BY next_earnings_date ASC
            """).fetchall()

    return {
        "earnings": [
            {
                "symbol": row["symbol"],
                "name": row["name"],
                "next_earnings_date": row["next_earnings_date"],
                "updated_at": row["updated_at"]
            }
            for row in rows
        ]
    }


@app.get("/api/admin/finnhub-status")
async def get_finnhub_status():
    """Get Finnhub API rate limit status."""
    status = finnhub_tracker.get_status()
    status["api_key_configured"] = bool(FINNHUB_API_KEY)
    return status


@app.get("/api/admin/query-logs")
async def get_query_logs(limit: int = 100):
    """Get recent database query logs."""
    return {
        "logs": query_logger.get_logs(limit),
        "stats": query_logger.get_stats()
    }


@app.delete("/api/admin/query-logs")
async def clear_query_logs():
    """Clear all query logs."""
    query_logger.clear()
    return {"success": True, "message": "Query logs cleared"}


@app.post("/api/admin/seed-analysis-cache")
async def seed_analysis_cache(request: Request):
    """Seed the analysis JSON cache with mock data for testing."""
    body = await request.json()
    ticker = body.get("ticker", "").upper()
    user_email = body.get("user_email")
    analysis_data = body.get("analysis")

    if not ticker or not analysis_data:
        return {"error": "ticker and analysis are required"}

    # Find user ID by email or use default
    user_id = 1
    if user_email:
        with get_db() as conn:
            if USE_POSTGRES:
                row = conn.execute("SELECT id FROM users WHERE email = %s", (user_email,)).fetchone()
            else:
                row = conn.execute("SELECT id FROM users WHERE email = ?", (user_email,)).fetchone()
            if row:
                user_id = row[0]

    # Insert/update the cache
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (user_id, ticker) DO UPDATE SET
                    analysis_json = EXCLUDED.analysis_json,
                    updated_at = NOW()
            """, (user_id, ticker, json.dumps(analysis_data)))
        else:
            conn.execute("""
                INSERT OR REPLACE INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                VALUES (?, ?, ?, datetime('now'))
            """, (user_id, ticker, json.dumps(analysis_data)))

    return {"success": True, "message": f"Cached analysis for {ticker} for user_id {user_id}"}


@app.get("/api/admin/users")
async def get_admin_users(request: Request, user: dict = Depends(require_admin)):
    """Get all users with statistics for admin dashboard."""
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        # Get all users
        users = conn.execute("""
            SELECT id, username, email, display_name, role, country,
                   email_verified, is_active, created_at, last_login, avatar_url
            FROM users
            ORDER BY created_at DESC
        """).fetchall()

        # Get signup counts by day (last 30 days)
        if USE_POSTGRES:
            signups_by_day = conn.execute("""
                SELECT DATE(created_at) as signup_date, COUNT(*) as count
                FROM users
                WHERE created_at >= NOW() - INTERVAL '30 days'
                GROUP BY DATE(created_at)
                ORDER BY signup_date
            """).fetchall()
        else:
            signups_by_day = conn.execute("""
                SELECT DATE(created_at) as signup_date, COUNT(*) as count
                FROM users
                WHERE created_at >= datetime('now', '-30 days')
                GROUP BY DATE(created_at)
                ORDER BY signup_date
            """).fetchall()

    # Format user data
    user_list = []
    for u in users:
        user_list.append({
            "id": u["id"],
            "username": u["username"],
            "email": u["email"],
            "display_name": u["display_name"],
            "role": u["role"],
            "country": u["country"],
            "email_verified": bool(u["email_verified"]),
            "is_active": bool(u["is_active"]),
            "created_at": u["created_at"].isoformat() if hasattr(u["created_at"], 'isoformat') else str(u["created_at"]) if u["created_at"] else None,
            "last_login": u["last_login"].isoformat() if hasattr(u["last_login"], 'isoformat') else str(u["last_login"]) if u["last_login"] else None,
            "avatar_url": u["avatar_url"]
        })

    # Format signups by day
    signups_data = []
    for row in signups_by_day:
        date_str = row["signup_date"].isoformat() if hasattr(row["signup_date"], 'isoformat') else str(row["signup_date"])
        signups_data.append({
            "date": date_str,
            "count": row["count"]
        })

    return {
        "users": user_list,
        "total_users": len(user_list),
        "active_users": sum(1 for u in user_list if u["is_active"]),
        "verified_users": sum(1 for u in user_list if u["email_verified"]),
        "signups_by_day": signups_data
    }


@app.post("/api/admin/shadow/stop")
async def stop_shadow_mode(request: Request):
    """Stop shadowing and return to admin view."""
    # Simply clear the shadow cookie - no auth check needed
    # Anyone with a shadow cookie should be able to clear it
    response = JSONResponse(content={
        "success": True,
        "message": "Shadow mode ended"
    })
    # Delete cookie by setting it to empty with immediate expiry
    # This is more reliable than delete_cookie across browsers
    response.set_cookie(
        key=SHADOW_COOKIE_NAME,
        value="",
        max_age=0,
        expires=0,
        path="/",
        httponly=True,
        samesite="lax"
    )
    return response


@app.post("/api/admin/shadow/{user_id}")
async def start_shadow_mode(request: Request, user_id: int, user: dict = Depends(require_admin)):
    """Start shadowing a user (admin only)."""
    # Can't shadow yourself
    if user_id == user['id']:
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": "Cannot shadow yourself"}
        )

    # Verify the user exists
    shadow_user = get_user_for_shadow(user_id)
    if not shadow_user:
        return JSONResponse(
            status_code=404,
            content={"success": False, "error": "User not found"}
        )

    # Set the shadow cookie
    response = JSONResponse(content={
        "success": True,
        "message": f"Now shadowing {shadow_user.get('display_name', shadow_user.get('username'))}",
        "shadowed_user": {
            "id": shadow_user['id'],
            "display_name": shadow_user.get('display_name'),
            "email": shadow_user.get('email')
        }
    })
    response.set_cookie(
        key=SHADOW_COOKIE_NAME,
        value=str(user_id),
        httponly=True,
        secure=False,  # Set to True in production with HTTPS
        samesite="lax",
        path="/",
        max_age=86400  # 24 hours
    )
    return response


@app.get("/api/admin/shadow/status")
async def get_shadow_status(request: Request, user: dict = Depends(require_auth)):
    """Get current shadow mode status."""
    shadow_user_id = request.cookies.get(SHADOW_COOKIE_NAME)

    # Get the actual admin from session
    token = request.cookies.get(SESSION_COOKIE_NAME)
    admin_user = get_session_user(token)

    if shadow_user_id and admin_user and admin_user.get('role') == 'admin':
        try:
            shadow_id = int(shadow_user_id)
            shadow_user = get_user_for_shadow(shadow_id)
            if shadow_user:
                return {
                    "is_shadowing": True,
                    "shadowed_user": {
                        "id": shadow_user['id'],
                        "display_name": shadow_user.get('display_name'),
                        "email": shadow_user.get('email')
                    },
                    "admin": {
                        "id": admin_user['id'],
                        "display_name": admin_user.get('display_name')
                    }
                }
        except (ValueError, TypeError):
            pass

    return {"is_shadowing": False}


@app.get("/api/admin/fetcher-status")
async def get_fetcher_status():
    """Get data fetcher status."""
    return fetcher.get_status()


@app.post("/api/admin/fetcher-interval")
async def set_fetcher_interval(request: Request):
    """Set the data fetcher interval."""
    data = await request.json()
    interval = data.get("interval")

    if not isinstance(interval, int) or interval < 10:
        return {"success": False, "error": "Interval must be at least 10 seconds"}

    if interval > 3600:
        return {"success": False, "error": "Interval cannot exceed 3600 seconds (1 hour)"}

    fetcher.set_interval(interval)
    return {
        "success": True,
        "message": f"Interval updated to {interval} seconds",
        "new_interval": fetcher.interval
    }


@app.post("/api/admin/fetcher-pause")
async def pause_fetcher(request: Request):
    """Pause or resume the data fetcher."""
    data = await request.json()
    paused = data.get("paused", True)
    fetcher.set_paused(paused)
    return {
        "success": True,
        "paused": fetcher.paused,
        "message": f"Data fetcher {'paused' if paused else 'resumed'}"
    }


@app.post("/api/admin/fetcher-trigger")
async def trigger_fetch():
    """Trigger an immediate data fetch."""
    fetcher.trigger_fetch()
    return {
        "success": True,
        "message": "Fetch triggered"
    }


# ============== PORTFOLIO ==============

# Exchange mappings for Finnhub
EXCHANGES = {
    "US": "NASDAQ/NYSE",
    "TA": "Tel Aviv",
}

# Crypto symbol mapping (our format -> Finnhub format)
CRYPTO_SYMBOLS = {
    "BTC-USD": "BINANCE:BTCUSDT",
    "ETH-USD": "BINANCE:ETHUSDT",
    "BNB-USD": "BINANCE:BNBUSDT",
    "XRP-USD": "BINANCE:XRPUSDT",
    "ADA-USD": "BINANCE:ADAUSDT",
    "SOL-USD": "BINANCE:SOLUSDT",
    "DOGE-USD": "BINANCE:DOGEUSDT",
    "DOT-USD": "BINANCE:DOTUSDT",
    "MATIC-USD": "BINANCE:MATICUSDT",
    "LTC-USD": "BINANCE:LTCUSDT",
    "SHIB-USD": "BINANCE:SHIBUSDT",
    "AVAX-USD": "BINANCE:AVAXUSDT",
    "LINK-USD": "BINANCE:LINKUSDT",
    "UNI-USD": "BINANCE:UNIUSDT",
    "ATOM-USD": "BINANCE:ATOMUSDT",
}


def get_finnhub_symbol(symbol):
    """Convert our symbol format to Finnhub format."""
    return CRYPTO_SYMBOLS.get(symbol, symbol)


# Cache for exchange rates (to avoid too many API calls)
_exchange_rate_cache = {
    "USDILS": {"rate": None, "timestamp": 0}
}
EXCHANGE_RATE_CACHE_TTL = 300  # 5 minutes


def get_usd_ils_rate():
    """Get USD/ILS exchange rate with caching."""
    cache = _exchange_rate_cache["USDILS"]
    now = time.time()

    # Return cached rate if still valid
    if cache["rate"] and (now - cache["timestamp"]) < EXCHANGE_RATE_CACHE_TTL:
        return cache["rate"]

    try:
        url = 'https://query1.finance.yahoo.com/v8/finance/chart/USDILS=X?interval=1d&range=1d'
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        response = requests.get(url, headers=headers, timeout=5)

        if response.status_code == 200:
            data = response.json()
            result = data.get('chart', {}).get('result', [])
            if result:
                rate = result[0].get('meta', {}).get('regularMarketPrice')
                if rate:
                    _exchange_rate_cache["USDILS"] = {"rate": rate, "timestamp": now}
                    return rate
    except Exception as e:
        print(f"Error fetching USD/ILS rate: {e}")

    # Return last known rate or default
    return cache["rate"] or 3.7  # Default fallback rate


def get_market_status():
    """Check if major markets are open.
    Returns dict with status for each market type.
    """
    now_utc = datetime.now(ZoneInfo("UTC"))

    # US Markets (NYSE/NASDAQ): 9:30 AM - 4:00 PM ET, Monday-Friday
    now_et = now_utc.astimezone(ZoneInfo("America/New_York"))
    us_weekday = now_et.weekday()  # 0=Monday, 6=Sunday
    us_hour = now_et.hour
    us_minute = now_et.minute
    us_time_mins = us_hour * 60 + us_minute
    us_open = us_weekday < 5 and 570 <= us_time_mins < 960  # 9:30 (570) to 16:00 (960)

    # Tel Aviv Stock Exchange: 9:00 AM - 5:30 PM Israel time, Sunday-Thursday
    now_israel = now_utc.astimezone(ZoneInfo("Asia/Jerusalem"))
    israel_weekday = now_israel.weekday()  # 0=Monday, 6=Sunday
    israel_hour = now_israel.hour
    israel_minute = now_israel.minute
    israel_time_mins = israel_hour * 60 + israel_minute
    # Sunday (6) through Thursday (3)
    tlv_trading_day = israel_weekday == 6 or israel_weekday < 4
    tlv_open = tlv_trading_day and 540 <= israel_time_mins < 1050  # 9:00 (540) to 17:30 (1050)

    # Crypto is always open (24/7)
    crypto_open = True

    return {
        "us": {"open": us_open, "name": "US Markets", "time": now_et.strftime("%H:%M %Z")},
        "tlv": {"open": tlv_open, "name": "Tel Aviv", "time": now_israel.strftime("%H:%M %Z")},
        "crypto": {"open": crypto_open, "name": "Crypto", "time": "24/7"}
    }


def check_portfolio_markets_open(symbols):
    """Check if any markets relevant to the given portfolio symbols are open.
    Returns (any_open, market_status).
    """
    market_status = get_market_status()

    has_us = any(not s.endswith(".TA") and not s.endswith("-USD") for s in symbols)
    has_tlv = any(s.endswith(".TA") for s in symbols)
    has_crypto = any(s.endswith("-USD") for s in symbols)

    any_open = False
    if has_us and market_status["us"]["open"]:
        any_open = True
    if has_tlv and market_status["tlv"]["open"]:
        any_open = True
    if has_crypto and market_status["crypto"]["open"]:
        any_open = True

    return any_open, market_status, {"us": has_us, "tlv": has_tlv, "crypto": has_crypto}


def fetch_quote_yahoo(symbol, convert_to_usd=False):
    """Fetch quote using Yahoo Finance API directly (more reliable than yfinance library)."""
    import time
    try:
        # Add cache-busting timestamp to force fresh data
        timestamp = int(time.time())
        # Use Yahoo Finance v8 chart API - more reliable and handles TLV stocks
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d&_={timestamp}'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Cache-Control': 'no-cache, no-store, must-revalidate',
            'Pragma': 'no-cache',
            'Expires': '0'
        }
        response = requests.get(url, headers=headers, timeout=10)

        if response.status_code != 200:
            print(f"[Yahoo] API error for {symbol}: HTTP {response.status_code}")
            return None

        data = response.json()
        result = data.get('chart', {}).get('result', [])

        if not result:
            print(f"[Yahoo] No result for {symbol}")
            return None

        meta = result[0].get('meta', {})
        current_price = meta.get('regularMarketPrice')
        prev_close = meta.get('chartPreviousClose') or meta.get('previousClose')
        currency = meta.get('currency', 'USD')

        print(f"[Yahoo] {symbol}: price={current_price}, prev_close={prev_close}")

        # Convert TLV prices from Agorot (ILA) to USD
        # ILA = Israeli Agorot = 1/100 of a Shekel (ILS)
        if convert_to_usd and currency == 'ILA':
            usd_ils_rate = get_usd_ils_rate()
            # Convert: Agorot -> Shekels -> USD
            # Price in Agorot / 100 = Price in Shekels
            # Price in Shekels / USD_ILS_rate = Price in USD
            if current_price:
                current_price = (current_price / 100) / usd_ils_rate
            if prev_close:
                prev_close = (prev_close / 100) / usd_ils_rate

        if current_price and prev_close:
            change = current_price - prev_close
            change_pct = (change / prev_close) * 100
        else:
            change = 0
            change_pct = 0

        return {
            "price": round(current_price, 2) if current_price else None,
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
        }
    except Exception as e:
        print(f"[Yahoo] API error for {symbol}: {e}")
        return None


def fetch_quote(symbol):
    """Fetch current quote for a symbol (handles stocks, crypto, and TLV)."""
    print(f"[Quote] Fetching fresh quote for {symbol}")

    # Use Yahoo API for TLV stocks (Tel Aviv Stock Exchange) with USD conversion
    if symbol.endswith(".TA"):
        return fetch_quote_yahoo(symbol, convert_to_usd=True)

    # Use Finnhub for US stocks and crypto
    if not FINNHUB_API_KEY:
        print(f"[Quote] No Finnhub key, using Yahoo for {symbol}")
        # Fallback to yfinance if no Finnhub key
        return fetch_quote_yahoo(symbol)

    finnhub_symbol = get_finnhub_symbol(symbol)

    try:
        url = f"https://finnhub.io/api/v1/quote?symbol={finnhub_symbol}&token={FINNHUB_API_KEY}"
        response = requests.get(url, timeout=3)
        finnhub_tracker.record_call(success=response.ok)
        quote = response.json()

        current_price = quote.get("c", 0)
        prev_close = quote.get("pc", 0)

        if current_price and prev_close:
            change = current_price - prev_close
            change_pct = (change / prev_close) * 100
        else:
            change = 0
            change_pct = 0

        # If Finnhub returns no price, try yfinance as fallback
        if not current_price:
            return fetch_quote_yahoo(symbol)

        return {
            "price": round(current_price, 2) if current_price else None,
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
        }
    except Exception as e:
        finnhub_tracker.record_call(success=False)
        print(f"Error fetching quote for {symbol}: {e}")
        # Fallback to yfinance
        return fetch_quote_yahoo(symbol)


def fetch_analyst_recommendation(symbol):
    """Fetch analyst recommendation from Finnhub.
    Returns recommendation summary: strong_buy, buy, hold, sell, strong_sell counts
    and a calculated rating (Strong Buy, Buy, Hold, Sell, Strong Sell).
    """
    if not FINNHUB_API_KEY:
        return None

    # Skip crypto and TLV stocks (Finnhub doesn't have recommendations for these)
    if symbol.endswith("-USD") or symbol.endswith(".TA"):
        return None

    try:
        url = f"https://finnhub.io/api/v1/stock/recommendation?symbol={symbol}&token={FINNHUB_API_KEY}"
        response = requests.get(url, timeout=3)
        finnhub_tracker.record_call(success=response.ok)

        if response.status_code != 200:
            return None

        data = response.json()
        if not data:
            return None

        # Get most recent recommendation period
        latest = data[0]
        strong_buy = latest.get("strongBuy", 0)
        buy = latest.get("buy", 0)
        hold = latest.get("hold", 0)
        sell = latest.get("sell", 0)
        strong_sell = latest.get("strongSell", 0)

        total = strong_buy + buy + hold + sell + strong_sell
        if total == 0:
            return None

        # Calculate weighted score (1 = Strong Buy, 5 = Strong Sell)
        score = (strong_buy * 1 + buy * 2 + hold * 3 + sell * 4 + strong_sell * 5) / total

        # Determine rating based on score
        if score <= 1.5:
            rating = "Strong Buy"
            rating_color = "#22c55e"  # Green
        elif score <= 2.5:
            rating = "Buy"
            rating_color = "#4ade80"  # Light green
        elif score <= 3.5:
            rating = "Hold"
            rating_color = "#f59e0b"  # Amber
        elif score <= 4.5:
            rating = "Sell"
            rating_color = "#f87171"  # Light red
        else:
            rating = "Strong Sell"
            rating_color = "#ef4444"  # Red

        return {
            "rating": rating,
            "rating_color": rating_color,
            "score": round(score, 2),
            "strong_buy": strong_buy,
            "buy": buy,
            "hold": hold,
            "sell": sell,
            "strong_sell": strong_sell,
            "total_analysts": total,
            "period": latest.get("period")
        }
    except Exception as e:
        print(f"Error fetching recommendation for {symbol}: {e}")
        return None


def cache_analyst_recommendation(symbol, rec):
    """Cache analyst recommendation in database."""
    if not rec:
        return
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO analyst_recommendations
                (symbol, rating, rating_color, score, strong_buy, buy, hold, sell, strong_sell, total_analysts, period, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (symbol) DO UPDATE SET
                    rating = EXCLUDED.rating, rating_color = EXCLUDED.rating_color, score = EXCLUDED.score,
                    strong_buy = EXCLUDED.strong_buy, buy = EXCLUDED.buy, hold = EXCLUDED.hold,
                    sell = EXCLUDED.sell, strong_sell = EXCLUDED.strong_sell,
                    total_analysts = EXCLUDED.total_analysts, period = EXCLUDED.period,
                    updated_at = CURRENT_TIMESTAMP
            """, (symbol, rec["rating"], rec["rating_color"], rec["score"],
                  rec["strong_buy"], rec["buy"], rec["hold"], rec["sell"], rec["strong_sell"],
                  rec["total_analysts"], rec.get("period")))
        else:
            conn.execute("""
                INSERT OR REPLACE INTO analyst_recommendations
                (symbol, rating, rating_color, score, strong_buy, buy, hold, sell, strong_sell, total_analysts, period, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (symbol, rec["rating"], rec["rating_color"], rec["score"],
                  rec["strong_buy"], rec["buy"], rec["hold"], rec["sell"], rec["strong_sell"],
                  rec["total_analysts"], rec.get("period")))
        conn.commit()


RECOMMENDATION_CACHE_HOURS = 12  # Refresh recommendations older than this


def get_cached_recommendations(symbols, fetch_missing=True):
    """Get cached analyst recommendations for multiple symbols.

    If fetch_missing=True, will fetch recommendations for:
    - Symbols not in the cache
    - Symbols with stale data (older than RECOMMENDATION_CACHE_HOURS)

    This ensures all users see analyst recommendations regardless of who added the stock first.
    """
    if not symbols:
        return {}

    # Filter to only US stocks (recommendations only available for US)
    us_symbols = [s for s in symbols if not s.endswith("-USD") and not s.endswith(".TA")]

    recommendations = {}
    symbols_to_fetch = []

    with get_db() as conn:
        placeholders = ','.join(['?' if not USE_POSTGRES else '%s' for _ in us_symbols]) if us_symbols else "''"

        if us_symbols:
            if USE_POSTGRES:
                rows = conn.execute(f"""
                    SELECT symbol, rating, rating_color, score, strong_buy, buy, hold, sell,
                           strong_sell, total_analysts, period, updated_at
                    FROM analyst_recommendations
                    WHERE symbol IN ({placeholders})
                """, tuple(us_symbols)).fetchall()
            else:
                rows = conn.execute(f"""
                    SELECT symbol, rating, rating_color, score, strong_buy, buy, hold, sell,
                           strong_sell, total_analysts, period, updated_at
                    FROM analyst_recommendations
                    WHERE symbol IN ({placeholders})
                """, us_symbols).fetchall()

            cached_symbols = set()
            stale_threshold = datetime.now() - timedelta(hours=RECOMMENDATION_CACHE_HOURS)

            for row in rows:
                symbol = row["symbol"]
                cached_symbols.add(symbol)

                # Check if data is stale
                updated_at = row["updated_at"]
                if updated_at:
                    if isinstance(updated_at, str):
                        try:
                            updated_at = datetime.fromisoformat(updated_at.replace('Z', '+00:00'))
                        except:
                            updated_at = datetime.now()

                    if updated_at < stale_threshold:
                        symbols_to_fetch.append(symbol)

                recommendations[symbol] = {
                    "rating": row["rating"],
                    "rating_color": row["rating_color"],
                    "score": row["score"],
                    "strong_buy": row["strong_buy"],
                    "buy": row["buy"],
                    "hold": row["hold"],
                    "sell": row["sell"],
                    "strong_sell": row["strong_sell"],
                    "total_analysts": row["total_analysts"],
                    "period": row["period"]
                }

            # Find missing symbols
            missing_symbols = [s for s in us_symbols if s not in cached_symbols]
            symbols_to_fetch.extend(missing_symbols)

    # Fetch missing/stale recommendations in background (don't block the request)
    if fetch_missing and symbols_to_fetch:
        # Limit to prevent too many API calls
        symbols_to_fetch = list(set(symbols_to_fetch))[:20]

        # Fetch synchronously for now (could be async in future)
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_analyst_recommendation, sym): sym for sym in symbols_to_fetch}
            for future in as_completed(futures, timeout=10):
                symbol = futures[future]
                try:
                    rec = future.result()
                    if rec:
                        cache_analyst_recommendation(symbol, rec)
                        recommendations[symbol] = rec
                except Exception as e:
                    pass  # Silently skip failures

    return recommendations


def load_exchange_symbols(exchange_code):
    """Load stock symbols from Finnhub for a given exchange."""
    if not FINNHUB_API_KEY:
        return []

    try:
        url = f"https://finnhub.io/api/v1/stock/symbol?exchange={exchange_code}&token={FINNHUB_API_KEY}"
        response = requests.get(url, timeout=30)
        finnhub_tracker.record_call(success=response.ok)
        symbols = response.json()

        if isinstance(symbols, list):
            return symbols
    except Exception as e:
        finnhub_tracker.record_call(success=False)
        print(f"Error loading symbols for {exchange_code}: {e}")

    return []


def fetch_next_earnings_date(symbol):
    """Fetch next earnings date for a symbol from Finnhub earnings calendar."""
    if not FINNHUB_API_KEY:
        return None

    # Skip crypto and TLV stocks
    if symbol.endswith("-USD") or symbol.endswith(".TA"):
        return None

    try:
        # Get earnings calendar for the next 90 days
        from_date = datetime.now().strftime("%Y-%m-%d")
        to_date = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")

        url = f"https://finnhub.io/api/v1/calendar/earnings?symbol={symbol}&from={from_date}&to={to_date}&token={FINNHUB_API_KEY}"
        response = requests.get(url, timeout=10)
        finnhub_tracker.record_call(success=response.ok)

        if response.status_code == 200:
            data = response.json()
            earnings = data.get("earningsCalendar", [])

            if earnings:
                # Return the earliest upcoming earnings date
                # Sort by date to get the next one
                sorted_earnings = sorted(earnings, key=lambda x: x.get("date", "9999-99-99"))
                next_earning = sorted_earnings[0]
                return next_earning.get("date")

        return None
    except Exception as e:
        finnhub_tracker.record_call(success=False)
        print(f"Error fetching earnings date for {symbol}: {e}")
        return None


def update_earnings_date_in_db(symbol, earnings_date):
    """Update the next_earnings_date for a symbol in the database."""
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("""
                UPDATE company_market_data
                SET next_earnings_date = %s, updated_at = NOW()
                WHERE symbol = %s
            """, (earnings_date, symbol))
        else:
            conn.execute("""
                UPDATE company_market_data
                SET next_earnings_date = ?, updated_at = datetime('now')
                WHERE symbol = ?
            """, (earnings_date, symbol))
        conn.commit()


def get_cached_earnings_dates(symbols):
    """Get cached next earnings dates for multiple symbols."""
    if not symbols:
        return {}

    with get_db() as conn:
        placeholders = ','.join(['%s' if USE_POSTGRES else '?' for _ in symbols])
        if USE_POSTGRES:
            rows = conn.execute(f"""
                SELECT symbol, next_earnings_date
                FROM company_market_data
                WHERE symbol IN ({placeholders}) AND next_earnings_date IS NOT NULL
            """, tuple(symbols)).fetchall()
        else:
            rows = conn.execute(f"""
                SELECT symbol, next_earnings_date
                FROM company_market_data
                WHERE symbol IN ({placeholders}) AND next_earnings_date IS NOT NULL
            """, symbols).fetchall()

    return {row["symbol"]: row["next_earnings_date"] for row in rows}


def cache_symbols(exchange_code, symbols):
    """Cache stock symbols in the database."""
    with get_db() as conn:
        for s in symbols:
            try:
                if USE_POSTGRES:
                    conn.execute("""
                        INSERT INTO stock_symbols (symbol, name, exchange, type)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (symbol) DO UPDATE SET
                            name = EXCLUDED.name,
                            exchange = EXCLUDED.exchange,
                            type = EXCLUDED.type
                    """, (s.get("symbol", ""), s.get("description", ""), exchange_code, s.get("type", "")))
                else:
                    conn.execute("""
                        INSERT OR REPLACE INTO stock_symbols (symbol, name, exchange, type)
                        VALUES (?, ?, ?, ?)
                    """, (s.get("symbol", ""), s.get("description", ""), exchange_code, s.get("type", "")))
            except:
                pass
        conn.commit()
    print(f"Cached {len(symbols)} symbols for exchange {exchange_code}")


def init_crypto_symbols():
    """Add popular crypto symbols to the database."""
    crypto_symbols = [
        ("BTC-USD", "Bitcoin USD", "CRYPTO", "crypto"),
        ("ETH-USD", "Ethereum USD", "CRYPTO", "crypto"),
        ("BNB-USD", "Binance Coin USD", "CRYPTO", "crypto"),
        ("XRP-USD", "Ripple USD", "CRYPTO", "crypto"),
        ("ADA-USD", "Cardano USD", "CRYPTO", "crypto"),
        ("SOL-USD", "Solana USD", "CRYPTO", "crypto"),
        ("DOGE-USD", "Dogecoin USD", "CRYPTO", "crypto"),
        ("DOT-USD", "Polkadot USD", "CRYPTO", "crypto"),
        ("MATIC-USD", "Polygon USD", "CRYPTO", "crypto"),
        ("LTC-USD", "Litecoin USD", "CRYPTO", "crypto"),
        ("SHIB-USD", "Shiba Inu USD", "CRYPTO", "crypto"),
        ("AVAX-USD", "Avalanche USD", "CRYPTO", "crypto"),
        ("LINK-USD", "Chainlink USD", "CRYPTO", "crypto"),
        ("UNI-USD", "Uniswap USD", "CRYPTO", "crypto"),
        ("ATOM-USD", "Cosmos USD", "CRYPTO", "crypto"),
    ]

    with get_db() as conn:
        for symbol, name, exchange, stype in crypto_symbols:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO stock_symbols (symbol, name, exchange, type)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (symbol) DO UPDATE SET
                        name = EXCLUDED.name,
                        exchange = EXCLUDED.exchange,
                        type = EXCLUDED.type
                """, (symbol, name, exchange, stype))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO stock_symbols (symbol, name, exchange, type)
                    VALUES (?, ?, ?, ?)
                """, (symbol, name, exchange, stype))
        conn.commit()
    print(f"Initialized {len(crypto_symbols)} crypto symbols")


def init_tlv_symbols():
    """Add Tel Aviv Stock Exchange (TASE) symbols to the database.
    These use the .TA suffix for yfinance compatibility.
    """
    tlv_symbols = [
        # Top 10 by market cap
        ("TEVA.TA", "Teva Pharmaceutical Industries", "TLV", "stock"),
        ("LUMI.TA", "Bank Leumi le-Israel", "TLV", "stock"),
        ("ESLT.TA", "Elbit Systems", "TLV", "stock"),
        ("POLI.TA", "Bank Hapoalim", "TLV", "stock"),
        ("MZTF.TA", "Mizrahi Tefahot Bank", "TLV", "stock"),
        ("AZRG.TA", "Azrieli Group", "TLV", "stock"),
        ("TSEM.TA", "Tower Semiconductor", "TLV", "stock"),
        ("DSCT.TA", "Israel Discount Bank", "TLV", "stock"),
        ("NVMI.TA", "Nova Ltd.", "TLV", "stock"),
        ("PHOE.TA", "Phoenix Financial", "TLV", "stock"),
        # Ranks 11-30
        ("HARL.TA", "Harel Insurance", "TLV", "stock"),
        ("FIBI.TA", "First International Bank of Israel", "TLV", "stock"),
        ("OPCE.TA", "OPC Energy", "TLV", "stock"),
        ("MMHD.TA", "Menora Mivtachim Holdings", "TLV", "stock"),
        ("ORA.TA", "Ormat Technologies", "TLV", "stock"),
        ("NWMD.TA", "NewMed Energy", "TLV", "stock"),
        ("ENLT.TA", "Enlight Renewable Energy", "TLV", "stock"),
        ("BEZQ.TA", "Bezeq Israel Telecom", "TLV", "stock"),
        ("ICL.TA", "ICL Group", "TLV", "stock"),
        ("CAMT.TA", "Camtek", "TLV", "stock"),
        ("NICE.TA", "NICE Ltd.", "TLV", "stock"),
        ("MLSR.TA", "Melisron", "TLV", "stock"),
        ("BIG.TA", "BIG Shopping Centers", "TLV", "stock"),
        ("CLIS.TA", "Clal Insurance Enterprises", "TLV", "stock"),
        ("MGDL.TA", "Migdal Insurance", "TLV", "stock"),
        ("DLEKG.TA", "Delek Group", "TLV", "stock"),
        ("NVPT.TA", "Navitas Petroleum", "TLV", "stock"),
        ("STRS.TA", "Strauss Group", "TLV", "stock"),
        ("MGOR.TA", "Mega Or Holdings", "TLV", "stock"),
        # Ranks 31-50
        ("AMOT.TA", "Amot Investments", "TLV", "stock"),
        ("KEN.TA", "Kenon Holdings", "TLV", "stock"),
        ("ENRG.TA", "Energix Renewable Energies", "TLV", "stock"),
        ("TASE.TA", "Tel-Aviv Stock Exchange", "TLV", "stock"),
        ("SPEN.TA", "Shapir Engineering", "TLV", "stock"),
        ("SAE.TA", "Shufersal", "TLV", "stock"),
        ("FTAL.TA", "Fattal Holdings", "TLV", "stock"),
        ("MVNE.TA", "Mivne Real Estate", "TLV", "stock"),
        ("SKBN.TA", "Shikun & Binui", "TLV", "stock"),
        ("ELAL.TA", "El Al Israel Airlines", "TLV", "stock"),
        ("AFPR.TA", "AFI Properties", "TLV", "stock"),
        ("ISRO.TA", "Isrotel", "TLV", "stock"),
        ("MTAV.TA", "Meitav Investment House", "TLV", "stock"),
        ("ALHE.TA", "Alony-Hetz Properties", "TLV", "stock"),
        ("MTRX.TA", "Matrix IT", "TLV", "stock"),
        ("DIMRI.TA", "Y.H. Dimri Construction", "TLV", "stock"),
        ("ELTR.TA", "Electra Limited", "TLV", "stock"),
        # Additional popular stocks
        ("ARKO.TA", "Arko Holdings", "TLV", "stock"),
        ("FRSX.TA", "Foresight Autonomous", "TLV", "stock"),
        ("GLRS.TA", "Golan Telecom", "TLV", "stock"),
        # TA-125 Index
        ("^TA125.TA", "TA-125 Index", "TLV", "index"),
        ("^TA35.TA", "TA-35 Index", "TLV", "index"),
    ]

    with get_db() as conn:
        for symbol, name, exchange, stype in tlv_symbols:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO stock_symbols (symbol, name, exchange, type)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (symbol) DO UPDATE SET
                        name = EXCLUDED.name,
                        exchange = EXCLUDED.exchange,
                        type = EXCLUDED.type
                """, (symbol, name, exchange, stype))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO stock_symbols (symbol, name, exchange, type)
                    VALUES (?, ?, ?, ?)
                """, (symbol, name, exchange, stype))
        conn.commit()
    print(f"Initialized {len(tlv_symbols)} TLV (Tel Aviv) symbols")


@app.get("/portfolio", response_class=HTMLResponse)
async def portfolio_page(request: Request, user: dict = Depends(require_auth)):
    """Render the portfolio page."""
    response = templates.TemplateResponse("portfolio.html", {"request": request, "user": user})
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.get("/api/symbols/search")
async def search_symbols(q: str = "", exchange: str = ""):
    """Search for stock symbols."""
    if len(q) < 1:
        return []

    placeholder = "%s" if USE_POSTGRES else "?"
    like_op = "ILIKE" if USE_POSTGRES else "LIKE"  # ILIKE for case-insensitive in PostgreSQL

    with get_db() as conn:
        # Check if we have cached symbols
        row = conn.execute("SELECT COUNT(*) as cnt FROM stock_symbols").fetchone()
        count = row['cnt'] if USE_POSTGRES else row[0]

        if count == 0:
            # Load symbols from API (first time)
            print("Loading symbols from API (first time)...")
            for ex_code in ["US"]:  # Start with US, add TA later if needed
                symbols = load_exchange_symbols(ex_code)
                if symbols:
                    cache_symbols(ex_code, symbols)

        # Search in cache
        query = f"%{q}%"
        if exchange:
            rows = conn.execute(f"""
                SELECT symbol, name, exchange, type
                FROM stock_symbols
                WHERE (symbol {like_op} {placeholder} OR name {like_op} {placeholder}) AND exchange = {placeholder}
                ORDER BY
                    CASE WHEN symbol {like_op} {placeholder} THEN 0 ELSE 1 END,
                    LENGTH(symbol)
                LIMIT 50
            """, (query, query, exchange, f"{q}%")).fetchall()
        else:
            rows = conn.execute(f"""
                SELECT symbol, name, exchange, type
                FROM stock_symbols
                WHERE symbol {like_op} {placeholder} OR name {like_op} {placeholder}
                ORDER BY
                    CASE WHEN symbol {like_op} {placeholder} THEN 0 ELSE 1 END,
                    LENGTH(symbol)
                LIMIT 50
            """, (query, query, f"{q}%")).fetchall()

        results = [dict(row) for row in rows]

        # If no results and query looks like a US ticker (all caps, 1-5 chars), try yfinance
        if len(results) == 0 and q.upper() == q and 1 <= len(q) <= 5:
            try:
                ticker = yf.Ticker(q.upper())
                info = ticker.info
                if info and info.get('shortName'):
                    results.append({
                        'symbol': q.upper(),
                        'name': info.get('shortName', q.upper()),
                        'exchange': 'US',
                        'type': 'stock'
                    })
            except:
                pass

        return results


@app.get("/api/symbols/exchanges")
async def get_exchanges():
    """Get list of available exchanges with stock counts."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT exchange, COUNT(*) as count
            FROM stock_symbols
            GROUP BY exchange
            ORDER BY count DESC
        """).fetchall()

    exchanges = [
        {"code": "US", "name": "US (NYSE, NASDAQ)", "flag": "🇺🇸"},
        {"code": "TLV", "name": "Tel Aviv Stock Exchange", "flag": "🇮🇱"},
        {"code": "CRYPTO", "name": "Cryptocurrency", "flag": "🪙"},
    ]

    # Add counts
    counts = {row["exchange"]: row["count"] for row in rows}
    for ex in exchanges:
        ex["count"] = counts.get(ex["code"], 0)

    return exchanges


@app.get("/api/symbols/load/{exchange}")
async def load_symbols(exchange: str):
    """Manually load symbols for an exchange."""
    symbols = load_exchange_symbols(exchange.upper())
    if symbols:
        cache_symbols(exchange.upper(), symbols)
        return {"success": True, "count": len(symbols)}
    return {"success": False, "error": "Failed to load symbols"}


@app.get("/api/categories")
async def get_categories(user: dict = Depends(require_auth)):
    """Get all portfolio categories for the current user."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, name, color, icon, sort_order
            FROM portfolio_categories
            WHERE user_id = {placeholder}
            ORDER BY sort_order, name
        """, (user_id,)).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/categories")
async def create_category(request: Request, user: dict = Depends(require_auth)):
    """Create a new portfolio category."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"
    body = await request.json()
    name = body.get("name", "").strip()
    color = body.get("color", "#58a6ff")

    if not name:
        return {"success": False, "error": "Category name is required"}

    try:
        with get_db() as conn:
            conn.execute(
                f"INSERT INTO portfolio_categories (user_id, name, color) VALUES ({placeholder}, {placeholder}, {placeholder})",
                (user_id, name, color)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/categories/{cat_id}")
async def update_category(cat_id: int, request: Request, user: dict = Depends(require_auth)):
    """Update a portfolio category (rename, recolor)."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"
    body = await request.json()
    name = body.get("name")
    color = body.get("color")

    if not name and not color:
        return {"success": False, "error": "Provide name or color to update"}

    try:
        with get_db() as conn:
            # Verify ownership
            cat = conn.execute(
                f"SELECT id FROM portfolio_categories WHERE id = {placeholder} AND user_id = {placeholder}",
                (cat_id, user_id)
            ).fetchone()
            if not cat:
                return {"success": False, "error": "Category not found"}

            updates = []
            params = []
            if name:
                updates.append(f"name = {placeholder}")
                params.append(name.strip())
            if color:
                updates.append(f"color = {placeholder}")
                params.append(color)
            params.extend([cat_id, user_id])

            conn.execute(
                f"UPDATE portfolio_categories SET {', '.join(updates)} WHERE id = {placeholder} AND user_id = {placeholder}",
                tuple(params)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/categories/{cat_id}")
async def delete_category(cat_id: int, user: dict = Depends(require_auth)):
    """Delete a portfolio category."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"
    try:
        with get_db() as conn:
            # Verify ownership
            cat = conn.execute(
                f"SELECT id FROM portfolio_categories WHERE id = {placeholder} AND user_id = {placeholder}",
                (cat_id, user_id)
            ).fetchone()
            if not cat:
                return {"success": False, "error": "Category not found"}
            # Move holdings to uncategorized
            conn.execute(f"UPDATE portfolio SET category_id = NULL WHERE category_id = {placeholder} AND user_id = {placeholder}", (cat_id, user_id))
            conn.execute(f"DELETE FROM portfolio_categories WHERE id = {placeholder} AND user_id = {placeholder}", (cat_id, user_id))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/portfolio/refresh")
async def refresh_portfolio_quotes(request: Request, user: dict = Depends(require_auth)):
    """Force refresh stock quotes for the user's portfolio.
    Returns market status and refreshed data.
    """
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    # Get user's portfolio symbols
    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT DISTINCT symbol FROM portfolio WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

    symbols = [row["symbol"] for row in rows]

    if not symbols:
        return {"success": True, "message": "No holdings to refresh", "refreshed": 0}

    # Check market status
    any_open, market_status, has_markets = check_portfolio_markets_open(symbols)

    if not any_open:
        # Build message about which markets are closed
        closed_markets = []
        if has_markets["us"]:
            closed_markets.append(f"US ({market_status['us']['time']})")
        if has_markets["tlv"]:
            closed_markets.append(f"Tel Aviv ({market_status['tlv']['time']})")
        # Crypto is always open, so if we have crypto but no other markets are open, we can still refresh

        # If only crypto, proceed with refresh
        if has_markets["crypto"] and not has_markets["us"] and not has_markets["tlv"]:
            any_open = True
        else:
            return {
                "success": False,
                "markets_closed": True,
                "message": f"No fresh data available due to markets being closed",
                "market_status": market_status,
                "has_markets": has_markets
            }

    # Fetch fresh quotes for all symbols
    from concurrent.futures import ThreadPoolExecutor, as_completed
    refreshed_count = 0
    quotes = {}

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fetch_quote, s): s for s in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                quote = future.result()
                if quote and quote.get("price"):
                    quotes[symbol] = quote
                    refreshed_count += 1
                    # Update cache in database
                    with get_db() as conn:
                        if USE_POSTGRES:
                            conn.execute("""
                                INSERT INTO stock_history (symbol, price, change, change_pct, fetched_at)
                                VALUES (%s, %s, %s, %s, NOW())
                            """, (symbol, quote["price"], quote.get("change", 0), quote.get("change_pct", 0)))
                        else:
                            conn.execute("""
                                INSERT INTO stock_history (symbol, price, change, change_pct, fetched_at)
                                VALUES (?, ?, ?, ?, datetime('now'))
                            """, (symbol, quote["price"], quote.get("change", 0), quote.get("change_pct", 0)))
            except Exception as e:
                print(f"Error refreshing {symbol}: {e}")

    return {
        "success": True,
        "refreshed": refreshed_count,
        "total": len(symbols),
        "market_status": market_status,
        "message": f"Refreshed {refreshed_count} of {len(symbols)} quotes"
    }


@app.get("/api/portfolio")
async def get_portfolio(request: Request, category_id: int = None, refresh: bool = False, user: dict = Depends(require_auth)):
    """Get the user's portfolio with current prices.

    Args:
        refresh: If True, fetch fresh quotes from Yahoo Finance instead of using cache.
    """
    user_id = user['id']
    TAX_RATE = 0.25  # 25% capital gains tax
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        if category_id:
            rows = conn.execute(f"""
                SELECT p.id, p.symbol, p.name, p.exchange, p.quantity, p.purchase_price,
                       p.category_id, p.added_at, p.custom_dividend_yield, p.tax_exempt,
                       c.name as category_name, c.color as category_color
                FROM portfolio p
                LEFT JOIN portfolio_categories c ON p.category_id = c.id
                WHERE p.user_id = {placeholder} AND p.category_id = {placeholder}
                ORDER BY p.symbol
            """, (user_id, category_id)).fetchall()
        else:
            rows = conn.execute(f"""
                SELECT p.id, p.symbol, p.name, p.exchange, p.quantity, p.purchase_price,
                       p.category_id, p.added_at, p.custom_dividend_yield, p.tax_exempt,
                       c.name as category_name, c.color as category_color
                FROM portfolio p
                LEFT JOIN portfolio_categories c ON p.category_id = c.id
                WHERE p.user_id = {placeholder}
                ORDER BY c.sort_order, c.name, p.symbol
            """, (user_id,)).fetchall()

    portfolio = []
    total_value = 0
    total_cost = 0
    total_gain = 0
    total_annual_dividends = 0
    total_taxable_gain = 0
    total_tax_exempt_gain = 0
    total_estimated_tax = 0
    total_daily_change = 0  # Track total daily change across all positions

    # Get symbols list
    symbols = [row["symbol"] for row in rows]

    # If refresh=True, fetch fresh quotes from Yahoo Finance
    if refresh:
        print(f"[Portfolio] Refresh requested - fetching fresh quotes for {len(symbols)} symbols")
        quotes = {}
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(fetch_quote, s): s for s in symbols}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    quotes[symbol] = future.result()
                except Exception as e:
                    print(f"[Portfolio] Error fetching {symbol}: {e}")
                    quotes[symbol] = None
    else:
        # Use cached quotes from database for instant loading (background fetcher keeps them updated)
        quotes = get_cached_quotes(symbols)

        # For any symbols without cache, fetch live (only happens for newly added stocks)
        missing_symbols = [s for s in symbols if s not in quotes]
        if missing_symbols:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            with ThreadPoolExecutor(max_workers=5) as executor:
                futures = {executor.submit(fetch_quote, s): s for s in missing_symbols}
                for future in as_completed(futures):
                    symbol = futures[future]
                    try:
                        quotes[symbol] = future.result()
                    except:
                        quotes[symbol] = None

    # Use cached analyst recommendations (will fetch missing on-demand)
    recommendations = get_cached_recommendations(symbols)

    # Use cached dividend data (will fetch missing on-demand)
    dividend_data = get_cached_dividends(symbols, fetch_missing=True)
    dividend_cache = {sym: data.get("dividend_yield", 0) for sym, data in dividend_data.items() if data.get("dividend_yield")}

    # Get cached earnings dates
    earnings_dates = get_cached_earnings_dates(symbols)

    # Get cached market data (P/E, market cap, etc.)
    market_data_cache = get_cached_market_data(symbols)

    # Group by category for summary
    category_totals = {}

    for row in rows:
        item = dict(row)

        # Get current price from pre-fetched quotes
        quote = quotes.get(item['symbol'])

        if quote and quote["price"]:
            current_price = quote["price"]
            item["current_price"] = current_price
            item["change"] = quote["change"]
            item["change_pct"] = quote["change_pct"]

            # Calculate daily change for this position (change per share * quantity)
            daily_change_per_share = quote["change"] or 0
            item["daily_change_total"] = round(daily_change_per_share * item["quantity"], 2)
            total_daily_change += item["daily_change_total"]

            # Calculate values
            item["market_value"] = round(current_price * item["quantity"], 2)
            if item["purchase_price"]:
                item["cost_basis"] = round(item["purchase_price"] * item["quantity"], 2)
                item["gain_loss"] = round(item["market_value"] - item["cost_basis"], 2)
                item["gain_loss_pct"] = round((item["gain_loss"] / item["cost_basis"]) * 100, 2) if item["cost_basis"] else 0
            else:
                item["cost_basis"] = None
                item["gain_loss"] = None
                item["gain_loss_pct"] = None

            total_value += item["market_value"]
            if item["cost_basis"]:
                total_cost += item["cost_basis"]
                gain = item["gain_loss"] if item["gain_loss"] else 0
                total_gain += gain

                # Tax calculations
                is_tax_exempt = bool(item.get("tax_exempt", 0))
                item["tax_exempt"] = is_tax_exempt
                if gain > 0:
                    if is_tax_exempt:
                        total_tax_exempt_gain += gain
                        item["estimated_tax"] = 0
                        item["gain_after_tax"] = gain
                    else:
                        total_taxable_gain += gain
                        item["estimated_tax"] = round(gain * TAX_RATE, 2)
                        item["gain_after_tax"] = round(gain - item["estimated_tax"], 2)
                        total_estimated_tax += item["estimated_tax"]
                else:
                    item["estimated_tax"] = 0
                    item["gain_after_tax"] = gain

            # Track category totals
            cat_name = item["category_name"] or "Uncategorized"
            if cat_name not in category_totals:
                category_totals[cat_name] = {"value": 0, "cost": 0, "gain": 0, "color": item["category_color"] or "#6e7681", "count": 0, "daily_change": 0}
            category_totals[cat_name]["value"] += item["market_value"]
            category_totals[cat_name]["count"] += 1
            category_totals[cat_name]["daily_change"] += item.get("daily_change_total", 0) or 0
            if item["cost_basis"]:
                category_totals[cat_name]["cost"] += item["cost_basis"]
                category_totals[cat_name]["gain"] += item["gain_loss"] if item["gain_loss"] else 0

            # Get dividend data for non-crypto stocks
            is_crypto = item["symbol"].endswith("-USD") or "BTC" in item["symbol"] or "ETH" in item["symbol"]
            if not is_crypto:
                # Check for custom dividend yield first (user override)
                custom_yield = item.get("custom_dividend_yield")
                if custom_yield and custom_yield > 0:
                    dividend_yield_pct = custom_yield
                    item["dividend_source"] = "custom"
                else:
                    # Fall back to cached API data (no API call)
                    dividend_yield_pct = dividend_cache.get(item["symbol"], 0)
                    item["dividend_source"] = "api" if dividend_yield_pct > 0 else None

                if dividend_yield_pct > 0:
                    # Calculate dividend from yield
                    annual_div_per_share = current_price * (dividend_yield_pct / 100)
                    item["dividend_yield"] = round(dividend_yield_pct, 2)
                    item["dividend_per_share"] = round(annual_div_per_share, 4)
                    item["annual_dividend"] = round(annual_div_per_share * item["quantity"], 2)
                    total_annual_dividends += item["annual_dividend"]
                else:
                    item["dividend_yield"] = 0
                    item["dividend_per_share"] = 0
                    item["annual_dividend"] = 0
            else:
                item["dividend_yield"] = None
                item["dividend_per_share"] = None
                item["annual_dividend"] = None
                item["dividend_source"] = None
        else:
            item["current_price"] = None
            item["change"] = 0
            item["change_pct"] = 0
            item["daily_change_total"] = 0
            item["market_value"] = 0
            item["cost_basis"] = None
            item["gain_loss"] = None
            item["gain_loss_pct"] = None
            item["dividend_yield"] = None
            item["dividend_per_share"] = None
            item["annual_dividend"] = None

        # Add analyst recommendation
        rec = recommendations.get(item["symbol"])
        if rec:
            item["analyst_rating"] = rec["rating"]
            item["analyst_rating_color"] = rec["rating_color"]
            item["analyst_score"] = rec["score"]
            item["analyst_count"] = rec["total_analysts"]
        else:
            item["analyst_rating"] = None
            item["analyst_rating_color"] = None
            item["analyst_score"] = None
            item["analyst_count"] = None

        # Add next earnings date
        item["next_earnings_date"] = earnings_dates.get(item["symbol"])

        # Add market data (P/E, market cap, etc.)
        mkt_data = market_data_cache.get(item["symbol"], {})
        item["market_cap"] = mkt_data.get("market_cap")
        item["pe_ratio"] = mkt_data.get("pe_ratio")
        item["forward_pe"] = mkt_data.get("forward_pe")
        item["ps_ratio"] = mkt_data.get("ps_ratio")
        item["forward_ps"] = mkt_data.get("forward_ps")
        item["revenue"] = mkt_data.get("revenue")
        item["sector"] = mkt_data.get("sector")
        item["industry"] = mkt_data.get("industry")

        portfolio.append(item)

    # ========== Attach purchase lots to each holding ==========
    try:
        portfolio_ids = [h["id"] for h in portfolio]
        lots_by_portfolio = {}
        if portfolio_ids:
            with get_db() as conn:
                # Build IN clause
                in_placeholders = ','.join([placeholder] * len(portfolio_ids))
                lot_rows = conn.execute(f"""
                    SELECT id, portfolio_id, quantity, purchase_price, purchase_date, created_at
                    FROM portfolio_lots
                    WHERE portfolio_id IN ({in_placeholders})
                    ORDER BY purchase_date ASC, created_at ASC
                """, tuple(portfolio_ids)).fetchall()

                for lot in lot_rows:
                    lot_dict = dict(lot) if hasattr(lot, 'keys') else {
                        'id': lot[0], 'portfolio_id': lot[1], 'quantity': lot[2],
                        'purchase_price': lot[3], 'purchase_date': lot[4], 'created_at': lot[5]
                    }
                    pid = lot_dict['portfolio_id']
                    if pid not in lots_by_portfolio:
                        lots_by_portfolio[pid] = []
                    lots_by_portfolio[pid].append(lot_dict)

        for item in portfolio:
            holding_lots = lots_by_portfolio.get(item["id"], [])
            current_price = item.get("current_price")
            for lot in holding_lots:
                if current_price and lot.get("purchase_price"):
                    lot["current_value"] = round(current_price * lot["quantity"], 2)
                    lot["cost_basis"] = round(lot["purchase_price"] * lot["quantity"], 2)
                    lot["gain_loss"] = round(lot["current_value"] - lot["cost_basis"], 2)
                    lot["gain_loss_pct"] = round((lot["gain_loss"] / lot["cost_basis"]) * 100, 2) if lot["cost_basis"] else 0
                else:
                    lot["current_value"] = None
                    lot["cost_basis"] = round(lot["purchase_price"] * lot["quantity"], 2) if lot.get("purchase_price") else None
                    lot["gain_loss"] = None
                    lot["gain_loss_pct"] = None
            item["lots"] = holding_lots
            item["lots_count"] = len(holding_lots)
    except Exception as e:
        print(f"[Portfolio] Error fetching lots: {e}")
        for item in portfolio:
            item["lots"] = []
            item["lots_count"] = 0

    return {
        "holdings": portfolio,
        "summary": {
            "total_value": round(total_value, 2),
            "total_cost": round(total_cost, 2),
            "total_gain": round(total_gain, 2),
            "total_gain_pct": round((total_gain / total_cost) * 100, 2) if total_cost else 0,
            "holdings_count": len(portfolio),
            "total_annual_dividends": round(total_annual_dividends, 2),
            "total_monthly_dividends": round(total_annual_dividends / 12, 2),
            "total_daily_change": round(total_daily_change, 2),
            "total_daily_change_pct": round((total_daily_change / (total_value - total_daily_change)) * 100, 2) if (total_value - total_daily_change) > 0 else 0
        },
        "tax_summary": {
            "tax_rate": TAX_RATE,
            "taxable_gain": round(total_taxable_gain, 2),
            "tax_exempt_gain": round(total_tax_exempt_gain, 2),
            "estimated_tax": round(total_estimated_tax, 2),
            "gain_after_tax": round(total_gain - total_estimated_tax, 2)
        },
        "by_category": {
            name: {
                "value": round(data["value"], 2),
                "cost": round(data["cost"], 2),
                "gain": round(data["gain"], 2),
                "color": data["color"],
                "pct_of_total": round((data["value"] / total_value) * 100, 2) if total_value else 0,
                "count": data["count"],
                "daily_change": round(data["daily_change"], 2),
                "daily_change_pct": round((data["daily_change"] / (data["value"] - data["daily_change"])) * 100, 2)
                if (data["value"] - data["daily_change"]) > 0 else 0
            }
            for name, data in category_totals.items()
        }
    }


@app.post("/api/portfolio")
async def add_to_portfolio(request: Request, user: dict = Depends(require_auth)):
    """Add a stock to the portfolio (with purchase lot tracking)."""
    user_id = user['id']
    body = await request.json()
    symbol = body.get("symbol", "").upper()
    name = body.get("name", "")
    exchange = body.get("exchange", "")
    quantity = float(body.get("quantity", 0))
    purchase_price = body.get("purchase_price")
    purchase_date = body.get("purchase_date")
    category_id = body.get("category_id")
    placeholder = "%s" if USE_POSTGRES else "?"

    if not symbol or quantity <= 0:
        return {"success": False, "error": "Invalid symbol or quantity"}

    if not purchase_date:
        from datetime import datetime as dt_now
        purchase_date = dt_now.now().strftime("%Y-%m-%d")

    try:
        with get_db() as conn:
            # Find existing holding for this symbol
            # If category_id is specified, match exact category; otherwise find ANY existing holding
            if category_id is not None:
                existing = conn.execute(
                    f"SELECT id, quantity, purchase_price FROM portfolio WHERE user_id = {placeholder} AND symbol = {placeholder} AND category_id = {placeholder} ORDER BY id LIMIT 1",
                    (user_id, symbol, category_id)
                ).fetchone()
            else:
                # No category specified — find any existing holding with this symbol (prefer uncategorized, then any)
                existing = conn.execute(
                    f"SELECT id, quantity, purchase_price FROM portfolio WHERE user_id = {placeholder} AND symbol = {placeholder} ORDER BY CASE WHEN category_id IS NULL THEN 0 ELSE 1 END, id LIMIT 1",
                    (user_id, symbol)
                ).fetchone()

            if existing:
                portfolio_id = existing["id"] if isinstance(existing, dict) else existing[0]
                existing_qty = existing["quantity"] if isinstance(existing, dict) else existing[1]
                existing_price = existing["purchase_price"] if isinstance(existing, dict) else existing[2]

                # Check if this holding has any lots — if not, create a seed lot for the existing shares
                lot_count = conn.execute(
                    f"SELECT COUNT(*) FROM portfolio_lots WHERE portfolio_id = {placeholder}",
                    (portfolio_id,)
                ).fetchone()
                lot_count_val = lot_count[0] if isinstance(lot_count, (tuple, list)) else list(lot_count.values())[0]

                if lot_count_val == 0 and existing_qty and existing_qty > 0:
                    # Create seed lot for legacy holding (before lot system existed)
                    conn.execute(f"""
                        INSERT INTO portfolio_lots (user_id, portfolio_id, quantity, purchase_price, purchase_date)
                        VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                    """, (user_id, portfolio_id, existing_qty, existing_price or 0, '2020-01-01'))

                # Create a new lot
                conn.execute(f"""
                    INSERT INTO portfolio_lots (user_id, portfolio_id, quantity, purchase_price, purchase_date)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (user_id, portfolio_id, quantity, purchase_price, purchase_date))

                # Recalculate aggregates from all lots
                agg = conn.execute(f"""
                    SELECT SUM(quantity) as total_qty,
                           SUM(quantity * purchase_price) / SUM(quantity) as weighted_avg_price
                    FROM portfolio_lots
                    WHERE portfolio_id = {placeholder}
                """, (portfolio_id,)).fetchone()

                total_qty = agg["total_qty"] if isinstance(agg, dict) else agg[0]
                weighted_avg = agg["weighted_avg_price"] if isinstance(agg, dict) else agg[1]

                conn.execute(f"""
                    UPDATE portfolio SET quantity = {placeholder}, purchase_price = {placeholder}
                    WHERE id = {placeholder}
                """, (total_qty, round(weighted_avg, 4), portfolio_id))

                conn.commit()
                return {"success": True, "message": f"Added lot: {quantity} {symbol} @ ${purchase_price}"}
            else:
                # Insert new holding + first lot
                tax_exempt = body.get("tax_exempt", 0)
                env_id = user.get('environment_id', 1)
                conn.execute(f"""
                    INSERT INTO portfolio (symbol, name, exchange, quantity, purchase_price, category_id, tax_exempt, user_id, environment_id)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (symbol, name, exchange, quantity, purchase_price, category_id, tax_exempt, user_id, env_id))

                # Get ID of newly inserted portfolio row
                if USE_POSTGRES:
                    portfolio_id = conn.execute("SELECT lastval()").fetchone()[0]
                else:
                    portfolio_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                # Create the first lot
                conn.execute(f"""
                    INSERT INTO portfolio_lots (user_id, portfolio_id, quantity, purchase_price, purchase_date)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (user_id, portfolio_id, quantity, purchase_price, purchase_date))

                conn.commit()

                # Trigger on-demand fetching of dividend and analyst data for this new stock
                import threading
                def fetch_stock_data_async(sym):
                    try:
                        get_cached_dividends([sym], fetch_missing=True)
                        get_cached_recommendations([sym], fetch_missing=True)
                    except Exception as e:
                        print(f"Background fetch for {sym}: {e}")

                threading.Thread(target=fetch_stock_data_async, args=(symbol,), daemon=True).start()

                return {"success": True, "message": f"Added {symbol} to portfolio"}

    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/portfolio/{item_id}")
async def update_portfolio_item(item_id: int, request: Request):
    """Update a portfolio item."""
    body = await request.json()

    updates = []
    params = []

    if "quantity" in body:
        updates.append("quantity = ?")
        params.append(float(body["quantity"]))
    if "purchase_price" in body:
        updates.append("purchase_price = ?")
        params.append(float(body["purchase_price"]) if body["purchase_price"] else None)
    if "category_id" in body:
        updates.append("category_id = ?")
        params.append(int(body["category_id"]) if body["category_id"] else None)
    if "custom_dividend_yield" in body:
        updates.append("custom_dividend_yield = ?")
        params.append(float(body["custom_dividend_yield"]) if body["custom_dividend_yield"] else None)
    if "tax_exempt" in body:
        updates.append("tax_exempt = ?")
        params.append(1 if body["tax_exempt"] else 0)

    if not updates:
        return {"success": False, "error": "No updates provided"}

    params.append(item_id)

    try:
        with get_db() as conn:
            conn.execute(f"UPDATE portfolio SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/portfolio/all")
async def delete_all_portfolio(request: Request, user: dict = Depends(require_auth)):
    """Delete all portfolio data for testing. Only available to john@rapydo.io."""
    # Security check - only allow john@rapydo.io
    if user.get('email') != 'john@rapydo.io':
        raise HTTPException(status_code=403, detail="This action is only available for test accounts")

    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    try:
        with get_db() as conn:
            # Delete portfolio holdings
            conn.execute(f"DELETE FROM portfolio WHERE user_id = {placeholder}", (user_id,))
            # Delete portfolio snapshots
            conn.execute(f"DELETE FROM portfolio_snapshots WHERE user_id = {placeholder}", (user_id,))
            conn.commit()
        return {"success": True, "message": "All portfolio data deleted"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/portfolio/{item_id}")
async def delete_portfolio_item(item_id: int):
    """Remove a stock from the portfolio."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM portfolio WHERE id = ?", (item_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/portfolio/lots/{lot_id}")
async def delete_portfolio_lot(lot_id: int, user: dict = Depends(require_auth)):
    """Delete a specific purchase lot. If it's the last lot, delete the holding too."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    try:
        with get_db() as conn:
            # Get the lot and verify ownership
            lot = conn.execute(f"""
                SELECT l.id, l.portfolio_id, l.user_id
                FROM portfolio_lots l
                WHERE l.id = {placeholder} AND l.user_id = {placeholder}
            """, (lot_id, user_id)).fetchone()

            if not lot:
                return {"success": False, "error": "Lot not found"}

            portfolio_id = lot["portfolio_id"] if isinstance(lot, dict) else lot[1]

            # Delete the lot
            conn.execute(f"DELETE FROM portfolio_lots WHERE id = {placeholder}", (lot_id,))

            # Check if there are remaining lots
            remaining = conn.execute(f"""
                SELECT COUNT(*) as cnt, COALESCE(SUM(quantity), 0) as total_qty,
                       CASE WHEN SUM(quantity) > 0
                            THEN SUM(quantity * purchase_price) / SUM(quantity)
                            ELSE 0 END as weighted_avg
                FROM portfolio_lots WHERE portfolio_id = {placeholder}
            """, (portfolio_id,)).fetchone()

            cnt = remaining["cnt"] if isinstance(remaining, dict) else remaining[0]

            if cnt == 0:
                # No lots remaining - delete the holding entirely
                conn.execute(f"DELETE FROM portfolio WHERE id = {placeholder}", (portfolio_id,))
            else:
                total_qty = remaining["total_qty"] if isinstance(remaining, dict) else remaining[1]
                weighted_avg = remaining["weighted_avg"] if isinstance(remaining, dict) else remaining[2]
                # Update parent with new aggregates
                conn.execute(f"""
                    UPDATE portfolio SET quantity = {placeholder}, purchase_price = {placeholder}
                    WHERE id = {placeholder}
                """, (total_qty, round(weighted_avg, 4), portfolio_id))

            conn.commit()
            return {"success": True, "message": "Lot deleted", "holding_deleted": cnt == 0}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== USERS ==============

DEFAULT_USER_ID = 1  # DEPRECATED - only used for migration, all API routes now require auth


def get_user_id_from_request(request: Request) -> int:
    """Get user_id from authenticated request. Must be called after require_auth."""
    user = getattr(request.state, 'user', None)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user['id']


def get_environment_id_from_request(request: Request) -> int:
    """Get environment_id from authenticated request. Must be called after require_auth."""
    return getattr(request.state, 'environment_id', None) or 1


@app.get("/api/users")
async def get_users():
    """Get all users."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, username, email, display_name, created_at
            FROM users ORDER BY id
        """).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/users/{user_id}")
async def get_user(user_id: int):
    """Get a specific user."""
    with get_db() as conn:
        row = conn.execute("""
            SELECT id, username, email, display_name, created_at
            FROM users WHERE id = ?
        """, (user_id,)).fetchone()
    if row:
        return dict(row)
    return {"error": "User not found"}


@app.post("/api/users")
async def create_user(request: Request):
    """Create a new user."""
    body = await request.json()
    username = body.get("username", "").strip()
    email = body.get("email", "").strip() or None
    display_name = body.get("display_name", "").strip() or username

    if not username:
        return {"success": False, "error": "Username is required"}

    try:
        user_id = create_user_account(
            username=username,
            email=email or "",
            display_name=display_name
        )
        return {"success": True, "user_id": user_id}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/user/country")
async def set_user_country(request: Request, user: dict = Depends(require_auth)):
    """Set the user's country of residence for tax optimization."""
    user_id = user['id']
    body = await request.json()
    country = body.get("country", "").strip()

    if not country:
        return {"success": False, "error": "Country is required"}

    placeholder = "%s" if USE_POSTGRES else "?"

    try:
        with get_db() as conn:
            conn.execute(f"""
                UPDATE users SET country = {placeholder} WHERE id = {placeholder}
            """, (country, user_id))
            conn.commit()
        return {"success": True, "country": country}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== PORTFOLIO STATS ==============

@app.get("/api/portfolio/stats")
async def get_portfolio_stats(request: Request, user: dict = Depends(require_auth)):
    """
    Get comprehensive portfolio statistics including:
    - YTD stats (for tax purposes)
    - All-time stats with returns
    - Realized gains from closed positions
    """
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"
    current_year = datetime.now().year

    with get_db() as conn:
        # First check if user has set their investment start date
        user_row = conn.execute(f"""
            SELECT investment_start_date
            FROM users
            WHERE id = {placeholder}
        """, (user_id,)).fetchone()

        user_investment_date = None
        if user_row and user_row['investment_start_date']:
            user_investment_date = str(user_row['investment_start_date'])[:10]

        # Get first portfolio snapshot date (fallback)
        inception_row = conn.execute(f"""
            SELECT MIN(created_at) as inception_date
            FROM portfolio_snapshots
            WHERE user_id = {placeholder}
        """, (user_id,)).fetchone()

        snapshot_inception_date = None
        if inception_row and inception_row['inception_date']:
            snapshot_inception_date = str(inception_row['inception_date'])[:10]

        # Use user-specified date if available, otherwise use snapshot date
        inception_date = user_investment_date or snapshot_inception_date

        # Get Jan 1st snapshot for YTD calculation
        jan1_value = None
        jan1_cost = None
        if USE_POSTGRES:
            jan1_row = conn.execute(f"""
                SELECT total_value, total_cost
                FROM portfolio_snapshots
                WHERE user_id = %s AND created_at >= '{current_year}-01-01'
                ORDER BY created_at ASC
                LIMIT 1
            """, (user_id,)).fetchone()
        else:
            jan1_row = conn.execute(f"""
                SELECT total_value, total_cost
                FROM portfolio_snapshots
                WHERE user_id = ? AND created_at >= '{current_year}-01-01'
                ORDER BY created_at ASC
                LIMIT 1
            """, (user_id,)).fetchone()

        if jan1_row:
            jan1_value = jan1_row['total_value']
            jan1_cost = jan1_row['total_cost']

        # Get current portfolio summary
        current_row = conn.execute(f"""
            SELECT total_value, total_cost, total_gain, total_gain_pct
            FROM portfolio_snapshots
            WHERE user_id = {placeholder}
            ORDER BY created_at DESC
            LIMIT 1
        """, (user_id,)).fetchone()

        total_value = current_row['total_value'] if current_row else 0
        total_cost = current_row['total_cost'] if current_row else 0
        total_gain = current_row['total_gain'] if current_row else 0
        total_gain_pct = current_row['total_gain_pct'] if current_row else 0

        # Calculate YTD unrealized gain
        ytd_unrealized = None
        if jan1_value is not None:
            ytd_unrealized = total_value - jan1_value

        # Get realized gains from closed_positions table (if it exists)
        realized_gain = None
        realized_gain_pct = None
        realized_value = None
        realized_cost_basis = None
        closed_positions_count = 0
        ytd_realized = None
        ytd_dividends = None

        try:
            # Check if closed_positions table exists
            if USE_POSTGRES:
                table_check = conn.execute("""
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables
                        WHERE table_name = 'closed_positions'
                    )
                """).fetchone()
                has_closed_positions = table_check[0] if table_check else False
            else:
                table_check = conn.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name='closed_positions'
                """).fetchone()
                has_closed_positions = table_check is not None

            if has_closed_positions:
                # Get all-time realized gains
                realized_row = conn.execute(f"""
                    SELECT
                        SUM(sale_value - cost_basis) as total_gain,
                        SUM(sale_value) as total_value,
                        SUM(cost_basis) as total_cost,
                        COUNT(*) as count
                    FROM closed_positions
                    WHERE user_id = {placeholder}
                """, (user_id,)).fetchone()

                if realized_row and realized_row['total_gain'] is not None:
                    realized_gain = realized_row['total_gain']
                    realized_value = realized_row['total_value']
                    realized_cost_basis = realized_row['total_cost']
                    closed_positions_count = realized_row['count'] or 0
                    if realized_cost_basis and realized_cost_basis > 0:
                        realized_gain_pct = (realized_gain / realized_cost_basis) * 100

                # Get YTD realized gains
                if USE_POSTGRES:
                    ytd_realized_row = conn.execute(f"""
                        SELECT SUM(sale_value - cost_basis) as ytd_gain
                        FROM closed_positions
                        WHERE user_id = %s AND sale_date >= '{current_year}-01-01'
                    """, (user_id,)).fetchone()
                else:
                    ytd_realized_row = conn.execute(f"""
                        SELECT SUM(sale_value - cost_basis) as ytd_gain
                        FROM closed_positions
                        WHERE user_id = ? AND sale_date >= '{current_year}-01-01'
                    """, (user_id,)).fetchone()

                if ytd_realized_row and ytd_realized_row['ytd_gain'] is not None:
                    ytd_realized = ytd_realized_row['ytd_gain']

        except Exception as e:
            print(f"[Stats] Error fetching closed positions: {e}")

        # Check for dividend_payments table
        try:
            if USE_POSTGRES:
                div_table_check = conn.execute("""
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables
                        WHERE table_name = 'dividend_payments'
                    )
                """).fetchone()
                has_dividends_table = div_table_check[0] if div_table_check else False
            else:
                div_table_check = conn.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name='dividend_payments'
                """).fetchone()
                has_dividends_table = div_table_check is not None

            if has_dividends_table:
                # Get YTD dividends
                if USE_POSTGRES:
                    ytd_div_row = conn.execute(f"""
                        SELECT SUM(amount) as ytd_dividends
                        FROM dividend_payments
                        WHERE user_id = %s AND payment_date >= '{current_year}-01-01'
                    """, (user_id,)).fetchone()
                else:
                    ytd_div_row = conn.execute(f"""
                        SELECT SUM(amount) as ytd_dividends
                        FROM dividend_payments
                        WHERE user_id = ? AND payment_date >= '{current_year}-01-01'
                    """, (user_id,)).fetchone()

                if ytd_div_row and ytd_div_row['ytd_dividends'] is not None:
                    ytd_dividends = ytd_div_row['ytd_dividends']

        except Exception as e:
            print(f"[Stats] Error fetching dividends: {e}")

        # Calculate annualized return (simple CAGR)
        annualized_xirr = None
        if inception_date and total_cost > 0:
            try:
                inception_dt = datetime.strptime(inception_date, "%Y-%m-%d")
                days_held = (datetime.now() - inception_dt).days
                if days_held > 30:  # At least 30 days of history
                    years = days_held / 365.0
                    total_return = total_gain / total_cost
                    # CAGR formula: (1 + total_return)^(1/years) - 1
                    if total_return > -1:  # Avoid math error
                        annualized_xirr = (pow(1 + total_return, 1.0 / years) - 1) * 100
            except Exception as e:
                print(f"[Stats] Error calculating annualized return: {e}")

    return {
        # YTD Stats (for tax purposes)
        "ytd_realized_gain": ytd_realized,
        "ytd_dividends": ytd_dividends,
        "ytd_unrealized_gain": ytd_unrealized,

        # All-Time Stats
        "all_time_change": total_gain,
        "all_time_change_pct": total_gain_pct,
        "annualized_xirr": annualized_xirr,
        "unannualized_xirr": total_gain_pct,  # Same as total return %
        "return_2y": None,  # TODO: Calculate from snapshots
        "return_5y": None,  # TODO: Calculate from snapshots
        "return_10y": None,  # TODO: Calculate from snapshots
        "total_value": total_value,
        "total_cost_basis": total_cost,
        "total_dividends_received": None,  # From dividend_payments if available
        "inception_date": inception_date,

        # Realized Gains (Closed Positions)
        "realized_gain": realized_gain,
        "realized_gain_pct": realized_gain_pct,
        "realized_value": realized_value,
        "realized_cost_basis": realized_cost_basis,
        "closed_positions_count": closed_positions_count
    }


# ============== PORTFOLIO HISTORY ==============

@app.get("/api/portfolio/history")
async def get_portfolio_history(request: Request, limit: int = 100, user: dict = Depends(require_auth)):
    """Get portfolio value history (snapshots over time)."""
    user_id = user['id']
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, total_value, total_cost, total_gain, total_gain_pct,
                   holdings_count, created_at
            FROM portfolio_snapshots
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, limit)).fetchall()

    return [dict(row) for row in rows]


@app.get("/api/portfolio/history/chart")
async def get_portfolio_chart_data(request: Request, days: int = 30, user: dict = Depends(require_auth)):
    """Get portfolio value data for charting with top holdings per snapshot."""
    user_id = user['id']
    with get_db() as conn:
        if USE_POSTGRES:
            if days == 0:  # "All" time
                rows = conn.execute("""
                    SELECT total_value, total_cost, total_gain, total_gain_pct, stocks_value, snapshot_data, created_at
                    FROM portfolio_snapshots
                    WHERE user_id = %s
                    ORDER BY created_at ASC
                """, (user_id,)).fetchall()
            else:
                rows = conn.execute(f"""
                    SELECT total_value, total_cost, total_gain, total_gain_pct, stocks_value, snapshot_data, created_at
                    FROM portfolio_snapshots
                    WHERE user_id = %s
                      AND created_at >= NOW() - INTERVAL '{days} days'
                    ORDER BY created_at ASC
                """, (user_id,)).fetchall()
        else:
            if days == 0:  # "All" time
                rows = conn.execute("""
                    SELECT total_value, total_cost, total_gain, total_gain_pct, stocks_value, snapshot_data, created_at
                    FROM portfolio_snapshots
                    WHERE user_id = ?
                    ORDER BY created_at ASC
                """, (user_id,)).fetchall()
            else:
                rows = conn.execute("""
                    SELECT total_value, total_cost, total_gain, total_gain_pct, stocks_value, snapshot_data, created_at
                    FROM portfolio_snapshots
                    WHERE user_id = ?
                      AND created_at >= datetime('now', ?)
                    ORDER BY created_at ASC
                """, (user_id, f'-{days} days')).fetchall()

    # Process rows and extract top holdings for each snapshot
    data_points = []
    for row in rows:
        point = {
            "timestamp": row["created_at"],
            "total_value": row["total_value"] or 0,
            "stocks_value": row["stocks_value"] if row["stocks_value"] is not None else (row["total_value"] or 0),
            "total_cost": row["total_cost"] or 0,
            "total_gain": row["total_gain"] or 0,
            "total_gain_pct": row["total_gain_pct"] or 0,
            "top_holdings": []
        }

        # Parse snapshot_data to get top holdings
        if row["snapshot_data"]:
            try:
                holdings = json.loads(row["snapshot_data"])
                if isinstance(holdings, list):
                    # Sort by market_value and get top 5
                    sorted_holdings = sorted(
                        [h for h in holdings if h.get("market_value", 0) > 0],
                        key=lambda x: x.get("market_value", 0),
                        reverse=True
                    )[:5]
                    point["top_holdings"] = [
                        {
                            "symbol": h.get("symbol", ""),
                            "value": h.get("market_value", 0),
                            "change_pct": h.get("change_pct", 0)
                        }
                        for h in sorted_holdings
                    ]
            except (json.JSONDecodeError, TypeError):
                pass

        data_points.append(point)

    return {"data_points": data_points}


@app.get("/api/portfolio/history/{snapshot_id}")
async def get_portfolio_snapshot(request: Request, snapshot_id: int, user: dict = Depends(require_auth)):
    """Get a specific portfolio snapshot with full details."""
    import json
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        row = conn.execute(f"""
            SELECT id, user_id, total_value, total_cost, total_gain, total_gain_pct,
                   holdings_count, snapshot_data, created_at
            FROM portfolio_snapshots
            WHERE id = {placeholder} AND user_id = {placeholder}
        """, (snapshot_id, user_id)).fetchone()

    if not row:
        return {"error": "Snapshot not found"}

    result = dict(row)
    if result["snapshot_data"]:
        result["holdings"] = json.loads(result["snapshot_data"])
        del result["snapshot_data"]

    return result


@app.post("/api/portfolio/snapshot")
async def trigger_snapshot(request: Request, user: dict = Depends(require_auth)):
    """Manually trigger a portfolio snapshot."""
    user_id = user['id']
    success = save_portfolio_snapshot(user_id)
    if success:
        return {"success": True, "message": "Snapshot saved"}
    return {"success": False, "error": "No portfolio holdings to snapshot"}


@app.post("/api/portfolio/analyze")
async def analyze_position(request: Request, user: dict = Depends(require_auth)):
    """Analyze a stock position using Claude AI."""
    import anthropic

    if not ANTHROPIC_API_KEY:
        return {"error": "AI analysis not configured. Please set ANTHROPIC_API_KEY."}

    try:
        body = await request.json()
        symbol = body.get("symbol", "")
        quantity = body.get("quantity", 0)

        if not symbol:
            return {"error": "Symbol is required"}

        prompt = f"""I have {quantity} stocks of {symbol}. I want you to look on the last year performance of this company, in terms of revenue growth, profitability, beating or missing analysts expectation. I also want you to go to their Investors Relation page online, and summarize in simple words, for everyday joe what the CEO said, and what is their forward looking statement for this company.

Make it short and crisp for non-investors.

Format your response using Markdown with:
- Clear section headers (use ##)
- Bullet points for key information
- Emojis where they add clarity (📈 📉 💰 🎯 📊 💡 ⚠️)
- Bold for important numbers and insights
- Keep paragraphs short
- Make it feel like a friendly report, not raw data"""

        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1024,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        analysis = message.content[0].text
        return {"analysis": analysis, "symbol": symbol}

    except anthropic.APIError as e:
        print(f"Anthropic API error: {e}")
        return {"error": "AI service temporarily unavailable. Please try again."}
    except Exception as e:
        print(f"Analysis error: {e}")
        return {"error": f"Analysis failed: {str(e)}"}


@app.post("/api/analyst/analyze")
async def proxy_analyst(request: Request, user: dict = Depends(require_auth)):
    """Proxy to AnalystAgent service - returns structured JSON for iOS app."""
    import re
    body = await request.json()
    ticker = body.get("ticker", "").upper()
    user_id = user.get("id", 1)

    # Check for cached JSON analysis first
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT analysis_json, updated_at FROM stock_analyses_json
                WHERE user_id = %s AND ticker = %s
            """, (user_id, ticker)).fetchone()
        else:
            row = conn.execute("""
                SELECT analysis_json, updated_at FROM stock_analyses_json
                WHERE user_id = ? AND ticker = ?
            """, (user_id, ticker)).fetchone()

        if row and row[0]:
            try:
                cached_analysis = json.loads(row[0])
                return {
                    "ticker": ticker,
                    "analysis": cached_analysis,
                    "generated_at": row[1].isoformat() if hasattr(row[1], 'isoformat') else str(row[1]),
                    "cached": True
                }
            except json.JSONDecodeError:
                pass  # Cache invalid, fetch fresh

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{ANALYST_AGENT_URL}/analyze",
                json=body,
                timeout=180.0  # Extended timeout for AI analysis
            )
            result = response.json()

            # Try to parse the analysis string into structured JSON
            analysis_str = result.get("analysis", "")
            if isinstance(analysis_str, str) and analysis_str:
                try:
                    # Extract JSON from markdown code block or raw JSON
                    json_match = re.search(r'```json\s*(.*?)\s*```', analysis_str, re.DOTALL)
                    if json_match:
                        json_str = json_match.group(1)
                    else:
                        json_start = analysis_str.find('{')
                        json_end = analysis_str.rfind('}')
                        if json_start != -1 and json_end != -1:
                            json_str = analysis_str[json_start:json_end+1]
                        else:
                            json_str = None

                    if json_str:
                        parsed_data = json.loads(json_str)

                        # Fetch and add market data
                        stock_meta = {}
                        try:
                            meta_response = await client.get(
                                f"{ANALYST_AGENT_URL.replace(':8001', ':8000')}/api/market-data/{ticker}",
                                timeout=5.0
                            )
                            if meta_response.status_code == 200:
                                stock_meta = meta_response.json()
                        except:
                            pass

                        if stock_meta:
                            parsed_data["market_data"] = {
                                "price": stock_meta.get("current_price"),
                                "market_cap": stock_meta.get("market_cap"),
                                "pe_ratio": stock_meta.get("pe_ratio"),
                                "ps_ratio": stock_meta.get("ps_ratio"),
                                "forward_pe": stock_meta.get("forward_pe"),
                                "dividend_yield": stock_meta.get("dividend_yield"),
                                "fifty_two_week_high": stock_meta.get("fifty_two_week_high"),
                                "fifty_two_week_low": stock_meta.get("fifty_two_week_low")
                            }

                        # Cache the parsed JSON
                        with get_db() as conn:
                            if USE_POSTGRES:
                                conn.execute("""
                                    INSERT INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                                    VALUES (%s, %s, %s, NOW())
                                    ON CONFLICT (user_id, ticker) DO UPDATE SET
                                        analysis_json = EXCLUDED.analysis_json,
                                        updated_at = NOW()
                                """, (user_id, ticker, json.dumps(parsed_data)))
                            else:
                                conn.execute("""
                                    INSERT OR REPLACE INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                                    VALUES (?, ?, ?, datetime('now'))
                                """, (user_id, ticker, json.dumps(parsed_data)))

                        return {
                            "ticker": ticker,
                            "analysis": parsed_data,
                            "generated_at": result.get("generated_at")
                        }
                except json.JSONDecodeError as e:
                    print(f"Failed to parse analysis JSON for {ticker}: {e}")

            # Return raw result if parsing failed
            return result
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available. Please ensure it's running on port 8001."}
    except httpx.TimeoutException:
        return {"error": "Analysis request timed out. Please try again."}
    except Exception as e:
        print(f"Analyst proxy error: {e}")
        return {"error": f"Analysis failed: {str(e)}"}


def _render_analysis_json_as_html(ticker: str, data: dict, updated_at) -> str:
    """Render cached JSON analysis data as HTML for the iframe (cross-device cache)."""
    company = data.get("company", {})
    assessment = data.get("assessment", {})
    direction = assessment.get("direction_next_quarter", {})
    metrics = data.get("extracted_metrics", [])
    growth = data.get("growth_calculations", {}).get("last_two_quarters", {})
    market_data = data.get("market_data", {})
    rationale = assessment.get("rationale", [])
    risks = assessment.get("key_risks", [])
    limitations = assessment.get("limitations", [])
    documents = data.get("documents", [])

    direction_label = direction.get("label", "N/A")
    direction_color = "#7ee787" if direction_label.lower() == "up" else "#f85149"
    confidence = direction.get("confidence", 0)

    # Market data grid
    market_items = []
    if market_data:
        for label, key in [("Market Cap", "market_cap"), ("P/E Ratio", "pe_ratio"), ("P/S Ratio", "ps_ratio"),
                           ("Forward P/E", "forward_pe"), ("Dividend Yield", "dividend_yield")]:
            val = market_data.get(key)
            if val is not None:
                if key == "market_cap":
                    if val >= 1e12: display = f"${val/1e12:.1f}T"
                    elif val >= 1e9: display = f"${val/1e9:.1f}B"
                    else: display = f"${val/1e6:.0f}M"
                elif key == "dividend_yield":
                    display = f"{val:.2f}%"
                else:
                    display = f"{val:.1f}"
                market_items.append(f'<div class="market-item"><span class="market-label">{label}</span><span class="market-value">{display}</span></div>')

    # Growth items
    growth_items = []
    for label, key in [("Revenue QoQ", "revenue_qoq_growth_pct_latest"), ("Revenue YoY", "revenue_yoy_growth_pct_latest"),
                       ("FCF QoQ", "free_cash_flow_qoq_growth_pct_latest")]:
        val = growth.get(key)
        if val is not None:
            color = "#7ee787" if val >= 0 else "#f85149"
            growth_items.append(f'<div class="growth-item"><span class="growth-label">{label}</span><span class="growth-value" style="color:{color}">{"+" if val >= 0 else ""}{val:.1f}%</span></div>')

    # Quarterly metrics table
    metrics_rows = ""
    for m in metrics[:8]:
        def fmt_metric(v):
            if v is None: return "—"
            if isinstance(v, dict):
                fv = v.get("formatted_value", "—")
                return fv
            return str(v)
        metrics_rows += f"""<tr>
            <td>{m.get('quarter', '—')}</td>
            <td>{fmt_metric(m.get('revenue'))}</td>
            <td>{fmt_metric(m.get('net_income_or_loss'))}</td>
            <td>{fmt_metric(m.get('free_cash_flow'))}</td>
        </tr>"""

    rationale_html = "".join(f"<li>{r}</li>" for r in rationale)
    risks_html = "".join(f"<li>{r}</li>" for r in risks)
    limitations_html = "".join(f"<li>{r}</li>" for r in limitations)
    docs_html = "".join(f'<li><a href="{d.get("url","#")}" target="_blank">{d.get("quarter","")} - {d.get("doc_type","")}</a></li>' for d in documents[:8] if d.get("url"))

    return f"""<!DOCTYPE html>
<html>
<head>
    <title>{ticker} Analysis</title>
    <style>
        * {{ box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 900px; margin: 0 auto; padding: 40px 20px; background: #0d1117; color: #e6edf3; line-height: 1.6; }}
        .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 30px; padding-bottom: 20px; border-bottom: 1px solid #30363d; }}
        .ticker-badge {{ background: #7C5CFF; color: white; padding: 12px 24px; border-radius: 25px; font-size: 28px; font-weight: bold; }}
        .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 24px; margin-bottom: 20px; }}
        .card h2 {{ color: #58a6ff; margin: 0 0 16px 0; font-size: 18px; border-bottom: 1px solid #30363d; padding-bottom: 10px; }}
        .direction-card {{ text-align: center; }}
        .direction-badge {{ display: inline-block; padding: 20px 50px; border-radius: 12px; font-size: 32px; font-weight: bold; margin: 10px 0; }}
        .confidence {{ color: #8b949e; font-size: 14px; }}
        .confidence-bar {{ width: 200px; height: 8px; background: #21262d; border-radius: 4px; margin: 8px auto; overflow: hidden; }}
        .confidence-fill {{ height: 100%; border-radius: 4px; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #30363d; }}
        th {{ color: #8b949e; font-weight: 500; font-size: 12px; text-transform: uppercase; }}
        td {{ font-family: monospace; }}
        .growth-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
        .growth-item {{ background: #0d1117; padding: 16px; border-radius: 8px; text-align: center; }}
        .growth-label {{ display: block; color: #8b949e; font-size: 12px; margin-bottom: 8px; }}
        .growth-value {{ font-size: 24px; font-weight: bold; }}
        .market-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 16px; }}
        .market-item {{ background: #0d1117; padding: 16px; border-radius: 8px; text-align: center; }}
        .market-label {{ display: block; color: #8b949e; font-size: 12px; margin-bottom: 8px; }}
        .market-value {{ font-size: 20px; font-weight: bold; color: #58a6ff; }}
        ul {{ margin: 0; padding-left: 20px; }}
        li {{ margin: 8px 0; }}
        ul.risks li {{ color: #f85149; }}
        ul.limitations li {{ color: #8b949e; }}
        ul.docs li {{ color: #58a6ff; }}
        a {{ color: #58a6ff; text-decoration: none; }}
        a:hover {{ text-decoration: underline; }}
        .timestamp {{ color: #8b949e; font-size: 12px; text-align: center; margin-top: 30px; padding-top: 20px; border-top: 1px solid #30363d; }}
    </style>
</head>
<body>
    <div class="header">
        <span class="ticker-badge">{ticker}</span>
        <span style="color: #8b949e;">{company.get('name', ticker)}</span>
    </div>
    <div style="background:#1f2937;border:1px solid #374151;border-radius:8px;padding:12px 16px;margin-bottom:20px;display:flex;justify-content:space-between;align-items:center;">
        <span style="color:#9ca3af;font-size:14px;">Cached analysis from {updated_at}</span>
        <button onclick="window.parent.postMessage({{action:'refreshAnalysis',ticker:'{ticker}'}},'*')" style="background:#7C5CFF;color:white;border:none;padding:8px 16px;border-radius:6px;cursor:pointer;font-weight:600;">Refresh Analysis</button>
    </div>
    <div class="card direction-card">
        <h2>Direction Assessment</h2>
        <div class="direction-badge" style="background:{'#0f291a' if direction_label.lower() == 'up' else '#2d0f0f'};color:{direction_color};">
            {'&#x2197;' if direction_label.lower() == 'up' else '&#x2198;'} {direction_label}
        </div>
        <div class="confidence">Confidence: {confidence}%</div>
        <div class="confidence-bar"><div class="confidence-fill" style="width:{confidence}%;background:{direction_color};"></div></div>
    </div>
    {'<div class="card"><h2>Market Data</h2><div class="market-grid">' + "".join(market_items) + '</div></div>' if market_items else ''}
    {'<div class="card"><h2>Growth (Last 2 Quarters)</h2><div class="growth-grid">' + "".join(growth_items) + '</div></div>' if growth_items else ''}
    {'<div class="card"><h2>Quarterly Metrics</h2><table><thead><tr><th>Quarter</th><th>Revenue</th><th>Net Income</th><th>FCF</th></tr></thead><tbody>' + metrics_rows + '</tbody></table></div>' if metrics_rows else ''}
    {'<div class="card"><h2>Investment Rationale</h2><ul>' + rationale_html + '</ul></div>' if rationale_html else ''}
    {'<div class="card"><h2>Key Risks</h2><ul class="risks">' + risks_html + '</ul></div>' if risks_html else ''}
    {'<div class="card"><h2>Limitations</h2><ul class="limitations">' + limitations_html + '</ul></div>' if limitations_html else ''}
    {'<div class="card"><h2>Source Documents</h2><ul class="docs">' + docs_html + '</ul></div>' if docs_html else ''}
    <div class="timestamp">Analysis cached at {updated_at}</div>
    <script>try{{if(window.parent!==window)window.parent.postMessage({{action:'analystStatus',ticker:'{ticker}',status:'done',detail:'Cached analysis loaded'}},'*')}}catch(e){{}}</script>
</body>
</html>"""


@app.get("/api/analyst/compare/{ticker}")
async def get_analyst_comparison(ticker: str, user: dict = Depends(require_auth)):
    """Get cached analyst analysis as HTML fragment for comparison view. Returns 404 if not cached."""
    from fastapi.responses import HTMLResponse
    import re as _re

    user_id = user.get("id", 1)
    ticker = ticker.upper()

    # Check stock_analyses table first (HTML cache)
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT analysis_html, updated_at FROM stock_analyses
                WHERE user_id = %s AND ticker = %s
            """, (user_id, ticker)).fetchone()
        else:
            row = conn.execute("""
                SELECT analysis_html, updated_at FROM stock_analyses
                WHERE user_id = ? AND ticker = ?
            """, (user_id, ticker)).fetchone()

        if row and row["analysis_html"]:
            cached_html = row["analysis_html"]
            # Extract just the body content (strip full HTML wrapper)
            body_match = _re.search(r'<body[^>]*>([\s\S]*)</body>', cached_html, _re.IGNORECASE)
            if body_match:
                content = body_match.group(1)
            else:
                content = cached_html
            # Remove script tags
            content = _re.sub(r'<script[\s\S]*?</script>', '', content, flags=_re.IGNORECASE)
            # Remove the refresh banner (not needed in comparison)
            content = _re.sub(r'<div style="background:#1f2937.*?</div>\s*', '', content, count=1, flags=_re.DOTALL)
            return HTMLResponse(content=content.strip(), status_code=200)

    # Check JSON cache as fallback
    with get_db() as conn:
        if USE_POSTGRES:
            json_row = conn.execute("""
                SELECT analysis_json, updated_at FROM stock_analyses_json
                WHERE user_id = %s AND ticker = %s
            """, (user_id, ticker)).fetchone()
        else:
            json_row = conn.execute("""
                SELECT analysis_json, updated_at FROM stock_analyses_json
                WHERE user_id = ? AND ticker = ?
            """, (user_id, ticker)).fetchone()

        if json_row and json_row["analysis_json"]:
            try:
                parsed = json.loads(json_row["analysis_json"])
                updated_at = json_row["updated_at"]
                fragment = _render_analysis_json_as_fragment(ticker, parsed, updated_at)
                return HTMLResponse(content=fragment, status_code=200)
            except Exception as e:
                print(f"JSON cache parse error for {ticker}: {e}")

    # Not cached
    return JSONResponse({"status": "not_cached", "message": f"No cached analysis for {ticker}"}, status_code=404)


def _render_analysis_json_as_fragment(ticker: str, data: dict, updated_at) -> str:
    """Render cached JSON analysis data as an HTML fragment (no html/head/body wrapper) for comparison view."""
    company = data.get("company", {})
    assessment = data.get("assessment", {})
    direction = assessment.get("direction_next_quarter", {})
    metrics = data.get("extracted_metrics", [])
    growth = data.get("growth_calculations", {}).get("last_two_quarters", {})
    market_data = data.get("market_data", {})
    rationale = assessment.get("rationale", [])
    risks = assessment.get("key_risks", [])
    limitations = assessment.get("limitations", [])
    documents = data.get("documents", [])

    direction_label = direction.get("label", "N/A")
    direction_color = "#7ee787" if direction_label.lower() == "up" else "#f85149"
    confidence = direction.get("confidence", 0)

    market_items = []
    if market_data:
        for label, key in [("Market Cap", "market_cap"), ("P/E Ratio", "pe_ratio"), ("P/S Ratio", "ps_ratio"),
                           ("Forward P/E", "forward_pe"), ("Dividend Yield", "dividend_yield")]:
            val = market_data.get(key)
            if val is not None:
                if key == "market_cap":
                    if val >= 1e12: display = f"${val/1e12:.1f}T"
                    elif val >= 1e9: display = f"${val/1e9:.1f}B"
                    else: display = f"${val/1e6:.0f}M"
                elif key == "dividend_yield":
                    display = f"{val:.2f}%"
                else:
                    display = f"{val:.1f}"
                market_items.append(f'<div class="market-item"><span class="market-label">{label}</span><span class="market-value">{display}</span></div>')

    growth_items = []
    for label, key in [("Revenue QoQ", "revenue_qoq_growth_pct_latest"), ("Revenue YoY", "revenue_yoy_growth_pct_latest"),
                       ("FCF QoQ", "free_cash_flow_qoq_growth_pct_latest")]:
        val = growth.get(key)
        if val is not None:
            color = "#7ee787" if val >= 0 else "#f85149"
            growth_items.append(f'<div class="growth-item"><span class="growth-label">{label}</span><span class="growth-value" style="color:{color}">{"+" if val >= 0 else ""}{val:.1f}%</span></div>')

    em = "\u2014"
    metrics_rows = ""
    for m in metrics[:8]:
        q = m.get('quarter', em)
        def fmt_m(v):
            if v is None: return "\u2014"
            if isinstance(v, dict):
                return v.get("formatted_value", "\u2014")
            return str(v)
        rev = fmt_m(m.get('revenue'))
        ni = fmt_m(m.get('net_income_or_loss'))
        fcf = fmt_m(m.get('free_cash_flow'))
        metrics_rows += f"<tr><td>{q}</td><td>{rev}</td><td>{ni}</td><td>{fcf}</td></tr>"

    rationale_html = "".join(f"<li>{r}</li>" for r in rationale)
    risks_html = "".join(f"<li>{r}</li>" for r in risks)
    limitations_html = "".join(f"<li>{r}</li>" for r in limitations)
    docs_html = "".join(f'<li><a href="{d.get("url","#")}" target="_blank">{d.get("quarter","")} - {d.get("doc_type","")}</a></li>' for d in documents[:8] if d.get("url"))

    return f"""
    <div class="header">
        <span class="ticker-badge">{ticker}</span>
        <span style="color: #8b949e;">{company.get('name', ticker)}</span>
    </div>
    <div class="card direction-card">
        <h2>Direction Assessment</h2>
        <div class="direction-badge" style="background:{'#0f291a' if direction_label.lower() == 'up' else '#2d0f0f'};color:{direction_color};">
            {'&#x2197;' if direction_label.lower() == 'up' else '&#x2198;'} {direction_label}
        </div>
        <div class="confidence">Confidence: {confidence}%</div>
    </div>
    {'<div class="card"><h2>Market Data</h2><div class="market-grid">' + "".join(market_items) + '</div></div>' if market_items else ''}
    {'<div class="card"><h2>Growth (Last 2 Quarters)</h2><div class="growth-grid">' + "".join(growth_items) + '</div></div>' if growth_items else ''}
    {'<div class="card"><h2>Quarterly Metrics</h2><table><thead><tr><th>Quarter</th><th>Revenue</th><th>Net Income</th><th>FCF</th></tr></thead><tbody>' + metrics_rows + '</tbody></table></div>' if metrics_rows else ''}
    {'<div class="card"><h2>Investment Rationale</h2><ul>' + rationale_html + '</ul></div>' if rationale_html else ''}
    {'<div class="card"><h2>Key Risks</h2><ul class="risks">' + risks_html + '</ul></div>' if risks_html else ''}
    {'<div class="card"><h2>Limitations</h2><ul class="limitations">' + limitations_html + '</ul></div>' if limitations_html else ''}
    {'<div class="card"><h2>Source Documents</h2><ul class="docs">' + docs_html + '</ul></div>' if docs_html else ''}
    <div class="timestamp">Analysis from {updated_at}</div>
    """


@app.get("/api/analyst/analyze/{ticker}")
async def proxy_analyst_get(ticker: str, refresh: bool = False, user: dict = Depends(require_auth)):
    """Get stock analysis - returns cached version or loading page for fresh analysis."""
    from fastapi.responses import HTMLResponse

    user_id = user.get("id", 1)
    ticker = ticker.upper()

    # Check for cached analysis (unless refresh requested)
    if not refresh:
        with get_db() as conn:
            if USE_POSTGRES:
                row = conn.execute("""
                    SELECT analysis_html, updated_at FROM stock_analyses
                    WHERE user_id = %s AND ticker = %s
                """, (user_id, ticker)).fetchone()
            else:
                row = conn.execute("""
                    SELECT analysis_html, updated_at FROM stock_analyses
                    WHERE user_id = ? AND ticker = ?
                """, (user_id, ticker)).fetchone()

            if row:
                # Return cached analysis with refresh button
                cached_html = row["analysis_html"]
                updated_at = row["updated_at"]
                # Inject refresh button, timestamp, and parent notification into the cached HTML
                refresh_banner = f'''
                <div style="background:#1f2937;border:1px solid #374151;border-radius:8px;padding:12px 16px;margin-bottom:20px;display:flex;justify-content:space-between;align-items:center;">
                    <span style="color:#9ca3af;font-size:14px;">Cached analysis from {updated_at}</span>
                    <button onclick="window.parent.postMessage({{action:'refreshAnalysis',ticker:'{ticker}'}},'*')" style="background:#7C5CFF;color:white;border:none;padding:8px 16px;border-radius:6px;cursor:pointer;font-weight:600;">Refresh Analysis</button>
                </div>
                <script>try{{if(window.parent!==window)window.parent.postMessage({{action:'analystStatus',ticker:'{ticker}',status:'done',detail:'Cached analysis loaded'}},'*')}}catch(e){{}}</script>
                '''

                # Check if it's already a full HTML page
                is_full_page = cached_html.strip().startswith('<!DOCTYPE') or cached_html.strip().startswith('<html')

                if is_full_page:
                    # Insert refresh banner after header or before first card
                    if '</div>\n        \n        \n        <div class="card">' in cached_html:
                        modified_html = cached_html.replace('</div>\n        \n        \n        <div class="card">', f'</div>\n        {refresh_banner}\n        <div class="card">', 1)
                    elif '<div class="card">' in cached_html:
                        modified_html = cached_html.replace('<div class="card">', f'{refresh_banner}\n        <div class="card">', 1)
                    else:
                        modified_html = cached_html.replace('<body>', f'<body>\n{refresh_banner}', 1)
                else:
                    # It's a fragment - wrap in full HTML with refresh banner
                    modified_html = f"""<!DOCTYPE html>
<html>
<head>
    <title>{ticker} Analysis</title>
    <style>
        * {{ box-sizing: border-box; }}
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 900px; margin: 0 auto; padding: 40px 20px; background: #0d1117; color: #e6edf3; line-height: 1.6; }}
        .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 30px; padding-bottom: 20px; border-bottom: 1px solid #30363d; }}
        .ticker-badge {{ background: #7C5CFF; color: white; padding: 12px 24px; border-radius: 25px; font-size: 28px; font-weight: bold; }}
        .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 24px; margin-bottom: 20px; }}
        .card h2 {{ color: #58a6ff; margin: 0 0 16px 0; font-size: 18px; border-bottom: 1px solid #30363d; padding-bottom: 10px; }}
        .direction-card {{ text-align: center; }}
        .direction-badge {{ display: inline-block; padding: 20px 50px; border-radius: 12px; font-size: 32px; font-weight: bold; margin: 10px 0; }}
        .confidence {{ color: #8b949e; font-size: 14px; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #30363d; }}
        th {{ color: #8b949e; font-weight: 500; font-size: 12px; text-transform: uppercase; }}
        td {{ font-family: monospace; }}
        .growth-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
        .growth-item {{ background: #0d1117; padding: 16px; border-radius: 8px; text-align: center; }}
        .growth-label {{ display: block; color: #8b949e; font-size: 12px; margin-bottom: 8px; }}
        .growth-value {{ font-size: 24px; font-weight: bold; color: #7ee787; }}
        .market-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }}
        .market-item {{ background: #0d1117; padding: 16px; border-radius: 8px; text-align: center; }}
        .market-label {{ display: block; color: #8b949e; font-size: 12px; margin-bottom: 8px; }}
        .market-value {{ font-size: 20px; font-weight: bold; color: #58a6ff; }}
        ul {{ margin: 0; padding-left: 20px; }}
        li {{ margin: 8px 0; }}
        ul.risks li {{ color: #f85149; }}
        ul.limitations li {{ color: #8b949e; }}
        ul.docs li {{ color: #58a6ff; }}
        a {{ color: #58a6ff; text-decoration: none; }}
        a:hover {{ text-decoration: underline; }}
        .timestamp {{ color: #8b949e; font-size: 12px; text-align: center; margin-top: 30px; padding-top: 20px; border-top: 1px solid #30363d; }}
        pre {{ background: #0d1117; padding: 16px; border-radius: 8px; overflow-x: auto; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="header">
        <span class="ticker-badge">{ticker}</span>
        <span style="color: #8b949e;">AnalystAgent Report</span>
    </div>
    {refresh_banner}
    {cached_html}
</body>
</html>"""
                return HTMLResponse(content=modified_html, status_code=200)

    # Check JSON cache as fallback (cross-device: may have been cached by iOS app)
    if not refresh:
        try:
            with get_db() as conn:
                if USE_POSTGRES:
                    json_row = conn.execute("""
                        SELECT analysis_json, updated_at FROM stock_analyses_json
                        WHERE user_id = %s AND ticker = %s
                    """, (user_id, ticker)).fetchone()
                else:
                    json_row = conn.execute("""
                        SELECT analysis_json, updated_at FROM stock_analyses_json
                        WHERE user_id = ? AND ticker = ?
                    """, (user_id, ticker)).fetchone()

                if json_row and json_row["analysis_json"]:
                    parsed = json.loads(json_row["analysis_json"])
                    updated_at = json_row["updated_at"]
                    # Render JSON analysis as HTML for the iframe
                    html = _render_analysis_json_as_html(ticker, parsed, updated_at)
                    return HTMLResponse(content=html, status_code=200)
        except Exception as json_cache_err:
            print(f"JSON cache fallback failed for {ticker}: {json_cache_err}")

    # No cache or refresh requested - return loading page that will fetch fresh data
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/analyze/{ticker}",
                timeout=10.0  # Quick timeout since this just returns the loading page
            )
            return HTMLResponse(content=response.text, status_code=response.status_code)
    except httpx.ConnectError:
        return HTMLResponse(
            content="<html><body style='background:#0d1117;color:#e6edf3;font-family:system-ui;padding:40px;'><h1>Service Unavailable</h1><p>AnalystAgent service is not running. Please ensure it's started on port 8001.</p></body></html>",
            status_code=503
        )
    except httpx.TimeoutException:
        return HTMLResponse(
            content="<html><body style='background:#0d1117;color:#e6edf3;font-family:system-ui;padding:40px;'><h1>Timeout</h1><p>Could not reach AnalystAgent service. Please try again.</p></body></html>",
            status_code=504
        )
    except Exception as e:
        print(f"Analyst proxy error: {e}")
        return HTMLResponse(
            content=f"<html><body style='background:#0d1117;color:#e6edf3;font-family:system-ui;padding:40px;'><h1>Error</h1><p>Analysis failed: {str(e)}</p></body></html>",
            status_code=500
        )


@app.get("/api/analyst/analyze/{ticker}/data")
async def proxy_analyst_data(ticker: str, user: dict = Depends(require_auth)):
    """Proxy the data endpoint for analyst agent loading page. Caches the result."""
    from fastapi.responses import HTMLResponse

    user_id = user.get("id", 1)
    ticker = ticker.upper()

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/analyze/{ticker}/data",
                timeout=120.0
            )

            if response.status_code == 200:
                analysis_html = response.text

                # Cache the HTML analysis result
                with get_db() as conn:
                    if USE_POSTGRES:
                        conn.execute("""
                            INSERT INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                            VALUES (%s, %s, %s, NOW())
                            ON CONFLICT (user_id, ticker) DO UPDATE SET
                                analysis_html = EXCLUDED.analysis_html,
                                updated_at = NOW()
                        """, (user_id, ticker, analysis_html))
                    else:
                        conn.execute("""
                            INSERT OR REPLACE INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                            VALUES (?, ?, ?, datetime('now'))
                        """, (user_id, ticker, analysis_html))
                    conn.commit()
                print(f"Cached analysis for {ticker}")

                # Also cache JSON version for cross-device (iOS) compatibility
                try:
                    cache_resp = await client.get(
                        f"{ANALYST_AGENT_URL}/cache/{ticker}",
                        timeout=5.0
                    )
                    if cache_resp.status_code == 200:
                        cache_data = cache_resp.json()
                        if cache_data.get("cached") and cache_data.get("result"):
                            import re as _re
                            result = cache_data["result"]
                            analysis_str = result.get("analysis", "")
                            if isinstance(analysis_str, str) and analysis_str:
                                json_match = _re.search(r'```json\s*(.*?)\s*```', analysis_str, _re.DOTALL)
                                if json_match:
                                    json_str = json_match.group(1)
                                else:
                                    json_start = analysis_str.find('{')
                                    json_end = analysis_str.rfind('}')
                                    json_str = analysis_str[json_start:json_end+1] if json_start != -1 and json_end != -1 else None
                                if json_str:
                                    parsed_json = json.loads(json_str)
                                    with get_db() as conn:
                                        if USE_POSTGRES:
                                            conn.execute("""
                                                INSERT INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                                                VALUES (%s, %s, %s, NOW())
                                                ON CONFLICT (user_id, ticker) DO UPDATE SET
                                                    analysis_json = EXCLUDED.analysis_json,
                                                    updated_at = NOW()
                                            """, (user_id, ticker, json.dumps(parsed_json)))
                                        else:
                                            conn.execute("""
                                                INSERT OR REPLACE INTO stock_analyses_json (user_id, ticker, analysis_json, updated_at)
                                                VALUES (?, ?, ?, datetime('now'))
                                            """, (user_id, ticker, json.dumps(parsed_json)))
                                        conn.commit()
                                    print(f"Cross-device JSON cache saved for {ticker}")
                except Exception as cache_err:
                    print(f"Cross-device cache save failed for {ticker}: {cache_err}")

            return HTMLResponse(content=response.text, status_code=response.status_code)
    except httpx.ConnectError:
        return HTMLResponse(
            content="<div class='card'><h2>Service Unavailable</h2><p>AnalystAgent service is not running.</p></div>",
            status_code=503
        )
    except httpx.TimeoutException:
        return HTMLResponse(
            content="<div class='card'><h2>Timeout</h2><p>Analysis request timed out. Please try again.</p></div>",
            status_code=504
        )
    except Exception as e:
        print(f"Analyst data proxy error: {e}")
        return HTMLResponse(
            content=f"<div class='card'><h2>Error</h2><p>Analysis failed: {str(e)}</p></div>",
            status_code=500
        )


@app.get("/api/analyst/analyze/{ticker}/stream")
async def proxy_analyst_stream(ticker: str, user: dict = Depends(require_auth)):
    """Proxy the SSE streaming endpoint for real-time analysis progress."""
    from fastapi.responses import StreamingResponse

    ticker = ticker.upper()
    user_id = user.get("id", 1)

    async def event_proxy():
        try:
            async with httpx.AsyncClient() as client:
                async with client.stream(
                    "GET",
                    f"{ANALYST_AGENT_URL}/analyze/{ticker}/stream",
                    timeout=httpx.Timeout(600.0, connect=10.0)
                ) as response:
                    async for chunk in response.aiter_bytes():
                        yield chunk

                        # Check if this is the final result to cache it
                        chunk_str = chunk.decode('utf-8', errors='ignore')
                        if '"type": "result"' in chunk_str or '"type":"result"' in chunk_str:
                            # Extract HTML from the result and cache it
                            try:
                                import json
                                import re
                                # Find the JSON data in the SSE message
                                match = re.search(r'data:\s*(\{.*"type":\s*"result".*\})', chunk_str, re.DOTALL)
                                if match:
                                    result_data = json.loads(match.group(1))
                                    if 'html' in result_data:
                                        analysis_html = result_data['html']
                                        # Cache the analysis
                                        with get_db() as conn:
                                            if USE_POSTGRES:
                                                conn.execute("""
                                                    INSERT INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                                                    VALUES (%s, %s, %s, NOW())
                                                    ON CONFLICT (user_id, ticker) DO UPDATE SET
                                                        analysis_html = EXCLUDED.analysis_html,
                                                        updated_at = NOW()
                                                """, (user_id, ticker, analysis_html))
                                            else:
                                                conn.execute("""
                                                    INSERT OR REPLACE INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                                                    VALUES (?, ?, ?, datetime('now'))
                                                """, (user_id, ticker, analysis_html))
                                            conn.commit()
                                        print(f"Cached streaming analysis for {ticker}")
                            except Exception as cache_err:
                                print(f"Failed to cache streaming result: {cache_err}")
        except httpx.ConnectError:
            yield b'data: {"type": "error", "message": "AnalystAgent service is not available"}\n\n'
        except httpx.TimeoutException:
            yield b'data: {"type": "error", "message": "Analysis request timed out"}\n\n'
        except Exception as e:
            yield f'data: {{"type": "error", "message": "Analysis failed: {str(e)}"}}\n\n'.encode()

    return StreamingResponse(
        event_proxy(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


# =============================================================================
# AI TOKEN CONTROL ENDPOINTS
# =============================================================================

@app.get("/api/analyst/estimate/{ticker}")
async def proxy_analyst_estimate(ticker: str, user: dict = Depends(require_auth)):
    """Get cost estimate for analyzing a stock - requires user approval before running."""
    ticker = ticker.upper()

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/estimate/{ticker}",
                timeout=10.0
            )
            return response.json()
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available"}
    except Exception as e:
        return {"error": f"Estimate failed: {str(e)}"}


@app.post("/api/analyst/approve/{approval_token}")
async def proxy_analyst_approve(approval_token: str, user: dict = Depends(require_auth)):
    """Approve a pending analysis request after reviewing the cost estimate."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{ANALYST_AGENT_URL}/approve/{approval_token}",
                timeout=10.0
            )
            if response.status_code == 200:
                return response.json()
            else:
                return {"error": response.json().get("detail", "Approval failed")}
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available"}
    except Exception as e:
        return {"error": f"Approval failed: {str(e)}"}


@app.get("/api/analyst/execute/{approval_token}")
async def proxy_analyst_execute(approval_token: str, user: dict = Depends(require_auth)):
    """Execute an approved analysis request and cache the result."""
    from fastapi.responses import HTMLResponse

    user_id = user.get("id", 1)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/execute/{approval_token}",
                timeout=300.0  # 5 minute timeout for analysis
            )

            if response.status_code == 200:
                analysis_html = response.text

                # Extract ticker from response (look for ticker badge)
                import re
                ticker_match = re.search(r'class="ticker-badge">(\w+)</span>', analysis_html)
                if ticker_match:
                    ticker = ticker_match.group(1)
                    # Cache the analysis result
                    with get_db() as conn:
                        if USE_POSTGRES:
                            conn.execute("""
                                INSERT INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                                VALUES (%s, %s, %s, NOW())
                                ON CONFLICT (user_id, ticker) DO UPDATE SET
                                    analysis_html = EXCLUDED.analysis_html,
                                    updated_at = NOW()
                            """, (user_id, ticker, analysis_html))
                        else:
                            conn.execute("""
                                INSERT OR REPLACE INTO stock_analyses (user_id, ticker, analysis_html, updated_at)
                                VALUES (?, ?, ?, datetime('now'))
                            """, (user_id, ticker, analysis_html))
                        conn.commit()
                    print(f"Cached approved analysis for {ticker}")

            return HTMLResponse(content=response.text, status_code=response.status_code)
    except httpx.ConnectError:
        return HTMLResponse("<div class='card'><h2>Error</h2><p>AnalystAgent service is not available</p></div>", status_code=503)
    except httpx.TimeoutException:
        return HTMLResponse("<div class='card'><h2>Timeout</h2><p>Analysis request timed out</p></div>", status_code=504)
    except Exception as e:
        return HTMLResponse(f"<div class='card'><h2>Error</h2><p>Analysis failed: {str(e)}</p></div>", status_code=500)


@app.get("/api/admin/ai-usage")
async def get_ai_usage(user: dict = Depends(require_auth)):
    """Get AI token usage statistics for admin monitoring."""
    # Check admin role
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/token-usage",
                timeout=10.0
            )
            return response.json()
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available", "total_cost": 0, "total_requests": 0}
    except Exception as e:
        return {"error": f"Failed to get usage: {str(e)}"}


@app.get("/api/admin/ai-config")
async def get_ai_config(user: dict = Depends(require_auth)):
    """Get current AI configuration."""
    # Check admin role
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{ANALYST_AGENT_URL}/config",
                timeout=10.0
            )
            return response.json()
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available"}
    except Exception as e:
        return {"error": f"Failed to get config: {str(e)}"}


@app.post("/api/admin/ai-config")
async def update_ai_config(request: Request, user: dict = Depends(require_auth)):
    """Update AI configuration (model, cost limits, etc.)."""
    # Check admin role
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    data = await request.json()

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{ANALYST_AGENT_URL}/config",
                params={
                    "max_cost": data.get("max_cost"),
                    "max_tokens": data.get("max_tokens"),
                    "model": data.get("model")
                },
                timeout=10.0
            )
            return response.json()
    except httpx.ConnectError:
        return {"error": "AnalystAgent service is not available"}
    except Exception as e:
        return {"error": f"Failed to update config: {str(e)}"}


@app.post("/api/portfolio/bulk-normalize")
async def bulk_normalize_portfolio(request: Request, file: UploadFile = File(...), user: dict = Depends(require_auth)):
    """Upload a file and use Claude to normalize stock data."""
    import anthropic
    import io

    if not ANTHROPIC_API_KEY:
        return {"error": "AI service not configured. Please set ANTHROPIC_API_KEY."}

    import json  # Import before try block for use in except clause

    try:
        # Read file content
        content = await file.read()
        filename = file.filename.lower()

        # Parse file based on type
        if filename.endswith('.csv'):
            import csv
            text_content = content.decode('utf-8', errors='ignore')
            file_data = text_content
        elif filename.endswith(('.xlsx', '.xls')):
            import pandas as pd
            df = pd.read_excel(io.BytesIO(content))
            file_data = df.to_csv(index=False)
        else:
            return {"error": "Unsupported file format. Please upload .xlsx, .xls, or .csv"}

        # Send to Claude for normalization
        prompt = f"""I have a portfolio file that needs to be normalized. The file may be in any language (Hebrew, English, Spanish, etc.) and any format.

Please extract and normalize the stock/investment data to this exact format:
- symbol: The stock ticker symbol (e.g., AAPL, MSFT, TEVA.TA for Tel Aviv stocks, BTC-USD for crypto)
- quantity: Number of shares/units owned
- price_usd: Purchase price per share in USD (if the price is in another currency like NIS or EUR, convert it to USD using approximate current rates: 1 USD = 3.7 NIS, 1 USD = 0.92 EUR)

Return ONLY a JSON array with objects containing: symbol, quantity, price_usd
No explanation, no markdown, just the JSON array.

If you can't find valid stock data, return an empty array: []

Here's the file content:
{file_data}"""

        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=4096,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        response_text = message.content[0].text.strip()

        # Clean up response - remove markdown code blocks if present
        if response_text.startswith('```'):
            response_text = response_text.split('\n', 1)[1]
            if response_text.endswith('```'):
                response_text = response_text[:-3]
            response_text = response_text.strip()

        stocks = json.loads(response_text)

        # Validate and clean the data
        cleaned_stocks = []
        for stock in stocks:
            if all(k in stock for k in ['symbol', 'quantity', 'price_usd']):
                cleaned_stocks.append({
                    'symbol': str(stock['symbol']).upper().strip(),
                    'quantity': float(stock['quantity']),
                    'price_usd': round(float(stock['price_usd']), 2)
                })

        return {"stocks": cleaned_stocks, "count": len(cleaned_stocks)}

    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}, response: {response_text[:500]}")
        return {"error": "Failed to parse AI response. Please try again."}
    except anthropic.APIError as e:
        print(f"Anthropic API error: {e}")
        return {"error": "AI service temporarily unavailable. Please try again."}
    except Exception as e:
        print(f"Bulk normalize error: {e}")
        return {"error": f"Failed to process file: {str(e)}"}


@app.post("/api/portfolio/bulk-import")
async def bulk_import_portfolio(request: Request, user: dict = Depends(require_auth)):
    """Import normalized stock data into the portfolio."""
    user_id = user['id']

    try:
        body = await request.json()
        stocks = body.get('stocks', [])
        investment_start_date = body.get('investment_start_date')  # Optional: YYYY-MM-DD

        # If investment start date provided, save it to user profile
        if investment_start_date:
            try:
                parsed_date = datetime.strptime(investment_start_date, "%Y-%m-%d")
                if parsed_date <= datetime.now():
                    placeholder = "%s" if USE_POSTGRES else "?"
                    with get_db() as conn:
                        conn.execute(f"""
                            UPDATE users SET investment_start_date = {placeholder} WHERE id = {placeholder}
                        """, (investment_start_date, user_id))
                        conn.commit()
            except ValueError:
                pass  # Invalid date format, ignore

        if not stocks:
            return {"error": "No stocks to import"}

        imported = 0
        errors = []

        with get_db() as conn:
            for stock in stocks:
                try:
                    symbol = stock.get('symbol', '').upper().strip()
                    quantity = float(stock.get('quantity', 0))
                    price_usd = float(stock.get('price_usd', 0))

                    if not symbol or quantity <= 0:
                        continue

                    # Determine exchange from symbol
                    exchange = 'US'
                    if symbol.endswith('.TA'):
                        exchange = 'TLV'
                    elif '-USD' in symbol:
                        exchange = 'CRYPTO'

                    # Check if already exists
                    placeholder = "%s" if USE_POSTGRES else "?"
                    existing = conn.execute(f"""
                        SELECT id, quantity FROM portfolio
                        WHERE user_id = {placeholder} AND symbol = {placeholder}
                    """, (user_id, symbol)).fetchone()

                    if existing:
                        # Update existing position
                        new_qty = existing['quantity'] + quantity
                        conn.execute(f"""
                            UPDATE portfolio SET quantity = {placeholder}
                            WHERE id = {placeholder}
                        """, (new_qty, existing['id']))
                    else:
                        # Insert new position
                        conn.execute(f"""
                            INSERT INTO portfolio (user_id, symbol, name, exchange, quantity, purchase_price)
                            VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                        """, (user_id, symbol, symbol, exchange, quantity, price_usd))

                    imported += 1

                except Exception as e:
                    errors.append(f"{stock.get('symbol', 'Unknown')}: {str(e)}")

            conn.commit()

        return {
            "success": True,
            "imported": imported,
            "errors": errors if errors else None
        }

    except Exception as e:
        print(f"Bulk import error: {e}")
        return {"error": f"Import failed: {str(e)}"}


# ============== REAL ESTATE ==============

PROPERTY_TYPES = [
    "House",
    "Apartment",
    "Condo",
    "Townhouse",
    "Land",
    "Commercial",
    "Investment Property",
    "Vacation Home",
    "Other"
]


@app.get("/real-estate", response_class=HTMLResponse)
async def real_estate_page(request: Request, user: dict = Depends(require_auth)):
    """Render the real estate page."""
    return templates.TemplateResponse("real_estate.html", {"request": request, "user": user})


@app.get("/api/real-estate")
async def get_real_estate(request: Request, user: dict = Depends(require_auth)):
    """Get all real estate holdings with linked liabilities."""
    user_id = user['id']
    TAX_RATE = 0.25  # 25% capital gains tax
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, name, address, property_type, purchase_price, purchase_date,
                   current_value, value_updated_at, notes, added_at, tax_exempt
            FROM real_estate
            WHERE user_id = {placeholder}
            ORDER BY current_value DESC
        """, (user_id,)).fetchall()

        # Get all liabilities linked to real estate
        linked_liabilities = conn.execute(f"""
            SELECT id, name, current_balance, linked_asset_id
            FROM liabilities
            WHERE user_id = {placeholder} AND linked_asset_type = 'real_estate' AND linked_asset_id IS NOT NULL
        """, (user_id,)).fetchall()

    # Build lookup of liabilities by property id
    liabilities_by_property = {}
    for lia in linked_liabilities:
        prop_id = lia["linked_asset_id"]
        if prop_id not in liabilities_by_property:
            liabilities_by_property[prop_id] = []
        liabilities_by_property[prop_id].append({
            "id": lia["id"],
            "name": lia["name"],
            "balance": lia["current_balance"]
        })

    properties = []
    total_value = 0
    total_cost = 0
    total_linked_debt = 0
    total_net_equity = 0
    total_taxable_gain = 0
    total_tax_exempt_gain = 0
    total_estimated_tax = 0

    for row in rows:
        prop = dict(row)

        current = prop["current_value"] or 0
        cost = prop["purchase_price"] or 0
        gain = current - cost if cost else 0

        prop["gain_loss"] = round(gain, 2) if cost else None
        prop["gain_loss_pct"] = round(gain / cost * 100, 2) if cost else None

        # Tax calculations
        is_tax_exempt = bool(prop.get("tax_exempt", 0))
        prop["tax_exempt"] = is_tax_exempt
        if gain > 0:
            if is_tax_exempt:
                total_tax_exempt_gain += gain
                prop["estimated_tax"] = 0
                prop["gain_after_tax"] = round(gain, 2)
            else:
                total_taxable_gain += gain
                prop["estimated_tax"] = round(gain * TAX_RATE, 2)
                prop["gain_after_tax"] = round(gain - prop["estimated_tax"], 2)
                total_estimated_tax += prop["estimated_tax"]
        else:
            prop["estimated_tax"] = 0
            prop["gain_after_tax"] = round(gain, 2) if cost else None

        # Add linked liabilities
        linked = liabilities_by_property.get(prop["id"], [])
        prop["linked_liabilities"] = linked
        prop["total_debt"] = sum(l["balance"] or 0 for l in linked)
        prop["net_equity"] = round(current - prop["total_debt"], 2)

        total_value += current
        total_cost += cost
        total_linked_debt += prop["total_debt"]
        total_net_equity += prop["net_equity"]
        properties.append(prop)

    total_gain = total_value - total_cost
    return {
        "properties": properties,
        "summary": {
            "total_value": round(total_value, 2),
            "total_cost": round(total_cost, 2),
            "total_gain": round(total_gain, 2),
            "total_gain_pct": round(total_gain / total_cost * 100, 2) if total_cost else 0,
            "total_linked_debt": round(total_linked_debt, 2),
            "total_net_equity": round(total_net_equity, 2),
            "property_count": len(properties)
        },
        "tax_summary": {
            "tax_rate": TAX_RATE,
            "taxable_gain": round(total_taxable_gain, 2),
            "tax_exempt_gain": round(total_tax_exempt_gain, 2),
            "estimated_tax": round(total_estimated_tax, 2),
            "gain_after_tax": round(total_gain - total_estimated_tax, 2)
        },
        "property_types": PROPERTY_TYPES
    }


@app.post("/api/real-estate")
async def add_real_estate(request: Request, user: dict = Depends(require_auth)):
    """Add a new real estate property."""
    user_id = user['id']
    env_id = user.get('environment_id', 1)
    body = await request.json()
    name = body.get("name", "").strip()
    address = body.get("address", "").strip()
    property_type = body.get("property_type", "")
    purchase_price = body.get("purchase_price")
    purchase_date = body.get("purchase_date", "")
    current_value = body.get("current_value")
    notes = body.get("notes", "")
    tax_exempt = 1 if body.get("tax_exempt") else 0
    placeholder = "%s" if USE_POSTGRES else "?"
    timestamp_func = "NOW()" if USE_POSTGRES else "CURRENT_TIMESTAMP"

    if not name:
        return {"success": False, "error": "Property name is required"}

    try:
        with get_db() as conn:
            conn.execute(f"""
                INSERT INTO real_estate
                (user_id, name, address, property_type, purchase_price, purchase_date, current_value, value_updated_at, notes, tax_exempt, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {timestamp_func}, {placeholder}, {placeholder}, {placeholder})
            """, (user_id, name, address, property_type, purchase_price, purchase_date, current_value, notes, tax_exempt, env_id))
            conn.commit()
        return {"success": True, "message": f"Added {name}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/real-estate/{property_id}")
async def update_real_estate(property_id: int, request: Request):
    """Update a real estate property."""
    body = await request.json()

    updates = []
    params = []

    if "name" in body:
        updates.append("name = ?")
        params.append(body["name"])
    if "address" in body:
        updates.append("address = ?")
        params.append(body["address"])
    if "property_type" in body:
        updates.append("property_type = ?")
        params.append(body["property_type"])
    if "purchase_price" in body:
        updates.append("purchase_price = ?")
        params.append(float(body["purchase_price"]) if body["purchase_price"] else None)
    if "purchase_date" in body:
        updates.append("purchase_date = ?")
        params.append(body["purchase_date"])
    if "current_value" in body:
        updates.append("current_value = ?")
        params.append(float(body["current_value"]) if body["current_value"] else None)
        updates.append("value_updated_at = CURRENT_TIMESTAMP")
    if "notes" in body:
        updates.append("notes = ?")
        params.append(body["notes"])
    if "tax_exempt" in body:
        updates.append("tax_exempt = ?")
        params.append(1 if body["tax_exempt"] else 0)

    if not params:
        return {"success": False, "error": "No updates provided"}

    params.append(property_id)

    try:
        with get_db() as conn:
            update_str = ", ".join(updates)
            conn.execute(f"UPDATE real_estate SET {update_str} WHERE id = ?", params)
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/real-estate/{property_id}")
async def delete_real_estate(property_id: int):
    """Delete a real estate property."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM real_estate WHERE id = ?", (property_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== LIABILITIES ==============

LIABILITY_TYPES = [
    {"id": "mortgage", "name": "Mortgage", "icon": "🏠"},
    {"id": "car_loan", "name": "Car Loan", "icon": "🚗"},
    {"id": "student_loan", "name": "Student Loan", "icon": "🎓"},
    {"id": "credit_card", "name": "Credit Card", "icon": "💳"},
    {"id": "personal_loan", "name": "Personal Loan", "icon": "💰"},
    {"id": "heloc", "name": "HELOC", "icon": "🏦"},
    {"id": "business_loan", "name": "Business Loan", "icon": "💼"},
    {"id": "medical_debt", "name": "Medical Debt", "icon": "🏥"},
    {"id": "other", "name": "Other", "icon": "📋"},
]


@app.get("/liabilities", response_class=HTMLResponse)
async def liabilities_page(request: Request, user: dict = Depends(require_auth)):
    """Render the liabilities page."""
    return templates.TemplateResponse("liabilities.html", {"request": request, "user": user})


@app.get("/api/liabilities")
async def get_liabilities(request: Request, user: dict = Depends(require_auth)):
    """Get all liabilities with linked asset information."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, name, liability_type, original_amount, current_balance,
                   interest_rate, monthly_payment, start_date, end_date, lender, notes, added_at,
                   linked_asset_type, linked_asset_id
            FROM liabilities
            WHERE user_id = {placeholder}
            ORDER BY current_balance DESC
        """, (user_id,)).fetchall()

        # Get real estate for linking options
        real_estate_rows = conn.execute(f"""
            SELECT id, name, current_value FROM real_estate WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

    # Build a lookup for linked asset names
    real_estate_lookup = {r["id"]: r for r in real_estate_rows}

    liabilities = []
    for row in rows:
        liability = dict(row)
        # Add linked asset name if linked
        if liability.get("linked_asset_type") == "real_estate" and liability.get("linked_asset_id"):
            asset = real_estate_lookup.get(liability["linked_asset_id"])
            if asset:
                liability["linked_asset_name"] = asset["name"]
                liability["linked_asset_value"] = asset["current_value"]
        liabilities.append(liability)

    total_balance = sum(l["current_balance"] or 0 for l in liabilities)
    total_monthly = sum(l["monthly_payment"] or 0 for l in liabilities)

    # Available assets for linking
    available_assets = {
        "real_estate": [{"id": r["id"], "name": r["name"], "value": r["current_value"]} for r in real_estate_rows]
    }

    return {
        "liabilities": liabilities,
        "summary": {
            "total_balance": round(total_balance, 2),
            "total_monthly_payment": round(total_monthly, 2),
            "liability_count": len(liabilities)
        },
        "liability_types": LIABILITY_TYPES,
        "available_assets": available_assets
    }


@app.post("/api/liabilities")
async def add_liability(request: Request, user: dict = Depends(require_auth)):
    """Add a new liability."""
    user_id = user['id']
    env_id = user.get('environment_id', 1)
    body = await request.json()
    name = body.get("name", "").strip()
    liability_type = body.get("liability_type", "")
    original_amount = body.get("original_amount")
    current_balance = body.get("current_balance")
    interest_rate = body.get("interest_rate")
    monthly_payment = body.get("monthly_payment")
    start_date = body.get("start_date", "")
    end_date = body.get("end_date", "")
    lender = body.get("lender", "")
    notes = body.get("notes", "")
    linked_asset_type = body.get("linked_asset_type")
    linked_asset_id = body.get("linked_asset_id")
    placeholder = "%s" if USE_POSTGRES else "?"

    if not name or current_balance is None:
        return {"success": False, "error": "Name and current balance are required"}

    try:
        with get_db() as conn:
            conn.execute(f"""
                INSERT INTO liabilities
                (user_id, name, liability_type, original_amount, current_balance, interest_rate,
                 monthly_payment, start_date, end_date, lender, notes, linked_asset_type, linked_asset_id, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (user_id, name, liability_type, original_amount, current_balance, interest_rate,
                  monthly_payment, start_date, end_date, lender, notes, linked_asset_type, linked_asset_id, env_id))
            conn.commit()
        return {"success": True, "message": f"Added {name}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/liabilities/{liability_id}")
async def update_liability(liability_id: int, request: Request):
    """Update a liability."""
    body = await request.json()

    updates = []
    params = []

    fields = ["name", "liability_type", "original_amount", "current_balance",
              "interest_rate", "monthly_payment", "start_date", "end_date", "lender", "notes",
              "linked_asset_type", "linked_asset_id"]

    for field in fields:
        if field in body:
            updates.append(f"{field} = ?")
            value = body[field]
            if field in ["original_amount", "current_balance", "interest_rate", "monthly_payment"]:
                value = float(value) if value else None
            elif field == "linked_asset_id":
                value = int(value) if value else None
            params.append(value)

    if not params:
        return {"success": False, "error": "No updates provided"}

    params.append(liability_id)

    try:
        with get_db() as conn:
            conn.execute(f"UPDATE liabilities SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/liabilities/{liability_id}")
async def delete_liability(liability_id: int):
    """Delete a liability."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM liabilities WHERE id = ?", (liability_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== WATCHLIST ==============

def fetch_watchlist_chart_data(symbol):
    """Fetch intraday chart data using direct Yahoo Finance API (not yfinance library)."""
    import time
    try:
        timestamp = int(time.time())
        # Use 5m intervals for 1 day
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range=1d&_={timestamp}'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Cache-Control': 'no-cache'
        }
        response = requests.get(url, headers=headers, timeout=10)

        if response.status_code != 200:
            return None

        data = response.json()
        result = data.get('chart', {}).get('result', [])
        if not result:
            return None

        timestamps = result[0].get('timestamp', [])
        indicators = result[0].get('indicators', {})
        quote = indicators.get('quote', [{}])[0]
        closes = quote.get('close', [])

        if not timestamps or not closes:
            return None

        chart_data = []
        for i, ts in enumerate(timestamps):
            if i < len(closes) and closes[i] is not None:
                from datetime import datetime
                dt = datetime.fromtimestamp(ts)
                chart_data.append({
                    'timestamp': dt.isoformat(),
                    'price': round(closes[i], 2)
                })

        return chart_data if chart_data else None
    except Exception as e:
        print(f"[Watchlist] Chart error for {symbol}: {e}")
        return None


@app.get("/api/stocks/{symbol}/chart")
async def get_stock_chart(symbol: str, range: str = "1mo"):
    """Get historical OHLCV chart data for a stock symbol."""
    import time

    range_map = {
        "1d": ("5m", "1d"),
        "5d": ("15m", "5d"),
        "1mo": ("1d", "1mo"),
        "3mo": ("1d", "3mo"),
        "6mo": ("1d", "6mo"),
        "ytd": ("1d", "ytd"),
        "1y": ("1d", "1y"),
        "2y": ("1wk", "2y"),
        "5y": ("1wk", "5y"),
        "10y": ("1mo", "10y"),
        "max": ("1mo", "max"),
    }

    if range not in range_map:
        return {"error": f"Invalid range: {range}. Valid: {list(range_map.keys())}"}

    interval, yf_range = range_map[range]

    try:
        timestamp = int(time.time())
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={yf_range}&_={timestamp}'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Cache-Control': 'no-cache'
        }
        response = requests.get(url, headers=headers, timeout=15)

        if response.status_code != 200:
            return {"error": f"Yahoo Finance returned {response.status_code}"}

        data = response.json()
        result = data.get('chart', {}).get('result', [])
        if not result:
            return {"error": "No data returned"}

        timestamps = result[0].get('timestamp', [])
        meta = result[0].get('meta', {})
        indicators = result[0].get('indicators', {})
        quote = indicators.get('quote', [{}])[0]

        opens = quote.get('open', [])
        highs = quote.get('high', [])
        lows = quote.get('low', [])
        closes = quote.get('close', [])
        volumes = quote.get('volume', [])

        data_points = []
        for i, ts in enumerate(timestamps):
            c = closes[i] if i < len(closes) else None
            if c is None:
                continue
            data_points.append({
                'timestamp': ts,
                'open': round(opens[i], 4) if i < len(opens) and opens[i] is not None else None,
                'high': round(highs[i], 4) if i < len(highs) and highs[i] is not None else None,
                'low': round(lows[i], 4) if i < len(lows) and lows[i] is not None else None,
                'close': round(c, 4),
                'volume': volumes[i] if i < len(volumes) and volumes[i] is not None else 0,
            })

        return {
            "symbol": symbol,
            "range": range,
            "interval": interval,
            "data_points": data_points,
            "meta": {
                "currency": meta.get("currency", "USD"),
                "previous_close": meta.get("chartPreviousClose") or meta.get("previousClose"),
                "regular_market_price": meta.get("regularMarketPrice"),
            }
        }
    except Exception as e:
        print(f"[StockChart] Error for {symbol} range={range}: {e}")
        return {"error": str(e)}


@app.get("/api/watchlist")
async def get_watchlist(request: Request, user: dict = Depends(require_auth)):
    """Get user's watchlist with current prices, chart data, and opportunity analyzer metrics."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, symbol, name, exchange, added_at
            FROM watchlist
            WHERE user_id = {placeholder}
            ORDER BY added_at DESC
        """, (user_id,)).fetchall()

    watchlist = []
    symbols_to_fetch = []

    for row in rows:
        item = dict(row)
        symbols_to_fetch.append(item['symbol'])
        watchlist.append(item)

    # Get current market status
    market_status = get_market_status()

    # Fetch opportunity analyzer metrics from company_market_data
    market_data_cache = {}
    if symbols_to_fetch:
        with get_db() as conn:
            placeholders_str = ", ".join([placeholder] * len(symbols_to_fetch))
            if USE_POSTGRES:
                rows_data = conn.execute(f"""
                    SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                           peg_ratio, price_to_book, dividend_yield, beta,
                           fifty_two_week_high, fifty_two_week_low, revenue,
                           profit_margin, operating_margin, sector, industry,
                           shares_outstanding, eps
                    FROM company_market_data
                    WHERE symbol IN ({placeholders_str})
                """, tuple(symbols_to_fetch)).fetchall()
            else:
                rows_data = conn.execute(f"""
                    SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                           peg_ratio, price_to_book, dividend_yield, beta,
                           fifty_two_week_high, fifty_two_week_low, revenue,
                           profit_margin, operating_margin, sector, industry,
                           shares_outstanding, eps
                    FROM company_market_data
                    WHERE symbol IN ({placeholders_str})
                """, symbols_to_fetch).fetchall()

            for row_data in rows_data:
                market_data_cache[row_data['symbol']] = dict(row_data)

    # Fetch current prices using direct Yahoo API (not yfinance - avoids rate limits)
    if symbols_to_fetch:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        # Fetch quotes in parallel
        quotes = {}
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_quote, s): s for s in symbols_to_fetch}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    quotes[symbol] = future.result()
                except Exception as e:
                    print(f"[Watchlist] Quote error for {symbol}: {e}")
                    quotes[symbol] = None

        # Fetch chart data in parallel
        charts = {}
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_watchlist_chart_data, s): s for s in symbols_to_fetch}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    charts[symbol] = future.result()
                except Exception as e:
                    print(f"[Watchlist] Chart error for {symbol}: {e}")
                    charts[symbol] = None

        # Fetch missing market data for symbols not in company_market_data cache
        missing_market_data = [s for s in symbols_to_fetch if s not in market_data_cache]
        if missing_market_data:
            import asyncio
            for sym in missing_market_data:
                try:
                    await refresh_market_data(sym)
                    print(f"[Watchlist] Fetched missing market data for {sym}")
                except Exception as e:
                    print(f"[Watchlist] Failed to fetch market data for {sym}: {e}")

            # Re-fetch market data cache after populating missing ones
            with get_db() as conn:
                placeholders_str = ", ".join([placeholder] * len(symbols_to_fetch))
                if USE_POSTGRES:
                    rows_data = conn.execute(f"""
                        SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                               peg_ratio, price_to_book, dividend_yield, beta,
                               fifty_two_week_high, fifty_two_week_low, revenue,
                               profit_margin, operating_margin, sector, industry,
                               shares_outstanding, eps
                        FROM company_market_data
                        WHERE symbol IN ({placeholders_str})
                    """, tuple(symbols_to_fetch)).fetchall()
                else:
                    rows_data = conn.execute(f"""
                        SELECT symbol, market_cap, pe_ratio, forward_pe, ps_ratio, forward_ps,
                               peg_ratio, price_to_book, dividend_yield, beta,
                               fifty_two_week_high, fifty_two_week_low, revenue,
                               profit_margin, operating_margin, sector, industry,
                               shares_outstanding, eps
                        FROM company_market_data
                        WHERE symbol IN ({placeholders_str})
                    """, symbols_to_fetch).fetchall()

                for row_data in rows_data:
                    market_data_cache[row_data['symbol']] = dict(row_data)

        # Fetch analyst recommendations and earnings dates for watchlist symbols
        recommendations = get_cached_recommendations(symbols_to_fetch)
        earnings_dates = get_cached_earnings_dates(symbols_to_fetch)

        # Populate each watchlist item
        for item in watchlist:
            symbol = item['symbol']

            # Add quote data
            quote = quotes.get(symbol)
            if quote and quote.get('price'):
                item['current_price'] = quote['price']
                item['change'] = quote.get('change')
                item['change_pct'] = quote.get('change_pct')
            else:
                item['current_price'] = None
                item['change'] = None
                item['change_pct'] = None

            # Add chart data
            item['chart_data'] = charts.get(symbol)

            # Add opportunity analyzer metrics from cache
            mkt = market_data_cache.get(symbol, {})
            item['market_cap'] = mkt.get('market_cap')
            item['pe_ratio'] = mkt.get('pe_ratio')
            item['forward_pe'] = mkt.get('forward_pe')
            item['ps_ratio'] = mkt.get('ps_ratio')
            item['forward_ps'] = mkt.get('forward_ps')
            item['peg_ratio'] = mkt.get('peg_ratio')
            item['price_to_book'] = mkt.get('price_to_book')
            item['dividend_yield'] = mkt.get('dividend_yield')
            item['beta'] = mkt.get('beta')
            item['fifty_two_week_high'] = mkt.get('fifty_two_week_high')
            item['fifty_two_week_low'] = mkt.get('fifty_two_week_low')
            item['revenue'] = mkt.get('revenue')
            item['profit_margin'] = mkt.get('profit_margin')
            item['operating_margin'] = mkt.get('operating_margin')
            item['sector'] = mkt.get('sector')
            item['industry'] = mkt.get('industry')

            # Add analyst recommendation
            rec = recommendations.get(symbol)
            if rec:
                item['analyst_rating'] = rec['rating']
                item['analyst_rating_color'] = rec['rating_color']
            else:
                item['analyst_rating'] = None
                item['analyst_rating_color'] = None

            # Add next earnings date
            item['next_earnings_date'] = earnings_dates.get(symbol)

            # Calculate 52-week position (0-100%)
            if item['current_price'] and item.get('fifty_two_week_high') and item.get('fifty_two_week_low'):
                range_52w = item['fifty_two_week_high'] - item['fifty_two_week_low']
                if range_52w > 0:
                    item['fifty_two_week_position'] = round(((item['current_price'] - item['fifty_two_week_low']) / range_52w) * 100, 1)
                else:
                    item['fifty_two_week_position'] = 50
            else:
                item['fifty_two_week_position'] = None

            # Extended hours placeholders (would need separate API call)
            item['pre_market_price'] = None
            item['pre_market_change'] = None
            item['pre_market_change_pct'] = None
            item['post_market_price'] = None
            item['post_market_change'] = None
            item['post_market_change_pct'] = None

    # Convert market_status to iOS-expected format
    # iOS expects: {"is_open": bool, "session": "Pre-Market"|"Regular"|"Post-Market"|"Closed"}
    us_status = market_status.get("us", {})
    is_us_open = us_status.get("open", False)

    # Determine session based on time
    now_et = datetime.now(ZoneInfo("America/New_York"))
    hour = now_et.hour
    minute = now_et.minute
    time_mins = hour * 60 + minute
    weekday = now_et.weekday()

    if weekday >= 5:  # Weekend
        session = "Closed"
    elif 240 <= time_mins < 570:  # 4:00 AM - 9:30 AM ET
        session = "Pre-Market"
    elif 570 <= time_mins < 960:  # 9:30 AM - 4:00 PM ET
        session = "Regular"
    elif 960 <= time_mins < 1200:  # 4:00 PM - 8:00 PM ET
        session = "Post-Market"
    else:
        session = "Closed"

    ios_market_status = {
        "is_open": is_us_open,
        "session": session
    }

    return {
        "watchlist": watchlist,
        "market_status": ios_market_status
    }


@app.post("/api/watchlist")
async def add_to_watchlist(request: Request, user: dict = Depends(require_auth)):
    """Add a stock to the user's watchlist."""
    user_id = user['id']
    data = await request.json()

    symbol = data.get('symbol', '').upper()
    exchange = data.get('exchange')

    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    # Get stock name from yfinance
    name = None
    try:
        import yfinance as yf
        ticker = yf.Ticker(symbol)
        info = ticker.info
        name = info.get('shortName') or info.get('longName') or symbol
    except Exception as e:
        print(f"Could not fetch name for {symbol}: {e}")
        name = symbol

    placeholder = "%s" if USE_POSTGRES else "?"

    try:
        with get_db() as conn:
            if USE_POSTGRES:
                conn.execute(f"""
                    INSERT INTO watchlist (user_id, symbol, name, exchange)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder})
                    ON CONFLICT (user_id, symbol) DO UPDATE SET
                        name = EXCLUDED.name,
                        exchange = EXCLUDED.exchange
                """, (user_id, symbol, name, exchange))
            else:
                conn.execute(f"""
                    INSERT OR REPLACE INTO watchlist (user_id, symbol, name, exchange)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (user_id, symbol, name, exchange))
            conn.commit()

            # Fetch the inserted/updated row
            row = conn.execute(f"""
                SELECT id, symbol, name, exchange, added_at
                FROM watchlist
                WHERE user_id = {placeholder} AND symbol = {placeholder}
            """, (user_id, symbol)).fetchone()

        if row:
            item = dict(row)
            # Fetch current price
            try:
                import yfinance as yf
                ticker = yf.Ticker(symbol)
                info = ticker.fast_info
                item['current_price'] = getattr(info, 'last_price', None)
                prev_close = getattr(info, 'previous_close', None)
                if item['current_price'] and prev_close:
                    item['change'] = item['current_price'] - prev_close
                    item['change_pct'] = (item['change'] / prev_close) * 100 if prev_close > 0 else None
            except:
                item['current_price'] = None
                item['change'] = None
                item['change_pct'] = None

            # Trigger background fetch of company market data (Opportunity Analyzer metrics)
            import threading
            import asyncio
            def fetch_market_data_sync(sym):
                try:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    loop.run_until_complete(refresh_market_data(sym))
                    loop.close()
                    print(f"[Watchlist] Fetched market data for {sym}")
                except Exception as e:
                    print(f"[Watchlist] Background market data fetch for {sym}: {e}")
            threading.Thread(target=fetch_market_data_sync, args=(symbol,), daemon=True).start()

            return item
        else:
            raise HTTPException(status_code=500, detail="Failed to add to watchlist")

    except Exception as e:
        if "UNIQUE constraint" in str(e) or "duplicate key" in str(e).lower():
            raise HTTPException(status_code=400, detail="Stock already in watchlist")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/watchlist/{item_id}")
async def remove_from_watchlist(item_id: int, user: dict = Depends(require_auth)):
    """Remove a stock from the user's watchlist."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    try:
        with get_db() as conn:
            # Verify ownership before deleting
            row = conn.execute(f"""
                SELECT id FROM watchlist WHERE id = {placeholder} AND user_id = {placeholder}
            """, (item_id, user_id)).fetchone()

            if not row:
                raise HTTPException(status_code=404, detail="Watchlist item not found")

            conn.execute(f"DELETE FROM watchlist WHERE id = {placeholder}", (item_id,))
            conn.commit()

        return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============== INCOME ==============

INCOME_TYPES = [
    {"id": "salary", "name": "Salary", "icon": "💼", "description": "Regular employment income"},
    {"id": "rental", "name": "Rental Income", "icon": "🏠", "description": "Income from rental properties"},
    {"id": "dividend", "name": "Dividends", "icon": "📈", "description": "Stock/fund dividend payments"},
    {"id": "interest", "name": "Interest", "icon": "🏦", "description": "Bank/bond interest income"},
    {"id": "business", "name": "Business Income", "icon": "🏪", "description": "Self-employment/business profits"},
    {"id": "freelance", "name": "Freelance", "icon": "💻", "description": "Contract/gig work income"},
    {"id": "pension", "name": "Pension", "icon": "👴", "description": "Retirement pension payments"},
    {"id": "social_security", "name": "Social Security", "icon": "🏛️", "description": "Government benefits"},
    {"id": "royalties", "name": "Royalties", "icon": "🎵", "description": "Creative/intellectual property income"},
    {"id": "capital_gains", "name": "Capital Gains", "icon": "📊", "description": "Investment sale profits"},
    {"id": "other", "name": "Other", "icon": "📋", "description": "Other income sources"},
]

INCOME_FREQUENCIES = [
    {"id": "weekly", "name": "Weekly", "multiplier": 4.33},
    {"id": "bi_weekly", "name": "Bi-Weekly", "multiplier": 2.17},
    {"id": "monthly", "name": "Monthly", "multiplier": 1},
    {"id": "quarterly", "name": "Quarterly", "multiplier": 0.33},
    {"id": "annually", "name": "Annually", "multiplier": 0.083},
    {"id": "one_time", "name": "One-Time", "multiplier": 0},
]

# ============== EXPENSE TYPES ==============

EXPENSE_TYPES = [
    {"id": "fixed", "name": "Fixed", "icon": "📌", "description": "Regular recurring expenses that stay the same"},
    {"id": "variable", "name": "Variable", "icon": "📊", "description": "Expenses that vary month to month"},
]

EXPENSE_CATEGORIES = [
    # Fixed expense categories
    {"id": "rent_mortgage", "name": "Rent/Mortgage", "icon": "🏠", "type": "fixed"},
    {"id": "utilities", "name": "Utilities", "icon": "💡", "type": "fixed"},
    {"id": "insurance", "name": "Insurance", "icon": "🛡️", "type": "fixed"},
    {"id": "subscriptions", "name": "Subscriptions", "icon": "📱", "type": "fixed"},
    {"id": "loan_payments", "name": "Loan Payments", "icon": "💳", "type": "fixed"},
    {"id": "memberships", "name": "Memberships", "icon": "🏋️", "type": "fixed"},
    {"id": "childcare", "name": "Childcare/Education", "icon": "👶", "type": "fixed"},
    {"id": "internet_phone", "name": "Internet/Phone", "icon": "📶", "type": "fixed"},
    # Variable expense categories
    {"id": "groceries", "name": "Groceries", "icon": "🛒", "type": "variable"},
    {"id": "dining", "name": "Dining Out", "icon": "🍽️", "type": "variable"},
    {"id": "transportation", "name": "Transportation", "icon": "🚗", "type": "variable"},
    {"id": "entertainment", "name": "Entertainment", "icon": "🎬", "type": "variable"},
    {"id": "shopping", "name": "Shopping", "icon": "🛍️", "type": "variable"},
    {"id": "healthcare", "name": "Healthcare", "icon": "🏥", "type": "variable"},
    {"id": "personal_care", "name": "Personal Care", "icon": "💇", "type": "variable"},
    {"id": "travel", "name": "Travel", "icon": "✈️", "type": "variable"},
    {"id": "gifts", "name": "Gifts/Donations", "icon": "🎁", "type": "variable"},
    {"id": "pets", "name": "Pets", "icon": "🐾", "type": "variable"},
    {"id": "other", "name": "Other", "icon": "📋", "type": "variable"},
]

EXPENSE_FREQUENCIES = [
    {"id": "weekly", "name": "Weekly", "multiplier": 4.33},
    {"id": "bi_weekly", "name": "Bi-Weekly", "multiplier": 2.17},
    {"id": "monthly", "name": "Monthly", "multiplier": 1},
    {"id": "quarterly", "name": "Quarterly", "multiplier": 0.33},
    {"id": "annually", "name": "Annually", "multiplier": 0.083},
]


@app.get("/income", response_class=HTMLResponse)
async def income_page(request: Request, user: dict = Depends(require_auth)):
    """Render the income page."""
    return templates.TemplateResponse("income.html", {"request": request, "user": user})


@app.get("/api/income")
async def get_income(request: Request, user: dict = Depends(require_auth)):
    """Get all income sources."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, name, income_type, amount, frequency, is_active,
                   start_date, end_date, source_details, notes, added_at
            FROM income_sources
            WHERE user_id = {placeholder}
            ORDER BY is_active DESC, amount DESC
        """, (user_id,)).fetchall()

    # Calculate monthly totals
    income_sources = []
    total_monthly = 0

    freq_multipliers = {f["id"]: f["multiplier"] for f in INCOME_FREQUENCIES}

    for row in rows:
        item = dict(row)
        multiplier = freq_multipliers.get(item["frequency"], 1)
        monthly_amount = item["amount"] * multiplier if item["is_active"] else 0
        item["monthly_amount"] = round(monthly_amount, 2)
        total_monthly += monthly_amount
        income_sources.append(item)

    return {
        "income_sources": income_sources,
        "summary": {
            "total_monthly": round(total_monthly, 2),
            "total_annual": round(total_monthly * 12, 2),
            "active_sources": sum(1 for i in income_sources if i["is_active"]),
            "total_sources": len(income_sources)
        },
        "income_types": INCOME_TYPES,
        "frequencies": INCOME_FREQUENCIES
    }


@app.post("/api/income")
async def add_income(request: Request, user: dict = Depends(require_auth)):
    """Add a new income source."""
    user_id = user['id']
    env_id = user.get('environment_id', 1)
    data = await request.json()
    placeholder = "%s" if USE_POSTGRES else "?"

    required = ["name", "income_type", "amount", "frequency"]
    for field in required:
        if not data.get(field):
            return {"success": False, "error": f"Missing required field: {field}"}

    try:
        with get_db() as conn:
            cursor = conn.execute(f"""
                INSERT INTO income_sources
                (user_id, name, income_type, amount, frequency, is_active, start_date, source_details, notes, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id,
                data["name"],
                data["income_type"],
                float(data["amount"]),
                data["frequency"],
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("source_details"),
                data.get("notes"),
                env_id
            ))
            conn.commit()
            return {"success": True, "id": cursor.lastrowid}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/income/{income_id}")
async def update_income(income_id: int, request: Request):
    """Update an income source."""
    data = await request.json()

    try:
        with get_db() as conn:
            conn.execute("""
                UPDATE income_sources SET
                    name = ?,
                    income_type = ?,
                    amount = ?,
                    frequency = ?,
                    is_active = ?,
                    start_date = ?,
                    end_date = ?,
                    source_details = ?,
                    notes = ?
                WHERE id = ?
            """, (
                data.get("name"),
                data.get("income_type"),
                float(data.get("amount", 0)),
                data.get("frequency"),
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("end_date"),
                data.get("source_details"),
                data.get("notes"),
                income_id
            ))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/income/{income_id}")
async def delete_income(income_id: int):
    """Delete an income source."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM income_sources WHERE id = ?", (income_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== EXPENSES ==============

@app.get("/expenses", response_class=HTMLResponse)
async def expenses_page(request: Request, user: dict = Depends(require_auth)):
    """Render the expenses page."""
    return templates.TemplateResponse("expenses.html", {"request": request, "user": user})


@app.get("/api/expenses")
async def get_expenses(request: Request, user: dict = Depends(require_auth)):
    """Get all expenses."""
    user_id = user['id']
    placeholder = "%s" if USE_POSTGRES else "?"

    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, name, expense_type, category, amount, frequency, is_active,
                   start_date, end_date, notes, added_at
            FROM expenses
            WHERE user_id = {placeholder}
            ORDER BY expense_type, is_active DESC, amount DESC
        """, (user_id,)).fetchall()

    # Calculate monthly totals
    expenses = []
    total_fixed_monthly = 0
    total_variable_monthly = 0

    freq_multipliers = {f["id"]: f["multiplier"] for f in EXPENSE_FREQUENCIES}

    for row in rows:
        item = dict(row)
        multiplier = freq_multipliers.get(item["frequency"], 1)
        monthly_amount = item["amount"] * multiplier if item["is_active"] else 0
        item["monthly_amount"] = round(monthly_amount, 2)

        # Get category info
        category_info = next((c for c in EXPENSE_CATEGORIES if c["id"] == item["category"]), None)
        if category_info:
            item["category_name"] = category_info["name"]
            item["category_icon"] = category_info["icon"]
        else:
            item["category_name"] = item["category"]
            item["category_icon"] = "📋"

        if item["expense_type"] == "fixed":
            total_fixed_monthly += monthly_amount
        else:
            total_variable_monthly += monthly_amount

        expenses.append(item)

    total_monthly = total_fixed_monthly + total_variable_monthly

    return {
        "expenses": expenses,
        "summary": {
            "total_monthly": round(total_monthly, 2),
            "total_annual": round(total_monthly * 12, 2),
            "fixed_monthly": round(total_fixed_monthly, 2),
            "variable_monthly": round(total_variable_monthly, 2),
            "active_expenses": sum(1 for e in expenses if e["is_active"]),
            "total_expenses": len(expenses)
        },
        "expense_types": EXPENSE_TYPES,
        "expense_categories": EXPENSE_CATEGORIES,
        "frequencies": EXPENSE_FREQUENCIES
    }


@app.post("/api/expenses")
async def add_expense(request: Request, user: dict = Depends(require_auth)):
    """Add a new expense."""
    user_id = user['id']
    env_id = user.get('environment_id', 1)
    data = await request.json()
    placeholder = "%s" if USE_POSTGRES else "?"

    required = ["name", "expense_type", "category", "amount", "frequency"]
    for field in required:
        if not data.get(field):
            return {"success": False, "error": f"Missing required field: {field}"}

    try:
        with get_db() as conn:
            cursor = conn.execute(f"""
                INSERT INTO expenses
                (user_id, name, expense_type, category, amount, frequency, is_active, start_date, notes, environment_id)
                VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
            """, (
                user_id,
                data["name"],
                data["expense_type"],
                data["category"],
                float(data["amount"]),
                data["frequency"],
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("notes"),
                env_id
            ))
            conn.commit()
            return {"success": True, "id": cursor.lastrowid}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/expenses/{expense_id}")
async def update_expense(expense_id: int, request: Request):
    """Update an expense."""
    data = await request.json()

    try:
        with get_db() as conn:
            conn.execute("""
                UPDATE expenses SET
                    name = ?,
                    expense_type = ?,
                    category = ?,
                    amount = ?,
                    frequency = ?,
                    is_active = ?,
                    start_date = ?,
                    end_date = ?,
                    notes = ?
                WHERE id = ?
            """, (
                data.get("name"),
                data.get("expense_type"),
                data.get("category"),
                float(data.get("amount", 0)),
                data.get("frequency"),
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("end_date"),
                data.get("notes"),
                expense_id
            ))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/expenses/{expense_id}")
async def delete_expense(expense_id: int):
    """Delete an expense."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== MASTER DASHBOARD ==============

@app.get("/dashboard")
async def dashboard_redirect():
    """Redirect /dashboard to home page."""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/", status_code=302)


@app.get("/api/dashboard")
async def get_dashboard_data(request: Request, user: dict = Depends(require_auth)):
    """Get complete financial dashboard data."""
    user_id = user['id']
    TAX_RATE = 0.25  # 25% capital gains tax
    placeholder = "%s" if USE_POSTGRES else "?"

    # Get stocks/crypto by category
    with get_db() as conn:
        portfolio_rows = conn.execute(f"""
            SELECT p.symbol, p.name, p.quantity, p.purchase_price, p.category_id,
                   p.custom_dividend_yield, p.tax_exempt,
                   c.name as category_name, c.color as category_color,
                   s.type as symbol_type
            FROM portfolio p
            LEFT JOIN portfolio_categories c ON p.category_id = c.id
            LEFT JOIN stock_symbols s ON p.symbol = s.symbol
            WHERE p.user_id = {placeholder}
        """, (user_id,)).fetchall()

        # Get real estate
        real_estate_rows = conn.execute(f"""
            SELECT id, name, property_type, purchase_price, current_value, tax_exempt
            FROM real_estate WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

        # Get liabilities with linking info
        liability_rows = conn.execute(f"""
            SELECT name, liability_type, current_balance, monthly_payment,
                   linked_asset_type, linked_asset_id
            FROM liabilities WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

        # Get income sources
        income_rows = conn.execute(f"""
            SELECT name, income_type, amount, frequency, is_active
            FROM income_sources WHERE user_id = {placeholder} AND is_active = 1
        """, (user_id,)).fetchall()

        # Get expenses
        expense_rows = conn.execute(f"""
            SELECT name, expense_type, category, amount, frequency, is_active
            FROM expenses WHERE user_id = {placeholder} AND is_active = 1
        """, (user_id,)).fetchall()

    # Calculate income totals
    freq_multipliers = {"weekly": 4.33, "bi_weekly": 2.17, "monthly": 1, "quarterly": 0.33, "annually": 0.083, "one_time": 0}
    total_monthly_income = 0
    income_by_type = {}

    for inc in income_rows:
        multiplier = freq_multipliers.get(inc["frequency"], 1)
        monthly_amount = inc["amount"] * multiplier
        total_monthly_income += monthly_amount

        inc_type = inc["income_type"]
        if inc_type not in income_by_type:
            income_by_type[inc_type] = 0
        income_by_type[inc_type] += monthly_amount

    # Calculate expense totals
    total_monthly_expenses = 0
    fixed_expenses = 0
    variable_expenses = 0

    for exp in expense_rows:
        multiplier = freq_multipliers.get(exp["frequency"], 1)
        monthly_amount = exp["amount"] * multiplier
        total_monthly_expenses += monthly_amount

        if exp["expense_type"] == "fixed":
            fixed_expenses += monthly_amount
        else:
            variable_expenses += monthly_amount

    # Use cached quotes from database for instant loading (background fetcher keeps them updated)
    symbols = [row["symbol"] for row in portfolio_rows]
    quotes = get_cached_quotes(symbols)

    # For any symbols without cache, fetch live (only happens for newly added stocks)
    missing_symbols = [s for s in symbols if s not in quotes]
    if missing_symbols:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(fetch_quote, s): s for s in missing_symbols}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    quotes[symbol] = future.result()
                except:
                    quotes[symbol] = None

    # Use cached dividend data (will fetch missing on-demand)
    dividend_data = get_cached_dividends(symbols, fetch_missing=True)
    dividend_cache = {sym: data.get("dividend_yield", 0) for sym, data in dividend_data.items() if data.get("dividend_yield")}

    # Calculate stock values by category and dividend income
    categories = {}
    crypto_total = 0
    stocks_total = 0
    annual_dividend_income = 0
    dividend_stocks = []
    portfolio_taxable_gain = 0
    portfolio_tax_exempt_gain = 0
    portfolio_estimated_tax = 0
    portfolio_daily_change = 0  # Track total daily change

    for row in portfolio_rows:
        quote = quotes.get(row["symbol"])
        if quote and quote["price"]:
            market_value = quote["price"] * row["quantity"]
            cost_basis = (row["purchase_price"] or 0) * row["quantity"]
            gain = market_value - cost_basis

            # Calculate daily change for this position
            daily_change = (quote.get("change") or 0) * row["quantity"]
            portfolio_daily_change += daily_change

            # Tax calculation for this holding
            is_tax_exempt = bool(row["tax_exempt"]) if "tax_exempt" in row.keys() else False
            if gain > 0:
                if is_tax_exempt:
                    portfolio_tax_exempt_gain += gain
                else:
                    portfolio_taxable_gain += gain
                    portfolio_estimated_tax += gain * TAX_RATE

            cat_name = row["category_name"] or "Uncategorized"
            cat_color = row["category_color"] or "#6e7681"

            if cat_name not in categories:
                categories[cat_name] = {"value": 0, "cost": 0, "color": cat_color, "type": "stocks"}

            categories[cat_name]["value"] += market_value
            categories[cat_name]["cost"] += cost_basis

            # Track crypto separately
            is_crypto = row["symbol_type"] == "crypto" or row["symbol"].endswith("-USD")
            if is_crypto:
                crypto_total += market_value
            else:
                stocks_total += market_value

                # Calculate dividend income for stocks (not crypto)
                # Check for custom dividend yield first (user override)
                custom_yield = row["custom_dividend_yield"] if "custom_dividend_yield" in row.keys() else None
                if custom_yield and custom_yield > 0:
                    dividend_yield_pct = custom_yield
                    dividend_source = "custom"
                else:
                    dividend_yield_pct = dividend_cache.get(row["symbol"], 0)
                    dividend_source = "api" if dividend_yield_pct > 0 else None

                if dividend_yield_pct > 0:
                    # Calculate from yield
                    current_price = quote["price"]
                    annual_div_per_share = current_price * (dividend_yield_pct / 100)
                    stock_annual_dividend = annual_div_per_share * row["quantity"]
                    annual_dividend_income += stock_annual_dividend
                    dividend_stocks.append({
                        "symbol": row["symbol"],
                        "name": row["name"],
                        "quantity": row["quantity"],
                        "dividend_per_share": round(annual_div_per_share, 4),
                        "annual_dividend": round(stock_annual_dividend, 2),
                        "dividend_yield": dividend_yield_pct,
                        "source": dividend_source
                    })

    # Add dividend income to income totals
    monthly_dividend_income = annual_dividend_income / 12
    total_monthly_income += monthly_dividend_income
    if monthly_dividend_income > 0:
        if "dividend" not in income_by_type:
            income_by_type["dividend"] = 0
        income_by_type["dividend"] += monthly_dividend_income

    # Calculate real estate totals and linked liabilities
    real_estate_gross = 0
    real_estate_cost = 0
    real_estate_by_id = {}
    real_estate_taxable_gain = 0
    real_estate_tax_exempt_gain = 0
    real_estate_estimated_tax = 0

    for re in real_estate_rows:
        current_val = re["current_value"] or 0
        cost_val = re["purchase_price"] or 0
        gain = current_val - cost_val

        real_estate_gross += current_val
        real_estate_cost += cost_val
        real_estate_by_id[re["id"]] = current_val

        # Tax calculation for this property
        is_tax_exempt = bool(re["tax_exempt"]) if "tax_exempt" in re.keys() else False
        if gain > 0:
            if is_tax_exempt:
                real_estate_tax_exempt_gain += gain
            else:
                real_estate_taxable_gain += gain
                real_estate_estimated_tax += gain * TAX_RATE

    # Separate linked vs unlinked liabilities
    linked_liabilities_total = 0  # Mortgages linked to properties
    unlinked_liabilities_total = 0  # Other debts
    monthly_payments = 0
    liability_breakdown = {}

    for l in liability_rows:
        balance = l["current_balance"] or 0
        monthly_payments += l["monthly_payment"] or 0
        ltype = l["liability_type"] or "other"

        if ltype not in liability_breakdown:
            liability_breakdown[ltype] = 0
        liability_breakdown[ltype] += balance

        # Check if this liability is linked to a real estate asset
        if l["linked_asset_type"] == "real_estate" and l["linked_asset_id"]:
            linked_liabilities_total += balance
        else:
            unlinked_liabilities_total += balance

    # Calculate net real estate value (market value - linked mortgages)
    real_estate_net = real_estate_gross - linked_liabilities_total

    if real_estate_gross > 0:
        categories["Real Estate"] = {
            "value": real_estate_net,  # NET value (after mortgages)
            "gross_value": real_estate_gross,  # Gross market value
            "linked_debt": linked_liabilities_total,  # Mortgage debt
            "cost": real_estate_cost,
            "color": "#a371f7",
            "type": "real_estate"
        }

    # All liabilities for display purposes
    liabilities_total = linked_liabilities_total + unlinked_liabilities_total

    # Calculate totals - net worth uses NET real estate value, so only unlinked liabilities affect it
    # (linked liabilities are already subtracted from real estate value in categories)
    total_assets = sum(c["value"] for c in categories.values())
    total_cost = sum(c["cost"] for c in categories.values())
    net_worth = total_assets - unlinked_liabilities_total

    # Calculate net savings (income - expenses - liability payments)
    total_outflow = total_monthly_expenses + monthly_payments
    net_monthly_savings = total_monthly_income - total_outflow

    # Get analyst recommendations for portfolio stocks
    recommendations = get_cached_recommendations(symbols)
    analyst_summary = []
    for row in portfolio_rows:
        rec = recommendations.get(row["symbol"])
        if rec:
            quote = quotes.get(row["symbol"])
            market_value = quote["price"] * row["quantity"] if quote and quote.get("price") else 0
            analyst_summary.append({
                "symbol": row["symbol"],
                "name": row["name"],
                "rating": rec["rating"],
                "rating_color": rec["rating_color"],
                "score": rec["score"],
                "total_analysts": rec["total_analysts"],
                "market_value": round(market_value, 2)
            })

    # Calculate portfolio value before today's change for percentage calculation
    portfolio_value_yesterday = (stocks_total + crypto_total) - portfolio_daily_change

    return {
        "net_worth": round(net_worth, 2),
        "total_assets": round(total_assets, 2),
        "total_liabilities": round(liabilities_total, 2),
        "linked_liabilities": round(linked_liabilities_total, 2),
        "unlinked_liabilities": round(unlinked_liabilities_total, 2),
        "monthly_payments": round(monthly_payments, 2),
        "daily_change": {
            "amount": round(portfolio_daily_change, 2),
            "percentage": round((portfolio_daily_change / portfolio_value_yesterday) * 100, 2) if portfolio_value_yesterday > 0 else 0,
            "is_positive": portfolio_daily_change >= 0
        },
        "assets": {
            "stocks": round(stocks_total, 2),
            "crypto": round(crypto_total, 2),
            "real_estate_gross": round(real_estate_gross, 2),
            "real_estate_net": round(real_estate_net, 2),
            "real_estate_debt": round(linked_liabilities_total, 2),
        },
        "categories": {
            name: {
                "value": round(data["value"], 2),
                "cost": round(data["cost"], 2),
                "gain": round(data["value"] - data["cost"], 2),
                "gross_value": round(data.get("gross_value", data["value"]), 2),
                "linked_debt": round(data.get("linked_debt", 0), 2),
                "color": data["color"],
                "type": data["type"],
                "pct": round(data["value"] / total_assets * 100, 1) if total_assets else 0
            }
            for name, data in categories.items()
        },
        "liability_breakdown": {
            ltype: round(value, 2)
            for ltype, value in liability_breakdown.items()
        },
        "allocation": {
            "stocks_pct": round(stocks_total / total_assets * 100, 1) if total_assets else 0,
            "crypto_pct": round(crypto_total / total_assets * 100, 1) if total_assets else 0,
            "real_estate_pct": round(real_estate_net / total_assets * 100, 1) if total_assets else 0,
        },
        "income": {
            "monthly_total": round(total_monthly_income, 2),
            "annual_total": round(total_monthly_income * 12, 2),
            "by_type": {k: round(v, 2) for k, v in income_by_type.items()},
            "sources_count": len(income_rows) + (1 if monthly_dividend_income > 0 else 0),
            "dividends": {
                "monthly": round(monthly_dividend_income, 2),
                "annual": round(annual_dividend_income, 2),
                "stocks_with_dividends": len(dividend_stocks),
                "details": dividend_stocks
            }
        },
        "cashflow": {
            "monthly_income": round(total_monthly_income, 2),
            "monthly_expenses": round(total_outflow, 2),
            "expenses_breakdown": {
                "fixed": round(fixed_expenses, 2),
                "variable": round(variable_expenses, 2),
                "debt_payments": round(monthly_payments, 2)
            },
            "net_monthly_savings": round(net_monthly_savings, 2),
            "annual_savings": round(net_monthly_savings * 12, 2),
            "savings_rate": round(net_monthly_savings / total_monthly_income * 100, 1) if total_monthly_income > 0 else 0
        },
        "tax": {
            "tax_rate": TAX_RATE,
            "portfolio": {
                "taxable_gain": round(portfolio_taxable_gain, 2),
                "tax_exempt_gain": round(portfolio_tax_exempt_gain, 2),
                "estimated_tax": round(portfolio_estimated_tax, 2)
            },
            "real_estate": {
                "taxable_gain": round(real_estate_taxable_gain, 2),
                "tax_exempt_gain": round(real_estate_tax_exempt_gain, 2),
                "estimated_tax": round(real_estate_estimated_tax, 2)
            },
            "total": {
                "taxable_gain": round(portfolio_taxable_gain + real_estate_taxable_gain, 2),
                "tax_exempt_gain": round(portfolio_tax_exempt_gain + real_estate_tax_exempt_gain, 2),
                "estimated_tax": round(portfolio_estimated_tax + real_estate_estimated_tax, 2),
                "total_gain": round((portfolio_taxable_gain + portfolio_tax_exempt_gain +
                                    real_estate_taxable_gain + real_estate_tax_exempt_gain), 2),
                "gain_after_tax": round((portfolio_taxable_gain + portfolio_tax_exempt_gain +
                                        real_estate_taxable_gain + real_estate_tax_exempt_gain) -
                                       (portfolio_estimated_tax + real_estate_estimated_tax), 2)
            }
        },
        "analyst_signals": analyst_summary
    }


@app.get("/api/portfolio/summary")
async def get_portfolio_summary(request: Request, user: dict = Depends(require_auth)):
    """Get portfolio summary with historical comparison."""
    import json
    user_id = user['id']

    # Get current portfolio value
    current = calculate_portfolio_value(user_id)
    if not current:
        return {
            "current": None,
            "history": {"day": None, "week": None, "month": None}
        }

    # Get historical snapshots for comparison
    with get_db() as conn:
        if USE_POSTGRES:
            # 1 day ago
            day_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = %s AND created_at <= NOW() - INTERVAL '1 day'
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()

            # 1 week ago
            week_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = %s AND created_at <= NOW() - INTERVAL '7 days'
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()

            # 1 month ago
            month_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = %s AND created_at <= NOW() - INTERVAL '30 days'
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()
        else:
            # 1 day ago
            day_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = ? AND created_at <= datetime('now', '-1 day')
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()

            # 1 week ago
            week_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = ? AND created_at <= datetime('now', '-7 days')
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()

            # 1 month ago
            month_ago = conn.execute("""
                SELECT total_value, total_gain FROM portfolio_snapshots
                WHERE user_id = ? AND created_at <= datetime('now', '-30 days')
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,)).fetchone()

        # Total snapshots
        placeholder = "%s" if USE_POSTGRES else "?"
        row = conn.execute(f"""
            SELECT COUNT(*) as cnt FROM portfolio_snapshots WHERE user_id = {placeholder}
        """, (user_id,)).fetchone()
        snapshot_count = row["cnt"] if USE_POSTGRES else row[0]

    def calc_change(old_val, new_val):
        if not old_val:
            return None
        change = new_val - old_val
        pct = (change / old_val * 100) if old_val else 0
        return {"change": round(change, 2), "pct": round(pct, 2)}

    return {
        "current": current,
        "history": {
            "day": calc_change(day_ago["total_value"] if day_ago else None, current["total_value"]),
            "week": calc_change(week_ago["total_value"] if week_ago else None, current["total_value"]),
            "month": calc_change(month_ago["total_value"] if month_ago else None, current["total_value"]),
        },
        "snapshot_count": snapshot_count
    }


# ============== LLM INSIGHTS ==============

@app.get("/api/insights")
async def get_portfolio_insights(user_id: int = DEFAULT_USER_ID):
    """Generate AI-powered portfolio insights using Claude."""
    import anthropic

    if not ANTHROPIC_API_KEY:
        return {"error": "Anthropic API key not configured", "insights": None}

    # Gather all portfolio data
    with get_db() as conn:
        # Get portfolio holdings with categories
        holdings = conn.execute("""
            SELECT p.symbol, p.name, p.quantity, p.purchase_price,
                   c.name as category_name
            FROM portfolio p
            LEFT JOIN portfolio_categories c ON p.category_id = c.id
            WHERE p.user_id = ?
        """, (user_id,)).fetchall()

        # Get real estate
        real_estate = conn.execute("""
            SELECT name, property_type, purchase_price, current_value
            FROM real_estate WHERE user_id = ?
        """, (user_id,)).fetchall()

        # Get liabilities
        liabilities = conn.execute("""
            SELECT name, liability_type, original_amount, current_balance,
                   interest_rate, monthly_payment
            FROM liabilities WHERE user_id = ?
        """, (user_id,)).fetchall()

        # Get categories
        categories = conn.execute("""
            SELECT name, color FROM portfolio_categories WHERE user_id = ?
        """, (user_id,)).fetchall()

    # Build portfolio summary
    portfolio_data = {
        "holdings": [],
        "categories_breakdown": {},
        "real_estate": [],
        "liabilities": [],
        "totals": {
            "stocks_value": 0,
            "crypto_value": 0,
            "real_estate_value": 0,
            "liabilities_total": 0,
            "net_worth": 0
        }
    }

    # Process holdings with current prices
    for h in holdings:
        quote = fetch_quote(h["symbol"])
        current_price = quote["price"] if quote else 0
        market_value = current_price * h["quantity"]
        cost_basis = (h["purchase_price"] or 0) * h["quantity"]
        gain_loss = market_value - cost_basis
        gain_pct = (gain_loss / cost_basis * 100) if cost_basis > 0 else 0

        category = h["category_name"] or "Uncategorized"
        is_crypto = h["symbol"].endswith("-USD") or "BTC" in h["symbol"] or "ETH" in h["symbol"]

        holding_info = {
            "symbol": h["symbol"],
            "name": h["name"],
            "quantity": h["quantity"],
            "purchase_price": h["purchase_price"],
            "current_price": current_price,
            "market_value": round(market_value, 2),
            "cost_basis": round(cost_basis, 2),
            "gain_loss": round(gain_loss, 2),
            "gain_pct": round(gain_pct, 2),
            "category": category,
            "is_crypto": is_crypto
        }
        portfolio_data["holdings"].append(holding_info)

        # Aggregate by category
        if category not in portfolio_data["categories_breakdown"]:
            portfolio_data["categories_breakdown"][category] = {"value": 0, "cost": 0, "holdings": 0}
        portfolio_data["categories_breakdown"][category]["value"] += market_value
        portfolio_data["categories_breakdown"][category]["cost"] += cost_basis
        portfolio_data["categories_breakdown"][category]["holdings"] += 1

        # Track totals
        if is_crypto:
            portfolio_data["totals"]["crypto_value"] += market_value
        else:
            portfolio_data["totals"]["stocks_value"] += market_value

    # Process real estate
    for re in real_estate:
        portfolio_data["real_estate"].append({
            "name": re["name"],
            "type": re["property_type"],
            "purchase_price": re["purchase_price"],
            "current_value": re["current_value"],
            "gain_loss": (re["current_value"] or 0) - (re["purchase_price"] or 0)
        })
        portfolio_data["totals"]["real_estate_value"] += re["current_value"] or 0

    # Process liabilities
    for l in liabilities:
        portfolio_data["liabilities"].append({
            "name": l["name"],
            "type": l["liability_type"],
            "original_amount": l["original_amount"],
            "current_balance": l["current_balance"],
            "interest_rate": l["interest_rate"],
            "monthly_payment": l["monthly_payment"]
        })
        portfolio_data["totals"]["liabilities_total"] += l["current_balance"] or 0

    # Calculate net worth
    total_assets = (portfolio_data["totals"]["stocks_value"] +
                   portfolio_data["totals"]["crypto_value"] +
                   portfolio_data["totals"]["real_estate_value"])
    portfolio_data["totals"]["net_worth"] = total_assets - portfolio_data["totals"]["liabilities_total"]

    # Generate insights with Claude
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

        prompt = f"""Analyze this investment portfolio and provide actionable insights. Be specific and data-driven.

PORTFOLIO DATA:
{json.dumps(portfolio_data, indent=2)}

Please provide insights in the following categories (use markdown formatting):

## 1. Portfolio Allocation Analysis
- Compare speculative vs long-term holdings
- Assess diversification across categories
- Identify concentration risks

## 2. Risk Assessment
- Evaluate the risk profile (conservative/moderate/aggressive)
- Identify overexposed positions
- Assess crypto exposure relative to total portfolio

## 3. Performance Highlights
- Top performers and underperformers
- Overall gain/loss analysis
- Category-level performance comparison

## 4. Debt & Liability Analysis
- Debt-to-asset ratio assessment
- Monthly payment burden relative to portfolio
- Recommendations for debt management

## 5. Actionable Recommendations
- Specific suggestions for rebalancing
- Risk mitigation strategies
- Growth opportunities

Keep insights concise but specific. Reference actual numbers from the portfolio. Focus on actionable advice."""

        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=2000,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        insights_text = message.content[0].text

        return {
            "insights": insights_text,
            "portfolio_summary": {
                "net_worth": round(portfolio_data["totals"]["net_worth"], 2),
                "stocks_value": round(portfolio_data["totals"]["stocks_value"], 2),
                "crypto_value": round(portfolio_data["totals"]["crypto_value"], 2),
                "real_estate_value": round(portfolio_data["totals"]["real_estate_value"], 2),
                "liabilities_total": round(portfolio_data["totals"]["liabilities_total"], 2),
                "holdings_count": len(portfolio_data["holdings"]),
                "categories": list(portfolio_data["categories_breakdown"].keys())
            },
            "generated_at": datetime.now().isoformat()
        }

    except anthropic.APIError as e:
        return {"error": f"Claude API error: {str(e)}", "insights": None}
    except Exception as e:
        return {"error": f"Error generating insights: {str(e)}", "insights": None}


@app.post("/api/ask")
async def ask_about_finances(request: Request, user: dict = Depends(require_auth)):
    """Answer user questions about their financial data using Claude."""
    import anthropic

    if not ANTHROPIC_API_KEY:
        return {"error": "Anthropic API key not configured", "answer": None}

    user_id = user["id"]
    body = await request.json()
    question = body.get("question", "").strip()

    if not question:
        return {"error": "No question provided", "answer": None}

    placeholder = "%s" if USE_POSTGRES else "?"
    is_active_check = "is_active = TRUE" if USE_POSTGRES else "is_active = 1"

    # Gather all portfolio data for context
    with get_db() as conn:
        holdings = conn.execute(f"""
            SELECT p.symbol, p.name, p.quantity, p.purchase_price,
                   p.custom_dividend_yield, p.tax_exempt,
                   c.name as category_name
            FROM portfolio p
            LEFT JOIN portfolio_categories c ON p.category_id = c.id
            WHERE p.user_id = {placeholder}
        """, (user_id,)).fetchall()

        real_estate = conn.execute(f"""
            SELECT name, property_type, purchase_price, current_value
            FROM real_estate WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

        liabilities = conn.execute(f"""
            SELECT name, liability_type, current_balance, interest_rate, monthly_payment
            FROM liabilities WHERE user_id = {placeholder}
        """, (user_id,)).fetchall()

        income_sources = conn.execute(f"""
            SELECT name, income_type, amount, frequency
            FROM income_sources WHERE user_id = {placeholder} AND {is_active_check}
        """, (user_id,)).fetchall()

    # Get cached quotes and market data for speed
    symbols = [h["symbol"] for h in holdings]
    cached_quotes = get_cached_quotes(symbols) if symbols else {}
    cached_market = get_cached_market_data(symbols) if symbols else {}
    cached_divs = get_cached_dividends(symbols, fetch_missing=False) if symbols else {}

    portfolio_summary = {
        "holdings": [],
        "real_estate": [],
        "liabilities": [],
        "income_sources": [],
        "totals": {"stocks_value": 0, "crypto_value": 0, "real_estate_value": 0, "liabilities_total": 0, "monthly_income": 0}
    }

    for h in holdings:
        sym = h["symbol"]
        quote = cached_quotes.get(sym, {})
        mkt = cached_market.get(sym, {})
        current_price = quote.get("price", 0) or 0
        market_value = current_price * h["quantity"]
        cost_basis = (h["purchase_price"] or 0) * h["quantity"]
        gain_loss = market_value - cost_basis
        gain_pct = (gain_loss / cost_basis * 100) if cost_basis > 0 else 0
        is_crypto = sym.endswith("-USD")

        div_yield = h["custom_dividend_yield"] or cached_divs.get(sym, {}).get("dividend_yield") or 0
        annual_dividend = market_value * (div_yield / 100) if div_yield else 0

        portfolio_summary["holdings"].append({
            "symbol": sym,
            "name": h["name"],
            "quantity": h["quantity"],
            "current_price": round(current_price, 2),
            "market_value": round(market_value, 2),
            "cost_basis": round(cost_basis, 2),
            "gain_loss": round(gain_loss, 2),
            "gain_pct": round(gain_pct, 2),
            "category": h["category_name"] or "Uncategorized",
            "sector": mkt.get("sector", ""),
            "industry": mkt.get("industry", ""),
            "dividend_yield_pct": round(div_yield, 2) if div_yield else 0,
            "annual_dividend": round(annual_dividend, 2),
            "tax_exempt": bool(h["tax_exempt"]),
            "is_crypto": is_crypto
        })

        if is_crypto:
            portfolio_summary["totals"]["crypto_value"] += market_value
        else:
            portfolio_summary["totals"]["stocks_value"] += market_value

    for re_item in real_estate:
        portfolio_summary["real_estate"].append({
            "name": re_item["name"], "type": re_item["property_type"],
            "purchase_price": re_item["purchase_price"], "current_value": re_item["current_value"]
        })
        portfolio_summary["totals"]["real_estate_value"] += re_item["current_value"] or 0

    for li in liabilities:
        portfolio_summary["liabilities"].append({
            "name": li["name"], "type": li["liability_type"],
            "balance": li["current_balance"], "interest_rate": li["interest_rate"],
            "monthly_payment": li["monthly_payment"]
        })
        portfolio_summary["totals"]["liabilities_total"] += li["current_balance"] or 0

    freq_multipliers = {"weekly": 4.33, "bi_weekly": 2.17, "monthly": 1, "quarterly": 0.33, "annually": 0.083}
    for inc in income_sources:
        multiplier = freq_multipliers.get(inc["frequency"], 1)
        monthly = inc["amount"] * multiplier
        portfolio_summary["income_sources"].append({
            "name": inc["name"], "type": inc["income_type"], "monthly_amount": round(monthly, 2)
        })
        portfolio_summary["totals"]["monthly_income"] += monthly

    total_assets = (portfolio_summary["totals"]["stocks_value"] +
                   portfolio_summary["totals"]["crypto_value"] +
                   portfolio_summary["totals"]["real_estate_value"])
    portfolio_summary["totals"]["net_worth"] = round(total_assets - portfolio_summary["totals"]["liabilities_total"], 2)

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

        prompt = f"""You are a financial assistant for wealthOS, a wealth management platform.
The user is asking about their personal portfolio. Answer using ONLY the data provided below.

PORTFOLIO DATA:
{json.dumps(portfolio_summary, indent=2)}

USER QUESTION: {question}

Rules:
- Answer concisely and directly. Use short paragraphs.
- Reference specific numbers, symbols, and names from the data.
- Format currency as $X,XXX.XX. Percentages with 1 decimal place.
- If the data doesn't have enough info to answer, say so clearly.
- For Israeli stocks (symbols ending in .TA), treat them as Tel Aviv Stock Exchange holdings.
- Crypto holdings have symbols ending in -USD.
- Use markdown for formatting (bold, lists, etc.) when helpful.
- This is not financial advice — if asked for recommendations, mention this.
- Do NOT make up data that isn't in the portfolio.

Answer:"""

        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1000,
            messages=[{"role": "user", "content": prompt}]
        )

        return {"answer": message.content[0].text, "question": question}

    except Exception as e:
        print(f"AI Ask error: {e}")
        return {"error": f"Failed to generate answer: {str(e)}", "answer": None}


# ============== ANALYSIS HISTORY (Page State) ==============

def cleanup_expired_analyses():
    """Remove analyses older than 2 weeks."""
    with get_db() as conn:
        if USE_POSTGRES:
            conn.execute("""
                DELETE FROM analysis_history
                WHERE expires_at < NOW()
            """)
        else:
            conn.execute("""
                DELETE FROM analysis_history
                WHERE expires_at < datetime('now')
            """)
        conn.commit()


@app.get("/api/analysis/{page_name}")
async def get_analysis_history(page_name: str, analysis_type: str = None, limit: int = 20, user_id: int = DEFAULT_USER_ID):
    """Get analysis history for a specific page."""
    # Clean up expired analyses
    cleanup_expired_analyses()

    with get_db() as conn:
        if analysis_type:
            rows = conn.execute("""
                SELECT id, page_name, analysis_type, title, content, metadata, created_at
                FROM analysis_history
                WHERE user_id = ? AND page_name = ? AND analysis_type = ?
                ORDER BY created_at DESC
                LIMIT ?
            """, (user_id, page_name, analysis_type, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT id, page_name, analysis_type, title, content, metadata, created_at
                FROM analysis_history
                WHERE user_id = ? AND page_name = ?
                ORDER BY created_at DESC
                LIMIT ?
            """, (user_id, page_name, limit)).fetchall()

    analyses = []
    for row in rows:
        metadata = None
        if row["metadata"]:
            try:
                metadata = json.loads(row["metadata"])
            except:
                pass

        analyses.append({
            "id": row["id"],
            "page_name": row["page_name"],
            "analysis_type": row["analysis_type"],
            "title": row["title"],
            "content": row["content"],
            "metadata": metadata,
            "created_at": row["created_at"]
        })

    return {"analyses": analyses}


@app.get("/api/analysis/{page_name}/latest")
async def get_latest_analysis(page_name: str, analysis_type: str, user_id: int = DEFAULT_USER_ID):
    """Get the most recent analysis of a specific type for a page."""
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT id, page_name, analysis_type, title, content, metadata, created_at
                FROM analysis_history
                WHERE user_id = %s AND page_name = %s AND analysis_type = %s
                  AND (expires_at IS NULL OR expires_at > NOW())
                ORDER BY created_at DESC
                LIMIT 1
            """, (user_id, page_name, analysis_type)).fetchone()
        else:
            row = conn.execute("""
                SELECT id, page_name, analysis_type, title, content, metadata, created_at
                FROM analysis_history
                WHERE user_id = ? AND page_name = ? AND analysis_type = ?
                  AND (expires_at IS NULL OR expires_at > datetime('now'))
                ORDER BY created_at DESC
                LIMIT 1
            """, (user_id, page_name, analysis_type)).fetchone()

    if not row:
        return {"analysis": None}

    metadata = None
    if row["metadata"]:
        try:
            metadata = json.loads(row["metadata"])
        except:
            pass

    return {
        "analysis": {
            "id": row["id"],
            "page_name": row["page_name"],
            "analysis_type": row["analysis_type"],
            "title": row["title"],
            "content": row["content"],
            "metadata": metadata,
            "created_at": row["created_at"]
        }
    }


@app.post("/api/analysis/{page_name}")
async def save_analysis(page_name: str, request: Request, user_id: int = DEFAULT_USER_ID):
    """Save a new analysis result."""
    body = await request.json()

    analysis_type = body.get("analysis_type", "general")
    title = body.get("title", "")
    content = body.get("content", "")
    metadata = body.get("metadata")

    if not content:
        return {"error": "Content is required"}

    # Set expiry to 2 weeks from now
    with get_db() as conn:
        if USE_POSTGRES:
            cursor = conn.execute("""
                INSERT INTO analysis_history (user_id, page_name, analysis_type, title, content, metadata, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, NOW() + INTERVAL '14 days')
                RETURNING id
            """, (user_id, page_name, analysis_type, title, content, json.dumps(metadata) if metadata else None))
            analysis_id = cursor.fetchone()['id']
        else:
            cursor = conn.execute("""
                INSERT INTO analysis_history (user_id, page_name, analysis_type, title, content, metadata, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, datetime('now', '+14 days'))
            """, (user_id, page_name, analysis_type, title, content, json.dumps(metadata) if metadata else None))
            analysis_id = cursor.lastrowid
        conn.commit()

    return {
        "id": analysis_id,
        "message": "Analysis saved successfully"
    }


@app.delete("/api/analysis/{analysis_id}")
async def delete_analysis(analysis_id: int, user_id: int = DEFAULT_USER_ID):
    """Delete a specific analysis."""
    with get_db() as conn:
        conn.execute("""
            DELETE FROM analysis_history
            WHERE id = ? AND user_id = ?
        """, (analysis_id, user_id))
        conn.commit()

    return {"message": "Analysis deleted"}


# ============== JOURNAL ==============

JOURNAL_ENTRY_TYPES = [
    {"id": "buy", "name": "Buy", "icon": "📈", "color": "#4ADE80"},
    {"id": "sell", "name": "Sell", "icon": "📉", "color": "#FB7185"},
    {"id": "rebalance", "name": "Rebalance", "icon": "⚖️", "color": "#60A5FA"},
    {"id": "goal", "name": "Goal", "icon": "🎯", "color": "#A78BFA"},
    {"id": "note", "name": "Note", "icon": "📝", "color": "#94A3B8"},
]


@app.get("/journal", response_class=HTMLResponse)
async def journal_page(request: Request, user: dict = Depends(require_auth)):
    """Render the journal page."""
    return templates.TemplateResponse("journal.html", {"request": request, "user": user})


@app.get("/api/journal")
async def get_journal_entries(user_id: int = DEFAULT_USER_ID, limit: int = 100):
    """Get all journal entries for a user."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, entry_type, title, content, related_symbol,
                   decision_reasoning, expected_outcome, actual_outcome,
                   outcome_updated_at, created_at
            FROM journal_entries
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, limit)).fetchall()

    entries = [dict(row) for row in rows]

    # Group by month for timeline display
    from collections import defaultdict
    by_month = defaultdict(list)
    for entry in entries:
        created_at = entry["created_at"]
        if created_at:
            date = datetime.fromisoformat(created_at.replace("Z", "+00:00")) if "T" in created_at else datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
            month_key = date.strftime("%Y-%m")
            entry["formatted_date"] = date.strftime("%b %d, %Y")
            by_month[month_key].append(entry)

    return {
        "entries": entries,
        "by_month": dict(by_month),
        "entry_types": JOURNAL_ENTRY_TYPES,
        "total_count": len(entries)
    }


@app.post("/api/journal")
async def create_journal_entry(request: Request):
    """Create a new journal entry."""
    body = await request.json()
    user_id = body.get("user_id", DEFAULT_USER_ID)
    entry_type = body.get("entry_type", "note")
    title = body.get("title", "").strip()
    content = body.get("content", "").strip()
    related_symbol = body.get("related_symbol", "").strip().upper() or None
    decision_reasoning = body.get("decision_reasoning", "").strip() or None
    expected_outcome = body.get("expected_outcome", "").strip() or None

    if not title:
        return {"success": False, "error": "Title is required"}

    if entry_type not in [t["id"] for t in JOURNAL_ENTRY_TYPES]:
        return {"success": False, "error": "Invalid entry type"}

    try:
        with get_db() as conn:
            cursor = conn.execute("""
                INSERT INTO journal_entries
                (user_id, entry_type, title, content, related_symbol, decision_reasoning, expected_outcome)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (user_id, entry_type, title, content, related_symbol, decision_reasoning, expected_outcome))
            entry_id = cursor.lastrowid
            conn.commit()

        return {"success": True, "id": entry_id, "message": "Journal entry created"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/journal/{entry_id}")
async def update_journal_entry(entry_id: int, request: Request):
    """Update a journal entry (especially for updating outcomes)."""
    body = await request.json()

    updates = []
    params = []

    fields = ["title", "content", "related_symbol", "decision_reasoning",
              "expected_outcome", "actual_outcome", "entry_type"]

    for field in fields:
        if field in body:
            updates.append(f"{field} = ?")
            value = body[field]
            if value and isinstance(value, str):
                value = value.strip()
            params.append(value if value else None)

    # If updating actual_outcome, also update the timestamp
    if "actual_outcome" in body:
        updates.append("outcome_updated_at = CURRENT_TIMESTAMP")

    if not updates:
        return {"success": False, "error": "No updates provided"}

    params.append(entry_id)

    try:
        with get_db() as conn:
            conn.execute(f"UPDATE journal_entries SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/journal/{entry_id}")
async def delete_journal_entry(entry_id: int):
    """Delete a journal entry."""
    try:
        with get_db() as conn:
            conn.execute("DELETE FROM journal_entries WHERE id = ?", (entry_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== REPORT SHARING ==============

def _share_url(token: str) -> str:
    """Build the absolute share URL for a given token."""
    base = (BASE_URL or "").rstrip("/")
    return f"{base}/share/report/{token}" if base else f"/share/report/{token}"


def _fetch_journal_entry_for_user(entry_id: int, user_id: int) -> Optional[dict]:
    """Load a journal entry that belongs to user_id, or None."""
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        row = conn.execute(f"""
            SELECT id, user_id, entry_type, title, content, related_symbol,
                   decision_reasoning, expected_outcome, actual_outcome,
                   outcome_updated_at, created_at
            FROM journal_entries
            WHERE id = {placeholder} AND user_id = {placeholder}
        """, (entry_id, user_id)).fetchone()
    return dict(row) if row else None


@app.post("/api/journal/{entry_id}/share")
async def create_report_share(entry_id: int, user: dict = Depends(require_auth)):
    """Create (or reuse) a public share link for a journal entry the user owns."""
    entry = _fetch_journal_entry_for_user(entry_id, user["id"])
    if not entry:
        raise HTTPException(status_code=404, detail="Journal entry not found")

    placeholder = "%s" if USE_POSTGRES else "?"
    try:
        with get_db() as conn:
            existing = conn.execute(f"""
                SELECT share_token FROM report_shares
                WHERE journal_entry_id = {placeholder}
                  AND user_id = {placeholder}
                  AND revoked_at IS NULL
                ORDER BY id DESC LIMIT 1
            """, (entry_id, user["id"])).fetchone()

            if existing:
                token = existing["share_token"]
            else:
                token = generate_token()
                conn.execute(f"""
                    INSERT INTO report_shares (share_token, journal_entry_id, user_id)
                    VALUES ({placeholder}, {placeholder}, {placeholder})
                """, (token, entry_id, user["id"]))
                conn.commit()

        return {
            "success": True,
            "share_token": token,
            "share_url": _share_url(token),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/journal/{entry_id}/share")
async def get_report_share(entry_id: int, user: dict = Depends(require_auth)):
    """Return the active share link for a journal entry, if any."""
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        row = conn.execute(f"""
            SELECT share_token, view_count, created_at
            FROM report_shares
            WHERE journal_entry_id = {placeholder}
              AND user_id = {placeholder}
              AND revoked_at IS NULL
            ORDER BY id DESC LIMIT 1
        """, (entry_id, user["id"])).fetchone()

    if not row:
        return {"success": True, "shared": False}

    return {
        "success": True,
        "shared": True,
        "share_token": row["share_token"],
        "share_url": _share_url(row["share_token"]),
        "view_count": row["view_count"],
        "created_at": row["created_at"],
    }


@app.delete("/api/journal/{entry_id}/share")
async def revoke_report_share(entry_id: int, user: dict = Depends(require_auth)):
    """Revoke any active share link for a journal entry."""
    placeholder = "%s" if USE_POSTGRES else "?"
    try:
        with get_db() as conn:
            conn.execute(f"""
                UPDATE report_shares
                SET revoked_at = CURRENT_TIMESTAMP
                WHERE journal_entry_id = {placeholder}
                  AND user_id = {placeholder}
                  AND revoked_at IS NULL
            """, (entry_id, user["id"]))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/share/report/{share_token}", response_class=HTMLResponse)
async def view_shared_report(request: Request, share_token: str):
    """Public, no-auth view of a shared journal entry."""
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        row = conn.execute(f"""
            SELECT rs.id AS share_id, rs.share_token, rs.view_count, rs.created_at AS shared_at,
                   je.id AS entry_id, je.entry_type, je.title, je.content, je.related_symbol,
                   je.decision_reasoning, je.expected_outcome, je.actual_outcome,
                   je.outcome_updated_at, je.created_at AS entry_created_at,
                   u.display_name, u.username, u.email
            FROM report_shares rs
            JOIN journal_entries je ON je.id = rs.journal_entry_id
            JOIN users u ON u.id = rs.user_id
            WHERE rs.share_token = {placeholder}
              AND rs.revoked_at IS NULL
        """, (share_token,)).fetchone()

        if not row:
            return templates.TemplateResponse(
                "share-report.html",
                {"request": request, "not_found": True},
                status_code=404,
            )

        conn.execute(f"""
            UPDATE report_shares
            SET view_count = view_count + 1
            WHERE id = {placeholder}
        """, (row["share_id"],))
        conn.commit()

    record = dict(row)
    type_info = next(
        (t for t in JOURNAL_ENTRY_TYPES if t["id"] == record["entry_type"]),
        {"id": record["entry_type"], "name": (record["entry_type"] or "Note").title(),
         "icon": "📝", "color": "#94A3B8"},
    )

    author = (
        record.get("display_name")
        or record.get("username")
        or (record.get("email") or "").split("@")[0]
        or "Anonymous"
    )

    created = record.get("entry_created_at")
    if isinstance(created, str):
        try:
            created_dt = datetime.fromisoformat(created.replace("Z", "+00:00")) if "T" in created \
                else datetime.strptime(created, "%Y-%m-%d %H:%M:%S")
            formatted_date = created_dt.strftime("%b %d, %Y")
        except Exception:
            formatted_date = created
    elif isinstance(created, datetime):
        formatted_date = created.strftime("%b %d, %Y")
    else:
        formatted_date = ""

    return templates.TemplateResponse("share-report.html", {
        "request": request,
        "not_found": False,
        "entry": record,
        "type_info": type_info,
        "author": author,
        "formatted_date": formatted_date,
    })


# ============== EMPLOYEE EQUITY ==============

@app.get("/employee-equity", response_class=HTMLResponse)
async def employee_equity_page(request: Request, user: dict = Depends(require_auth)):
    """Render the employee equity page."""
    return templates.TemplateResponse("employee-equity.html", {"request": request, "user": user})


def get_employee_equity_owner_id(user: dict) -> int:
    """Restrict the legacy riskified employee-equity dataset to Matan only."""
    if user.get("email") == EMPLOYEE_EQUITY_OWNER_EMAIL:
        return DEFAULT_USER_ID
    return user["id"]


def is_restricted_employee_equity_row(company_symbol: str = None, company_name: str = None) -> bool:
    """Detect legacy Riskified employee-equity records that should stay private."""
    symbol = (company_symbol or "").strip().upper()
    name = (company_name or "").strip().lower()
    return symbol == "RSKD" or "riskified" in name


@app.get("/api/rsu")
async def get_rsu_grants(user: dict = Depends(require_auth)):
    """Get all RSU grants with calculated vesting information."""
    user_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, company_symbol, company_name, grant_date, total_shares, vested_shares,
                   cliff_months, vesting_months, vesting_frequency, grant_price, tax_treatment, notes, created_at
            FROM rsu_grants
            WHERE user_id = {placeholder}
            ORDER BY grant_date DESC
        """, (user_id,)).fetchall()

    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        rows = [row for row in rows if not is_restricted_employee_equity_row(row["company_symbol"], row["company_name"])]

    # Get current prices for all unique symbols
    symbols = list(set(row["company_symbol"] for row in rows if row["company_symbol"]))
    quotes = get_cached_quotes(symbols) if symbols else {}

    grants = []
    total_value = 0
    total_vested_value = 0
    total_unvested_value = 0
    total_tax_liability = 0

    for row in rows:
        grant = dict(row)

        # Calculate vesting
        vesting = calculate_vesting(
            grant["grant_date"],
            grant["total_shares"],
            grant["cliff_months"] or 12,
            grant["vesting_months"] or 48,
            grant["vesting_frequency"] or 'monthly'
        )
        grant.update(vesting)

        # Get current price
        symbol = grant["company_symbol"]
        quote = quotes.get(symbol, {})
        current_price = quote.get("price")

        if current_price:
            grant["current_price"] = current_price
            grant["current_value"] = round(grant["total_shares"] * current_price, 2)
            grant["vested_value"] = round(vesting["vested_shares"] * current_price, 2)
            grant["unvested_value"] = round(vesting["unvested_shares"] * current_price, 2)

            # Calculate gain (current value - cost basis if available)
            if grant["grant_price"]:
                grant["total_gain"] = round((current_price - grant["grant_price"]) * vesting["vested_shares"], 2)
                tax_impact = calculate_tax_impact(max(0, grant["total_gain"]), grant["tax_treatment"] or '102_capital')
                grant["estimated_tax"] = tax_impact["estimated_tax"]
                grant["net_after_tax"] = tax_impact["net_after_tax"]
                total_tax_liability += tax_impact["estimated_tax"]
            else:
                grant["total_gain"] = None
                grant["estimated_tax"] = 0
                grant["net_after_tax"] = grant["vested_value"]

            total_value += grant["current_value"]
            total_vested_value += grant["vested_value"]
            total_unvested_value += grant["unvested_value"]
        else:
            grant["current_price"] = None
            grant["current_value"] = 0
            grant["vested_value"] = 0
            grant["unvested_value"] = 0
            grant["total_gain"] = None
            grant["estimated_tax"] = 0
            grant["net_after_tax"] = 0

        grants.append(grant)

    return {
        "grants": grants,
        "summary": {
            "total_value": round(total_value, 2),
            "vested_value": round(total_vested_value, 2),
            "unvested_value": round(total_unvested_value, 2),
            "estimated_tax": round(total_tax_liability, 2),
            "grant_count": len(grants)
        },
        "tax_treatments": TAX_TREATMENTS,
        "vesting_frequencies": VESTING_FREQUENCIES
    }


@app.post("/api/rsu")
async def create_rsu_grant(request: Request, user: dict = Depends(require_auth)):
    """Create a new RSU grant."""
    body = await request.json()
    user_id = get_employee_equity_owner_id(user)
    company_symbol = body.get("company_symbol", "").strip().upper()
    company_name = body.get("company_name", "").strip()
    grant_date = body.get("grant_date", "")
    total_shares = body.get("total_shares")
    cliff_months = body.get("cliff_months", 12)
    vesting_months = body.get("vesting_months", 48)
    vesting_frequency = body.get("vesting_frequency", "monthly")
    grant_price = body.get("grant_price")
    tax_treatment = body.get("tax_treatment", "102_capital")
    notes = body.get("notes", "")

    if not company_symbol or not grant_date or not total_shares:
        return {"success": False, "error": "Company symbol, grant date, and total shares are required"}
    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL and is_restricted_employee_equity_row(company_symbol, company_name):
        return {"success": False, "error": "Not authorized to modify this employee equity data"}

    try:
        placeholder = "%s" if USE_POSTGRES else "?"
        with get_db() as conn:
            if USE_POSTGRES:
                cursor = conn.execute(f"""
                    INSERT INTO rsu_grants
                    (user_id, company_symbol, company_name, grant_date, total_shares, cliff_months,
                     vesting_months, vesting_frequency, grant_price, tax_treatment, notes)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                            {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                    RETURNING id
                """, (user_id, company_symbol, company_name, grant_date, int(total_shares),
                      int(cliff_months), int(vesting_months), vesting_frequency,
                      float(grant_price) if grant_price else None, tax_treatment, notes))
                grant_id = cursor.fetchone()["id"]
            else:
                cursor = conn.execute(f"""
                    INSERT INTO rsu_grants
                    (user_id, company_symbol, company_name, grant_date, total_shares, cliff_months,
                     vesting_months, vesting_frequency, grant_price, tax_treatment, notes)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                            {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (user_id, company_symbol, company_name, grant_date, int(total_shares),
                      int(cliff_months), int(vesting_months), vesting_frequency,
                      float(grant_price) if grant_price else None, tax_treatment, notes))
                grant_id = cursor.lastrowid
            conn.commit()

        return {"success": True, "id": grant_id, "message": f"RSU grant for {company_symbol} created"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/rsu/{grant_id}")
async def update_rsu_grant(grant_id: int, request: Request, user: dict = Depends(require_auth)):
    """Update an RSU grant."""
    body = await request.json()
    owner_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"

    updates = []
    params = []

    fields = ["company_symbol", "company_name", "grant_date", "total_shares", "vested_shares",
              "cliff_months", "vesting_months", "vesting_frequency", "grant_price", "tax_treatment", "notes"]

    for field in fields:
        if field in body:
            updates.append(f"{field} = {placeholder}")
            value = body[field]
            if field == "company_symbol" and value:
                value = value.strip().upper()
            elif field in ["total_shares", "vested_shares", "cliff_months", "vesting_months"]:
                value = int(value) if value else None
            elif field == "grant_price":
                value = float(value) if value else None
            params.append(value)

    if not updates:
        return {"success": False, "error": "No updates provided"}

    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        if is_restricted_employee_equity_row(body.get("company_symbol"), body.get("company_name")):
            return {"success": False, "error": "Not authorized to modify this employee equity data"}
        with get_db() as conn:
            row = conn.execute(
                f"SELECT company_symbol, company_name FROM rsu_grants WHERE id = {placeholder} AND user_id = {placeholder}",
                (grant_id, owner_id)
            ).fetchone()
        if row and is_restricted_employee_equity_row(row["company_symbol"], row["company_name"]):
            return {"success": False, "error": "Not authorized to modify this employee equity data"}

    params.extend([grant_id, owner_id])

    try:
        with get_db() as conn:
            conn.execute(
                f"UPDATE rsu_grants SET {', '.join(updates)} WHERE id = {placeholder} AND user_id = {placeholder}",
                tuple(params)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/rsu/{grant_id}")
async def delete_rsu_grant(grant_id: int, user: dict = Depends(require_auth)):
    """Delete an RSU grant."""
    owner_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"
    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        with get_db() as conn:
            row = conn.execute(
                f"SELECT company_symbol, company_name FROM rsu_grants WHERE id = {placeholder} AND user_id = {placeholder}",
                (grant_id, owner_id)
            ).fetchone()
        if row and is_restricted_employee_equity_row(row["company_symbol"], row["company_name"]):
            return {"success": False, "error": "Not authorized to delete this employee equity data"}
    try:
        with get_db() as conn:
            conn.execute(
                f"DELETE FROM rsu_grants WHERE id = {placeholder} AND user_id = {placeholder}",
                (grant_id, owner_id)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== STOCK OPTIONS ==============

@app.get("/api/options")
async def get_stock_options(user: dict = Depends(require_auth)):
    """Get all stock options with calculated vesting and gain information."""
    user_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"
    with get_db() as conn:
        rows = conn.execute(f"""
            SELECT id, company_symbol, company_name, grant_date, total_options, exercised_options,
                   strike_price, expiration_date, cliff_months, vesting_months, vesting_frequency,
                   tax_treatment, notes, created_at
            FROM stock_options
            WHERE user_id = {placeholder}
            ORDER BY grant_date DESC
        """, (user_id,)).fetchall()

    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        rows = [row for row in rows if not is_restricted_employee_equity_row(row["company_symbol"], row["company_name"])]

    # Get current prices for all unique symbols
    symbols = list(set(row["company_symbol"] for row in rows if row["company_symbol"]))
    quotes = get_cached_quotes(symbols) if symbols else {}

    options = []
    total_intrinsic_value = 0
    total_exercisable_value = 0
    total_tax_liability = 0

    for row in rows:
        option = dict(row)

        # Calculate vesting (for options, vested = exercisable)
        vesting = calculate_vesting(
            option["grant_date"],
            option["total_options"],
            option["cliff_months"] or 12,
            option["vesting_months"] or 48,
            option["vesting_frequency"] or 'monthly'
        )
        option["vested_options"] = vesting["vested_shares"]
        option["unvested_options"] = vesting["unvested_shares"]
        option["vesting_percent"] = vesting["vesting_percent"]
        option["next_vest_date"] = vesting["next_vest_date"]
        option["next_vest_amount"] = vesting["next_vest_amount"]
        option["fully_vested_date"] = vesting["fully_vested_date"]
        option["cliff_passed"] = vesting["cliff_passed"]

        # Calculate exercisable (vested - already exercised)
        exercisable = max(0, option["vested_options"] - (option["exercised_options"] or 0))
        option["exercisable_options"] = exercisable

        # Get current price and calculate intrinsic value
        symbol = option["company_symbol"]
        quote = quotes.get(symbol, {})
        current_price = quote.get("price")

        if current_price and option["strike_price"]:
            option["current_price"] = current_price
            in_the_money = current_price > option["strike_price"]
            option["in_the_money"] = in_the_money

            if in_the_money:
                spread = current_price - option["strike_price"]
                option["spread"] = round(spread, 2)
                option["intrinsic_value"] = round(spread * option["total_options"], 2)
                option["exercisable_value"] = round(spread * exercisable, 2)

                # Tax calculation on exercisable gain
                tax_impact = calculate_tax_impact(option["exercisable_value"], option["tax_treatment"] or '102_capital')
                option["estimated_tax"] = tax_impact["estimated_tax"]
                option["net_after_tax"] = tax_impact["net_after_tax"]

                total_intrinsic_value += option["intrinsic_value"]
                total_exercisable_value += option["exercisable_value"]
                total_tax_liability += tax_impact["estimated_tax"]
            else:
                option["spread"] = round(current_price - option["strike_price"], 2)
                option["intrinsic_value"] = 0
                option["exercisable_value"] = 0
                option["estimated_tax"] = 0
                option["net_after_tax"] = 0
        else:
            option["current_price"] = None
            option["in_the_money"] = None
            option["spread"] = None
            option["intrinsic_value"] = 0
            option["exercisable_value"] = 0
            option["estimated_tax"] = 0
            option["net_after_tax"] = 0

        # Check expiration
        if option["expiration_date"]:
            try:
                exp_date = datetime.strptime(option["expiration_date"], '%Y-%m-%d')
                option["expired"] = exp_date < datetime.now()
                option["days_to_expiration"] = (exp_date - datetime.now()).days
            except (ValueError, TypeError):
                option["expired"] = False
                option["days_to_expiration"] = None
        else:
            option["expired"] = False
            option["days_to_expiration"] = None

        options.append(option)

    return {
        "options": options,
        "summary": {
            "total_intrinsic_value": round(total_intrinsic_value, 2),
            "exercisable_value": round(total_exercisable_value, 2),
            "estimated_tax": round(total_tax_liability, 2),
            "option_count": len(options)
        },
        "tax_treatments": TAX_TREATMENTS,
        "vesting_frequencies": VESTING_FREQUENCIES
    }


@app.post("/api/options")
async def create_stock_option(request: Request, user: dict = Depends(require_auth)):
    """Create a new stock option grant."""
    body = await request.json()
    user_id = get_employee_equity_owner_id(user)
    company_symbol = body.get("company_symbol", "").strip().upper()
    company_name = body.get("company_name", "").strip()
    grant_date = body.get("grant_date", "")
    total_options = body.get("total_options")
    strike_price = body.get("strike_price")
    expiration_date = body.get("expiration_date", "")
    cliff_months = body.get("cliff_months", 12)
    vesting_months = body.get("vesting_months", 48)
    vesting_frequency = body.get("vesting_frequency", "monthly")
    tax_treatment = body.get("tax_treatment", "102_capital")
    notes = body.get("notes", "")

    if not company_symbol or not grant_date or not total_options or not strike_price:
        return {"success": False, "error": "Company symbol, grant date, total options, and strike price are required"}
    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL and is_restricted_employee_equity_row(company_symbol, company_name):
        return {"success": False, "error": "Not authorized to modify this employee equity data"}

    try:
        placeholder = "%s" if USE_POSTGRES else "?"
        with get_db() as conn:
            if USE_POSTGRES:
                cursor = conn.execute(f"""
                    INSERT INTO stock_options
                    (user_id, company_symbol, company_name, grant_date, total_options, strike_price,
                     expiration_date, cliff_months, vesting_months, vesting_frequency, tax_treatment, notes)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                            {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                    RETURNING id
                """, (user_id, company_symbol, company_name, grant_date, int(total_options),
                      float(strike_price), expiration_date or None, int(cliff_months), int(vesting_months),
                      vesting_frequency, tax_treatment, notes))
                option_id = cursor.fetchone()["id"]
            else:
                cursor = conn.execute(f"""
                    INSERT INTO stock_options
                    (user_id, company_symbol, company_name, grant_date, total_options, strike_price,
                     expiration_date, cliff_months, vesting_months, vesting_frequency, tax_treatment, notes)
                    VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder},
                            {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
                """, (user_id, company_symbol, company_name, grant_date, int(total_options),
                      float(strike_price), expiration_date or None, int(cliff_months), int(vesting_months),
                      vesting_frequency, tax_treatment, notes))
                option_id = cursor.lastrowid
            conn.commit()

        return {"success": True, "id": option_id, "message": f"Stock option for {company_symbol} created"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.put("/api/options/{option_id}")
async def update_stock_option(option_id: int, request: Request, user: dict = Depends(require_auth)):
    """Update a stock option grant."""
    body = await request.json()
    owner_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"

    updates = []
    params = []

    fields = ["company_symbol", "company_name", "grant_date", "total_options", "exercised_options",
              "strike_price", "expiration_date", "cliff_months", "vesting_months", "vesting_frequency",
              "tax_treatment", "notes"]

    for field in fields:
        if field in body:
            updates.append(f"{field} = {placeholder}")
            value = body[field]
            if field == "company_symbol" and value:
                value = value.strip().upper()
            elif field in ["total_options", "exercised_options", "cliff_months", "vesting_months"]:
                value = int(value) if value else None
            elif field == "strike_price":
                value = float(value) if value else None
            params.append(value)

    if not updates:
        return {"success": False, "error": "No updates provided"}

    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        if is_restricted_employee_equity_row(body.get("company_symbol"), body.get("company_name")):
            return {"success": False, "error": "Not authorized to modify this employee equity data"}
        with get_db() as conn:
            row = conn.execute(
                f"SELECT company_symbol, company_name FROM stock_options WHERE id = {placeholder} AND user_id = {placeholder}",
                (option_id, owner_id)
            ).fetchone()
        if row and is_restricted_employee_equity_row(row["company_symbol"], row["company_name"]):
            return {"success": False, "error": "Not authorized to modify this employee equity data"}

    params.extend([option_id, owner_id])

    try:
        with get_db() as conn:
            conn.execute(
                f"UPDATE stock_options SET {', '.join(updates)} WHERE id = {placeholder} AND user_id = {placeholder}",
                tuple(params)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/options/{option_id}")
async def delete_stock_option(option_id: int, user: dict = Depends(require_auth)):
    """Delete a stock option grant."""
    owner_id = get_employee_equity_owner_id(user)
    placeholder = "%s" if USE_POSTGRES else "?"
    if user.get("email") != EMPLOYEE_EQUITY_OWNER_EMAIL:
        with get_db() as conn:
            row = conn.execute(
                f"SELECT company_symbol, company_name FROM stock_options WHERE id = {placeholder} AND user_id = {placeholder}",
                (option_id, owner_id)
            ).fetchone()
        if row and is_restricted_employee_equity_row(row["company_symbol"], row["company_name"]):
            return {"success": False, "error": "Not authorized to delete this employee equity data"}
    try:
        with get_db() as conn:
            conn.execute(
                f"DELETE FROM stock_options WHERE id = {placeholder} AND user_id = {placeholder}",
                (option_id, owner_id)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== EXCEL PORTFOLIO UPLOAD ==============

@app.post("/api/portfolio/upload")
async def upload_portfolio_excel(file: UploadFile = File(...), user_id: int = DEFAULT_USER_ID):
    """Upload an Excel file to import portfolio holdings."""
    import io

    if not file.filename.endswith(('.xlsx', '.xls')):
        return {"success": False, "error": "Please upload an Excel file (.xlsx or .xls)"}

    try:
        from openpyxl import load_workbook

        # Read file content
        content = await file.read()
        wb = load_workbook(io.BytesIO(content), read_only=True)
        ws = wb.active

        # Get headers from first row
        headers = [cell.value.lower().strip() if cell.value else '' for cell in next(ws.iter_rows(min_row=1, max_row=1))]

        # Find column indices
        symbol_col = None
        shares_col = None
        cost_col = None

        for i, header in enumerate(headers):
            if header in ['symbol', 'ticker', 'stock']:
                symbol_col = i
            elif header in ['shares', 'quantity', 'qty', 'units']:
                shares_col = i
            elif header in ['cost', 'cost basis', 'cost_basis', 'purchase price', 'price']:
                cost_col = i

        if symbol_col is None or shares_col is None:
            return {"success": False, "error": "Excel must have 'Symbol' and 'Shares' columns"}

        # Create upload record
        with get_db() as conn:
            cursor = conn.execute("""
                INSERT INTO portfolio_uploads (user_id, filename, status)
                VALUES (?, ?, 'processing')
            """, (user_id, file.filename))
            upload_id = cursor.lastrowid
            conn.commit()

        # Process rows
        rows_imported = 0
        rows_failed = 0
        errors = []

        with get_db() as conn:
            for row in ws.iter_rows(min_row=2, values_only=True):
                try:
                    symbol = str(row[symbol_col]).strip().upper() if row[symbol_col] else None
                    shares = float(row[shares_col]) if row[shares_col] else None
                    cost = float(row[cost_col]) if cost_col is not None and row[cost_col] else None

                    if not symbol or not shares:
                        rows_failed += 1
                        continue

                    # Check if symbol already exists in portfolio
                    existing = conn.execute("""
                        SELECT id, quantity FROM portfolio WHERE user_id = ? AND symbol = ?
                    """, (user_id, symbol)).fetchone()

                    if existing:
                        # Update existing holding
                        new_qty = existing["quantity"] + shares
                        conn.execute("""
                            UPDATE portfolio SET quantity = ? WHERE id = ?
                        """, (new_qty, existing["id"]))
                    else:
                        # Insert new holding
                        conn.execute("""
                            INSERT INTO portfolio (user_id, symbol, name, quantity, purchase_price)
                            VALUES (?, ?, ?, ?, ?)
                        """, (user_id, symbol, symbol, shares, cost))

                    rows_imported += 1
                except Exception as e:
                    rows_failed += 1
                    errors.append(f"Row error: {str(e)}")

            # Update upload record
            status = 'completed' if rows_imported > 0 else 'failed'
            error_message = '; '.join(errors[:5]) if errors else None  # Keep first 5 errors
            conn.execute("""
                UPDATE portfolio_uploads
                SET rows_imported = ?, rows_failed = ?, status = ?, error_message = ?
                WHERE id = ?
            """, (rows_imported, rows_failed, status, error_message, upload_id))
            conn.commit()

        return {
            "success": True,
            "upload_id": upload_id,
            "rows_imported": rows_imported,
            "rows_failed": rows_failed,
            "message": f"Imported {rows_imported} holdings" + (f", {rows_failed} failed" if rows_failed else "")
        }

    except Exception as e:
        return {"success": False, "error": f"Failed to process Excel file: {str(e)}"}


@app.get("/api/portfolio/uploads")
async def get_portfolio_uploads(user_id: int = DEFAULT_USER_ID, limit: int = 10):
    """Get recent portfolio upload history."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, filename, rows_imported, rows_failed, status, error_message, uploaded_at
            FROM portfolio_uploads
            WHERE user_id = ?
            ORDER BY uploaded_at DESC
            LIMIT ?
        """, (user_id, limit)).fetchall()

    return {"uploads": [dict(row) for row in rows]}


# =============================================================================
# EXTENDED HOURS (PRE/POST MARKET) PROXY ENDPOINTS
# =============================================================================

@app.get("/api/opportunity/{symbol}")
async def get_opportunity_analysis(symbol: str):
    """Proxy to opportunity analyzer for full stock analysis."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{OPPORTUNITY_ANALYZER_URL}/analyze/{symbol}", timeout=30.0)
            return response.json()
    except Exception as e:
        return {"error": str(e), "symbol": symbol}


@app.post("/api/opportunity/portfolio")
async def get_opportunity_portfolio(request: Request, user: dict = Depends(require_auth)):
    """Batch analyze entire portfolio via Opportunity Analyzer."""
    try:
        placeholder = "%s" if USE_POSTGRES else "?"
        # Get all unique symbols from user's portfolio
        with get_db() as conn:
            cursor = conn.execute(f"SELECT DISTINCT symbol FROM portfolio WHERE user_id = {placeholder}", (user["id"],))
            symbols = [row["symbol"] for row in cursor.fetchall()]

            if not symbols:
                return {"results": [], "total": 0, "message": "No holdings in portfolio"}

            # Get holdings data for enrichment
            cursor2 = conn.execute(
                f"SELECT symbol, SUM(quantity) as total_qty, SUM(quantity * purchase_price) as total_cost FROM portfolio WHERE user_id = {placeholder} GROUP BY symbol",
                (user["id"],)
            )
            holdings_map = {}
            for row in cursor2.fetchall():
                holdings_map[row["symbol"]] = {"quantity": float(row["total_qty"]), "cost_basis": float(row["total_cost"])}

        # Call Opportunity Analyzer batch endpoint
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{OPPORTUNITY_ANALYZER_URL}/analyze/batch",
                json={"symbols": symbols},
                timeout=120.0
            )
            data = response.json()

        # Enrich results with portfolio-specific data (quantity, cost basis, gain)
        for result in data.get("results", []):
            sym = result.get("symbol", "")
            if sym in holdings_map:
                h = holdings_map[sym]
                result["quantity"] = h["quantity"]
                result["cost_basis"] = h["cost_basis"]
                price = result.get("current_price", 0)
                market_val = price * h["quantity"] if price else 0
                result["market_value"] = market_val
                result["gain_loss"] = market_val - h["cost_basis"] if h["cost_basis"] else 0
                result["gain_loss_pct"] = ((market_val - h["cost_basis"]) / h["cost_basis"] * 100) if h["cost_basis"] and h["cost_basis"] > 0 else 0

        return data
    except Exception as e:
        import traceback
        return {"error": str(e), "traceback": traceback.format_exc(), "results": []}


@app.get("/api/market-status")
async def get_market_status_proxy():
    """Proxy to opportunity analyzer for market status."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{OPPORTUNITY_ANALYZER_URL}/market-status", timeout=10.0)
            return response.json()
    except Exception as e:
        return {"error": str(e), "is_open": False, "session": None}


@app.get("/api/quote/{symbol}")
async def get_quote(symbol: str):
    """Get current quote price for a symbol. Used by iOS app to auto-fill purchase price."""
    try:
        quote = fetch_quote(symbol)
        price = quote.get("price") if quote else None
        return {"symbol": symbol, "price": price}
    except Exception as e:
        return {"symbol": symbol, "price": None, "error": str(e)}


@app.get("/api/extended-hours/{symbol}")
async def get_extended_hours(symbol: str):
    """Proxy to opportunity analyzer for single stock extended hours data."""
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{OPPORTUNITY_ANALYZER_URL}/extended-hours/{symbol}", timeout=15.0)
            return response.json()
    except Exception as e:
        return {"error": str(e), "symbol": symbol}


@app.post("/api/extended-hours/portfolio")
async def get_extended_hours_portfolio(request: Request):
    """Proxy to opportunity analyzer for portfolio extended hours data."""
    try:
        body = await request.json()
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{OPPORTUNITY_ANALYZER_URL}/extended-hours/portfolio",
                json=body,
                timeout=30.0
            )
            return response.json()
    except Exception as e:
        return {"error": str(e), "summary": {"message": "Failed to fetch extended hours data"}}


@app.get("/api/intraday/{symbol}")
async def get_intraday_chart(symbol: str):
    """Proxy Yahoo Finance intraday chart data for sparklines using direct API."""
    import time as _time
    try:
        timestamp = int(_time.time())
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range=1d&_={timestamp}'
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Cache-Control': 'no-cache'}
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code != 200:
            return {"symbol": symbol, "prices": [], "timestamps": []}
        data = response.json()
        result = data.get('chart', {}).get('result', [])
        if not result:
            return {"symbol": symbol, "prices": [], "timestamps": []}
        timestamps_list = result[0].get('timestamp', [])
        closes = result[0].get('indicators', {}).get('quote', [{}])[0].get('close', [])
        prices = []
        timestamps_out = []
        for i, ts in enumerate(timestamps_list):
            if i < len(closes) and closes[i] is not None:
                prices.append(round(float(closes[i]), 2))
                timestamps_out.append(ts)
        return {"symbol": symbol, "prices": prices, "timestamps": timestamps_out}
    except Exception as e:
        return {"symbol": symbol, "prices": [], "timestamps": [], "error": str(e)}


@app.get("/api/market-indices")
async def get_market_indices():
    """Fetch actual market index values via Yahoo Finance chart API."""
    import time as _time
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Use actual Yahoo Finance index symbols
    index_map = [
        {"symbol": "^GSPC", "name": "S&P 500", "display": "SPX"},
        {"symbol": "^IXIC", "name": "NASDAQ", "display": "COMP"},
        {"symbol": "^DJI",  "name": "Dow Jones", "display": "DJI"},
        {"symbol": "^RUT",  "name": "Russell 2000", "display": "RUT"},
    ]

    def fetch_index_data(entry):
        symbol = entry["symbol"]
        name = entry["name"]
        display = entry["display"]
        try:
            timestamp = int(_time.time())
            # URL-encode the ^ character
            encoded_symbol = symbol.replace("^", "%5E")
            quote_url = f'https://query1.finance.yahoo.com/v8/finance/chart/{encoded_symbol}?interval=5m&range=1d&_={timestamp}'
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Cache-Control': 'no-cache'}
            resp = requests.get(quote_url, headers=headers, timeout=10)
            if resp.status_code != 200:
                print(f"[Indices] Yahoo returned {resp.status_code} for {symbol}")
                return {"symbol": display, "name": name, "price": 0, "change": 0, "change_pct": 0, "prices": []}

            data = resp.json()
            result = data.get('chart', {}).get('result', [])
            if not result:
                return {"symbol": display, "name": name, "price": 0, "change": 0, "change_pct": 0, "prices": []}

            meta = result[0].get('meta', {})
            current_price = meta.get('regularMarketPrice', 0)
            prev_close = meta.get('chartPreviousClose') or meta.get('previousClose', current_price)

            # Get intraday prices
            closes = result[0].get('indicators', {}).get('quote', [{}])[0].get('close', [])
            prices = [round(float(c), 2) for c in closes if c is not None]

            change = current_price - prev_close if current_price and prev_close else 0
            change_pct = (change / prev_close * 100) if prev_close else 0

            return {
                "symbol": display,
                "name": name,
                "price": round(current_price, 2),
                "change": round(change, 2),
                "change_pct": round(change_pct, 2),
                "prices": prices
            }
        except Exception as e:
            print(f"[Indices] Error fetching {symbol}: {e}")
            return {"symbol": display, "name": name, "price": 0, "change": 0, "change_pct": 0, "prices": []}

    results = []
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {executor.submit(fetch_index_data, entry): entry for entry in index_map}
            for future in as_completed(futures):
                results.append(future.result())

        # Sort in the original order
        order = [e["display"] for e in index_map]
        results.sort(key=lambda x: order.index(x['symbol']) if x['symbol'] in order else 99)
    except Exception as e:
        print(f"[Indices] Error: {e}")

    return {"indices": results}


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_policy():
    """Privacy policy page for App Store compliance."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Privacy Policy - WealthOS</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; line-height: 1.6; color: #333; }
        h1 { color: #1a1a1a; }
        h2 { color: #444; margin-top: 2em; }
        p { margin: 1em 0; }
        .updated { color: #666; font-style: italic; }
    </style>
</head>
<body>
    <h1>Privacy Policy</h1>
    <p class="updated">Last updated: February 25, 2026</p>

    <h2>Introduction</h2>
    <p>WealthOS ("we", "our", or "the app") is a personal wealth management tool. We are committed to protecting your privacy and handling your data responsibly.</p>

    <h2>Data We Collect</h2>
    <p>When you create an account, we collect:</p>
    <ul>
        <li><strong>Email address</strong> — used for account authentication</li>
        <li><strong>Portfolio data</strong> — stock holdings, income, expenses, and real estate entries you add to the app</li>
    </ul>
    <p>All financial data is entered manually by you. We do not connect to your brokerage or bank accounts.</p>

    <h2>How We Use Your Data</h2>
    <ul>
        <li>To provide the wealth management features you use within the app</li>
        <li>To generate AI-powered portfolio insights and analysis</li>
        <li>To authenticate your account and maintain your session</li>
    </ul>

    <h2>Data Storage &amp; Security</h2>
    <p>Your data is stored on secure cloud servers. Session tokens are stored locally on your device to keep you logged in. We use industry-standard security practices to protect your information.</p>

    <h2>Third-Party Services</h2>
    <ul>
        <li><strong>Yahoo Finance</strong> — we fetch stock price data on your behalf (no personal data is shared)</li>
        <li><strong>Anthropic (Claude AI)</strong> — we send anonymized portfolio data for AI analysis (no email or personal identifiers are shared)</li>
    </ul>

    <h2>Data Sharing</h2>
    <p>We do not sell, trade, or share your personal data with third parties for marketing purposes.</p>

    <h2>Data Deletion</h2>
    <p>You can delete your account and all associated data by contacting us at the email below.</p>

    <h2>Tracking</h2>
    <p>WealthOS does not use any tracking or analytics frameworks. We do not track your activity across other apps or websites.</p>

    <h2>Contact</h2>
    <p>If you have questions about this privacy policy, contact us at: <a href="mailto:support@wealthos.app">support@wealthos.app</a></p>
</body>
</html>"""


@app.get("/support", response_class=HTMLResponse)
async def support_page():
    """Support page for App Store compliance."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Support - WealthOS</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; line-height: 1.6; color: #333; }
        h1 { color: #1a1a1a; }
        h2 { color: #444; margin-top: 2em; }
        p { margin: 1em 0; }
        a { color: #7C5CFF; }
    </style>
</head>
<body>
    <h1>WealthOS Support</h1>

    <h2>Getting Started</h2>
    <p>WealthOS helps you track your complete financial picture — stocks, real estate, income, expenses, and liabilities — all in one place.</p>
    <ol>
        <li>Create an account with your email</li>
        <li>Add your stock holdings manually or via CSV import</li>
        <li>Track your income, expenses, real estate, and liabilities</li>
        <li>Use the AI Analyst for deep stock analysis</li>
        <li>Get personalized portfolio recommendations from the AI Advisor</li>
    </ol>

    <h2>Frequently Asked Questions</h2>

    <h3>How do I add a stock?</h3>
    <p>Go to the Portfolio tab, tap the "+" button, search for a ticker symbol, enter the quantity and purchase price, then tap Add.</p>

    <h3>How do I refresh stock prices?</h3>
    <p>Pull down on the Portfolio screen to refresh all stock prices from live market data.</p>

    <h3>Is my data secure?</h3>
    <p>Yes. Your data is stored on secure cloud servers and your session is protected with authentication tokens. We support Face ID / Touch ID for app access.</p>

    <h3>How do I delete my account?</h3>
    <p>Contact us at the email below and we will delete your account and all associated data.</p>

    <h2>Contact Us</h2>
    <p>For support, bug reports, or feature requests:</p>
    <p>Email: <a href="mailto:support@wealthos.app">support@wealthos.app</a></p>
</body>
</html>"""
