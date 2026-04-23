from datetime import datetime, timedelta

from app.extensions import db
from app.models.models import MarketQuote
from app.utils import utils


def test_get_stock_data_uses_fresh_cached_quote(app):
    with app.app_context():
        db.session.add(MarketQuote(
            ticker="AAPL",
            company="Apple Inc.",
            price=210.0,
            change_pct=1.5,
            pe_ratio=28.0,
            beta=1.1,
            sector="Technology",
            data_source="test-cache",
            last_refreshed_at=datetime.utcnow(),
        ))
        db.session.commit()

        data = utils.get_stock_data("AAPL")

    assert data["price"] == 210.0
    assert data["cache_status"] == "fresh"
    assert data["is_stale"] is False
    assert data["quote_age_seconds"] is not None


def test_get_stock_data_returns_stale_cache_when_live_fetch_fails(app, monkeypatch):
    with app.app_context():
        db.session.add(MarketQuote(
            ticker="MSFT",
            company="Microsoft",
            price=420.0,
            change_pct=1.2,
            pe_ratio=35.0,
            beta=1.1,
            sector="Technology",
            data_source="test-cache",
            last_refreshed_at=datetime.utcnow() - timedelta(seconds=utils.MARKET_QUOTE_CACHE_SECONDS + 60),
        ))
        db.session.commit()

        monkeypatch.setattr(utils, "_fetch_stock_data_uncached", lambda ticker: utils._fallback_stock_data(ticker))
        data = utils.get_stock_data("MSFT")

    assert data["price"] == 420.0
    assert data["cache_status"] == "stale"
    assert data["is_stale"] is True
    assert "stale cache" in data["data_source"].lower()


def test_get_many_stock_data_preserves_order_and_uses_cached_rows(app):
    with app.app_context():
        db.session.add(MarketQuote(
            ticker="MSFT",
            company="Microsoft",
            price=420.0,
            change_pct=1.2,
            pe_ratio=35.0,
            beta=1.1,
            sector="Technology",
            data_source="test-cache",
            last_refreshed_at=datetime.utcnow(),
        ))
        db.session.add(MarketQuote(
            ticker="JNJ",
            company="Johnson & Johnson",
            price=150.0,
            change_pct=0.4,
            pe_ratio=18.0,
            beta=0.7,
            sector="Healthcare",
            data_source="test-cache",
            last_refreshed_at=datetime.utcnow(),
        ))
        db.session.commit()

        results = utils.get_many_stock_data(["JNJ", "MSFT"])

    assert [item["ticker"] for item in results] == ["JNJ", "MSFT"]
    assert all(item["cache_status"] == "fresh" for item in results)
