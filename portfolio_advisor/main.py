"""
Portfolio Advisor Service

AI-powered portfolio analysis and stock recommendation engine.
Analyzes your current holdings to understand your investment style,
then recommends new positions that align with your interests.

Endpoints:
- POST /analyze - Analyze portfolio and get recommendations
- GET /analyze/ui - Interactive web UI
- GET /health - Health check
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from datetime import datetime
import httpx
import yfinance as yf
import os
import json
import asyncio
from concurrent.futures import ThreadPoolExecutor
import anthropic

app = FastAPI(
    title="Portfolio Advisor",
    description="AI-powered portfolio analysis and recommendation service",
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
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# Initialize Anthropic client
anthropic_client = None
if ANTHROPIC_API_KEY:
    anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# Thread pool for yfinance calls
executor = ThreadPoolExecutor(max_workers=10)


class PortfolioHolding(BaseModel):
    symbol: str
    quantity: float


class PortfolioRequest(BaseModel):
    holdings: List[PortfolioHolding]
    num_recommendations: Optional[int] = 10
    exclude_sectors: Optional[List[str]] = None
    risk_preference: Optional[str] = "moderate"  # conservative, moderate, aggressive
    user_prompt: Optional[str] = None  # Custom refinement prompt (e.g., "focus on Tech", "no financials")


def fetch_stock_info(symbol: str) -> Dict[str, Any]:
    """Fetch stock information from yfinance."""
    try:
        ticker = yf.Ticker(symbol)
        info = ticker.info

        if not info or not info.get("regularMarketPrice"):
            return None

        return {
            "symbol": symbol.upper(),
            "name": info.get("shortName") or info.get("longName") or symbol,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "market_cap": info.get("marketCap"),
            "current_price": info.get("regularMarketPrice"),
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "peg_ratio": info.get("pegRatio"),
            "dividend_yield": info.get("dividendYield"),
            "beta": info.get("beta"),
            "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
            "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
            "revenue_growth": info.get("revenueGrowth"),
            "earnings_growth": info.get("earningsGrowth"),
            "profit_margins": info.get("profitMargins"),
            "return_on_equity": info.get("returnOnEquity"),
            "debt_to_equity": info.get("debtToEquity"),
            "description": info.get("longBusinessSummary", "")[:500] if info.get("longBusinessSummary") else ""
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")
        return None


async def fetch_portfolio_data(holdings: List[PortfolioHolding]) -> List[Dict[str, Any]]:
    """Fetch data for all holdings in parallel."""
    loop = asyncio.get_event_loop()

    async def fetch_one(holding: PortfolioHolding):
        result = await loop.run_in_executor(executor, fetch_stock_info, holding.symbol)
        if result:
            result["quantity"] = holding.quantity
        return result

    results = await asyncio.gather(*[fetch_one(h) for h in holdings])
    return [r for r in results if r is not None]


def calculate_portfolio_weights(holdings_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Calculate portfolio weights based on market value."""
    total_value = sum(
        (h.get("current_price", 0) or 0) * h.get("quantity", 0)
        for h in holdings_data
    )

    if total_value == 0:
        return holdings_data

    for h in holdings_data:
        market_value = (h.get("current_price", 0) or 0) * h.get("quantity", 0)
        h["market_value"] = market_value
        h["weight"] = (market_value / total_value) * 100

    return sorted(holdings_data, key=lambda x: x.get("weight", 0), reverse=True)


