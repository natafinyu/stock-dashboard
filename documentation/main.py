"""
WealthOS Documentation Service

Comprehensive internal documentation for administrators.
Provides detailed information about all services, APIs, database schemas,
configurations, and client applications.

Port: 8003
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from datetime import datetime

app = FastAPI(
    title="WealthOS Documentation",
    description="Internal documentation service for wealthOS platform",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================================
# DOCUMENTATION DATA
# ============================================================================

SERVICES = {
    "main_app": {
        "name": "WealthOS Main Application",
        "port": 8000,
        "description": "Core wealth management dashboard with portfolio tracking, real estate, liabilities, income, and AI-powered insights.",
        "framework": "FastAPI + Uvicorn",
        "database": "PostgreSQL / SQLite",
        "key_features": [
            "Portfolio management with categories",
            "Real estate tracking",
            "Liability management with asset linking",
            "Income & expense tracking",
            "Employee equity (RSU & stock options)",
            "Investment journal",
            "AI-powered portfolio insights",
            "Admin SQL interface"
        ]
    },
    "opportunity_analyzer": {
        "name": "Opportunity Analyzer",
        "port": 8002,
        "description": "Stock valuation comparison service that analyzes P/E and P/S ratios against major market indices.",
        "framework": "FastAPI + Uvicorn",
        "database": "None (stateless)",
        "key_features": [
            "P/E ratio analysis vs S&P 500, Nasdaq 100, Dow Jones",
            "P/S ratio comparison",
            "Opportunity scoring (0-100)",
            "Buy/Hold/Sell signals",
            "HTML rendering for browser access"
        ]
    },
    "analyst_agent": {
        "name": "Analyst Agent (AI)",
        "port": 8001,
        "description": "AI-powered stock fundamentals analysis using Claude. Analyzes 8 quarters of financial data.",
        "framework": "FastAPI + Uvicorn + Anthropic SDK",
        "database": "None (uses main app database via API)",
        "key_features": [
            "Quarterly earnings analysis",
            "Fiscal year normalization",
            "Cost estimation & approval workflow",
            "Token usage tracking",
            "Streaming analysis output",
            "Stock comparison mode"
        ]
    },
    "portfolio_advisor": {
        "name": "Portfolio Advisor",
        "port": 8004,
        "description": "AI-powered portfolio analysis and stock recommendation engine using Claude Sonnet 4.",
        "framework": "FastAPI + Uvicorn + Anthropic SDK",
        "database": "None (stateless, queries Main App & Opportunity Analyzer)",
        "key_features": [
            "AI-powered stock recommendations via Claude Sonnet 4",
            "Portfolio style analysis (growth, value, income, etc.)",
            "Sector gap identification",
            "Risk preference support (conservative, moderate, aggressive)",
            "Integration with Opportunity Analyzer for scoring",
            "Live stock data enrichment via yfinance",
            "Custom user prompts for refined recommendations",
            "Interactive web UI for analysis"
        ]
    },
    "documentation": {
        "name": "Documentation Service",
        "port": 8003,
        "description": "This service - comprehensive internal documentation for administrators.",
        "framework": "FastAPI + Uvicorn",
        "database": "None (stateless)",
        "key_features": [
            "Service architecture overview",
            "API endpoint documentation",
            "Database schema reference",
            "Configuration guide",
            "Client documentation"
        ]
    },
    "database": {
        "name": "PostgreSQL Database",
        "port": 5432,
        "description": "Primary data store for all user data, portfolio holdings, and analytics.",
        "framework": "PostgreSQL 15 Alpine",
        "database": "wealthos",
        "key_features": [
            "ACID compliant",
            "Health checks enabled",
            "Persistent volume storage",
            "User, portfolio, and analytics data"
        ]
    }
}

CLIENTS = {
    "desktop_webapp": {
        "name": "Desktop Web Application",
        "type": "Web Browser",
        "description": "Full-featured wealth management dashboard accessed via desktop browsers.",
        "supported_browsers": ["Chrome", "Firefox", "Safari", "Edge"],
        "features": [
            "Full portfolio management",
            "Real estate & liability tracking",
            "AI-powered insights",
            "Admin panel access",
            "Charts and visualizations"
        ],
        "base_url": "http://34.225.162.147:8000"
    },
    "mobile_webapp": {
        "name": "Mobile Web Application",
        "type": "Mobile Browser",
        "description": "Responsive web app optimized for mobile browsers on iPhone and Android.",
        "supported_devices": ["iPhone (all versions)", "Android phones", "Tablets"],
        "features": [
            "Touch-optimized interface",
            "Bottom navigation",
            "Full-screen modals",
            "Responsive tables",
            "44px touch targets"
        ],
        "base_url": "http://34.225.162.147:8000"
    },
    "ios_app": {
        "name": "WealthOS iOS App",
        "type": "Native iOS Application",
        "description": "Native SwiftUI application for iPhone with offline capabilities.",
        "supported_devices": ["iPhone 14+", "iPhone 15", "iPhone 16"],
        "features": [
            "Native SwiftUI interface",
            "Portfolio tracking",
            "Cash flow management (Income/Expenses)",
            "Stock analysis integration",
            "Push notifications (planned)"
        ],
        "repository": "wealthOS-ios",
        "framework": "SwiftUI + Xcode 16"
    }
}

ENVIRONMENT_VARIABLES = [
    {"name": "ANTHROPIC_API_KEY", "required": True, "description": "API key for Claude AI analysis", "default": "None", "example": "sk-ant-..."},
    {"name": "FINNHUB_API_KEY", "required": True, "description": "API key for stock market data", "default": "None", "example": "c..."},
    {"name": "DATABASE_URL", "required": False, "description": "PostgreSQL connection string", "default": "sqlite:///stocks.db", "example": "postgresql://user:pass@host:5432/db"},
    {"name": "SECRET_KEY", "required": False, "description": "Session encryption key", "default": "Auto-generated", "example": "your-secret-key-here"},
    {"name": "GOOGLE_CLIENT_ID", "required": False, "description": "Google OAuth 2.0 client ID", "default": "None", "example": "xxx.apps.googleusercontent.com"},
    {"name": "GOOGLE_CLIENT_SECRET", "required": False, "description": "Google OAuth 2.0 client secret", "default": "None", "example": "GOCSPX-..."},
    {"name": "SENDGRID_API_KEY", "required": False, "description": "SendGrid API key for emails", "default": "None", "example": "SG...."},
    {"name": "BASE_URL", "required": False, "description": "Application base URL", "default": "http://localhost:8000", "example": "http://34.225.162.147:8000"},
    {"name": "ANALYST_AGENT_URL", "required": False, "description": "Analyst Agent service URL", "default": "http://localhost:8001", "example": "http://analyst-agent:8001"},
    {"name": "OPPORTUNITY_ANALYZER_URL", "required": False, "description": "Opportunity Analyzer URL", "default": "http://opportunity-analyzer:8002", "example": "http://opportunity-analyzer:8002"},
]

DATABASE_SCHEMA = {
    "users": {
        "description": "User accounts and authentication",
        "columns": [
            ("id", "INTEGER", "Primary key, auto-increment"),
            ("username", "TEXT", "Unique username"),
            ("email", "TEXT", "Unique email address"),
            ("display_name", "TEXT", "Display name"),
            ("password_hash", "TEXT", "bcrypt hashed password"),
            ("role", "TEXT", "user or admin"),
            ("google_id", "TEXT", "Google OAuth ID"),
            ("avatar_url", "TEXT", "Profile picture URL"),
            ("email_verified", "BOOLEAN", "Email verification status"),
            ("is_active", "BOOLEAN", "Account active status"),
            ("verification_token", "TEXT", "Email verification token"),
            ("reset_token", "TEXT", "Password reset token"),
            ("last_login", "TIMESTAMP", "Last login time"),
            ("created_at", "TIMESTAMP", "Account creation time"),
        ]
    },
    "sessions": {
        "description": "User session tokens",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("token", "TEXT", "Unique session token"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("expires_at", "TIMESTAMP", "Session expiry"),
            ("created_at", "TIMESTAMP", "Session creation"),
        ]
    },
    "portfolio": {
        "description": "Stock and crypto holdings",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("symbol", "TEXT", "Stock/crypto symbol"),
            ("name", "TEXT", "Company/asset name"),
            ("exchange", "TEXT", "Exchange code (US, TLV, CRYPTO)"),
            ("quantity", "REAL", "Number of shares"),
            ("purchase_price", "REAL", "Price per share at purchase"),
            ("category_id", "INTEGER", "FK to portfolio_categories"),
            ("custom_dividend_yield", "REAL", "Override dividend yield"),
            ("tax_exempt", "BOOLEAN", "Tax exemption flag"),
            ("pe_ratio", "REAL", "Cached P/E ratio"),
            ("ps_ratio", "REAL", "Cached P/S ratio"),
            ("added_at", "TIMESTAMP", "Date added"),
        ]
    },
    "portfolio_categories": {
        "description": "Portfolio organization categories",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("name", "TEXT", "Category name"),
            ("color", "TEXT", "Hex color code"),
            ("icon", "TEXT", "Icon name"),
            ("sort_order", "INTEGER", "Display order"),
        ],
        "defaults": ["Long Term", "Speculative", "Crypto", "Kids", "Cash"]
    },
    "real_estate": {
        "description": "Real estate properties",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("name", "TEXT", "Property name"),
            ("address", "TEXT", "Property address"),
            ("property_type", "TEXT", "Type (house, apartment, etc.)"),
            ("purchase_price", "REAL", "Purchase price"),
            ("purchase_date", "DATE", "Date purchased"),
            ("current_value", "REAL", "Current market value"),
            ("value_updated_at", "TIMESTAMP", "Last valuation date"),
            ("notes", "TEXT", "Property notes"),
            ("tax_exempt", "BOOLEAN", "Tax exemption flag"),
        ]
    },
    "liabilities": {
        "description": "Debts and liabilities",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("name", "TEXT", "Liability name"),
            ("liability_type", "TEXT", "Type (mortgage, loan, etc.)"),
            ("original_amount", "REAL", "Original principal"),
            ("current_balance", "REAL", "Current balance"),
            ("interest_rate", "REAL", "Interest rate %"),
            ("monthly_payment", "REAL", "Monthly payment"),
            ("start_date", "DATE", "Loan start date"),
            ("end_date", "DATE", "Loan end date"),
            ("lender", "TEXT", "Lender name"),
            ("linked_asset_type", "TEXT", "Linked asset type (real_estate)"),
            ("linked_asset_id", "INTEGER", "Linked asset ID"),
        ]
    },
    "income_sources": {
        "description": "Income sources and recurring payments",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("name", "TEXT", "Income source name"),
            ("income_type", "TEXT", "Type (salary, dividend, etc.)"),
            ("amount", "REAL", "Amount per period"),
            ("frequency", "TEXT", "monthly, annual, weekly, daily"),
            ("is_active", "BOOLEAN", "Active status"),
            ("start_date", "DATE", "Start date"),
            ("end_date", "DATE", "End date (if applicable)"),
            ("source_details", "TEXT", "Source details"),
        ]
    },
    "expenses": {
        "description": "Recurring expenses",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("name", "TEXT", "Expense name"),
            ("expense_type", "TEXT", "Type"),
            ("category", "TEXT", "Category"),
            ("amount", "REAL", "Amount per period"),
            ("frequency", "TEXT", "monthly, annual, etc."),
            ("is_active", "BOOLEAN", "Active status"),
        ]
    },
    "rsu_grants": {
        "description": "Restricted Stock Unit grants",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("company_symbol", "TEXT", "Company stock symbol"),
            ("company_name", "TEXT", "Company name"),
            ("grant_date", "DATE", "Grant date"),
            ("total_shares", "INTEGER", "Total shares granted"),
            ("vested_shares", "INTEGER", "Shares vested"),
            ("cliff_months", "INTEGER", "Cliff period (default: 12)"),
            ("vesting_months", "INTEGER", "Total vesting period (default: 48)"),
            ("vesting_frequency", "TEXT", "monthly, quarterly, annual"),
            ("grant_price", "REAL", "Price at grant"),
            ("tax_treatment", "TEXT", "102_capital, etc."),
        ]
    },
    "stock_options": {
        "description": "Stock option grants",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("company_symbol", "TEXT", "Company stock symbol"),
            ("company_name", "TEXT", "Company name"),
            ("grant_date", "DATE", "Grant date"),
            ("total_options", "INTEGER", "Total options granted"),
            ("exercised_options", "INTEGER", "Options exercised"),
            ("strike_price", "REAL", "Strike price"),
            ("expiration_date", "DATE", "Expiration date"),
            ("cliff_months", "INTEGER", "Cliff period"),
            ("vesting_months", "INTEGER", "Total vesting period"),
        ]
    },
    "journal_entries": {
        "description": "Investment decision journal",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("entry_type", "TEXT", "Type of entry"),
            ("title", "TEXT", "Entry title"),
            ("content", "TEXT", "Entry content"),
            ("related_symbol", "TEXT", "Related stock symbol"),
            ("decision_reasoning", "TEXT", "Decision reasoning"),
            ("expected_outcome", "TEXT", "Expected outcome"),
            ("actual_outcome", "TEXT", "Actual outcome"),
            ("outcome_updated_at", "TIMESTAMP", "Outcome update time"),
        ]
    },
    "stock_analyses": {
        "description": "Cached AI stock analyses (HTML)",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("ticker", "TEXT", "Stock symbol"),
            ("analysis_html", "TEXT", "HTML analysis content"),
            ("created_at", "TIMESTAMP", "Creation time"),
            ("updated_at", "TIMESTAMP", "Last update"),
        ]
    },
    "stock_analyses_json": {
        "description": "Cached AI stock analyses (JSON for iOS)",
        "columns": [
            ("id", "INTEGER", "Primary key"),
            ("user_id", "INTEGER", "FK to users.id"),
            ("ticker", "TEXT", "Stock symbol"),
            ("analysis_json", "TEXT", "JSON analysis data"),
            ("created_at", "TIMESTAMP", "Creation time"),
            ("updated_at", "TIMESTAMP", "Last update"),
        ]
    },
    "app_config": {
        "description": "Application configuration",
        "columns": [
            ("key", "TEXT", "Primary key - config key"),
            ("value", "TEXT", "Config value"),
            ("description", "TEXT", "Description"),
            ("updated_at", "TIMESTAMP", "Last update"),
        ],
        "defaults": ["analyst_ai_enabled: 0/1"]
    }
}

API_ENDPOINTS = {
    "main_app": {
        "base_url": "http://34.225.162.147:8000",
        "authentication": {
            "POST /auth/login": "Login with username/password",
            "POST /auth/register": "Register new user",
            "POST /auth/logout": "Logout current session",
            "GET /auth/google": "Initiate Google OAuth",
            "GET /auth/google/callback": "Google OAuth callback",
            "POST /auth/forgot-password": "Request password reset",
            "POST /auth/reset-password/{token}": "Reset password",
        },
        "portfolio": {
            "GET /api/portfolio": "Get all holdings",
            "POST /api/portfolio": "Add new holding",
            "PUT /api/portfolio/{id}": "Update holding",
            "DELETE /api/portfolio/{id}": "Delete holding",
            "POST /api/portfolio/refresh": "Refresh all prices",
            "POST /api/portfolio/analyze": "AI analyze portfolio",
            "GET /api/portfolio/summary": "Get portfolio summary",
            "POST /api/portfolio/bulk-import": "Bulk import from Excel",
        },
        "real_estate": {
            "GET /api/real-estate": "Get all properties",
            "POST /api/real-estate": "Add property",
            "PUT /api/real-estate/{id}": "Update property",
            "DELETE /api/real-estate/{id}": "Delete property",
        },
        "liabilities": {
            "GET /api/liabilities": "Get all liabilities",
            "POST /api/liabilities": "Add liability",
            "PUT /api/liabilities/{id}": "Update liability",
            "DELETE /api/liabilities/{id}": "Delete liability",
        },
        "income": {
            "GET /api/income": "Get income sources",
            "POST /api/income": "Add income source",
            "PUT /api/income/{id}": "Update income",
            "DELETE /api/income/{id}": "Delete income",
        },
        "expenses": {
            "GET /api/expenses": "Get expenses",
            "POST /api/expenses": "Add expense",
            "PUT /api/expenses/{id}": "Update expense",
            "DELETE /api/expenses/{id}": "Delete expense",
        },
        "employee_equity": {
            "GET /api/rsu": "Get RSU grants",
            "POST /api/rsu": "Add RSU grant",
            "PUT /api/rsu/{id}": "Update RSU",
            "DELETE /api/rsu/{id}": "Delete RSU",
            "GET /api/options": "Get stock options",
            "POST /api/options": "Add options",
            "PUT /api/options/{id}": "Update options",
            "DELETE /api/options/{id}": "Delete options",
        },
        "ai_analysis": {
            "GET /api/insights": "Get AI portfolio insights",
            "POST /api/ask": "Ask AI question about portfolio",
            "GET /api/analyst/analyze/{ticker}": "Get cached stock analysis",
            "POST /api/analyst/analyze": "Trigger new analysis",
            "GET /api/analyst/estimate/{ticker}": "Estimate analysis cost",
        },
        "admin": {
            "POST /api/admin/query": "Execute SQL query",
            "GET /api/admin/schema": "Get database schema",
            "GET /api/admin/users": "List all users",
            "POST /api/admin/shadow/{user_id}": "Impersonate user",
            "GET /api/admin/ai-config": "Get AI configuration",
            "POST /api/admin/ai-config": "Update AI configuration",
        }
    },
    "opportunity_analyzer": {
        "base_url": "http://34.225.162.147:8002",
        "endpoints": {
            "GET /": "Service info and overview page",
            "GET /health": "Health check",
            "GET /benchmarks": "Get market benchmark valuations (S&P 500, NASDAQ, Dow, Peer ETFs)",
            "GET /analyze/{symbol}": "Full stock analysis with multi-factor scoring (JSON via API, HTML in browser)",
            "POST /analyze/batch": "Batch analyze multiple stocks (max 100 symbols)",
            "GET /analyze/batch/ui": "Interactive batch analysis UI",
            "POST /clear-cache": "Clear benchmark cache (1h TTL)",
            "GET /market-status": "Current US market session (pre-market, regular, post-market, closed)",
            "GET /extended-hours/{symbol}": "Pre/post market data for single stock",
            "POST /extended-hours/portfolio": "Pre/post market data for multiple stocks",
        }
    },
    "analyst_agent": {
        "base_url": "http://34.225.162.147:8001",
        "endpoints": {
            "POST /analyze": "Analyze stock fundamentals",
            "GET /health": "Health check",
            "GET /estimate/{ticker}": "Estimate analysis cost",
            "POST /approve/{token}": "Approve analysis",
            "GET /execute/{token}": "Execute approved analysis",
            "GET /token-usage": "Get token usage stats",
            "GET /config": "Get AI configuration",
            "POST /config": "Update AI configuration",
            "GET /compare/{t1}/{t2}": "Compare two stocks",
        }
    },
    "portfolio_advisor": {
        "base_url": "http://34.225.162.147:8004",
        "endpoints": {
            "POST /analyze": "Analyze portfolio and get AI stock recommendations",
            "GET /analyze/ui": "Interactive web UI for portfolio analysis",
            "GET /health": "Health check",
        }
    }
}

AI_CONFIGURATION = {
    "default_model": "claude-sonnet-4-20250514",
    "available_models": [
        {"id": "claude-sonnet-4-20250514", "name": "Claude Sonnet 4", "cost_per_1k_input": 0.003, "cost_per_1k_output": 0.015},
        {"id": "claude-opus-4-20250514", "name": "Claude Opus 4", "cost_per_1k_input": 0.015, "cost_per_1k_output": 0.075},
        {"id": "claude-3-5-haiku-20241022", "name": "Claude Haiku 3.5", "cost_per_1k_input": 0.0008, "cost_per_1k_output": 0.004},
    ],
    "max_cost_per_request": 2.00,
    "max_tokens": 16000,
    "analysis_features": [
        "8 quarters of financial data analysis",
        "Fiscal year normalization",
        "Revenue and net income trends",
        "Growth rate calculations",
        "Analyst recommendations integration",
        "Web search for latest earnings"
    ]
}

# ============================================================================
# CSS STYLES (Dark Mode)
# ============================================================================

CSS_STYLES = """
* {
    margin: 0;
    padding: 0;
    box-sizing: border-box;
}

