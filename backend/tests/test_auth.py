from tests.conftest import make_user


def test_register_creates_user_without_exposing_password(client):
    res = client.post(
        "/api/auth/register", json={"email": "New@Example.com", "password": "longenough1"}
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "new@example.com"  # stored lowercase
    assert "password" not in body and "password_hash" not in body


def test_duplicate_email_is_rejected_case_insensitively(client):
    client.post("/api/auth/register", json={"email": "a@example.com", "password": "longenough1"})
    res = client.post(
        "/api/auth/register", json={"email": "A@example.com", "password": "longenough1"}
    )
    assert res.status_code == 409


def test_short_password_is_rejected(client):
    res = client.post("/api/auth/register", json={"email": "a@example.com", "password": "short"})
    assert res.status_code == 422


def test_login_with_correct_password_returns_token(client):
    client.post("/api/auth/register", json={"email": "a@example.com", "password": "longenough1"})
    res = client.post("/api/auth/login", json={"email": "a@example.com", "password": "longenough1"})
    assert res.status_code == 200
    assert res.json()["token_type"] == "bearer"
    assert res.json()["access_token"]


def test_wrong_password_and_unknown_email_look_identical(client):
    client.post("/api/auth/register", json={"email": "a@example.com", "password": "longenough1"})
    wrong_pw = client.post("/api/auth/login", json={"email": "a@example.com", "password": "nope"})
    no_user = client.post("/api/auth/login", json={"email": "who@example.com", "password": "nope"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_me_requires_a_valid_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_me_returns_the_logged_in_user(client):
    headers = make_user(client, email="me@example.com")
    res = client.get("/api/auth/me", headers=headers)
    assert res.status_code == 200
    assert res.json()["email"] == "me@example.com"
