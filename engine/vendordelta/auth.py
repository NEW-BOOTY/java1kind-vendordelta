# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""Authentication: PBKDF2-HMAC-SHA256 password hashing, hashed session tokens.

Passwords are never stored or logged. Session tokens are stored only as
SHA-256 hashes; the raw token exists only in the client's cookie.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

_PBKDF2_ROUNDS = 210_000
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SESSION_TTL_DAYS = 14


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        _algo, rounds, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def valid_email(email):
    return bool(_EMAIL_RE.match(email or ""))


def create_org_and_user(store, org_name, email, password):
    if not valid_email(email):
        return {"ok": False, "error": "invalid_email"}
    if len(password or "") < 10:
        return {"ok": False, "error": "password_too_short_min_10"}
    if store.query_one("SELECT id FROM users WHERE email=?", (email,)):
        return {"ok": False, "error": "email_already_registered"}
    ts = now_iso()
    cur = store.execute("INSERT INTO orgs (name, plan, created_at) VALUES (?,?,?)", (org_name, "free", ts))
    org_id = cur.lastrowid
    cur = store.execute(
        "INSERT INTO users (org_id,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
        (org_id, email, hash_password(password), "owner", ts))
    store.execute("INSERT INTO notification_prefs (org_id) VALUES (?)", (org_id,))
    store.audit(email, "org_created", f"org_id={org_id}", ts)
    return {"ok": True, "org_id": org_id, "user_id": cur.lastrowid}


def authenticate(store, email, password):
    user = store.query_one("SELECT * FROM users WHERE email=?", (email,))
    if not user or not verify_password(password, user["password_hash"]):
        return None
    return user


def create_session(store, user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS)).isoformat(timespec="seconds")
    store.execute("INSERT INTO sessions (token_hash,user_id,expires_at,created_at) VALUES (?,?,?,?)",
                  (token_hash, user_id, expires, now_iso()))
    return token


def user_for_token(store, token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = store.query_one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id"
        " WHERE s.token_hash=? AND s.expires_at>?",
        (token_hash, now_iso()))
    return row


def destroy_session(store, token):
    if token:
        store.execute("DELETE FROM sessions WHERE token_hash=?",
                      (hashlib.sha256(token.encode()).hexdigest(),))
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
