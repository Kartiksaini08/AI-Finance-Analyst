import json
from datetime import datetime

from app.extensions import db
from app.models.models import Holding, MarketQuote, WatchlistItem


def test_stock_detail_page_renders_public_quote(app, client):
    with app.app_context():
        db.session.add(MarketQuote(
            ticker="AAPL",
            company="Apple Inc.",
            price=210.0,
            change_pct=1.5,
            pe_ratio=28.0,
            beta=1.1,
            sector="Technology",
            history_json=json.dumps([
                {"Date": "2026-04-18", "Close": 205.0},
                {"Date": "2026-04-19", "Close": 210.0},
            ]),
            data_source="test-cache",
            last_refreshed_at=datetime.utcnow(),
        ))
        db.session.commit()

    response = client.get("/stock/AAPL")

    assert response.status_code == 200
    assert b"Apple Inc." in response.data
    assert b"Price history" in response.data


def test_stock_detail_page_renders_user_context(app, auth_client, seed_quote):
    seed_quote(ticker="MSFT", company="Microsoft", price=420, change_pct=1.2, pe_ratio=35, beta=1.1, sector="Technology")
    auth_client.post("/api/watchlist", json={"ticker": "MSFT"})
    auth_client.post("/api/portfolio/transaction", json={"ticker": "MSFT", "quantity": 3, "price": 400, "side": "BUY"})

    response = auth_client.get("/stock/MSFT")

    assert response.status_code == 200
    assert b"Tracked" in response.data
    assert b"share(s)" in response.data
    assert b"Run AI analysis" in response.data
