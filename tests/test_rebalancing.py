from app.services.rebalancing import build_rebalancing_plan


def test_build_rebalancing_plan_flags_concentration():
    plan = build_rebalancing_plan({
        "total_value": 1000,
        "risk_label": "High",
        "largest_holding": {"ticker": "AAPL", "allocation_pct": 60},
        "holdings": [
            {"ticker": "AAPL", "sector": "Technology", "allocation_pct": 60, "value": 600, "beta": 1.2},
            {"ticker": "JNJ", "sector": "Healthcare", "allocation_pct": 25, "value": 250, "beta": 0.7},
            {"ticker": "XOM", "sector": "Energy", "allocation_pct": 15, "value": 150, "beta": 1.0},
        ],
        "sector_exposure": [
            {"sector": "Technology", "allocation_pct": 60},
            {"sector": "Healthcare", "allocation_pct": 25},
            {"sector": "Energy", "allocation_pct": 15},
        ],
    })

    assert plan["target_max_allocation"] == 40
    assert plan["suggestions"][0]["ticker"] == "AAPL"
    assert plan["suggestions"][0]["action"] == "Trim on strength"
    assert any("highly concentrated" in item["note"].lower() for item in plan["sector_notes"])


def test_portfolio_rebalance_endpoint_returns_plan_and_analysis(auth_client, seed_quote):
    seed_quote(ticker="AAPL", company="Apple", price=200, change_pct=1.5, pe_ratio=28, beta=1.1, sector="Technology")
    seed_quote(ticker="JNJ", company="Johnson & Johnson", price=150, change_pct=0.4, pe_ratio=18, beta=0.7, sector="Healthcare")

    auth_client.post("/api/portfolio/transaction", json={"ticker": "AAPL", "quantity": 3, "price": 200, "side": "BUY"})
    auth_client.post("/api/portfolio/transaction", json={"ticker": "JNJ", "quantity": 1, "price": 150, "side": "BUY"})

    response = auth_client.post("/api/portfolio/rebalance", json={})

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["plan"]["suggestions"]
    assert "AAPL" in payload["analysis"] or "Rebalancing suggestions are running in fallback mode." in payload["analysis"]
