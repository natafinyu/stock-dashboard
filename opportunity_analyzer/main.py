"""
Opportunity Analyzer Service

Compares individual stock valuation metrics (P/E, P/S) against major index averages
to identify potential investment opportunities.

Endpoints:
- GET /analyze/{symbol} - Analyze a stock's valuation vs market benchmarks
- GET /health - Health check
- GET /benchmarks - Get current benchmark index valuations
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
import httpx
import yfinance as yf
import os
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

app = FastAPI(
    title="Opportunity Analyzer",
    description="Stock valuation comparison service",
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

# Configuration
FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")
CACHE_TTL_SECONDS = 3600  # 1 hour cache for benchmark data

# Benchmark indices - using ETFs as proxies with fallback P/E values
# These are historical averages that get updated when real data is available
BENCHMARK_INDICES = {
    "sp500": {
        "symbol": "SPY",
        "name": "S&P 500",
        "description": "S&P 500 Index (via SPY ETF)",
        "fallback_pe": 28.5,  # Historical average P/E
        "fallback_ps": 2.8,   # Historical average P/S
        "fallback_forward_pe": 22.0
    },
    "nasdaq100": {
        "symbol": "QQQ",
        "name": "Nasdaq 100",
        "description": "Nasdaq 100 Index (via QQQ ETF)",
        "fallback_pe": 35.0,  # Tech-heavy, higher P/E
        "fallback_ps": 5.5,
        "fallback_forward_pe": 28.0
    },
    "dowjones": {
        "symbol": "DIA",
        "name": "Dow Jones",
        "description": "Dow Jones Industrial Average (via DIA ETF)",
        "fallback_pe": 24.0,  # More established companies, lower P/E
        "fallback_ps": 2.2,
        "fallback_forward_pe": 19.0
    }
}

# Cache for benchmark data
class BenchmarkCache:
    def __init__(self):
        self.cache: Dict[str, Any] = {}
        self.timestamps: Dict[str, datetime] = {}
        self.lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        with self.lock:
            if key in self.cache:
                if datetime.now() - self.timestamps[key] < timedelta(seconds=CACHE_TTL_SECONDS):
                    return self.cache[key]
                else:
                    del self.cache[key]
                    del self.timestamps[key]
        return None

    def set(self, key: str, value: Any):
        with self.lock:
            self.cache[key] = value
            self.timestamps[key] = datetime.now()

    def clear(self):
        with self.lock:
            self.cache.clear()
            self.timestamps.clear()

benchmark_cache = BenchmarkCache()


# Thread pool for running sync yfinance calls
executor = ThreadPoolExecutor(max_workers=4)

# Stock data cache to reduce API calls
stock_cache = BenchmarkCache()


async def fetch_stock_metrics_finnhub(symbol: str) -> Dict[str, Any]:
    """Fetch metrics using Finnhub API."""
    if not FINNHUB_API_KEY:
        return None

    try:
        async with httpx.AsyncClient() as client:
            # Get quote data
            quote_url = f"https://finnhub.io/api/v1/quote?symbol={symbol}&token={FINNHUB_API_KEY}"
            quote_response = await client.get(quote_url, timeout=10.0)

            if quote_response.status_code != 200:
                return None

            quote_data = quote_response.json()
            current_price = quote_data.get("c")

            if not current_price:
                return None

            # Get company profile
            profile_url = f"https://finnhub.io/api/v1/stock/profile2?symbol={symbol}&token={FINNHUB_API_KEY}"
            profile_response = await client.get(profile_url, timeout=10.0)
            profile_data = profile_response.json() if profile_response.status_code == 200 else {}

            # Get basic financials (includes P/E, P/S, etc.)
            metrics_url = f"https://finnhub.io/api/v1/stock/metric?symbol={symbol}&metric=all&token={FINNHUB_API_KEY}"
            metrics_response = await client.get(metrics_url, timeout=10.0)
            metrics = {}
            if metrics_response.status_code == 200:
                metrics = metrics_response.json().get("metric", {})

            return {
                "symbol": symbol.upper(),
                "name": profile_data.get("name") or symbol,
                "current_price": current_price,
                "pe_ratio": metrics.get("peBasicExclExtraTTM") or metrics.get("peTTM"),
                "forward_pe": metrics.get("peNormalizedAnnual"),
                "ps_ratio": metrics.get("psTTM"),
                "peg_ratio": metrics.get("pegAnnual"),
                "price_to_book": metrics.get("pbQuarterly"),
                "market_cap": profile_data.get("marketCapitalization"),
                "dividend_yield": metrics.get("dividendYieldIndicatedAnnual"),
                "beta": metrics.get("beta"),
                "fifty_two_week_high": metrics.get("52WeekHigh"),
                "fifty_two_week_low": metrics.get("52WeekLow"),
                "sector": profile_data.get("finnhubIndustry"),
                "industry": profile_data.get("finnhubIndustry"),
                "currency": profile_data.get("currency", "USD"),
                "exchange": profile_data.get("exchange"),
            }
    except Exception as e:
        print(f"Finnhub error for {symbol}: {e}")
        return None


def _fetch_yfinance_data(symbol: str) -> Dict[str, Any]:
    """Sync function to fetch data from yfinance (runs in thread pool)."""
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info

        if not info or info.get("regularMarketPrice") is None:
            return None

        return {
            "symbol": symbol.upper(),
            "name": info.get("shortName") or info.get("longName") or symbol,
            "current_price": info.get("regularMarketPrice") or info.get("currentPrice"),
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "ps_ratio": info.get("priceToSalesTrailing12Months"),
            "peg_ratio": info.get("pegRatio"),
            "price_to_book": info.get("priceToBook"),
            "market_cap": info.get("marketCap"),
            "dividend_yield": info.get("dividendYield"),
            "beta": info.get("beta"),
            "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
            "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "currency": info.get("currency", "USD"),
            "exchange": info.get("exchange"),
            "earnings_growth": info.get("earningsGrowth"),
            "revenue_growth": info.get("revenueGrowth"),
            "profit_margins": info.get("profitMargins"),
        }
    except Exception as e:
        print(f"yfinance error for {symbol}: {e}")
        return None


async def fetch_stock_metrics(symbol: str) -> Dict[str, Any]:
    """Fetch P/E, P/S, and other metrics. Uses Finnhub first, yfinance as fallback."""
    import asyncio

    # Check cache first
    cached = stock_cache.get(symbol.upper())
    if cached:
        return cached

    # Try Finnhub first (more reliable, has API key)
    result = await fetch_stock_metrics_finnhub(symbol)

    # Fallback to yfinance if Finnhub fails
    if not result:
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(executor, _fetch_yfinance_data, symbol)

    if not result:
        raise HTTPException(status_code=404, detail=f"Stock {symbol} not found or no data available")

    # Cache the result
    stock_cache.set(symbol.upper(), result)

    return result


async def fetch_benchmark_metrics(index_key: str) -> Dict[str, Any]:
    """Fetch metrics for a benchmark index ETF."""
    benchmark = BENCHMARK_INDICES.get(index_key)
    if not benchmark:
        raise ValueError(f"Unknown benchmark: {index_key}")

    # Check cache first
    cached = benchmark_cache.get(index_key)
    if cached:
        return cached

    # Try to fetch fresh data
    try:
        metrics = await fetch_stock_metrics(benchmark["symbol"])
    except HTTPException:
        # If we can't fetch, use fallback values
        metrics = {
            "symbol": benchmark["symbol"],
            "name": benchmark["name"],
            "current_price": None,
        }

    # Add benchmark metadata
    metrics["index_name"] = benchmark["name"]
    metrics["description"] = benchmark["description"]

    # Use fallback values for P/E and P/S if not available from API
    # ETFs often don't have these metrics directly available
    if not metrics.get("pe_ratio"):
        metrics["pe_ratio"] = benchmark.get("fallback_pe")
        metrics["pe_ratio_source"] = "historical_average"
    else:
        metrics["pe_ratio_source"] = "live"

    if not metrics.get("ps_ratio"):
        metrics["ps_ratio"] = benchmark.get("fallback_ps")
        metrics["ps_ratio_source"] = "historical_average"
    else:
        metrics["ps_ratio_source"] = "live"

    if not metrics.get("forward_pe"):
        metrics["forward_pe"] = benchmark.get("fallback_forward_pe")
        metrics["forward_pe_source"] = "historical_average"
    else:
        metrics["forward_pe_source"] = "live"

    # Cache the result
    benchmark_cache.set(index_key, metrics)

    return metrics


def calculate_comparison(stock_metrics: Dict, benchmark_metrics: Dict) -> Dict[str, Any]:
    """Calculate the comparison between a stock and a benchmark."""
    stock_pe = stock_metrics.get("pe_ratio")
    stock_ps = stock_metrics.get("ps_ratio")
    stock_forward_pe = stock_metrics.get("forward_pe")

    benchmark_pe = benchmark_metrics.get("pe_ratio")
    benchmark_ps = benchmark_metrics.get("ps_ratio")
    benchmark_forward_pe = benchmark_metrics.get("forward_pe")

    comparison = {
        "benchmark_name": benchmark_metrics.get("index_name"),
        "benchmark_symbol": benchmark_metrics.get("symbol"),
        "metrics": {}
    }

    # P/E comparison
    if stock_pe and benchmark_pe:
        pe_diff = stock_pe - benchmark_pe
        pe_diff_pct = (pe_diff / benchmark_pe) * 100
        comparison["metrics"]["pe_ratio"] = {
            "stock_value": round(stock_pe, 2),
            "benchmark_value": round(benchmark_pe, 2),
            "difference": round(pe_diff, 2),
            "difference_pct": round(pe_diff_pct, 2),
            "assessment": "undervalued" if pe_diff < 0 else "overvalued" if pe_diff > 0 else "fair"
        }

    # Forward P/E comparison
    if stock_forward_pe and benchmark_forward_pe:
        fpe_diff = stock_forward_pe - benchmark_forward_pe
        fpe_diff_pct = (fpe_diff / benchmark_forward_pe) * 100
        comparison["metrics"]["forward_pe"] = {
            "stock_value": round(stock_forward_pe, 2),
            "benchmark_value": round(benchmark_forward_pe, 2),
            "difference": round(fpe_diff, 2),
            "difference_pct": round(fpe_diff_pct, 2),
            "assessment": "undervalued" if fpe_diff < 0 else "overvalued" if fpe_diff > 0 else "fair"
        }

    # P/S comparison
    if stock_ps and benchmark_ps:
        ps_diff = stock_ps - benchmark_ps
        ps_diff_pct = (ps_diff / benchmark_ps) * 100
        comparison["metrics"]["ps_ratio"] = {
            "stock_value": round(stock_ps, 2),
            "benchmark_value": round(benchmark_ps, 2),
            "difference": round(ps_diff, 2),
            "difference_pct": round(ps_diff_pct, 2),
            "assessment": "undervalued" if ps_diff < 0 else "overvalued" if ps_diff > 0 else "fair"
        }

    return comparison


def generate_opportunity_score(comparisons: list) -> Dict[str, Any]:
    """Generate an overall opportunity score based on all comparisons."""
    total_pe_diff_pct = 0
    total_ps_diff_pct = 0
    pe_count = 0
    ps_count = 0

    for comp in comparisons:
        metrics = comp.get("metrics", {})
        if "pe_ratio" in metrics:
            total_pe_diff_pct += metrics["pe_ratio"]["difference_pct"]
            pe_count += 1
        if "ps_ratio" in metrics:
            total_ps_diff_pct += metrics["ps_ratio"]["difference_pct"]
            ps_count += 1

    avg_pe_diff = total_pe_diff_pct / pe_count if pe_count > 0 else None
    avg_ps_diff = total_ps_diff_pct / ps_count if ps_count > 0 else None

    # Calculate opportunity score (0-100)
    # Lower valuation relative to market = higher score
    score_components = []
    if avg_pe_diff is not None:
        pe_score = max(0, min(100, 50 - avg_pe_diff))  # -50% diff = 100, +50% diff = 0
        score_components.append(pe_score)
    if avg_ps_diff is not None:
        ps_score = max(0, min(100, 50 - avg_ps_diff))
        score_components.append(ps_score)

    overall_score = sum(score_components) / len(score_components) if score_components else None

    # Determine signal
    if overall_score is not None:
        if overall_score >= 70:
            signal = "strong_buy"
            signal_description = "Stock appears significantly undervalued relative to market"
        elif overall_score >= 55:
            signal = "buy"
            signal_description = "Stock appears moderately undervalued relative to market"
        elif overall_score >= 45:
            signal = "hold"
            signal_description = "Stock appears fairly valued relative to market"
        elif overall_score >= 30:
            signal = "sell"
            signal_description = "Stock appears moderately overvalued relative to market"
        else:
            signal = "strong_sell"
            signal_description = "Stock appears significantly overvalued relative to market"
    else:
        signal = "insufficient_data"
        signal_description = "Insufficient data to generate signal"

    return {
        "opportunity_score": round(overall_score, 1) if overall_score else None,
        "signal": signal,
        "signal_description": signal_description,
        "avg_pe_diff_vs_market": round(avg_pe_diff, 2) if avg_pe_diff else None,
        "avg_ps_diff_vs_market": round(avg_ps_diff, 2) if avg_ps_diff else None
    }


# =============================================================================
# API ENDPOINTS
# =============================================================================

@app.get("/")
async def root():
    """API root - returns service info."""
    return {
        "service": "Opportunity Analyzer",
        "version": "1.0.0",
        "description": "Compares stock valuations against major market indices",
        "endpoints": {
            "/analyze/{symbol}": "Analyze a stock's valuation vs market benchmarks",
            "/benchmarks": "Get current benchmark index valuations",
            "/health": "Health check"
        }
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@app.get("/benchmarks")
async def get_benchmarks():
    """Get current valuation metrics for all benchmark indices."""
    benchmarks = {}
    errors = []

    for key in BENCHMARK_INDICES.keys():
        try:
            metrics = await fetch_benchmark_metrics(key)
            benchmarks[key] = {
                "name": metrics.get("index_name"),
                "symbol": metrics.get("symbol"),
                "description": metrics.get("description"),
                "current_price": metrics.get("current_price"),
                "pe_ratio": metrics.get("pe_ratio"),
                "forward_pe": metrics.get("forward_pe"),
                "ps_ratio": metrics.get("ps_ratio"),
                "peg_ratio": metrics.get("peg_ratio"),
                "dividend_yield": metrics.get("dividend_yield"),
            }
        except Exception as e:
            errors.append({"benchmark": key, "error": str(e)})

    return {
        "benchmarks": benchmarks,
        "errors": errors if errors else None,
        "generated_at": datetime.now().isoformat()
    }


@app.get("/analyze/{symbol}")
async def analyze_stock(symbol: str):
    """
    Analyze a stock's valuation metrics compared to major market indices.

    Returns:
    - Stock's P/E and P/S ratios
    - Comparison against S&P 500, Nasdaq 100, and Dow Jones averages
    - Opportunity score and signal (buy/hold/sell)
    """
    symbol = symbol.upper().strip()

    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    # Fetch stock metrics
    stock_metrics = await fetch_stock_metrics(symbol)

    # Fetch benchmark metrics and calculate comparisons
    comparisons = []
    benchmark_errors = []

    for key in BENCHMARK_INDICES.keys():
        try:
            benchmark_metrics = await fetch_benchmark_metrics(key)
            comparison = calculate_comparison(stock_metrics, benchmark_metrics)
            comparisons.append(comparison)
        except Exception as e:
            benchmark_errors.append({"benchmark": key, "error": str(e)})

    # Generate opportunity score
    opportunity = generate_opportunity_score(comparisons)

    # Build response
    response = {
        "symbol": symbol,
        "name": stock_metrics.get("name"),
        "analysis_timestamp": datetime.now().isoformat(),

        "stock_metrics": {
            "current_price": stock_metrics.get("current_price"),
            "pe_ratio": stock_metrics.get("pe_ratio"),
            "forward_pe": stock_metrics.get("forward_pe"),
            "ps_ratio": stock_metrics.get("ps_ratio"),
            "peg_ratio": stock_metrics.get("peg_ratio"),
            "price_to_book": stock_metrics.get("price_to_book"),
            "market_cap": stock_metrics.get("market_cap"),
            "dividend_yield": stock_metrics.get("dividend_yield"),
            "beta": stock_metrics.get("beta"),
            "fifty_two_week_high": stock_metrics.get("fifty_two_week_high"),
            "fifty_two_week_low": stock_metrics.get("fifty_two_week_low"),
            "sector": stock_metrics.get("sector"),
            "industry": stock_metrics.get("industry"),
            "exchange": stock_metrics.get("exchange"),
        },

        "benchmark_comparisons": comparisons,

        "opportunity_assessment": opportunity,

        "disclaimer": "This analysis is for informational purposes only and should not be considered financial advice. Always conduct your own research before making investment decisions."
    }

    if benchmark_errors:
        response["benchmark_errors"] = benchmark_errors

    return response


@app.post("/clear-cache")
async def clear_cache():
    """Clear the benchmark cache."""
    benchmark_cache.clear()
    return {"status": "cache_cleared", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8002))
    uvicorn.run(app, host="0.0.0.0", port=port)