:root {
    --bg-primary: #0f0f1a;
    --bg-secondary: #1a1a2e;
    --bg-tertiary: #252540;
    --text-primary: #e2e8f0;
    --text-secondary: #94a3b8;
    --text-muted: #64748b;
    --accent: #7c5cff;
    --accent-light: #9d85ff;
    --success: #10b981;
    --warning: #fbbf24;
    --error: #ef4444;
    --border: rgba(255,255,255,0.1);
}

body {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Inter', sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    line-height: 1.6;
    min-height: 100vh;
}

.container {
    max-width: 1400px;
    margin: 0 auto;
    padding: 2rem;
}

/* Navigation */
.nav {
    position: fixed;
    top: 0;
    left: 0;
    width: 280px;
    height: 100vh;
    background: var(--bg-secondary);
    border-right: 1px solid var(--border);
    padding: 2rem 1rem;
    overflow-y: auto;
    z-index: 100;
}

.nav-logo {
    font-size: 1.5rem;
    font-weight: 800;
    color: var(--accent);
    margin-bottom: 0.5rem;
}

.nav-subtitle {
    font-size: 0.75rem;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.1em;
    margin-bottom: 2rem;
}

.nav-section {
    margin-bottom: 1.5rem;
}

.nav-section-title {
    font-size: 0.7rem;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.1em;
    margin-bottom: 0.75rem;
    padding-left: 0.75rem;
}

.nav-link {
    display: block;
    padding: 0.625rem 0.75rem;
    color: var(--text-secondary);
    text-decoration: none;
    border-radius: 0.5rem;
    font-size: 0.875rem;
    transition: all 0.2s;
}

.nav-link:hover {
    background: var(--bg-tertiary);
    color: var(--text-primary);
}

.nav-link.active {
    background: var(--accent);
    color: white;
}

/* Main Content */
.main {
    margin-left: 280px;
    padding: 2rem 3rem;
}

/* Header */
.header {
    margin-bottom: 3rem;
    padding-bottom: 2rem;
    border-bottom: 1px solid var(--border);
}

.header h1 {
    font-size: 2.5rem;
    font-weight: 800;
    margin-bottom: 0.5rem;
}

.header p {
    color: var(--text-secondary);
    font-size: 1.125rem;
}

/* Sections */
.section {
    margin-bottom: 3rem;
}

.section-title {
    font-size: 1.5rem;
    font-weight: 700;
    margin-bottom: 1.5rem;
    color: var(--text-primary);
    display: flex;
    align-items: center;
    gap: 0.75rem;
}

.section-title::before {
    content: '';
    width: 4px;
    height: 24px;
    background: var(--accent);
    border-radius: 2px;
}

/* Cards */
.card {
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: 1rem;
    padding: 1.5rem;
    margin-bottom: 1rem;
}

.card-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 1rem;
}

.card-title {
    font-size: 1.125rem;
    font-weight: 600;
}

.card-badge {
    padding: 0.25rem 0.75rem;
    border-radius: 9999px;
    font-size: 0.75rem;
    font-weight: 600;
}

.badge-port {
    background: var(--accent);
    color: white;
}

.badge-required {
    background: var(--error);
    color: white;
}

.badge-optional {
    background: var(--text-muted);
    color: white;
}

.card-description {
    color: var(--text-secondary);
    margin-bottom: 1rem;
}

.card-features {
    list-style: none;
}

.card-features li {
    padding: 0.375rem 0;
    padding-left: 1.5rem;
    position: relative;
    color: var(--text-secondary);
    font-size: 0.875rem;
}

.card-features li::before {
    content: '\\2713';
    position: absolute;
    left: 0;
    color: var(--success);
}

/* Grid */
.grid {
    display: grid;
    gap: 1rem;
}

.grid-2 {
    grid-template-columns: repeat(2, 1fr);
}

.grid-3 {
    grid-template-columns: repeat(3, 1fr);
}

@media (max-width: 1200px) {
    .grid-3 { grid-template-columns: repeat(2, 1fr); }
}

@media (max-width: 900px) {
    .grid-2, .grid-3 { grid-template-columns: 1fr; }
}

/* Tables */
.table-wrapper {
    overflow-x: auto;
    border-radius: 0.75rem;
    border: 1px solid var(--border);
}

table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.875rem;
}

th {
    background: var(--bg-tertiary);
    padding: 1rem;
    text-align: left;
    font-weight: 600;
    color: var(--text-secondary);
    text-transform: uppercase;
    font-size: 0.75rem;
    letter-spacing: 0.05em;
}

td {
    padding: 1rem;
    border-top: 1px solid var(--border);
    color: var(--text-primary);
}

tr:hover td {
    background: rgba(124, 92, 255, 0.05);
}

