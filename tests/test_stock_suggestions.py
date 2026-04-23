def test_stock_suggestions_endpoint_returns_matches(client, seed_quote):
    seed_quote(ticker="MSFT", company="Microsoft", price=420, change_pct=1.2, pe_ratio=35, beta=1.1, sector="Technology")

    response = client.get("/api/stock-suggestions?q=ms")

    assert response.status_code == 200
    payload = response.get_json()
    assert "suggestions" in payload
    assert any(item["ticker"] == "MSFT" for item in payload["suggestions"])


def test_stock_suggestions_endpoint_uses_seeded_defaults(client):
    response = client.get("/api/stock-suggestions?q=nv")

    assert response.status_code == 200
    payload = response.get_json()
    assert any(item["ticker"] == "NVDA" for item in payload["suggestions"])
