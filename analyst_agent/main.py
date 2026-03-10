from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import anthropic
import os
from datetime import datetime
from pathlib import Path
import httpx
import threading
import time
import uuid
import asyncio
from concurrent.futures import ThreadPoolExecutor

# =============================================================================
# JOB QUEUE FOR ASYNC ANALYSIS (Solves iOS connection timeout issues)
# =============================================================================

class AnalysisJob:
    def __init__(self, ticker: str):
        self.id = str(uuid.uuid4())[:8]
        self.ticker = ticker.upper()
        self.status = "pending"  # pending, running, completed, failed
        self.result = None
        self.error = None
        self.created_at = datetime.now()
        self.completed_at = None

# In-memory job store (jobs expire after 10 minutes)
analysis_jobs = {}
job_executor = ThreadPoolExecutor(max_workers=3)

# =============================================================================
# ANALYSIS CACHE (Persists completed analyses for quick retrieval)
# =============================================================================

class CachedAnalysis:
    def __init__(self, ticker: str, result: dict):
        self.ticker = ticker.upper()
        self.result = result
        self.cached_at = datetime.now()

    def to_dict(self):
        return {
            "ticker": self.ticker,
            "result": self.result,
            "cached_at": self.cached_at.isoformat(),
            "age_minutes": int((datetime.now() - self.cached_at).total_seconds() / 60)
        }

# Cache storage - persists until server restart
analysis_cache = {}

# =============================================================================
# TOKEN USAGE TRACKING & COST CONTROL
# =============================================================================

# Anthropic pricing (as of 2025) - per 1M tokens
PRICING = {
    "claude-sonnet-4-20250514": {"input": 3.00, "output": 15.00},
    "claude-opus-4-20250514": {"input": 15.00, "output": 75.00},
    "claude-haiku-3-20240307": {"input": 0.25, "output": 1.25},
}

# Default limits
DEFAULT_MAX_COST_PER_REQUEST = 2.00  # $2 max per request
DEFAULT_MAX_TOKENS = 16000
DEFAULT_MODEL = "claude-sonnet-4-20250514"


class TokenTracker:
    """Track token usage and costs across all requests."""

    def __init__(self):
        self.lock = threading.Lock()
        self.requests = []  # List of {timestamp, ticker, input_tokens, output_tokens, cost, model}
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost = 0.0
        self.request_count = 0
        self.max_cost_per_request = DEFAULT_MAX_COST_PER_REQUEST
        self.max_tokens = DEFAULT_MAX_TOKENS
        self.model = DEFAULT_MODEL
        self.pending_approvals = {}  # {ticker: {estimated_cost, prompt_tokens, timestamp}}

    def estimate_cost(self, prompt: str, model: str = None) -> dict:
        """Estimate the cost of a request before running it."""
        model = model or self.model
        pricing = PRICING.get(model, PRICING[DEFAULT_MODEL])

        # Rough estimate: 1 token ≈ 4 characters for input
        estimated_input_tokens = len(prompt) // 4
        # Assume output will use max_tokens (worst case)
        estimated_output_tokens = self.max_tokens

        input_cost = (estimated_input_tokens / 1_000_000) * pricing["input"]
        output_cost = (estimated_output_tokens / 1_000_000) * pricing["output"]
        total_cost = input_cost + output_cost

        return {
            "estimated_input_tokens": estimated_input_tokens,
            "estimated_output_tokens": estimated_output_tokens,
            "estimated_input_cost": round(input_cost, 4),
            "estimated_output_cost": round(output_cost, 4),
            "estimated_total_cost": round(total_cost, 4),
            "model": model,
            "max_cost_limit": self.max_cost_per_request,
            "would_exceed_limit": total_cost > self.max_cost_per_request
        }

    def record_usage(self, ticker: str, input_tokens: int, output_tokens: int, model: str = None):
        """Record actual token usage after a request."""
        model = model or self.model
        pricing = PRICING.get(model, PRICING[DEFAULT_MODEL])

        input_cost = (input_tokens / 1_000_000) * pricing["input"]
        output_cost = (output_tokens / 1_000_000) * pricing["output"]
        total_cost = input_cost + output_cost

        with self.lock:
            self.requests.append({
                "timestamp": datetime.now().isoformat(),
                "ticker": ticker,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost": round(total_cost, 4),
                "model": model
            })
            self.total_input_tokens += input_tokens
            self.total_output_tokens += output_tokens
            self.total_cost += total_cost
            self.request_count += 1

            # Keep only last 100 requests in memory
            if len(self.requests) > 100:
                self.requests = self.requests[-100:]

        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost": round(total_cost, 4)
        }

    def create_approval_request(self, ticker: str, estimate: dict) -> str:
        """Create a pending approval request and return approval token."""
        approval_token = f"{ticker}_{int(time.time())}"
        with self.lock:
            self.pending_approvals[approval_token] = {
                "ticker": ticker,
                "estimate": estimate,
                "timestamp": time.time(),
                "approved": False
            }
            # Clean up old approvals (older than 10 minutes)
            cutoff = time.time() - 600
            self.pending_approvals = {
                k: v for k, v in self.pending_approvals.items()
                if v["timestamp"] > cutoff
            }
        return approval_token

    def approve_request(self, approval_token: str) -> bool:
        """Approve a pending request."""
        with self.lock:
            if approval_token in self.pending_approvals:
                self.pending_approvals[approval_token]["approved"] = True
                return True
            return False

    def is_approved(self, approval_token: str) -> bool:
        """Check if a request is approved."""
        with self.lock:
            approval = self.pending_approvals.get(approval_token)
            return approval is not None and approval["approved"]

    def get_pending_approval(self, approval_token: str) -> dict:
        """Get pending approval details."""
        with self.lock:
            return self.pending_approvals.get(approval_token)

    def get_stats(self) -> dict:
        """Get current usage statistics."""
        with self.lock:
            # Calculate costs for last hour, last day
            now = time.time()
            hour_ago = now - 3600
            day_ago = now - 86400

            hour_cost = sum(r["cost"] for r in self.requests
                          if datetime.fromisoformat(r["timestamp"]).timestamp() > hour_ago)
            day_cost = sum(r["cost"] for r in self.requests
                         if datetime.fromisoformat(r["timestamp"]).timestamp() > day_ago)

            return {
                "total_requests": self.request_count,
                "total_input_tokens": self.total_input_tokens,
                "total_output_tokens": self.total_output_tokens,
                "total_cost": round(self.total_cost, 4),
                "cost_last_hour": round(hour_cost, 4),
                "cost_last_day": round(day_cost, 4),
                "current_model": self.model,
                "max_cost_per_request": self.max_cost_per_request,
                "max_tokens": self.max_tokens,
                "recent_requests": self.requests[-10:]  # Last 10 requests
            }

    def update_config(self, max_cost: float = None, max_tokens: int = None, model: str = None):
        """Update configuration."""
        with self.lock:
            if max_cost is not None:
                self.max_cost_per_request = max_cost
            if max_tokens is not None:
                self.max_tokens = max_tokens
            if model is not None and model in PRICING:
                self.model = model


# Global token tracker instance
token_tracker = TokenTracker()


def get_quarter_info():
    """
    Phase 1 & 2: Determine current date and calculate quarters.
    Returns dict with current_quarter, most_recent_completed_quarter, and list of 8 quarters to analyze.
    """
    today = datetime.now()
    year = today.year
    month = today.month

    # Phase 1: Figure out current quarter
    if month <= 3:
        current_q = 1
        current_q_year = year
    elif month <= 6:
        current_q = 2
        current_q_year = year
    elif month <= 9:
        current_q = 3
        current_q_year = year
    else:
        current_q = 4
        current_q_year = year

    # Phase 2: Most recent COMPLETED quarter (one before current)
    if current_q == 1:
        completed_q = 4
        completed_q_year = year - 1
    else:
        completed_q = current_q - 1
        completed_q_year = year

    # Phase 3: Generate 8 completed quarters going backwards
    quarters = []
    q = completed_q
    q_year = completed_q_year
    for _ in range(8):
        quarters.append(f"Q{q} {q_year}")
        q -= 1
        if q == 0:
            q = 4
            q_year -= 1

    return {
        "today": today.strftime("%B %d, %Y"),
        "current_quarter": f"Q{current_q} {current_q_year}",
        "most_recent_completed_quarter": f"Q{completed_q} {completed_q_year}",
        "quarters_to_analyze": quarters
    }

