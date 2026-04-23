from app.extensions import db
from app.models.models import Holding, Notification, Transaction


def test_portfolio_transaction_creates_holding_transaction_and_notification(app, auth_client):
    response = auth_client.post(
        "/api/portfolio/transaction",
        json={"ticker": "AAPL", "quantity": 2, "price": 150, "side": "BUY"},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["ticker"] == "AAPL"

    with app.app_context():
        holding = Holding.query.filter_by(username="tester", ticker="AAPL").first()
        transaction = Transaction.query.filter_by(username="tester", ticker="AAPL").first()
        notification = Notification.query.filter_by(username="tester", category="transaction").first()

        assert holding is not None
        assert holding.quantity == 2
        assert transaction is not None
        assert transaction.total == 300
        assert notification is not None
        assert "transaction recorded" in notification.title.lower()


def test_notifications_can_be_marked_read(app, auth_client):
    auth_client.post("/api/watchlist", json={"ticker": "MSFT"})

    with app.app_context():
        notification = Notification.query.filter_by(username="tester", category="watchlist").first()
        assert notification is not None
        notification_id = notification.id

    response = auth_client.post("/api/notifications/read", json={"id": notification_id})

    assert response.status_code == 200
    assert response.get_json()["ok"] is True

    with app.app_context():
        updated = db.session.get(Notification, notification_id)
        assert updated.is_read is True


def test_mark_all_notifications_read(app, auth_client):
    auth_client.post("/api/watchlist", json={"ticker": "MSFT"})
    auth_client.post("/api/watchlist", json={"ticker": "NVDA"})

    response = auth_client.post("/api/notifications/read", json={})

    assert response.status_code == 200

    with app.app_context():
        unread = Notification.query.filter_by(username="tester", is_read=False).count()
        assert unread == 0


def test_notification_preferences_update_email_settings(app, auth_client):
    response = auth_client.post(
        "/api/notification-preferences",
        json={"email": "alerts@example.com", "email_alerts": True},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["email"] == "alerts@example.com"
    assert payload["email_alerts"] is True
