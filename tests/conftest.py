import os
from datetime import datetime

import pytest

from app import create_app
from app.extensions import cache, db
from app.models.models import MarketQuote


@pytest.fixture
def app():
    os.environ["APP_ENV"] = "development"
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    os.environ["ENABLE_BACKGROUND_ALERTS"] = "false"
    os.environ["ALPHA_VANTAGE_API_KEY"] = ""
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["OPENAI_API_KEY"] = ""
    os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-0123456789"
    os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-for-pytest-0123456789"

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        db.drop_all()
        db.create_all()
        cache.clear()
        yield app
        db.session.remove()
        cache.clear()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_client(client):
    response = client.post("/signup", json={"username": "tester", "password": "password123"})
    assert response.status_code == 200
    return client


@pytest.fixture
def seed_quote(app):
    def _seed(
        ticker="AAPL",
        price=210.0,
        company="Apple Inc.",
        change_pct=1.5,
        pe_ratio=28.0,
        beta=1.1,
        sector="Technology",
        source="test-cache",
    ):
        with app.app_context():
            quote = MarketQuote.query.filter_by(ticker=ticker).first()
            if not quote:
                quote = MarketQuote(ticker=ticker)
                db.session.add(quote)

            quote.company = company
            quote.price = price
            quote.change_pct = change_pct
            quote.pe_ratio = pe_ratio
            quote.beta = beta
            quote.sector = sector
            quote.data_source = source
            quote.last_refreshed_at = datetime.utcnow()
            db.session.commit()
            cache.clear()
            return quote

    return _seed
