import os

from flask import Blueprint, jsonify, render_template, request
from flask_jwt_extended import get_jwt_identity, jwt_required, verify_jwt_in_request
from sqlalchemy import or_

from app.models.models import AnalysisHistory, Holding, Notification, PriceAlert, Transaction, User, WatchlistItem
from app.services.portfolio_analytics import build_portfolio_snapshot
from app.models.models import MarketQuote
from app.utils.utils import get_many_stock_data, get_stock_data

main_bp = Blueprint("main", __name__)

SUGGESTED_STOCKS = [
    {"ticker": "AAPL", "company": "Apple Inc."},
    {"ticker": "MSFT", "company": "Microsoft Corp."},
    {"ticker": "NVDA", "company": "NVIDIA Corp."},
    {"ticker": "GOOGL", "company": "Alphabet Inc."},
    {"ticker": "AMZN", "company": "Amazon.com Inc."},
    {"ticker": "META", "company": "Meta Platforms Inc."},
    {"ticker": "TSLA", "company": "Tesla Inc."},
    {"ticker": "NFLX", "company": "Netflix Inc."},
    {"ticker": "AMD", "company": "Advanced Micro Devices"},
    {"ticker": "AVGO", "company": "Broadcom Inc."},
    {"ticker": "JPM", "company": "JPMorgan Chase & Co."},
    {"ticker": "BAC", "company": "Bank of America Corp."},
    {"ticker": "V", "company": "Visa Inc."},
    {"ticker": "MA", "company": "Mastercard Inc."},
    {"ticker": "JNJ", "company": "Johnson & Johnson"},
    {"ticker": "LLY", "company": "Eli Lilly and Co."},
    {"ticker": "UNH", "company": "UnitedHealth Group"},
    {"ticker": "XOM", "company": "Exxon Mobil Corp."},
    {"ticker": "CVX", "company": "Chevron Corp."},
    {"ticker": "WMT", "company": "Walmart Inc."},
]


def _stock_suggestions(query, limit=8):
    query = (query or "").strip().upper()
    results = []
    seen = set()

    if has_query := bool(query):
        cached_matches = (
            MarketQuote.query
            .filter(
                or_(
                    MarketQuote.ticker.ilike(f"{query}%"),
                    MarketQuote.company.ilike(f"%{query}%"),
                )
            )
            .order_by(MarketQuote.ticker.asc())
            .limit(limit)
            .all()
        )
        for match in cached_matches:
            if match.ticker in seen:
                continue
            seen.add(match.ticker)
            results.append({
                "ticker": match.ticker,
                "company": match.company or match.ticker,
            })

    for item in SUGGESTED_STOCKS:
        if item["ticker"] in seen:
            continue
        if has_query and not (
            item["ticker"].startswith(query) or query in item["company"].upper()
        ):
            continue
        seen.add(item["ticker"])
        results.append(item)
        if len(results) >= limit:
            break

    return results[:limit]


@main_bp.route("/")
def index():
    """
    Home page displaying live data for default tickers.
    """
    configured_tickers = os.getenv("DEFAULT_MARKET_TICKERS", "AAPL,MSFT,GOOG,AMZN,META,TSLA")
    default_tickers = [
        ticker.strip().upper()
        for ticker in configured_tickers.split(",")
        if ticker.strip()
    ]

    try:
        stocks = get_many_stock_data(default_tickers)
    except Exception as e:
        print(f"[index] Error fetching market board: {e}")
        stocks = []
        for ticker in default_tickers:
            stocks.append({
                "ticker": ticker,
                "company": "N/A",
                "price": None,
                "change_pct": None,
                "pe_ratio": None,
                "beta": None,
                "sector": "N/A",
            })

    return render_template("index.html", default_stocks=stocks)


@main_bp.route("/api/stock-suggestions")
def stock_suggestions():
    query = request.args.get("q", "")
    return jsonify({"suggestions": _stock_suggestions(query)})


