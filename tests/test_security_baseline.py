import re


def _csrf_token(response):
    match = re.search(
        rb'<meta name="csrf-token" content="([^"]+)"',
        response.data,
    )
    assert match
    return match.group(1).decode()


def test_https_security_headers(app, client):
    app.config["ENABLE_HSTS"] = True
    response = client.get("/login", base_url="https://localhost")

    assert response.headers["Strict-Transport-Security"].startswith("max-age=")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_csrf_rejects_missing_token(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    response = client.post(
        "/login",
        data={"username": "admin001", "password": "000000"},
        base_url="https://localhost",
    )
    assert response.status_code == 400


def test_csrf_accepts_page_token(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    page = client.get("/login", base_url="https://localhost")
    response = client.post(
        "/login",
        data={
            "username": "admin001",
            "password": "000000",
            "csrf_token": _csrf_token(page),
        },
        headers={"Referer": "https://localhost/login"},
        base_url="https://localhost",
    )
    assert response.status_code == 302


def test_secure_session_cookie(app, client):
    app.config["SESSION_COOKIE_SECURE"] = True
    page = client.get("/login", base_url="https://localhost")
    response = client.post(
        "/login",
        data={
            "username": "admin001",
            "password": "000000",
            "csrf_token": _csrf_token(page),
        },
        headers={"Referer": "https://localhost/login"},
        base_url="https://localhost",
    )
    cookie = response.headers.get("Set-Cookie", "")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