# Main app URL for fetching config and market data
MAIN_APP_URL = os.environ.get("MAIN_APP_URL", "http://localhost:8000")


def is_ai_enabled() -> bool:
    """Check if AI analysis is enabled via config."""
    try:
        response = httpx.get(f"{MAIN_APP_URL}/api/config/analyst_ai_enabled", timeout=5)
        if response.status_code == 200:
            data = response.json()
            return data.get("value") == "1"
    except Exception as e:
        print(f"Error checking AI config: {e}")
    return True  # Default to enabled - if we can't reach config, run analysis anyway


def fetch_stock_metadata(ticker: str) -> dict:
    """Fetch stock metadata from main app database, refresh if needed."""
    try:
        # First try to get from database
        response = httpx.get(f"{MAIN_APP_URL}/api/market-data/{ticker}", timeout=5)
        if response.status_code == 200:
            data = response.json()
            if "error" not in data and data.get("current_price"):
                return {
                    "price": data.get("current_price"),
                    "market_cap": data.get("market_cap"),
                    "pe_ratio": data.get("pe_ratio"),
                    "ps_ratio": data.get("ps_ratio"),
                    "forward_pe": data.get("forward_pe"),
                    "peg_ratio": data.get("peg_ratio"),
                    "dividend_yield": data.get("dividend_yield"),
                    "fifty_two_week_high": data.get("fifty_two_week_high"),
                    "fifty_two_week_low": data.get("fifty_two_week_low"),
                    "avg_volume": data.get("avg_volume"),
                    "beta": data.get("beta"),
                }

        # If no data, try to refresh from Yahoo Finance
        refresh_response = httpx.post(f"{MAIN_APP_URL}/api/market-data/{ticker}/refresh", timeout=30)
        if refresh_response.status_code == 200:
            # Fetch again after refresh
            response = httpx.get(f"{MAIN_APP_URL}/api/market-data/{ticker}", timeout=5)
            if response.status_code == 200:
                data = response.json()
                return {
                    "price": data.get("current_price"),
                    "market_cap": data.get("market_cap"),
                    "pe_ratio": data.get("pe_ratio"),
                    "ps_ratio": data.get("ps_ratio"),
                    "forward_pe": data.get("forward_pe"),
                    "peg_ratio": data.get("peg_ratio"),
                    "dividend_yield": data.get("dividend_yield"),
                    "fifty_two_week_high": data.get("fifty_two_week_high"),
                    "fifty_two_week_low": data.get("fifty_two_week_low"),
                    "avg_volume": data.get("avg_volume"),
                    "beta": data.get("beta"),
                }
    except Exception as e:
        print(f"Error fetching metadata for {ticker}: {e}")
    return {}

app = FastAPI(title="AnalystAgent")

# CORS for main app to call this service
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files for CSS
from fastapi.staticfiles import StaticFiles
static_path = Path(__file__).parent / "static"
if static_path.exists():
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")


class AnalysisRequest(BaseModel):
    ticker: str


class AnalysisResponse(BaseModel):
    ticker: str
    analysis: str
    generated_at: str


def load_prompt_template() -> str:
    """Load the analysis prompt template from MD file."""
    prompt_path = Path(__file__).parent / "prompts" / "stock_analysis.md"
    if prompt_path.exists():
        return prompt_path.read_text()
    return "Analyze {ticker}"


@app.post("/analyze", response_model=AnalysisResponse)
async def analyze_stock(request: AnalysisRequest):
    """Legacy endpoint - redirects to /analyze/json for structured data."""
    import json
    import re

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="API key not configured")

    template = load_prompt_template()
    quarter_info = get_quarter_info()
    quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

    prompt = (template
        .replace("{ticker}", request.ticker.upper())
        .replace("{today}", quarter_info["today"])
        .replace("{current_quarter}", quarter_info["current_quarter"])
        .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
        .replace("{quarters_list}", quarters_list)
    )

    client = anthropic.Anthropic(api_key=api_key)

    # Use configured model WITHOUT web_search to avoid intermediate text output
    message = client.messages.create(
        model=token_tracker.model,
        max_tokens=token_tracker.max_tokens,
        messages=[{"role": "user", "content": prompt}]
    )

    # Record token usage
    token_tracker.record_usage(
        ticker=request.ticker.upper(),
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
        model=token_tracker.model
    )

    # Extract text from response
    analysis_text = ""
    for block in message.content:
        if hasattr(block, 'text'):
            analysis_text += block.text

    # Try to extract just the JSON part (skip any preamble text)
    try:
        json_match = re.search(r'```json\s*(.*?)\s*```', analysis_text, re.DOTALL)
        if json_match:
            analysis_text = json_match.group(1)
        else:
            json_start = analysis_text.find('{')
            json_end = analysis_text.rfind('}')
            if json_start != -1 and json_end != -1:
                analysis_text = analysis_text[json_start:json_end+1]
    except:
        pass  # Keep original text if extraction fails

    return AnalysisResponse(
        ticker=request.ticker,
        analysis=analysis_text,
        generated_at=datetime.now().isoformat()
    )


@app.get("/health")
async def health():
    return {"status": "healthy"}


# =============================================================================
# TOKEN CONTROL API ENDPOINTS
# =============================================================================

@app.get("/estimate/{ticker}")
async def estimate_analysis_cost(ticker: str):
    """Get cost estimate for analyzing a stock WITHOUT running the analysis."""
    ticker = ticker.upper()

    # Build the prompt to estimate tokens
    template = load_prompt_template()
    quarter_info = get_quarter_info()
    quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

    prompt = (template
        .replace("{ticker}", ticker)
        .replace("{today}", quarter_info["today"])
        .replace("{current_quarter}", quarter_info["current_quarter"])
        .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
        .replace("{quarters_list}", quarters_list)
    )

    # Get estimate
    estimate = token_tracker.estimate_cost(prompt)
    estimate["ticker"] = ticker

    # Create approval request
    approval_token = token_tracker.create_approval_request(ticker, estimate)
    estimate["approval_token"] = approval_token

    return estimate


@app.post("/approve/{approval_token}")
async def approve_analysis(approval_token: str):
    """Approve a pending analysis request."""
    approval = token_tracker.get_pending_approval(approval_token)
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found or expired")

    # Check cost limit
    if approval["estimate"]["would_exceed_limit"]:
        raise HTTPException(
            status_code=400,
            detail=f"Estimated cost ${approval['estimate']['estimated_total_cost']:.4f} exceeds limit ${token_tracker.max_cost_per_request:.2f}"
        )

    token_tracker.approve_request(approval_token)

    return {
        "approved": True,
        "ticker": approval["ticker"],
        "estimated_cost": approval["estimate"]["estimated_total_cost"]
    }


