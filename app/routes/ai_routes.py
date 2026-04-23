import traceback
import re

import markdown
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from flask_jwt_extended import (
    create_access_token,
    get_jwt_identity,
    jwt_required,
    set_access_cookies,
    unset_jwt_cookies,
)
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.models import AnalysisHistory, Transaction, User, WatchlistItem
from app.services.rate_limit import rate_limit
from app.services.notifications import create_notification
from app.services.portfolio_analytics import build_portfolio_snapshot
from app.utils.utils import get_many_stock_data, get_stock_data

ai_bp = Blueprint("ai", __name__)


def _normalize_username(username):
    return (username or "").strip().lower()


def _validate_signup(username, password):
    if not username or not password:
        return "Username and password required"
    if len(username) < 3:
        return "Username must be at least 3 characters"
    if len(username) > 80:
        return "Username must be 80 characters or fewer"
    if not username.replace("_", "").replace("-", "").isalnum():
        return "Use only letters, numbers, hyphens, or underscores in your username"
    if len(password) < 8:
        return "Password must be at least 8 characters"
    return None


def _valid_email(email):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or ""))


@ai_bp.route("/login", methods=["GET", "POST"])
@rate_limit(limit=10, window_seconds=60)
def login():
    if request.method == "GET":
        return render_template("login.html")

    data = request.get_json(silent=True) or request.form
    username = _normalize_username(data.get("username", ""))
    password = data.get("password", "")

    if not username or not password:
        return jsonify({"error": "Username and password required"}), 400

    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password_hash, password):
        return jsonify({"error": "Invalid username or password"}), 401

    token = create_access_token(identity=username)
    response = jsonify({"access_token": token})
    set_access_cookies(response, token)
    return response


@ai_bp.route("/signup", methods=["GET", "POST"])
@rate_limit(limit=5, window_seconds=300)
def signup():
    if request.method == "GET":
        return render_template("signup.html")

    data = request.get_json(silent=True) or request.form
    username = _normalize_username(data.get("username", ""))
    password = data.get("password", "")
    email = (data.get("email", "") or "").strip().lower() or None

    validation_error = _validate_signup(username, password)
    if validation_error:
        return jsonify({"error": validation_error}), 400
    if email and not _valid_email(email):
        return jsonify({"error": "Enter a valid email address"}), 400

    if User.query.filter_by(username=username).first():
        return jsonify({"error": "Username is already taken"}), 409

    user = User(username=username, email=email, password_hash=generate_password_hash(password))
    db.session.add(user)
    db.session.commit()

    token = create_access_token(identity=username)
    response = jsonify({"message": "Account created", "access_token": token})
    set_access_cookies(response, token)
    return response


@ai_bp.route("/logout")
def logout():
    response = redirect(url_for("main.index"))
    unset_jwt_cookies(response)
    return response


@ai_bp.route("/api/protected")
@jwt_required()
def protected():
    username = get_jwt_identity()
    return jsonify({"message": "Protected route unlocked", "user": username})


@ai_bp.route("/api/compare", methods=["POST"])
@jwt_required()
@rate_limit(limit=20, window_seconds=60)
def compare_stocks():
    try:
        data = request.get_json(silent=True) or {}
        raw_tickers = data.get("tickers", [])

        if isinstance(raw_tickers, str):
            raw_tickers = raw_tickers.replace("\n", ",").split(",")

        tickers = []
        for ticker in raw_tickers:
            clean = str(ticker).strip().upper()
            if clean and clean not in tickers:
                tickers.append(clean)

        if len(tickers) < 2:
            return jsonify({"error": "Enter at least two tickers to compare"}), 400

        if len(tickers) > 4:
            return jsonify({"error": "Compare up to four tickers at a time"}), 400

        stocks = [get_stock_data(ticker) for ticker in tickers]

        from app.services.ai_module import ai_stock_comparison

        verdict = ai_stock_comparison(stocks)
        return jsonify({"stocks": stocks, "verdict": verdict})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@ai_bp.route("/api/daily-briefing", methods=["POST"])
@jwt_required()
@rate_limit(limit=6, window_seconds=60)
def daily_briefing():
    try:
        username = get_jwt_identity()
        portfolio = build_portfolio_snapshot(username)
        watchlist_items = (
            WatchlistItem.query
            .filter_by(username=username)
            .order_by(WatchlistItem.created_at.desc())
            .limit(8)
            .all()
        )
        recent_history = (
            AnalysisHistory.query
            .filter_by(username=username)
            .order_by(AnalysisHistory.created_at.desc())
            .limit(5)
            .all()
        )

        watchlist = get_many_stock_data([item.ticker for item in watchlist_items])

        history = [
            {
                "ticker": item.ticker,
                "created_at": item.created_at.isoformat(),
                "analysis": item.analysis[:300],
            }
            for item in recent_history
        ]

        from app.services.ai_module import ai_daily_briefing

        briefing = ai_daily_briefing({
            "username": username,
            "portfolio": portfolio,
            "watchlist": watchlist,
            "recent_history": history,
        })
        create_notification(
            username,
            "AI daily briefing ready",
            "Your latest daily briefing has been generated.",
            category="ai",
        )
        db.session.commit()
        return jsonify({"briefing": briefing})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@ai_bp.route("/api/analyst-chat", methods=["POST"])
