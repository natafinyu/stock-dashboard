"""
Opportunity Analyzer Service

Multi-factor stock analysis engine that evaluates investment opportunities
using five key dimensions:
- Momentum (30%): 52-week position, price trends
- Valuation (20%): P/E, P/S vs peers and market
- Growth-Adjusted (20%): PEG ratio, revenue/earnings growth
- Quality (15%): ROE, margins, debt levels
- Analyst Sentiment (15%): Price target upside, recommendations

Endpoints:
- GET /analyze/{symbol} - Analyze a stock's valuation vs market benchmarks
- GET /health - Health check
- GET /benchmarks - Get current benchmark index valuations
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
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
import anthropic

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
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CACHE_TTL_SECONDS = 3600  # 1 hour cache for benchmark data

# Initialize Anthropic client
anthropic_client = None
if ANTHROPIC_API_KEY:
    anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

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


# Thread pool for running sync yfinance calls - increased for batch processing
executor = ThreadPoolExecutor(max_workers=20)

# Stock data cache to reduce API calls
stock_cache = BenchmarkCache()

# Peer group cache
peer_group_cache = BenchmarkCache()

# Peer Group Agent prompt
PEER_GROUP_PROMPT = """You are a financial data agent.

Input: a public stock ticker.

Task:
1. Identify the most relevant peer-group ETF for the company's primary industry (not broad indices like S&P 500 or Nasdaq 100).
2. Return:
   - Peer group ETF ticker
   - ETF name
   - Current P/E of the ETF (use your knowledge of typical sector valuations)
   - Current P/S of the ETF (use your knowledge of typical sector valuations)

Rules:
- Choose the most industry-specific ETF available.
- If multiple exist, select the most widely used benchmark.
- If data is unavailable, return "N/A" without explanation.
- Output must be concise JSON only.

Output format:
{
  "ticker": "<input ticker>",
  "peer_etf": "<ETF ticker>",
  "etf_name": "<ETF full name>",
  "pe": <number or "N/A">,
  "ps": <number or "N/A">
}"""


async def get_peer_group_etf(symbol: str) -> Optional[Dict[str, Any]]:
    """Use Claude to identify the most relevant peer-group ETF for a stock."""
    if not anthropic_client:
        print("Anthropic client not initialized - skipping peer group analysis")
        return None

    # Check cache first
    cached = peer_group_cache.get(f"peer_{symbol.upper()}")
    if cached:
        return cached

    try:
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=256,
            messages=[
                {
                    "role": "user",
                    "content": f"{PEER_GROUP_PROMPT}\n\nInput ticker: {symbol.upper()}"
                }
            ]
        )

        # Parse the response
        response_text = message.content[0].text.strip()

        # Extract JSON from response (handle potential markdown code blocks)
        if "```json" in response_text:
            response_text = response_text.split("```json")[1].split("```")[0].strip()
        elif "```" in response_text:
            response_text = response_text.split("```")[1].split("```")[0].strip()

        peer_data = json.loads(response_text)

        # Validate the response
        if peer_data.get("peer_etf") and peer_data.get("peer_etf") != "N/A":
            # Try to fetch live metrics for the peer ETF
            live_metrics = await fetch_stock_metrics(peer_data["peer_etf"])
            if live_metrics:
                # Update with live data if available
                if live_metrics.get("pe_ratio"):
                    peer_data["pe"] = live_metrics["pe_ratio"]
                if live_metrics.get("ps_ratio"):
                    peer_data["ps"] = live_metrics["ps_ratio"]

            # Cache the result
            peer_group_cache.set(f"peer_{symbol.upper()}", peer_data)
            return peer_data

        return None

    except Exception as e:
        print(f"Peer group agent error for {symbol}: {e}")
        return None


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

        # Get current price
        current_price = info.get("regularMarketPrice") or info.get("currentPrice")

        # Calculate 52-week position (0 = at low, 100 = at high)
        fifty_two_week_high = info.get("fiftyTwoWeekHigh")
        fifty_two_week_low = info.get("fiftyTwoWeekLow")
        fifty_two_week_position = None
        if fifty_two_week_high and fifty_two_week_low and current_price:
            range_size = fifty_two_week_high - fifty_two_week_low
            if range_size > 0:
                fifty_two_week_position = ((current_price - fifty_two_week_low) / range_size) * 100

        # Get moving averages for momentum
        fifty_day_avg = info.get("fiftyDayAverage")
        two_hundred_day_avg = info.get("twoHundredDayAverage")

        # Calculate price vs moving averages
        price_vs_50ma = None
        price_vs_200ma = None
        if current_price and fifty_day_avg:
            price_vs_50ma = ((current_price - fifty_day_avg) / fifty_day_avg) * 100
        if current_price and two_hundred_day_avg:
            price_vs_200ma = ((current_price - two_hundred_day_avg) / two_hundred_day_avg) * 100

        return {
            "symbol": symbol.upper(),
            "name": info.get("shortName") or info.get("longName") or symbol,
            "current_price": current_price,
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "ps_ratio": info.get("priceToSalesTrailing12Months"),
            "peg_ratio": info.get("pegRatio"),
            "price_to_book": info.get("priceToBook"),
            "market_cap": info.get("marketCap"),
            "dividend_yield": info.get("dividendYield"),
            "beta": info.get("beta"),
            "fifty_two_week_high": fifty_two_week_high,
            "fifty_two_week_low": fifty_two_week_low,
            "fifty_two_week_position": fifty_two_week_position,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "currency": info.get("currency", "USD"),
            "exchange": info.get("exchange"),
            # Growth metrics
            "earnings_growth": info.get("earningsGrowth"),
            "revenue_growth": info.get("revenueGrowth"),
            "earnings_quarterly_growth": info.get("earningsQuarterlyGrowth"),
            # Quality metrics
            "profit_margins": info.get("profitMargins"),
            "operating_margins": info.get("operatingMargins"),
            "gross_margins": info.get("grossMargins"),
            "return_on_equity": info.get("returnOnEquity"),
            "return_on_assets": info.get("returnOnAssets"),
            "debt_to_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
            "free_cash_flow": info.get("freeCashflow"),
            # Momentum metrics
            "fifty_day_average": fifty_day_avg,
            "two_hundred_day_average": two_hundred_day_avg,
            "price_vs_50ma": price_vs_50ma,
            "price_vs_200ma": price_vs_200ma,
            # Analyst sentiment
            "target_mean_price": info.get("targetMeanPrice"),
            "target_high_price": info.get("targetHighPrice"),
            "target_low_price": info.get("targetLowPrice"),
            "recommendation_key": info.get("recommendationKey"),
            "number_of_analyst_opinions": info.get("numberOfAnalystOpinions"),
        }
    except Exception as e:
        print(f"yfinance error for {symbol}: {e}")
        return None


async def fetch_stock_metrics(symbol: str) -> Dict[str, Any]:
    """Fetch P/E, P/S, and other metrics. Prioritizes yfinance for more complete data."""
    import asyncio

    # Check cache first
    cached = stock_cache.get(symbol.upper())
    if cached:
        return cached

    # Try yfinance first - has more complete data (momentum, quality metrics)
    loop = asyncio.get_event_loop()
    result = None

    # Retry yfinance up to 2 times with small delay
    for attempt in range(2):
        try:
            result = await loop.run_in_executor(executor, _fetch_yfinance_data, symbol)
            if result:
                break
        except Exception as e:
            print(f"yfinance attempt {attempt + 1} failed for {symbol}: {e}")
        if attempt < 1:
            await asyncio.sleep(0.5)  # Brief delay before retry

    # Fallback to Finnhub if yfinance fails
    if not result:
        result = await fetch_stock_metrics_finnhub(symbol)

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


def generate_opportunity_score(comparisons: list, include_peer_weight: bool = False) -> Dict[str, Any]:
    """Generate an overall opportunity score based on all comparisons.

    When include_peer_weight is True, peer group comparisons are weighted 4x
    since they are the most relevant comparison (apples to apples).
    """
    total_pe_diff_pct = 0
    total_ps_diff_pct = 0
    pe_weight_total = 0
    ps_weight_total = 0

    peer_group_pe_diff = None
    peer_group_ps_diff = None

    for comp in comparisons:
        metrics = comp.get("metrics", {})
        is_peer = comp.get("is_peer_group", False)
        # Peer group weighted 4x - most relevant comparison
        weight = 4.0 if (is_peer and include_peer_weight) else 1.0

        if "pe_ratio" in metrics:
            diff_pct = metrics["pe_ratio"]["difference_pct"]
            total_pe_diff_pct += diff_pct * weight
            pe_weight_total += weight
            if is_peer:
                peer_group_pe_diff = diff_pct

        if "ps_ratio" in metrics:
            diff_pct = metrics["ps_ratio"]["difference_pct"]
            total_ps_diff_pct += diff_pct * weight
            ps_weight_total += weight
            if is_peer:
                peer_group_ps_diff = diff_pct

    avg_pe_diff = total_pe_diff_pct / pe_weight_total if pe_weight_total > 0 else None
    avg_ps_diff = total_ps_diff_pct / ps_weight_total if ps_weight_total > 0 else None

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

    result = {
        "opportunity_score": round(overall_score, 1) if overall_score else None,
        "signal": signal,
        "signal_description": signal_description,
        "avg_pe_diff_vs_market": round(avg_pe_diff, 2) if avg_pe_diff else None,
        "avg_ps_diff_vs_market": round(avg_ps_diff, 2) if avg_ps_diff else None
    }

    # Add peer group specific differences if available
    if peer_group_pe_diff is not None:
        result["peer_group_pe_diff"] = round(peer_group_pe_diff, 2)
    if peer_group_ps_diff is not None:
        result["peer_group_ps_diff"] = round(peer_group_ps_diff, 2)

    return result


# =============================================================================
# ENHANCED MULTI-FACTOR SCORING SYSTEM
# =============================================================================

# Weight distribution for each factor (total = 100%)
SCORE_WEIGHTS = {
    "momentum": 0.30,       # 30% - Highest weight as requested
    "valuation": 0.20,      # 20%
    "growth": 0.20,         # 20%
    "quality": 0.15,        # 15%
    "sentiment": 0.15,      # 15%
}


def calculate_momentum_score(stock_metrics: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate momentum score (0-100) based on:
    - 52-week position (higher = more momentum)
    - Price vs 50-day MA (above = bullish)
    - Price vs 200-day MA (above = bullish)

    Higher score = stronger momentum
    """
    scores = []
    details = {}

    # 52-week position (0-100 already)
    fifty_two_week_pos = stock_metrics.get("fifty_two_week_position")
    if fifty_two_week_pos is not None:
        # Score: position in range (70 at high is good momentum, not 100 to avoid buying at peak)
        # Optimal is 60-80 range
        if fifty_two_week_pos >= 90:
            pos_score = 70  # Near highs - caution
        elif fifty_two_week_pos >= 60:
            pos_score = 90  # Sweet spot - strong momentum, room to grow
        elif fifty_two_week_pos >= 40:
            pos_score = 70  # Middle - neutral momentum
        elif fifty_two_week_pos >= 20:
            pos_score = 50  # Lower half - weak momentum
        else:
            pos_score = 30  # Near lows - potential value but weak momentum
        scores.append(pos_score)
        details["52_week_position"] = {
            "value": round(fifty_two_week_pos, 1),
            "score": pos_score,
            "interpretation": "strong" if pos_score >= 70 else "moderate" if pos_score >= 50 else "weak"
        }

    # Price vs 50-day MA
    price_vs_50ma = stock_metrics.get("price_vs_50ma")
    if price_vs_50ma is not None:
        # Above 50MA is bullish, below is bearish
        # Score: +10% above = 80, at MA = 50, -10% below = 20
        ma50_score = max(0, min(100, 50 + (price_vs_50ma * 3)))
        scores.append(ma50_score)
        details["price_vs_50ma"] = {
            "value": round(price_vs_50ma, 2),
            "score": round(ma50_score, 1),
            "interpretation": "bullish" if price_vs_50ma > 0 else "bearish"
        }

    # Price vs 200-day MA (longer term trend)
    price_vs_200ma = stock_metrics.get("price_vs_200ma")
    if price_vs_200ma is not None:
        # Above 200MA is bullish, below is bearish
        ma200_score = max(0, min(100, 50 + (price_vs_200ma * 2)))
        scores.append(ma200_score)
        details["price_vs_200ma"] = {
            "value": round(price_vs_200ma, 2),
            "score": round(ma200_score, 1),
            "interpretation": "bullish" if price_vs_200ma > 0 else "bearish"
        }

    # Calculate weighted average (50MA and 200MA equally weighted, 52-week position weighted more)
    if scores:
        final_score = sum(scores) / len(scores)
    else:
        final_score = None

    return {
        "score": round(final_score, 1) if final_score else None,
        "weight": SCORE_WEIGHTS["momentum"],
        "details": details,
        "data_available": len(scores) > 0
    }