@app.get("/execute/{approval_token}")
async def execute_approved_analysis(approval_token: str):
    """Execute an approved analysis request. Returns HTML content."""
    from fastapi.responses import HTMLResponse
    import json
    import re

    approval = token_tracker.get_pending_approval(approval_token)
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found or expired")

    if not token_tracker.is_approved(approval_token):
        raise HTTPException(status_code=403, detail="Analysis not approved. Call /approve/{token} first")

    ticker = approval["ticker"]

    # Check if AI analysis is enabled
    ai_enabled = is_ai_enabled()
    stock_meta = fetch_stock_metadata(ticker)

    data = None
    analysis = None
    actual_usage = None

    if ai_enabled:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            return HTMLResponse("<div class='card'><h2>Error</h2><p>API key not configured</p></div>", status_code=500)

        template = load_prompt_template()
        quarter_info = get_quarter_info()
        quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

        prompt = (template
            .replace("{ticker}", ticker)
            .replace("{today}", quarter_info["today"])
            .replace("{current_quarter}", quarter_info["current_quarter"])
            .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
            .replace("{quarters_list}", quarters_list)
        )

        client = anthropic.Anthropic(api_key=api_key)
        try:
            # Use configured model and max_tokens
            message = client.messages.create(
                model=token_tracker.model,
                max_tokens=token_tracker.max_tokens,
                messages=[{"role": "user", "content": prompt}]
            )

            # Record actual token usage
            actual_usage = token_tracker.record_usage(
                ticker=ticker,
                input_tokens=message.usage.input_tokens,
                output_tokens=message.usage.output_tokens,
                model=token_tracker.model
            )

            # Extract text
            analysis = ""
            for block in message.content:
                if hasattr(block, 'text'):
                    analysis += block.text

        except anthropic.BadRequestError as e:
            return HTMLResponse(f"<div class='card'><h2>API Error</h2><p>{str(e)}</p></div>", status_code=400)
        except Exception as e:
            return HTMLResponse(f"<div class='card'><h2>Error</h2><p>{str(e)}</p></div>", status_code=500)

        # Parse JSON
        try:
            json_match = re.search(r'```json\s*(.*?)\s*```', analysis, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                json_start = analysis.find('{')
                json_end = analysis.rfind('}')
                if json_start != -1 and json_end != -1:
                    json_str = analysis[json_start:json_end+1]
                else:
                    json_str = analysis
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            print(f"JSON parse error for {ticker}: {e}")
            data = None

    # Build HTML
    html_content = build_analysis_html(data, stock_meta, ticker, ai_enabled, analysis)

    # Add usage info banner if we have actual usage data
    if actual_usage:
        usage_banner = f"""
        <div class="card" style="background: linear-gradient(135deg, #1a1f2e 0%, #161b22 100%); border-color: #7C5CFF;">
            <p style="color: #7C5CFF; margin: 0; text-align: center; font-size: 12px;">
                <strong>Token Usage:</strong> {actual_usage['input_tokens']:,} input + {actual_usage['output_tokens']:,} output = <strong>${actual_usage['cost']:.4f}</strong>
            </p>
        </div>
        """
        html_content = usage_banner + html_content

    # Wrap in full HTML page with styles
    full_html = wrap_in_full_page(html_content, ticker)

    return HTMLResponse(content=full_html)


@app.get("/token-usage")
async def get_token_usage():
    """Get token usage statistics for admin monitoring."""
    return token_tracker.get_stats()


@app.get("/config")
async def get_config():
    """Get current AI configuration."""
    return {
        "model": token_tracker.model,
        "max_cost_per_request": token_tracker.max_cost_per_request,
        "max_tokens": token_tracker.max_tokens,
        "available_models": list(PRICING.keys()),
        "pricing": PRICING
    }


@app.post("/config")
async def update_config(
    max_cost: float = None,
    max_tokens: int = None,
    model: str = None
):
    """Update AI configuration."""
    if model and model not in PRICING:
        raise HTTPException(status_code=400, detail=f"Invalid model. Available: {list(PRICING.keys())}")

    token_tracker.update_config(max_cost=max_cost, max_tokens=max_tokens, model=model)

    return {
        "success": True,
        "model": token_tracker.model,
        "max_cost_per_request": token_tracker.max_cost_per_request,
        "max_tokens": token_tracker.max_tokens
    }


@app.get("/analyze/{ticker}")
async def analyze_stock_get(ticker: str):
    """GET endpoint - returns loading page that fetches analysis asynchronously."""
    from fastapi.responses import HTMLResponse

    ticker = ticker.upper()
    quarter_info = get_quarter_info()

    # Return loading page immediately
    loading_page = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>{ticker} Analysis - Loading</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <link rel="stylesheet" href="/static/styles/analyst.css">
    </head>
    <body>
        <div class="header">
            <span class="ticker-badge">{ticker}</span>
            <span style="color: #8b949e;">AnalystAgent Report</span>
        </div>

        <div class="loading-container" id="loadingContainer">
            <div class="spinner"></div>
            <div class="status" id="status">Initializing analysis...</div>
            <div class="status-detail" id="statusDetail">Connecting to AI analyst service</div>

            <div class="progress-log" id="progressLog">
                <div class="log-entry" id="initialLog">
                    <div class="log-icon searching"><div class="log-spinner"></div></div>
                    <div class="log-text">Starting analysis for {ticker}...</div>
                </div>
            </div>
        </div>

        <div class="error-container" id="errorContainer">
            <h2>Analysis Failed</h2>
            <p id="errorMessage"></p>
        </div>

        <div id="resultContainer"></div>

        <script>
            const ticker = "{ticker}";
            let searchCount = 0;
            let quartersFound = 0;

            function addLogEntry(icon, text, isHighlight = false) {{
                const log = document.getElementById('progressLog');
                const entry = document.createElement('div');
                entry.className = 'log-entry';

                let iconHtml = '';
                if (icon === 'searching') {{
                    iconHtml = '<div class="log-spinner"></div>';
                }} else if (icon === 'found') {{
                    iconHtml = '✓';
                }} else if (icon === 'warning') {{
                    iconHtml = '⚠';
                }} else if (icon === 'processing') {{
                    iconHtml = '◆';
                }} else if (icon === 'complete') {{
                    iconHtml = '★';
                }}

                entry.innerHTML = `
                    <div class="log-icon ${{icon}}">${{iconHtml}}</div>
                    <div class="log-text ${{isHighlight ? 'highlight' : ''}}">${{text}}</div>
                `;
                log.appendChild(entry);
                log.scrollTop = log.scrollHeight;
            }}

            function updateLastLogEntry(icon, text) {{
                const log = document.getElementById('progressLog');
                const lastEntry = log.lastElementChild;
                if (lastEntry) {{
                    let iconHtml = '';
                    if (icon === 'found') iconHtml = '✓';
                    else if (icon === 'warning') iconHtml = '⚠';
                    else if (icon === 'complete') iconHtml = '★';

                    lastEntry.querySelector('.log-icon').className = `log-icon ${{icon}}`;
                    lastEntry.querySelector('.log-icon').innerHTML = iconHtml;
                    lastEntry.querySelector('.log-text').textContent = text;
                }}
            }}

            function updateStatus(status, detail) {{
                document.getElementById('status').textContent = status;
                document.getElementById('statusDetail').textContent = detail;
            }}

            async function fetchAnalysisWithProgress() {{
                // Remove initial log
                document.getElementById('initialLog').remove();

                // Phase 1: Fetch market data
                updateStatus('Fetching market data...', 'Getting current stock information');
                addLogEntry('searching', 'Fetching market data from database...');

                await new Promise(r => setTimeout(r, 500));
                updateLastLogEntry('found', 'Market data loaded');

                // Phase 2: Start SSE connection for AI analysis
                updateStatus('Analyzing with AI...', 'Searching for quarterly earnings data');
                addLogEntry('searching', 'Connecting to AI analyst...');

                const eventSource = new EventSource(window.location.origin + '/api/analyst/analyze/{ticker}/stream');

                // Notify parent window (for comparison modal tracking)
                function notifyParent(status, detail) {{
                    try {{
                        if (window.parent !== window) {{
                            window.parent.postMessage({{
                                action: 'analystStatus',
                                ticker: ticker,
                                status: status,
                                detail: detail || ''
                            }}, '*');
                        }}
                    }} catch(e) {{}}
                }}

                notifyParent('loading', 'Connecting to AI analyst...');

                eventSource.onmessage = function(event) {{
                    try {{
                        const data = JSON.parse(event.data);

                        if (data.type === 'connected') {{
                            updateLastLogEntry('found', 'Connected to AI analyst');
                            addLogEntry('processing', 'Starting fiscal year analysis...', true);
                            notifyParent('analyzing', 'Connected — analysis started');
                        }}
                        else if (data.type === 'search') {{
                            searchCount++;
                            updateStatus(`Searching... (${{searchCount}} queries)`, data.detail || 'Querying web for earnings data');
                            addLogEntry('searching', data.message);
                        }}
                        else if (data.type === 'found') {{
                            quartersFound++;
                            updateLastLogEntry('found', data.message);
                            updateStatus(`Found data (${{quartersFound}}/8 quarters)`, 'Extracting financial metrics');
                        }}
                        else if (data.type === 'processing') {{
                            addLogEntry('processing', data.message, true);
                            updateStatus('Processing...', data.detail || 'Analyzing extracted data');
                            notifyParent('analyzing', data.message);
                        }}
                        else if (data.type === 'complete') {{
                            updateLastLogEntry('complete', data.message || 'Analysis complete!');
                            updateStatus('Complete!', 'Loading results...');
                            notifyParent('complete', 'Analysis complete');
                        }}
                        else if (data.type === 'result') {{
                            eventSource.close();
                            document.getElementById('loadingContainer').style.display = 'none';
                            document.getElementById('resultContainer').innerHTML = data.html;
                            notifyParent('done', 'Results loaded');
                        }}
                        else if (data.type === 'error') {{
                            eventSource.close();
                            showError(data.message);
                            notifyParent('error', data.message);
                        }}
                    }} catch (e) {{
                        console.error('Parse error:', e);
                    }}
                }};

                eventSource.onerror = function(err) {{
                    console.error('SSE error:', err);
                    eventSource.close();
                    notifyParent('fallback', 'SSE failed, trying alternate method...');
                    // Fallback to regular fetch if SSE fails
                    fetchAnalysisFallback();
                }};
            }}

            async function fetchAnalysisFallback() {{
                updateStatus('Loading analysis...', 'Please wait while we analyze {ticker}');
                addLogEntry('searching', 'Fetching analysis (this may take a few minutes)...');

                try {{
                    const response = await fetch(window.location.origin + '/api/analyst/analyze/{ticker}/data', {{
                        credentials: 'include'
                    }});

                    if (response.ok) {{
                        const html = await response.text();
                        document.getElementById('loadingContainer').style.display = 'none';
                        document.getElementById('resultContainer').innerHTML = html;
                        notifyParent('done', 'Results loaded');
                    }} else {{
                        const error = await response.text();
                        showError(error || 'Analysis request failed');
                    }}
                }} catch (err) {{
                    showError('Network error: ' + err.message);
                }}
            }}

            function showError(message) {{
                document.getElementById('loadingContainer').style.display = 'none';
                document.getElementById('errorContainer').style.display = 'block';
                document.getElementById('errorMessage').textContent = message;
                notifyParent('error', message);
            }}

            // Start fetching immediately
            fetchAnalysisWithProgress();
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=loading_page)


