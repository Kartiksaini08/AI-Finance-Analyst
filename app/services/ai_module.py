import os
import traceback
from contextlib import contextmanager
from typing import Dict, List

from dotenv import load_dotenv
from google import genai
from openai import OpenAI

from app.utils.utils import get_stock_data

load_dotenv()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5-nano").strip()

INSIGHT_PROMPT_TEMPLATE = """
Analyze this stock for a retail investor.

Ticker: {ticker}

Stock data:
{raw_summary}

Return 3 to 6 short paragraphs covering:
- recent price action
- key fundamental metrics such as P/E and beta
- major risks
- a balanced investment thesis
- a reasonable time horizon
"""

PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


@contextmanager
def _without_broken_proxy():
    old_values = {key: os.environ.get(key) for key in PROXY_ENV_KEYS}
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)
    try:
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _real_key(value: str) -> bool:
    return bool(value) and not value.startswith("<")


def _fallback_insight(ticker: str, stock_data: Dict) -> str:
    provider = LLM_PROVIDER.title()
    return (
        f"Analysis for {ticker}:\n"
        f"Price: {stock_data.get('price')}\n"
        f"Change: {stock_data.get('change_pct')}\n"
        f"P/E Ratio: {stock_data.get('pe_ratio')}\n"
        f"Beta: {stock_data.get('beta')}\n\n"
        f"AI insight generation is not connected yet. Add a real {provider} API key "
        "to .env and restart the app to enable full AI analysis."
    )


def _fallback_chat(query: str, ticker: str, stock_data: Dict) -> str:
    provider = LLM_PROVIDER.title()
    return (
        f"I can see your question about {ticker.upper()}: {query}\n\n"
        f"Available stock context: price={stock_data.get('price')}, "
        f"change={stock_data.get('change_pct')}, P/E={stock_data.get('pe_ratio')}, "
        f"beta={stock_data.get('beta')}.\n\n"
        f"The AI chatbot is not connected yet. Add a real {provider} API key to .env "
        "and restart the app to enable full chatbot responses."
    )


def _fallback_portfolio_review(portfolio_snapshot: Dict) -> str:
    provider = LLM_PROVIDER.title()
    holdings = portfolio_snapshot.get("holdings", [])
    total_value = portfolio_snapshot.get("total_value", 0)
    tickers = ", ".join(item.get("ticker", "") for item in holdings) or "no holdings"
    largest = portfolio_snapshot.get("largest_holding") or {}
    sector_exposure = portfolio_snapshot.get("sector_exposure", [])
    top_sector = sector_exposure[0] if sector_exposure else {}
    next_actions = [
        "Review whether one position dominates the portfolio more than you intended.",
        "Check if most of the capital sits in a single sector or theme.",
        "Confirm that higher-beta names still match your risk tolerance and time horizon.",
    ]
    return (
        "Summary\n"
        f"Portfolio review is running in fallback mode. Total value is ${total_value:,.2f} across {len(holdings)} holding(s): {tickers}. Add a real {provider} API key to enable the full AI review.\n\n"
        "Strengths\n"
        f"- Current risk label: {portfolio_snapshot.get('risk_label', 'N/A')}.\n"
        f"- Largest holding tracked: {largest.get('ticker', 'N/A')}.\n"
        f"- Top sector currently visible: {top_sector.get('sector', 'N/A')}.\n\n"
        "Risks\n"
        "- Watch whether a single position or sector is doing too much of the work.\n"
        "- Review whether high-beta positions dominate the book.\n"
        "- Treat this fallback read as a checklist, not a full AI verdict.\n\n"
        "Next actions\n"
        + "\n".join(f"- {item}" for item in next_actions)
        + "\n"
    )


def _fallback_stock_comparison(stocks) -> str:
    tickers = ", ".join(stock.get("ticker", "") for stock in stocks)
    ranked = sorted(
        stocks,
        key=lambda stock: stock.get("change_pct") if isinstance(stock.get("change_pct"), (int, float)) else -999,
        reverse=True,
    )
    leader = ranked[0].get("ticker") if ranked else "N/A"
    return (
        "AI comparison is running in fallback mode.\n\n"
        f"Tickers compared: {tickers}\n"
        f"Best recent mover from available data: {leader}\n\n"
        "Basic read: compare valuation, beta, sector, and recent change before choosing a stock. "
        "A lower P/E can suggest a cheaper valuation, while a higher beta usually means more volatility. "
        "Use the table metrics as the primary source until your LLM key is active."
    )


