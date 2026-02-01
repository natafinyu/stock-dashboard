import os
import sqlite3
import threading
import time
import json
from datetime import datetime
from contextlib import contextmanager
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# Load environment variables from .env file
load_dotenv()

app = FastAPI(title="Stock Dashboard")
templates = Jinja2Templates(directory="templates")

# Serve static files (CSS, JS, etc.)
app.mount("/static", StaticFiles(directory="templates"), name="static")

# Configuration
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DB_PATH = os.path.join(os.path.dirname(__file__), "stocks.db")

# Determine database type
USE_POSTGRES = bool(DATABASE_URL)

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
        # Use SSL for cloud databases, skip for localhost
        sslmode = 'disable' if url.hostname in ('localhost', '127.0.0.1') else 'require'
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

        # Add tax_exempt column to real_estate (default FALSE = taxable)
        if table_exists(conn, 'real_estate'):
            if not column_exists(conn, 'real_estate', 'tax_exempt'):
                print("Migrating real_estate: adding tax_exempt column...")
                conn.execute("ALTER TABLE real_estate ADD COLUMN tax_exempt INTEGER DEFAULT 0")
                conn.commit()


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
                email TEXT,
                display_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        # Create default user if not exists
        if USE_POSTGRES:
            conn.execute("""
                INSERT INTO users (id, username, display_name)
                VALUES (1, 'default', 'Default User')
                ON CONFLICT (id) DO NOTHING
            """)
        else:
            conn.execute("""
                INSERT OR IGNORE INTO users (id, username, display_name)
                VALUES (1, 'default', 'Default User')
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

        # Insert default categories for default user if not exist
        default_categories = [
            ('Long Term', '#3fb950', 1),
            ('Speculative', '#f0883e', 2),
            ('Crypto', '#a371f7', 3),
            ('Kids', '#f85149', 4),
            ('Cash', '#8b949e', 5),
        ]
        for name, color, order in default_categories:
            exists = conn.execute(
                "SELECT id FROM portfolio_categories WHERE name = ?", (name,)
            ).fetchone()
            if not exists:
                conn.execute("""
                    INSERT INTO portfolio_categories (user_id, name, color, sort_order)
                    VALUES (1, ?, ?, ?)
                """, (name, color, order))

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
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, symbol, category_id)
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

        conn.commit()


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

        dividend_yield = metric.get("dividendYieldIndicatedAnnual", 0) or 0
        annual_dividend = metric.get("dividendPerShareAnnual", 0) or 0

        # Cache in database
        with get_db() as conn:
            if USE_POSTGRES:
                conn.execute("""
                    INSERT INTO stock_dividends (symbol, dividend_yield, annual_dividend, updated_at)
                    VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (symbol) DO UPDATE SET
                        dividend_yield = EXCLUDED.dividend_yield,
                        annual_dividend = EXCLUDED.annual_dividend,
                        updated_at = CURRENT_TIMESTAMP
                """, (symbol, dividend_yield, annual_dividend))
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO stock_dividends
                    (symbol, dividend_yield, annual_dividend, updated_at)
                    VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                """, (symbol, dividend_yield, annual_dividend))
            conn.commit()

        return {
            "symbol": symbol,
            "dividend_yield": dividend_yield,
            "annual_dividend": annual_dividend
        }
    except Exception as e:
        print(f"Error fetching dividend for {symbol}: {e}")
        return None


