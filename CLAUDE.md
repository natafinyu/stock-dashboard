# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**wealthOS by IDK Corp** - A comprehensive wealth management dashboard for tracking investments, real estate, liabilities, and income. Features live stock data, AI-powered insights, and journal-based decision tracking.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run the server
uvicorn main:app --reload

# Run on specific port
uvicorn main:app --reload --port 8080
```

The app runs at http://localhost:8000 by default.

## Architecture

### Backend (main.py)
- **FastAPI** application with SQLite database
- **yfinance** for stock data (US + Tel Aviv Stock Exchange)
- **Anthropic Claude API** for AI portfolio insights

### Key Pages
- `/` - Dashboard (net worth, insights, composition)
- `/portfolio` - Stock/crypto holdings with live prices
- `/real-estate` - Property tracking with linked mortgages
- `/liabilities` - Debt tracking linked to assets
- `/income` - Income sources and cash flow
- `/journal` - Investment decision journal
- `/admin` - SQL query interface

### Data Model
- **portfolio** - Stock/crypto holdings
- **real_estate** - Properties with valuations
- **liabilities** - Debts with asset linking (linked_asset_type, linked_asset_id)
- **income_sources** - Recurring income tracking
- **journal_entries** - Investment decision journal
- **stock_symbols** - Cached symbols from multiple exchanges

## Supported Exchanges

| Exchange | Code | Ticker Format | Example |
|----------|------|---------------|---------|
| US (NYSE/NASDAQ) | US | SYMBOL | AAPL, MSFT |
| Tel Aviv (TASE) | TLV | SYMBOL.TA | TEVA.TA, LUMI.TA |
| Cryptocurrency | CRYPTO | SYMBOL-USD | BTC-USD, ETH-USD |

## API Endpoints

### Portfolio
- `GET /api/symbols/search?q=&exchange=` - Search stocks
- `GET /api/symbols/exchanges` - List available exchanges
- `GET /api/portfolio` - Get holdings
- `POST /api/portfolio` - Add holding

### Dashboard
- `GET /api/dashboard` - Complete financial summary
- `GET /api/insights` - AI-powered portfolio analysis

### Assets & Liabilities
- `GET/POST /api/real-estate` - Property management
- `GET/POST /api/liabilities` - Debt tracking (supports asset linking)

## Design System

Located in `/templates/styles/design-system.css`:
- Premium dark theme with soft violet accent (#7C5CFF)
- Semantic colors: green for gains, coral for losses
- Inter font family
- Responsive sidebar navigation