@main_bp.route("/dashboard")
@jwt_required()
def dashboard_page():
    username = get_jwt_identity()
    portfolio = build_portfolio_snapshot(username)
    watchlist_count = WatchlistItem.query.filter_by(username=username).count()
    watchlist_items = (
        WatchlistItem.query
        .filter_by(username=username)
        .order_by(WatchlistItem.created_at.desc())
        .limit(4)
        .all()
    )
    recent_history = (
        AnalysisHistory.query
        .filter_by(username=username)
        .order_by(AnalysisHistory.created_at.desc())
        .limit(3)
        .all()
    )
    active_alerts = (
        PriceAlert.query
        .filter_by(username=username, is_active=True)
        .order_by(PriceAlert.created_at.desc())
        .limit(4)
        .all()
    )
    triggered_alerts = (
        PriceAlert.query
        .filter_by(username=username, is_active=False)
        .order_by(PriceAlert.triggered_at.desc())
        .limit(4)
        .all()
    )

    watchlist_preview = []
    watchlist_tickers = [item.ticker for item in watchlist_items]
    quote_map = {item["ticker"]: item for item in get_many_stock_data(watchlist_tickers)}
    for item in watchlist_items:
        data = quote_map.get(item.ticker, {})
        watchlist_preview.append({
            "ticker": item.ticker,
            "company": data.get("company", item.ticker),
            "price": data.get("price", "N/A"),
            "change_pct": data.get("change_pct", "N/A"),
            "cache_status": data.get("cache_status", "fallback"),
            "is_stale": data.get("is_stale", False),
        })

    return render_template(
        "dashboard.html",
        username=username,
        portfolio=portfolio,
        watchlist_count=watchlist_count,
        watchlist_preview=watchlist_preview,
        recent_history=recent_history,
        active_alerts=active_alerts,
        triggered_alerts=triggered_alerts,
    )


@main_bp.route("/compare")
@jwt_required()
def compare_page():
    return render_template("compare.html")


@main_bp.route("/history")
@jwt_required()
def history_page():
    """
    Display recent AI-generated financial analyses for the logged-in user.
    """
    username = get_jwt_identity()
    items = (
        AnalysisHistory.query
        .filter_by(username=username)
        .order_by(AnalysisHistory.created_at.desc())
        .limit(50)
        .all()
    )
    return render_template("analysis.html", items=items, username=username)


@main_bp.route("/stock/<ticker>")
def stock_detail_page(ticker):
    ticker = (ticker or "").strip().upper()
    stock = get_stock_data(ticker)
    username = None

    try:
        verify_jwt_in_request(optional=True)
        username = get_jwt_identity()
    except Exception:
        username = None

    in_watchlist = False
    holding = None
    active_alerts = []
    recent_history = []
    recent_transactions = []

    if username:
        in_watchlist = WatchlistItem.query.filter_by(username=username, ticker=ticker).first() is not None
        holding = Holding.query.filter_by(username=username, ticker=ticker).first()
        active_alerts = (
            PriceAlert.query
            .filter_by(username=username, ticker=ticker, is_active=True)
            .order_by(PriceAlert.created_at.desc())
            .limit(5)
            .all()
        )
        recent_history = (
            AnalysisHistory.query
            .filter_by(username=username, ticker=ticker)
            .order_by(AnalysisHistory.created_at.desc())
            .limit(5)
            .all()
        )
        recent_transactions = (
            Transaction.query
            .filter_by(username=username, ticker=ticker)
            .order_by(Transaction.created_at.desc())
            .limit(8)
            .all()
        )

    return render_template(
        "stock_detail.html",
        ticker=ticker,
        stock=stock,
        in_watchlist=in_watchlist,
        holding=holding,
        active_alerts=active_alerts,
        recent_history=recent_history,
        recent_transactions=recent_transactions,
    )


@main_bp.route("/notifications")
@jwt_required()
def notifications_page():
    username = get_jwt_identity()
    user = User.query.filter_by(username=username).first()
    notifications = (
        Notification.query
        .filter_by(username=username)
        .order_by(Notification.created_at.desc())
        .limit(100)
        .all()
    )
    alert_history = (
        PriceAlert.query
        .filter_by(username=username, is_active=False)
        .order_by(PriceAlert.triggered_at.desc())
        .limit(50)
        .all()
    )
    return render_template(
        "notifications.html",
        notifications=notifications,
        alert_history=alert_history,
        user_email=user.email if user else "",
        email_alerts=bool(user.email_alerts) if user else True,
    )
