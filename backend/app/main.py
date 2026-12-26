from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from email.message import EmailMessage
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

import bcrypt
import pyotp
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr, Field
import requests

load_dotenv()

ROOT = Path(__file__).resolve().parents[1]
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "data" / "mahalla.db")))
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
APP_ENV = os.getenv("APP_ENV", "development").lower()
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true" if APP_ENV == "production" else "false").lower() == "true"
if APP_ENV == "production" and not COOKIE_SECURE:
    raise RuntimeError("COOKIE_SECURE must be true when APP_ENV=production")
IDLE_SECONDS = int(os.getenv("SESSION_IDLE_MINUTES", "30")) * 60
ABSOLUTE_SECONDS = int(os.getenv("SESSION_ABSOLUTE_HOURS", "12")) * 3600
SESSION_COOKIE = "mahalla_session"
CHALLENGE_COOKIE = "mahalla_challenge"
STATUSES = {"review", "answered", "closed"}
COMMON_PASSWORDS = {
    "password123", "qwerty12345", "1234567890", "admin12345", "password1",
    "qwertyuiop", "letmein1234", "welcome1234", "iloveyou123", "1111111111",
}


def _fernet() -> Fernet:
    key = os.getenv("APP_ENCRYPTION_KEY", "")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError, binascii.Error) as exc:
        raise RuntimeError("APP_ENCRYPTION_KEY must be a valid Fernet key; see .env.example") from exc


def _utcnow() -> int:
    return int(time.time())


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _new_secret(size: int = 32) -> str:
    return secrets.token_urlsafe(size)