@jwt_required()
@rate_limit(limit=20, window_seconds=60)
def analyst_chat():
    try:
        data = request.get_json(silent=True) or {}
        message = data.get("message", "").strip()

        if not message:
            return jsonify({"error": "Message required"}), 400

        username = get_jwt_identity()
        portfolio = build_portfolio_snapshot(username)
        watchlist_items = (
            WatchlistItem.query
            .filter_by(username=username)
            .order_by(WatchlistItem.created_at.desc())
            .limit(8)
            .all()
        )
        recent_transactions = (
            Transaction.query
            .filter_by(username=username)
            .order_by(Transaction.created_at.desc())
            .limit(8)
            .all()
        )
        recent_history = (
            AnalysisHistory.query
            .filter_by(username=username)
            .order_by(AnalysisHistory.created_at.desc())
            .limit(5)
            .all()
        )

        watchlist = get_many_stock_data([item.ticker for item in watchlist_items])

        context = {
            "username": username,
            "portfolio": portfolio,
            "watchlist": watchlist,
            "recent_transactions": [
                {
                    "ticker": tx.ticker,
                    "side": tx.side,
                    "quantity": tx.quantity,
                    "price": tx.price,
                    "realized_pnl": tx.realized_pnl,
                    "created_at": tx.created_at.isoformat(),
                }
                for tx in recent_transactions
            ],
            "recent_history": [
                {
                    "ticker": item.ticker,
                    "analysis": item.analysis[:300],
                    "created_at": item.created_at.isoformat(),
                }
                for item in recent_history
            ],
        }

        from app.services.ai_module import analyst_chat_response

        reply = analyst_chat_response(message, context)
        return jsonify({"reply": reply})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@ai_bp.route("/api/analyze", methods=["POST"])
@jwt_required()
@rate_limit(limit=12, window_seconds=60)
def api_analyze():
    """
    Analyze a stock using OpenAI and return financial insights.
    """
    try:
        data = request.get_json(silent=True) or {}
        ticker = data.get("ticker", "").strip().upper()

        if not ticker:
            return jsonify({"error": "Ticker required"}), 400

        stock_data = get_stock_data(ticker)
        if not stock_data:
            return jsonify({"error": f"No data found for {ticker}"}), 404

        from app.services.ai_module import dsp_financial_insight

        insight = dsp_financial_insight(ticker, stock_data)

        session["latest_insight"] = {
            "ticker": ticker,
            "company": stock_data.get("company", "N/A"),
            "price": stock_data.get("price", "N/A"),
            "change_pct": stock_data.get("change_pct", "N/A"),
            "pe_ratio": stock_data.get("pe_ratio", "N/A"),
            "beta": stock_data.get("beta", "N/A"),
            "insight": insight,
        }

        username = get_jwt_identity()
        db.session.add(AnalysisHistory(username=username, ticker=ticker, analysis=insight))
        create_notification(
            username,
            f"AI analysis saved for {ticker}",
            f"A new AI research note was saved for {ticker}.",
            category="ai",
        )
        db.session.commit()

        history_preview = stock_data.get("history_json") or []
        return jsonify({
            "status": "ok",
            "stock": stock_data,
            "insight": insight,
            "history_preview": history_preview[-30:],
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@ai_bp.route("/insight_summary")
def insight_summary():
    insight_data = session.get("latest_insight")
    if not insight_data:
        return render_template("error.html", message="No AI insight found. Please analyze a stock first.")

    formatted_text = markdown.markdown(insight_data["insight"])
    insight_data["insight"] = formatted_text
    return render_template("insight_summary.html", insight=insight_data)


@ai_bp.route("/api/chat", methods=["POST"])
@rate_limit(limit=15, window_seconds=60)
def chat():
    data = request.get_json(silent=True) or {}
    query = data.get("query", "").strip()
    ticker = data.get("ticker", "").strip().upper()

    if not query:
        return jsonify({"error": "Query required"}), 400

    if not ticker:
        return jsonify({"error": "Ticker required"}), 400

    from app.services.ai_module import financial_chat

    response = financial_chat(query, ticker)
    return jsonify({"response": response})
