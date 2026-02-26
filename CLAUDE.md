# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**wealthOS by IDK Corp** - A comprehensive wealth management dashboard for tracking investments, real estate, liabilities, and income. Features live stock data, AI-powered insights, extended hours trading data, and portfolio analytics with XIRR calculations.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run the server
uvicorn main:app --reload

# Run on specific port
uvicorn main:app --reload --port 8080

# Docker deployment
docker-compose up -d

# Rebuild and deploy
docker-compose up -d --build app
```

The app runs at http://localhost:8000 by default.

## Production Server

**URL**: http://34.225.162.147:8000
**Instance**: AWS EC2 t3.medium (4GB RAM)
**IP Type**: Elastic IP (permanent - will not change on reboot)

Services running on production:
- Port 8000: Main app (FastAPI) — core platform, auth, portfolio CRUD, dashboards
- Port 8001: Analyst Agent — deep AI stock analysis using Claude API
- Port 8002: Opportunity Analyzer — multi-factor scoring, benchmarks, extended hours
- Port 8003: Documentation — interactive HTML docs for all services
- Port 8004: Portfolio Advisor — AI-powered portfolio recommendations using Claude API

## Architecture

### Backend (main.py)
- **FastAPI** application with PostgreSQL database (Docker) / SQLite (local)
- **yfinance** for stock data (US + Tel Aviv Stock Exchange + Crypto)
- **Anthropic Claude API** for AI portfolio insights and stock analysis
- **Session-based authentication** with cookie tokens

### Key Pages (Web)
- `/` - Dashboard (net worth, insights, composition)
- `/portfolio` - Stock/crypto holdings with live prices
- `/real-estate` - Property tracking with linked mortgages
- `/liabilities` - Debt tracking linked to assets
- `/income` - Income sources and cash flow
- `/expenses` - Expense tracking
- `/journal` - Investment decision journal
- `/admin` - SQL query interface

### iOS App (wealthOS-ios)
- SwiftUI-based iOS app consuming the same API
- Located at `/Users/matannataf/Desktop/wealthOS-ios`

### Data Model
- **users** - User accounts with `investment_start_date` for CAGR calculation
- **portfolio** - Stock/crypto holdings with purchase price, quantity, category
- **real_estate** - Properties with valuations
- **liabilities** - Debts with asset linking (linked_asset_type, linked_asset_id)
- **income_sources** - Recurring income tracking
- **expenses** - Expense entries
- **journal_entries** - Investment decision journal
- **stock_symbols** - Cached symbols from multiple exchanges

## Supported Exchanges

| Exchange | Code | Ticker Format | Example |
|----------|------|---------------|---------|
| US (NYSE/NASDAQ) | US | SYMBOL | AAPL, MSFT |
| Tel Aviv (TASE) | TLV | SYMBOL.TA | TEVA.TA, LUMI.TA |
| Cryptocurrency | CRYPTO | SYMBOL-USD | BTC-USD, ETH-USD |

## API Endpoints

### Authentication
- `POST /api/auth/login` - Login with email/password
- `POST /api/auth/signup` - Create new account
- `POST /api/auth/logout` - End session
- `GET /api/auth/me` - Get current user

### Portfolio
- `GET /api/symbols/search?q=&exchange=` - Search stocks
- `GET /api/symbols/exchanges` - List available exchanges
- `GET /api/portfolio?refresh=true` - Get holdings (`refresh=true` forces fresh Yahoo Finance data)
- `POST /api/portfolio` - Add holding
- `DELETE /api/portfolio/{id}` - Remove holding
- `GET /api/portfolio/stats` - Portfolio statistics (XIRR, YTD gains, all-time returns)
- `GET /api/portfolio/history/chart?days=30` - Historical portfolio values for charting

### Bulk Import
- `POST /api/portfolio/bulk-normalize` - Upload CSV/Excel, returns normalized stock data
- `POST /api/portfolio/bulk-import` - Import normalized stocks with optional `investment_start_date`

### User Settings
- `GET /api/user/investment-start-date` - Get user's investment start date
- `POST /api/user/investment-start-date` - Set investment start date (used for CAGR calculation)

### Extended Hours (Pre/Post Market)
- `GET /api/market-status` - Current market session (pre-market, regular, post-market, closed)
- `GET /api/extended-hours/{symbol}` - Pre/post market data for single stock
- `POST /api/extended-hours/portfolio` - Pre/post market data for multiple stocks

### Dashboard & Insights
- `GET /api/dashboard` - Complete financial summary
- `GET /api/insights` - AI-powered portfolio analysis

### AI Analyst (proxied to port 8001)
- `POST /api/analyst/analyze` - Deep AI analysis of a stock (180s timeout)
- `GET /api/analyst/analyze/{ticker}` - Cached or loading page HTML for analyst
- `GET /api/analyst/analyze/{ticker}/data` - JSON analysis data
- `GET /api/analyst/analyze/{ticker}/stream` - Streaming analysis data

### Opportunity Analyzer (proxied to port 8002)
- `GET /api/opportunity/{symbol}` - Full stock analysis (metrics, benchmarks, factor scores, signal)
- `POST /api/opportunity/portfolio` - Batch analysis of entire portfolio (all holdings)
- `GET /api/market-indices` - S&P 500, NASDAQ, Dow, Russell 2000 ETF proxies with sparklines
- `GET /api/intraday/{symbol}` - Intraday 5-min chart data for sparklines

### Watchlist
- `GET /api/watchlist` - Get watchlist items with metrics
- `POST /api/watchlist` - Add symbol to watchlist
- `DELETE /api/watchlist/{id}` - Remove from watchlist

### Income & Expenses
- `GET /api/income` - List income sources
- `POST /api/income` - Add income source
- `DELETE /api/income/{id}` - Remove income source
- `GET /api/expenses` - List expenses
- `POST /api/expenses` - Add expense
- `DELETE /api/expenses/{id}` - Remove expense

### Assets & Liabilities
- `GET/POST /api/real-estate` - Property management
- `DELETE /api/real-estate/{id}` - Remove property
- `GET/POST /api/liabilities` - Debt tracking (supports asset linking)
- `DELETE /api/liabilities/{id}` - Remove liability

## Key Features

### Portfolio Refresh
Pass `?refresh=true` to `/api/portfolio` to fetch fresh quotes from Yahoo Finance instead of using cached data. Used for pull-to-refresh on mobile.

### Investment Start Date
Users can set their investment start date for accurate CAGR (Compound Annual Growth Rate) calculations in portfolio stats. Set via `/api/user/investment-start-date`.

### Extended Hours Trading
Pre-market (4:00-9:30 AM ET) and post-market (4:00-8:00 PM ET) data available for US stocks. The iOS app calculates market session locally using Eastern Time.

### Portfolio Statistics
The `/api/portfolio/stats` endpoint returns:
- YTD realized/unrealized gains
- All-time change and percentage
- Annualized XIRR (uses investment_start_date)
- 2Y, 5Y, 10Y returns
- Total dividends received

### Portfolio Advisor (proxied to port 8004)
- `POST /api/advisor/analyze` - AI-powered portfolio analysis & stock recommendations
  - Request: `{ "holdings": [{"symbol": "AAPL", "quantity": 50}], "num_recommendations": 10, "risk_preference": "moderate", "user_prompt": "..." }`
  - Response: sector breakdown, investment style tags, portfolio gaps, AI stock recommendations with opportunity scores
- `GET /api/advisor/ui` - Interactive web UI for portfolio analysis

## Microservices

### Analyst Agent (Port 8001)
Deep AI-powered stock analysis using Claude API. Provides fundamental analysis, earnings data, and investment assessment for individual stocks. Long-running (up to 180s).
- Source: `/analyst_agent/main.py`

### Opportunity Analyzer (Port 8002)
Multi-factor stock scoring engine. Evaluates stocks across 5 dimensions with weighted scoring:
- **Momentum** (30%): 52-week position, price vs 50/200-day moving averages
- **Valuation** (20%): P/E, P/S vs market benchmarks and peer group
- **Growth** (20%): Revenue/earnings growth, PEG ratio
- **Quality** (15%): ROE, profit margins, debt-to-equity
- **Sentiment** (15%): Analyst price targets and recommendations

Outputs opportunity score (0-100) with buy/hold/sell signal. Supports batch analysis (up to 100 symbols).
- Source: `/opportunity_analyzer/main.py`
- Key endpoints: `GET /analyze/{symbol}`, `POST /analyze/batch`, `GET /benchmarks`

### Documentation (Port 8003)
Interactive HTML documentation for all services, APIs, database schema, and deployment.
- Source: `/documentation/main.py`
- Browse at: http://34.225.162.147:8003

### Portfolio Advisor (Port 8004)
AI-powered portfolio analysis using Claude Sonnet 4. Analyzes user holdings to determine investment style, identifies portfolio gaps, and recommends complementary stocks. Enriches recommendations with live data and opportunity scores from the Opportunity Analyzer.
- Source: `/portfolio_advisor/main.py`
- Key endpoints: `POST /analyze`, `GET /analyze/ui`
- Request model: `{ "holdings": [...], "num_recommendations": 10, "risk_preference": "moderate|conservative|aggressive", "exclude_sectors": [...], "user_prompt": "..." }`

## Design System

Located in `/templates/styles/design-system.css`:
- Premium dark theme with soft violet accent (#7C5CFF)
- Semantic colors: green for gains (#22C55E), coral for losses (#EF4444)
- Inter font family
- Responsive sidebar navigation (collapses to bottom nav on mobile)

## Deployment

### EC2 Production
```bash
# SSH to server
ssh -i ~/Downloads/matan.pem ubuntu@34.225.162.147

# Deploy updates
cd /home/ubuntu/stock-dashboard
sudo docker-compose up -d --build app

# View logs
sudo docker-compose logs -f app
```

### Environment Variables
- `ANTHROPIC_API_KEY` - For AI insights and analyst features
- `DATABASE_URL` - PostgreSQL connection string (Docker)
- `SECRET_KEY` - Session encryption key
- `OPPORTUNITY_ANALYZER_URL` - URL of Opportunity Analyzer (default: `http://opportunity-analyzer:8002`)
- `FINNHUB_API_KEY` - Stock market data API
- `BASE_URL` - Application base URL