def calculate_valuation_score(stock_metrics: Dict[str, Any], comparisons: list) -> Dict[str, Any]:
    """
    Calculate valuation score (0-100) based on:
    - P/E vs market and peers
    - P/S vs market and peers

    Lower valuation relative to benchmarks = higher score
    Peer group comparisons are weighted 4x (most relevant comparison)
    """
    pe_diffs = []
    ps_diffs = []
    details = {}

    for comp in comparisons:
        metrics = comp.get("metrics", {})
        is_peer = comp.get("is_peer_group", False)
        # Peer group weighted 4x - it's the most relevant comparison
        weight = 4.0 if is_peer else 1.0

        if "pe_ratio" in metrics:
            pe_diffs.append((metrics["pe_ratio"]["difference_pct"], weight))
        if "ps_ratio" in metrics:
            ps_diffs.append((metrics["ps_ratio"]["difference_pct"], weight))

    scores = []

    # P/E score: Lower than market = higher score
    if pe_diffs:
        weighted_pe_diff = sum(d * w for d, w in pe_diffs) / sum(w for _, w in pe_diffs)
        # -50% diff = 100 score, +50% diff = 0 score
        pe_score = max(0, min(100, 50 - weighted_pe_diff))
        scores.append(pe_score)
        details["pe_ratio"] = {
            "avg_diff_vs_market": round(weighted_pe_diff, 2),
            "score": round(pe_score, 1),
            "interpretation": "undervalued" if weighted_pe_diff < -10 else "fair" if weighted_pe_diff < 10 else "overvalued"
        }

    # P/S score: Lower than market = higher score
    if ps_diffs:
        weighted_ps_diff = sum(d * w for d, w in ps_diffs) / sum(w for _, w in ps_diffs)
        ps_score = max(0, min(100, 50 - weighted_ps_diff))
        scores.append(ps_score)
        details["ps_ratio"] = {
            "avg_diff_vs_market": round(weighted_ps_diff, 2),
            "score": round(ps_score, 1),
            "interpretation": "undervalued" if weighted_ps_diff < -10 else "fair" if weighted_ps_diff < 10 else "overvalued"
        }

    final_score = sum(scores) / len(scores) if scores else None

    return {
        "score": round(final_score, 1) if final_score else None,
        "weight": SCORE_WEIGHTS["valuation"],
        "details": details,
        "data_available": len(scores) > 0
    }


