"""Optional accounts: an e-mail address and a password, nothing else."""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from typing import Optional

from werkzeug.security import check_password_hash, generate_password_hash

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,24}$")
MIN_PASSWORD = 12
_DUMMY = generate_password_hash("mot de passe factice pour égaliser les temps de réponse")


class AccountError(Exception):
    pass


def clean_email(email: str) -> str:
    return (email or "").strip().lower()


def check_password_rules(password: str, email: str = "") -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Le mot de passe doit compter au moins {MIN_PASSWORD} caractères.")
    if len(password) > 200:
        raise AccountError("Le mot de passe est trop long (200 caractères au plus).")
    if email and password.lower() == email.lower():
        raise AccountError("Le mot de passe ne peut pas être votre adresse e-mail.")
    if len(set(password)) < 5:
        raise AccountError("Ce mot de passe est trop simple : variez davantage les caractères.")


def create_user(db, cfg, email: str, password: str):
    email = clean_email(email)
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise AccountError("Cette adresse e-mail n'est pas valide.")
    check_password_rules(password, email)
    if db.one("SELECT 1 FROM users WHERE email=?", (email,)):
        raise AccountError("Un compte existe déjà avec cette adresse. Connectez-vous, ou utilisez « Mot de passe oublié ».")
    now = int(time.time())
    uid = db.insert(
        "INSERT INTO users(email,pw_hash,keep_files,created_at,last_seen_at) VALUES(?,?,?,?,?)",
        (email, generate_password_hash(password), 1 if cfg.ACCOUNT_KEEP_FILES_DEFAULT else 0, now, now),
    )
    return db.one("SELECT * FROM users WHERE id=?", (uid,))


def authenticate(db, email: str, password: str):
    user = db.one("SELECT * FROM users WHERE email=?", (clean_email(email),))
    if user is None:
        check_password_hash(_DUMMY, password or "")   # same work whether or not the account exists
        return None
    return user if check_password_hash(user["pw_hash"], password or "") else None


def set_password(db, user_id: int, password: str) -> None:
    db.run("UPDATE users SET pw_hash=?, session_version=session_version+1 WHERE id=?", (generate_password_hash(password), user_id))
    db.run("DELETE FROM password_resets WHERE user_id=?", (user_id,))


def start_reset(db, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.run("DELETE FROM password_resets WHERE user_id=?", (user_id,))
    db.run(
        "INSERT INTO password_resets(token_hash,user_id,expires_at) VALUES(?,?,?)",
        (hashlib.sha256(token.encode()).hexdigest(), user_id, int(time.time()) + 3600),
    )
    return token


def reset_user(db, token: str) -> Optional[object]:
    row = db.one(
        "SELECT u.* FROM password_resets r JOIN users u ON u.id=r.user_id WHERE r.token_hash=? AND r.expires_at>?",
        (hashlib.sha256((token or "").encode()).hexdigest(), int(time.time())),
    )
    return row
