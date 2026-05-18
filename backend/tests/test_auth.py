def test_register_login_me(client):
    r = client.post(
        "/api/auth/register",
        json={"email": "a@b.com", "password": "pass1234", "display_name": "Alice"},
    )
    assert r.status_code == 201
    data = r.json()
    assert data["user"]["email"] == "a@b.com"
    token = data["access_token"]

    # duplicate email → 409
    r2 = client.post(
        "/api/auth/register",
        json={"email": "a@b.com", "password": "pass1234", "display_name": "A"},
    )
    assert r2.status_code == 409

    # wrong password → 401
    r3 = client.post(
        "/api/auth/login",
        json={"email": "a@b.com", "password": "nope"},
    )
    assert r3.status_code == 401

    # right password → 200
    r4 = client.post(
        "/api/auth/login",
        json={"email": "a@b.com", "password": "pass1234"},
    )
    assert r4.status_code == 200

    # me requires token
    assert client.get("/api/auth/me").status_code == 401
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "a@b.com"


def test_password_validation(client):
    r = client.post(
        "/api/auth/register",
        json={"email": "x@y.com", "password": "short", "display_name": "X"},
    )
    assert r.status_code == 422