/* Code */
code {
    background: var(--bg-tertiary);
    padding: 0.125rem 0.375rem;
    border-radius: 0.25rem;
    font-family: 'SF Mono', 'Consolas', monospace;
    font-size: 0.875em;
    color: var(--accent-light);
}

pre {
    background: var(--bg-tertiary);
    padding: 1rem;
    border-radius: 0.5rem;
    overflow-x: auto;
    font-family: 'SF Mono', 'Consolas', monospace;
    font-size: 0.875rem;
    line-height: 1.5;
    margin: 1rem 0;
}

/* API Endpoint */
.endpoint {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.75rem 1rem;
    background: var(--bg-tertiary);
    border-radius: 0.5rem;
    margin-bottom: 0.5rem;
}

.endpoint-method {
    padding: 0.25rem 0.5rem;
    border-radius: 0.25rem;
    font-size: 0.75rem;
    font-weight: 700;
    min-width: 60px;
    text-align: center;
}

.method-get { background: #059669; color: white; }
.method-post { background: #2563eb; color: white; }
.method-put { background: #d97706; color: white; }
.method-delete { background: #dc2626; color: white; }

.endpoint-path {
    font-family: 'SF Mono', 'Consolas', monospace;
    color: var(--text-primary);
}

.endpoint-desc {
    color: var(--text-muted);
    font-size: 0.875rem;
    margin-left: auto;
}

/* Architecture Diagram */
.architecture {
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: 1rem;
    padding: 2rem;
    font-family: 'SF Mono', 'Consolas', monospace;
    font-size: 0.8rem;
    line-height: 1.4;
    overflow-x: auto;
    white-space: pre;
}

/* Database Schema */
.schema-table {
    margin-bottom: 2rem;
}

.schema-name {
    font-size: 1rem;
    font-weight: 600;
    color: var(--accent);
    margin-bottom: 0.5rem;
}

.schema-desc {
    color: var(--text-muted);
    font-size: 0.875rem;
    margin-bottom: 1rem;
}

/* Credentials Box */
.credentials-box {
    background: linear-gradient(135deg, rgba(124, 92, 255, 0.1) 0%, rgba(16, 185, 129, 0.1) 100%);
    border: 1px solid var(--accent);
    border-radius: 0.75rem;
    padding: 1.5rem;
    margin: 1rem 0;
}

.credentials-title {
    font-weight: 600;
    margin-bottom: 1rem;
    color: var(--accent);
}

.credentials-item {
    display: flex;
    gap: 1rem;
    padding: 0.5rem 0;
}

.credentials-label {
    color: var(--text-muted);
    min-width: 120px;
}

.credentials-value {
    font-family: 'SF Mono', 'Consolas', monospace;
    color: var(--text-primary);
}

/* Responsive Nav */
@media (max-width: 768px) {
    .nav {
        width: 100%;
        height: auto;
        position: relative;
        padding: 1rem;
    }
    .main {
        margin-left: 0;
        padding: 1rem;
    }
}
"""

# ============================================================================
# HTML TEMPLATES
# ============================================================================

def render_nav():
    return """
    <nav class="nav">
        <div class="nav-logo">WealthOS</div>
        <div class="nav-subtitle">Admin Documentation</div>

        <div class="nav-section">
            <div class="nav-section-title">Overview</div>
            <a href="/" class="nav-link">Home</a>
            <a href="/architecture" class="nav-link">Architecture</a>
        </div>

        <div class="nav-section">
            <div class="nav-section-title">Services</div>
            <a href="/services" class="nav-link">All Services</a>
            <a href="/services/main-app" class="nav-link">Main Application</a>
            <a href="/services/opportunity-analyzer" class="nav-link">Opportunity Analyzer</a>
            <a href="/services/analyst-agent" class="nav-link">Analyst Agent</a>
            <a href="/services/portfolio-advisor" class="nav-link">Portfolio Advisor</a>
            <a href="/services/database" class="nav-link">Database</a>
        </div>

        <div class="nav-section">
            <div class="nav-section-title">Clients</div>
            <a href="/clients" class="nav-link">All Clients</a>
            <a href="/clients/desktop" class="nav-link">Desktop Web App</a>
            <a href="/clients/mobile" class="nav-link">Mobile Web App</a>
            <a href="/clients/ios" class="nav-link">iOS App</a>
        </div>

        <div class="nav-section">
            <div class="nav-section-title">Reference</div>
            <a href="/api" class="nav-link">API Endpoints</a>
            <a href="/database" class="nav-link">Database Schema</a>
            <a href="/configuration" class="nav-link">Configuration</a>
            <a href="/ai" class="nav-link">AI Configuration</a>
        </div>

        <div class="nav-section">
            <div class="nav-section-title">Access</div>
            <a href="/credentials" class="nav-link">Credentials</a>
            <a href="/urls" class="nav-link">URLs & Ports</a>
        </div>
    </nav>
    """

def render_page(title: str, content: str, active_nav: str = "") -> str:
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title} - WealthOS Documentation</title>
    <style>{CSS_STYLES}</style>
</head>
<body>
    {render_nav()}
    <main class="main">
        {content}
    </main>
</body>
</html>
    """

# ============================================================================
# ENDPOINTS
# ============================================================================

@app.get("/", response_class=HTMLResponse)
async def home():
    content = f"""
    <div class="header">
        <h1>WealthOS Documentation</h1>
        <p>Comprehensive internal documentation for the wealthOS wealth management platform</p>
    </div>

    <div class="section">
        <h2 class="section-title">Quick Overview</h2>
        <div class="grid grid-3">
            <div class="card">
                <div class="card-title">5 Services</div>
                <div class="card-description">Microservices architecture with FastAPI</div>
            </div>
            <div class="card">
                <div class="card-title">3 Client Types</div>
                <div class="card-description">Desktop, Mobile Web, iOS Native</div>
            </div>
            <div class="card">
                <div class="card-title">130+ API Endpoints</div>
                <div class="card-description">RESTful APIs across all services</div>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Services</h2>
        <div class="grid grid-2">
            {"".join(f'''
            <div class="card">
                <div class="card-header">
                    <div class="card-title">{s["name"]}</div>
                    <span class="card-badge badge-port">Port {s["port"]}</span>
                </div>
                <div class="card-description">{s["description"]}</div>
            </div>
            ''' for s in SERVICES.values())}
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Quick Access</h2>
        <div class="credentials-box">
            <div class="credentials-title">Production URLs</div>
            <div class="credentials-item">
                <span class="credentials-label">Main App:</span>
                <span class="credentials-value">http://34.225.162.147:8000</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Opportunity Analyzer:</span>
                <span class="credentials-value">http://34.225.162.147:8002</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Documentation:</span>
                <span class="credentials-value">http://34.225.162.147:8003</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Last Updated</h2>
        <p style="color: var(--text-muted);">{datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
    </div>
    """
    return render_page("Home", content)


@app.get("/architecture", response_class=HTMLResponse)
async def architecture():
    content = """
    <div class="header">
        <h1>System Architecture</h1>
        <p>Overview of how all services connect and communicate</p>
    </div>

    <div class="section">
        <h2 class="section-title">Architecture Diagram</h2>
        <div class="architecture">
                                    +------------------+
                                    |    CLIENTS       |
                                    +------------------+
                                    |                  |
                    +---------------+------------------+---------------+
                    |               |                  |               |
                    v               v                  v               v
            +-------------+  +-------------+  +---------------+  +----------+
            | Desktop Web |  | Mobile Web  |  | iOS Native    |  | Admin    |
            | (Chrome)    |  | (Safari)    |  | (SwiftUI)     |  | Panel    |
            +-------------+  +-------------+  +---------------+  +----------+
                    |               |                  |               |
                    +---------------+------------------+---------------+
                                    |
                                    v
                    +-------------------------------+
                    |     NGINX / Load Balancer     |
                    |        (Port 80/443)          |
                    +-------------------------------+
                                    |
            +-----------------------+-----------------------+
            |                       |                       |
            v                       v                       v
    +---------------+     +------------------+     +------------------+
    |  Main App     |     | Opportunity      |     | Documentation    |
    |  (Port 8000)  |     | Analyzer (8002)  |     | (Port 8003)      |
    |               |     |                  |     |                  |
    | - Portfolio   |     | - P/E Analysis   |     | - Admin Docs     |
    | - Real Estate |     | - P/S Analysis   |     | - API Reference  |
    | - Liabilities |     | - Benchmarks     |     | - DB Schema      |
    | - Income      |     | - Scoring        |     |                  |
    | - Expenses    |     +------------------+     +------------------+
    | - Equity      |              |
    | - Journal     |              |
    | - Admin       |              |
    +---------------+              |
            |                      |
            v                      v
    +---------------+     +------------------+
    | Analyst Agent |     |   Finnhub API    |
    | (Port 8001)   |     |   yfinance       |
    |               |     +------------------+
    | - AI Analysis |
    | - Claude API  |
    +---------------+
            |
            v
    +---------------+
    | Anthropic API |
    | (Claude)      |
    +---------------+

            |
            v
    +-------------------------------+
    |     PostgreSQL Database       |
    |         (Port 5432)           |
    |                               |
    |  - users, sessions            |
    |  - portfolio, categories      |
    |  - real_estate, liabilities   |
    |  - income, expenses           |
    |  - rsu_grants, stock_options  |
    |  - journal_entries            |
    |  - stock_analyses             |
    |  - app_config                 |
    +-------------------------------+
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Data Flow</h2>
        <div class="card">
            <div class="card-title">User Authentication Flow</div>
            <pre>
1. User accesses Main App (8000)
2. Submits credentials via /auth/login
3. Password verified against bcrypt hash
4. Session token created and stored in DB
5. Cookie set with session token
6. All subsequent requests include session cookie
7. Session validated on each API call
            </pre>
        </div>

        <div class="card">
            <div class="card-title">Stock Analysis Flow</div>
            <pre>
1. User requests analysis for AAPL
2. Main App calls Analyst Agent (8001)
3. Analyst Agent estimates cost
4. User approves cost
5. Analyst Agent:
   - Fetches data from Finnhub/yfinance
   - Sends to Claude API for analysis
   - Streams response back
6. Analysis cached in stock_analyses table
7. HTML/JSON returned to client
            </pre>
        </div>

        <div class="card">
            <div class="card-title">Portfolio Price Refresh Flow</div>
            <pre>
1. User triggers refresh or DataFetcher runs
2. For each holding:
   - Fetch price from yfinance
   - Update stock_history table
3. Calculate total portfolio value
4. Create portfolio_snapshot
5. Update UI with new values
            </pre>
        </div>
    </div>
    """
    return render_page("Architecture", content)


@app.get("/services", response_class=HTMLResponse)
async def services():
    cards = ""
    for key, service in SERVICES.items():
        features = "".join(f"<li>{f}</li>" for f in service.get("key_features", []))
        cards += f"""
        <div class="card">
            <div class="card-header">
                <div class="card-title">{service["name"]}</div>
                <span class="card-badge badge-port">Port {service["port"]}</span>
            </div>
            <div class="card-description">{service["description"]}</div>
            <div style="margin-bottom: 1rem;">
                <code>Framework: {service["framework"]}</code><br>
                <code>Database: {service["database"]}</code>
            </div>
            <ul class="card-features">{features}</ul>
        </div>
        """

    content = f"""
    <div class="header">
        <h1>Services</h1>
        <p>All microservices that make up the wealthOS platform</p>
    </div>

    <div class="section">
        <div class="grid grid-2">
            {cards}
        </div>
    </div>
    """
    return render_page("Services", content)


@app.get("/clients", response_class=HTMLResponse)
async def clients():
    cards = ""
    for key, client in CLIENTS.items():
        features = "".join(f"<li>{f}</li>" for f in client.get("features", []))
        cards += f"""
        <div class="card">
            <div class="card-header">
                <div class="card-title">{client["name"]}</div>
                <span class="card-badge badge-port">{client["type"]}</span>
            </div>
            <div class="card-description">{client["description"]}</div>
            <ul class="card-features">{features}</ul>
        </div>
        """

    content = f"""
    <div class="header">
        <h1>Client Applications</h1>
        <p>All client types that connect to wealthOS</p>
    </div>

    <div class="section">
        <div class="grid grid-3">
            {cards}
        </div>
    </div>
    """
    return render_page("Clients", content)


@app.get("/api", response_class=HTMLResponse)
async def api_docs():
    sections = ""

    for service_key, service_data in API_ENDPOINTS.items():
        base_url = service_data.get("base_url", "")
        sections += f"""
        <div class="section">
            <h2 class="section-title">{service_key.replace('_', ' ').title()}</h2>
            <p style="color: var(--text-muted); margin-bottom: 1rem;">Base URL: <code>{base_url}</code></p>
        """

        # Handle different structures
        if "endpoints" in service_data:
            endpoints = service_data["endpoints"]
            for path, desc in endpoints.items():
                method = path.split()[0]
                route = path.split()[1]
                method_class = f"method-{method.lower()}"
                sections += f"""
                <div class="endpoint">
                    <span class="endpoint-method {method_class}">{method}</span>
                    <span class="endpoint-path">{route}</span>
                    <span class="endpoint-desc">{desc}</span>
                </div>
                """
        else:
            for category, endpoints in service_data.items():
                if category == "base_url":
                    continue
                sections += f"""
                <div class="card" style="margin-bottom: 1.5rem;">
                    <div class="card-title" style="margin-bottom: 1rem;">{category.replace('_', ' ').title()}</div>
                """
                for path, desc in endpoints.items():
                    method = path.split()[0]
                    route = path.split()[1]
                    method_class = f"method-{method.lower()}"
                    sections += f"""
                    <div class="endpoint">
                        <span class="endpoint-method {method_class}">{method}</span>
                        <span class="endpoint-path">{route}</span>
                        <span class="endpoint-desc">{desc}</span>
                    </div>
                    """
                sections += "</div>"

        sections += "</div>"

    content = f"""
    <div class="header">
        <h1>API Reference</h1>
        <p>Complete API endpoint documentation for all services</p>
    </div>
    {sections}
    """
    return render_page("API Reference", content)


@app.get("/database", response_class=HTMLResponse)
async def database_docs():
    tables = ""
    for table_name, table_data in DATABASE_SCHEMA.items():
        columns = ""
        for col in table_data.get("columns", []):
            columns += f"""
            <tr>
                <td><code>{col[0]}</code></td>
                <td>{col[1]}</td>
                <td style="color: var(--text-muted);">{col[2]}</td>
            </tr>
            """

        defaults = ""
        if "defaults" in table_data:
            defaults = f"<p style='color: var(--text-muted); margin-top: 0.5rem;'>Defaults: {', '.join(table_data['defaults'])}</p>"

        tables += f"""
        <div class="schema-table">
            <div class="schema-name">{table_name}</div>
            <div class="schema-desc">{table_data.get("description", "")}</div>
            <div class="table-wrapper">
                <table>
                    <thead>
                        <tr>
                            <th>Column</th>
                            <th>Type</th>
                            <th>Description</th>
                        </tr>
                    </thead>
                    <tbody>
                        {columns}
                    </tbody>
                </table>
            </div>
            {defaults}
        </div>
        """

    content = f"""
    <div class="header">
        <h1>Database Schema</h1>
        <p>Complete database structure and table definitions</p>
    </div>

    <div class="section">
        <h2 class="section-title">Connection Details</h2>
        <div class="credentials-box">
            <div class="credentials-title">PostgreSQL Connection</div>
            <div class="credentials-item">
                <span class="credentials-label">Host:</span>
                <span class="credentials-value">db (docker) / localhost (local)</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">5432</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Database:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Username:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Password:</span>
                <span class="credentials-value">wealthos_password</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Connection String:</span>
                <span class="credentials-value" style="font-size: 0.8rem;">postgresql://wealthos:wealthos_password@db:5432/wealthos</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Tables</h2>
        {tables}
    </div>
    """
    return render_page("Database Schema", content)


@app.get("/configuration", response_class=HTMLResponse)
async def configuration():
    env_rows = ""
    for env in ENVIRONMENT_VARIABLES:
        badge = "badge-required" if env["required"] else "badge-optional"
        badge_text = "Required" if env["required"] else "Optional"
        env_rows += f"""
        <tr>
            <td><code>{env["name"]}</code></td>
            <td><span class="card-badge {badge}">{badge_text}</span></td>
            <td>{env["description"]}</td>
            <td><code>{env["default"]}</code></td>
            <td style="color: var(--text-muted);"><code>{env["example"]}</code></td>
        </tr>
        """

    content = f"""
    <div class="header">
        <h1>Configuration</h1>
        <p>Environment variables and configuration options</p>
    </div>

    <div class="section">
        <h2 class="section-title">Environment Variables</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Variable</th>
                        <th>Required</th>
                        <th>Description</th>
                        <th>Default</th>
                        <th>Example</th>
                    </tr>
                </thead>
                <tbody>
                    {env_rows}
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Sample .env File</h2>
        <pre>
# Required
ANTHROPIC_API_KEY=sk-ant-your-key-here
FINNHUB_API_KEY=your-finnhub-key

# Database (uses SQLite if not set)
DATABASE_URL=postgresql://wealthos:wealthos_password@db:5432/wealthos

# Security
SECRET_KEY=your-secret-key-change-in-production

# Google OAuth (optional)
GOOGLE_CLIENT_ID=xxx.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-xxx

# Email (optional)
SENDGRID_API_KEY=SG.xxx

# URLs
BASE_URL=http://34.225.162.147:8000
ANALYST_AGENT_URL=http://analyst-agent:8001
OPPORTUNITY_ANALYZER_URL=http://opportunity-analyzer:8002
        </pre>
    </div>
    """
    return render_page("Configuration", content)


@app.get("/ai", response_class=HTMLResponse)
async def ai_config():
    models = ""
    for model in AI_CONFIGURATION["available_models"]:
        models += f"""
        <tr>
            <td><code>{model["id"]}</code></td>
            <td>{model["name"]}</td>
            <td>${model["cost_per_1k_input"]:.4f}</td>
            <td>${model["cost_per_1k_output"]:.4f}</td>
        </tr>
        """

    features = "".join(f"<li>{f}</li>" for f in AI_CONFIGURATION["analysis_features"])

    content = f"""
    <div class="header">
        <h1>AI Configuration</h1>
        <p>Claude AI model settings and capabilities</p>
    </div>

    <div class="section">
        <h2 class="section-title">Default Settings</h2>
        <div class="card">
            <div class="credentials-item">
                <span class="credentials-label">Default Model:</span>
                <span class="credentials-value">{AI_CONFIGURATION["default_model"]}</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Max Cost/Request:</span>
                <span class="credentials-value">${AI_CONFIGURATION["max_cost_per_request"]:.2f}</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Max Tokens:</span>
                <span class="credentials-value">{AI_CONFIGURATION["max_tokens"]:,}</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Available Models</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Model ID</th>
                        <th>Name</th>
                        <th>Input ($/1K)</th>
                        <th>Output ($/1K)</th>
                    </tr>
                </thead>
                <tbody>
                    {models}
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Analysis Features</h2>
        <div class="card">
            <ul class="card-features">
                {features}
            </ul>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Configuration Endpoints</h2>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/api/admin/ai-config</span>
            <span class="endpoint-desc">Get current AI configuration</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/api/admin/ai-config</span>
            <span class="endpoint-desc">Update AI configuration</span>
        </div>

        <h3 style="margin-top: 1.5rem; margin-bottom: 1rem;">Example: Update AI Model</h3>
        <pre>
curl -X POST http://34.225.162.147:8000/api/admin/ai-config \\
  -H "Content-Type: application/json" \\
  -H "Cookie: session_token=YOUR_SESSION" \\
  -d '{{
    "model": "claude-opus-4-20250514",
    "max_cost": 5.00,
    "max_tokens": 32000
  }}'
        </pre>
    </div>
    """
    return render_page("AI Configuration", content)


@app.get("/credentials", response_class=HTMLResponse)
async def credentials():
    content = """
    <div class="header">
        <h1>Credentials & Access</h1>
        <p>All access credentials for the wealthOS platform</p>
    </div>

    <div class="section">
        <h2 class="section-title">Database Access</h2>
        <div class="credentials-box">
            <div class="credentials-title">PostgreSQL (Production)</div>
            <div class="credentials-item">
                <span class="credentials-label">Host:</span>
                <span class="credentials-value">db (internal) / 34.225.162.147 (external)</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">5432</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Database:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Username:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Password:</span>
                <span class="credentials-value">wealthos_password</span>
            </div>
        </div>

        <h3 style="margin-top: 1.5rem; margin-bottom: 1rem;">Connection Commands</h3>
        <pre>
# Connect via psql (from EC2)
docker exec -it stock-dashboard_db_1 psql -U wealthos -d wealthos

# Connect via psql (external)
psql -h 34.225.162.147 -p 5432 -U wealthos -d wealthos

# Connection string
postgresql://wealthos:wealthos_password@db:5432/wealthos
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">Admin Panel Access</h2>
        <div class="credentials-box">
            <div class="credentials-title">Web Admin</div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value">http://34.225.162.147:8000/admin</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Access:</span>
                <span class="credentials-value">Requires admin role user</span>
            </div>
        </div>

        <h3 style="margin-top: 1.5rem; margin-bottom: 1rem;">Creating Admin User</h3>
        <pre>
# Via SQL (in admin panel or psql)
UPDATE users SET role = 'admin' WHERE username = 'your_username';
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">EC2 Server Access</h2>
        <div class="credentials-box">
            <div class="credentials-title">SSH Access</div>
            <div class="credentials-item">
                <span class="credentials-label">Host:</span>
                <span class="credentials-value">34.225.162.147</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">User:</span>
                <span class="credentials-value">ubuntu</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Key File:</span>
                <span class="credentials-value">~/Downloads/matan.pem</span>
            </div>
        </div>

        <h3 style="margin-top: 1.5rem; margin-bottom: 1rem;">SSH Command</h3>
        <pre>
ssh -i ~/Downloads/matan.pem ubuntu@34.225.162.147

# View logs
cd stock-dashboard && docker-compose logs -f

# Restart services
docker-compose down && docker-compose up -d
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">API Keys (Required)</h2>
        <div class="card">
            <div class="card-title">Anthropic API Key</div>
            <div class="card-description">Required for AI analysis features. Get from: https://console.anthropic.com/</div>
            <code>ANTHROPIC_API_KEY=sk-ant-...</code>
        </div>

        <div class="card">
            <div class="card-title">Finnhub API Key</div>
            <div class="card-description">Required for stock market data. Get from: https://finnhub.io/</div>
            <code>FINNHUB_API_KEY=c...</code>
        </div>
    </div>
    """
    return render_page("Credentials", content)


@app.get("/urls", response_class=HTMLResponse)
async def urls():
    content = """
    <div class="header">
        <h1>URLs & Ports</h1>
        <p>All service URLs and port mappings</p>
    </div>

    <div class="section">
        <h2 class="section-title">Production URLs</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Service</th>
                        <th>Port</th>
                        <th>URL</th>
                        <th>Health Check</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td>Main Application</td>
                        <td>8000</td>
                        <td><a href="http://34.225.162.147:8000" style="color: var(--accent);">http://34.225.162.147:8000</a></td>
                        <td><a href="http://34.225.162.147:8000/health" style="color: var(--accent);">/health</a></td>
                    </tr>
                    <tr>
                        <td>Analyst Agent</td>
                        <td>8001</td>
                        <td>http://34.225.162.147:8001 (internal)</td>
                        <td>/health</td>
                    </tr>
                    <tr>
                        <td>Opportunity Analyzer</td>
                        <td>8002</td>
                        <td><a href="http://34.225.162.147:8002" style="color: var(--accent);">http://34.225.162.147:8002</a></td>
                        <td><a href="http://34.225.162.147:8002/health" style="color: var(--accent);">/health</a></td>
                    </tr>
                    <tr>
                        <td>Documentation</td>
                        <td>8003</td>
                        <td><a href="http://34.225.162.147:8003" style="color: var(--accent);">http://34.225.162.147:8003</a></td>
                        <td><a href="http://34.225.162.147:8003/health" style="color: var(--accent);">/health</a></td>
                    </tr>
                    <tr>
                        <td>Portfolio Advisor</td>
                        <td>8004</td>
                        <td><a href="http://34.225.162.147:8004" style="color: var(--accent);">http://34.225.162.147:8004</a></td>
                        <td><a href="http://34.225.162.147:8004/health" style="color: var(--accent);">/health</a></td>
                    </tr>
                    <tr>
                        <td>PostgreSQL</td>
                        <td>5432</td>
                        <td>Internal only</td>
                        <td>pg_isready</td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Docker Internal URLs</h2>
        <p style="color: var(--text-muted); margin-bottom: 1rem;">Used for inter-service communication within Docker network</p>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Service</th>
                        <th>Internal URL</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td>Main App</td>
                        <td><code>http://app:8000</code></td>
                    </tr>
                    <tr>
                        <td>Analyst Agent</td>
                        <td><code>http://analyst-agent:8001</code></td>
                    </tr>
                    <tr>
                        <td>Opportunity Analyzer</td>
                        <td><code>http://opportunity-analyzer:8002</code></td>
                    </tr>
                    <tr>
                        <td>Portfolio Advisor</td>
                        <td><code>http://portfolio-advisor:8004</code></td>
                    </tr>
                    <tr>
                        <td>Database</td>
                        <td><code>postgresql://wealthos:wealthos_password@db:5432/wealthos</code></td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Key Pages</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">User Pages</div>
                <ul class="card-features">
                    <li><a href="http://34.225.162.147:8000/" style="color: var(--accent);">Dashboard</a> - /</li>
                    <li><a href="http://34.225.162.147:8000/portfolio" style="color: var(--accent);">Portfolio</a> - /portfolio</li>
                    <li><a href="http://34.225.162.147:8000/real-estate" style="color: var(--accent);">Real Estate</a> - /real-estate</li>
                    <li><a href="http://34.225.162.147:8000/liabilities" style="color: var(--accent);">Liabilities</a> - /liabilities</li>
                    <li><a href="http://34.225.162.147:8000/income" style="color: var(--accent);">Income</a> - /income</li>
                    <li><a href="http://34.225.162.147:8000/expenses" style="color: var(--accent);">Expenses</a> - /expenses</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Admin Pages</div>
                <ul class="card-features">
                    <li><a href="http://34.225.162.147:8000/admin" style="color: var(--accent);">Admin Panel</a> - /admin</li>
                    <li><a href="http://34.225.162.147:8000/settings" style="color: var(--accent);">Settings</a> - /settings</li>
                    <li><a href="http://34.225.162.147:8000/journal" style="color: var(--accent);">Journal</a> - /journal</li>
                    <li><a href="http://34.225.162.147:8000/employee-equity" style="color: var(--accent);">Employee Equity</a> - /employee-equity</li>
                </ul>
            </div>
        </div>
    </div>
    """
    return render_page("URLs & Ports", content)


# ============================================================================
# CLIENT DETAIL PAGES
# ============================================================================

@app.get("/clients/desktop", response_class=HTMLResponse)
async def client_desktop():
    content = """
    <div class="header">
        <h1>Desktop Web Application</h1>
        <p>Full-featured wealth management dashboard for desktop browsers</p>
    </div>

    <div class="section">
        <h2 class="section-title">Overview</h2>
        <div class="card">
            <div class="card-header">
                <div class="card-title">Desktop Web Client</div>
                <span class="card-badge badge-port">Production</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8000" style="color: var(--accent);">http://34.225.162.147:8000</a></span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">HTML5 + CSS3 + Vanilla JavaScript</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Templating:</span>
                <span class="credentials-value">Jinja2 (server-side rendering)</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Supported Browsers</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Fully Supported</div>
                <ul class="card-features">
                    <li>Google Chrome 90+</li>
                    <li>Mozilla Firefox 88+</li>
                    <li>Apple Safari 14+</li>
                    <li>Microsoft Edge 90+</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Partial Support</div>
                <ul class="card-features">
                    <li>Opera 76+</li>
                    <li>Brave 1.20+</li>
                    <li>Vivaldi 3.7+</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Features</h2>
        <div class="grid grid-3">
            <div class="card">
                <div class="card-title">Portfolio Management</div>
                <ul class="card-features">
                    <li>Add/edit/delete holdings</li>
                    <li>Category organization</li>
                    <li>Real-time price updates</li>
                    <li>Bulk import from Excel</li>
                    <li>Historical snapshots</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Financial Tracking</div>
                <ul class="card-features">
                    <li>Real estate properties</li>
                    <li>Liabilities with linking</li>
                    <li>Income sources</li>
                    <li>Expense tracking</li>
                    <li>Employee equity</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">AI & Analytics</div>
                <ul class="card-features">
                    <li>Portfolio insights</li>
                    <li>Stock analysis</li>
                    <li>Investment journal</li>
                    <li>Performance charts</li>
                    <li>Net worth tracking</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Design System</h2>
        <div class="card">
            <div class="card-title">Visual Design</div>
            <div class="grid grid-2" style="margin-top: 1rem;">
                <div>
                    <h4 style="color: var(--text-secondary); margin-bottom: 0.5rem;">Colors</h4>
                    <div class="credentials-item">
                        <span class="credentials-label">Primary Accent:</span>
                        <span class="credentials-value" style="color: #7C5CFF;">#7C5CFF (Violet)</span>
                    </div>
                    <div class="credentials-item">
                        <span class="credentials-label">Background:</span>
                        <span class="credentials-value">#0f0f1a (Dark)</span>
                    </div>
                    <div class="credentials-item">
                        <span class="credentials-label">Success:</span>
                        <span class="credentials-value" style="color: #10b981;">#10b981 (Green)</span>
                    </div>
                    <div class="credentials-item">
                        <span class="credentials-label">Error:</span>
                        <span class="credentials-value" style="color: #ef4444;">#ef4444 (Red)</span>
                    </div>
                </div>
                <div>
                    <h4 style="color: var(--text-secondary); margin-bottom: 0.5rem;">Typography</h4>
                    <div class="credentials-item">
                        <span class="credentials-label">Font Family:</span>
                        <span class="credentials-value">Inter, system-ui</span>
                    </div>
                    <div class="credentials-item">
                        <span class="credentials-label">Headings:</span>
                        <span class="credentials-value">600-800 weight</span>
                    </div>
                    <div class="credentials-item">
                        <span class="credentials-label">Body:</span>
                        <span class="credentials-value">400 weight</span>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Page Structure</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Page</th>
                        <th>Route</th>
                        <th>Description</th>
                        <th>Auth Required</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>Dashboard</td><td><code>/</code></td><td>Net worth overview, insights, composition chart</td><td>Yes</td></tr>
                    <tr><td>Portfolio</td><td><code>/portfolio</code></td><td>Stock holdings with categories, prices, analysis</td><td>Yes</td></tr>
                    <tr><td>Real Estate</td><td><code>/real-estate</code></td><td>Property listings with valuations</td><td>Yes</td></tr>
                    <tr><td>Liabilities</td><td><code>/liabilities</code></td><td>Debts, mortgages, loans</td><td>Yes</td></tr>
                    <tr><td>Income</td><td><code>/income</code></td><td>Salary, dividends, other income</td><td>Yes</td></tr>
                    <tr><td>Expenses</td><td><code>/expenses</code></td><td>Recurring expenses tracking</td><td>Yes</td></tr>
                    <tr><td>Employee Equity</td><td><code>/employee-equity</code></td><td>RSU grants and stock options</td><td>Yes</td></tr>
                    <tr><td>Journal</td><td><code>/journal</code></td><td>Investment decision tracking</td><td>Yes</td></tr>
                    <tr><td>Settings</td><td><code>/settings</code></td><td>User preferences, theme, profile</td><td>Yes</td></tr>
                    <tr><td>Admin</td><td><code>/admin</code></td><td>SQL query interface, system config</td><td>Admin only</td></tr>
                    <tr><td>Login</td><td><code>/login</code></td><td>User authentication</td><td>No</td></tr>
                    <tr><td>Signup</td><td><code>/signup</code></td><td>New user registration</td><td>No</td></tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Template Files</h2>
        <pre>
/templates/
├── base.html              # Base template with nav, head, scripts
├── dashboard.html         # Main dashboard
├── portfolio.html         # Portfolio management
├── real_estate.html       # Property tracking
├── liabilities.html       # Debt management
├── income.html            # Income sources
├── expenses.html          # Expense tracking
├── employee-equity.html   # RSU & options
├── journal.html           # Investment journal
├── settings.html          # User settings
├── admin.html             # Admin panel
├── login.html             # Login page
├── signup.html            # Registration
├── onboarding.html        # New user flow
└── styles/
    ├── design-system.css  # Core design tokens
    └── mobile.css         # Mobile overrides
        </pre>
    </div>
    """
    return render_page("Desktop Web App", content)


@app.get("/clients/mobile", response_class=HTMLResponse)
async def client_mobile():
    content = """
    <div class="header">
        <h1>Mobile Web Application</h1>
        <p>Responsive web app optimized for mobile browsers on iPhone and Android</p>
    </div>

    <div class="section">
        <h2 class="section-title">Overview</h2>
        <div class="card">
            <div class="card-header">
                <div class="card-title">Mobile Web Client</div>
                <span class="card-badge badge-port">Responsive</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8000" style="color: var(--accent);">http://34.225.162.147:8000</a></span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Approach:</span>
                <span class="credentials-value">Mobile-first responsive design</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">CSS:</span>
                <span class="credentials-value">design-system.css + mobile.css</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Supported Devices</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">iPhone</div>
                <ul class="card-features">
                    <li>iPhone SE (320px)</li>
                    <li>iPhone 12/13/14 (390px)</li>
                    <li>iPhone 14/15/16 Pro (393px)</li>
                    <li>iPhone Pro Max (428px)</li>
                    <li>All iOS versions 14+</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Android</div>
                <ul class="card-features">
                    <li>Small phones (320px+)</li>
                    <li>Standard phones (360px+)</li>
                    <li>Large phones (412px+)</li>
                    <li>Tablets (768px+)</li>
                    <li>Chrome, Samsung Internet, Firefox</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Breakpoint Strategy</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Breakpoint</th>
                        <th>Target Devices</th>
                        <th>Layout Changes</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td><code>320px</code></td>
                        <td>iPhone SE, small Android</td>
                        <td>Single column, compact UI</td>
                    </tr>
                    <tr>
                        <td><code>428px</code></td>
                        <td>iPhone Pro Max, large Android</td>
                        <td>Larger touch targets, expanded cards</td>
                    </tr>
                    <tr>
                        <td><code>768px</code></td>
                        <td>Tablets, landscape phones</td>
                        <td>Sidebar → Bottom nav transition</td>
                    </tr>
                    <tr>
                        <td><code>1024px+</code></td>
                        <td>Desktop</td>
                        <td>Full sidebar, multi-column grids</td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Mobile-Specific Features</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Touch Optimization</div>
                <ul class="card-features">
                    <li>44px minimum touch targets</li>
                    <li>Swipe gestures for navigation</li>
                    <li>Pull-to-refresh on lists</li>
                    <li>Bottom sheet modals</li>
                    <li>Haptic feedback (iOS)</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Layout Adaptations</div>
                <ul class="card-features">
                    <li>Bottom navigation bar</li>
                    <li>Full-screen modals</li>
                    <li>Horizontal scroll tables</li>
                    <li>Stacked form layouts</li>
                    <li>Collapsible sections</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Navigation</h2>
        <div class="card">
            <div class="card-title">Bottom Navigation Bar (Mobile)</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">Replaces sidebar on screens &lt; 768px</p>
            <div class="table-wrapper">
                <table>
                    <thead>
                        <tr>
                            <th>Icon</th>
                            <th>Label</th>
                            <th>Route</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr><td>Home</td><td>Dashboard</td><td><code>/</code></td></tr>
                        <tr><td>Briefcase</td><td>Portfolio</td><td><code>/portfolio</code></td></tr>
                        <tr><td>Building</td><td>Assets</td><td><code>/real-estate</code></td></tr>
                        <tr><td>Wallet</td><td>Money</td><td><code>/income</code></td></tr>
                        <tr><td>Menu</td><td>More</td><td>Expandable menu</td></tr>
                    </tbody>
                </table>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">CSS Implementation</h2>
        <pre>
/* Base mobile styles in design-system.css */
@media (max-width: 768px) {
    .sidebar {
        display: none;
    }

    .bottom-nav {
        display: flex;
        position: fixed;
        bottom: 0;
        left: 0;
        right: 0;
        height: 64px;
        background: var(--bg-secondary);
        border-top: 1px solid var(--border);
        padding-bottom: env(safe-area-inset-bottom);
    }

    .main-content {
        margin-left: 0;
        padding-bottom: 80px;
    }
}

/* Touch targets */
.btn, .nav-item, .list-item {
    min-height: 44px;
    min-width: 44px;
}

/* Form inputs (prevent iOS zoom) */
input, select, textarea {
    font-size: 16px;
}

/* Full-screen modals on mobile */
@media (max-width: 428px) {
    .modal-container {
        width: 100%;
        height: 95vh;
        border-radius: 16px 16px 0 0;
        animation: slideUp 0.3s ease;
    }
}
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">Testing Checklist</h2>
        <div class="card">
            <ul class="card-features">
                <li>Test in Chrome DevTools: 320px, 375px, 428px, 768px</li>
                <li>Verify sidebar → bottom nav transition at 768px</li>
                <li>Check all touch targets are ≥44px</li>
                <li>Test form inputs don't trigger iOS zoom</li>
                <li>Test modals are full-screen on mobile</li>
                <li>Test horizontal scroll on tables</li>
                <li>Verify safe-area-inset for notched devices</li>
                <li>Test on real iPhone and Android devices</li>
            </ul>
        </div>
    </div>
    """
    return render_page("Mobile Web App", content)


@app.get("/clients/ios", response_class=HTMLResponse)
async def client_ios():
    content = """
    <div class="header">
        <h1>WealthOS iOS Application</h1>
        <p>Native SwiftUI application for iPhone</p>
    </div>

    <div class="section">
        <h2 class="section-title">Overview</h2>
        <div class="card">
            <div class="card-header">
                <div class="card-title">Native iOS Client</div>
                <span class="card-badge badge-port">SwiftUI</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Repository:</span>
                <span class="credentials-value">wealthOS-ios (GitHub)</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">SwiftUI + Swift 5.9</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">IDE:</span>
                <span class="credentials-value">Xcode 16+</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Min iOS:</span>
                <span class="credentials-value">iOS 17.0+</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Supported Devices</h2>
        <div class="grid grid-3">
            <div class="card">
                <div class="card-title">iPhone</div>
                <ul class="card-features">
                    <li>iPhone 14 / 14 Pro</li>
                    <li>iPhone 15 / 15 Pro</li>
                    <li>iPhone 16 / 16 Pro</li>
                    <li>iPhone SE (3rd gen)</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Simulator</div>
                <ul class="card-features">
                    <li>iPhone 16 Pro</li>
                    <li>iPhone 17 Pro</li>
                    <li>All iOS 17+ simulators</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Future</div>
                <ul class="card-features">
                    <li>iPad (planned)</li>
                    <li>Apple Watch (planned)</li>
                    <li>macOS Catalyst (planned)</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">App Architecture</h2>
        <div class="card">
            <pre>
wealthOS/
├── App/
│   └── wealthOSApp.swift           # App entry point
├── Models/
│   ├── User.swift                  # User model
│   ├── Portfolio.swift             # Portfolio holding model
│   ├── Income.swift                # Income source model
│   ├── Expense.swift               # Expense model
│   └── StockAnalysis.swift         # Stock analysis model
├── Views/
│   ├── MainTabView.swift           # Tab bar controller
│   ├── Dashboard/
│   │   └── DashboardView.swift     # Home screen
│   ├── Portfolio/
│   │   ├── PortfolioView.swift     # Holdings list
│   │   ├── AddHoldingView.swift    # Add new holding
│   │   └── HoldingDetailView.swift # Holding details
│   ├── CashFlow/
│   │   ├── CashFlowView.swift      # Income + Expenses tabs
│   │   ├── AddIncomeView.swift     # Add income form
│   │   └── AddExpenseView.swift    # Add expense form
│   └── Analysis/
│       └── StockAnalysisView.swift # AI stock analysis
├── ViewModels/
│   ├── AuthViewModel.swift         # Authentication logic
│   ├── PortfolioViewModel.swift    # Portfolio state
│   └── CashFlowViewModel.swift     # Cash flow state
├── Services/
│   ├── APIService.swift            # HTTP client
│   ├── AuthService.swift           # Auth management
│   └── KeychainService.swift       # Secure storage
└── Utils/
    ├── Extensions.swift            # Swift extensions
    └── Constants.swift             # App constants
            </pre>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Tab Structure</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Tab</th>
                        <th>Icon</th>
                        <th>View</th>
                        <th>Features</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td>Dashboard</td>
                        <td>house.fill</td>
                        <td>DashboardView</td>
                        <td>Net worth, portfolio summary, insights</td>
                    </tr>
                    <tr>
                        <td>Portfolio</td>
                        <td>briefcase.fill</td>
                        <td>PortfolioView</td>
                        <td>Holdings list, categories, analysis</td>
                    </tr>
                    <tr>
                        <td>Cash Flow</td>
                        <td>dollarsign.circle.fill</td>
                        <td>CashFlowView</td>
                        <td>Income & Expenses with internal tabs</td>
                    </tr>
                    <tr>
                        <td>Settings</td>
                        <td>gearshape.fill</td>
                        <td>SettingsView</td>
                        <td>Profile, preferences, logout</td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">API Integration</h2>
        <div class="card">
            <div class="card-title">Backend Connection</div>
            <div class="credentials-item">
                <span class="credentials-label">Base URL:</span>
                <span class="credentials-value">http://34.225.162.147:8000/api</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Auth:</span>
                <span class="credentials-value">Session cookie (stored in Keychain)</span>
            </div>
        </div>

        <h3 style="margin-top: 1.5rem; margin-bottom: 1rem;">Key API Endpoints Used</h3>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Feature</th>
                        <th>Endpoint</th>
                        <th>Method</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>Login</td><td>/api/auth/login</td><td>POST</td></tr>
                    <tr><td>Get Portfolio</td><td>/api/portfolio</td><td>GET</td></tr>
                    <tr><td>Add Holding</td><td>/api/portfolio</td><td>POST</td></tr>
                    <tr><td>Get Income</td><td>/api/income</td><td>GET</td></tr>
                    <tr><td>Get Expenses</td><td>/api/expenses</td><td>GET</td></tr>
                    <tr><td>Dashboard Data</td><td>/api/dashboard</td><td>GET</td></tr>
                    <tr><td>Stock Analysis</td><td>/api/analyst/analyze/{ticker}/data</td><td>GET</td></tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Build & Deploy</h2>
        <div class="card">
            <div class="card-title">Development Setup</div>
            <pre>
# Clone repository
git clone https://github.com/yourusername/wealthOS-ios.git

# Open in Xcode
open wealthOS.xcodeproj

# Select target device (iPhone 16 Pro recommended)
# Press Cmd+R to build and run
            </pre>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Deploy to Physical Device</div>
            <pre>
1. Connect iPhone via USB
2. Trust computer on iPhone
3. In Xcode: Select your iPhone as target
4. Product → Run (Cmd+R)
5. On first run: Settings → General → VPN & Device Management
   → Trust developer certificate
            </pre>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">SwiftUI Code Examples</h2>
        <div class="card">
            <div class="card-title">MainTabView.swift</div>
            <pre>
struct MainTabView: View {
    @State private var selectedTab = 0

    var body: some View {
        TabView(selection: $selectedTab) {
            DashboardView()
                .tabItem {
                    Label("Dashboard", systemImage: "house.fill")
                }
                .tag(0)

            PortfolioView()
                .tabItem {
                    Label("Portfolio", systemImage: "briefcase.fill")
                }
                .tag(1)

            CashFlowView()
                .tabItem {
                    Label("Cash Flow", systemImage: "dollarsign.circle.fill")
                }
                .tag(2)

            SettingsView()
                .tabItem {
                    Label("Settings", systemImage: "gearshape.fill")
                }
                .tag(3)
        }
        .tint(Color(hex: "7C5CFF"))
    }
}
            </pre>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">CashFlowView.swift (Internal Tabs Pattern)</div>
            <pre>
struct CashFlowView: View {
    @State private var selectedSegment = 0

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                // Segmented control for Income/Expenses
                Picker("", selection: $selectedSegment) {
                    Text("Income").tag(0)
                    Text("Expenses").tag(1)
                }
                .pickerStyle(.segmented)
                .padding()

                // Content based on selection
                if selectedSegment == 0 {
                    IncomeListView()
                } else {
                    ExpenseListView()
                }
            }
            .navigationTitle("Cash Flow")
        }
    }
}
            </pre>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Design Guidelines</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Colors</div>
                <div class="credentials-item">
                    <span class="credentials-label">Accent:</span>
                    <span class="credentials-value" style="color: #7C5CFF;">#7C5CFF</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Background:</span>
                    <span class="credentials-value">systemBackground</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Success:</span>
                    <span class="credentials-value" style="color: #10b981;">#10b981</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Error:</span>
                    <span class="credentials-value" style="color: #ef4444;">#ef4444</span>
                </div>
            </div>
            <div class="card">
                <div class="card-title">Typography</div>
                <div class="credentials-item">
                    <span class="credentials-label">Large Title:</span>
                    <span class="credentials-value">.largeTitle</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Headlines:</span>
                    <span class="credentials-value">.headline, .title2</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Body:</span>
                    <span class="credentials-value">.body</span>
                </div>
                <div class="credentials-item">
                    <span class="credentials-label">Caption:</span>
                    <span class="credentials-value">.caption, .footnote</span>
                </div>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Future Roadmap</h2>
        <div class="card">
            <ul class="card-features">
                <li>Push notifications for price alerts</li>
                <li>Offline mode with Core Data sync</li>
                <li>Face ID / Touch ID authentication</li>
                <li>Apple Watch companion app</li>
                <li>Widgets for home screen</li>
                <li>iPad-optimized layout</li>
                <li>Siri shortcuts integration</li>
                <li>App Clips for quick analysis</li>
            </ul>
        </div>
    </div>
    """
    return render_page("iOS App", content)


# ============================================================================
# SERVICE DETAIL PAGES
# ============================================================================

@app.get("/services/main-app", response_class=HTMLResponse)
async def service_main_app():
    content = """
    <div class="header">
        <h1>Main Application</h1>
        <p>Core wealth management dashboard with portfolio tracking and AI insights</p>
    </div>

    <div class="section">
        <h2 class="section-title">Service Details</h2>
        <div class="card">
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">8000</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8000" style="color: var(--accent);">http://34.225.162.147:8000</a></span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">FastAPI + Uvicorn + Jinja2</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Database:</span>
                <span class="credentials-value">PostgreSQL (or SQLite)</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Health Check:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8000/health" style="color: var(--accent);">/health</a></span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Features</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Portfolio Management</div>
                <ul class="card-features">
                    <li>Add/edit/delete holdings</li>
                    <li>Category organization</li>
                    <li>Real-time prices via yfinance</li>
                    <li>Bulk import from Excel</li>
                    <li>Historical snapshots</li>
                    <li>Performance tracking</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Financial Tracking</div>
                <ul class="card-features">
                    <li>Real estate properties</li>
                    <li>Liabilities with asset linking</li>
                    <li>Income sources</li>
                    <li>Expense tracking</li>
                    <li>Employee equity (RSU/options)</li>
                    <li>Investment journal</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Key Files</h2>
        <pre>
/stock-dashboard/
├── main.py                    # Main FastAPI application (~2500 lines)
├── requirements.txt           # Python dependencies
├── Dockerfile                 # Docker build instructions
├── docker-compose.yml         # Service orchestration
├── .env                       # Environment variables
├── templates/                 # Jinja2 HTML templates
│   ├── base.html
│   ├── dashboard.html
│   ├── portfolio.html
│   └── ...
└── stocks.db                  # SQLite database (if not using PostgreSQL)
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">API Endpoint Categories</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Category</th>
                        <th>Prefix</th>
                        <th>Endpoints</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>Authentication</td><td>/auth/</td><td>login, register, logout, google, reset-password</td></tr>
                    <tr><td>Portfolio</td><td>/api/portfolio</td><td>CRUD, refresh, analyze, history, bulk-import</td></tr>
                    <tr><td>Real Estate</td><td>/api/real-estate</td><td>CRUD operations</td></tr>
                    <tr><td>Liabilities</td><td>/api/liabilities</td><td>CRUD operations</td></tr>
                    <tr><td>Income</td><td>/api/income</td><td>CRUD operations</td></tr>
                    <tr><td>Expenses</td><td>/api/expenses</td><td>CRUD operations</td></tr>
                    <tr><td>Employee Equity</td><td>/api/rsu, /api/options</td><td>CRUD operations</td></tr>
                    <tr><td>AI Analysis</td><td>/api/analyst/</td><td>estimate, approve, execute, analyze</td></tr>
                    <tr><td>Admin</td><td>/api/admin/</td><td>query, schema, users, shadow, ai-config</td></tr>
                </tbody>
            </table>
        </div>
    </div>
    """
    return render_page("Main Application", content)


@app.get("/services/opportunity-analyzer", response_class=HTMLResponse)
async def service_opportunity_analyzer():
    content = """
    <div class="header">
        <h1>Opportunity Analyzer</h1>
        <p>Stock valuation comparison against major market indices</p>
    </div>

    <div class="section">
        <h2 class="section-title">Service Details</h2>
        <div class="card">
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">8002</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8002" style="color: var(--accent);">http://34.225.162.147:8002</a></span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">FastAPI + Uvicorn</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Data Sources:</span>
                <span class="credentials-value">Finnhub API, yfinance</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">API Endpoints</h2>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/</span>
            <span class="endpoint-desc">Service info</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/health</span>
            <span class="endpoint-desc">Health check</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/benchmarks</span>
            <span class="endpoint-desc">Get market benchmark valuations</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/analyze/{symbol}</span>
            <span class="endpoint-desc">Full stock analysis with multi-factor scoring (JSON via API, HTML in browser)</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/analyze/batch</span>
            <span class="endpoint-desc">Batch analyze multiple stocks (max 100 symbols). Body: {"symbols": ["AAPL", "MSFT"]}</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/analyze/batch/ui</span>
            <span class="endpoint-desc">Interactive batch analysis UI (query: ?symbols=AAPL,MSFT)</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/market-status</span>
            <span class="endpoint-desc">Current US market session (pre-market, regular, post-market, closed)</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/extended-hours/{symbol}</span>
            <span class="endpoint-desc">Pre/post market price data for single stock</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/extended-hours/portfolio</span>
            <span class="endpoint-desc">Pre/post market data for multiple stocks. Body: {"symbols": [...]}</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/clear-cache</span>
            <span class="endpoint-desc">Clear benchmark cache (1-hour TTL)</span>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Benchmark Indices</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Index</th>
                        <th>ETF Proxy</th>
                        <th>Fallback P/E</th>
                        <th>Fallback P/S</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>S&P 500</td><td>SPY</td><td>28.5</td><td>2.8</td></tr>
                    <tr><td>Nasdaq 100</td><td>QQQ</td><td>35.0</td><td>5.5</td></tr>
                    <tr><td>Dow Jones</td><td>DIA</td><td>24.0</td><td>2.2</td></tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Opportunity Scoring Engine</h2>
        <p style="color: var(--text-secondary); margin-bottom: 1.5rem;">
            The scoring engine calculates how undervalued or overvalued a stock is relative to major market indices.
            A higher score indicates a potentially better investment opportunity.
        </p>

        <div class="card">
            <div class="card-title">Step 1: Fetch Stock Metrics</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                For the target stock, we fetch key valuation metrics from Finnhub API (primary) or yfinance (fallback):
            </p>
            <ul class="card-features">
                <li><strong>P/E Ratio</strong> (Price-to-Earnings) - Stock price divided by earnings per share</li>
                <li><strong>P/S Ratio</strong> (Price-to-Sales) - Market cap divided by total revenue</li>
                <li><strong>Forward P/E</strong> - P/E based on projected future earnings</li>
            </ul>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Step 2: Fetch Benchmark Metrics</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                We compare against 3 major market indices using their ETF proxies:
            </p>
            <div class="table-wrapper" style="margin: 1rem 0;">
                <table>
                    <thead>
                        <tr>
                            <th>Index</th>
                            <th>ETF</th>
                            <th>P/E</th>
                            <th>P/S</th>
                            <th>Characteristics</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr>
                            <td>S&P 500</td>
                            <td>SPY</td>
                            <td>28.5</td>
                            <td>2.8</td>
                            <td>Large-cap US stocks, broad market</td>
                        </tr>
                        <tr>
                            <td>Nasdaq 100</td>
                            <td>QQQ</td>
                            <td>35.0</td>
                            <td>5.5</td>
                            <td>Tech-heavy, growth-oriented</td>
                        </tr>
                        <tr>
                            <td>Dow Jones</td>
                            <td>DIA</td>
                            <td>24.0</td>
                            <td>2.2</td>
                            <td>Blue-chip, established companies</td>
                        </tr>
                    </tbody>
                </table>
            </div>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Step 3: Calculate Percentage Differences</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                For each benchmark, we calculate how the stock's metrics differ from the index:
            </p>
            <pre>
# P/E Difference Calculation
pe_diff = stock_pe - benchmark_pe
pe_diff_pct = (pe_diff / benchmark_pe) * 100

# Example: AAPL P/E = 25, S&P 500 P/E = 28.5
pe_diff = 25 - 28.5 = -3.5
pe_diff_pct = (-3.5 / 28.5) * 100 = -12.3%
# Result: AAPL is 12.3% cheaper than S&P 500 by P/E

# Assessment Logic
if pe_diff < 0: assessment = "undervalued"
if pe_diff > 0: assessment = "overvalued"
if pe_diff == 0: assessment = "fair"
            </pre>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Step 4: Average Across Benchmarks</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                We average the percentage differences across all 3 benchmarks:
            </p>
            <pre>
# Average P/E difference vs market
avg_pe_diff = (pe_diff_vs_spy + pe_diff_vs_qqq + pe_diff_vs_dia) / 3

# Average P/S difference vs market
avg_ps_diff = (ps_diff_vs_spy + ps_diff_vs_qqq + ps_diff_vs_dia) / 3

# Example:
# P/E diff vs SPY: -12.3%
# P/E diff vs QQQ: -28.6%
# P/E diff vs DIA: +4.2%
# Average P/E diff: (-12.3 + -28.6 + 4.2) / 3 = -12.2%
            </pre>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Step 5: Calculate Opportunity Score (0-100)</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                The score converts percentage differences into a 0-100 scale where:
            </p>
            <ul class="card-features">
                <li><strong>Score = 100</strong>: Stock is 50% cheaper than market average</li>
                <li><strong>Score = 50</strong>: Stock is fairly valued (0% difference)</li>
                <li><strong>Score = 0</strong>: Stock is 50% more expensive than market average</li>
            </ul>
            <pre>
# Scoring Formula
pe_score = max(0, min(100, 50 - avg_pe_diff))
ps_score = max(0, min(100, 50 - avg_ps_diff))
overall_score = (pe_score + ps_score) / 2

# Example: avg_pe_diff = -12.2%, avg_ps_diff = -8.5%
pe_score = 50 - (-12.2) = 62.2  # Clamped to 0-100
ps_score = 50 - (-8.5) = 58.5
overall_score = (62.2 + 58.5) / 2 = 60.35

# The negative diff (undervalued) INCREASES the score
# The positive diff (overvalued) DECREASES the score
            </pre>
        </div>

        <div class="card" style="margin-top: 1rem;">
            <div class="card-title">Step 6: Generate Trading Signal</div>
            <p style="color: var(--text-secondary); margin: 1rem 0;">
                The opportunity score maps to a trading signal:
            </p>
            <div class="table-wrapper" style="margin: 1rem 0;">
                <table>
                    <thead>
                        <tr>
                            <th>Score Range</th>
                            <th>Signal</th>
                            <th>Color</th>
                            <th>Interpretation</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr>
                            <td><strong>70 - 100</strong></td>
                            <td style="color: #10b981; font-weight: 600;">STRONG BUY</td>
                            <td style="background: #10b981; color: white; padding: 0.25rem 0.5rem; border-radius: 4px;">Green</td>
                            <td>Significantly undervalued relative to market</td>
                        </tr>
                        <tr>
                            <td><strong>55 - 69</strong></td>
                            <td style="color: #34d399; font-weight: 600;">BUY</td>
                            <td style="background: #34d399; color: white; padding: 0.25rem 0.5rem; border-radius: 4px;">Light Green</td>
                            <td>Moderately undervalued relative to market</td>
                        </tr>
                        <tr>
                            <td><strong>45 - 54</strong></td>
                            <td style="color: #fbbf24; font-weight: 600;">HOLD</td>
                            <td style="background: #fbbf24; color: white; padding: 0.25rem 0.5rem; border-radius: 4px;">Yellow</td>
                            <td>Fairly valued relative to market</td>
                        </tr>
                        <tr>
                            <td><strong>30 - 44</strong></td>
                            <td style="color: #f87171; font-weight: 600;">SELL</td>
                            <td style="background: #f87171; color: white; padding: 0.25rem 0.5rem; border-radius: 4px;">Light Red</td>
                            <td>Moderately overvalued relative to market</td>
                        </tr>
                        <tr>
                            <td><strong>0 - 29</strong></td>
                            <td style="color: #ef4444; font-weight: 600;">STRONG SELL</td>
                            <td style="background: #ef4444; color: white; padding: 0.25rem 0.5rem; border-radius: 4px;">Red</td>
                            <td>Significantly overvalued relative to market</td>
                        </tr>
                    </tbody>
                </table>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Complete Algorithm Flow</h2>
        <pre>
┌─────────────────────────────────────────────────────────────────┐
│                    OPPORTUNITY ANALYZER FLOW                     │
└─────────────────────────────────────────────────────────────────┘

INPUT: Stock Symbol (e.g., "AAPL")
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  1. FETCH STOCK METRICS (Finnhub → yfinance fallback)          │
│     • P/E Ratio (trailing)                                      │
│     • P/S Ratio                                                 │
│     • Forward P/E                                               │
│     • Market Cap, Price, Dividend Yield, Beta, etc.            │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  2. FETCH BENCHMARK METRICS (3 indices)                         │
│     • SPY (S&P 500)    → P/E: 28.5, P/S: 2.8                   │
│     • QQQ (Nasdaq 100) → P/E: 35.0, P/S: 5.5                   │
│     • DIA (Dow Jones)  → P/E: 24.0, P/S: 2.2                   │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  3. CALCULATE COMPARISONS (for each benchmark)                  │
│                                                                 │
│     pe_diff_pct = ((stock_pe - bench_pe) / bench_pe) * 100     │
│     ps_diff_pct = ((stock_ps - bench_ps) / bench_ps) * 100     │
│                                                                 │
│     Assessment: undervalued (diff < 0) | overvalued (diff > 0) │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  4. AVERAGE DIFFERENCES ACROSS ALL BENCHMARKS                   │
│                                                                 │
│     avg_pe_diff = sum(pe_diffs) / 3                            │
│     avg_ps_diff = sum(ps_diffs) / 3                            │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  5. CALCULATE OPPORTUNITY SCORE                                 │
│                                                                 │
│     pe_score = clamp(50 - avg_pe_diff, 0, 100)                 │
│     ps_score = clamp(50 - avg_ps_diff, 0, 100)                 │
│     overall_score = (pe_score + ps_score) / 2                  │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────┐
│  6. MAP SCORE TO SIGNAL                                         │
│                                                                 │
│     70-100 → STRONG BUY   (significantly undervalued)          │
│     55-69  → BUY          (moderately undervalued)             │
│     45-54  → HOLD         (fairly valued)                      │
│     30-44  → SELL         (moderately overvalued)              │
│     0-29   → STRONG SELL  (significantly overvalued)           │
└─────────────────────────────────────────────────────────────────┘
           │
           ▼
OUTPUT: JSON response or HTML page with full analysis
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">Example Analysis: AAPL</h2>
        <div class="card">
            <pre>
{
  "symbol": "AAPL",
  "stock_metrics": {
    "pe_ratio": 28.5,
    "ps_ratio": 7.2
  },
  "benchmark_comparisons": [
    {
      "benchmark_name": "S&P 500",
      "metrics": {
        "pe_ratio": {
          "stock_value": 28.5,
          "benchmark_value": 28.5,
          "difference_pct": 0.0,
          "assessment": "fair"
        },
        "ps_ratio": {
          "stock_value": 7.2,
          "benchmark_value": 2.8,
          "difference_pct": 157.1,
          "assessment": "overvalued"
        }
      }
    }
    // ... similar for QQQ and DIA
  ],
  "opportunity_assessment": {
    "opportunity_score": 35.2,
    "signal": "sell",
    "signal_description": "Stock appears moderately overvalued relative to market",
    "avg_pe_diff_vs_market": -5.3,
    "avg_ps_diff_vs_market": 89.4
  }
}
            </pre>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Limitations & Considerations</h2>
        <div class="card">
            <ul class="card-features">
                <li><strong>Sector Bias:</strong> Tech stocks naturally have higher P/E and P/S ratios - comparing to Nasdaq 100 is most relevant for tech</li>
                <li><strong>Growth vs Value:</strong> High-growth companies often have elevated ratios that don't indicate overvaluation</li>
                <li><strong>Cyclical Industries:</strong> P/E ratios for cyclical stocks can be misleading at cycle peaks/troughs</li>
                <li><strong>One-Time Events:</strong> Earnings can be affected by non-recurring items that distort P/E</li>
                <li><strong>Data Latency:</strong> Benchmark values use fallback historical averages when live data unavailable</li>
                <li><strong>Not Financial Advice:</strong> This is a quantitative tool - always do comprehensive research before investing</li>
            </ul>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Multi-Factor Scoring (0-100)</h2>
        <p style="color: var(--text-secondary); margin-bottom: 1rem;">
            The opportunity score is a weighted composite of 5 factor dimensions:
        </p>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Factor</th>
                        <th>Weight</th>
                        <th>Inputs</th>
                        <th>Description</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td><strong>Momentum</strong></td><td>30%</td><td>52-week position, Price vs 50MA, Price vs 200MA</td><td>Technical trend strength</td></tr>
                    <tr><td><strong>Valuation</strong></td><td>20%</td><td>P/E vs benchmarks, P/S vs benchmarks</td><td>Relative valuation vs market</td></tr>
                    <tr><td><strong>Growth</strong></td><td>20%</td><td>Revenue growth, Earnings growth, PEG ratio</td><td>Growth-adjusted value</td></tr>
                    <tr><td><strong>Quality</strong></td><td>15%</td><td>ROE, Profit margins, Debt-to-equity</td><td>Business quality metrics</td></tr>
                    <tr><td><strong>Sentiment</strong></td><td>15%</td><td>Analyst price targets, Recommendations</td><td>Wall Street consensus</td></tr>
                </tbody>
            </table>
        </div>
        <p style="color: var(--text-muted); margin-top: 1rem; font-size: 0.85rem;">
            Signals: <strong style="color: #22C55E;">BUY</strong> (score &gt; 60) |
            <strong style="color: #EAB308;">HOLD</strong> (40-60) |
            <strong style="color: #EF4444;">SELL</strong> (score &lt; 40)
        </p>
    </div>

    <div class="section">
        <h2 class="section-title">Example Usage</h2>
        <pre>
# Single stock analysis (browser returns HTML, API returns JSON)
curl http://34.225.162.147:8002/analyze/AAPL

# Batch analysis (up to 100 symbols)
curl -X POST http://34.225.162.147:8002/analyze/batch \\
  -H "Content-Type: application/json" \\
  -d '{"symbols": ["AAPL", "MSFT", "GOOGL", "NVDA"]}'

# Response includes per symbol:
# - stock_metrics (P/E, P/S, market cap, margins, growth, etc.)
# - benchmark_comparisons (vs SPY, QQQ, DIA, Peer ETF)
# - opportunity_assessment (score 0-100, signal, factor_scores)
# - peer_group (sector ETF identification)

# Extended hours data
curl http://34.225.162.147:8002/extended-hours/AAPL
curl http://34.225.162.147:8002/market-status
        </pre>
    </div>
    """
    return render_page("Opportunity Analyzer", content)


@app.get("/services/analyst-agent", response_class=HTMLResponse)
async def service_analyst_agent():
    content = """
    <div class="header">
        <h1>Analyst Agent</h1>
        <p>AI-powered stock fundamentals analysis using Claude</p>
    </div>

    <div class="section">
        <h2 class="section-title">Service Details</h2>
        <div class="card">
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">8001</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value">http://analyst-agent:8001 (internal)</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">FastAPI + Anthropic SDK</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">AI Model:</span>
                <span class="credentials-value">Claude Sonnet 4</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Features</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Analysis Capabilities</div>
                <ul class="card-features">
                    <li>8 quarters of financial data</li>
                    <li>Fiscal year normalization</li>
                    <li>Revenue & net income trends</li>
                    <li>Growth rate calculations</li>
                    <li>Analyst recommendations</li>
                    <li>Web search for latest data</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Cost Management</div>
                <ul class="card-features">
                    <li>Pre-analysis cost estimation</li>
                    <li>Approval workflow</li>
                    <li>Token usage tracking</li>
                    <li>Configurable max cost ($2 default)</li>
                    <li>Model selection</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">API Endpoints</h2>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/analyze</span>
            <span class="endpoint-desc">Start new analysis</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/estimate/{ticker}</span>
            <span class="endpoint-desc">Estimate analysis cost</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/approve/{token}</span>
            <span class="endpoint-desc">Approve analysis</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/execute/{token}</span>
            <span class="endpoint-desc">Execute approved analysis</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/analyze/{ticker}/data</span>
            <span class="endpoint-desc">Get analysis JSON (for iOS)</span>
        </div>
        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/compare/{t1}/{t2}</span>
            <span class="endpoint-desc">Compare two stocks</span>
        </div>
    </div>
    """
    return render_page("Analyst Agent", content)


@app.get("/services/portfolio-advisor", response_class=HTMLResponse)
async def service_portfolio_advisor():
    content = """
    <div class="header">
        <h1>Portfolio Advisor</h1>
        <p>AI-powered portfolio analysis and stock recommendation engine</p>
    </div>

    <div class="section">
        <h2 class="section-title">Service Details</h2>
        <div class="card">
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">8004</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">URL:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8004" style="color: var(--accent);">http://34.225.162.147:8004</a></span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Framework:</span>
                <span class="credentials-value">FastAPI + Uvicorn + Anthropic SDK</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">AI Model:</span>
                <span class="credentials-value">Claude Sonnet 4</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Dependencies:</span>
                <span class="credentials-value">Opportunity Analyzer (port 8002), yfinance</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Health Check:</span>
                <span class="credentials-value"><a href="http://34.225.162.147:8004/health" style="color: var(--accent);">/health</a></span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Features</h2>
        <div class="grid grid-2">
            <div class="card">
                <div class="card-title">Portfolio Analysis</div>
                <ul class="card-features">
                    <li>Investment style detection (growth, value, income, balanced)</li>
                    <li>Sector concentration analysis</li>
                    <li>Portfolio gap identification</li>
                    <li>Risk level assessment</li>
                    <li>Average metrics calculation (P/E, P/S, dividend yield)</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">AI Recommendations</div>
                <ul class="card-features">
                    <li>Claude Sonnet 4 powered stock recommendations</li>
                    <li>Risk preference support (conservative, moderate, aggressive)</li>
                    <li>Custom user prompts for refined suggestions</li>
                    <li>Sector exclusion filters</li>
                    <li>Configurable number of recommendations</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Data Enrichment</div>
                <ul class="card-features">
                    <li>Live stock price data via yfinance</li>
                    <li>Opportunity scores from Opportunity Analyzer</li>
                    <li>Buy/Hold/Sell signals for each recommendation</li>
                    <li>Factor scores (momentum, valuation, growth, quality, sentiment)</li>
                    <li>52-week position and moving average comparisons</li>
                </ul>
            </div>
            <div class="card">
                <div class="card-title">Integration Points</div>
                <ul class="card-features">
                    <li>POST /analyze/batch on Opportunity Analyzer (port 8002)</li>
                    <li>Parallel data fetching with ThreadPoolExecutor</li>
                    <li>Proxied through Main App as /api/advisor/analyze</li>
                    <li>Interactive web UI at /analyze/ui</li>
                </ul>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">API Endpoints</h2>

        <div class="endpoint">
            <span class="endpoint-method method-post">POST</span>
            <span class="endpoint-path">/analyze</span>
            <span class="endpoint-desc">Analyze portfolio and generate AI stock recommendations</span>
        </div>

        <div class="card" style="margin-top: 0.5rem; margin-bottom: 1.5rem;">
            <div class="card-title">Request Body</div>
            <pre>{
  "holdings": [
    {"symbol": "AAPL", "quantity": 50},
    {"symbol": "MSFT", "quantity": 30},
    {"symbol": "GOOGL", "quantity": 20}
  ],
  "num_recommendations": 10,
  "risk_preference": "moderate",
  "exclude_sectors": ["Financials"],
  "user_prompt": "Focus on AI and semiconductor stocks"
}</pre>
            <div class="card-title" style="margin-top: 1rem;">Response includes</div>
            <ul class="card-features">
                <li><strong>portfolio_analysis</strong> — Sector breakdown, investment style tags, average metrics, portfolio gaps</li>
                <li><strong>recommendations</strong> — Array of {symbol, name, rationale, risk_level, fit_type, current_price, pe_ratio, opportunity_score, signal}</li>
                <li><strong>ai_model</strong> — Model used for generation</li>
            </ul>
        </div>

        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/analyze/ui</span>
            <span class="endpoint-desc">Interactive web UI for portfolio analysis</span>
        </div>

        <div class="endpoint">
            <span class="endpoint-method method-get">GET</span>
            <span class="endpoint-path">/health</span>
            <span class="endpoint-desc">Health check</span>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Risk Preferences</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Preference</th>
                        <th>Description</th>
                        <th>Typical Recommendations</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>Conservative</td><td>Lower risk, stable income</td><td>Dividend aristocrats, large-cap value, utilities, REITs</td></tr>
                    <tr><td>Moderate</td><td>Balanced risk/reward</td><td>Mix of growth and value, sector-diversified, mid/large-cap</td></tr>
                    <tr><td>Aggressive</td><td>Higher risk, growth-focused</td><td>Small/mid-cap growth, emerging sectors, momentum plays</td></tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Workflow</h2>
        <div class="card">
            <div class="card-title">Analysis Pipeline</div>
            <ol class="card-features" style="list-style: decimal;">
                <li>Receive holdings list and preferences</li>
                <li>Fetch live market data for all holdings via yfinance (ThreadPoolExecutor)</li>
                <li>Analyze portfolio: sector breakdown, style tags, gaps</li>
                <li>Send portfolio context + user prompt to Claude Sonnet 4</li>
                <li>Parse AI recommendations (symbol, rationale, risk level)</li>
                <li>Enrich recommendations with live data from yfinance</li>
                <li>Send recommended symbols to Opportunity Analyzer (POST /analyze/batch)</li>
                <li>Merge opportunity scores and factor analysis into recommendations</li>
                <li>Return complete analysis with enriched recommendations</li>
            </ol>
        </div>
    </div>
    """
    return render_page("Portfolio Advisor", content)


@app.get("/services/database", response_class=HTMLResponse)
async def service_database():
    content = """
    <div class="header">
        <h1>PostgreSQL Database</h1>
        <p>Primary data store for wealthOS platform</p>
    </div>

    <div class="section">
        <h2 class="section-title">Connection Details</h2>
        <div class="credentials-box">
            <div class="credentials-title">PostgreSQL 15 Alpine</div>
            <div class="credentials-item">
                <span class="credentials-label">Host:</span>
                <span class="credentials-value">db (Docker) / localhost</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Port:</span>
                <span class="credentials-value">5432</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Database:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Username:</span>
                <span class="credentials-value">wealthos</span>
            </div>
            <div class="credentials-item">
                <span class="credentials-label">Password:</span>
                <span class="credentials-value">wealthos_password</span>
            </div>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Connection Commands</h2>
        <pre>
# From EC2 (inside Docker network)
docker exec -it stock-dashboard_db_1 psql -U wealthos -d wealthos

# Connection string
postgresql://wealthos:wealthos_password@db:5432/wealthos

# List all tables
\\dt

# Describe a table
\\d users

# Run a query
SELECT * FROM users LIMIT 5;
        </pre>
    </div>

    <div class="section">
        <h2 class="section-title">Table Overview</h2>
        <div class="table-wrapper">
            <table>
                <thead>
                    <tr>
                        <th>Table</th>
                        <th>Purpose</th>
                        <th>Key Columns</th>
                    </tr>
                </thead>
                <tbody>
                    <tr><td>users</td><td>User accounts</td><td>id, username, email, password_hash, role</td></tr>
                    <tr><td>sessions</td><td>Auth sessions</td><td>id, token, user_id, expires_at</td></tr>
                    <tr><td>portfolio</td><td>Stock holdings</td><td>id, user_id, symbol, quantity, purchase_price</td></tr>
                    <tr><td>portfolio_categories</td><td>Portfolio organization</td><td>id, user_id, name, color</td></tr>
                    <tr><td>real_estate</td><td>Properties</td><td>id, user_id, name, address, current_value</td></tr>
                    <tr><td>liabilities</td><td>Debts</td><td>id, user_id, name, current_balance, linked_asset_id</td></tr>
                    <tr><td>income_sources</td><td>Income</td><td>id, user_id, name, amount, frequency</td></tr>
                    <tr><td>expenses</td><td>Expenses</td><td>id, user_id, name, amount, category</td></tr>
                    <tr><td>rsu_grants</td><td>RSU equity</td><td>id, user_id, company_symbol, total_shares</td></tr>
                    <tr><td>stock_options</td><td>Options</td><td>id, user_id, company_symbol, strike_price</td></tr>
                    <tr><td>journal_entries</td><td>Journal</td><td>id, user_id, title, content, related_symbol</td></tr>
                    <tr><td>stock_analyses</td><td>AI analyses</td><td>id, user_id, ticker, analysis_html</td></tr>
                    <tr><td>app_config</td><td>Settings</td><td>key, value, description</td></tr>
                </tbody>
            </table>
        </div>
    </div>

    <div class="section">
        <h2 class="section-title">Backup & Restore</h2>
        <pre>
# Backup database
docker exec stock-dashboard_db_1 pg_dump -U wealthos wealthos > backup.sql

# Restore database
cat backup.sql | docker exec -i stock-dashboard_db_1 psql -U wealthos -d wealthos

# Volume location
/var/lib/docker/volumes/stock-dashboard_postgres_data/_data
        </pre>
    </div>
    """
    return render_page("Database", content)


@app.get("/health")
async def health():
    return {"status": "healthy", "service": "documentation", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8003)