def get_cached_dividend(symbol):
    """Get cached dividend info or fetch if stale (older than 24 hours)."""
    with get_db() as conn:
        if USE_POSTGRES:
            row = conn.execute("""
                SELECT dividend_yield, annual_dividend, updated_at
                FROM stock_dividends
                WHERE symbol = %s AND updated_at > NOW() - INTERVAL '24 hours'
            """, (symbol,)).fetchone()
        else:
            row = conn.execute("""
                SELECT dividend_yield, annual_dividend, updated_at
                FROM stock_dividends
                WHERE symbol = ? AND updated_at > datetime('now', '-24 hours')
            """, (symbol,)).fetchone()

        if row:
            return {
                "dividend_yield": row["dividend_yield"] or 0,
                "annual_dividend": row["annual_dividend"] or 0
            }

    # Fetch fresh data if cache miss or stale
    return fetch_dividend_info(symbol)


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

                # Save portfolio snapshot (for all users - currently just default user)
                if save_portfolio_snapshot(user_id=1):
                    self.snapshot_count += 1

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


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Render the master dashboard (main page)."""
    return templates.TemplateResponse("dashboard.html", {"request": request})


@app.get("/stocks", response_class=HTMLResponse)
async def stocks_page(request: Request):
    """Render the stocks dashboard with chart."""
    stocks = get_latest_stocks() or fetch_stock_data()
    return templates.TemplateResponse("index.html", {"request": request, "stocks": stocks})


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
        total_records = conn.execute("SELECT COUNT(*) FROM stock_history").fetchone()[0]
        oldest = conn.execute("SELECT MIN(fetched_at) FROM stock_history").fetchone()[0]
        newest = conn.execute("SELECT MAX(fetched_at) FROM stock_history").fetchone()[0]

    return {
        "total_records": total_records,
        "oldest_record": oldest,
        "newest_record": newest,
        "fetch_count": fetcher.fetch_count,
    }


# ============== ADMIN MODE ==============

@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    """Render the admin page with SQL query engine."""
    return templates.TemplateResponse("admin.html", {"request": request})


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


def fetch_quote_yahoo(symbol, convert_to_usd=False):
    """Fetch quote using Yahoo Finance API directly (more reliable than yfinance library)."""
    try:
        # Use Yahoo Finance v8 chart API - more reliable and handles TLV stocks
        url = f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=2d'
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        response = requests.get(url, headers=headers, timeout=5)

        if response.status_code != 200:
            print(f"Yahoo API error for {symbol}: {response.status_code}")
            return None

        data = response.json()
        result = data.get('chart', {}).get('result', [])

        if not result:
            return None

        meta = result[0].get('meta', {})
        current_price = meta.get('regularMarketPrice')
        prev_close = meta.get('chartPreviousClose') or meta.get('previousClose')
        currency = meta.get('currency', 'USD')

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
        print(f"Yahoo API error for {symbol}: {e}")
        return None


def fetch_quote(symbol):
    """Fetch current quote for a symbol (handles stocks, crypto, and TLV)."""
    # Use Yahoo API for TLV stocks (Tel Aviv Stock Exchange) with USD conversion
    if symbol.endswith(".TA"):
        return fetch_quote_yahoo(symbol, convert_to_usd=True)

    # Use Finnhub for US stocks and crypto
    if not FINNHUB_API_KEY:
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


def get_cached_recommendations(symbols):
    """Get cached analyst recommendations for multiple symbols."""
    if not symbols:
        return {}

    recommendations = {}
    with get_db() as conn:
        placeholders = ','.join(['?' if not USE_POSTGRES else '%s' for _ in symbols])
        rows = conn.execute(f"""
            SELECT symbol, rating, rating_color, score, strong_buy, buy, hold, sell, strong_sell, total_analysts, period
            FROM analyst_recommendations
            WHERE symbol IN ({placeholders})
        """, symbols if not USE_POSTGRES else tuple(symbols)).fetchall()

        for row in rows:
            recommendations[row["symbol"]] = {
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
async def portfolio_page(request: Request):
    """Render the portfolio page."""
    return templates.TemplateResponse("portfolio.html", {"request": request})


@app.get("/api/symbols/search")
async def search_symbols(q: str = "", exchange: str = ""):
    """Search for stock symbols."""
    if len(q) < 1:
        return []

    with get_db() as conn:
        # Check if we have cached symbols
        count = conn.execute("SELECT COUNT(*) FROM stock_symbols").fetchone()[0]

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
            rows = conn.execute("""
                SELECT symbol, name, exchange, type
                FROM stock_symbols
                WHERE (symbol LIKE ? OR name LIKE ?) AND exchange = ?
                ORDER BY
                    CASE WHEN symbol LIKE ? THEN 0 ELSE 1 END,
                    LENGTH(symbol)
                LIMIT 50
            """, (query, query, exchange, f"{q}%")).fetchall()
        else:
            rows = conn.execute("""
                SELECT symbol, name, exchange, type
                FROM stock_symbols
                WHERE symbol LIKE ? OR name LIKE ?
                ORDER BY
                    CASE WHEN symbol LIKE ? THEN 0 ELSE 1 END,
                    LENGTH(symbol)
                LIMIT 50
            """, (query, query, f"{q}%")).fetchall()

        return [dict(row) for row in rows]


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
async def get_categories():
    """Get all portfolio categories."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, name, color, icon, sort_order
            FROM portfolio_categories
            ORDER BY sort_order, name
        """).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/categories")
async def create_category(request: Request):
    """Create a new portfolio category."""
    body = await request.json()
    name = body.get("name", "").strip()
    color = body.get("color", "#58a6ff")

    if not name:
        return {"success": False, "error": "Category name is required"}

    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO portfolio_categories (name, color) VALUES (?, ?)",
                (name, color)
            )
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.delete("/api/categories/{cat_id}")
async def delete_category(cat_id: int):
    """Delete a portfolio category."""
    try:
        with get_db() as conn:
            # Move holdings to uncategorized
            conn.execute("UPDATE portfolio SET category_id = NULL WHERE category_id = ?", (cat_id,))
            conn.execute("DELETE FROM portfolio_categories WHERE id = ?", (cat_id,))
            conn.commit()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/portfolio")
async def get_portfolio(category_id: int = None):
    """Get the user's portfolio with current prices."""
    TAX_RATE = 0.25  # 25% capital gains tax

    with get_db() as conn:
        if category_id:
            rows = conn.execute("""
                SELECT p.id, p.symbol, p.name, p.exchange, p.quantity, p.purchase_price,
                       p.category_id, p.added_at, p.custom_dividend_yield, p.tax_exempt,
                       c.name as category_name, c.color as category_color
                FROM portfolio p
                LEFT JOIN portfolio_categories c ON p.category_id = c.id
                WHERE p.category_id = ?
                ORDER BY p.symbol
            """, (category_id,)).fetchall()
        else:
            rows = conn.execute("""
                SELECT p.id, p.symbol, p.name, p.exchange, p.quantity, p.purchase_price,
                       p.category_id, p.added_at, p.custom_dividend_yield, p.tax_exempt,
                       c.name as category_name, c.color as category_color
                FROM portfolio p
                LEFT JOIN portfolio_categories c ON p.category_id = c.id
                ORDER BY c.sort_order, c.name, p.symbol
            """).fetchall()

    portfolio = []
    total_value = 0
    total_cost = 0
    total_gain = 0
    total_annual_dividends = 0
    total_taxable_gain = 0
    total_tax_exempt_gain = 0
    total_estimated_tax = 0

    # Use cached quotes from database for instant loading (background fetcher keeps them updated)
    symbols = [row["symbol"] for row in rows]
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

    # Use cached analyst recommendations (background fetcher keeps them updated)
    recommendations = get_cached_recommendations(symbols)

    # Get cached dividend data (no API calls - just read from DB)
    dividend_cache = {}
    with get_db() as conn:
        for symbol in symbols:
            row_div = conn.execute("""
                SELECT dividend_yield FROM stock_dividends WHERE symbol = ?
            """, (symbol,)).fetchone()
            if row_div and row_div["dividend_yield"]:
                dividend_cache[symbol] = row_div["dividend_yield"]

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
                category_totals[cat_name] = {"value": 0, "cost": 0, "gain": 0, "color": item["category_color"] or "#6e7681"}
            category_totals[cat_name]["value"] += item["market_value"]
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

        portfolio.append(item)

    return {
        "holdings": portfolio,
        "summary": {
            "total_value": round(total_value, 2),
            "total_cost": round(total_cost, 2),
            "total_gain": round(total_gain, 2),
            "total_gain_pct": round((total_gain / total_cost) * 100, 2) if total_cost else 0,
            "holdings_count": len(portfolio),
            "total_annual_dividends": round(total_annual_dividends, 2),
            "total_monthly_dividends": round(total_annual_dividends / 12, 2)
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
                "pct_of_total": round((data["value"] / total_value) * 100, 2) if total_value else 0
            }
            for name, data in category_totals.items()
        }
    }


