from app.models.models import User


def test_signup_creates_user_and_sets_auth_cookie(app, client):
    response = client.post("/signup", json={"username": "tester", "password": "password123", "email": "tester@example.com"})

    assert response.status_code == 200
    assert response.get_json()["message"] == "Account created"
    assert "access_token_cookie=" in response.headers.get("Set-Cookie", "")

    with app.app_context():
        user = User.query.filter_by(username="tester").first()
        assert user is not None
        assert user.email == "tester@example.com"


def test_login_rejects_invalid_password(client):
    client.post("/signup", json={"username": "tester", "password": "password123"})
    response = client.post("/login", json={"username": "tester", "password": "wrongpass"})

    assert response.status_code == 401
    assert response.get_json()["error"] == "Invalid username or password"


def test_protected_route_requires_auth(client):
    response = client.get("/api/protected")

    assert response.status_code == 401
    assert response.get_json()["error"] == "Authentication required"


def test_protected_route_works_after_signup(auth_client):
    response = auth_client.get("/api/protected")

    assert response.status_code == 200
    assert response.get_json()["user"] == "tester"