def analyze_portfolio_characteristics(holdings_data: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Analyze portfolio to understand investment style."""

    # Sector breakdown
    sectors = {}
    for h in holdings_data:
        sector = h.get("sector") or "Unknown"
        weight = h.get("weight", 0)
        sectors[sector] = sectors.get(sector, 0) + weight

    # Industry breakdown
    industries = {}
    for h in holdings_data:
        industry = h.get("industry") or "Unknown"
        weight = h.get("weight", 0)
        industries[industry] = industries.get(industry, 0) + weight

    # Market cap breakdown
    def get_cap_category(cap):
        if not cap:
            return "Unknown"
        if cap >= 200e9:
            return "Mega Cap (>$200B)"
        elif cap >= 10e9:
            return "Large Cap ($10B-$200B)"
        elif cap >= 2e9:
            return "Mid Cap ($2B-$10B)"
        elif cap >= 300e6:
            return "Small Cap ($300M-$2B)"
        else:
            return "Micro Cap (<$300M)"

    market_caps = {}
    for h in holdings_data:
        cap_cat = get_cap_category(h.get("market_cap"))
        weight = h.get("weight", 0)
        market_caps[cap_cat] = market_caps.get(cap_cat, 0) + weight

    # Average metrics (weighted)
    total_weight = sum(h.get("weight", 0) for h in holdings_data)

    def weighted_avg(key):
        values = [(h.get(key), h.get("weight", 0)) for h in holdings_data if h.get(key) is not None]
        if not values:
            return None
        return sum(v * w for v, w in values) / sum(w for _, w in values)

    avg_pe = weighted_avg("pe_ratio")
    avg_beta = weighted_avg("beta")
    avg_dividend = weighted_avg("dividend_yield")
    avg_growth = weighted_avg("revenue_growth")
    avg_roe = weighted_avg("return_on_equity")

    # Determine investment style
    style_traits = []

    if sectors.get("Technology", 0) > 30:
        style_traits.append("tech-focused")
    if avg_pe and avg_pe > 30:
        style_traits.append("growth-oriented")
    elif avg_pe and avg_pe < 15:
        style_traits.append("value-oriented")
    if avg_beta and avg_beta > 1.2:
        style_traits.append("high-beta/aggressive")
    elif avg_beta and avg_beta < 0.8:
        style_traits.append("low-beta/defensive")
    if avg_dividend and avg_dividend > 0.02:
        style_traits.append("dividend-focused")
    if market_caps.get("Small Cap ($300M-$2B)", 0) + market_caps.get("Micro Cap (<$300M)", 0) > 30:
        style_traits.append("small-cap tilted")
    if market_caps.get("Mega Cap (>$200B)", 0) > 50:
        style_traits.append("mega-cap focused")

    return {
        "total_holdings": len(holdings_data),
        "total_value": sum(h.get("market_value", 0) for h in holdings_data),
        "sectors": dict(sorted(sectors.items(), key=lambda x: x[1], reverse=True)),
        "industries": dict(sorted(industries.items(), key=lambda x: x[1], reverse=True)[:10]),
        "market_cap_breakdown": market_caps,
        "avg_pe_ratio": round(avg_pe, 1) if avg_pe else None,
        "avg_beta": round(avg_beta, 2) if avg_beta else None,
        "avg_dividend_yield": round(avg_dividend * 100, 2) if avg_dividend else None,
        "avg_revenue_growth": round(avg_growth * 100, 1) if avg_growth else None,
        "avg_roe": round(avg_roe * 100, 1) if avg_roe else None,
        "investment_style": style_traits,
        "top_holdings": [
            {"symbol": h["symbol"], "name": h.get("name"), "weight": round(h.get("weight", 0), 1)}
            for h in holdings_data[:5]
        ]
    }


RECOMMENDATION_PROMPT = """You are an expert investment advisor AI agent. Analyze the user's COMPLETE portfolio and recommend new stock positions.

## COMPLETE Portfolio Analysis:
{portfolio_analysis}

## ALL Current Holdings ({total_holdings} stocks):
{holdings_summary}

## Task:
Based on the COMPLETE portfolio above (all {total_holdings} holdings), recommend {num_recommendations} stocks that would complement the user's investment style.

IMPORTANT: Consider the FULL portfolio composition shown above, not just the largest holdings. The sector breakdown and all holdings reflect the user's complete investment allocation.

Risk preference: {risk_preference}
{exclude_sectors_text}
{user_prompt_text}

## Guidelines:
1. Recommend stocks that FIT the user's apparent investment style (sectors, market cap, growth vs value)
2. Also suggest 2-3 "diversification" picks that ADD something missing from the portfolio
3. Consider current market conditions and valuations
4. Include a mix of well-known and potentially overlooked opportunities
5. Do NOT recommend stocks the user already owns (see complete list above)
6. If user provided specific preferences in their prompt, prioritize those

## Output Format (JSON only, no markdown):
{{
  "portfolio_summary": "Brief 2-sentence summary of the user's investment style based on ALL holdings",
  "recommendations": [
    {{
      "symbol": "TICKER",
      "name": "Company Name",
      "sector": "Sector",
      "rationale": "2-3 sentences explaining why this fits the portfolio",
      "fit_type": "core" or "diversification",
      "risk_level": "low", "medium", or "high",
      "key_metrics": {{
        "market_cap": "$XXB",
        "pe_ratio": XX,
        "growth": "XX%"
      }}
    }}
  ],
  "portfolio_gaps": ["List of 2-3 areas the portfolio could diversify into"]
}}
"""


async def get_ai_recommendations(
    portfolio_analysis: Dict[str, Any],
    holdings_data: List[Dict[str, Any]],
    num_recommendations: int = 10,
    exclude_sectors: List[str] = None,
    risk_preference: str = "moderate",
    user_prompt: str = None
) -> Dict[str, Any]:
    """Use Claude to generate personalized stock recommendations."""

    if not anthropic_client:
        raise HTTPException(status_code=500, detail="Anthropic API key not configured")

    # Format ALL holdings (not just top 15!)
    holdings_summary = "\n".join([
        f"- {h['symbol']} ({h.get('name', 'N/A')}): {h.get('weight', 0):.1f}% weight, "
        f"Sector: {h.get('sector', 'N/A')}, P/E: {h.get('pe_ratio', 'N/A')}"
        for h in holdings_data  # ALL holdings now!
    ])

    exclude_text = ""
    if exclude_sectors:
        exclude_text = f"Exclude these sectors: {', '.join(exclude_sectors)}"

    user_prompt_text = ""
    if user_prompt:
        user_prompt_text = f"\n## USER'S SPECIFIC REQUEST:\n{user_prompt}\n\nIMPORTANT: Prioritize the user's request above when making recommendations!"

    prompt = RECOMMENDATION_PROMPT.format(
        portfolio_analysis=json.dumps(portfolio_analysis, indent=2),
        holdings_summary=holdings_summary,
        total_holdings=len(holdings_data),
        num_recommendations=num_recommendations,
        risk_preference=risk_preference,
        exclude_sectors_text=exclude_text,
        user_prompt_text=user_prompt_text
    )

    try:
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=4096,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        response_text = message.content[0].text.strip()

        # Parse JSON from response
        if "```json" in response_text:
            response_text = response_text.split("```json")[1].split("```")[0].strip()
        elif "```" in response_text:
            response_text = response_text.split("```")[1].split("```")[0].strip()

        return json.loads(response_text)

    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}")
        print(f"Response: {response_text}")
        raise HTTPException(status_code=500, detail="Failed to parse AI response")
    except Exception as e:
        print(f"AI error: {e}")
        raise HTTPException(status_code=500, detail=f"AI recommendation failed: {str(e)}")


async def enrich_recommendations(recommendations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Fetch live data for recommended stocks."""
    loop = asyncio.get_event_loop()

    async def fetch_one(rec: Dict[str, Any]):
        symbol = rec.get("symbol", "")
        data = await loop.run_in_executor(executor, fetch_stock_info, symbol)
        if data:
            rec["live_data"] = {
                "current_price": data.get("current_price"),
                "market_cap": data.get("market_cap"),
                "pe_ratio": data.get("pe_ratio"),
                "forward_pe": data.get("forward_pe"),
                "revenue_growth": data.get("revenue_growth"),
                "fifty_two_week_high": data.get("fifty_two_week_high"),
                "fifty_two_week_low": data.get("fifty_two_week_low"),
                "beta": data.get("beta")
            }
            # Calculate 52-week position
            if data.get("current_price") and data.get("fifty_two_week_high") and data.get("fifty_two_week_low"):
                range_size = data["fifty_two_week_high"] - data["fifty_two_week_low"]
                if range_size > 0:
                    rec["live_data"]["week_52_position"] = round(
                        ((data["current_price"] - data["fifty_two_week_low"]) / range_size) * 100, 1
                    )
        return rec

    results = await asyncio.gather(*[fetch_one(r) for r in recommendations])
    return results


# Opportunity Analyzer integration
OPPORTUNITY_ANALYZER_URL = os.environ.get("OPPORTUNITY_ANALYZER_URL", "http://opportunity-analyzer:8002")


async def enrich_with_opportunity_scores(recommendations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Fetch opportunity scores from the Opportunity Analyzer service."""

    symbols = [rec.get("symbol", "") for rec in recommendations if rec.get("symbol")]

    if not symbols:
        return recommendations

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{OPPORTUNITY_ANALYZER_URL}/analyze/batch",
                json={"symbols": symbols}
            )

            if response.status_code != 200:
                print(f"Opportunity Analyzer returned {response.status_code}")
                return recommendations

            data = response.json()
            results = data.get("results", [])

            # Create a lookup by symbol
            scores_by_symbol = {r["symbol"]: r for r in results if r.get("symbol")}

            # Enrich recommendations with opportunity scores
            for rec in recommendations:
                symbol = rec.get("symbol", "").upper()
                if symbol in scores_by_symbol:
                    opp_data = scores_by_symbol[symbol]
                    rec["opportunity_analysis"] = {
                        "opportunity_score": opp_data.get("opportunity_score"),
                        "signal": opp_data.get("signal"),
                        "signal_description": opp_data.get("signal_description"),
                        "momentum_score": opp_data.get("momentum_score"),
                        "valuation_score": opp_data.get("valuation_score"),
                        "growth_score": opp_data.get("growth_score"),
                        "quality_score": opp_data.get("quality_score"),
                        "sentiment_score": opp_data.get("sentiment_score"),
                        "value_opportunity_bonus": opp_data.get("value_opportunity_bonus"),
                        "value_opportunity_reason": opp_data.get("value_opportunity_reason"),
                        "fifty_two_week_position": opp_data.get("fifty_two_week_position"),
                        "pe_ratio": opp_data.get("pe_ratio"),
                        "ps_ratio": opp_data.get("ps_ratio"),
                        "debt_to_equity": opp_data.get("debt_to_equity"),
                        "profit_margins": opp_data.get("profit_margins"),
                        "return_on_equity": opp_data.get("return_on_equity"),
                    }

            return recommendations

    except Exception as e:
        print(f"Error fetching opportunity scores: {e}")
        return recommendations


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "portfolio-advisor", "timestamp": datetime.now().isoformat()}


@app.post("/analyze")
async def analyze_portfolio(request: PortfolioRequest):
    """Analyze portfolio and generate AI-powered recommendations."""

    if not request.holdings:
        raise HTTPException(status_code=400, detail="No holdings provided")

    # Fetch data for all holdings
    holdings_data = await fetch_portfolio_data(request.holdings)

    if not holdings_data:
        raise HTTPException(status_code=400, detail="Could not fetch data for any holdings")

    # Calculate weights and analyze
    holdings_data = calculate_portfolio_weights(holdings_data)
    portfolio_analysis = analyze_portfolio_characteristics(holdings_data)

    # Get AI recommendations
    ai_response = await get_ai_recommendations(
        portfolio_analysis,
        holdings_data,
        num_recommendations=request.num_recommendations,
        exclude_sectors=request.exclude_sectors,
        risk_preference=request.risk_preference,
        user_prompt=request.user_prompt
    )

    # Enrich recommendations with live data
    if ai_response.get("recommendations"):
        ai_response["recommendations"] = await enrich_recommendations(ai_response["recommendations"])
        # Enrich with opportunity analyzer scores
        ai_response["recommendations"] = await enrich_with_opportunity_scores(ai_response["recommendations"])

    return {
        "timestamp": datetime.now().isoformat(),
        "portfolio_analysis": portfolio_analysis,
        "ai_recommendations": ai_response,
        "holdings_analyzed": len(holdings_data)
    }


@app.get("/analyze/ui")
async def analyze_ui(request: Request):
    """Render the portfolio advisor UI."""
    return HTMLResponse(content=render_ui_html())


def render_ui_html() -> str:
    """Render the portfolio advisor HTML page."""
    return '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Portfolio Advisor - AI Stock Recommendations</title>
    <style>
        :root {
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
        }

        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg-primary);
            color: var(--text-primary);
            line-height: 1.6;
            min-height: 100vh;
        }

        .container {
            max-width: 1400px;
            margin: 0 auto;
            padding: 24px;
        }

        header {
            text-align: center;
            margin-bottom: 32px;
        }

        h1 {
            font-size: 32px;
            font-weight: 700;
            margin-bottom: 8px;
        }

        h1 span {
            color: var(--accent);
        }

        .subtitle {
            color: var(--text-secondary);
            font-size: 16px;
        }

        .input-section {
            background: var(--bg-secondary);
            border-radius: 12px;
            padding: 24px;
            margin-bottom: 24px;
        }

        .input-section h2 {
            font-size: 18px;
            margin-bottom: 16px;
            color: var(--text-primary);
        }

        .form-row {
            display: flex;
            gap: 16px;
            margin-bottom: 16px;
            flex-wrap: wrap;
        }

        .form-group {
            flex: 1;
            min-width: 200px;
        }

        .form-group label {
            display: block;
            font-size: 13px;
            color: var(--text-secondary);
            margin-bottom: 6px;
        }

        textarea {
            width: 100%;
            background: var(--bg-tertiary);
            border: 1px solid #30363d;
            border-radius: 8px;
            padding: 12px;
            color: var(--text-primary);
            font-family: monospace;
            font-size: 13px;
            resize: vertical;
            min-height: 120px;
        }

        textarea:focus {
            outline: none;
            border-color: var(--accent);
        }

        select, input[type="number"] {
            width: 100%;
            background: var(--bg-tertiary);
            border: 1px solid #30363d;
            border-radius: 8px;
            padding: 10px 12px;
            color: var(--text-primary);
            font-size: 14px;
        }

        select:focus, input:focus {
            outline: none;
            border-color: var(--accent);
        }

        .btn {
            background: var(--accent);
            color: white;
            border: none;
            border-radius: 8px;
            padding: 12px 32px;
            font-size: 15px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
        }

        .btn:hover {
            opacity: 0.9;
            transform: translateY(-1px);
        }

        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }

        .btn-row {
            display: flex;
            justify-content: center;
            margin-top: 20px;
        }

        .loading {
            display: none;
            text-align: center;
            padding: 60px 20px;
        }

        .loading.active {
            display: block;
        }

        .spinner {
            width: 50px;
            height: 50px;
            border: 4px solid var(--bg-tertiary);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: spin 1s linear infinite;
            margin: 0 auto 20px;
        }

        @keyframes spin {
            to { transform: rotate(360deg); }
        }

        .results {
            display: none;
        }

        .results.active {
            display: block;
        }

        .summary-section {
            background: var(--bg-secondary);
            border-radius: 12px;
            padding: 24px;
            margin-bottom: 24px;
        }

        .summary-section h2 {
            font-size: 20px;
            margin-bottom: 16px;
            display: flex;
            align-items: center;
            gap: 10px;
        }

        .portfolio-stats {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 16px;
            margin-bottom: 20px;
        }

        .stat-card {
            background: var(--bg-tertiary);
            border-radius: 8px;
            padding: 16px;
            text-align: center;
        }

        .stat-value {
            font-size: 24px;
            font-weight: 700;
            color: var(--accent);
        }

        .stat-label {
            font-size: 12px;
            color: var(--text-secondary);
            margin-top: 4px;
        }

        .style-tags {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 12px;
        }

        .style-tag {
            background: rgba(124, 92, 255, 0.2);
            color: var(--accent);
            padding: 6px 12px;
            border-radius: 20px;
            font-size: 13px;
            font-weight: 500;
        }

        .sector-breakdown {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 12px;
        }

        .sector-item {
            background: var(--bg-tertiary);
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 12px;
        }

        .sector-item span {
            color: var(--accent);
            font-weight: 600;
        }

        .recommendations-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
            gap: 20px;
        }

        .rec-card {
            background: var(--bg-secondary);
            border-radius: 12px;
            padding: 20px;
            border: 1px solid #30363d;
            transition: all 0.2s;
        }

        .rec-card:hover {
            border-color: var(--accent);
            transform: translateY(-2px);
        }

        .rec-card.diversification {
            border-left: 3px solid var(--yellow);
        }

        .rec-card.core {
            border-left: 3px solid var(--green);
        }

        .rec-header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            margin-bottom: 12px;
        }

        .rec-symbol {
            font-size: 20px;
            font-weight: 700;
            color: var(--accent);
        }

        .rec-name {
            font-size: 14px;
            color: var(--text-secondary);
            margin-top: 2px;
        }

        .rec-badges {
            display: flex;
            gap: 6px;
        }

        .badge {
            padding: 4px 8px;
            border-radius: 4px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
        }

        .badge-core {
            background: rgba(34, 197, 94, 0.2);
            color: var(--green);
        }

        .badge-diversification {
            background: rgba(245, 158, 11, 0.2);
            color: var(--yellow);
        }

        .badge-risk-low {
            background: rgba(34, 197, 94, 0.2);
            color: var(--green);
        }

        .badge-risk-medium {
            background: rgba(245, 158, 11, 0.2);
            color: var(--yellow);
        }

        .badge-risk-high {
            background: rgba(239, 68, 68, 0.2);
            color: var(--red);
        }

        .rec-sector {
            font-size: 12px;
            color: var(--text-secondary);
            margin-bottom: 12px;
        }

        .rec-rationale {
            font-size: 14px;
            color: var(--text-primary);
            margin-bottom: 16px;
            line-height: 1.5;
        }

        .rec-metrics {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 12px;
            background: var(--bg-tertiary);
            border-radius: 8px;
            padding: 12px;
        }

        .metric {
            text-align: center;
        }

        .metric-value {
            font-size: 16px;
            font-weight: 600;
            color: var(--text-primary);
        }

        .metric-label {
            font-size: 10px;
            color: var(--text-secondary);
            text-transform: uppercase;
        }

        /* Opportunity Analysis Styles */
        .opp-analysis {
            background: var(--bg-tertiary);
            border-radius: 8px;
            padding: 12px;
            margin-bottom: 12px;
        }

        .opp-header {
            display: flex;
            align-items: center;
            gap: 10px;
            margin-bottom: 10px;
        }

        .opp-score {
            font-size: 24px;
            font-weight: 700;
            padding: 4px 12px;
            border-radius: 8px;
        }

        .opp-score.high {
            background: rgba(34, 197, 94, 0.2);
            color: var(--green);
        }

        .opp-score.medium {
            background: rgba(245, 158, 11, 0.2);
            color: var(--yellow);
        }

        .opp-score.low {
            background: rgba(239, 68, 68, 0.2);
            color: var(--red);
        }

        .opp-signal {
            font-size: 12px;
            font-weight: 600;
            padding: 4px 10px;
            border-radius: 4px;
            text-transform: uppercase;
        }

        .signal-buy {
            background: rgba(34, 197, 94, 0.2);
            color: var(--green);
        }

        .signal-hold {
            background: rgba(245, 158, 11, 0.2);
            color: var(--yellow);
        }

        .signal-sell {
            background: rgba(239, 68, 68, 0.2);
            color: var(--red);
        }

        .value-bonus {
            font-size: 11px;
            color: var(--accent);
            font-weight: 600;
            margin-left: auto;
        }

        .factor-bars {
            display: flex;
            flex-direction: column;
            gap: 6px;
        }

        .factor-bar {
            display: flex;
            align-items: center;
            gap: 8px;
        }

        .factor-name {
            font-size: 10px;
            color: var(--text-secondary);
            width: 28px;
            text-transform: uppercase;
        }

        .factor-track {
            flex: 1;
            height: 6px;
            background: var(--bg-secondary);
            border-radius: 3px;
            overflow: hidden;
        }

        .factor-fill {
            height: 100%;
            border-radius: 3px;
            transition: width 0.3s ease;
        }

        .factor-fill.high {
            background: var(--green);
        }

        .factor-fill.medium {
            background: var(--yellow);
        }

        .factor-fill.low {
            background: var(--red);
        }

        .factor-value {
            font-size: 10px;
            color: var(--text-secondary);
            width: 24px;
            text-align: right;
        }

        .gaps-section {
            background: var(--bg-secondary);
            border-radius: 12px;
            padding: 24px;
            margin-top: 24px;
        }

        .gaps-section h3 {
            font-size: 16px;
            margin-bottom: 12px;
            color: var(--yellow);
        }

        .gaps-list {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
        }

        .gap-item {
            background: rgba(245, 158, 11, 0.1);
            border: 1px solid rgba(245, 158, 11, 0.3);
            padding: 8px 16px;
            border-radius: 8px;
            font-size: 14px;
        }

        .ai-summary {
            background: linear-gradient(135deg, rgba(124, 92, 255, 0.1), rgba(59, 130, 246, 0.1));
            border: 1px solid rgba(124, 92, 255, 0.3);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 24px;
            font-size: 15px;
            line-height: 1.6;
        }

        .error-message {
            background: rgba(239, 68, 68, 0.1);
            border: 1px solid var(--red);
            border-radius: 8px;
            padding: 16px;
            color: var(--red);
            margin-bottom: 20px;
            display: none;
        }

        .error-message.active {
            display: block;
        }

        .sample-btn {
            background: transparent;
            border: 1px solid var(--accent);
            color: var(--accent);
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 12px;
            cursor: pointer;
            margin-left: 10px;
        }

        .sample-btn:hover {
            background: rgba(124, 92, 255, 0.1);
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>Portfolio <span>Advisor</span></h1>
            <p class="subtitle">AI-powered stock recommendations based on your investment style</p>
        </header>

        <div class="input-section">
            <h2>
                Enter Your Portfolio
                <button class="sample-btn" onclick="loadSamplePortfolio()">Load Sample</button>
            </h2>
            <div class="form-row">
                <div class="form-group" style="flex: 2;">
                    <label>Holdings (one per line: SYMBOL,QUANTITY)</label>
                    <textarea id="holdings" placeholder="AAPL,50&#10;MSFT,30&#10;NVDA,20&#10;GOOGL,15"></textarea>
                </div>
            </div>
            <div class="form-row">
                <div class="form-group">
                    <label>Number of Recommendations</label>
                    <input type="number" id="numRecs" value="10" min="5" max="20">
                </div>
                <div class="form-group">
                    <label>Risk Preference</label>
                    <select id="riskPref">
                        <option value="conservative">Conservative</option>
                        <option value="moderate" selected>Moderate</option>
                        <option value="aggressive">Aggressive</option>
                    </select>
                </div>
            </div>
            <div class="form-row">
                <div class="form-group" style="flex: 2;">
                    <label>Refinement Prompt (optional)</label>
                    <input type="text" id="userPrompt" placeholder="e.g., Focus on Tech stocks, No financials, Space tech companies, Undervalued growth stocks..." style="width: 100%; background: var(--bg-tertiary); border: 1px solid #30363d; border-radius: 8px; padding: 10px 12px; color: var(--text-primary); font-size: 14px;">
                </div>
            </div>
            <div class="btn-row">
                <button class="btn" id="analyzeBtn" onclick="analyzePortfolio()">
                    Analyze & Get Recommendations
                </button>
            </div>
        </div>

        <div class="error-message" id="errorMessage"></div>

        <div class="loading" id="loading">
            <div class="spinner"></div>
            <p>Analyzing your portfolio and generating personalized recommendations...</p>
            <p style="color: var(--text-secondary); margin-top: 8px; font-size: 14px;">This may take 30-60 seconds</p>
        </div>

        <div class="results" id="results">
            <div class="ai-summary" id="aiSummary"></div>

            <div class="summary-section">
                <h2>📊 Portfolio Analysis</h2>
                <div class="portfolio-stats" id="portfolioStats"></div>
                <div id="investmentStyle"></div>
                <div id="sectorBreakdown"></div>
            </div>

            <div class="summary-section">
                <h2>💡 Recommended Positions</h2>
                <div class="recommendations-grid" id="recommendations"></div>
            </div>

            <div class="gaps-section" id="gapsSection">
                <h3>🎯 Portfolio Gaps to Consider</h3>
                <div class="gaps-list" id="gapsList"></div>
            </div>
        </div>
    </div>

    <script>
        function loadSamplePortfolio() {
            document.getElementById('holdings').value = `NVDA,25
MSFT,40
AAPL,35
AMZN,20
META,15
PLTR,100
TSM,30
AMD,25
CRM,10
SHOP,12`;
        }

        async function analyzePortfolio() {
            const holdingsText = document.getElementById('holdings').value.trim();
            const numRecs = parseInt(document.getElementById('numRecs').value);
            const riskPref = document.getElementById('riskPref').value;
            const userPrompt = document.getElementById('userPrompt').value.trim();

            if (!holdingsText) {
                showError('Please enter your holdings');
                return;
            }

            // Parse holdings
            const holdings = [];
            const lines = holdingsText.split('\\n');
            for (const line of lines) {
                const parts = line.trim().split(/[,\\s]+/);
                if (parts.length >= 2) {
                    const symbol = parts[0].toUpperCase();
                    const quantity = parseFloat(parts[1]);
                    if (symbol && !isNaN(quantity) && quantity > 0) {
                        holdings.push({ symbol, quantity });
                    }
                } else if (parts.length === 1 && parts[0]) {
                    holdings.push({ symbol: parts[0].toUpperCase(), quantity: 1 });
                }
            }

            if (holdings.length === 0) {
                showError('Could not parse any holdings. Format: SYMBOL,QUANTITY (one per line)');
                return;
            }

            // Show loading
            document.getElementById('loading').classList.add('active');
            document.getElementById('results').classList.remove('active');
            document.getElementById('errorMessage').classList.remove('active');
            document.getElementById('analyzeBtn').disabled = true;

            try {
                const requestBody = {
                    holdings,
                    num_recommendations: numRecs,
                    risk_preference: riskPref
                };

                // Add user prompt if provided
                if (userPrompt) {
                    requestBody.user_prompt = userPrompt;
                }

                const response = await fetch('/analyze', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(requestBody)
                });

                if (!response.ok) {
                    const error = await response.json();
                    throw new Error(error.detail || 'Analysis failed');
                }

                const data = await response.json();
                renderResults(data);

            } catch (error) {
                showError(error.message);
            } finally {
                document.getElementById('loading').classList.remove('active');
                document.getElementById('analyzeBtn').disabled = false;
            }
        }

        function showError(message) {
            const el = document.getElementById('errorMessage');
            el.textContent = message;
            el.classList.add('active');
        }

        function formatMarketCap(cap) {
            if (!cap) return 'N/A';
            if (cap >= 1e12) return '$' + (cap / 1e12).toFixed(1) + 'T';
            if (cap >= 1e9) return '$' + (cap / 1e9).toFixed(0) + 'B';
            if (cap >= 1e6) return '$' + (cap / 1e6).toFixed(0) + 'M';
            return '$' + cap.toLocaleString();
        }

        function renderResults(data) {
            const analysis = data.portfolio_analysis;
            const ai = data.ai_recommendations;

            // AI Summary
            document.getElementById('aiSummary').textContent = ai.portfolio_summary || '';

            // Portfolio stats
            const statsHtml = `
                <div class="stat-card">
                    <div class="stat-value">${analysis.total_holdings}</div>
                    <div class="stat-label">Holdings</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${formatMarketCap(analysis.total_value)}</div>
                    <div class="stat-label">Total Value</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${analysis.avg_pe_ratio || 'N/A'}</div>
                    <div class="stat-label">Avg P/E</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${analysis.avg_beta || 'N/A'}</div>
                    <div class="stat-label">Avg Beta</div>
                </div>
                <div class="stat-card">
                    <div class="stat-value">${analysis.avg_revenue_growth ? analysis.avg_revenue_growth + '%' : 'N/A'}</div>
                    <div class="stat-label">Avg Growth</div>
                </div>
            `;
            document.getElementById('portfolioStats').innerHTML = statsHtml;

            // Investment style tags
            const styleTags = (analysis.investment_style || [])
                .map(s => `<span class="style-tag">${s}</span>`)
                .join('');
            document.getElementById('investmentStyle').innerHTML = styleTags ?
                `<div style="margin-top: 16px;"><strong>Investment Style:</strong><div class="style-tags">${styleTags}</div></div>` : '';

            // Sector breakdown
            const sectors = Object.entries(analysis.sectors || {})
                .slice(0, 6)
                .map(([sector, weight]) => `<span class="sector-item">${sector}: <span>${weight.toFixed(1)}%</span></span>`)
                .join('');
            document.getElementById('sectorBreakdown').innerHTML = sectors ?
                `<div style="margin-top: 16px;"><strong>Top Sectors:</strong><div class="sector-breakdown">${sectors}</div></div>` : '';

            // Recommendations
            const recsHtml = (ai.recommendations || []).map(rec => {
                const live = rec.live_data || {};
                const opp = rec.opportunity_analysis || {};
                const price = live.current_price ? '$' + live.current_price.toFixed(2) : 'N/A';
                const pe = live.pe_ratio ? live.pe_ratio.toFixed(1) : (rec.key_metrics?.pe_ratio || 'N/A');
                const w52 = opp.fifty_two_week_position ? opp.fifty_two_week_position.toFixed(0) + '%' : (live.week_52_position ? live.week_52_position + '%' : 'N/A');

                // Opportunity score formatting
                const oppScore = opp.opportunity_score;
                const oppScoreClass = oppScore >= 60 ? 'high' : (oppScore >= 40 ? 'medium' : 'low');
                const signal = opp.signal || '';
                const signalClass = signal.includes('buy') ? 'buy' : (signal.includes('sell') ? 'sell' : 'hold');

                // Factor scores
                const factors = [
                    { name: 'Mom', score: opp.momentum_score },
                    { name: 'Val', score: opp.valuation_score },
                    { name: 'Grw', score: opp.growth_score },
                    { name: 'Qlt', score: opp.quality_score },
                    { name: 'Sen', score: opp.sentiment_score }
                ];

                const factorBars = factors.map(f => {
                    if (f.score == null) return '';
                    const barClass = f.score >= 60 ? 'high' : (f.score >= 40 ? 'medium' : 'low');
                    return `<div class="factor-bar">
                        <span class="factor-name">${f.name}</span>
                        <div class="factor-track"><div class="factor-fill ${barClass}" style="width: ${f.score}%"></div></div>
                        <span class="factor-value">${f.score.toFixed(0)}</span>
                    </div>`;
                }).join('');

                // Value opportunity bonus
                const valueBonus = opp.value_opportunity_bonus && opp.value_opportunity_bonus > 0
                    ? `<div class="value-bonus">+${opp.value_opportunity_bonus.toFixed(1)} Value Bonus</div>`
                    : '';

                // Opportunity analysis section
                const oppSection = oppScore != null ? `
                    <div class="opp-analysis">
                        <div class="opp-header">
                            <div class="opp-score ${oppScoreClass}">${oppScore.toFixed(0)}</div>
                            <div class="opp-signal signal-${signalClass}">${signal.replace('_', ' ')}</div>
                            ${valueBonus}
                        </div>
                        <div class="factor-bars">${factorBars}</div>
                    </div>
                ` : '';

                return `
                    <div class="rec-card ${rec.fit_type}">
                        <div class="rec-header">
                            <div>
                                <div class="rec-symbol">${rec.symbol}</div>
                                <div class="rec-name">${rec.name}</div>
                            </div>
                            <div class="rec-badges">
                                <span class="badge badge-${rec.fit_type}">${rec.fit_type}</span>
                                <span class="badge badge-risk-${rec.risk_level}">${rec.risk_level}</span>
                            </div>
                        </div>
                        <div class="rec-sector">${rec.sector}</div>
                        <div class="rec-rationale">${rec.rationale}</div>
                        ${oppSection}
                        <div class="rec-metrics">
                            <div class="metric">
                                <div class="metric-value">${price}</div>
                                <div class="metric-label">Price</div>
                            </div>
                            <div class="metric">
                                <div class="metric-value">${pe}</div>
                                <div class="metric-label">P/E</div>
                            </div>
                            <div class="metric">
                                <div class="metric-value">${w52}</div>
                                <div class="metric-label">52W Pos</div>
                            </div>
                        </div>
                    </div>
                `;
            }).join('');
            document.getElementById('recommendations').innerHTML = recsHtml;

            // Portfolio gaps
            const gaps = (ai.portfolio_gaps || [])
                .map(gap => `<span class="gap-item">${gap}</span>`)
                .join('');
            if (gaps) {
                document.getElementById('gapsList').innerHTML = gaps;
                document.getElementById('gapsSection').style.display = 'block';
            } else {
                document.getElementById('gapsSection').style.display = 'none';
            }

            // Show results
            document.getElementById('results').classList.add('active');
        }
    </script>
</body>
</html>
'''


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8004)