def calculate_growth_score(stock_metrics: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate growth-adjusted score (0-100) based on:
    - PEG ratio (P/E divided by growth rate) - lower is better
    - Revenue growth rate
    - Earnings growth rate

    Higher growth at reasonable valuations = higher score
    """
    scores = []
    details = {}

    # PEG Ratio (Price/Earnings to Growth)
    peg_ratio = stock_metrics.get("peg_ratio")
    if peg_ratio is not None and peg_ratio > 0:
        # PEG < 1 = undervalued, PEG > 2 = overvalued
        # Score: PEG 0.5 = 100, PEG 1 = 75, PEG 2 = 25, PEG 3+ = 0
        if peg_ratio <= 0.5:
            peg_score = 100
        elif peg_ratio <= 1:
            peg_score = 100 - (peg_ratio - 0.5) * 50  # 100 to 75
        elif peg_ratio <= 2:
            peg_score = 75 - (peg_ratio - 1) * 50  # 75 to 25
        else:
            peg_score = max(0, 25 - (peg_ratio - 2) * 25)  # 25 to 0
        scores.append(peg_score)
        details["peg_ratio"] = {
            "value": round(peg_ratio, 2),
            "score": round(peg_score, 1),
            "interpretation": "attractive" if peg_ratio < 1 else "fair" if peg_ratio < 2 else "expensive"
        }

    # Revenue Growth
    revenue_growth = stock_metrics.get("revenue_growth")
    if revenue_growth is not None:
        # Convert to percentage and score
        # 30%+ growth = 100, 0% = 50, -20% = 0
        growth_pct = revenue_growth * 100
        rev_score = max(0, min(100, 50 + growth_pct * 1.67))
        scores.append(rev_score)
        details["revenue_growth"] = {
            "value": round(growth_pct, 1),
            "score": round(rev_score, 1),
            "interpretation": "strong" if growth_pct > 15 else "moderate" if growth_pct > 0 else "declining"
        }

    # Earnings Growth
    earnings_growth = stock_metrics.get("earnings_growth")
    if earnings_growth is not None:
        growth_pct = earnings_growth * 100
        earn_score = max(0, min(100, 50 + growth_pct * 1.67))
        scores.append(earn_score)
        details["earnings_growth"] = {
            "value": round(growth_pct, 1),
            "score": round(earn_score, 1),
            "interpretation": "strong" if growth_pct > 15 else "moderate" if growth_pct > 0 else "declining"
        }

    final_score = sum(scores) / len(scores) if scores else None

    return {
        "score": round(final_score, 1) if final_score else None,
        "weight": SCORE_WEIGHTS["growth"],
        "details": details,
        "data_available": len(scores) > 0
    }


def calculate_quality_score(stock_metrics: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate quality score (0-100) based on:
    - Return on Equity (ROE) - higher is better
    - Profit margins - higher is better
    - Debt to Equity - lower is better

    Higher quality fundamentals = higher score
    """
    scores = []
    details = {}

    # Return on Equity
    roe = stock_metrics.get("return_on_equity")
    if roe is not None:
        # ROE 20%+ = excellent, 15% = good, 10% = average, <5% = poor
        roe_pct = roe * 100
        if roe_pct >= 20:
            roe_score = 90 + min(10, (roe_pct - 20) / 2)  # 90-100
        elif roe_pct >= 15:
            roe_score = 70 + (roe_pct - 15) * 4  # 70-90
        elif roe_pct >= 10:
            roe_score = 50 + (roe_pct - 10) * 4  # 50-70
        elif roe_pct >= 0:
            roe_score = roe_pct * 5  # 0-50
        else:
            roe_score = 0  # Negative ROE
        scores.append(roe_score)
        details["return_on_equity"] = {
            "value": round(roe_pct, 1),
            "score": round(roe_score, 1),
            "interpretation": "excellent" if roe_pct >= 20 else "good" if roe_pct >= 15 else "average" if roe_pct >= 10 else "poor"
        }

    # Profit Margins
    profit_margin = stock_metrics.get("profit_margins")
    if profit_margin is not None:
        margin_pct = profit_margin * 100
        # 20%+ margin = excellent, 10% = good, 5% = average, <0% = poor
        if margin_pct >= 20:
            margin_score = 90 + min(10, (margin_pct - 20) / 3)
        elif margin_pct >= 10:
            margin_score = 70 + (margin_pct - 10) * 2
        elif margin_pct >= 5:
            margin_score = 50 + (margin_pct - 5) * 4
        elif margin_pct >= 0:
            margin_score = margin_pct * 10
        else:
            margin_score = max(0, 20 + margin_pct)  # Negative margins
        scores.append(margin_score)
        details["profit_margins"] = {
            "value": round(margin_pct, 1),
            "score": round(margin_score, 1),
            "interpretation": "excellent" if margin_pct >= 20 else "good" if margin_pct >= 10 else "average" if margin_pct >= 5 else "poor"
        }

    # Debt to Equity (lower is better)
    debt_to_equity = stock_metrics.get("debt_to_equity")
    if debt_to_equity is not None and debt_to_equity >= 0:
        # D/E 0 = 100, D/E 0.5 = 75, D/E 1 = 50, D/E 2 = 25, D/E 3+ = 0
        if debt_to_equity <= 0.5:
            de_score = 100 - debt_to_equity * 50  # 100 to 75
        elif debt_to_equity <= 1:
            de_score = 75 - (debt_to_equity - 0.5) * 50  # 75 to 50
        elif debt_to_equity <= 2:
            de_score = 50 - (debt_to_equity - 1) * 25  # 50 to 25
        else:
            de_score = max(0, 25 - (debt_to_equity - 2) * 25)  # 25 to 0
        scores.append(de_score)
        details["debt_to_equity"] = {
            "value": round(debt_to_equity, 2),
            "score": round(de_score, 1),
            "interpretation": "low" if debt_to_equity < 0.5 else "moderate" if debt_to_equity < 1 else "high"
        }

    final_score = sum(scores) / len(scores) if scores else None

    return {
        "score": round(final_score, 1) if final_score else None,
        "weight": SCORE_WEIGHTS["quality"],
        "details": details,
        "data_available": len(scores) > 0
    }


def calculate_sentiment_score(stock_metrics: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate analyst sentiment score (0-100) based on:
    - Price target upside/downside
    - Analyst recommendation consensus

    Higher upside potential and bullish ratings = higher score
    """
    scores = []
    details = {}

    # Price target upside
    current_price = stock_metrics.get("current_price")
    target_price = stock_metrics.get("target_mean_price")
    if current_price and target_price and current_price > 0:
        upside_pct = ((target_price - current_price) / current_price) * 100
        # 30%+ upside = 100, 0% = 50, -20% downside = 0
        target_score = max(0, min(100, 50 + upside_pct * 1.67))
        scores.append(target_score)
        details["price_target"] = {
            "current": round(current_price, 2),
            "target": round(target_price, 2),
            "upside_pct": round(upside_pct, 1),
            "score": round(target_score, 1),
            "interpretation": "bullish" if upside_pct > 15 else "neutral" if upside_pct > -5 else "bearish"
        }

    # Analyst recommendation
    recommendation = stock_metrics.get("recommendation_key")
    if recommendation:
        rec_scores = {
            "strongBuy": 100,
            "buy": 80,
            "hold": 50,
            "sell": 20,
            "strongSell": 0
        }
        rec_score = rec_scores.get(recommendation, 50)
        scores.append(rec_score)
        details["recommendation"] = {
            "value": recommendation,
            "score": rec_score,
            "analyst_count": stock_metrics.get("number_of_analyst_opinions")
        }

    final_score = sum(scores) / len(scores) if scores else None

    return {
        "score": round(final_score, 1) if final_score else None,
        "weight": SCORE_WEIGHTS["sentiment"],
        "details": details,
        "data_available": len(scores) > 0
    }


def calculate_value_opportunity_bonus(stock_metrics: Dict[str, Any], quality_score: float) -> Dict[str, Any]:
    """
    Calculate Value Opportunity bonus for stocks near 52-week lows with strong fundamentals.

    A stock near its 52-week low with solid quality metrics (good ROE, low debt, positive margins)
    represents a potential value opportunity - a quality company that's beaten down.

    Returns bonus points (0-15) to add to overall score.
    """
    fifty_two_week_pos = stock_metrics.get("fifty_two_week_position")

    if fifty_two_week_pos is None:
        return {"bonus": 0, "triggered": False, "reason": None}

    # Only applies to stocks in the lower 30% of their 52-week range
    if fifty_two_week_pos > 30:
        return {"bonus": 0, "triggered": False, "reason": None}

    # Check quality metrics
    roe = stock_metrics.get("return_on_equity")
    debt_to_equity = stock_metrics.get("debt_to_equity")
    profit_margin = stock_metrics.get("profit_margins")

    quality_signals = 0
    quality_details = []

    # Good ROE (> 10%)
    if roe is not None and roe > 0.10:
        quality_signals += 1
        quality_details.append(f"ROE {roe*100:.1f}%")

    # Manageable debt (D/E < 100)
    if debt_to_equity is not None and debt_to_equity < 100:
        quality_signals += 1
        quality_details.append(f"D/E {debt_to_equity:.1f}")

    # Positive profit margin
    if profit_margin is not None and profit_margin > 0:
        quality_signals += 1
        quality_details.append(f"Margin {profit_margin*100:.1f}%")

    # Also consider quality score if available
    if quality_score is not None and quality_score >= 50:
        quality_signals += 1
        quality_details.append(f"Quality score {quality_score:.0f}")

    # Need at least 2 quality signals to qualify for bonus
    if quality_signals < 2:
        return {"bonus": 0, "triggered": False, "reason": "Near 52W low but insufficient quality metrics"}

    # Calculate bonus based on how low the stock is and quality strength
    # Lower position + more quality signals = bigger bonus
    position_factor = (30 - fifty_two_week_pos) / 30  # 0 to 1 (1 = at 52W low)
    quality_factor = min(quality_signals / 4, 1)  # 0 to 1

    # Max bonus of 15 points
    bonus = round(15 * position_factor * quality_factor, 1)

    reason = f"Value opportunity: {fifty_two_week_pos:.0f}% of 52W range with {', '.join(quality_details)}"

    return {
        "bonus": bonus,
        "triggered": True,
        "reason": reason,
        "position": fifty_two_week_pos,
        "quality_signals": quality_signals,
        "details": quality_details
    }


def generate_enhanced_opportunity_score(stock_metrics: Dict[str, Any], comparisons: list) -> Dict[str, Any]:
    """
    Generate comprehensive multi-factor opportunity score.

    Weights:
    - Momentum: 30%
    - Valuation: 20%
    - Growth: 20%
    - Quality: 15%
    - Sentiment: 15%

    Plus: Value Opportunity Bonus (up to +15 points) for quality stocks near 52-week lows
    """
    # Calculate individual factor scores
    momentum = calculate_momentum_score(stock_metrics)
    valuation = calculate_valuation_score(stock_metrics, comparisons)
    growth = calculate_growth_score(stock_metrics)
    quality = calculate_quality_score(stock_metrics)
    sentiment = calculate_sentiment_score(stock_metrics)

    factor_scores = {
        "momentum": momentum,
        "valuation": valuation,
        "growth": growth,
        "quality": quality,
        "sentiment": sentiment
    }

    # Calculate weighted overall score
    weighted_sum = 0
    weight_sum = 0

    for factor_name, factor_data in factor_scores.items():
        if factor_data["score"] is not None and factor_data["data_available"]:
            weighted_sum += factor_data["score"] * factor_data["weight"]
            weight_sum += factor_data["weight"]

    # Normalize if not all factors have data
    if weight_sum > 0:
        overall_score = weighted_sum / weight_sum
    else:
        overall_score = None

    # Calculate Value Opportunity Bonus
    value_opportunity = calculate_value_opportunity_bonus(
        stock_metrics,
        quality["score"] if quality["data_available"] else None
    )

    # Apply bonus to overall score
    if overall_score is not None and value_opportunity["bonus"] > 0:
        overall_score = min(100, overall_score + value_opportunity["bonus"])

    # Add value opportunity to factor scores for display
    factor_scores["value_opportunity"] = {
        "score": value_opportunity["bonus"] if value_opportunity["triggered"] else None,
        "weight": 0,  # It's a bonus, not a weighted factor
        "data_available": value_opportunity["triggered"],
        "details": value_opportunity
    }

    # Determine signal based on overall score
    if overall_score is not None:
        if overall_score >= 75:
            signal = "strong_buy"
            signal_description = "Strong momentum with attractive valuation and quality fundamentals"
        elif overall_score >= 60:
            signal = "buy"
            signal_description = "Positive momentum and reasonable valuation metrics"
        elif overall_score >= 45:
            signal = "hold"
            signal_description = "Mixed signals - consider position size and risk tolerance"
        elif overall_score >= 30:
            signal = "sell"
            signal_description = "Weak momentum or concerning valuation/quality metrics"
        else:
            signal = "strong_sell"
            signal_description = "Multiple negative factors - high risk position"
    else:
        signal = "insufficient_data"
        signal_description = "Insufficient data to generate comprehensive signal"

    # Find strongest and weakest factors
    scored_factors = [(name, data["score"]) for name, data in factor_scores.items() if data["score"] is not None]
    strongest = max(scored_factors, key=lambda x: x[1]) if scored_factors else None
    weakest = min(scored_factors, key=lambda x: x[1]) if scored_factors else None

    return {
        "opportunity_score": round(overall_score, 1) if overall_score is not None else None,
        "signal": signal,
        "signal_description": signal_description,
        "factor_scores": factor_scores,
        "strongest_factor": strongest[0] if strongest else None,
        "weakest_factor": weakest[0] if weakest else None,
        "data_completeness": round((weight_sum / 1.0) * 100, 0),  # % of factors with data
        "weights_used": SCORE_WEIGHTS
    }


def get_score_color(score: float) -> str:
    """Get color based on score value."""
    if score is None:
        return "#9ca3af"
    if score >= 70:
        return "#10b981"  # Green
    elif score >= 50:
        return "#fbbf24"  # Yellow
    else:
        return "#ef4444"  # Red


def render_analysis_html(data: Dict[str, Any]) -> str:
    """Render analysis data as a beautiful HTML page."""

    # Determine colors based on signal
    signal = data.get("opportunity_assessment", {}).get("signal", "hold")
    signal_colors = {
        "strong_buy": ("#10b981", "#065f46", "Strong Buy"),
        "buy": ("#34d399", "#047857", "Buy"),
        "hold": ("#fbbf24", "#92400e", "Hold"),
        "sell": ("#f87171", "#b91c1c", "Sell"),
        "strong_sell": ("#ef4444", "#7f1d1d", "Strong Sell"),
        "insufficient_data": ("#9ca3af", "#4b5563", "Insufficient Data")
    }
    signal_color, signal_bg, signal_text = signal_colors.get(signal, signal_colors["hold"])

    # Pre-compute stock metrics for clean HTML
    stock_metrics = data.get("stock_metrics", {})
    current_price = stock_metrics.get("current_price", 0) or 0
    pe_ratio = stock_metrics.get("pe_ratio")
    forward_pe = stock_metrics.get("forward_pe")
    ps_ratio = stock_metrics.get("ps_ratio")
    price_to_book = stock_metrics.get("price_to_book")
    dividend_yield = stock_metrics.get("dividend_yield", 0) or 0
    beta = stock_metrics.get("beta")
    fifty_two_week_low = stock_metrics.get("fifty_two_week_low", 0) or 0
    fifty_two_week_high = stock_metrics.get("fifty_two_week_high", 0) or 0

    # Format values
    pe_str = f"{pe_ratio:.2f}" if pe_ratio else "N/A"
    fpe_str = f"{forward_pe:.2f}" if forward_pe else "N/A"
    ps_str = f"{ps_ratio:.2f}" if ps_ratio else "N/A"
    pb_str = f"{price_to_book:.2f}" if price_to_book else "N/A"
    div_str = f"{dividend_yield*100:.2f}%"
    beta_str = f"{beta:.2f}" if beta else "N/A"
    range_str = f"${fifty_two_week_low:.0f} - ${fifty_two_week_high:.0f}"
    price_str = f"${current_price:.2f}"

    # Format market cap
    market_cap = stock_metrics.get("market_cap")
    if market_cap:
        if market_cap >= 1_000_000_000_000:
            market_cap_str = f"${market_cap/1_000_000_000_000:.2f}T"
        elif market_cap >= 1_000_000_000:
            market_cap_str = f"${market_cap/1_000_000_000:.2f}B"
        elif market_cap >= 1_000_000:
            market_cap_str = f"${market_cap/1_000_000:.2f}M"
        else:
            market_cap_str = f"${market_cap:,.0f}"
    else:
        market_cap_str = "N/A"

    # Pre-compute opportunity assessment values (enhanced multi-factor)
    opportunity = data.get("opportunity_assessment", {})
    score = opportunity.get("opportunity_score")
    score_str = f"{score:.0f}" if score is not None else "N/A"
    signal_desc = opportunity.get("signal_description", "")

    # Factor scores
    factor_scores = opportunity.get("factor_scores", {})
    momentum_data = factor_scores.get("momentum", {})
    valuation_data = factor_scores.get("valuation", {})
    growth_data = factor_scores.get("growth", {})
    quality_data = factor_scores.get("quality", {})
    sentiment_data = factor_scores.get("sentiment", {})

    momentum_score = momentum_data.get("score")
    valuation_score = valuation_data.get("score")
    growth_score = growth_data.get("score")
    quality_score = quality_data.get("score")
    sentiment_score = sentiment_data.get("score")

    # Legacy valuation data for backward compatibility
    legacy = data.get("legacy_valuation_assessment", {})
    avg_pe_diff = legacy.get("avg_pe_diff_vs_market")
    avg_ps_diff = legacy.get("avg_ps_diff_vs_market")

    pe_diff_color = "#10b981" if (avg_pe_diff or 0) < 0 else "#ef4444"
    ps_diff_color = "#10b981" if (avg_ps_diff or 0) < 0 else "#ef4444"
    pe_diff_str = f"{'+' if avg_pe_diff and avg_pe_diff > 0 else ''}{avg_pe_diff}%" if avg_pe_diff else "N/A"
    ps_diff_str = f"{'+' if avg_ps_diff and avg_ps_diff > 0 else ''}{avg_ps_diff}%" if avg_ps_diff else "N/A"

    # Build benchmark comparison rows
    benchmark_rows = ""
    for comp in data.get("benchmark_comparisons", []):
        benchmark_name = comp.get("benchmark_name", "")
        metrics = comp.get("metrics", {})

        pe_data = metrics.get("pe_ratio", {})
        ps_data = metrics.get("ps_ratio", {})
        fpe_data = metrics.get("forward_pe", {})

        def get_diff_class(assessment):
            if assessment == "undervalued":
                return "positive"
            elif assessment == "overvalued":
                return "negative"
            return "neutral"

        def format_diff(diff_pct, assessment):
            if diff_pct is None:
                return "N/A", "neutral"
            sign = "+" if diff_pct > 0 else ""
            cls = get_diff_class(assessment)
            return f"{sign}{diff_pct:.1f}%", cls

        pe_diff_str, pe_cls = format_diff(pe_data.get("difference_pct"), pe_data.get("assessment"))
        ps_diff_str, ps_cls = format_diff(ps_data.get("difference_pct"), ps_data.get("assessment"))
        fpe_diff_str, fpe_cls = format_diff(fpe_data.get("difference_pct"), fpe_data.get("assessment"))

        benchmark_rows += f"""
        <tr>
            <td class="benchmark-name">{benchmark_name}</td>
            <td>{pe_data.get('stock_value', 'N/A')}</td>
            <td>{pe_data.get('benchmark_value', 'N/A')}</td>
            <td class="{pe_cls}">{pe_diff_str}</td>
            <td>{ps_data.get('stock_value', 'N/A')}</td>
            <td>{ps_data.get('benchmark_value', 'N/A')}</td>
            <td class="{ps_cls}">{ps_diff_str}</td>
        </tr>
        """

    html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{data.get('symbol', 'Stock')} - Opportunity Analysis</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            min-height: 100vh;
            color: #e2e8f0;
            padding: 2rem;
        }}

        .container {{
            max-width: 1200px;
            margin: 0 auto;
        }}

        .header {{
            text-align: center;
            margin-bottom: 2rem;
        }}

        .symbol {{
            font-size: 3rem;
            font-weight: 800;
            color: #fff;
            margin-bottom: 0.5rem;
        }}

        .company-name {{
            font-size: 1.25rem;
            color: #94a3b8;
            margin-bottom: 1rem;
        }}

        .price {{
            font-size: 2rem;
            color: #fff;
        }}

        .signal-badge {{
            display: inline-block;
            padding: 0.75rem 2rem;
            border-radius: 9999px;
            font-size: 1.25rem;
            font-weight: 700;
            text-transform: uppercase;
            background: {signal_color};
            color: #fff;
            margin: 1.5rem 0;
            box-shadow: 0 4px 15px {signal_color}40;
        }}

        .score-section {{
            display: flex;
            justify-content: center;
            gap: 3rem;
            margin: 2rem 0;
            flex-wrap: wrap;
        }}

        .score-card {{
            background: rgba(255,255,255,0.05);
            border-radius: 1rem;
            padding: 1.5rem 2.5rem;
            text-align: center;
            border: 1px solid rgba(255,255,255,0.1);
        }}

        .score-value {{
            font-size: 3rem;
            font-weight: 800;
            color: {signal_color};
        }}

        .score-label {{
            font-size: 0.875rem;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-top: 0.5rem;
        }}

        .factor-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 1rem;
            margin: 1.5rem 0;
        }}

        .factor-card {{
            background: rgba(255,255,255,0.05);
            border-radius: 0.75rem;
            padding: 1.25rem;
            border: 1px solid rgba(255,255,255,0.1);
        }}

        .factor-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 0.75rem;
        }}

        .factor-name {{
            font-size: 0.875rem;
            font-weight: 600;
            color: #fff;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        .factor-weight {{
            font-size: 0.75rem;
            color: #64748b;
            background: rgba(255,255,255,0.1);
            padding: 0.25rem 0.5rem;
            border-radius: 0.25rem;
        }}

        .factor-score {{
            font-size: 1.5rem;
            font-weight: 700;
            margin-bottom: 0.5rem;
        }}

        .factor-bar {{
            height: 8px;
            background: rgba(255,255,255,0.1);
            border-radius: 4px;
            overflow: hidden;
        }}

        .factor-bar-fill {{
            height: 100%;
            border-radius: 4px;
            transition: width 0.5s ease;
        }}

        .factor-details {{
            margin-top: 0.75rem;
            font-size: 0.75rem;
            color: #94a3b8;
        }}

        .factor-detail-item {{
            display: flex;
            justify-content: space-between;
            padding: 0.25rem 0;
            border-bottom: 1px solid rgba(255,255,255,0.05);
        }}

        .factor-detail-item:last-child {{
            border-bottom: none;
        }}

        .metrics-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 1rem;
            margin: 2rem 0;
        }}

        .metric-card {{
            background: rgba(255,255,255,0.05);
            border-radius: 0.75rem;
            padding: 1.25rem;
            border: 1px solid rgba(255,255,255,0.1);
        }}

        .metric-label {{
            font-size: 0.75rem;
            color: #94a3b8;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        .metric-value {{
            font-size: 1.5rem;
            font-weight: 600;
            color: #fff;
            margin-top: 0.25rem;
        }}

        .section-title {{
            font-size: 1.5rem;
            font-weight: 600;
            color: #fff;
            margin: 2rem 0 1rem;
            padding-bottom: 0.5rem;
            border-bottom: 2px solid rgba(255,255,255,0.1);
        }}

        .comparison-table {{
            width: 100%;
            border-collapse: collapse;
            background: rgba(255,255,255,0.05);
            border-radius: 0.75rem;
            overflow: hidden;
        }}

        .comparison-table th {{
            background: rgba(255,255,255,0.1);
            padding: 1rem;
            text-align: left;
            font-size: 0.75rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #94a3b8;
        }}

        .comparison-table td {{
            padding: 1rem;
            border-top: 1px solid rgba(255,255,255,0.05);
        }}

        .comparison-table .benchmark-name {{
            font-weight: 600;
            color: #fff;
        }}

        .comparison-table .positive {{
            color: #10b981;
            font-weight: 600;
        }}

        .comparison-table .negative {{
            color: #ef4444;
            font-weight: 600;
        }}

        .comparison-table .neutral {{
            color: #94a3b8;
        }}

        .disclaimer {{
            margin-top: 3rem;
            padding: 1rem;
            background: rgba(251, 191, 36, 0.1);
            border: 1px solid rgba(251, 191, 36, 0.3);
            border-radius: 0.5rem;
            font-size: 0.875rem;
            color: #fbbf24;
        }}

        .footer {{
            text-align: center;
            margin-top: 2rem;
            color: #64748b;
            font-size: 0.875rem;
        }}

        .footer a {{
            color: #7c5cff;
            text-decoration: none;
        }}

        @media (max-width: 768px) {{
            body {{
                padding: 1rem;
            }}
            .symbol {{
                font-size: 2rem;
            }}
            .score-section {{
                gap: 1rem;
            }}
            .comparison-table {{
                font-size: 0.875rem;
            }}
            .comparison-table th, .comparison-table td {{
                padding: 0.75rem 0.5rem;
            }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div class="symbol">{data.get('symbol', 'N/A')}</div>
            <div class="company-name">{data.get('name', 'Unknown Company')}</div>
            <div class="price">{price_str}</div>
            <div class="signal-badge">{signal_text}</div>
            <p style="color: #94a3b8; max-width: 600px; margin: 0 auto;">{signal_desc}</p>
        </div>

        <div class="score-section">
            <div class="score-card">
                <div class="score-value">{score_str}</div>
                <div class="score-label">Opportunity Score</div>
            </div>
            <div class="score-card">
                <div class="score-value" style="color: {pe_diff_color}">
                    {pe_diff_str}
                </div>
                <div class="score-label">Avg P/E vs Market</div>
            </div>
            <div class="score-card">
                <div class="score-value" style="color: {ps_diff_color}">
                    {ps_diff_str}
                </div>
                <div class="score-label">Avg P/S vs Market</div>
            </div>
        </div>

        <h2 class="section-title">Factor Breakdown</h2>
        <div class="factor-grid">
            <div class="factor-card">
                <div class="factor-header">
                    <span class="factor-name">📈 Momentum</span>
                    <span class="factor-weight">30%</span>
                </div>
                <div class="factor-score" style="color: {get_score_color(momentum_score)}">{f'{momentum_score:.0f}' if momentum_score else 'N/A'}</div>
                <div class="factor-bar">
                    <div class="factor-bar-fill" style="width: {momentum_score or 0}%; background: {get_score_color(momentum_score)}"></div>
                </div>
                <div class="factor-details">
                    {f'''<div class="factor-detail-item"><span>52-Week Position</span><span>{momentum_data.get('details', {}).get('52_week_position', {}).get('value', 'N/A')}%</span></div>''' if momentum_data.get('details', {}).get('52_week_position') else ''}
                    {f'''<div class="factor-detail-item"><span>Price vs 50MA</span><span>{'+' if (momentum_data.get('details', {}).get('price_vs_50ma', {}).get('value', 0) or 0) > 0 else ''}{momentum_data.get('details', {}).get('price_vs_50ma', {}).get('value', 'N/A')}%</span></div>''' if momentum_data.get('details', {}).get('price_vs_50ma') else ''}
                    {f'''<div class="factor-detail-item"><span>Price vs 200MA</span><span>{'+' if (momentum_data.get('details', {}).get('price_vs_200ma', {}).get('value', 0) or 0) > 0 else ''}{momentum_data.get('details', {}).get('price_vs_200ma', {}).get('value', 'N/A')}%</span></div>''' if momentum_data.get('details', {}).get('price_vs_200ma') else ''}
                </div>
            </div>

            <div class="factor-card">
                <div class="factor-header">
                    <span class="factor-name">💰 Valuation</span>
                    <span class="factor-weight">20%</span>
                </div>
                <div class="factor-score" style="color: {get_score_color(valuation_score)}">{f'{valuation_score:.0f}' if valuation_score else 'N/A'}</div>
                <div class="factor-bar">
                    <div class="factor-bar-fill" style="width: {valuation_score or 0}%; background: {get_score_color(valuation_score)}"></div>
                </div>
                <div class="factor-details">
                    {f'''<div class="factor-detail-item"><span>P/E vs Market</span><span>{valuation_data.get('details', {}).get('pe_ratio', {}).get('interpretation', 'N/A')}</span></div>''' if valuation_data.get('details', {}).get('pe_ratio') else ''}
                    {f'''<div class="factor-detail-item"><span>P/S vs Market</span><span>{valuation_data.get('details', {}).get('ps_ratio', {}).get('interpretation', 'N/A')}</span></div>''' if valuation_data.get('details', {}).get('ps_ratio') else ''}
                </div>
            </div>

            <div class="factor-card">
                <div class="factor-header">
                    <span class="factor-name">🚀 Growth</span>
                    <span class="factor-weight">20%</span>
                </div>
                <div class="factor-score" style="color: {get_score_color(growth_score)}">{f'{growth_score:.0f}' if growth_score else 'N/A'}</div>
                <div class="factor-bar">
                    <div class="factor-bar-fill" style="width: {growth_score or 0}%; background: {get_score_color(growth_score)}"></div>
                </div>
                <div class="factor-details">
                    {f'''<div class="factor-detail-item"><span>PEG Ratio</span><span>{growth_data.get('details', {}).get('peg_ratio', {}).get('value', 'N/A')}</span></div>''' if growth_data.get('details', {}).get('peg_ratio') else ''}
                    {f'''<div class="factor-detail-item"><span>Revenue Growth</span><span>{growth_data.get('details', {}).get('revenue_growth', {}).get('value', 'N/A')}%</span></div>''' if growth_data.get('details', {}).get('revenue_growth') else ''}
                    {f'''<div class="factor-detail-item"><span>Earnings Growth</span><span>{growth_data.get('details', {}).get('earnings_growth', {}).get('value', 'N/A')}%</span></div>''' if growth_data.get('details', {}).get('earnings_growth') else ''}
                </div>
            </div>

            <div class="factor-card">
                <div class="factor-header">
                    <span class="factor-name">✨ Quality</span>
                    <span class="factor-weight">15%</span>
                </div>
                <div class="factor-score" style="color: {get_score_color(quality_score)}">{f'{quality_score:.0f}' if quality_score else 'N/A'}</div>
                <div class="factor-bar">
                    <div class="factor-bar-fill" style="width: {quality_score or 0}%; background: {get_score_color(quality_score)}"></div>
                </div>
                <div class="factor-details">
                    {f'''<div class="factor-detail-item"><span>ROE</span><span>{quality_data.get('details', {}).get('return_on_equity', {}).get('value', 'N/A')}%</span></div>''' if quality_data.get('details', {}).get('return_on_equity') else ''}
                    {f'''<div class="factor-detail-item"><span>Profit Margin</span><span>{quality_data.get('details', {}).get('profit_margins', {}).get('value', 'N/A')}%</span></div>''' if quality_data.get('details', {}).get('profit_margins') else ''}
                    {f'''<div class="factor-detail-item"><span>Debt/Equity</span><span>{quality_data.get('details', {}).get('debt_to_equity', {}).get('value', 'N/A')}</span></div>''' if quality_data.get('details', {}).get('debt_to_equity') else ''}
                </div>
            </div>

            <div class="factor-card">
                <div class="factor-header">
                    <span class="factor-name">🎯 Analyst Sentiment</span>
                    <span class="factor-weight">15%</span>
                </div>
                <div class="factor-score" style="color: {get_score_color(sentiment_score)}">{f'{sentiment_score:.0f}' if sentiment_score else 'N/A'}</div>
                <div class="factor-bar">
                    <div class="factor-bar-fill" style="width: {sentiment_score or 0}%; background: {get_score_color(sentiment_score)}"></div>
                </div>
                <div class="factor-details">
                    {f'''<div class="factor-detail-item"><span>Price Target</span><span>${sentiment_data.get('details', {}).get('price_target', {}).get('target', 'N/A')}</span></div>''' if sentiment_data.get('details', {}).get('price_target') else ''}
                    {f'''<div class="factor-detail-item"><span>Target Upside</span><span>{'+' if (sentiment_data.get('details', {}).get('price_target', {}).get('upside_pct', 0) or 0) > 0 else ''}{sentiment_data.get('details', {}).get('price_target', {}).get('upside_pct', 'N/A')}%</span></div>''' if sentiment_data.get('details', {}).get('price_target') else ''}
                    {f'''<div class="factor-detail-item"><span>Recommendation</span><span>{sentiment_data.get('details', {}).get('recommendation', {}).get('value', 'N/A')}</span></div>''' if sentiment_data.get('details', {}).get('recommendation') else ''}
                </div>
            </div>
        </div>

        <h2 class="section-title">Stock Metrics</h2>
        <div class="metrics-grid">
            <div class="metric-card">
                <div class="metric-label">P/E Ratio</div>
                <div class="metric-value">{pe_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Forward P/E</div>
                <div class="metric-value">{fpe_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">P/S Ratio</div>
                <div class="metric-value">{ps_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Market Cap</div>
                <div class="metric-value">{market_cap_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">P/B Ratio</div>
                <div class="metric-value">{pb_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Dividend Yield</div>
                <div class="metric-value">{div_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Beta</div>
                <div class="metric-value">{beta_str}</div>
            </div>
            <div class="metric-card">
                <div class="metric-label">52W Range</div>
                <div class="metric-value">{range_str}</div>
            </div>
        </div>

        <h2 class="section-title">Benchmark Comparison</h2>
        <table class="comparison-table">
            <thead>
                <tr>
                    <th>Index</th>
                    <th>P/E</th>
                    <th>Index P/E</th>
                    <th>Diff</th>
                    <th>P/S</th>
                    <th>Index P/S</th>
                    <th>Diff</th>
                </tr>
            </thead>
            <tbody>
                {benchmark_rows}
            </tbody>
        </table>

        <div class="disclaimer">
            <strong>Disclaimer:</strong> {data.get('disclaimer', 'This analysis is for informational purposes only.')}
        </div>

        <div class="footer">
            <p>Analysis generated at {data.get('analysis_timestamp', '')}</p>
            <p>Powered by <a href="/">Opportunity Analyzer</a> | wealthOS</p>
        </div>
    </div>
</body>
</html>
    """
    return html


# =============================================================================
# API ENDPOINTS
# =============================================================================

@app.get("/")
async def root():
    """API root - returns service info."""
    return {
        "service": "Opportunity Analyzer",
        "version": "2.0.0",
        "description": "Multi-factor stock analysis with pre/post market data",
        "endpoints": {
            "/analyze/{symbol}": "Analyze a stock's valuation vs market benchmarks",
            "/benchmarks": "Get current benchmark index valuations",
            "/market-status": "Get current US market status (pre-market, regular, post-market)",
            "/extended-hours/{symbol}": "Get pre/post market data for a single stock",
            "/extended-hours/portfolio": "POST - Get pre/post market data for multiple stocks with aggregation",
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
async def analyze_stock(symbol: str, request: Request):
    """
    Analyze a stock's valuation metrics compared to major market indices.

    Returns HTML for browser requests, JSON for API requests.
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

    # Fetch peer group ETF using AI agent
    peer_group_data = None
    peer_group_comparison = None
    try:
        peer_group_data = await get_peer_group_etf(symbol)
        if peer_group_data and peer_group_data.get("peer_etf"):
            # Create peer group benchmark metrics
            peer_metrics = {
                "index_name": f"Peer Group ({peer_group_data.get('etf_name', peer_group_data['peer_etf'])})",
                "symbol": peer_group_data["peer_etf"],
                "pe_ratio": peer_group_data.get("pe") if peer_group_data.get("pe") != "N/A" else None,
                "ps_ratio": peer_group_data.get("ps") if peer_group_data.get("ps") != "N/A" else None,
                "forward_pe": None,
                "description": f"Industry-specific ETF for {symbol}"
            }
            peer_group_comparison = calculate_comparison(stock_metrics, peer_metrics)
            peer_group_comparison["is_peer_group"] = True
            comparisons.append(peer_group_comparison)
    except Exception as e:
        print(f"Peer group analysis error for {symbol}: {e}")
        benchmark_errors.append({"benchmark": "peer_group", "error": str(e)})

    # Generate legacy opportunity score (for backward compatibility)
    legacy_opportunity = generate_opportunity_score(comparisons, include_peer_weight=True)

    # Generate enhanced multi-factor opportunity score
    enhanced_opportunity = generate_enhanced_opportunity_score(stock_metrics, comparisons)

    # Build response
    response = {
        "symbol": symbol,
        "name": stock_metrics.get("name"),
        "analysis_timestamp": datetime.now().isoformat(),

        "stock_metrics": {
            # Price info
            "current_price": stock_metrics.get("current_price"),
            "fifty_two_week_high": stock_metrics.get("fifty_two_week_high"),
            "fifty_two_week_low": stock_metrics.get("fifty_two_week_low"),
            "fifty_two_week_position": stock_metrics.get("fifty_two_week_position"),
            # Valuation metrics
            "pe_ratio": stock_metrics.get("pe_ratio"),
            "forward_pe": stock_metrics.get("forward_pe"),
            "ps_ratio": stock_metrics.get("ps_ratio"),
            "peg_ratio": stock_metrics.get("peg_ratio"),
            "price_to_book": stock_metrics.get("price_to_book"),
            "market_cap": stock_metrics.get("market_cap"),
            "dividend_yield": stock_metrics.get("dividend_yield"),
            "beta": stock_metrics.get("beta"),
            # Growth metrics
            "revenue_growth": stock_metrics.get("revenue_growth"),
            "earnings_growth": stock_metrics.get("earnings_growth"),
            # Quality metrics
            "return_on_equity": stock_metrics.get("return_on_equity"),
            "profit_margins": stock_metrics.get("profit_margins"),
            "operating_margins": stock_metrics.get("operating_margins"),
            "gross_margins": stock_metrics.get("gross_margins"),
            "debt_to_equity": stock_metrics.get("debt_to_equity"),
            "current_ratio": stock_metrics.get("current_ratio"),
            # Momentum metrics
            "fifty_day_average": stock_metrics.get("fifty_day_average"),
            "two_hundred_day_average": stock_metrics.get("two_hundred_day_average"),
            "price_vs_50ma": stock_metrics.get("price_vs_50ma"),
            "price_vs_200ma": stock_metrics.get("price_vs_200ma"),
            # Analyst sentiment
            "target_mean_price": stock_metrics.get("target_mean_price"),
            "target_high_price": stock_metrics.get("target_high_price"),
            "target_low_price": stock_metrics.get("target_low_price"),
            "recommendation_key": stock_metrics.get("recommendation_key"),
            "number_of_analyst_opinions": stock_metrics.get("number_of_analyst_opinions"),
            # Company info
            "sector": stock_metrics.get("sector"),
            "industry": stock_metrics.get("industry"),
            "exchange": stock_metrics.get("exchange"),
        },

        "benchmark_comparisons": comparisons,

        "peer_group": peer_group_data,

        # Enhanced multi-factor assessment (primary)
        "opportunity_assessment": enhanced_opportunity,

        # Legacy valuation-only assessment (for backward compatibility)
        "legacy_valuation_assessment": legacy_opportunity,

        "disclaimer": "This analysis is for informational purposes only and should not be considered financial advice. Always conduct your own research before making investment decisions."
    }

    if benchmark_errors:
        response["benchmark_errors"] = benchmark_errors

    # Check if browser wants HTML (Accept header contains text/html)
    accept_header = request.headers.get("accept", "")
    if "text/html" in accept_header:
        html_content = render_analysis_html(response)
        return HTMLResponse(content=html_content)

    return response


# =============================================================================
# BATCH ANALYSIS ENDPOINT
# =============================================================================

class BatchAnalyzeRequest(BaseModel):
    symbols: list[str]


async def analyze_single_stock_for_batch(symbol: str) -> Dict[str, Any]:
    """Analyze a single stock for batch processing. Returns simplified data for table display."""
    symbol = symbol.upper().strip()

    try:
        # Fetch stock metrics with timeout
        import asyncio
        try:
            stock_metrics = await asyncio.wait_for(fetch_stock_metrics(symbol), timeout=30.0)
        except asyncio.TimeoutError:
            print(f"Timeout fetching metrics for {symbol}")
            raise Exception(f"Timeout fetching data for {symbol}")

        # Fetch benchmark comparisons
        comparisons = []
        for key in BENCHMARK_INDICES.keys():
            try:
                benchmark_metrics = await fetch_benchmark_metrics(key)
                comparison = calculate_comparison(stock_metrics, benchmark_metrics)
                comparisons.append(comparison)
            except Exception:
                pass

        # Try to get peer group
        peer_group_data = None
        try:
            peer_group_data = await get_peer_group_etf(symbol)
            if peer_group_data and peer_group_data.get("peer_etf"):
                peer_metrics = {
                    "index_name": f"Peer Group ({peer_group_data.get('etf_name', peer_group_data['peer_etf'])})",
                    "symbol": peer_group_data["peer_etf"],
                    "pe_ratio": peer_group_data.get("pe") if peer_group_data.get("pe") != "N/A" else None,
                    "ps_ratio": peer_group_data.get("ps") if peer_group_data.get("ps") != "N/A" else None,
                    "forward_pe": None,
                }
                peer_comparison = calculate_comparison(stock_metrics, peer_metrics)
                peer_comparison["is_peer_group"] = True
                comparisons.append(peer_comparison)
        except Exception:
            pass

        # Generate enhanced opportunity score
        enhanced_opportunity = generate_enhanced_opportunity_score(stock_metrics, comparisons)

        return {
            "symbol": symbol,
            "name": stock_metrics.get("name"),
            "status": "success",
            # Price info
            "current_price": stock_metrics.get("current_price"),
            "market_cap": stock_metrics.get("market_cap"),
            # Valuation
            "pe_ratio": stock_metrics.get("pe_ratio"),
            "forward_pe": stock_metrics.get("forward_pe"),
            "ps_ratio": stock_metrics.get("ps_ratio"),
            "peg_ratio": stock_metrics.get("peg_ratio"),
            # Growth
            "revenue_growth": stock_metrics.get("revenue_growth"),
            "earnings_growth": stock_metrics.get("earnings_growth"),
            # Quality
            "return_on_equity": stock_metrics.get("return_on_equity"),
            "profit_margins": stock_metrics.get("profit_margins"),
            "debt_to_equity": stock_metrics.get("debt_to_equity"),
            # Momentum
            "fifty_two_week_position": stock_metrics.get("fifty_two_week_position"),
            "price_vs_50ma": stock_metrics.get("price_vs_50ma"),
            "price_vs_200ma": stock_metrics.get("price_vs_200ma"),
            # Analyst
            "target_mean_price": stock_metrics.get("target_mean_price"),
            "recommendation_key": stock_metrics.get("recommendation_key"),
            # Sector
            "sector": stock_metrics.get("sector"),
            "industry": stock_metrics.get("industry"),
            # Peer group
            "peer_etf": peer_group_data.get("peer_etf") if peer_group_data else None,
            # Scores
            "opportunity_score": enhanced_opportunity.get("opportunity_score"),
            "signal": enhanced_opportunity.get("signal"),
            "signal_description": enhanced_opportunity.get("signal_description"),
            "momentum_score": enhanced_opportunity.get("factor_scores", {}).get("momentum", {}).get("score"),
            "valuation_score": enhanced_opportunity.get("factor_scores", {}).get("valuation", {}).get("score"),
            "growth_score": enhanced_opportunity.get("factor_scores", {}).get("growth", {}).get("score"),
            "quality_score": enhanced_opportunity.get("factor_scores", {}).get("quality", {}).get("score"),
            "sentiment_score": enhanced_opportunity.get("factor_scores", {}).get("sentiment", {}).get("score"),
            # Value Opportunity Bonus
            "value_opportunity_bonus": enhanced_opportunity.get("factor_scores", {}).get("value_opportunity", {}).get("score"),
            "value_opportunity_reason": enhanced_opportunity.get("factor_scores", {}).get("value_opportunity", {}).get("details", {}).get("reason"),
        }
    except Exception as e:
        return {
            "symbol": symbol,
            "name": None,
            "status": "error",
            "error": str(e),
            "opportunity_score": None,
            "signal": "error",
        }


@app.post("/analyze/batch")
async def analyze_batch(request: BatchAnalyzeRequest):
    """
    Analyze multiple stocks in batch. Returns aggregated data for table display.
    """
    import asyncio

    symbols = [s.strip().upper() for s in request.symbols if s.strip()]

    if not symbols:
        raise HTTPException(status_code=400, detail="No symbols provided")

    if len(symbols) > 100:
        raise HTTPException(status_code=400, detail="Maximum 100 symbols allowed per batch")

    # Process all symbols concurrently (with semaphore to limit concurrent requests)
    # Reduced to 5 to prevent overwhelming Yahoo Finance API
    semaphore = asyncio.Semaphore(5)

    async def analyze_with_semaphore(symbol: str):
        async with semaphore:
            result = await analyze_single_stock_for_batch(symbol)
            await asyncio.sleep(0.2)  # Small delay to prevent rate limiting
            return result

    results = await asyncio.gather(*[analyze_with_semaphore(s) for s in symbols])

    # Separate successful and failed analyses
    successful = [r for r in results if r.get("status") == "success"]
    failed = [r for r in results if r.get("status") == "error"]

    # Sort successful by opportunity score (highest first)
    successful.sort(key=lambda x: x.get("opportunity_score") or 0, reverse=True)

    return {
        "analysis_timestamp": datetime.now().isoformat(),
        "total_requested": len(symbols),
        "successful": len(successful),
        "failed": len(failed),
        "results": successful + failed,  # Successful first, then failed
        "failed_symbols": [f["symbol"] for f in failed],
    }


@app.get("/analyze/batch/ui")
async def batch_analysis_ui(request: Request, symbols: str = ""):
    """
    Render the batch analysis UI page.
    Pass symbols as comma-separated query param: ?symbols=AAPL,GOOGL,MSFT
    """
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else []

    html_content = render_batch_analysis_html(symbol_list)
    return HTMLResponse(content=html_content)


def render_batch_analysis_html(initial_symbols: list = None) -> str:
    """Render the batch analysis HTML page with interactive table."""
    symbols_json = json.dumps(initial_symbols or [])

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Batch Stock Analysis - Opportunity Analyzer</title>
    <style>
        :root {{
            --bg-primary: #0d1117;
            --bg-secondary: #161b22;
            --bg-tertiary: #21262d;
            --text-primary: #e6edf3;
            --text-secondary: #8b949e;
            --accent: #7C5CFF;
            --green: #22c55e;
            --red: #ef4444;
            --yellow: #f59e0b;
            --blue: #3b82f6;
        }}

        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg-primary);
            color: var(--text-primary);
            line-height: 1.5;
            min-height: 100vh;
        }}

        .container {{
            max-width: 1800px;
            margin: 0 auto;
            padding: 24px;
        }}

        header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 24px;
            flex-wrap: wrap;
            gap: 16px;
        }}

        h1 {{
            font-size: 28px;
            font-weight: 600;
            color: var(--text-primary);
        }}

        h1 span {{
            color: var(--accent);
        }}

        .input-section {{
            background: var(--bg-secondary);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 24px;
        }}

        .input-section label {{
            display: block;
            font-size: 14px;
            color: var(--text-secondary);
            margin-bottom: 8px;
        }}

        .input-row {{
            display: flex;
            gap: 12px;
        }}

        textarea {{
            flex: 1;
            background: var(--bg-tertiary);
            border: 1px solid #30363d;
            border-radius: 8px;
            padding: 12px;
            color: var(--text-primary);
            font-family: inherit;
            font-size: 14px;
            resize: vertical;
            min-height: 80px;
        }}

        textarea:focus {{
            outline: none;
            border-color: var(--accent);
        }}

        button {{
            background: var(--accent);
            color: white;
            border: none;
            border-radius: 8px;
            padding: 12px 24px;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: opacity 0.2s;
            white-space: nowrap;
        }}

        button:hover {{
            opacity: 0.9;
        }}

        button:disabled {{
            opacity: 0.5;
            cursor: not-allowed;
        }}

        .stats-row {{
            display: flex;
            gap: 16px;
            margin-bottom: 24px;
            flex-wrap: wrap;
        }}

        .stat-card {{
            background: var(--bg-secondary);
            border-radius: 10px;
            padding: 16px 20px;
            min-width: 140px;
        }}

        .stat-card .label {{
            font-size: 12px;
            color: var(--text-secondary);
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}

        .stat-card .value {{
            font-size: 24px;
            font-weight: 700;
            margin-top: 4px;
        }}

        .loading {{
            text-align: center;
            padding: 60px;
            color: var(--text-secondary);
        }}

        .loading .spinner {{
            width: 40px;
            height: 40px;
            border: 3px solid var(--bg-tertiary);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: spin 1s linear infinite;
            margin: 0 auto 16px;
        }}

        @keyframes spin {{
            to {{ transform: rotate(360deg); }}
        }}

        .table-container {{
            background: var(--bg-secondary);
            border-radius: 12px;
            overflow: hidden;
        }}

        .table-scroll {{
            overflow-x: auto;
            overflow-y: auto;
            max-height: calc(100vh - 320px);
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 13px;
        }}

        thead {{
            position: sticky;
            top: 0;
            z-index: 10;
        }}

        th {{
            background: var(--bg-tertiary);
            padding: 12px 10px;
            text-align: left;
            font-weight: 600;
            color: var(--text-secondary);
            text-transform: uppercase;
            font-size: 11px;
            letter-spacing: 0.5px;
            white-space: nowrap;
            cursor: pointer;
            user-select: none;
            position: relative;
        }}

        th:hover {{
            background: #2d333b;
        }}

        /* Tooltip styles */
        th[data-tooltip] {{
            position: relative;
        }}

        th[data-tooltip]:hover::after {{
            content: attr(data-tooltip);
            position: absolute;
            top: 100%;
            left: 50%;
            transform: translateX(-50%);
            background: #1f2937;
            color: #e6edf3;
            padding: 10px 14px;
            border-radius: 8px;
            font-size: 12px;
            font-weight: 400;
            text-transform: none;
            letter-spacing: normal;
            white-space: normal;
            width: max-content;
            max-width: 280px;
            z-index: 100;
            box-shadow: 0 4px 20px rgba(0,0,0,0.4);
            border: 1px solid #30363d;
            margin-top: 8px;
            line-height: 1.5;
        }}

        th[data-tooltip]:hover::before {{
            content: '';
            position: absolute;
            top: 100%;
            left: 50%;
            transform: translateX(-50%);
            border: 6px solid transparent;
            border-bottom-color: #30363d;
            margin-top: -4px;
            z-index: 101;
        }}

        th.sorted-asc::after {{
            content: ' ▲';
            color: var(--accent);
        }}

        th.sorted-desc::after {{
            content: ' ▼';
            color: var(--accent);
        }}

        td {{
            padding: 12px 10px;
            border-bottom: 1px solid #21262d;
            white-space: nowrap;
        }}

        tr:hover {{
            background: var(--bg-tertiary);
        }}

        .symbol {{
            font-weight: 700;
            color: var(--accent);
        }}

        .name {{
            color: var(--text-secondary);
            max-width: 200px;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        .positive {{ color: var(--green); }}
        .negative {{ color: var(--red); }}
        .neutral {{ color: var(--text-secondary); }}

        .score-badge {{
            display: inline-block;
            padding: 4px 10px;
            border-radius: 20px;
            font-weight: 600;
            font-size: 12px;
        }}

        .score-high {{
            background: rgba(34, 197, 94, 0.2);
            color: var(--green);
        }}

        .score-medium {{
            background: rgba(245, 158, 11, 0.2);
            color: var(--yellow);
        }}

        .score-low {{
            background: rgba(239, 68, 68, 0.2);
            color: var(--red);
        }}

        .signal-badge {{
            display: inline-block;
            padding: 4px 8px;
            border-radius: 4px;
            font-weight: 600;
            font-size: 11px;
            text-transform: uppercase;
        }}

        .signal-strong_buy {{ background: var(--green); color: white; }}
        .signal-buy {{ background: rgba(34, 197, 94, 0.3); color: var(--green); }}
        .signal-hold {{ background: rgba(245, 158, 11, 0.3); color: var(--yellow); }}
        .signal-sell {{ background: rgba(239, 68, 68, 0.3); color: var(--red); }}
        .signal-strong_sell {{ background: var(--red); color: white; }}
        .signal-error {{ background: var(--bg-tertiary); color: var(--text-secondary); }}

        /* Signal breakdown popup */
        .signal-cell {{
            position: relative;
        }}

        .signal-breakdown {{
            display: none;
            position: absolute;
            top: 100%;
            left: 50%;
            transform: translateX(-50%);
            background: var(--bg-secondary);
            border: 1px solid #30363d;
            border-radius: 8px;
            padding: 12px;
            min-width: 220px;
            z-index: 100;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4);
            margin-top: 4px;
        }}

        .signal-cell:hover .signal-breakdown {{
            display: block;
        }}

        .breakdown-title {{
            font-size: 12px;
            font-weight: 600;
            color: var(--text-primary);
            margin-bottom: 10px;
            padding-bottom: 6px;
            border-bottom: 1px solid #30363d;
        }}

        .breakdown-row {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 4px 0;
            font-size: 11px;
        }}

        .breakdown-factor {{
            color: var(--text-secondary);
        }}

        .breakdown-score {{
            font-weight: 600;
            padding: 2px 6px;
            border-radius: 4px;
        }}

        .breakdown-score.high {{ background: rgba(34, 197, 94, 0.2); color: var(--green); }}
        .breakdown-score.medium {{ background: rgba(245, 158, 11, 0.2); color: var(--yellow); }}
        .breakdown-score.low {{ background: rgba(239, 68, 68, 0.2); color: var(--red); }}

        .breakdown-weight {{
            font-size: 9px;
            color: var(--text-secondary);
            margin-left: 4px;
        }}

        .breakdown-total {{
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px solid #30363d;
            font-weight: 600;
        }}

        .breakdown-description {{
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px solid #30363d;
            font-size: 10px;
            color: var(--text-secondary);
            line-height: 1.4;
        }}

        .factor-scores {{
            display: flex;
            gap: 4px;
        }}

        .factor-score {{
            width: 36px;
            height: 24px;
            display: flex;
            align-items: center;
            justify-content: center;
            border-radius: 4px;
            font-size: 11px;
            font-weight: 600;
        }}

        .error-row {{
            opacity: 0.5;
        }}

        .error-row td {{
            color: var(--text-secondary);
        }}

        .filter-row {{
            display: flex;
            gap: 12px;
            margin-bottom: 16px;
            flex-wrap: wrap;
            align-items: center;
        }}

        .filter-row label {{
            color: var(--text-secondary);
            font-size: 13px;
        }}

        select {{
            background: var(--bg-tertiary);
            border: 1px solid #30363d;
            border-radius: 6px;
            padding: 8px 12px;
            color: var(--text-primary);
            font-size: 13px;
        }}

        .export-btn {{
            background: var(--bg-tertiary);
            margin-left: auto;
        }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1><span>Opportunity</span> Analyzer - Batch</h1>
        </header>

        <div class="input-section">
            <label>Enter stock symbols (one per line, or comma-separated)</label>
            <div class="input-row">
                <textarea id="symbolsInput" placeholder="AAPL&#10;GOOGL&#10;MSFT&#10;or: AAPL, GOOGL, MSFT"></textarea>
                <button id="analyzeBtn" onclick="runAnalysis()">Analyze Stocks</button>
            </div>
        </div>

        <div id="statsRow" class="stats-row" style="display: none;">
            <div class="stat-card">
                <div class="label">Total Analyzed</div>
                <div class="value" id="statTotal">0</div>
            </div>
            <div class="stat-card">
                <div class="label">Strong Buy</div>
                <div class="value positive" id="statStrongBuy">0</div>
            </div>
            <div class="stat-card">
                <div class="label">Buy</div>
                <div class="value positive" id="statBuy">0</div>
            </div>
            <div class="stat-card">
                <div class="label">Hold</div>
                <div class="value neutral" id="statHold">0</div>
            </div>
            <div class="stat-card">
                <div class="label">Sell</div>
                <div class="value negative" id="statSell">0</div>
            </div>
            <div class="stat-card">
                <div class="label">Avg Score</div>
                <div class="value" id="statAvgScore">-</div>
            </div>
        </div>

        <div id="loading" class="loading" style="display: none;">
            <div class="spinner"></div>
            <div>Analyzing stocks... This may take a moment.</div>
            <div id="loadingProgress" style="margin-top: 8px; color: var(--accent);"></div>
        </div>

        <div id="resultsSection" style="display: none;">
            <div class="filter-row">
                <label>Filter by signal:</label>
                <select id="signalFilter" onchange="applyFilters()">
                    <option value="">All</option>
                    <option value="strong_buy">Strong Buy</option>
                    <option value="buy">Buy</option>
                    <option value="hold">Hold</option>
                    <option value="sell">Sell</option>
                    <option value="strong_sell">Strong Sell</option>
                </select>

                <label>Filter by sector:</label>
                <select id="sectorFilter" onchange="applyFilters()">
                    <option value="">All</option>
                </select>

                <button class="export-btn" onclick="exportCSV()">Export CSV</button>
            </div>

            <div class="table-container">
                <div class="table-scroll">
                    <table id="resultsTable">
                        <thead>
                            <tr>
                                <th onclick="sortTable('symbol')" data-tooltip="Stock ticker symbol">Symbol</th>
                                <th onclick="sortTable('name')" data-tooltip="Company name">Name</th>
                                <th onclick="sortTable('opportunity_score')" data-tooltip="Overall opportunity score (0-100). Higher = better investment opportunity based on momentum, valuation, growth, quality, and sentiment factors.">Score</th>
                                <th onclick="sortTable('signal')" data-tooltip="Investment signal: Strong Buy (>70), Buy (55-70), Hold (45-55), Sell (30-45), Strong Sell (<30)">Signal</th>
                                <th onclick="sortTable('current_price')" data-tooltip="Current stock price">Price</th>
                                <th onclick="sortTable('market_cap')" data-tooltip="Market Capitalization = Share Price × Total Shares Outstanding. Indicates company size.">Mkt Cap</th>
                                <th onclick="sortTable('pe_ratio')" data-tooltip="Price-to-Earnings Ratio = Stock Price / Earnings Per Share. Lower P/E may indicate undervaluation. Typical range: 15-25.">P/E</th>
                                <th onclick="sortTable('forward_pe')" data-tooltip="Forward P/E = Stock Price / Expected Future Earnings. Based on analyst estimates for next 12 months.">Fwd P/E</th>
                                <th onclick="sortTable('ps_ratio')" data-tooltip="Price-to-Sales Ratio = Market Cap / Annual Revenue. Useful for comparing companies with no earnings. Lower = potentially undervalued.">P/S</th>
                                <th onclick="sortTable('peg_ratio')" data-tooltip="PEG Ratio = P/E / Earnings Growth Rate. PEG < 1 suggests undervalued relative to growth. PEG > 2 may be overvalued.">PEG</th>
                                <th onclick="sortTable('revenue_growth')" data-tooltip="Revenue Growth = Year-over-year percentage change in total revenue. Positive growth indicates expanding business.">Rev Grw</th>
                                <th onclick="sortTable('earnings_growth')" data-tooltip="Earnings Growth = Year-over-year percentage change in net income. Strong earnings growth drives stock prices.">Earn Grw</th>
                                <th onclick="sortTable('return_on_equity')" data-tooltip="Return on Equity = Net Income / Shareholder Equity. Measures profit efficiency. ROE > 15% is good, > 20% is excellent.">ROE</th>
                                <th onclick="sortTable('profit_margins')" data-tooltip="Profit Margin = Net Income / Revenue. Shows what % of revenue becomes profit. Higher margins = better pricing power and efficiency.">Margin</th>
                                <th onclick="sortTable('debt_to_equity')" data-tooltip="Debt-to-Equity = Total Liabilities / Shareholder Equity. Lower D/E = less financial risk. D/E < 1 is conservative, > 2 is aggressive.">D/E</th>
                                <th onclick="sortTable('fifty_two_week_position')" data-tooltip="52-Week Position = Where current price sits in its 52-week range (0-100%). 0% = at 52-week low, 100% = at 52-week high. 60-80% is the momentum sweet spot.">52W Pos</th>
                                <th onclick="sortTable('recommendation_key')" data-tooltip="Wall Street analyst consensus recommendation: Strong Buy, Buy, Hold, Sell, or Strong Sell.">Analyst</th>
                                <th onclick="sortTable('sector')" data-tooltip="Industry sector classification (Technology, Healthcare, Financial Services, etc.)">Sector</th>
                                <th data-tooltip="Factor Scores breakdown: M=Momentum (30%), V=Valuation (20%), G=Growth (20%), Q=Quality (15%), S=Sentiment (15%). Each scored 0-100.">Factor Scores</th>
                            </tr>
                        </thead>
                        <tbody id="resultsBody">
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    </div>

    <script>
        let analysisData = [];
        let filteredData = [];
        let sortColumn = 'opportunity_score';
        let sortDirection = 'desc';

        // Load initial symbols if provided
        const initialSymbols = {symbols_json};
        if (initialSymbols.length > 0) {{
            document.getElementById('symbolsInput').value = initialSymbols.join('\\n');
            setTimeout(runAnalysis, 500);
        }}

        async function runAnalysis() {{
            const input = document.getElementById('symbolsInput').value;
            const symbols = input.split(/[\\n,]/).map(s => s.trim().toUpperCase()).filter(s => s);

            if (symbols.length === 0) {{
                alert('Please enter at least one stock symbol');
                return;
            }}

            document.getElementById('analyzeBtn').disabled = true;
            document.getElementById('loading').style.display = 'block';
            document.getElementById('resultsSection').style.display = 'none';
            document.getElementById('statsRow').style.display = 'none';
            document.getElementById('loadingProgress').textContent = `Analyzing ${{symbols.length}} stocks...`;

            try {{
                const response = await fetch('/analyze/batch', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ symbols }})
                }});

                if (!response.ok) throw new Error('Analysis failed');

                const data = await response.json();
                analysisData = data.results;
                filteredData = [...analysisData];

                updateStats();
                populateSectorFilter();
                renderTable();

                document.getElementById('loading').style.display = 'none';
                document.getElementById('statsRow').style.display = 'flex';
                document.getElementById('resultsSection').style.display = 'block';
            }} catch (error) {{
                alert('Error analyzing stocks: ' + error.message);
                document.getElementById('loading').style.display = 'none';
            }}

            document.getElementById('analyzeBtn').disabled = false;
        }}

        function updateStats() {{
            const successful = analysisData.filter(r => r.status === 'success');
            const scores = successful.map(r => r.opportunity_score).filter(s => s != null);

            document.getElementById('statTotal').textContent = successful.length;
            document.getElementById('statStrongBuy').textContent = successful.filter(r => r.signal === 'strong_buy').length;
            document.getElementById('statBuy').textContent = successful.filter(r => r.signal === 'buy').length;
            document.getElementById('statHold').textContent = successful.filter(r => r.signal === 'hold').length;
            document.getElementById('statSell').textContent = successful.filter(r => r.signal === 'sell' || r.signal === 'strong_sell').length;
            document.getElementById('statAvgScore').textContent = scores.length > 0
                ? (scores.reduce((a, b) => a + b, 0) / scores.length).toFixed(1)
                : '-';
        }}

        function populateSectorFilter() {{
            const sectors = [...new Set(analysisData.map(r => r.sector).filter(s => s))].sort();
            const select = document.getElementById('sectorFilter');
            select.innerHTML = '<option value="">All</option>';
            sectors.forEach(sector => {{
                const opt = document.createElement('option');
                opt.value = sector;
                opt.textContent = sector;
                select.appendChild(opt);
            }});
        }}

        function applyFilters() {{
            const signalFilter = document.getElementById('signalFilter').value;
            const sectorFilter = document.getElementById('sectorFilter').value;

            filteredData = analysisData.filter(r => {{
                if (signalFilter && r.signal !== signalFilter) return false;
                if (sectorFilter && r.sector !== sectorFilter) return false;
                return true;
            }});

            renderTable();
        }}

        function sortTable(column) {{
            if (sortColumn === column) {{
                sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
            }} else {{
                sortColumn = column;
                sortDirection = 'desc';
            }}

            filteredData.sort((a, b) => {{
                let aVal = a[column];
                let bVal = b[column];

                if (aVal == null) return 1;
                if (bVal == null) return -1;

                if (typeof aVal === 'string') {{
                    aVal = aVal.toLowerCase();
                    bVal = bVal.toLowerCase();
                }}

                if (aVal < bVal) return sortDirection === 'asc' ? -1 : 1;
                if (aVal > bVal) return sortDirection === 'asc' ? 1 : -1;
                return 0;
            }});

            // Update header styles
            document.querySelectorAll('th').forEach(th => {{
                th.classList.remove('sorted-asc', 'sorted-desc');
            }});
            const sortedTh = document.querySelector(`th[onclick="sortTable('${{column}}')"]`);
            if (sortedTh) {{
                sortedTh.classList.add(sortDirection === 'asc' ? 'sorted-asc' : 'sorted-desc');
            }}

            renderTable();
        }}

        function renderTable() {{
            const tbody = document.getElementById('resultsBody');
            tbody.innerHTML = '';

            filteredData.forEach(row => {{
                const tr = document.createElement('tr');
                if (row.status === 'error') tr.className = 'error-row';

                tr.innerHTML = `
                    <td class="symbol">${{row.symbol}}</td>
                    <td class="name" title="${{row.name || ''}}">${{row.name || '-'}}</td>
                    <td>${{formatScore(row.opportunity_score)}}</td>
                    <td class="signal-cell">${{formatSignalWithBreakdown(row)}}</td>
                    <td>${{formatPrice(row.current_price)}}</td>
                    <td>${{formatMarketCap(row.market_cap)}}</td>
                    <td class="${{getValueClass(row.pe_ratio, 25, true)}}">${{formatNumber(row.pe_ratio)}}</td>
                    <td class="${{getValueClass(row.forward_pe, 20, true)}}">${{formatNumber(row.forward_pe)}}</td>
                    <td>${{formatNumber(row.ps_ratio)}}</td>
                    <td class="${{getValueClass(row.peg_ratio, 1.5, true)}}">${{formatNumber(row.peg_ratio)}}</td>
                    <td class="${{getValueClass(row.revenue_growth, 0)}}">${{formatPercent(row.revenue_growth)}}</td>
                    <td class="${{getValueClass(row.earnings_growth, 0)}}">${{formatPercent(row.earnings_growth)}}</td>
                    <td class="${{getValueClass(row.return_on_equity, 0.15)}}">${{formatPercent(row.return_on_equity)}}</td>
                    <td class="${{getValueClass(row.profit_margins, 0.1)}}">${{formatPercent(row.profit_margins)}}</td>
                    <td class="${{getValueClass(row.debt_to_equity, 1, true)}}">${{formatNumber(row.debt_to_equity)}}</td>
                    <td>${{format52WeekPos(row.fifty_two_week_position)}}</td>
                    <td>${{formatRecommendation(row.recommendation_key)}}</td>
                    <td>${{row.sector || '-'}}</td>
                    <td>${{formatFactorScores(row)}}</td>
                `;
                tbody.appendChild(tr);
            }});
        }}

        function formatScore(score) {{
            if (score == null) return '-';
            let cls = 'score-medium';
            if (score >= 60) cls = 'score-high';
            else if (score < 40) cls = 'score-low';
            return `<span class="score-badge ${{cls}}">${{score.toFixed(1)}}</span>`;
        }}

        function formatSignal(signal) {{
            if (!signal) return '-';
            const display = signal.replace('_', ' ');
            return `<span class="signal-badge signal-${{signal}}">${{display}}</span>`;
        }}

        function formatSignalWithBreakdown(row) {{
            if (!row.signal) return '-';
            const display = row.signal.replace('_', ' ');

            // Build breakdown rows for main factors
            const factors = [
                {{ name: 'Momentum', key: 'momentum_score', weight: 30 }},
                {{ name: 'Valuation', key: 'valuation_score', weight: 20 }},
                {{ name: 'Growth', key: 'growth_score', weight: 20 }},
                {{ name: 'Quality', key: 'quality_score', weight: 15 }},
                {{ name: 'Sentiment', key: 'sentiment_score', weight: 15 }}
            ];

            let breakdownRows = '';
            factors.forEach(f => {{
                const score = row[f.key];
                const scoreClass = score == null ? '' : (score >= 60 ? 'high' : (score >= 40 ? 'medium' : 'low'));
                const scoreDisplay = score != null ? score.toFixed(1) : 'N/A';
                breakdownRows += `
                    <div class="breakdown-row">
                        <span class="breakdown-factor">${{f.name}}<span class="breakdown-weight">({{f.weight}}%)</span></span>
                        <span class="breakdown-score ${{scoreClass}}">${{scoreDisplay}}</span>
                    </div>
                `;
            }});

            // Add Value Opportunity Bonus if triggered
            let valueOpportunityRow = '';
            if (row.value_opportunity_bonus && row.value_opportunity_bonus > 0) {{
                valueOpportunityRow = `
                    <div class="breakdown-row" style="margin-top: 8px; padding-top: 8px; border-top: 1px dashed #30363d;">
                        <span class="breakdown-factor" style="color: var(--accent);">📈 Value Bonus<span class="breakdown-weight">(+pts)</span></span>
                        <span class="breakdown-score high">+${{row.value_opportunity_bonus.toFixed(1)}}</span>
                    </div>
                `;
            }}

            // Signal descriptions
            const signalDescriptions = {{
                'strong_buy': 'Strong momentum with attractive valuation and solid fundamentals',
                'buy': 'Positive momentum and reasonable valuation metrics',
                'hold': 'Mixed signals - consider position size and risk tolerance',
                'sell': 'Weak momentum or concerning valuation/quality metrics',
                'strong_sell': 'Multiple negative factors - high risk position',
                'error': 'Unable to analyze - data unavailable'
            }};

            let description = signalDescriptions[row.signal] || row.signal_description || '';

            // Add value opportunity reason if applicable
            if (row.value_opportunity_reason) {{
                description = row.value_opportunity_reason;
            }}

            return `
                <span class="signal-badge signal-${{row.signal}}">${{display}}</span>
                <div class="signal-breakdown">
                    <div class="breakdown-title">Score Breakdown</div>
                    ${{breakdownRows}}
                    ${{valueOpportunityRow}}
                    <div class="breakdown-row breakdown-total">
                        <span class="breakdown-factor">Overall Score</span>
                        <span class="breakdown-score ${{row.opportunity_score >= 60 ? 'high' : (row.opportunity_score >= 40 ? 'medium' : 'low')}}">${{row.opportunity_score != null ? row.opportunity_score.toFixed(1) : 'N/A'}}</span>
                    </div>
                    <div class="breakdown-description">${{description}}</div>
                </div>
            `;
        }}

        function formatPrice(price) {{
            if (price == null) return '-';
            return '$' + price.toLocaleString(undefined, {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
        }}

        function formatMarketCap(cap) {{
            if (cap == null) return '-';
            if (cap >= 1e12) return '$' + (cap / 1e12).toFixed(2) + 'T';
            if (cap >= 1e9) return '$' + (cap / 1e9).toFixed(1) + 'B';
            if (cap >= 1e6) return '$' + (cap / 1e6).toFixed(0) + 'M';
            return '$' + cap.toLocaleString();
        }}

        function formatNumber(val) {{
            if (val == null) return '-';
            return val.toFixed(2);
        }}

        function formatPercent(val) {{
            if (val == null) return '-';
            return (val * 100).toFixed(1) + '%';
        }}

        function format52WeekPos(pos) {{
            if (pos == null) return '-';
            const pct = pos.toFixed(0);
            let cls = 'neutral';
            if (pos >= 70) cls = 'positive';
            else if (pos <= 30) cls = 'negative';
            return `<span class="${{cls}}">${{pct}}%</span>`;
        }}

        function formatRecommendation(rec) {{
            if (!rec) return '-';
            const colors = {{
                'strongBuy': 'positive',
                'buy': 'positive',
                'hold': 'neutral',
                'sell': 'negative',
                'strongSell': 'negative'
            }};
            return `<span class="${{colors[rec] || 'neutral'}}">${{rec}}</span>`;
        }}

        function getValueClass(val, threshold, inverse = false) {{
            if (val == null) return 'neutral';
            if (inverse) {{
                return val < threshold ? 'positive' : val > threshold * 1.5 ? 'negative' : 'neutral';
            }}
            return val > threshold ? 'positive' : val < 0 ? 'negative' : 'neutral';
        }}

        function formatFactorScores(row) {{
            const factors = [
                {{ key: 'momentum_score', label: 'M', color: '#3b82f6' }},
                {{ key: 'valuation_score', label: 'V', color: '#8b5cf6' }},
                {{ key: 'growth_score', label: 'G', color: '#22c55e' }},
                {{ key: 'quality_score', label: 'Q', color: '#f59e0b' }},
                {{ key: 'sentiment_score', label: 'S', color: '#ec4899' }},
            ];

            return factors.map(f => {{
                const score = row[f.key];
                if (score == null) return `<div class="factor-score" style="background: var(--bg-tertiary)">-</div>`;
                const bg = getScoreBg(score);
                return `<div class="factor-score" style="background: ${{bg}}" title="${{f.label}}: ${{score.toFixed(0)}}">${{score.toFixed(0)}}</div>`;
            }}).join('');
        }}

        function getScoreBg(score) {{
            if (score >= 70) return 'rgba(34, 197, 94, 0.3)';
            if (score >= 50) return 'rgba(245, 158, 11, 0.3)';
            return 'rgba(239, 68, 68, 0.3)';
        }}

        function exportCSV() {{
            const headers = ['Symbol', 'Name', 'Score', 'Signal', 'Price', 'Market Cap', 'P/E', 'Forward P/E', 'P/S', 'PEG', 'Rev Growth', 'Earn Growth', 'ROE', 'Margin', 'D/E', '52W Pos', 'Analyst', 'Sector', 'Momentum', 'Valuation', 'Growth', 'Quality', 'Sentiment'];

            const rows = filteredData.map(r => [
                r.symbol,
                r.name || '',
                r.opportunity_score?.toFixed(1) || '',
                r.signal || '',
                r.current_price || '',
                r.market_cap || '',
                r.pe_ratio?.toFixed(2) || '',
                r.forward_pe?.toFixed(2) || '',
                r.ps_ratio?.toFixed(2) || '',
                r.peg_ratio?.toFixed(2) || '',
                r.revenue_growth ? (r.revenue_growth * 100).toFixed(1) + '%' : '',
                r.earnings_growth ? (r.earnings_growth * 100).toFixed(1) + '%' : '',
                r.return_on_equity ? (r.return_on_equity * 100).toFixed(1) + '%' : '',
                r.profit_margins ? (r.profit_margins * 100).toFixed(1) + '%' : '',
                r.debt_to_equity?.toFixed(2) || '',
                r.fifty_two_week_position?.toFixed(0) || '',
                r.recommendation_key || '',
                r.sector || '',
                r.momentum_score?.toFixed(0) || '',
                r.valuation_score?.toFixed(0) || '',
                r.growth_score?.toFixed(0) || '',
                r.quality_score?.toFixed(0) || '',
                r.sentiment_score?.toFixed(0) || ''
            ]);

            const csv = [headers, ...rows].map(row => row.map(cell => `"${{cell}}"`).join(',')).join('\\n');
            const blob = new Blob([csv], {{ type: 'text/csv' }});
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `stock_analysis_${{new Date().toISOString().split('T')[0]}}.csv`;
            a.click();
        }}
    </script>
</body>
</html>'''


@app.post("/clear-cache")
async def clear_cache():
    """Clear the benchmark cache."""
    benchmark_cache.clear()
    return {"status": "cache_cleared", "timestamp": datetime.now().isoformat()}


# =============================================================================
# PRE/POST MARKET ENDPOINTS
# =============================================================================

# Market hours (Eastern Time)
MARKET_HOURS = {
    "pre_market_start": 4,    # 4:00 AM ET
    "pre_market_end": 9,      # 9:30 AM ET (we use 9 for simplicity)
    "market_open": 9,         # 9:30 AM ET
    "market_close": 16,       # 4:00 PM ET
    "post_market_start": 16,  # 4:00 PM ET
    "post_market_end": 20,    # 8:00 PM ET
}


async def get_market_status() -> Dict[str, Any]:
    """Get current US market status from Finnhub."""
    try:
        async with httpx.AsyncClient() as client:
            url = f"https://finnhub.io/api/v1/stock/market-status?exchange=US&token={FINNHUB_API_KEY}"
            response = await client.get(url, timeout=10.0)
            if response.status_code == 200:
                data = response.json()
                return {
                    "is_open": data.get("isOpen", False),
                    "session": data.get("session"),  # "pre-market", "regular", "post-market", or null
                    "holiday": data.get("holiday"),
                    "timezone": data.get("timezone", "America/New_York"),
                    "timestamp": datetime.now().isoformat()
                }
    except Exception as e:
        print(f"Error fetching market status: {e}")

    # Fallback: calculate based on current time
    from datetime import timezone as tz
    import pytz
    try:
        et = pytz.timezone('America/New_York')
        now_et = datetime.now(et)
        hour = now_et.hour
        weekday = now_et.weekday()

        if weekday >= 5:  # Weekend
            session = None
            is_open = False
        elif hour < MARKET_HOURS["pre_market_start"]:
            session = None
            is_open = False
        elif hour < MARKET_HOURS["market_open"]:
            session = "pre-market"
            is_open = False
        elif hour < MARKET_HOURS["market_close"]:
            session = "regular"
            is_open = True
        elif hour < MARKET_HOURS["post_market_end"]:
            session = "post-market"
            is_open = False
        else:
            session = None
            is_open = False

        return {
            "is_open": is_open,
            "session": session,
            "holiday": None,
            "timezone": "America/New_York",
            "timestamp": datetime.now().isoformat()
        }
    except:
        return {
            "is_open": False,
            "session": None,
            "holiday": None,
            "timezone": "America/New_York",
            "timestamp": datetime.now().isoformat()
        }


def _fetch_extended_hours_data(symbol: str) -> Dict[str, Any]:
    """Fetch pre/post market data using yfinance (runs in thread pool)."""
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info

        if not info:
            return None

        current_price = info.get("regularMarketPrice") or info.get("currentPrice")
        previous_close = info.get("regularMarketPreviousClose") or info.get("previousClose")

        # Pre-market data
        pre_market_price = info.get("preMarketPrice")
        pre_market_change = info.get("preMarketChange")
        pre_market_change_percent = info.get("preMarketChangePercent")

        # Post-market data
        post_market_price = info.get("postMarketPrice")
        post_market_change = info.get("postMarketChange")
        post_market_change_percent = info.get("postMarketChangePercent")

        # Calculate changes if not provided
        if pre_market_price and previous_close and not pre_market_change:
            pre_market_change = pre_market_price - previous_close
            pre_market_change_percent = (pre_market_change / previous_close) * 100

        if post_market_price and current_price and not post_market_change:
            post_market_change = post_market_price - current_price
            post_market_change_percent = (post_market_change / current_price) * 100

        return {
            "symbol": symbol.upper(),
            "name": info.get("shortName") or info.get("longName") or symbol,
            "current_price": current_price,
            "previous_close": previous_close,
            "pre_market": {
                "price": pre_market_price,
                "change": round(pre_market_change, 2) if pre_market_change else None,
                "change_percent": round(pre_market_change_percent, 2) if pre_market_change_percent else None,
                "available": pre_market_price is not None
            },
            "post_market": {
                "price": post_market_price,
                "change": round(post_market_change, 2) if post_market_change else None,
                "change_percent": round(post_market_change_percent, 2) if post_market_change_percent else None,
                "available": post_market_price is not None
            }
        }
    except Exception as e:
        print(f"Error fetching extended hours data for {symbol}: {e}")
        return None


async def fetch_extended_hours(symbol: str) -> Dict[str, Any]:
    """Fetch extended hours data for a symbol."""
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(executor, _fetch_extended_hours_data, symbol)


def get_extended_hours_message(market_status: Dict, extended_data: Dict) -> str:
    """Generate a human-readable message about extended hours status."""
    session = market_status.get("session")
    is_open = market_status.get("is_open")
    holiday = market_status.get("holiday")

    if holiday:
        return f"Market is closed for {holiday}. Extended hours data not available."

    pre_available = extended_data and extended_data.get("pre_market", {}).get("available")
    post_available = extended_data and extended_data.get("post_market", {}).get("available")

    if session == "pre-market":
        if pre_available:
            return "Pre-market session is active. Showing live pre-market data."
        else:
            return "Pre-market session is active but no trades have occurred yet for this stock."
    elif session == "regular":
        return "Regular market hours. Pre/post market data shows last extended session."
    elif session == "post-market":
        if post_available:
            return "Post-market session is active. Showing live after-hours data."
        else:
            return "Post-market session is active but no trades have occurred yet for this stock."
    else:
        # Market closed
        from datetime import timezone as tz
        try:
            import pytz
            et = pytz.timezone('America/New_York')
            now_et = datetime.now(et)
            weekday = now_et.weekday()

            if weekday >= 5:
                return "Market is closed for the weekend. Showing data from last trading session."
            elif now_et.hour < MARKET_HOURS["pre_market_start"]:
                return "Market is closed. Pre-market trading begins at 4:00 AM ET."
            else:
                return "Market is closed. Extended hours data shows last available prices."
        except:
            return "Market is currently closed."


@app.get("/market-status")
async def market_status_endpoint():
    """Get current US market status."""
    status = await get_market_status()
    return status


@app.get("/extended-hours/{symbol}")
async def get_extended_hours_single(symbol: str):
    """
    Get pre-market and post-market data for a single stock.

    Returns current extended hours prices, changes, and a status message
    explaining the current market session.
    """
    symbol = symbol.upper().strip()

    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    # Get market status and extended hours data in parallel
    import asyncio
    market_status, extended_data = await asyncio.gather(
        get_market_status(),
        fetch_extended_hours(symbol)
    )

    if not extended_data:
        raise HTTPException(status_code=404, detail=f"Could not fetch data for {symbol}")

    # Generate status message
    message = get_extended_hours_message(market_status, extended_data)

    return {
        "symbol": symbol,
        "name": extended_data.get("name"),
        "market_status": market_status,
        "current_price": extended_data.get("current_price"),
        "previous_close": extended_data.get("previous_close"),
        "pre_market": extended_data.get("pre_market"),
        "post_market": extended_data.get("post_market"),
        "message": message,
        "timestamp": datetime.now().isoformat()
    }


class PortfolioRequest(BaseModel):
    symbols: list[str]
    quantities: Optional[Dict[str, float]] = None  # symbol -> quantity for value calculations


@app.post("/extended-hours/portfolio")
async def get_extended_hours_portfolio(request: PortfolioRequest):
    """
    Get pre-market and post-market data for multiple stocks (portfolio).

    Returns individual stock data plus aggregated totals for the portfolio.
    """
    import asyncio

    if not request.symbols:
        raise HTTPException(status_code=400, detail="At least one symbol is required")

    symbols = [s.upper().strip() for s in request.symbols]
    quantities = request.quantities or {}

    # Get market status
    market_status = await get_market_status()

    # Fetch extended hours data for all symbols in parallel
    tasks = [fetch_extended_hours(symbol) for symbol in symbols]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Process results
    stocks = []
    total_pre_market_change = 0.0
    total_post_market_change = 0.0
    total_portfolio_value = 0.0
    total_pre_market_value = 0.0
    total_post_market_value = 0.0
    stocks_with_pre_market = 0
    stocks_with_post_market = 0

    for symbol, result in zip(symbols, results):
        if isinstance(result, Exception) or result is None:
            stocks.append({
                "symbol": symbol,
                "error": str(result) if isinstance(result, Exception) else "No data available",
                "pre_market": {"available": False},
                "post_market": {"available": False}
            })
            continue

        qty = quantities.get(symbol, 1)
        current_price = result.get("current_price") or 0

        stock_data = {
            "symbol": symbol,
            "name": result.get("name"),
            "quantity": qty,
            "current_price": current_price,
            "previous_close": result.get("previous_close"),
            "pre_market": result.get("pre_market"),
            "post_market": result.get("post_market"),
            "position_value": round(current_price * qty, 2)
        }

        # Aggregate pre-market
        pre = result.get("pre_market", {})
        if pre.get("available") and pre.get("price"):
            stocks_with_pre_market += 1
            pre_value = pre["price"] * qty
            stock_data["pre_market_value"] = round(pre_value, 2)
            stock_data["pre_market_position_change"] = round((pre.get("change") or 0) * qty, 2)
            total_pre_market_change += (pre.get("change") or 0) * qty
            total_pre_market_value += pre_value

        # Aggregate post-market
        post = result.get("post_market", {})
        if post.get("available") and post.get("price"):
            stocks_with_post_market += 1
            post_value = post["price"] * qty
            stock_data["post_market_value"] = round(post_value, 2)
            stock_data["post_market_position_change"] = round((post.get("change") or 0) * qty, 2)
            total_post_market_change += (post.get("change") or 0) * qty
            total_post_market_value += post_value

        total_portfolio_value += current_price * qty
        stocks.append(stock_data)

    # Calculate portfolio-level changes
    pre_market_change_pct = None
    post_market_change_pct = None

    if total_portfolio_value > 0:
        if stocks_with_pre_market > 0 and total_pre_market_change != 0:
            pre_market_change_pct = (total_pre_market_change / total_portfolio_value) * 100
        if stocks_with_post_market > 0 and total_post_market_change != 0:
            post_market_change_pct = (total_post_market_change / total_portfolio_value) * 100

    # Generate message
    session = market_status.get("session")
    if session == "pre-market":
        summary_message = f"Pre-market active: {stocks_with_pre_market}/{len(symbols)} stocks trading"
    elif session == "post-market":
        summary_message = f"After-hours active: {stocks_with_post_market}/{len(symbols)} stocks trading"
    elif session == "regular":
        summary_message = "Regular market hours - showing last extended session data"
    else:
        summary_message = "Market closed - showing last available extended hours data"

    return {
        "market_status": market_status,
        "summary": {
            "total_stocks": len(symbols),
            "stocks_with_pre_market_data": stocks_with_pre_market,
            "stocks_with_post_market_data": stocks_with_post_market,
            "portfolio_value": round(total_portfolio_value, 2),
            "pre_market": {
                "total_change": round(total_pre_market_change, 2) if stocks_with_pre_market > 0 else None,
                "change_percent": round(pre_market_change_pct, 2) if pre_market_change_pct else None,
                "portfolio_value": round(total_pre_market_value, 2) if stocks_with_pre_market > 0 else None
            },
            "post_market": {
                "total_change": round(total_post_market_change, 2) if stocks_with_post_market > 0 else None,
                "change_percent": round(post_market_change_pct, 2) if post_market_change_pct else None,
                "portfolio_value": round(total_post_market_value, 2) if stocks_with_post_market > 0 else None
            },
            "message": summary_message
        },
        "stocks": stocks,
        "timestamp": datetime.now().isoformat()
    }


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8002))
    uvicorn.run(app, host="0.0.0.0", port=port)
