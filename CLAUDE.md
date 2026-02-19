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
- Port 8000: Main app (FastAPI)
- Port 8001: Analyst Agent (AI stock analysis)
- Port 8002: Opportunity Analyzer (market data)
- Port 8003: Documentation
- Port 8004: Portfolio Advisor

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

### AI Analyst
- `POST /api/analyst/analyze` - Deep AI analysis of a stock (180s timeout)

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
