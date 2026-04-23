import os
import threading
import traceback
from datetime import datetime

from app.extensions import db
from app.models.models import PriceAlert, User
from app.services.emailer import send_email
from app.services.notifications import create_notification
from app.utils.utils import as_number, get_stock_data


def process_active_alerts(username=None):
    query = PriceAlert.query.filter_by(is_active=True)
    if username:
        query = query.filter_by(username=username)

    alerts = query.all()
    triggered = []

    for alert in alerts:
        try:
            stock_data = get_stock_data(alert.ticker)
            current_price = as_number(stock_data.get("price"))
            alert.last_checked_price = current_price

            if current_price is None:
                continue

            is_triggered = (
                current_price >= alert.target_price
                if alert.condition == "ABOVE"
                else current_price <= alert.target_price
            )

            if not is_triggered:
                continue

            alert.is_active = False
            triggered.append({
                "id": alert.id,
                "username": alert.username,
                "ticker": alert.ticker,
                "condition": alert.condition,
                "target_price": alert.target_price,
                "last_checked_price": current_price,
            })
            create_notification(
                alert.username,
                f"Alert triggered for {alert.ticker}",
                f"{alert.ticker} moved {alert.condition} ${alert.target_price:,.2f}. Last checked price: ${current_price:,.2f}.",
                category="alert",
            )
            user = User.query.filter_by(username=alert.username).first()
            if user and user.email and user.email_alerts:
                try:
                    send_email(
                        user.email,
                        f"AI Analyst Alert: {alert.ticker} {alert.condition} ${alert.target_price:,.2f}",
                        (
                            f"Your alert for {alert.ticker} was triggered.\n\n"
                            f"Condition: {alert.condition} ${alert.target_price:,.2f}\n"
                            f"Last checked price: ${current_price:,.2f}\n\n"
                            "Open the AI Analyst app to review your alert history, notifications, and portfolio context."
                        ),
                    )
                except Exception:
                    traceback.print_exc()
        except Exception:
            traceback.print_exc()

    triggered_ids = {item["id"] for item in triggered}
    if triggered_ids:
        for alert in alerts:
            if alert.id in triggered_ids and alert.triggered_at is None:
                alert.triggered_at = datetime.utcnow()

    db.session.commit()
    return triggered


def start_background_alert_worker(app):
    enabled = os.getenv("ENABLE_BACKGROUND_ALERTS", "true").strip().lower()
    if enabled not in ("1", "true", "yes", "on"):
        return

    if app.config.get("_alert_worker_started"):
        return

    interval = int(os.getenv("ALERT_CHECK_INTERVAL_SECONDS", "300"))
    stop_event = threading.Event()

    def runner():
        while not stop_event.wait(interval):
            with app.app_context():
                try:
                    process_active_alerts()
                except Exception:
                    traceback.print_exc()

    thread = threading.Thread(target=runner, name="alert-worker", daemon=True)
    thread.start()
    app.config["_alert_worker_started"] = True
    app.config["_alert_worker_stop_event"] = stop_event