@app.get("/analyze/{ticker}/stream")
async def analyze_stock_stream(ticker: str):
    """SSE endpoint that streams real-time progress updates during analysis."""
    from fastapi.responses import StreamingResponse
    import json
    import re
    import asyncio
    import concurrent.futures

    ticker = ticker.upper()

    async def event_generator():
        # Helper to format SSE messages
        def sse_message(data: dict) -> str:
            return f"data: {json.dumps(data)}\n\n"

        try:
            # Send connected message
            yield sse_message({"type": "connected", "message": "Connected to analyst"})
            await asyncio.sleep(0.1)

            # Check if AI is enabled
            ai_enabled = is_ai_enabled()
            if not ai_enabled:
                yield sse_message({"type": "error", "message": "AI analysis is disabled"})
                return

            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                yield sse_message({"type": "error", "message": "API key not configured"})
                return

            # Fetch stock metadata
            yield sse_message({"type": "processing", "message": "Fetching market data...", "detail": "Getting current stock prices"})
            await asyncio.sleep(0.1)
            stock_meta = fetch_stock_metadata(ticker)
            yield sse_message({"type": "found", "message": f"Market data loaded for {ticker}"})
            await asyncio.sleep(0.1)

            # Prepare prompt
            template = load_prompt_template()
            quarter_info = get_quarter_info()
            quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

            prompt = (template
                .replace("{ticker}", ticker)
                .replace("{today}", quarter_info["today"])
                .replace("{current_quarter}", quarter_info["current_quarter"])
                .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
                .replace("{quarters_list}", quarters_list)
            )

            yield sse_message({"type": "processing", "message": "Starting AI analysis...", "detail": "This may take 1-2 minutes"})
            await asyncio.sleep(0.1)

            # Define the blocking analysis function to run in a thread
            def run_analysis():
                client = anthropic.Anthropic(api_key=api_key)
                # Call API without web_search (web_search has compatibility issues)
                message = client.messages.create(
                    model="claude-sonnet-4-20250514",
                    max_tokens=16000,
                    messages=[{"role": "user", "content": prompt}]
                )

                # Extract text from response
                analysis_text = ""
                for block in message.content:
                    if hasattr(block, 'text'):
                        analysis_text += block.text
                return analysis_text

            # Run analysis in a thread pool while sending progress updates
            loop = asyncio.get_event_loop()
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            analysis_future = loop.run_in_executor(executor, run_analysis)

            # Send progress updates while waiting for analysis
            progress_messages = [
                ("processing", "Analyzing company financials...", "Reviewing quarterly data"),
                ("processing", f"Processing {quarter_info['quarters_to_analyze'][0]}...", "Extracting metrics"),
                ("processing", f"Processing {quarter_info['quarters_to_analyze'][1]}...", "Extracting metrics"),
                ("processing", f"Processing {quarter_info['quarters_to_analyze'][2]}...", "Extracting metrics"),
                ("processing", f"Processing {quarter_info['quarters_to_analyze'][3]}...", "Extracting metrics"),
                ("processing", "Calculating growth trends...", "QoQ and YoY analysis"),
                ("processing", "Generating assessment...", "Forming directional view"),
            ]

            msg_index = 0
            heartbeat_count = 0
            heartbeat_messages = [
                "AI model is generating analysis...",
                "Evaluating financial metrics...",
                "Reviewing earnings data...",
                "Assessing growth trajectory...",
                "Analyzing competitive position...",
                "Building investment thesis...",
                "Compiling final report...",
                "Still working on analysis...",
            ]
            while not analysis_future.done():
                if msg_index < len(progress_messages):
                    msg_type, msg_text, msg_detail = progress_messages[msg_index]
                    yield sse_message({"type": msg_type, "message": msg_text, "detail": msg_detail})
                    msg_index += 1
                else:
                    # Keep sending heartbeat messages so the UI doesn't appear frozen
                    hb_text = heartbeat_messages[heartbeat_count % len(heartbeat_messages)]
                    elapsed = (msg_index + heartbeat_count) * 6
                    yield sse_message({"type": "processing", "message": hb_text, "detail": f"Elapsed: {elapsed}s — this typically takes 1-2 minutes"})
                    heartbeat_count += 1
                await asyncio.sleep(6)  # Wait 6 seconds between messages

            # Get the result
            analysis = await analysis_future
            executor.shutdown(wait=False)

            yield sse_message({"type": "processing", "message": "Processing results...", "detail": "Formatting analysis report"})
            await asyncio.sleep(0.1)

            # Parse JSON from response
            data = None
            try:
                json_match = re.search(r'```json\s*(.*?)\s*```', analysis, re.DOTALL)
                if json_match:
                    json_str = json_match.group(1)
                else:
                    json_start = analysis.find('{')
                    json_end = analysis.rfind('}')
                    if json_start != -1 and json_end != -1:
                        json_str = analysis[json_start:json_end+1]
                    else:
                        json_str = analysis
                data = json.loads(json_str)
            except json.JSONDecodeError as e:
                print(f"JSON parse error in stream for {ticker}: {e}")
                data = None

            yield sse_message({"type": "complete", "message": "Analysis complete!"})
            await asyncio.sleep(0.1)

            # Build HTML result
            html_content = build_analysis_html(data, stock_meta, ticker, ai_enabled, analysis)

            yield sse_message({"type": "result", "html": html_content})

        except Exception as e:
            import traceback
            traceback.print_exc()
            yield sse_message({"type": "error", "message": f"Analysis failed: {str(e)}"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


def wrap_in_full_page(html_content: str, ticker: str) -> str:
    """Wrap HTML content in a full page with proper styles."""
    return f"""<!DOCTYPE html>
<html>
<head>
    <title>{ticker} Analysis</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <link rel="stylesheet" href="/static/styles/analyst.css">
</head>
<body>
    <div class="header">
        <span class="ticker-badge">{ticker}</span>
        <span style="color: #8b949e;">AnalystAgent Report</span>
    </div>
    {html_content}
</body>
</html>"""


def build_analysis_html(data, stock_meta, ticker, ai_enabled, analysis):
    """Build the HTML content for analysis results."""
    from datetime import datetime

    html_content = None
    try:
        if data or not ai_enabled:
            if data:
                company = data.get("company", {})
                documents = data.get("documents", [])
                metrics = data.get("extracted_metrics", [])
                growth = data.get("growth_calculations", {}).get("last_two_quarters", {})
                assessment = data.get("assessment", {})
                direction = assessment.get("direction_next_quarter", {})
            else:
                company = {"name": ticker.upper(), "ticker": ticker.upper(), "ir_website": "#"}
                documents = []
                metrics = []
                growth = {}
                assessment = {}
                direction = {}

            dir_label = direction.get("label", "N/A") if direction else "N/A"
            dir_color = "#7ee787" if dir_label == "Up" else "#f85149" if dir_label == "Down" else "#8b949e"
            confidence = direction.get("confidence", 0) if direction else 0

            def format_value(val, unit):
                if val is None:
                    return "Report is not published yet"
                try:
                    return f"${val:,} {unit}"
                except:
                    return f"${val} {unit}"

            def calc_qoq_growth(current, previous):
                if current is None or previous is None or previous == 0:
                    return None
                return ((current - previous) / abs(previous)) * 100

            def format_growth_badge(growth, label=""):
                if growth is None:
                    return ""
                color = "#7ee787" if growth >= 0 else "#f85149"
                sign = "+" if growth >= 0 else ""
                return f'<span style="color: {color}; font-size: 11px;">{label}{sign}{growth:.1f}%</span>'

            def format_with_growth(val, unit, qoq_growth, yoy_growth):
                if val is None:
                    return "Report is not published yet"
                try:
                    base = f"${val:,} {unit}"
                except:
                    base = f"${val} {unit}"
                growth_parts = []
                if qoq_growth is not None:
                    growth_parts.append(format_growth_badge(qoq_growth, "QoQ: "))
                if yoy_growth is not None:
                    growth_parts.append(format_growth_badge(yoy_growth, "YoY: "))
                if growth_parts:
                    return f'{base}<br>{"  ".join(growth_parts)}'
                return base

            metrics_html = ""
            for i, m in enumerate(metrics):
                q = m.get("quarter", "N/A")
                rev = m.get("revenue", {})
                ni = m.get("net_income_or_loss", {})
                fcf = m.get("free_cash_flow", {})
                capex = m.get("capex", {})
                prev_rev = metrics[i + 1].get("revenue", {}).get("value") if i + 1 < len(metrics) else None
                prev_ni = metrics[i + 1].get("net_income_or_loss", {}).get("value") if i + 1 < len(metrics) else None
                prev_fcf = metrics[i + 1].get("free_cash_flow", {}).get("value") if i + 1 < len(metrics) else None
                prev_capex = metrics[i + 1].get("capex", {}).get("value") if i + 1 < len(metrics) else None
                rev_qoq = calc_qoq_growth(rev.get("value"), prev_rev)
                ni_qoq = calc_qoq_growth(ni.get("value"), prev_ni)
                fcf_qoq = calc_qoq_growth(fcf.get("value"), prev_fcf)
                capex_qoq = calc_qoq_growth(capex.get("value"), prev_capex)
                rev_yoy = rev.get("yoy_growth_pct")
                ni_yoy = ni.get("yoy_growth_pct")
                fcf_yoy = fcf.get("yoy_growth_pct")
                metrics_html += f"""
                <tr>
                    <td>{q}</td>
                    <td>{format_with_growth(rev.get('value'), rev.get('unit', ''), rev_qoq, rev_yoy)}</td>
                    <td>{format_with_growth(ni.get('value'), ni.get('unit', ''), ni_qoq, ni_yoy)}</td>
                    <td>{format_with_growth(fcf.get('value'), fcf.get('unit', ''), fcf_qoq, fcf_yoy)}</td>
                    <td>{format_with_growth(capex.get('value'), capex.get('unit', ''), capex_qoq, None)}</td>
                </tr>
                """

            # Build balance sheet HTML
            balance_sheet_html = ""
            has_balance_sheet_data = False
            for m in metrics:
                bs = m.get("balance_sheet", {})
                if bs and (bs.get("total_assets", {}).get("value") or bs.get("total_liabilities", {}).get("value")):
                    has_balance_sheet_data = True
                    break

            def format_bs_value(data):
                val = data.get("value") if data else None
                if val is None:
                    return "N/A"
                unit = data.get("unit", "millions")
                if unit == "billions":
                    return f"${val:.1f}B"
                else:
                    return f"${val:.0f}M"

            if has_balance_sheet_data:
                for m in metrics:
                    q = m.get("quarter", "N/A")
                    bs = m.get("balance_sheet", {})
                    total_assets = bs.get("total_assets", {})
                    total_liab = bs.get("total_liabilities", {})
                    equity = bs.get("shareholders_equity", {})
                    as_of = bs.get("as_of_date", "")

                    assets_str = format_bs_value(total_assets)
                    liab_str = format_bs_value(total_liab)
                    equity_str = format_bs_value(equity)

                    balance_sheet_html += f"""
                    <tr>
                        <td>{q}</td>
                        <td>{assets_str}</td>
                        <td>{liab_str}</td>
                        <td>{equity_str}</td>
                        <td style="font-size: 0.85em; color: #8b949e;">{as_of}</td>
                    </tr>
                    """

            # Build balance sheet card HTML
            balance_sheet_card = ""
            if has_balance_sheet_data:
                balance_sheet_card = f"""
        <div class="card">
            <h2>Balance Sheet</h2>
            <div class="table-wrapper">
                <table>
                    <thead><tr><th>Quarter</th><th>Total Assets</th><th>Total Liabilities</th><th>Equity</th><th>As Of</th></tr></thead>
                    <tbody>{balance_sheet_html}</tbody>
                </table>
            </div>
        </div>
        """

            rationale_html = "".join([f"<li>{r}</li>" for r in assessment.get("rationale", [])])
            risks_html = "".join([f"<li>{r}</li>" for r in assessment.get("key_risks", [])])
            limitations_html = "".join([f"<li>{r}</li>" for r in assessment.get("limitations", [])])
            docs_html = "".join([f"<li><a href='{d.get('url', '#')}' target='_blank'>{d.get('quarter', '')} - {d.get('doc_type', '')}</a></li>" for d in documents])

            current_q = company.get('current_quarter', '')
            recent_completed_q = company.get('most_recent_completed_quarter', '')
            next_earnings = company.get('next_earnings_date', '')

            quarter_info_html = ""
            if current_q or recent_completed_q:
                quarter_info_html = f"""
                <p><strong>Current Quarter:</strong> {current_q} (in progress)</p>
                <p><strong>Latest Completed Quarter:</strong> {recent_completed_q}</p>
                """
            next_earnings_html = f"<p><strong>Next Earnings:</strong> {next_earnings}</p>" if next_earnings else ""

            def format_number(val, prefix="", suffix=""):
                if val is None:
                    return "N/A"
                if isinstance(val, float):
                    if val >= 1_000_000_000_000:
                        return f"{prefix}{val/1_000_000_000_000:.2f}T{suffix}"
                    elif val >= 1_000_000_000:
                        return f"{prefix}{val/1_000_000_000:.2f}B{suffix}"
                    elif val >= 1_000_000:
                        return f"{prefix}{val/1_000_000:.2f}M{suffix}"
                    else:
                        return f"{prefix}{val:,.2f}{suffix}"
                return f"{prefix}{val}{suffix}"

            stock_price = format_number(stock_meta.get('price'), prefix="$")
            market_cap = format_number(stock_meta.get('market_cap'), prefix="$")
            pe_ratio = format_number(stock_meta.get('pe_ratio'))
            ps_ratio = format_number(stock_meta.get('ps_ratio'))
            forward_pe = format_number(stock_meta.get('forward_pe'))
            dividend_yield = format_number(stock_meta.get('dividend_yield'), suffix="%")
            week_high = format_number(stock_meta.get('fifty_two_week_high'), prefix="$")
            week_low = format_number(stock_meta.get('fifty_two_week_low'), prefix="$")

            ai_banner = ""
            if not ai_enabled:
                ai_banner = """
        <div class="card" style="background: #2d1f1f; border-color: #f85149;">
            <p style="color: #f85149; margin: 0; text-align: center;">
                <strong>AI Analysis Disabled</strong> - Enable AI analysis in settings for real data.
            </p>
        </div>
        """

            html_content = f"""
        {ai_banner}
        <div class="card">
            <h2>Company</h2>
            <p><strong>{company.get('name', ticker.upper())}</strong> ({company.get('ticker', ticker.upper())})</p>
            <p><a href="{company.get('ir_website', '#')}" target="_blank">Investor Relations</a></p>
            {quarter_info_html}
            {next_earnings_html}
        </div>
        <div class="card">
            <h2>Market Data</h2>
            <div class="market-grid">
                <div class="market-item"><span class="market-label">Stock Price</span><span class="market-value">{stock_price}</span></div>
                <div class="market-item"><span class="market-label">Market Cap</span><span class="market-value">{market_cap}</span></div>
                <div class="market-item"><span class="market-label">P/E Ratio</span><span class="market-value">{pe_ratio}</span></div>
                <div class="market-item"><span class="market-label">P/S Ratio</span><span class="market-value">{ps_ratio}</span></div>
                <div class="market-item"><span class="market-label">Forward P/E</span><span class="market-value">{forward_pe}</span></div>
                <div class="market-item"><span class="market-label">Dividend Yield</span><span class="market-value">{dividend_yield}</span></div>
                <div class="market-item"><span class="market-label">52W High</span><span class="market-value">{week_high}</span></div>
                <div class="market-item"><span class="market-label">52W Low</span><span class="market-value">{week_low}</span></div>
            </div>
        </div>
        <div class="card direction-card">
            <h2>Direction Assessment</h2>
            <div class="direction-badge" style="background: {dir_color}20; border: 2px solid {dir_color}; color: {dir_color};">{dir_label}</div>
            <p class="confidence">Confidence: {confidence}%</p>
        </div>
        <div class="card">
            <h2>Quarterly Metrics</h2>
            <div class="table-wrapper">
                <table>
                    <thead><tr><th>Quarter</th><th>Revenue</th><th>Net Income</th><th>Free Cash Flow</th><th>CapEx</th></tr></thead>
                    <tbody>{metrics_html}</tbody>
                </table>
            </div>
        </div>
        {balance_sheet_card}
        <div class="card">
            <h2>Growth (Last 2 Quarters)</h2>
            <div class="growth-grid">
                <div class="growth-item"><span class="growth-label">Revenue QoQ</span><span class="growth-value">{growth.get('revenue_qoq_growth_pct_latest', 'N/A')}%</span></div>
                <div class="growth-item"><span class="growth-label">Revenue YoY</span><span class="growth-value">{growth.get('revenue_yoy_growth_pct_latest', 'N/A')}%</span></div>
                <div class="growth-item"><span class="growth-label">FCF QoQ</span><span class="growth-value">{growth.get('free_cash_flow_qoq_growth_pct_latest', 'N/A')}%</span></div>
            </div>
        </div>
        <div class="card"><h2>Rationale</h2><ul>{rationale_html}</ul></div>
        <div class="card"><h2>Key Risks</h2><ul class="risks">{risks_html}</ul></div>
        <div class="card"><h2>Limitations</h2><ul class="limitations">{limitations_html}</ul></div>
        <div class="card"><h2>Source Documents</h2><ul class="docs">{docs_html}</ul></div>
        """
    except Exception as e:
        print(f"Error building HTML for {ticker}: {e}")
        import traceback
        traceback.print_exc()
        html_content = None

    if html_content is None:
        html_content = f"<div class='card'><pre>{analysis}</pre></div>"

    html_content += f"""
        <div class="timestamp">Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Not investment advice</div>
    """
    return html_content


@app.post("/analyze/json")
async def analyze_stock_json(request: AnalysisRequest):
    """Returns structured JSON analysis data for iOS app."""
    import json
    import re

    ticker = request.ticker.upper()

    # Check if AI analysis is enabled
    ai_enabled = is_ai_enabled()
    if not ai_enabled:
        return {
            "ticker": ticker,
            "analysis": None,
            "error": "AI analysis is disabled",
            "generated_at": datetime.now().isoformat()
        }

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return {
            "ticker": ticker,
            "analysis": None,
            "error": "API key not configured",
            "generated_at": datetime.now().isoformat()
        }

    # Fetch stock metadata
    stock_meta = fetch_stock_metadata(ticker)

    # Build prompt
    template = load_prompt_template()
    quarter_info = get_quarter_info()
    quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

    prompt = (template
        .replace("{ticker}", ticker)
        .replace("{today}", quarter_info["today"])
        .replace("{current_quarter}", quarter_info["current_quarter"])
        .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
        .replace("{quarters_list}", quarters_list)
    )

    client = anthropic.Anthropic(api_key=api_key)
    try:
        # Use configured model and max_tokens (no web_search for reliability)
        message = client.messages.create(
            model=token_tracker.model,
            max_tokens=token_tracker.max_tokens,
            messages=[{"role": "user", "content": prompt}]
        )

        # Record actual token usage
        token_tracker.record_usage(
            ticker=ticker,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            model=token_tracker.model
        )

        # Extract text from response
        analysis_text = ""
        for block in message.content:
            if hasattr(block, 'text'):
                analysis_text += block.text

    except anthropic.BadRequestError as e:
        return {
            "ticker": ticker,
            "analysis": None,
            "error": f"API Error: {str(e)}",
            "generated_at": datetime.now().isoformat()
        }
    except Exception as e:
        return {
            "ticker": ticker,
            "analysis": None,
            "error": f"Analysis failed: {str(e)}",
            "generated_at": datetime.now().isoformat()
        }

    # Parse JSON from AI response
    data = None
    try:
        json_match = re.search(r'```json\s*(.*?)\s*```', analysis_text, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
        else:
            json_start = analysis_text.find('{')
            json_end = analysis_text.rfind('}')
            if json_start != -1 and json_end != -1:
                json_str = analysis_text[json_start:json_end+1]
            else:
                json_str = analysis_text
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        print(f"JSON parse error for {ticker}: {e}")
        return {
            "ticker": ticker,
            "analysis": None,
            "error": "Failed to parse analysis response",
            "generated_at": datetime.now().isoformat()
        }

    # Add market_data from stock_meta
    if data:
        data["market_data"] = {
            "price": stock_meta.get("price"),
            "market_cap": stock_meta.get("market_cap"),
            "pe_ratio": stock_meta.get("pe_ratio"),
            "ps_ratio": stock_meta.get("ps_ratio"),
            "forward_pe": stock_meta.get("forward_pe"),
            "dividend_yield": stock_meta.get("dividend_yield"),
            "fifty_two_week_high": stock_meta.get("fifty_two_week_high"),
            "fifty_two_week_low": stock_meta.get("fifty_two_week_low")
        }

    return {
        "ticker": ticker,
        "analysis": data,
        "generated_at": datetime.now().isoformat()
    }


# =============================================================================
# POLLING-BASED ASYNC ANALYSIS (Solves iOS connection timeout issues)
# =============================================================================

def run_analysis_job(job_id: str):
    """Run analysis in background thread."""
    import json
    import re

    job = analysis_jobs.get(job_id)
    if not job:
        return

    job.status = "running"
    ticker = job.ticker

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            job.status = "failed"
            job.error = "API key not configured"
            return

        # Check if AI is enabled
        ai_enabled = is_ai_enabled()
        if not ai_enabled:
            job.status = "failed"
            job.error = "AI analysis is disabled"
            return

        # Fetch stock metadata
        stock_meta = fetch_stock_metadata(ticker)

        # Build prompt
        template = load_prompt_template()
        quarter_info = get_quarter_info()
        quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

        prompt = (template
            .replace("{ticker}", ticker)
            .replace("{today}", quarter_info["today"])
            .replace("{current_quarter}", quarter_info["current_quarter"])
            .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
            .replace("{quarters_list}", quarters_list)
        )

        client = anthropic.Anthropic(api_key=api_key)
        message = client.messages.create(
            model=token_tracker.model,
            max_tokens=token_tracker.max_tokens,
            messages=[{"role": "user", "content": prompt}]
        )

        # Record token usage
        token_tracker.record_usage(
            ticker=ticker,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            model=token_tracker.model
        )

        # Extract text
        analysis_text = ""
        for block in message.content:
            if hasattr(block, 'text'):
                analysis_text += block.text

        # Parse JSON
        data = None
        try:
            json_match = re.search(r'```json\s*(.*?)\s*```', analysis_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                json_start = analysis_text.find('{')
                json_end = analysis_text.rfind('}')
                if json_start != -1 and json_end != -1:
                    json_str = analysis_text[json_start:json_end+1]
                else:
                    json_str = analysis_text
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            job.status = "failed"
            job.error = f"Failed to parse analysis response"
            return

        # Add market data
        if data:
            data["market_data"] = {
                "price": stock_meta.get("price"),
                "market_cap": stock_meta.get("market_cap"),
                "pe_ratio": stock_meta.get("pe_ratio"),
                "ps_ratio": stock_meta.get("ps_ratio"),
                "forward_pe": stock_meta.get("forward_pe"),
                "dividend_yield": stock_meta.get("dividend_yield"),
                "fifty_two_week_high": stock_meta.get("fifty_two_week_high"),
                "fifty_two_week_low": stock_meta.get("fifty_two_week_low")
            }

        job.result = {
            "ticker": ticker,
            "analysis": data,
            "generated_at": datetime.now().isoformat()
        }
        job.status = "completed"
        job.completed_at = datetime.now()

        # Save to cache
        analysis_cache[ticker] = CachedAnalysis(ticker, job.result)
        print(f"[Cache] Saved analysis for {ticker}")

    except Exception as e:
        job.status = "failed"
        job.error = str(e)


def cleanup_old_jobs():
    """Remove jobs older than 10 minutes."""
    cutoff = datetime.now().timestamp() - 600
    expired = [jid for jid, job in analysis_jobs.items()
               if job.created_at.timestamp() < cutoff]
    for jid in expired:
        del analysis_jobs[jid]


@app.get("/cache/{ticker}")
async def get_cached_analysis(ticker: str):
    """Get cached analysis for a ticker if available."""
    ticker = ticker.upper()
    cached = analysis_cache.get(ticker)

    if cached:
        return {
            "cached": True,
            "ticker": ticker,
            "result": cached.result,
            "cached_at": cached.cached_at.isoformat(),
            "age_minutes": int((datetime.now() - cached.cached_at).total_seconds() / 60)
        }
    else:
        return {
            "cached": False,
            "ticker": ticker,
            "message": "No cached analysis available"
        }


@app.get("/cache")
async def list_cached_analyses():
    """List all cached analyses."""
    return {
        "count": len(analysis_cache),
        "tickers": list(analysis_cache.keys()),
        "analyses": [
            {
                "ticker": c.ticker,
                "cached_at": c.cached_at.isoformat(),
                "age_minutes": int((datetime.now() - c.cached_at).total_seconds() / 60)
            }
            for c in analysis_cache.values()
        ]
    }


class SubmitRequest(BaseModel):
    ticker: str
    force_refresh: bool = False


@app.post("/jobs/submit")
async def submit_analysis(request: SubmitRequest):
    """Submit analysis job. Returns cached result if available, unless force_refresh=true."""
    cleanup_old_jobs()

    ticker = request.ticker.upper()

    # Check cache first (unless force_refresh)
    if not request.force_refresh:
        cached = analysis_cache.get(ticker)
        if cached:
            age_minutes = int((datetime.now() - cached.cached_at).total_seconds() / 60)
            return {
                "job_id": None,
                "ticker": ticker,
                "status": "cached",
                "result": cached.result,
                "cached_at": cached.cached_at.isoformat(),
                "age_minutes": age_minutes,
                "message": f"Returning cached analysis from {age_minutes} minutes ago. Use force_refresh=true for new analysis."
            }

    # Check if there's already a running job for this ticker
    for job in analysis_jobs.values():
        if job.ticker == ticker and job.status in ["pending", "running"]:
            return {
                "job_id": job.id,
                "ticker": ticker,
                "status": job.status,
                "message": "Analysis already in progress"
            }

    # Create new job
    job = AnalysisJob(ticker)
    analysis_jobs[job.id] = job

    # Start analysis in background
    job_executor.submit(run_analysis_job, job.id)

    return {
        "job_id": job.id,
        "ticker": ticker,
        "status": "pending",
        "message": "Analysis started. Poll /jobs/{job_id} for results."
    }


@app.get("/jobs/{job_id}")
async def get_analysis_job(job_id: str):
    """Get status and results of an analysis job."""
    job = analysis_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found or expired")

    response = {
        "job_id": job.id,
        "ticker": job.ticker,
        "status": job.status,
        "created_at": job.created_at.isoformat()
    }

    if job.status == "completed":
        response["result"] = job.result
        response["completed_at"] = job.completed_at.isoformat() if job.completed_at else None
    elif job.status == "failed":
        response["error"] = job.error

    return response


@app.get("/analyze/{ticker}/data")
async def analyze_stock_data(ticker: str):
    """Returns the actual analysis HTML content."""
    from fastapi.responses import HTMLResponse
    import json
    import re

    ticker = ticker.upper()

    # Check if AI analysis is enabled
    ai_enabled = is_ai_enabled()

    # Fetch stock metadata (works even when AI is disabled)
    stock_meta = fetch_stock_metadata(ticker)

    data = None
    analysis = None

    if ai_enabled:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            return HTMLResponse("<div class='card'><h2>Error</h2><p>API key not configured</p></div>", status_code=500)

        template = load_prompt_template()
        quarter_info = get_quarter_info()
        quarters_list = "\n".join([f"- {q}" for q in quarter_info["quarters_to_analyze"]])

        prompt = (template
            .replace("{ticker}", ticker)
            .replace("{today}", quarter_info["today"])
            .replace("{current_quarter}", quarter_info["current_quarter"])
            .replace("{most_recent_completed_quarter}", quarter_info["most_recent_completed_quarter"])
            .replace("{quarters_list}", quarters_list)
        )

        client = anthropic.Anthropic(api_key=api_key)
        try:
            # Use web_search tool - make a single call and wait for completion
            # The streaming will handle long-running operations
            with client.messages.stream(
                model="claude-sonnet-4-20250514",
                max_tokens=16000,
                tools=[
                    {
                        "type": "web_search_20250305",
                        "name": "web_search",
                        "max_uses": 20
                    }
                ],
                messages=[{"role": "user", "content": prompt}]
            ) as stream:
                # Collect text as it streams
                collected_text = []
                for text in stream.text_stream:
                    collected_text.append(text)

                # Also get the final message in case text_stream missed something
                message = stream.get_final_message()

            # First try collected text from stream
            analysis = "".join(collected_text)

            # If no text from stream, try extracting from final message
            if not analysis:
                for block in message.content:
                    if hasattr(block, 'text') and block.text:
                        analysis += block.text

            # If still no analysis and stop_reason is pause_turn, the model didn't finish
            # This happens when web_search is processing but model hasn't generated output yet
            if not analysis and message.stop_reason == "pause_turn":
                # Fall back to non-web-search call
                fallback_msg = client.messages.create(
                    model="claude-sonnet-4-20250514",
                    max_tokens=16000,
                    messages=[{"role": "user", "content": prompt}]
                )
                for block in fallback_msg.content:
                    if hasattr(block, 'text'):
                        analysis += block.text
        except anthropic.BadRequestError as e:
            return HTMLResponse(f"<div class='card'><h2>API Error</h2><p>{str(e)}</p><p>Please check your Anthropic API credits.</p></div>", status_code=400)
        except Exception as e:
            return HTMLResponse(f"<div class='card'><h2>Error</h2><p>{str(e)}</p></div>", status_code=500)

        # Try to parse JSON from response
        try:
            # Extract JSON from response (may be wrapped in markdown code block)
            json_match = re.search(r'```json\s*(.*?)\s*```', analysis, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                # Try to find JSON object directly in the response
                json_start = analysis.find('{')
                json_end = analysis.rfind('}')
                if json_start != -1 and json_end != -1:
                    json_str = analysis[json_start:json_end+1]
                else:
                    json_str = analysis
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            # If not valid JSON, show raw response
            print(f"JSON parse error for {ticker}: {e}")
            data = None
        except Exception as e:
            print(f"Unexpected error parsing response for {ticker}: {e}")
            data = None

    # Build HTML content using the helper function
    html_content = build_analysis_html(data, stock_meta, ticker, ai_enabled, analysis)

    return HTMLResponse(content=html_content)


@app.get("/compare/{ticker1}/{ticker2}")
async def compare_stocks(ticker1: str, ticker2: str):
    """Compare two stocks side by side. Mobile view uses tabs to switch between stocks."""
    from fastapi.responses import HTMLResponse

    ticker1 = ticker1.upper()
    ticker2 = ticker2.upper()

    # Fetch market data for both stocks
    stock1_meta = fetch_stock_metadata(ticker1)
    stock2_meta = fetch_stock_metadata(ticker2)

    def format_number(val, prefix="", suffix=""):
        if val is None:
            return "N/A"
        if isinstance(val, float):
            if val >= 1_000_000_000_000:
                return f"{prefix}{val/1_000_000_000_000:.2f}T{suffix}"
            elif val >= 1_000_000_000:
                return f"{prefix}{val/1_000_000_000:.2f}B{suffix}"
            elif val >= 1_000_000:
                return f"{prefix}{val/1_000_000:.2f}M{suffix}"
            else:
                return f"{prefix}{val:,.2f}{suffix}"
        return f"{prefix}{val}{suffix}"

    def compare_values(val1, val2, higher_is_better=True):
        """Returns (winner1, winner2) booleans"""
        if val1 is None or val2 is None:
            return False, False
        if higher_is_better:
            return val1 > val2, val2 > val1
        else:
            return val1 < val2, val2 < val1

    # Extract metrics for comparison
    metrics = [
        ("Stock Price", "price", "$", "", True),
        ("Market Cap", "market_cap", "$", "", True),
        ("P/E Ratio", "pe_ratio", "", "", False),  # Lower is better
        ("P/S Ratio", "ps_ratio", "", "", False),  # Lower is better
        ("Forward P/E", "forward_pe", "", "", False),  # Lower is better
        ("Dividend Yield", "dividend_yield", "", "%", True),
        ("52W High", "fifty_two_week_high", "$", "", True),
        ("52W Low", "fifty_two_week_low", "$", "", False),
    ]

    comparison_rows = ""
    for label, key, prefix, suffix, higher_is_better in metrics:
        val1 = stock1_meta.get(key)
        val2 = stock2_meta.get(key)
        w1, w2 = compare_values(val1, val2, higher_is_better)
        winner1_class = "winner" if w1 else ""
        winner2_class = "winner" if w2 else ""

        comparison_rows += f"""
        <div class="compare-metric-row">
            <div class="compare-metric {winner1_class}">
                <span class="label">{label}</span>
                <span class="value">{format_number(val1, prefix, suffix)}</span>
            </div>
            <div class="compare-metric {winner2_class}">
                <span class="label">{label}</span>
                <span class="value">{format_number(val2, prefix, suffix)}</span>
            </div>
        </div>
        """

    html_content = f"""<!DOCTYPE html>
<html>
<head>
    <title>{ticker1} vs {ticker2} - Comparison</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <link rel="stylesheet" href="/static/styles/analyst.css">
</head>
<body>
    <!-- Mobile Tab Bar -->
    <div class="mobile-tabs" id="mobileTabs">
        <button class="active" onclick="showColumn(0)">{ticker1}</button>
        <button onclick="showColumn(1)">{ticker2}</button>
    </div>

    <!-- Desktop Header -->
    <div class="compare-header">
        <span class="ticker-badge">{ticker1}</span>
        <span style="color: #8b949e; font-size: 24px;">vs</span>
        <span class="ticker-badge">{ticker2}</span>
    </div>

    <div class="card">
        <h2>Market Data Comparison</h2>
        {comparison_rows}
    </div>

    <div class="card" style="text-align: center;">
        <p style="color: #8b949e;">
            For detailed analysis, view individual reports:
        </p>
        <p>
            <a href="/api/analyst/analyze/{ticker1}" style="margin-right: 20px;">{ticker1} Full Report</a>
            <a href="/api/analyst/analyze/{ticker2}">{ticker2} Full Report</a>
        </p>
    </div>

    <div class="timestamp">
        Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Not investment advice
    </div>

    <script>
        function showColumn(index) {{
            const tabs = document.querySelectorAll('.mobile-tabs button');
            tabs.forEach((tab, i) => {{
                tab.classList.toggle('active', i === index);
            }});

            const metrics = document.querySelectorAll('.compare-metric-row');
            metrics.forEach(row => {{
                const items = row.querySelectorAll('.compare-metric');
                items.forEach((item, i) => {{
                    if (window.innerWidth <= 768) {{
                        item.style.display = i === index ? 'block' : 'none';
                    }} else {{
                        item.style.display = 'block';
                    }}
                }});
            }});
        }}

        // Handle window resize
        window.addEventListener('resize', () => {{
            if (window.innerWidth > 768) {{
                document.querySelectorAll('.compare-metric').forEach(item => {{
                    item.style.display = 'block';
                }});
            }} else {{
                const activeTab = document.querySelector('.mobile-tabs button.active');
                const index = Array.from(document.querySelectorAll('.mobile-tabs button')).indexOf(activeTab);
                showColumn(index);
            }}
        }});

        // Initialize mobile view
        if (window.innerWidth <= 768) {{
            showColumn(0);
        }}
    </script>
</body>
</html>"""

    return HTMLResponse(content=html_content)
