from unittest.mock import patch

from app.extensions import db
from app.models.models import Notification, PriceAlert, User
from app.services.alert_worker import process_active_alerts


def test_alert_creation_and_trigger_generates_notification(app, auth_client, seed_quote):
    seed_quote(ticker="AAPL", price=210, company="Apple", change_pct=1.5, pe_ratio=28, beta=1.1, sector="Technology")

    create_response = auth_client.post(
        "/api/alerts",
        json={"ticker": "AAPL", "condition": "ABOVE", "target_price": 200},
    )

    assert create_response.status_code == 200

    with app.app_context():
        alert = PriceAlert.query.filter_by(username="tester", ticker="AAPL", is_active=True).first()
        assert alert is not None
        alert_id = alert.id

        triggered = process_active_alerts(username="tester")
        assert len(triggered) == 1
        assert triggered[0]["ticker"] == "AAPL"

        updated = db.session.get(PriceAlert, alert_id)
        notification = (
            Notification.query
            .filter_by(username="tester", category="alert")
            .order_by(Notification.created_at.desc())
            .first()
        )

        assert updated.is_active is False
        assert updated.triggered_at is not None
        assert notification is not None
        assert "alert triggered" in notification.title.lower()


def test_alerts_check_endpoint_uses_shared_processing(auth_client, seed_quote):
    seed_quote(ticker="AAPL", price=210, company="Apple", change_pct=1.5, pe_ratio=28, beta=1.1, sector="Technology")
    auth_client.post("/api/alerts", json={"ticker": "AAPL", "condition": "ABOVE", "target_price": 200})

    response = auth_client.post("/api/alerts/check", json={})

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert len(payload["triggered"]) == 1
    assert payload["triggered"][0]["ticker"] == "AAPL"


def test_triggered_alert_sends_email_when_user_enabled(app, auth_client, seed_quote):
    seed_quote(ticker="AAPL", price=210, company="Apple", change_pct=1.5, pe_ratio=28, beta=1.1, sector="Technology")
    auth_client.post("/api/notification-preferences", json={"email": "alerts@example.com", "email_alerts": True})
    auth_client.post("/api/alerts", json={"ticker": "AAPL", "condition": "ABOVE", "target_price": 200})

    with app.app_context():
        user = User.query.filter_by(username="tester").first()
        assert user.email == "alerts@example.com"

        with patch("app.services.alert_worker.send_email", return_value=True) as mock_send:
            triggered = process_active_alerts(username="tester")

        assert len(triggered) == 1
        mock_send.assert_called_once()
        assert mock_send.call_args.args[0] == "alerts@example.com"