def _fallback_daily_briefing(context: Dict) -> str:
    portfolio = context.get("portfolio", {})
    watchlist = context.get("watchlist", [])
    watchlist_tickers = ", ".join(item.get("ticker", "") for item in watchlist) or "none"
    return (
        "Daily briefing is running in fallback mode.\n\n"
        f"Portfolio value: ${portfolio.get('total_value', 0):,.2f}\n"
        f"Holdings: {portfolio.get('holdings_count', 0)}\n"
        f"Risk: {portfolio.get('risk_score', 'N/A')}\n"
        f"Watchlist: {watchlist_tickers}\n\n"
        "Focus for today: check large portfolio concentrations, review watchlist names with big price moves, "
        "and revisit any recent AI analyses before making decisions."
    )


def _as_number(value):
    if value in (None, "", "N/A"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_buy_ideas_question(message: str) -> bool:
    lowered = message.lower()
    buy_terms = ("buy", "purchase", "add", "new stock", "new stocks", "recommend", "suggest", "pick")
    stock_terms = ("stock", "stocks", "ticker", "tickers", "share", "shares", "holding", "holdings")
    return any(term in lowered for term in buy_terms) and any(term in lowered for term in stock_terms)


def _rank_research_candidates(context: Dict, exclude_held: bool = True) -> List[Dict]:
    portfolio = context.get("portfolio", {})
    holdings = portfolio.get("holdings", [])
    watchlist = context.get("watchlist", [])
    held_tickers = {str(item.get("ticker", "")).upper() for item in holdings}
    held_sectors = {str(item.get("sector", "")).upper() for item in holdings if item.get("sector")}
    candidates = []

    for item in watchlist:
        ticker = str(item.get("ticker", "")).upper()
        if not ticker:
            continue
        if exclude_held and ticker in held_tickers:
            continue

        price = _as_number(item.get("price"))
        change_pct = _as_number(item.get("change_pct"))
        pe_ratio = _as_number(item.get("pe_ratio"))
        beta = _as_number(item.get("beta"))
        sector = item.get("sector") or "N/A"
        reasons = []
        score = 0

        if str(sector).upper() not in held_sectors:
            score += 1
            reasons.append("may add sector diversification")
        if price is not None:
            score += 1
            reasons.append("has a usable live/cached quote")
        if change_pct is not None and change_pct > -5:
            score += 1
            reasons.append("recent move is not deeply negative")
        if pe_ratio is not None and 0 < pe_ratio < 45:
            score += 1
            reasons.append("valuation is within a reviewable range")
        if beta is not None and beta <= 1.4:
            score += 1
            reasons.append("volatility is not extreme")
        if ticker in held_tickers:
            score -= 1
            reasons.append("already exists in your holdings")

        candidates.append({
            "ticker": ticker,
            "company": item.get("company") or ticker,
            "sector": sector,
            "price": item.get("price"),
            "change_pct": item.get("change_pct"),
            "pe_ratio": item.get("pe_ratio"),
            "beta": item.get("beta"),
            "score": max(score, 0),
            "score_label": "Strong research candidate" if score >= 4 else "Worth comparing" if score >= 2 else "Needs more review",
            "reasons": reasons[:3] or ["not enough clean market data yet"],
            "already_held": ticker in held_tickers,
        })

    return sorted(candidates, key=lambda item: item["score"], reverse=True)


def rank_watchlist_candidates(context: Dict) -> List[Dict]:
    return _rank_research_candidates(context, exclude_held=False)


def _buy_ideas_fallback(message: str, context: Dict) -> str:
    candidates = _rank_research_candidates(context)
    portfolio = context.get("portfolio", {})
    holdings_count = portfolio.get("holdings_count", 0)
    risk_label = portfolio.get("risk_label", "N/A")

    if candidates:
        lines = [
            "I cannot tell you exactly what to buy, but I can suggest research candidates from your watchlist.",
            "",
            f"Your current portfolio has {holdings_count} holding(s), and the app labels the risk profile as {risk_label}.",
            "",
            "Stocks to research first:",
        ]
        for item in candidates[:3]:
            lines.append(
                f"- {item['ticker']} ({item['company']}): sector={item['sector']}, "
                f"price={item['price']}, change={item['change_pct']}, "
                f"P/E={item['pe_ratio']}, beta={item['beta']}"
            )
        lines.extend([
            "",
            "How to use this: compare these names, check whether they diversify your current holdings, and avoid buying only because of recent price movement.",
            "This is not financial advice; treat it as a shortlist for research before making a decision.",
        ])
        return "\n".join(lines)

    return (
        "I cannot tell you exactly what to buy, but I can help you build a research shortlist.\n\n"
        "Right now I do not see new watchlist candidates that are separate from your current holdings. "
        "Add a few tickers to your watchlist, then ask again and I will rank them using price, recent change, P/E, beta, sector, and your current portfolio mix.\n\n"
        "A good next step is to compare 2 to 4 candidates and look for names that improve diversification instead of increasing concentration."
    )


def _fallback_analyst_chat(message: str, context: Dict) -> str:
    if _is_buy_ideas_question(message):
        return _buy_ideas_fallback(message, context)

    portfolio = context.get("portfolio", {})
    holdings = portfolio.get("holdings", [])
    largest = portfolio.get("largest_holding") or {}
    return (
        f"I can help with that question: {message}\n\n"
        f"Current portfolio value: ${portfolio.get('total_value', 0):,.2f}\n"
        f"Holdings: {portfolio.get('holdings_count', 0)}\n"
        f"Risk score: {portfolio.get('risk_score', 'N/A')}\n"
        f"Largest holding: {largest.get('ticker', 'N/A')}\n"
        f"Tracked tickers: {', '.join(item.get('ticker', '') for item in holdings[:6]) or 'none'}\n\n"
        "The assistant is using fallback mode. Add or verify your LLM API key to enable full conversational analysis."
    )


def _stock_summary(stock_data: Dict) -> str:
    fields = {
        "company": stock_data.get("company"),
        "sector": stock_data.get("sector"),
        "price": stock_data.get("price"),
        "change_pct": stock_data.get("change_pct"),
        "pe_ratio": stock_data.get("pe_ratio"),
        "beta": stock_data.get("beta"),
        "data_source": stock_data.get("data_source"),
    }
    return "\n".join(f"{key}: {value}" for key, value in fields.items())


def _generate_with_gemini(system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
    if not _real_key(GEMINI_API_KEY):
        raise RuntimeError("GEMINI_API_KEY is missing or still set to the placeholder value.")

    with _without_broken_proxy():
        client = genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=f"{system_prompt}\n\n{user_prompt}",
            config={"max_output_tokens": max_output_tokens},
        )

    text = getattr(response, "text", None)
    if text:
        return text.strip()

    return str(response).strip()


def _generate_with_openai(system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
    if not _real_key(OPENAI_API_KEY):
        raise RuntimeError("OPENAI_API_KEY is missing or still set to the placeholder value.")

    with _without_broken_proxy():
        client = OpenAI(api_key=OPENAI_API_KEY)
        response = client.responses.create(
            model=OPENAI_MODEL,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_output_tokens=max_output_tokens,
        )

    text = getattr(response, "output_text", None)
    if text:
        return text.strip()

    chunks = []
    for item in getattr(response, "output", []) or []:
        for content in getattr(item, "content", []) or []:
            value = getattr(content, "text", None)
            if value:
                chunks.append(value)

    return "\n".join(chunks).strip()


def _generate_text(system_prompt: str, user_prompt: str, max_output_tokens: int = 700) -> str:
    if LLM_PROVIDER == "openai":
        return _generate_with_openai(system_prompt, user_prompt, max_output_tokens)

    return _generate_with_gemini(system_prompt, user_prompt, max_output_tokens)


def _provider_ready() -> bool:
    if LLM_PROVIDER == "openai":
        return _real_key(OPENAI_API_KEY)
    return _real_key(GEMINI_API_KEY)


def dsp_financial_insight(ticker: str, stock_data: Dict) -> str:
    """
    Generate an AI stock insight.

    Kept under the existing name so current routes continue to work.
    """
    raw_summary = _stock_summary(stock_data)
    prompt = INSIGHT_PROMPT_TEMPLATE.format(ticker=ticker, raw_summary=raw_summary)

    if not _provider_ready():
        return _fallback_insight(ticker, stock_data)

    try:
        return _generate_text(
            "You are a careful financial analyst. Be balanced, concise, and avoid guarantees.",
            prompt,
            max_output_tokens=700,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_insight(ticker, stock_data)


def financial_chat(query: str, ticker: str) -> str:
    """
    Answer a user question with current stock context.
    """
    stock_data = get_stock_data(ticker)
    prompt = f"""
User question:
{query}

Stock data:
{_stock_summary(stock_data)}
"""

    if not _provider_ready():
        return _fallback_chat(query, ticker, stock_data)

    try:
        return _generate_text(
            "You are a hedge fund analyst. Explain tradeoffs clearly and never promise returns.",
            prompt,
            max_output_tokens=600,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_chat(query, ticker, stock_data)


def ai_portfolio_review(portfolio_snapshot: Dict) -> str:
    """
    Generate a balanced review of the logged-in user's portfolio.
    """
    holdings = portfolio_snapshot.get("holdings", [])
    if not holdings:
        return "Add at least one holding before requesting a portfolio review."

    holdings_text = "\n".join(
        (
            f"- {item.get('ticker')}: quantity={item.get('quantity')}, "
            f"price={item.get('price')}, value={item.get('value')}, "
            f"average_cost={item.get('average_cost')}, unrealized_pnl={item.get('unrealized_pnl')}, "
            f"sector={item.get('sector')}, P/E={item.get('pe_ratio')}, "
            f"beta={item.get('beta')}, source={item.get('data_source')}"
        )
        for item in holdings
    )

    prompt = f"""
Review this retail investor portfolio.

Total value: ${portfolio_snapshot.get('total_value', 0):,.2f}

Holdings:
{holdings_text}

Return exactly these four section headings in plain text, in this exact order:

Summary
Strengths
Risks
Next actions

Formatting rules:
- Put each heading on its own line with no markdown symbols, numbers, or bold markers.
- Under Summary, write 2 to 3 short sentences about the overall portfolio read.
- Under Strengths, provide 2 to 4 bullet points starting with "- ".
- Under Risks, provide 2 to 4 bullet points starting with "- ".
- Under Next actions, provide exactly 3 bullet points starting with "- ".
- Keep every bullet practical and specific to the portfolio data above.
- Do not add any extra sections, disclaimers, or closing note outside those four headings.

Do not give guaranteed returns. Do not tell the user to buy or sell as a certainty.
"""

    if not _provider_ready():
        return _fallback_portfolio_review(portfolio_snapshot)

    try:
        return _generate_text(
            "You are a careful portfolio analyst. Be practical, balanced, and concise.",
            prompt,
            max_output_tokens=800,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_portfolio_review(portfolio_snapshot)


def ai_stock_comparison(stocks) -> str:
    """
    Compare multiple stocks and return a practical AI verdict.
    """
    if not stocks:
        return "Add at least two tickers before requesting a comparison."

    stocks_text = "\n".join(
        (
            f"- {stock.get('ticker')}: company={stock.get('company')}, "
            f"sector={stock.get('sector')}, price={stock.get('price')}, "
            f"change={stock.get('change_pct')}, P/E={stock.get('pe_ratio')}, "
            f"beta={stock.get('beta')}, source={stock.get('data_source')}"
        )
        for stock in stocks
    )

    prompt = f"""
Compare these stocks for a retail investor.

Stocks:
{stocks_text}

Return:
- a concise side-by-side verdict
- which stock looks strongest on available metrics
- which stock looks riskiest
- valuation and volatility comments
- what extra information the user should check next

Avoid guarantees and do not make a certainty-based buy/sell recommendation.
"""

    if not _provider_ready():
        return _fallback_stock_comparison(stocks)

    try:
        return _generate_text(
            "You are a careful equity analyst. Compare tradeoffs clearly and avoid hype.",
            prompt,
            max_output_tokens=750,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_stock_comparison(stocks)


def ai_daily_briefing(context: Dict) -> str:
    """
    Summarize a user's portfolio, watchlist, and recent analysis activity.
    """
    portfolio = context.get("portfolio", {})
    holdings = portfolio.get("holdings", [])
    watchlist = context.get("watchlist", [])
    recent_history = context.get("recent_history", [])

    holdings_text = "\n".join(
        (
            f"- {item.get('ticker')}: value={item.get('value')}, "
            f"allocation={item.get('allocation_pct')}%, sector={item.get('sector')}, beta={item.get('beta')}, "
            f"unrealized_pnl={item.get('unrealized_pnl')}, return={item.get('unrealized_return_pct')}%"
        )
        for item in holdings[:8]
    ) or "No holdings yet."

    watchlist_text = "\n".join(
        (
            f"- {item.get('ticker')}: price={item.get('price')}, "
            f"change={item.get('change_pct')}, sector={item.get('sector')}"
        )
        for item in watchlist[:8]
    ) or "No watchlist tickers yet."

    history_text = "\n".join(
        f"- {item.get('ticker')}: {item.get('analysis')}"
        for item in recent_history[:5]
    ) or "No recent AI history yet."

    prompt = f"""
Create a short daily market briefing for this user.

Portfolio:
total_value={portfolio.get('total_value')}
risk_score={portfolio.get('risk_score')}
risk_label={portfolio.get('risk_label')}
average_beta={portfolio.get('average_beta')}
unrealized_pnl={portfolio.get('total_unrealized_pnl')}
total_return_pct={portfolio.get('total_return_pct')}

Holdings:
{holdings_text}

Watchlist:
{watchlist_text}

Recent AI history:
{history_text}

Return:
- opening summary
- portfolio risks to watch
- watchlist names needing attention
- 3 action items for today

Do not guarantee returns or tell the user they must buy or sell.
"""

    if not _provider_ready():
        return _fallback_daily_briefing(context)

    try:
        return _generate_text(
            "You are a practical market analyst writing a daily briefing. Be concise and balanced.",
            prompt,
            max_output_tokens=800,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_daily_briefing(context)


def analyst_chat_response(message: str, context: Dict) -> str:
    """
    Answer a logged-in user's question using their app context.
    """
    portfolio = context.get("portfolio", {})
    holdings = portfolio.get("holdings", [])
    watchlist = context.get("watchlist", [])
    transactions = context.get("recent_transactions", [])
    recent_history = context.get("recent_history", [])

    holdings_text = "\n".join(
        (
            f"- {item.get('ticker')}: qty={item.get('quantity')}, value={item.get('value')}, "
            f"allocation={item.get('allocation_pct')}%, avg_cost={item.get('average_cost')}, "
            f"unrealized_pnl={item.get('unrealized_pnl')}, sector={item.get('sector')}, beta={item.get('beta')}"
        )
        for item in holdings[:10]
    ) or "No holdings yet."

    watchlist_text = "\n".join(
        f"- {item.get('ticker')}: price={item.get('price')}, change={item.get('change_pct')}, sector={item.get('sector')}"
        for item in watchlist[:8]
    ) or "No watchlist tickers yet."

    transaction_text = "\n".join(
        (
            f"- {tx.get('side')} {tx.get('ticker')}: qty={tx.get('quantity')}, "
            f"price={tx.get('price')}, realized_pnl={tx.get('realized_pnl')}"
        )
        for tx in transactions[:8]
    ) or "No recent transactions yet."

    history_text = "\n".join(
        f"- {item.get('ticker')}: {item.get('analysis')}"
        for item in recent_history[:5]
    ) or "No recent AI history yet."

    if _is_buy_ideas_question(message):
        return _buy_ideas_fallback(message, context)

    prompt = f"""
User question:
{message}

Portfolio summary:
total_value={portfolio.get('total_value')}
holdings_count={portfolio.get('holdings_count')}
risk_score={portfolio.get('risk_score')}
risk_label={portfolio.get('risk_label')}
average_beta={portfolio.get('average_beta')}
unrealized_pnl={portfolio.get('total_unrealized_pnl')}
total_return_pct={portfolio.get('total_return_pct')}

Holdings:
{holdings_text}

Watchlist:
{watchlist_text}

Recent transactions:
{transaction_text}

Recent AI history:
{history_text}

Answer conversationally in 2 to 5 short paragraphs. Be practical and specific to this user's data.
If the user asks what stocks to buy, do not refuse and do not give a certainty-based buy order.
Instead, give a cautious "research shortlist" using the user's watchlist, holdings, sectors, beta, valuation,
recent change, and diversification needs. Mention what to verify before buying.
If there are no watchlist candidates, tell the user to add tickers or use Compare Stocks, then explain what criteria to check.
Do not guarantee returns. Do not present investment advice as certainty.
"""

    if not _provider_ready():
        return _fallback_analyst_chat(message, context)

    try:
        return _generate_text(
            "You are an AI financial analyst inside a personal portfolio app. Be clear, cautious, and useful.",
            prompt,
            max_output_tokens=800,
        )
    except Exception:
        traceback.print_exc()
        return _fallback_analyst_chat(message, context)
