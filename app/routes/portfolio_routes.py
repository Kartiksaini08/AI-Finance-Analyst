import traceback
from datetime import datetime
from io import BytesIO

from flask import Blueprint, jsonify, render_template, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from app.extensions import db
from app.models.models import Holding, Notification, PriceAlert, Transaction, User, WatchlistItem
from app.services.alert_worker import process_active_alerts
from app.services.notifications import create_notification
from app.services.portfolio_analytics import build_portfolio_snapshot, user_holdings_query
from app.services.rebalancing import ai_rebalancing_suggestions, build_rebalancing_plan
from app.utils.utils import as_number, get_many_stock_data, get_stock_data

portfolio_bp = Blueprint("portfolio", __name__)


def _valid_email(email):
    return bool(email) and "@" in email and "." in email.split("@")[-1]


@portfolio_bp.route("/portfolio")
@jwt_required()
def portfolio_page():
    """
    Display user's portfolio with live prices and total valuation.
    """
    username = get_jwt_identity()
    snapshot = build_portfolio_snapshot(username)
    rebalancing_plan = build_rebalancing_plan(snapshot)
    return render_template(
        "portfolio.html",
        holdings=snapshot["holdings"],
        total_value=snapshot["total_value"],
        analytics=snapshot,
        rebalancing_plan=rebalancing_plan,
    )


@portfolio_bp.route("/api/portfolio", methods=["POST"])
@jwt_required()
def portfolio_api():
    """
    Add a buy transaction. Kept for compatibility with the existing form/API.
    """
    return portfolio_transaction()