def _connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def db():
    connection = _connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS mahallas (
            id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, district TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            full_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('resident','staff','rais')),
            mahalla_id TEXT REFERENCES mahallas(id), password_hash TEXT,
            google_sub TEXT UNIQUE, totp_secret TEXT, totp_enabled INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL, last_seen INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS challenges (
            token_hash TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
            purpose TEXT NOT NULL, expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            attempt_key TEXT PRIMARY KEY, failures INTEGER NOT NULL, window_start INTEGER NOT NULL,
            blocked_until INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS backup_codes (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL, used_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS reset_tokens (
            token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at INTEGER NOT NULL, used_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS complaints (
            id TEXT PRIMARY KEY, reference TEXT NOT NULL UNIQUE, resident_id TEXT NOT NULL REFERENCES users(id),
            mahalla_id TEXT NOT NULL REFERENCES mahallas(id), subject TEXT NOT NULL, category TEXT NOT NULL,
            description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'review',
            staff_comment TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at INTEGER NOT NULL,
            actor_id TEXT, action TEXT NOT NULL, resource_type TEXT NOT NULL, resource_id TEXT,
            ip_address TEXT NOT NULL, outcome TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
            BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
            BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
        CREATE INDEX IF NOT EXISTS complaints_resident_idx ON complaints(resident_id, created_at);
        CREATE INDEX IF NOT EXISTS complaints_mahalla_idx ON complaints(mahalla_id, created_at);
        """)
        for name, district in [
            ("Bog‘bon", "Toshkent shahri"), ("Yangi hayot", "Toshkent shahri"),
            ("Navro‘z", "Toshkent shahri"), ("Gulzor", "Toshkent shahri"),
            ("Obod", "Toshkent shahri"), ("Mustaqillik", "Toshkent shahri"),
        ]:
            con.execute(
                "INSERT OR IGNORE INTO mahallas(id,name,district) VALUES(?,?,?)",
                (_hash(name)[:32], name, district),
            )
        admin_email = os.getenv("BOOTSTRAP_RAIS_EMAIL", "").strip().lower()
        admin_password = os.getenv("BOOTSTRAP_RAIS_PASSWORD", "")
        if admin_email and admin_password and not con.execute(
            "SELECT 1 FROM users WHERE role='rais'"
        ).fetchone():
            _validate_password(admin_password)
            admin_id = secrets.token_hex(16)
            con.execute(
                """INSERT INTO users(id,email,full_name,role,password_hash,created_at)
                   VALUES(?,?,?,'rais',?,?)""",
                (
                    admin_id, admin_email,
                    os.getenv("BOOTSTRAP_RAIS_NAME", "Mahalla raisi"),
                    _password_hash(admin_password), _utcnow(),
                ),
            )


def _audit(request: Request, actor_id: str | None, action: str, resource_type: str,
           resource_id: str | None = None, outcome: str = "success", details: dict | None = None) -> None:
    with db() as con:
        con.execute(
            """INSERT INTO audit_log(occurred_at,actor_id,action,resource_type,resource_id,
               ip_address,outcome,details) VALUES(?,?,?,?,?,?,?,?)""",
            (
                _utcnow(), actor_id, action, resource_type, resource_id,
                request.client.host if request.client else "unknown", outcome,
                json.dumps(details or {}, separators=(",", ":")),
            ),
        )


def _validate_password(password: str) -> None:
    if len(password) < 10:
        raise HTTPException(422, "Parol kamida 10 ta belgidan iborat bo‘lishi kerak.")
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(422, "Bcrypt paroli 72 baytdan oshmasligi kerak.")
    if password.strip().lower() in COMMON_PASSWORDS:
        raise HTTPException(422, "Bu parol keng tarqalgan; boshqa parol tanlang.")


def _password_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def _verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        bcrypt.checkpw(password.encode(), bcrypt.hashpw(b"dummy-password", bcrypt.gensalt(rounds=12)))
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def _cookie(response: Response, name: str, value: str, max_age: int, http_only: bool = True) -> None:
    response.set_cookie(
        name, value, max_age=max_age, httponly=http_only, secure=COOKIE_SECURE,
        samesite="lax", path="/",
    )


def _new_session(response: Response, user_id: str) -> None:
    raw = _new_secret()
    now = _utcnow()
    with db() as con:
        con.execute(
            "INSERT INTO sessions(token_hash,user_id,created_at,last_seen,expires_at) VALUES(?,?,?,?,?)",
            (_hash(raw), user_id, now, now, now + ABSOLUTE_SECONDS),
        )
    _cookie(response, SESSION_COOKIE, raw, ABSOLUTE_SECONDS)


def _attempt_key(email: str, ip: str) -> str:
    return _hash(f"{email.strip().lower()}|{ip}")


def _is_blocked(key: str) -> bool:
    with db() as con:
        row = con.execute("SELECT blocked_until FROM login_attempts WHERE attempt_key=?", (key,)).fetchone()
    return bool(row and row["blocked_until"] > _utcnow())


def _record_failure(key: str) -> None:
    now = _utcnow()
    with db() as con:
        row = con.execute("SELECT failures,window_start FROM login_attempts WHERE attempt_key=?", (key,)).fetchone()
        if not row or row["window_start"] < now - 900:
            failures, start = 1, now
        else:
            failures, start = row["failures"] + 1, row["window_start"]
        blocked_until = now + 900 if failures >= 5 else 0
        con.execute(
            """INSERT INTO login_attempts(attempt_key,failures,window_start,blocked_until)
               VALUES(?,?,?,?) ON CONFLICT(attempt_key) DO UPDATE SET
               failures=excluded.failures,window_start=excluded.window_start,blocked_until=excluded.blocked_until""",
            (key, failures, start, blocked_until),
        )


def _clear_failures(key: str) -> None:
    with db() as con:
        con.execute("DELETE FROM login_attempts WHERE attempt_key=?", (key,))


def _valid_totp(user: sqlite3.Row, code: str) -> bool:
    if user["totp_secret"]:
        secret = _fernet().decrypt(user["totp_secret"].encode()).decode()
        if pyotp.TOTP(secret).verify(code, valid_window=1):
            return True
    with db() as con:
        codes = con.execute(
            "SELECT id,code_hash FROM backup_codes WHERE user_id=? AND used_at IS NULL", (user["id"],)
        ).fetchall()
        for backup in codes:
            if hmac.compare_digest(_hash(code.upper()), backup["code_hash"]):
                con.execute("UPDATE backup_codes SET used_at=? WHERE id=? AND used_at IS NULL", (_utcnow(), backup["id"]))
                return True
    return False


def _send_reset_email(email: str, token: str) -> None:
    host = os.getenv("SMTP_HOST", "")
    if not host:
        return
    message = EmailMessage()
    message["Subject"] = "Mahalla portali — parolni tiklash"
    message["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USER", ""))
    message["To"] = email
    message.set_content(
        f"Parolni tiklash uchun 15 daqiqa ichida ushbu havolaga kiring:\n"
        f"{FRONTEND_URL}/reset-password?token={token}\n"
        "Agar so‘rov sizdan bo‘lmasa, xatni e’tiborsiz qoldiring."
    )
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=10) as smtp:
        smtp.starttls()
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(message)


class StaffLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=20)


class EnrollConfirm(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class ResetRequest(BaseModel):
    email: EmailStr


class ResetConsume(BaseModel):
    token: str = Field(min_length=20, max_length=256)
    password: str = Field(min_length=10, max_length=200)


class ComplaintCreate(BaseModel):
    subject: str = Field(min_length=5, max_length=160)
    category: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=10, max_length=5000)
    mahalla_id: str = Field(min_length=1, max_length=80)


class ComplaintUpdate(BaseModel):
    status: str
    staff_comment: str = Field(default="", max_length=2000)


class StaffCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=10, max_length=200)
    mahalla_id: str = Field(min_length=1, max_length=80)


class RoleChange(BaseModel):
    role: str


class UserStatus(BaseModel):
    active: bool


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Mahalla murojaatlari portali API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=[FRONTEND_URL], allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


def require_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != FRONTEND_URL:
        raise HTTPException(403, "So‘rov manbasi rad etildi.")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not origin:
        raise HTTPException(403, "Origin sarlavhasi talab qilinadi.")


def current_user(
    request: Request,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> dict:
    if not session_cookie:
        raise HTTPException(401, "Tizimga kiring.")
    now = _utcnow()
    with db() as con:
        session = con.execute(
            """SELECT s.*,u.id,u.email,u.full_name,u.role,u.mahalla_id,u.active,u.totp_enabled
               FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.token_hash=? AND s.revoked=0""",
            (_hash(session_cookie),),
        ).fetchone()
        if not session or not session["active"] or session["expires_at"] <= now \
                or session["last_seen"] < now - IDLE_SECONDS:
            if session:
                con.execute("UPDATE sessions SET revoked=1 WHERE token_hash=?", (_hash(session_cookie),))
            raise HTTPException(401, "Sessiya muddati tugagan. Qayta kiring.")
        con.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, _hash(session_cookie)))
    return dict(session)


User = Annotated[dict, Depends(current_user)]


def require_role(*roles: str):
    def checker(user: User) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, "Bu amal uchun ruxsatingiz yo‘q.")
        return user
    return checker


@app.get("/api/health")
def health():
    return {"ok": True, "service": "mahalla-portal-27"}


@app.get("/api/meta")
def metadata():
    with db() as con:
        mahallas = [dict(row) for row in con.execute("SELECT id,name,district FROM mahallas ORDER BY name")]
    return {
        "mahallas": mahallas,
        "google_enabled": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET")),
    }


@app.post("/api/auth/staff/login")
def staff_login(payload: StaffLogin, request: Request, response: Response):
    require_origin(request)
    email = str(payload.email).strip().lower()
    ip = request.client.host if request.client else "unknown"
    attempt = _attempt_key(email, ip)
    if _is_blocked(attempt):
        _audit(request, None, "login", "user", outcome="denied", details={"method": "password", "reason": "locked"})
        raise HTTPException(429, "Ko‘p xato urinish. 15 daqiqadan keyin urinib ko‘ring.")
    with db() as con:
        user = con.execute("SELECT * FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone()
    if not user or user["role"] not in {"staff", "rais"} or not user["active"] \
            or not _verify_password(payload.password, user["password_hash"]):
        _record_failure(attempt)
        _audit(request, user["id"] if user else None, "login", "user", outcome="failure", details={"method": "password"})
        raise HTTPException(401, "Email yoki parol noto‘g‘ri.")
    if not user["totp_enabled"]:
        secret = _fernet().encrypt(pyotp.random_base32().encode()).decode()
        challenge = _new_secret()
        with db() as con:
            con.execute("UPDATE users SET totp_secret=? WHERE id=?", (secret, user["id"]))
            con.execute("INSERT INTO challenges(token_hash,user_id,purpose,expires_at) VALUES(?,?,?,?)",
                        (_hash(challenge), user["id"], "enroll", _utcnow() + 600))
        _cookie(response, CHALLENGE_COOKIE, challenge, 600)
        raw_secret = _fernet().decrypt(secret.encode()).decode()
        uri = pyotp.TOTP(raw_secret).provisioning_uri(name=user["email"], issuer_name="Mahalla Portali")
        return {"setup_required": True, "otpauth_uri": uri, "secret": raw_secret}
    if not payload.code or not _valid_totp(user, payload.code):
        _record_failure(attempt)
        _audit(request, user["id"], "login", "user", outcome="failure", details={"method": "totp"})
        raise HTTPException(401, "TOTP yoki zaxira kod noto‘g‘ri.")
    _clear_failures(attempt)
    _new_session(response, user["id"])
    _audit(request, user["id"], "login", "user", outcome="success", details={"method": "password_totp"})
    return {"user": _public_user(dict(user))}


def _public_user(user: dict) -> dict:
    mahalla = None
    if user.get("mahalla_id"):
        with db() as con:
            row = con.execute("SELECT name FROM mahallas WHERE id=?", (user["mahalla_id"],)).fetchone()
            mahalla = row["name"] if row else None
    return {
        "id": user["id"], "email": user["email"], "full_name": user["full_name"],
        "role": user["role"], "mahalla_id": user.get("mahalla_id"), "mahalla": mahalla,
        "totp_enabled": bool(user.get("totp_enabled")),
    }


@app.post("/api/auth/2fa/enroll/confirm")
def enroll_confirm(payload: EnrollConfirm, request: Request, response: Response,
                   challenge_cookie: Annotated[str | None, Cookie(alias=CHALLENGE_COOKIE)] = None):
    require_origin(request)
    if not challenge_cookie:
        raise HTTPException(401, "Tasdiqlash bosqichi tugagan. Qayta kiring.")
    with db() as con:
        challenge = con.execute(
            """SELECT c.*,u.email,u.full_name,u.role,u.mahalla_id,u.totp_secret,u.active
               FROM challenges c JOIN users u ON u.id=c.user_id
               WHERE c.token_hash=? AND c.purpose='enroll' AND c.expires_at>? AND c.attempts<5""",
            (_hash(challenge_cookie), _utcnow()),
        ).fetchone()
        if not challenge or not challenge["active"] or not challenge["totp_secret"]:
            raise HTTPException(401, "Tasdiqlash bosqichi tugagan.")
        secret = _fernet().decrypt(challenge["totp_secret"].encode()).decode()
        if not pyotp.TOTP(secret).verify(payload.code, valid_window=1):
            con.execute("UPDATE challenges SET attempts=attempts+1 WHERE token_hash=?",
                        (_hash(challenge_cookie),))
            invalid_code = True
        else:
            invalid_code = False
            codes = [secrets.token_hex(5).upper() for _ in range(10)]
            for code in codes:
                con.execute("INSERT INTO backup_codes(id,user_id,code_hash) VALUES(?,?,?)",
                            (secrets.token_hex(16), challenge["user_id"], _hash(code)))
            con.execute("UPDATE users SET totp_enabled=1 WHERE id=?", (challenge["user_id"],))
            con.execute("DELETE FROM challenges WHERE token_hash=?", (_hash(challenge_cookie),))
    if invalid_code:
        _audit(request, challenge["user_id"], "totp_enroll", "user", outcome="failure")
        raise HTTPException(401, "Tasdiqlash kodi noto‘g‘ri.")
    response.delete_cookie(CHALLENGE_COOKIE, path="/")
    _new_session(response, challenge["user_id"])
    _clear_failures(_attempt_key(challenge["email"], request.client.host if request.client else "unknown"))
    _audit(request, challenge["user_id"], "totp_enroll", "user", outcome="success")
    user = {"id": challenge["user_id"], "email": challenge["email"], "full_name": challenge["full_name"],
            "role": challenge["role"], "mahalla_id": challenge["mahalla_id"], "totp_enabled": True}
    return {"user": _public_user(user), "backup_codes": codes}


@app.get("/api/auth/google/start")
def google_start(request: Request):
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", f"{BACKEND_URL}/api/auth/google/callback")
    if not client_id or not os.getenv("GOOGLE_CLIENT_SECRET"):
        raise HTTPException(503, "Google OAuth sozlanmagan. .env faylini tekshiring.")
    state, nonce, verifier = _new_secret(24), _new_secret(24), _new_secret(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with db() as con:
        con.execute("INSERT INTO challenges(token_hash,user_id,purpose,expires_at) VALUES(?,?,?,?)",
                    (_hash(state), None, "oauth:" + json.dumps({"nonce": nonce, "verifier": verifier}), _utcnow() + 600))
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    response = Response(status_code=302, headers={"Location": url})
    _cookie(response, "mahalla_oauth_state", state, 600)
    return response


@app.get("/api/auth/google/callback")
def google_callback(request: Request, response: Response, code: str | None = None,
                    state: str | None = None, error: str | None = None,
                    oauth_state: Annotated[str | None, Cookie(alias="mahalla_oauth_state")] = None):
    if error or not code or not state or not oauth_state or not hmac.compare_digest(state, oauth_state):
        _audit(request, None, "google_login", "user", outcome="failure", details={"reason": "state_or_callback"})
        return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_callback")
    with db() as con:
        challenge = con.execute(
            "SELECT * FROM challenges WHERE token_hash=? AND expires_at>?",
            (_hash(state), _utcnow()),
        ).fetchone()
        if not challenge or not challenge["purpose"].startswith("oauth:"):
            _audit(request, None, "google_login", "user", outcome="failure",
                   details={"reason": "state_not_found"})
            return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_state")
        details = json.loads(challenge["purpose"][6:])
        con.execute("DELETE FROM challenges WHERE token_hash=?", (_hash(state),))
    client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", f"{BACKEND_URL}/api/auth/google/callback")
    try:
        token_response = google_requests.Request()
        token_data = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code, "client_id": client_id, "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
                "redirect_uri": redirect_uri, "grant_type": "authorization_code",
                "code_verifier": details["verifier"],
            },
            timeout=10,
        )
        token_data.raise_for_status()
        id_claims = id_token.verify_oauth2_token(
            token_data.json()["id_token"], token_response, audience=client_id,
        )
        if id_claims.get("iss") not in {"accounts.google.com", "https://accounts.google.com"} \
                or id_claims.get("email_verified") is not True \
                or not hmac.compare_digest(str(id_claims.get("nonce", "")), details["nonce"]):
            raise ValueError("Google identity claims did not pass verification")
        email = str(id_claims["email"]).strip().lower()
        google_sub = str(id_claims["sub"])
    except (requests.RequestException, GoogleAuthError, ValueError, KeyError, TypeError):
        _audit(request, None, "google_login", "user", outcome="failure", details={"reason": "token_verification"})
        return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_token")
    with db() as con:
        user = con.execute("SELECT * FROM users WHERE google_sub=?", (google_sub,)).fetchone()
        if not user:
            user = con.execute("SELECT * FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone()
            if user and user["role"] != "resident":
                _audit(request, user["id"], "google_login", "user", outcome="denied",
                       details={"reason": "staff_google_forbidden"})
                return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_account")
            if user and user["google_sub"] and not hmac.compare_digest(user["google_sub"], google_sub):
                _audit(request, user["id"], "google_login", "user", outcome="denied",
                       details={"reason": "google_identity_mismatch"})
                return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_account")
            if not user:
                user_id = secrets.token_hex(16)
                con.execute(
                    """INSERT INTO users(id,email,full_name,role,google_sub,created_at)
                       VALUES(?,?,?,'resident',?,?)""",
                    (user_id, email, str(id_claims.get("name", "Fuqaro"))[:120], google_sub, _utcnow()),
                )
                user = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            else:
                con.execute("UPDATE users SET google_sub=? WHERE id=?", (google_sub, user["id"]))
        if user["role"] != "resident" or not user["active"]:
            _audit(request, user["id"], "google_login", "user", outcome="denied",
                   details={"reason": "inactive_or_nonresident"})
            return RedirectResponse(f"{FRONTEND_URL}/?auth_error=google_account")
    redirect = RedirectResponse(f"{FRONTEND_URL}/")
    # RedirectResponse owns the cookie headers; set a fresh server-side session there.
    raw = _new_secret()
    now = _utcnow()
    with db() as con:
        con.execute("INSERT INTO sessions(token_hash,user_id,created_at,last_seen,expires_at) VALUES(?,?,?,?,?)",
                    (_hash(raw), user["id"], now, now, now + ABSOLUTE_SECONDS))
    _cookie(redirect, SESSION_COOKIE, raw, ABSOLUTE_SECONDS)
    redirect.delete_cookie("mahalla_oauth_state", path="/")
    _audit(request, user["id"], "login", "user", outcome="success", details={"method": "google"})
    return redirect


@app.get("/api/auth/me")
def me(user: User):
    return {"user": _public_user(user)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, user: User,
           session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None):
    require_origin(request)
    with db() as con:
        con.execute("UPDATE sessions SET revoked=1 WHERE token_hash=?", (_hash(session_cookie or ""),))
    response.delete_cookie(SESSION_COOKIE, path="/")
    _audit(request, user["id"], "logout", "session")
    return {"ok": True}


@app.post("/api/auth/logout-all")
def logout_all(request: Request, response: Response, user: User):
    require_origin(request)
    with db() as con:
        con.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (user["id"],))
    response.delete_cookie(SESSION_COOKIE, path="/")
    _audit(request, user["id"], "logout_all", "session")
    return {"ok": True}


@app.post("/api/auth/password-reset/request")
def password_reset_request(payload: ResetRequest, request: Request):
    require_origin(request)
    email = str(payload.email).strip().lower()
    with db() as con:
        user = con.execute(
            "SELECT id,email,role FROM users WHERE email=? COLLATE NOCASE AND role IN ('staff','rais') AND active=1",
            (email,),
        ).fetchone()
        if user:
            token = _new_secret(32)
            con.execute("INSERT INTO reset_tokens(token_hash,user_id,expires_at) VALUES(?,?,?)",
                        (_hash(token), user["id"], _utcnow() + 900))
        else:
            token = None
    if token and user:
        try:
            _send_reset_email(user["email"], token)
        except (smtplib.SMTPException, OSError) as exc:
            logging.error("Password reset email delivery failed (%s)", type(exc).__name__)
    _audit(request, user["id"] if user else None, "password_reset_request", "user",
           outcome="success", details={"requested": True})
    return {"message": "Agar bu xodim akkaunti bo‘lsa, tiklash havolasi emailga yuborildi."}


@app.post("/api/auth/password-reset/consume")
def password_reset_consume(payload: ResetConsume, request: Request):
    require_origin(request)
    _validate_password(payload.password)
    with db() as con:
        token = con.execute(
            "SELECT * FROM reset_tokens WHERE token_hash=? AND used_at IS NULL AND expires_at>?",
            (_hash(payload.token), _utcnow()),
        ).fetchone()
        if not token:
            raise HTTPException(400, "Tiklash havolasi yaroqsiz yoki muddati tugagan.")
        con.execute("UPDATE reset_tokens SET used_at=? WHERE token_hash=?", (_utcnow(), _hash(payload.token)))
        con.execute("UPDATE users SET password_hash=? WHERE id=?", (_password_hash(payload.password), token["user_id"]))
        con.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (token["user_id"],))
    _audit(request, token["user_id"], "password_reset", "user")
    return {"ok": True}


def _complaint_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "reference": row["reference"], "subject": row["subject"],
        "category": row["category"], "description": row["description"],
        "mahalla_id": row["mahalla_id"], "mahalla": row["mahalla"],
        "resident_name": row["resident_name"], "status": row["status"],
        "staff_comment": row["staff_comment"], "created_at": row["created_at"],
    }


@app.get("/api/complaints")
def list_complaints(request: Request, user: User):
    with db() as con:
        base = """SELECT c.*,m.name AS mahalla,u.full_name AS resident_name FROM complaints c
                  JOIN mahallas m ON m.id=c.mahalla_id JOIN users u ON u.id=c.resident_id"""
        if user["role"] == "resident":
            rows = con.execute(base + " WHERE c.resident_id=? ORDER BY c.created_at DESC LIMIT 200",
                               (user["id"],)).fetchall()
        elif user["role"] == "staff":
            rows = con.execute(base + " WHERE c.mahalla_id=? ORDER BY c.created_at DESC LIMIT 200",
                               (user["mahalla_id"],)).fetchall() if user["mahalla_id"] else []
        elif user["role"] == "rais":
            rows = con.execute(base + " ORDER BY c.created_at DESC LIMIT 200").fetchall()
        else:
            raise HTTPException(403, "Ruxsat berilmadi.")
    return {"complaints": [_complaint_dict(row) for row in rows]}


@app.post("/api/complaints", status_code=201)
def create_complaint(payload: ComplaintCreate, request: Request, user: User):
    require_origin(request)
    if user["role"] != "resident":
        _audit(request, user["id"], "complaint_create", "complaint", outcome="denied")
        raise HTTPException(403, "Murojaatni faqat fuqaro yuborishi mumkin.")
    with db() as con:
        if not con.execute("SELECT 1 FROM mahallas WHERE id=?", (payload.mahalla_id,)).fetchone():
            raise HTTPException(422, "Mahalla topilmadi.")
        complaint_id = secrets.token_hex(16)
        reference = f"MR-{_utcnow()}-{secrets.randbelow(9000)+1000}"
        now = _utcnow()
        con.execute(
            """INSERT INTO complaints(id,reference,resident_id,mahalla_id,subject,category,
               description,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (complaint_id, reference, user["id"], payload.mahalla_id, payload.subject.strip(),
             payload.category.strip(), payload.description.strip(), now, now),
        )
    _audit(request, user["id"], "complaint_create", "complaint", complaint_id)
    return {"id": complaint_id, "reference": reference}


@app.get("/api/complaints/{complaint_id}")
def get_complaint(complaint_id: str, request: Request, user: User):
    with db() as con:
        row = con.execute(
            """SELECT c.*,m.name AS mahalla,u.full_name AS resident_name FROM complaints c
               JOIN mahallas m ON m.id=c.mahalla_id JOIN users u ON u.id=c.resident_id WHERE c.id=?""",
            (complaint_id,),
        ).fetchone()
    permitted = row and (
        user["role"] == "rais"
        or (user["role"] == "staff" and user["mahalla_id"] == row["mahalla_id"])
        or (user["role"] == "resident" and user["id"] == row["resident_id"])
    )
    if not permitted:
        _audit(request, user["id"], "complaint_read", "complaint", complaint_id, outcome="denied")
        raise HTTPException(404, "Murojaat topilmadi.")
    return _complaint_dict(row)


@app.patch("/api/complaints/{complaint_id}")
def update_complaint(complaint_id: str, payload: ComplaintUpdate, request: Request, user: User):
    require_origin(request)
    if user["role"] not in {"staff", "rais"}:
        _audit(request, user["id"], "complaint_update", "complaint", complaint_id, outcome="denied")
        raise HTTPException(403, "Murojaat holatini faqat mahalla xodimi yoki rais o‘zgartiradi.")
    if payload.status not in STATUSES:
        raise HTTPException(422, "Murojaat holati noto‘g‘ri.")
    with db() as con:
        row = con.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone()
        if not row or (user["role"] == "staff" and row["mahalla_id"] != user["mahalla_id"]):
            _audit(request, user["id"], "complaint_update", "complaint", complaint_id, outcome="denied")
            raise HTTPException(404, "Murojaat topilmadi.")
        con.execute(
            "UPDATE complaints SET status=?,staff_comment=?,updated_at=? WHERE id=?",
            (payload.status, payload.staff_comment.strip(), _utcnow(), complaint_id),
        )
    _audit(request, user["id"], "complaint_update", "complaint", complaint_id,
           details={"status": payload.status})
    return {"ok": True}


@app.get("/api/admin/users")
def admin_users(request: Request, user: Annotated[dict, Depends(require_role("rais"))]):
    with db() as con:
        rows = con.execute(
            """SELECT u.id,u.email,u.full_name,u.role,u.mahalla_id,u.active,u.totp_enabled,u.created_at,
               m.name AS mahalla FROM users u LEFT JOIN mahallas m ON m.id=u.mahalla_id
               ORDER BY u.created_at DESC LIMIT 500"""
        ).fetchall()
    return {"users": [dict(row) for row in rows]}


@app.post("/api/admin/staff", status_code=201)
def create_staff(payload: StaffCreate, request: Request,
                 user: Annotated[dict, Depends(require_role("rais"))]):
    require_origin(request)
    _validate_password(payload.password)
    with db() as con:
        if not con.execute("SELECT 1 FROM mahallas WHERE id=?", (payload.mahalla_id,)).fetchone():
            raise HTTPException(422, "Mahalla topilmadi.")
        if con.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (str(payload.email),)).fetchone():
            raise HTTPException(409, "Bu email bilan akkaunt mavjud.")
        staff_id = secrets.token_hex(16)
        con.execute(
            """INSERT INTO users(id,email,full_name,role,mahalla_id,password_hash,created_at)
               VALUES(?,?,?,'staff',?,?,?)""",
            (staff_id, str(payload.email).lower(), payload.full_name.strip(), payload.mahalla_id,
             _password_hash(payload.password), _utcnow()),
        )
    _audit(request, user["id"], "staff_create", "user", staff_id,
           details={"role": "staff", "mahalla_id": payload.mahalla_id})
    return {"id": staff_id, "message": "Xodim yaratildi. Birinchi kirishda TOTP sozlanadi."}


@app.patch("/api/admin/users/{target_id}/role")
def change_role(target_id: str, payload: RoleChange, request: Request,
                user: Annotated[dict, Depends(require_role("rais"))]):
    require_origin(request)
    if target_id == user["id"] or payload.role not in {"resident", "staff"}:
        _audit(request, user["id"], "role_change", "user", target_id, outcome="denied")
        raise HTTPException(403, "O‘z rolingizni yoki rais rolini o‘zgartirib bo‘lmaydi.")
    with db() as con:
        target = con.execute("SELECT * FROM users WHERE id=?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(404, "Foydalanuvchi topilmadi.")
        if target["role"] == "rais":
            raise HTTPException(403, "Rais rolini o‘zgartirib bo‘lmaydi.")
        if payload.role == "staff" and not target["password_hash"]:
            raise HTTPException(422, "Xodim roli uchun parol bilan xodim akkaunti yarating.")
        if payload.role == "resident":
            con.execute(
                """UPDATE users SET role=?,password_hash=NULL,totp_secret=NULL,totp_enabled=0
                   WHERE id=?""",
                (payload.role, target_id),
            )
            con.execute("DELETE FROM backup_codes WHERE user_id=?", (target_id,))
        else:
            con.execute("UPDATE users SET role=? WHERE id=?", (payload.role, target_id))
        con.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (target_id,))
    _audit(request, user["id"], "role_change", "user", target_id,
           details={"from": target["role"], "to": payload.role})
    return {"ok": True}


@app.get("/api/admin/audit")
def audit_events(request: Request, user: Annotated[dict, Depends(require_role("rais"))]):
    with db() as con:
        rows = con.execute(
            """SELECT a.id,a.occurred_at,a.actor_id,a.action,a.resource_type,a.resource_id,
               a.ip_address,a.outcome,a.details,u.email FROM audit_log a LEFT JOIN users u
               ON u.id=a.actor_id ORDER BY a.occurred_at DESC LIMIT 200"""
        ).fetchall()
    return {"events": [dict(row) for row in rows]}


@app.patch("/api/admin/users/{target_id}/status")
def update_user_status(target_id: str, payload: UserStatus, request: Request,
                       user: Annotated[dict, Depends(require_role("rais"))]):
    require_origin(request)
    if target_id == user["id"]:
        _audit(request, user["id"], "user_status", "user", target_id, outcome="denied")
        raise HTTPException(403, "O‘z akkauntingizni bloklay olmaysiz.")
    with db() as con:
        target = con.execute("SELECT id,role FROM users WHERE id=?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(404, "Foydalanuvchi topilmadi.")
        if target["role"] == "rais":
            raise HTTPException(403, "Rais akkauntini bloklab bo‘lmaydi.")
        con.execute("UPDATE users SET active=? WHERE id=?", (int(payload.active), target_id))
        if not payload.active:
            con.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (target_id,))
    _audit(request, user["id"], "user_status", "user", target_id,
           details={"active": payload.active})
    return {"ok": True}


@app.get("/api/admin/sessions")
def active_sessions(request: Request, user: Annotated[dict, Depends(require_role("rais"))]):
    with db() as con:
        rows = con.execute(
            """SELECT s.user_id,u.email,u.full_name,s.created_at,s.last_seen,s.expires_at
               FROM sessions s JOIN users u ON u.id=s.user_id
               WHERE s.revoked=0 AND s.expires_at>? AND s.last_seen>? AND u.active=1
               ORDER BY s.last_seen DESC LIMIT 300""",
            (_utcnow(), _utcnow() - IDLE_SECONDS),
        ).fetchall()
    return {"sessions": [dict(row) for row in rows]}


@app.get("/api/auth/google/enabled")
def google_enabled():
    return {"enabled": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))}


STATIC_DIR = ROOT / "static"
if STATIC_DIR.exists():
    assets_dir = STATIC_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        file_path = STATIC_DIR / full_path
        if full_path and file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
