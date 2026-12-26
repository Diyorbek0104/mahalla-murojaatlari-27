import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(autouse=True)
def isolate_bootstrap_admin(monkeypatch):
    monkeypatch.delenv("BOOTSTRAP_RAIS_EMAIL", raising=False)
    monkeypatch.delenv("BOOTSTRAP_RAIS_PASSWORD", raising=False)


def _create_user(con, user_id, email, role, mahalla_id=None, password=None):
    con.execute(
        """INSERT INTO users(id,email,full_name,role,mahalla_id,password_hash,totp_enabled,created_at)
           VALUES(?,?,?,?,?,?,1,?)""",
        (user_id, email, email.split("@")[0], role, mahalla_id,
         main._password_hash(password) if password else None, int(time.time())),
    )
    if role in {"staff", "rais"}:
        secret = main._fernet().encrypt(b"JBSWY3DPEHPK3PXP").decode()
        con.execute("UPDATE users SET totp_secret=? WHERE id=?", (secret, user_id))


def test_api_enforces_mahalla_scope_and_resident_ownership(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(main, "COOKIE_SECURE", False)
    monkeypatch.setenv("APP_ENCRYPTION_KEY", "y9lQbA8bF5wN3X9cAkJ7T4pR2dV6mH1s8qE0uW3xYzA=")
    main.init_db()
    with main.db() as con:
        mahallas = con.execute("SELECT id,name FROM mahallas ORDER BY name").fetchall()
        first, second = mahallas[0]["id"], mahallas[1]["id"]
        _create_user(con, "staff-1", "staff@example.uz", "staff", first, "SafePassword#1")
        _create_user(con, "staff-2", "other@example.uz", "staff", second, "SafePassword#2")
        _create_user(con, "resident-1", "resident@example.uz", "resident")
        _create_user(con, "resident-2", "other-resident@example.uz", "resident")
        for cid, rid, mid in [
            ("complaint-1", "resident-1", first), ("complaint-2", "resident-2", second)
        ]:
            con.execute(
                """INSERT INTO complaints(id,reference,resident_id,mahalla_id,subject,category,
                   description,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (cid, f"MR-{cid}", rid, mid, "Murojaat mavzusi", "Yo‘l",
                 "Yetarlicha uzun murojaat matni.", int(time.time()), int(time.time())),
            )

    client = TestClient(main.app)
    login = client.post(
        "/api/auth/staff/login",
        json={"email": "staff@example.uz", "password": "SafePassword#1",
              "code": __import__("pyotp").TOTP("JBSWY3DPEHPK3PXP").now()},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert login.status_code == 200
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    own = client.get("/api/complaints/complaint-1")
    assert own.status_code == 200
    foreign = client.get("/api/complaints/complaint-2")
    assert foreign.status_code == 404
    denied = client.patch(
        "/api/complaints/complaint-2",
        json={"status": "closed", "staff_comment": "ruxsatsiz"},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert denied.status_code == 404


def test_password_only_citizen_login_is_denied(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setenv("APP_ENCRYPTION_KEY", "y9lQbA8bF5wN3X9cAkJ7T4pR2dV6mH1s8qE0uW3xYzA=")
    main.init_db()
    with main.db() as con:
        _create_user(con, "resident", "resident@example.uz", "resident", password="SafePassword#1")
        _create_user(con, "rais", "rais@example.uz", "rais", password="SafePassword#2")
    client = TestClient(main.app)
    response = client.post(
        "/api/auth/staff/login",
        json={"email": "resident@example.uz", "password": "SafePassword#1"},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert response.status_code == 401


def test_rais_cannot_change_own_role(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setenv("APP_ENCRYPTION_KEY", "y9lQbA8bF5wN3X9cAkJ7T4pR2dV6mH1s8qE0uW3xYzA=")
    main.init_db()
    with main.db() as con:
        _create_user(con, "rais", "rais@example.uz", "rais", password="SafePassword#2")
        con.execute("UPDATE users SET totp_enabled=1 WHERE id='rais'")
    client = TestClient(main.app)
    code = __import__("pyotp").TOTP("JBSWY3DPEHPK3PXP").now()
    login = client.post(
        "/api/auth/staff/login",
        json={"email": "rais@example.uz", "password": "SafePassword#2", "code": code},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert login.status_code == 200
    response = client.patch(
        "/api/admin/users/rais/role",
        json={"role": "staff"},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert response.status_code == 403


def test_fifth_failed_password_attempt_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    main.init_db()
    key = main._attempt_key("missing@example.uz", "testclient")
    for _ in range(5):
        main._record_failure(key)
    client = TestClient(main.app)
    response = client.post(
        "/api/auth/staff/login",
        json={"email": "missing@example.uz", "password": "WrongPassword#1"},
        headers={"Origin": main.FRONTEND_URL},
    )
    assert response.status_code == 429


def test_google_oauth_generates_pkce_and_rejects_mismatched_state(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
    main.init_db()
    client = TestClient(main.app)
    start = client.get("/api/auth/google/start", follow_redirects=False)
    assert start.status_code == 302
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["openid email profile"]
    state = query["state"][0]
    with main.db() as con:
        challenge = con.execute(
            "SELECT user_id,purpose FROM challenges WHERE token_hash=?", (main._hash(state),)
        ).fetchone()
    assert challenge["user_id"] is None
    assert "verifier" in challenge["purpose"]

    callback = client.get(
        "/api/auth/google/callback?code=not-a-real-code&state=wrong",
        follow_redirects=False,
    )
    assert callback.status_code == 307
    assert "auth_error=google_callback" in callback.headers["location"]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
