from app.models.models import Notification, WatchlistItem
from app.services.ai_module import rank_watchlist_candidates


def test_watchlist_add_creates_item_and_notification(app, auth_client):
    response = auth_client.post("/api/watchlist", json={"ticker": "MSFT"})

    assert response.status_code == 200
    assert response.get_json()["ok"] is True

    with app.app_context():
        item = WatchlistItem.query.filter_by(username="tester", ticker="MSFT").first()
        notification = Notification.query.filter_by(username="tester", category="watchlist").first()
        assert item is not None
        assert notification is not None
        assert "added to your watchlist" in notification.message.lower()


def test_watchlist_ranking_endpoint_returns_ranked_candidates(auth_client, seed_quote):
    seed_quote(ticker="MSFT", company="Microsoft", price=420, change_pct=1.2, pe_ratio=35, beta=1.1, sector="Technology")
    seed_quote(ticker="JNJ", company="Johnson & Johnson", price=150, change_pct=0.4, pe_ratio=18, beta=0.7, sector="Healthcare")

    auth_client.post("/api/watchlist", json={"ticker": "MSFT"})
    auth_client.post("/api/watchlist", json={"ticker": "JNJ"})
    auth_client.post("/api/portfolio/transaction", json={"ticker": "AAPL", "quantity": 1, "price": 200, "side": "BUY"})

    response = auth_client.get("/api/watchlist/ranking")

    assert response.status_code == 200
    ranking = response.get_json()["ranking"]
    assert len(ranking) == 2
    assert ranking[0]["ticker"] == "JNJ"
    assert ranking[0]["score_label"] == "Strong research candidate"


def test_rank_watchlist_candidates_prefers_diversification():
    ranking = rank_watchlist_candidates({
        "portfolio": {
            "holdings": [{"ticker": "AAPL", "sector": "Technology"}],
        },
        "watchlist": [
            {
                "ticker": "MSFT",
                "company": "Microsoft",
                "sector": "Technology",
                "price": 420,
                "change_pct": 1.2,
                "pe_ratio": 35,
                "beta": 1.1,
            },
            {
                "ticker": "JNJ",
                "company": "Johnson & Johnson",
                "sector": "Healthcare",
                "price": 150,
                "change_pct": 0.4,
                "pe_ratio": 18,
                "beta": 0.7,
            },
        ],
    })

    assert ranking[0]["ticker"] == "JNJ"
    assert "diversification" in " ".join(ranking[0]["reasons"]).lower()