@portfolio_bp.route("/api/portfolio/transaction", methods=["POST"])
@jwt_required()
def portfolio_transaction():
    """
    Record a buy or sell transaction and update the user's current holding.
    """
    try:
        data = request.get_json(silent=True) or {}
        ticker = data.get("ticker", "").strip().upper()
        side = data.get("side", "BUY").strip().upper()
        try:
            qty = float(data.get("quantity", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid ticker and positive quantity required"}), 400

        if not ticker or qty <= 0:
            return jsonify({"error": "Valid ticker and positive quantity required"}), 400
        if side not in ("BUY", "SELL"):
            return jsonify({"error": "Side must be BUY or SELL"}), 400

        price = _transaction_price(data, ticker)
        if price <= 0:
            return jsonify({"error": "Valid transaction price required"}), 400

        username = get_jwt_identity()
        holding = user_holdings_query(username).filter_by(ticker=ticker).first()

        realized_pnl = None
        if side == "BUY":
            if holding:
                current_cost = as_number(holding.average_cost, price)
                current_quantity = holding.quantity
                holding.quantity = round(current_quantity + qty, 6)
                holding.average_cost = round(
                    ((current_quantity * current_cost) + (qty * price)) / holding.quantity,
                    4,
                )
            else:
                holding = Holding(username=username, ticker=ticker, quantity=qty, average_cost=price)
                db.session.add(holding)
        else:
            if not holding or holding.quantity < qty:
                return jsonify({"error": f"Not enough {ticker} shares to sell"}), 400

            average_cost = as_number(holding.average_cost)
            if average_cost is not None:
                realized_pnl = round((price - average_cost) * qty, 2)

            holding.quantity = round(holding.quantity - qty, 6)
            if holding.quantity <= 0:
                db.session.delete(holding)

        db.session.add(Transaction(
            username=username,
            ticker=ticker,
            side=side,
            quantity=qty,
            price=price,
            total=round(qty * price, 2),
            realized_pnl=realized_pnl,
        ))
        create_notification(
            username,
            f"{side.title()} transaction recorded",
            f"{side.title()} {qty} share(s) of {ticker} at ${price:,.2f}.",
            category="transaction",
        )

        db.session.commit()
        return jsonify({
            "ok": True,
            "ticker": ticker,
            "side": side,
            "quantity": holding.quantity if side == "BUY" or (holding and holding.quantity > 0) else 0,
            "price": price,
            "realized_pnl": realized_pnl,
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Failed to record transaction", "details": str(e)}), 500


def _transaction_price(data, ticker):
    raw_price = data.get("price")
    try:
        if raw_price not in (None, ""):
            return round(float(raw_price), 4)
    except (TypeError, ValueError):
        return 0

    stock_data = get_stock_data(ticker)
    return round(as_number(stock_data.get("price"), 0.0), 4)


@portfolio_bp.route("/api/portfolio/delete", methods=["POST"])
@jwt_required()
def portfolio_delete():
    """
    Delete a holding from the user's portfolio.
    """
    try:
        data = request.get_json(silent=True) or {}
        ticker = data.get("ticker", "").strip().upper()

        if not ticker:
            return jsonify({"error": "Ticker required"}), 400

        username = get_jwt_identity()
        holding = user_holdings_query(username).filter_by(ticker=ticker).first()
        if not holding:
            return jsonify({"error": f"No record found for {ticker}"}), 404

        db.session.delete(holding)
        db.session.commit()
        return jsonify({"ok": True})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Failed to delete", "details": str(e)}), 500


@portfolio_bp.route("/transactions")
@jwt_required()
def transactions_page():
    username = get_jwt_identity()
    transactions = (
        Transaction.query
        .filter_by(username=username)
        .order_by(Transaction.created_at.desc())
        .limit(100)
        .all()
    )
    return render_template("transactions.html", transactions=transactions)


def _evaluate_alert(alert):
    stock_data = get_stock_data(alert.ticker)
    current_price = as_number(stock_data.get("price"))
    alert.last_checked_price = current_price

    if current_price is None or not alert.is_active:
        return False

    triggered = (
        current_price >= alert.target_price
        if alert.condition == "ABOVE"
        else current_price <= alert.target_price
    )

    if triggered:
        alert.is_active = False
        alert.triggered_at = datetime.utcnow()

    return triggered


@portfolio_bp.route("/alerts")
@jwt_required()
def alerts_page():
    username = get_jwt_identity()
    alerts = (
        PriceAlert.query
        .filter_by(username=username)
        .order_by(PriceAlert.created_at.desc())
        .all()
    )
    return render_template("alerts.html", alerts=alerts)


@portfolio_bp.route("/api/alerts", methods=["POST"])
@jwt_required()
def alerts_add():
    data = request.get_json(silent=True) or {}
    ticker = data.get("ticker", "").strip().upper()
    condition = data.get("condition", "ABOVE").strip().upper()

    try:
        target_price = float(data.get("target_price", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid target price required"}), 400

    if not ticker:
        return jsonify({"error": "Ticker required"}), 400
    if condition not in ("ABOVE", "BELOW"):
        return jsonify({"error": "Condition must be ABOVE or BELOW"}), 400
    if target_price <= 0:
        return jsonify({"error": "Target price must be greater than zero"}), 400

    alert = PriceAlert(
        username=get_jwt_identity(),
        ticker=ticker,
        condition=condition,
        target_price=target_price,
    )
    db.session.add(alert)
    create_notification(
        alert.username,
        "Price alert created",
        f"{alert.ticker} alert created for {alert.condition} ${alert.target_price:,.2f}.",
        category="alert",
    )
    db.session.commit()
    return jsonify({"ok": True, "id": alert.id})


@portfolio_bp.route("/api/alerts/delete", methods=["POST"])
@jwt_required()
def alerts_delete():
    data = request.get_json(silent=True) or {}
    alert_id = data.get("id")
    username = get_jwt_identity()
    alert = PriceAlert.query.filter_by(username=username, id=alert_id).first()

    if not alert:
        return jsonify({"error": "Alert not found"}), 404

    db.session.delete(alert)
    db.session.commit()
    return jsonify({"ok": True})


@portfolio_bp.route("/api/alerts/check", methods=["POST"])
@jwt_required()
def alerts_check():
    username = get_jwt_identity()
    triggered = process_active_alerts(username=username)
    return jsonify({"ok": True, "triggered": triggered})


@portfolio_bp.route("/report/portfolio.pdf")
@jwt_required()
def portfolio_report():
    """
    Generate and download a portfolio report as a PDF.
    Displays 'N/A' for missing prices but calculates totals correctly.
    """
    try:
        username = get_jwt_identity()
        holdings = user_holdings_query(username).order_by(Holding.ticker).all()
        total_value = 0.0
        items = []

        for h in holdings:
            try:
                data = get_stock_data(h.ticker)
            except Exception as e:
                print(f"[portfolio_report] Error fetching {h.ticker}: {e}")
                data = {"price": None}

            price = data.get("price")
            qty = h.quantity
            is_valid_price = isinstance(price, (float, int)) and price > 0

            if is_valid_price:
                value = round(price * qty, 2)
                total_value += value
                price_display = f"${price:,.2f}"
                value_display = f"${value:,.2f}"
            else:
                price_display = "N/A"
                value_display = "N/A"

            items.append((h.ticker, qty, price_display, value_display))

        buffer = BytesIO()
        c = canvas.Canvas(buffer, pagesize=letter)
        width, height = letter

        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, height - 40, "Financial Analyst Assistant - Portfolio Report")
        c.setFont("Helvetica", 10)
        c.drawString(40, height - 60, f"Generated: {datetime.utcnow():%Y-%m-%d %H:%M:%S UTC}")
        c.drawString(40, height - 75, f"Total Value: ${total_value:,.2f}")

        y = height - 110
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, y, "Ticker")
        c.drawString(140, y, "Quantity")
        c.drawString(240, y, "Price")
        c.drawString(340, y, "Value")

        y -= 18
        c.setFont("Helvetica", 10)
        for t, q, p_display, v_display in items:
            if y < 80:
                c.showPage()
                y = height - 60
            c.drawString(40, y, str(t))
            c.drawString(140, y, str(q))
            c.drawString(240, y, str(p_display))
            c.drawString(340, y, str(v_display))
            y -= 16

        c.showPage()
        c.save()
        buffer.seek(0)
        return send_file(
            buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name="portfolio_report.pdf",
        )

    except Exception as e:
        traceback.print_exc()
        return f"Failed to generate report: {e}", 500

def _portfolio_snapshot(username):
    return build_portfolio_snapshot(username)


def _json_safe_snapshot(snapshot):
    safe_snapshot = dict(snapshot)
    safe_snapshot["recent_transactions"] = [
        {
            "id": tx.id,
            "ticker": tx.ticker,
            "side": tx.side,
            "quantity": tx.quantity,
            "price": tx.price,
            "total": tx.total,
            "realized_pnl": tx.realized_pnl,
            "created_at": tx.created_at.isoformat(),
        }
        for tx in snapshot.get("recent_transactions", [])
    ]
    return safe_snapshot


@portfolio_bp.route("/api/portfolio/review", methods=["POST"])
@jwt_required()
def portfolio_review():
    username = get_jwt_identity()
    snapshot = _portfolio_snapshot(username)

    if not snapshot["holdings"]:
        return jsonify({"error": "Add at least one holding before requesting an AI review"}), 400

    from app.services.ai_module import ai_portfolio_review

    review = ai_portfolio_review(snapshot)
    create_notification(
        username,
        "AI portfolio review ready",
        "Your latest AI portfolio review has been generated.",
        category="ai",
    )
    db.session.commit()
    return jsonify({"review": review, "portfolio": _json_safe_snapshot(snapshot)})


@portfolio_bp.route("/api/portfolio/rebalance", methods=["POST"])
@jwt_required()
def portfolio_rebalance():
    username = get_jwt_identity()
    snapshot = _portfolio_snapshot(username)

    if not snapshot["holdings"]:
        return jsonify({"error": "Add at least one holding before requesting rebalancing suggestions"}), 400

    plan = build_rebalancing_plan(snapshot)
    analysis = ai_rebalancing_suggestions(snapshot, plan)
    create_notification(
        username,
        "Rebalancing suggestions ready",
        "A fresh portfolio rebalancing review has been generated.",
        category="ai",
    )
    db.session.commit()
    return jsonify({"ok": True, "plan": plan, "analysis": analysis})


@portfolio_bp.route("/watchlist")
@jwt_required()
def watchlist_page():
    username = get_jwt_identity()
    snapshot = build_portfolio_snapshot(username)
    items = (
        WatchlistItem.query
        .filter_by(username=username)
        .order_by(WatchlistItem.created_at.desc())
        .all()
    )

    quote_map = {item["ticker"]: item for item in get_many_stock_data([item.ticker for item in items])}
    enriched = []
    for item in items:
        stock_data = quote_map.get(item.ticker, {})
        enriched.append({
            "ticker": item.ticker,
            "company": stock_data.get("company", item.ticker),
            "price": stock_data.get("price", "N/A"),
            "change_pct": stock_data.get("change_pct", "N/A"),
            "pe_ratio": stock_data.get("pe_ratio", "N/A"),
            "beta": stock_data.get("beta", "N/A"),
            "sector": stock_data.get("sector", "N/A"),
            "data_source": stock_data.get("data_source", "N/A"),
            "cache_status": stock_data.get("cache_status", "fallback"),
            "is_stale": stock_data.get("is_stale", False),
            "last_refreshed_at": stock_data.get("last_refreshed_at"),
        })

    from app.services.ai_module import rank_watchlist_candidates

    ranking = rank_watchlist_candidates({
        "portfolio": snapshot,
        "watchlist": enriched,
    })

    return render_template("watchlist.html", watchlist=enriched, ranking=ranking)


@portfolio_bp.route("/api/watchlist/ranking")
@jwt_required()
def watchlist_ranking():
    username = get_jwt_identity()
    snapshot = build_portfolio_snapshot(username)
    items = WatchlistItem.query.filter_by(username=username).order_by(WatchlistItem.created_at.desc()).all()
    quote_map = {item["ticker"]: item for item in get_many_stock_data([item.ticker for item in items])}
    enriched = []
    for item in items:
        stock_data = quote_map.get(item.ticker, {})
        enriched.append({
            "ticker": item.ticker,
            "company": stock_data.get("company", item.ticker),
            "price": stock_data.get("price", "N/A"),
            "change_pct": stock_data.get("change_pct", "N/A"),
            "pe_ratio": stock_data.get("pe_ratio", "N/A"),
            "beta": stock_data.get("beta", "N/A"),
            "sector": stock_data.get("sector", "N/A"),
            "data_source": stock_data.get("data_source", "N/A"),
            "cache_status": stock_data.get("cache_status", "fallback"),
            "is_stale": stock_data.get("is_stale", False),
            "last_refreshed_at": stock_data.get("last_refreshed_at"),
        })

    from app.services.ai_module import rank_watchlist_candidates

    return jsonify({
        "ok": True,
        "ranking": rank_watchlist_candidates({
            "portfolio": snapshot,
            "watchlist": enriched,
        }),
    })


@portfolio_bp.route("/api/watchlist", methods=["POST"])
@jwt_required()
def watchlist_add():
    data = request.get_json(silent=True) or {}
    ticker = data.get("ticker", "").strip().upper()

    if not ticker:
        return jsonify({"error": "Ticker required"}), 400

    username = get_jwt_identity()
    existing = WatchlistItem.query.filter_by(username=username, ticker=ticker).first()
    if existing:
        return jsonify({"ok": True, "ticker": ticker, "message": "Already in watchlist"})

    db.session.add(WatchlistItem(username=username, ticker=ticker))
    create_notification(
        username,
        "Ticker added to watchlist",
        f"{ticker} was added to your watchlist.",
        category="watchlist",
    )
    db.session.commit()
    return jsonify({"ok": True, "ticker": ticker})


@portfolio_bp.route("/api/watchlist/delete", methods=["POST"])
@jwt_required()
def watchlist_delete():
    data = request.get_json(silent=True) or {}
    ticker = data.get("ticker", "").strip().upper()

    if not ticker:
        return jsonify({"error": "Ticker required"}), 400

    username = get_jwt_identity()
    item = WatchlistItem.query.filter_by(username=username, ticker=ticker).first()
    if not item:
        return jsonify({"error": f"{ticker} is not in your watchlist"}), 404

    db.session.delete(item)
    create_notification(
        username,
        "Ticker removed from watchlist",
        f"{ticker} was removed from your watchlist.",
        category="watchlist",
    )
    db.session.commit()
    return jsonify({"ok": True})


@portfolio_bp.route("/api/notifications/read", methods=["POST"])
@jwt_required()
def notifications_mark_read():
    data = request.get_json(silent=True) or {}
    notification_id = data.get("id")
    username = get_jwt_identity()

    if notification_id:
        notification = Notification.query.filter_by(username=username, id=notification_id).first()
        if not notification:
            return jsonify({"error": "Notification not found"}), 404
        notification.is_read = True
    else:
        (
            Notification.query
            .filter_by(username=username, is_read=False)
            .update({"is_read": True}, synchronize_session=False)
        )

    db.session.commit()
    return jsonify({"ok": True})


@portfolio_bp.route("/api/notification-preferences", methods=["POST"])
@jwt_required()
def notification_preferences_update():
    data = request.get_json(silent=True) or {}
    username = get_jwt_identity()
    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"error": "User not found"}), 404

    email = (data.get("email", "") or "").strip().lower()
    email_alerts = bool(data.get("email_alerts"))

    if email and not _valid_email(email):
        return jsonify({"error": "Enter a valid email address"}), 400

    user.email = email or None
    user.email_alerts = email_alerts
    db.session.commit()

    return jsonify({
        "ok": True,
        "email": user.email,
        "email_alerts": user.email_alerts,
    })