@app.post("/api/portfolio")
async def add_to_portfolio(request: Request):
    """Add a stock to the portfolio."""
    body = await request.json()
    symbol = body.get("symbol", "").upper()
    name = body.get("name", "")
    exchange = body.get("exchange", "")
    quantity = float(body.get("quantity", 0))
    purchase_price = body.get("purchase_price")
    category_id = body.get("category_id")

    if not symbol or quantity <= 0:
        return {"success": False, "error": "Invalid symbol or quantity"}

    try:
        with get_db() as conn:
            # Check if already exists in same category
            existing = conn.execute(
                "SELECT id, quantity FROM portfolio WHERE symbol = ? AND (category_id = ? OR (category_id IS NULL AND ? IS NULL))",
                (symbol, category_id, category_id)
            ).fetchone()

            if existing:
                # Update quantity
                new_qty = existing["quantity"] + quantity
                conn.execute(
                    "UPDATE portfolio SET quantity = ? WHERE id = ?",
                    (new_qty, existing["id"])
                )
                conn.commit()
                return {"success": True, "message": f"Updated {symbol} quantity to {new_qty}"}
            else:
                # Insert new (default: tax_exempt = 0, meaning taxable)
                tax_exempt = body.get("tax_exempt", 0)
                conn.execute("""
                    INSERT INTO portfolio (symbol, name, exchange, quantity, purchase_price, category_id, tax_exempt)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (symbol, name, exchange, quantity, purchase_price, category_id, tax_exempt))
                conn.commit()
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


# ============== USERS ==============

DEFAULT_USER_ID = 1  # Current user (no login system yet)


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
        with get_db() as conn:
            cursor = conn.execute("""
                INSERT INTO users (username, email, display_name)
                VALUES (?, ?, ?)
            """, (username, email, display_name))
            user_id = cursor.lastrowid

            # Create default categories for new user
            default_categories = [
                ('Long Term', '#3fb950', 1),
                ('Speculative', '#f0883e', 2),
                ('Crypto', '#a371f7', 3),
                ('Kids', '#f85149', 4),
                ('Cash', '#8b949e', 5),
            ]
            for name, color, order in default_categories:
                conn.execute("""
                    INSERT INTO portfolio_categories (user_id, name, color, sort_order)
                    VALUES (?, ?, ?, ?)
                """, (user_id, name, color, order))

            conn.commit()
        return {"success": True, "user_id": user_id}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== PORTFOLIO HISTORY ==============

@app.get("/api/portfolio/history")
async def get_portfolio_history(user_id: int = DEFAULT_USER_ID, limit: int = 100):
    """Get portfolio value history (snapshots over time)."""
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
async def get_portfolio_chart_data(user_id: int = DEFAULT_USER_ID, days: int = 30):
    """Get portfolio value data for charting."""
    with get_db() as conn:
        if USE_POSTGRES:
            rows = conn.execute(f"""
                SELECT total_value, total_cost, total_gain, total_gain_pct, created_at
                FROM portfolio_snapshots
                WHERE user_id = %s
                  AND created_at >= NOW() - INTERVAL '{days} days'
                ORDER BY created_at ASC
            """, (user_id,)).fetchall()
        else:
            rows = conn.execute("""
                SELECT total_value, total_cost, total_gain, total_gain_pct, created_at
                FROM portfolio_snapshots
                WHERE user_id = ?
                  AND created_at >= datetime('now', ?)
                ORDER BY created_at ASC
            """, (user_id, f'-{days} days')).fetchall()

    return {
        "labels": [row["created_at"] for row in rows],
        "values": [row["total_value"] for row in rows],
        "costs": [row["total_cost"] for row in rows],
        "gains": [row["total_gain"] for row in rows],
        "gain_pcts": [row["total_gain_pct"] for row in rows]
    }


@app.get("/api/portfolio/history/{snapshot_id}")
async def get_portfolio_snapshot(snapshot_id: int):
    """Get a specific portfolio snapshot with full details."""
    import json

    with get_db() as conn:
        row = conn.execute("""
            SELECT id, user_id, total_value, total_cost, total_gain, total_gain_pct,
                   holdings_count, snapshot_data, created_at
            FROM portfolio_snapshots
            WHERE id = ?
        """, (snapshot_id,)).fetchone()

    if not row:
        return {"error": "Snapshot not found"}

    result = dict(row)
    if result["snapshot_data"]:
        result["holdings"] = json.loads(result["snapshot_data"])
        del result["snapshot_data"]

    return result


@app.post("/api/portfolio/snapshot")
async def trigger_snapshot(user_id: int = DEFAULT_USER_ID):
    """Manually trigger a portfolio snapshot."""
    success = save_portfolio_snapshot(user_id)
    if success:
        return {"success": True, "message": "Snapshot saved"}
    return {"success": False, "error": "No portfolio holdings to snapshot"}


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
async def real_estate_page(request: Request):
    """Render the real estate page."""
    return templates.TemplateResponse("real_estate.html", {"request": request})


@app.get("/api/real-estate")
async def get_real_estate(user_id: int = DEFAULT_USER_ID):
    """Get all real estate holdings with linked liabilities."""
    TAX_RATE = 0.25  # 25% capital gains tax

    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, name, address, property_type, purchase_price, purchase_date,
                   current_value, value_updated_at, notes, added_at, tax_exempt
            FROM real_estate
            WHERE user_id = ?
            ORDER BY current_value DESC
        """, (user_id,)).fetchall()

        # Get all liabilities linked to real estate
        linked_liabilities = conn.execute("""
            SELECT id, name, current_balance, linked_asset_id
            FROM liabilities
            WHERE user_id = ? AND linked_asset_type = 'real_estate' AND linked_asset_id IS NOT NULL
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
async def add_real_estate(request: Request):
    """Add a new real estate property."""
    body = await request.json()
    user_id = body.get("user_id", DEFAULT_USER_ID)
    name = body.get("name", "").strip()
    address = body.get("address", "").strip()
    property_type = body.get("property_type", "")
    purchase_price = body.get("purchase_price")
    purchase_date = body.get("purchase_date", "")
    current_value = body.get("current_value")
    notes = body.get("notes", "")
    tax_exempt = 1 if body.get("tax_exempt") else 0

    if not name:
        return {"success": False, "error": "Property name is required"}

    try:
        with get_db() as conn:
            conn.execute("""
                INSERT INTO real_estate
                (user_id, name, address, property_type, purchase_price, purchase_date, current_value, value_updated_at, notes, tax_exempt)
                VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
            """, (user_id, name, address, property_type, purchase_price, purchase_date, current_value, notes, tax_exempt))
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
async def liabilities_page(request: Request):
    """Render the liabilities page."""
    return templates.TemplateResponse("liabilities.html", {"request": request})


@app.get("/api/liabilities")
async def get_liabilities(user_id: int = DEFAULT_USER_ID):
    """Get all liabilities with linked asset information."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, name, liability_type, original_amount, current_balance,
                   interest_rate, monthly_payment, start_date, end_date, lender, notes, added_at,
                   linked_asset_type, linked_asset_id
            FROM liabilities
            WHERE user_id = ?
            ORDER BY current_balance DESC
        """, (user_id,)).fetchall()

        # Get real estate for linking options
        real_estate_rows = conn.execute("""
            SELECT id, name, current_value FROM real_estate WHERE user_id = ?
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
async def add_liability(request: Request):
    """Add a new liability."""
    body = await request.json()
    user_id = body.get("user_id", DEFAULT_USER_ID)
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

    if not name or current_balance is None:
        return {"success": False, "error": "Name and current balance are required"}

    try:
        with get_db() as conn:
            conn.execute("""
                INSERT INTO liabilities
                (user_id, name, liability_type, original_amount, current_balance, interest_rate,
                 monthly_payment, start_date, end_date, lender, notes, linked_asset_type, linked_asset_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (user_id, name, liability_type, original_amount, current_balance, interest_rate,
                  monthly_payment, start_date, end_date, lender, notes, linked_asset_type, linked_asset_id))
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
async def income_page(request: Request):
    """Render the income page."""
    return templates.TemplateResponse("income.html", {"request": request})


@app.get("/api/income")
async def get_income(user_id: int = DEFAULT_USER_ID):
    """Get all income sources."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, name, income_type, amount, frequency, is_active,
                   start_date, end_date, source_details, notes, added_at
            FROM income_sources
            WHERE user_id = ?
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
async def add_income(request: Request):
    """Add a new income source."""
    data = await request.json()

    required = ["name", "income_type", "amount", "frequency"]
    for field in required:
        if not data.get(field):
            return {"success": False, "error": f"Missing required field: {field}"}

    try:
        with get_db() as conn:
            cursor = conn.execute("""
                INSERT INTO income_sources
                (user_id, name, income_type, amount, frequency, is_active, start_date, source_details, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                DEFAULT_USER_ID,
                data["name"],
                data["income_type"],
                float(data["amount"]),
                data["frequency"],
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("source_details"),
                data.get("notes")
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
async def expenses_page(request: Request):
    """Render the expenses page."""
    return templates.TemplateResponse("expenses.html", {"request": request})


@app.get("/api/expenses")
async def get_expenses(user_id: int = DEFAULT_USER_ID):
    """Get all expenses."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT id, name, expense_type, category, amount, frequency, is_active,
                   start_date, end_date, notes, added_at
            FROM expenses
            WHERE user_id = ?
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
async def add_expense(request: Request):
    """Add a new expense."""
    data = await request.json()

    required = ["name", "expense_type", "category", "amount", "frequency"]
    for field in required:
        if not data.get(field):
            return {"success": False, "error": f"Missing required field: {field}"}

    try:
        with get_db() as conn:
            cursor = conn.execute("""
                INSERT INTO expenses
                (user_id, name, expense_type, category, amount, frequency, is_active, start_date, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                DEFAULT_USER_ID,
                data["name"],
                data["expense_type"],
                data["category"],
                float(data["amount"]),
                data["frequency"],
                1 if data.get("is_active", True) else 0,
                data.get("start_date"),
                data.get("notes")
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
async def get_dashboard_data(user_id: int = DEFAULT_USER_ID):
    """Get complete financial dashboard data."""
    TAX_RATE = 0.25  # 25% capital gains tax

    # Get stocks/crypto by category
    with get_db() as conn:
        portfolio_rows = conn.execute("""
            SELECT p.symbol, p.name, p.quantity, p.purchase_price, p.category_id,
                   p.custom_dividend_yield, p.tax_exempt,
                   c.name as category_name, c.color as category_color,
                   s.type as symbol_type
            FROM portfolio p
            LEFT JOIN portfolio_categories c ON p.category_id = c.id
            LEFT JOIN stock_symbols s ON p.symbol = s.symbol
            WHERE p.user_id = ?
        """, (user_id,)).fetchall()

        # Get real estate
        real_estate_rows = conn.execute("""
            SELECT id, name, property_type, purchase_price, current_value, tax_exempt
            FROM real_estate WHERE user_id = ?
        """, (user_id,)).fetchall()

        # Get liabilities with linking info
        liability_rows = conn.execute("""
            SELECT name, liability_type, current_balance, monthly_payment,
                   linked_asset_type, linked_asset_id
            FROM liabilities WHERE user_id = ?
        """, (user_id,)).fetchall()

        # Get income sources
        income_rows = conn.execute("""
            SELECT name, income_type, amount, frequency, is_active
            FROM income_sources WHERE user_id = ? AND is_active = 1
        """, (user_id,)).fetchall()

        # Get expenses
        expense_rows = conn.execute("""
            SELECT name, expense_type, category, amount, frequency, is_active
            FROM expenses WHERE user_id = ? AND is_active = 1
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

    # Get cached dividend data (no API calls - just read from DB)
    dividend_cache = {}
    with get_db() as conn:
        for symbol in symbols:
            row_div = conn.execute("""
                SELECT dividend_yield FROM stock_dividends WHERE symbol = ?
            """, (symbol,)).fetchone()
            if row_div and row_div["dividend_yield"]:
                dividend_cache[symbol] = row_div["dividend_yield"]

    # Calculate stock values by category and dividend income
    categories = {}
    crypto_total = 0
    stocks_total = 0
    annual_dividend_income = 0
    dividend_stocks = []
    portfolio_taxable_gain = 0
    portfolio_tax_exempt_gain = 0
    portfolio_estimated_tax = 0

    for row in portfolio_rows:
        quote = quotes.get(row["symbol"])
        if quote and quote["price"]:
            market_value = quote["price"] * row["quantity"]
            cost_basis = (row["purchase_price"] or 0) * row["quantity"]
            gain = market_value - cost_basis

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

    return {
        "net_worth": round(net_worth, 2),
        "total_assets": round(total_assets, 2),
        "total_liabilities": round(liabilities_total, 2),
        "linked_liabilities": round(linked_liabilities_total, 2),
        "unlinked_liabilities": round(unlinked_liabilities_total, 2),
        "monthly_payments": round(monthly_payments, 2),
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
async def get_portfolio_summary(user_id: int = DEFAULT_USER_ID):
    """Get portfolio summary with historical comparison."""
    import json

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
        snapshot_count = conn.execute("""
            SELECT COUNT(*) FROM portfolio_snapshots WHERE user_id = ?
        """, (user_id,)).fetchone()[0]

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
async def ask_about_finances(request: Request, user_id: int = DEFAULT_USER_ID):
    """Answer user questions about their financial data using Claude."""
    import anthropic

    if not ANTHROPIC_API_KEY:
        return {"error": "Anthropic API key not configured", "answer": None}

    body = await request.json()
    question = body.get("question", "").strip()

    if not question:
        return {"error": "No question provided", "answer": None}

    # Gather all portfolio data for context
    with get_db() as conn:
        # Get portfolio holdings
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
            SELECT name, liability_type, current_balance, interest_rate, monthly_payment,
                   linked_asset_type, linked_asset_id
            FROM liabilities WHERE user_id = ?
        """, (user_id,)).fetchall()

        # Get income sources
        income_sources = conn.execute("""
            SELECT name, income_type, amount, frequency
            FROM income_sources WHERE user_id = ? AND is_active = 1
        """, (user_id,)).fetchall()

    # Build portfolio summary with current prices
    portfolio_summary = {
        "holdings": [],
        "real_estate": [],
        "liabilities": [],
        "income_sources": [],
        "totals": {
            "stocks_value": 0,
            "crypto_value": 0,
            "real_estate_value": 0,
            "liabilities_total": 0,
            "monthly_income": 0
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

        is_crypto = h["symbol"].endswith("-USD")

        # Get analyst recommendation
        rec = fetch_analyst_recommendation(h["symbol"])

        portfolio_summary["holdings"].append({
            "symbol": h["symbol"],
            "name": h["name"],
            "quantity": h["quantity"],
            "current_price": round(current_price, 2),
            "market_value": round(market_value, 2),
            "cost_basis": round(cost_basis, 2),
            "gain_loss": round(gain_loss, 2),
            "gain_pct": round(gain_pct, 2),
            "category": h["category_name"] or "Uncategorized",
            "analyst_rating": rec["rating"] if rec else None
        })

        if is_crypto:
            portfolio_summary["totals"]["crypto_value"] += market_value
        else:
            portfolio_summary["totals"]["stocks_value"] += market_value

    # Process real estate
    for re in real_estate:
        portfolio_summary["real_estate"].append({
            "name": re["name"],
            "type": re["property_type"],
            "purchase_price": re["purchase_price"],
            "current_value": re["current_value"]
        })
        portfolio_summary["totals"]["real_estate_value"] += re["current_value"] or 0

    # Process liabilities
    for l in liabilities:
        portfolio_summary["liabilities"].append({
            "name": l["name"],
            "type": l["liability_type"],
            "balance": l["current_balance"],
            "interest_rate": l["interest_rate"],
            "monthly_payment": l["monthly_payment"]
        })
        portfolio_summary["totals"]["liabilities_total"] += l["current_balance"] or 0

    # Process income
    freq_multipliers = {"weekly": 4.33, "bi_weekly": 2.17, "monthly": 1, "quarterly": 0.33, "annually": 0.083}
    for inc in income_sources:
        multiplier = freq_multipliers.get(inc["frequency"], 1)
        monthly = inc["amount"] * multiplier
        portfolio_summary["income_sources"].append({
            "name": inc["name"],
            "type": inc["income_type"],
            "monthly_amount": round(monthly, 2)
        })
        portfolio_summary["totals"]["monthly_income"] += monthly

    # Calculate net worth
    total_assets = (portfolio_summary["totals"]["stocks_value"] +
                   portfolio_summary["totals"]["crypto_value"] +
                   portfolio_summary["totals"]["real_estate_value"])
    portfolio_summary["totals"]["net_worth"] = round(total_assets - portfolio_summary["totals"]["liabilities_total"], 2)

    # Generate answer with Claude
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

        prompt = f"""You are a helpful financial assistant for a wealth management app called wealthOS.
The user is asking a question about their personal financial data. Answer based on the data provided.

USER'S FINANCIAL DATA:
{json.dumps(portfolio_summary, indent=2)}

USER'S QUESTION: {question}

Guidelines:
- Be concise and direct (2-4 sentences for simple questions, more for complex analysis)
- Reference specific numbers from their data
- If asked about recommendations, be balanced and mention this is not financial advice
- Use plain language, avoid jargon
- If the data doesn't contain information to answer the question, say so
- Format currency as $X,XXX.XX
- For percentages, use one decimal place

Answer the question:"""

        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=500,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        answer = message.content[0].text

        return {
            "answer": answer,
            "question": question
        }

    except anthropic.APIError as e:
        return {"error": f"Claude API error: {str(e)}", "answer": None}
    except Exception as e:
        return {"error": f"Error generating answer: {str(e)}", "answer": None}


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
async def journal_page(request: Request):
    """Render the journal page."""
    return templates.TemplateResponse("journal.html", {"request": request})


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
