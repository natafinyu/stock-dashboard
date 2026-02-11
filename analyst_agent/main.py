from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import anthropic
import os
from datetime import datetime
from pathlib import Path
import httpx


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
    return False  # Default to disabled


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
    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}]
    )

    analysis = message.content[0].text

    return AnalysisResponse(
        ticker=request.ticker,
        analysis=analysis,
        generated_at=datetime.now().isoformat()
    )


@app.get("/health")
async def health():
    return {"status": "healthy"}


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
        <style>
            * {{ box-sizing: border-box; }}
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                max-width: 900px;
                margin: 0 auto;
                padding: 40px 20px;
                background: #0d1117;
                color: #e6edf3;
                line-height: 1.6;
            }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 30px;
                padding-bottom: 20px;
                border-bottom: 1px solid #30363d;
            }}
            .ticker-badge {{
                background: #7C5CFF;
                color: white;
                padding: 12px 24px;
                border-radius: 25px;
                font-size: 28px;
                font-weight: bold;
            }}
            .loading-container {{
                background: #161b22;
                border: 1px solid #30363d;
                border-radius: 12px;
                padding: 60px 40px;
                text-align: center;
                margin-top: 40px;
            }}
            .spinner {{
                width: 60px;
                height: 60px;
                border: 4px solid #30363d;
                border-top-color: #7C5CFF;
                border-radius: 50%;
                animation: spin 1s linear infinite;
                margin: 0 auto 30px;
            }}
            @keyframes spin {{
                to {{ transform: rotate(360deg); }}
            }}
            .status {{
                font-size: 18px;
                color: #58a6ff;
                margin-bottom: 15px;
                min-height: 27px;
            }}
            .status-detail {{
                font-size: 14px;
                color: #8b949e;
                min-height: 21px;
            }}
            .progress-steps {{
                margin-top: 40px;
                text-align: left;
                max-width: 400px;
                margin-left: auto;
                margin-right: auto;
            }}
            .step {{
                display: flex;
                align-items: center;
                padding: 12px 0;
                border-bottom: 1px solid #21262d;
                opacity: 0.4;
                transition: opacity 0.3s;
            }}
            .step.active {{
                opacity: 1;
            }}
            .step.done {{
                opacity: 0.7;
            }}
            .step-icon {{
                width: 24px;
                height: 24px;
                border-radius: 50%;
                background: #21262d;
                margin-right: 12px;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 12px;
            }}
            .step.active .step-icon {{
                background: #7C5CFF;
                animation: pulse 1.5s infinite;
            }}
            .step.done .step-icon {{
                background: #238636;
            }}
            @keyframes pulse {{
                0%, 100% {{ transform: scale(1); }}
                50% {{ transform: scale(1.1); }}
            }}
            .step-text {{
                flex: 1;
            }}
            .error-container {{
                background: #2d1f1f;
                border: 1px solid #f85149;
                border-radius: 12px;
                padding: 40px;
                text-align: center;
                display: none;
            }}
            /* Result content styles */
            .card {{
                background: #161b22;
                border: 1px solid #30363d;
                border-radius: 12px;
                padding: 24px;
                margin-bottom: 20px;
            }}
            .card h2 {{
                color: #58a6ff;
                margin: 0 0 16px 0;
                font-size: 18px;
                border-bottom: 1px solid #30363d;
                padding-bottom: 10px;
            }}
            .direction-card {{
                text-align: center;
            }}
            .direction-badge {{
                display: inline-block;
                padding: 20px 50px;
                border-radius: 12px;
                font-size: 32px;
                font-weight: bold;
                margin: 10px 0;
            }}
            .confidence {{
                color: #8b949e;
                font-size: 14px;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
            }}
            th, td {{
                padding: 12px;
                text-align: left;
                border-bottom: 1px solid #30363d;
            }}
            th {{
                color: #8b949e;
                font-weight: 500;
                font-size: 12px;
                text-transform: uppercase;
            }}
            td {{
                font-family: monospace;
            }}
            .growth-grid {{
                display: grid;
                grid-template-columns: repeat(3, 1fr);
                gap: 16px;
            }}
            .growth-item {{
                background: #0d1117;
                padding: 16px;
                border-radius: 8px;
                text-align: center;
            }}
            .growth-label {{
                display: block;
                color: #8b949e;
                font-size: 12px;
                margin-bottom: 8px;
            }}
            .growth-value {{
                font-size: 24px;
                font-weight: bold;
                color: #7ee787;
            }}
            .market-grid {{
                display: grid;
                grid-template-columns: repeat(4, 1fr);
                gap: 16px;
            }}
            .market-item {{
                background: #0d1117;
                padding: 16px;
                border-radius: 8px;
                text-align: center;
            }}
            .market-label {{
                display: block;
                color: #8b949e;
                font-size: 12px;
                margin-bottom: 8px;
            }}
            .market-value {{
                font-size: 20px;
                font-weight: bold;
                color: #58a6ff;
            }}
            ul {{
                margin: 0;
                padding-left: 20px;
            }}
            li {{
                margin: 8px 0;
            }}
            ul.risks li {{
                color: #f85149;
            }}
            ul.limitations li {{
                color: #8b949e;
            }}
            ul.docs li {{
                color: #58a6ff;
            }}
            a {{
                color: #58a6ff;
                text-decoration: none;
            }}
            a:hover {{
                text-decoration: underline;
            }}
            .timestamp {{
                color: #8b949e;
                font-size: 12px;
                text-align: center;
                margin-top: 30px;
                padding-top: 20px;
                border-top: 1px solid #30363d;
            }}
            pre {{
                background: #0d1117;
                padding: 16px;
                border-radius: 8px;
                overflow-x: auto;
                font-size: 12px;
            }}
            .error-container h2 {{
                color: #f85149;
                margin-bottom: 15px;
            }}
            .error-container p {{
                color: #f0883e;
            }}
        </style>
    </head>
    <body>
        <div class="header">
            <span class="ticker-badge">{ticker}</span>
            <span style="color: #8b949e;">AnalystAgent Report</span>
        </div>

        <div class="loading-container" id="loadingContainer">
            <div class="spinner"></div>
            <div class="status" id="status">Initializing analysis...</div>
            <div class="status-detail" id="statusDetail">Preparing to analyze {ticker}</div>

            <div class="progress-steps">
                <div class="step" id="step1">
                    <div class="step-icon">1</div>
                    <div class="step-text">Fetching market data from database</div>
                </div>
                <div class="step" id="step2">
                    <div class="step-icon">2</div>
                    <div class="step-text">Locating {ticker} Investor Relations website</div>
                </div>
                <div class="step" id="step3">
                    <div class="step-icon">3</div>
                    <div class="step-text">Searching for quarterly earnings press releases</div>
                </div>
                <div class="step" id="step4">
                    <div class="step-icon">4</div>
                    <div class="step-text">Extracting financial metrics (8 quarters)</div>
                </div>
                <div class="step" id="step5">
                    <div class="step-icon">5</div>
                    <div class="step-text">Calculating growth rates &amp; trends</div>
                </div>
                <div class="step" id="step6">
                    <div class="step-icon">6</div>
                    <div class="step-text">Generating direction assessment</div>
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
            const steps = [
                {{ id: 'step1', status: 'Fetching market data...', detail: 'Checking database for {ticker} stock information' }},
                {{ id: 'step2', status: 'Locating IR website...', detail: 'Finding official Investor Relations page for {ticker}' }},
                {{ id: 'step3', status: 'Searching press releases...', detail: 'Looking for quarterly earnings announcements ({quarter_info["quarters_to_analyze"][0]} to {quarter_info["quarters_to_analyze"][-1]})' }},
                {{ id: 'step4', status: 'Extracting financials...', detail: 'Reading revenue, net income, FCF, and CapEx from reports' }},
                {{ id: 'step5', status: 'Calculating trends...', detail: 'Computing QoQ and YoY growth rates' }},
                {{ id: 'step6', status: 'Generating assessment...', detail: 'Analyzing data to predict next quarter direction' }}
            ];

            let currentStep = 0;
            let stepInterval;

            function updateStep(index) {{
                // Mark previous steps as done
                for (let i = 0; i < index; i++) {{
                    const el = document.getElementById(steps[i].id);
                    el.classList.remove('active');
                    el.classList.add('done');
                    el.querySelector('.step-icon').textContent = '✓';
                }}

                // Mark current step as active
                if (index < steps.length) {{
                    const step = steps[index];
                    const el = document.getElementById(step.id);
                    el.classList.add('active');
                    document.getElementById('status').textContent = step.status;
                    document.getElementById('statusDetail').textContent = step.detail;
                }}
            }}

            function startStepAnimation() {{
                updateStep(0);
                stepInterval = setInterval(() => {{
                    currentStep++;
                    if (currentStep < steps.length) {{
                        updateStep(currentStep);
                    }} else {{
                        // Loop back or stay on last step
                        currentStep = steps.length - 1;
                    }}
                }}, 8000); // Advance every 8 seconds
            }}

            async function fetchAnalysis() {{
                startStepAnimation();

                try {{
                    // Use credentials to include auth cookie, and use origin to ensure we go through main app
                    const response = await fetch(window.location.origin + '/api/analyst/analyze/{ticker}/data', {{
                        credentials: 'include'
                    }});
                    clearInterval(stepInterval);

                    if (response.ok) {{
                        const html = await response.text();
                        document.getElementById('loadingContainer').style.display = 'none';
                        document.getElementById('resultContainer').innerHTML = html;
                    }} else {{
                        const error = await response.text();
                        showError(error || 'Analysis request failed');
                    }}
                }} catch (err) {{
                    clearInterval(stepInterval);
                    showError('Network error: ' + err.message);
                }}
            }}

            function showError(message) {{
                document.getElementById('loadingContainer').style.display = 'none';
                document.getElementById('errorContainer').style.display = 'block';
                document.getElementById('errorMessage').textContent = message;
            }}

            // Start fetching immediately
            fetchAnalysis();
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=loading_page)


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
            message = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=8000,
                messages=[{"role": "user", "content": prompt}]
            )
            analysis = message.content[0].text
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

    # Build HTML content
    html_content = None
    try:
        if data or not ai_enabled:
            # Build HTML from structured JSON (or placeholders if AI disabled)
            if data:
                company = data.get("company", {})
                documents = data.get("documents", [])
                metrics = data.get("extracted_metrics", [])
                growth = data.get("growth_calculations", {}).get("last_two_quarters", {})
                assessment = data.get("assessment", {})
                direction = assessment.get("direction_next_quarter", {})
            else:
                # Placeholders when AI is disabled
                company = {"name": ticker.upper(), "ticker": ticker.upper(), "ir_website": "#"}
                documents = []
                metrics = []
                growth = {}
                assessment = {}
                direction = {}

            # Direction badge color
            dir_label = direction.get("label", "N/A") if direction else "N/A"
            dir_color = "#7ee787" if dir_label == "Up" else "#f85149" if dir_label == "Down" else "#8b949e"
            confidence = direction.get("confidence", 0) if direction else 0

            # Build metrics table with QoQ growth
            def format_value(val, unit):
                if val is None:
                    return "Report is not published yet"
                try:
                    return f"${val:,} {unit}"
                except:
                    return f"${val} {unit}"

            def calc_qoq_growth(current, previous):
                """Calculate QoQ growth percentage."""
                if current is None or previous is None or previous == 0:
                    return None
                return ((current - previous) / abs(previous)) * 100

            def format_growth_badge(growth, label=""):
                """Format a growth percentage as a colored badge."""
                if growth is None:
                    return ""
                color = "#7ee787" if growth >= 0 else "#f85149"
                sign = "+" if growth >= 0 else ""
                return f'<span style="color: {color}; font-size: 11px;">{label}{sign}{growth:.1f}%</span>'

            def format_with_growth(val, unit, qoq_growth, yoy_growth):
                """Format value with QoQ and YoY growth."""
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

                # Get previous quarter values for QoQ calculation
                prev_rev = metrics[i + 1].get("revenue", {}).get("value") if i + 1 < len(metrics) else None
                prev_ni = metrics[i + 1].get("net_income_or_loss", {}).get("value") if i + 1 < len(metrics) else None
                prev_fcf = metrics[i + 1].get("free_cash_flow", {}).get("value") if i + 1 < len(metrics) else None
                prev_capex = metrics[i + 1].get("capex", {}).get("value") if i + 1 < len(metrics) else None

                # Calculate QoQ growth
                rev_qoq = calc_qoq_growth(rev.get("value"), prev_rev)
                ni_qoq = calc_qoq_growth(ni.get("value"), prev_ni)
                fcf_qoq = calc_qoq_growth(fcf.get("value"), prev_fcf)
                capex_qoq = calc_qoq_growth(capex.get("value"), prev_capex)

                # Get YoY growth from the report (extracted by AI)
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

            # Build rationale list
            rationale_html = "".join([f"<li>{r}</li>" for r in assessment.get("rationale", [])])
            risks_html = "".join([f"<li>{r}</li>" for r in assessment.get("key_risks", [])])
            limitations_html = "".join([f"<li>{r}</li>" for r in assessment.get("limitations", [])])

            # Build documents list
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

            # Format stock metadata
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

            # AI disabled banner
            ai_banner = ""
            if not ai_enabled:
                ai_banner = """
        <div class="card" style="background: #2d1f1f; border-color: #f85149;">
            <p style="color: #f85149; margin: 0; text-align: center;">
                <strong>AI Analysis Disabled</strong> - Quarterly metrics, rationale, and assessments are placeholders.
                Enable AI analysis in app config to get real data.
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
                <div class="market-item">
                    <span class="market-label">Stock Price</span>
                    <span class="market-value">{stock_price}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">Market Cap</span>
                    <span class="market-value">{market_cap}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">P/E Ratio</span>
                    <span class="market-value">{pe_ratio}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">P/S Ratio</span>
                    <span class="market-value">{ps_ratio}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">Forward P/E</span>
                    <span class="market-value">{forward_pe}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">Dividend Yield</span>
                    <span class="market-value">{dividend_yield}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">52W High</span>
                    <span class="market-value">{week_high}</span>
                </div>
                <div class="market-item">
                    <span class="market-label">52W Low</span>
                    <span class="market-value">{week_low}</span>
                </div>
            </div>
        </div>

        <div class="card direction-card">
            <h2>Direction Assessment</h2>
            <div class="direction-badge" style="background: {dir_color}20; border: 2px solid {dir_color}; color: {dir_color};">
                {dir_label}
            </div>
            <p class="confidence">Confidence: {confidence}%</p>
        </div>

        <div class="card">
            <h2>Quarterly Metrics</h2>
            <table>
                <thead>
                    <tr>
                        <th>Quarter</th>
                        <th>Revenue</th>
                        <th>Net Income</th>
                        <th>Free Cash Flow</th>
                        <th>CapEx</th>
                    </tr>
                </thead>
                <tbody>
                    {metrics_html}
                </tbody>
            </table>
        </div>

        <div class="card">
            <h2>Growth (Last 2 Quarters)</h2>
            <div class="growth-grid">
                <div class="growth-item">
                    <span class="growth-label">Revenue QoQ</span>
                    <span class="growth-value">{growth.get('revenue_qoq_growth_pct_latest', 'N/A')}%</span>
                </div>
                <div class="growth-item">
                    <span class="growth-label">Revenue YoY</span>
                    <span class="growth-value">{growth.get('revenue_yoy_growth_pct_latest', 'N/A')}%</span>
                </div>
                <div class="growth-item">
                    <span class="growth-label">FCF QoQ</span>
                    <span class="growth-value">{growth.get('free_cash_flow_qoq_growth_pct_latest', 'N/A')}%</span>
                </div>
            </div>
        </div>

        <div class="card">
            <h2>Rationale</h2>
            <ul>{rationale_html}</ul>
        </div>

        <div class="card">
            <h2>Key Risks</h2>
            <ul class="risks">{risks_html}</ul>
        </div>

        <div class="card">
            <h2>Limitations</h2>
            <ul class="limitations">{limitations_html}</ul>
        </div>

        <div class="card">
            <h2>Source Documents</h2>
            <ul class="docs">{docs_html}</ul>
        </div>
        """
    except Exception as e:
        print(f"Error building HTML for {ticker}: {e}")
        import traceback
        traceback.print_exc()
        html_content = None

    if html_content is None:
        html_content = f"<div class='card'><pre>{analysis}</pre></div>"

    # Add timestamp at the end
    html_content += f"""
        <div class="timestamp">Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Not investment advice</div>
    """

    return HTMLResponse(content=html_content)
