"""Request protections: same-site checks, form tokens, rate limits, response headers."""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from functools import wraps
from typing import Deque, Dict, Tuple
from urllib.parse import urlsplit

from flask import abort, current_app, g, jsonify, request, session


class RateLimiter:
    """Counts recent events per key, in memory only: nothing about visitors is written to disk."""

    def __init__(self) -> None:
        self._events: Dict[str, Deque[Tuple[float, int]]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, q: Deque[Tuple[float, int]], window: float, now: float) -> None:
        while q and now - q[0][0] > window:
            q.popleft()

    def total(self, key: str, window: float) -> int:
        now = time.time()
        with self._lock:
            q = self._events.get(key)
            if not q:
                return 0
            self._trim(q, window, now)
            return sum(c for _, c in q)

    def allow(self, key: str, limit: int, window: float, cost: int = 1) -> bool:
        """Record the event and say whether the key is still within its limit."""
        if limit <= 0:
            return True
        now = time.time()
        with self._lock:
            q = self._events[key]
            self._trim(q, window, now)
            if sum(c for _, c in q) + cost > limit:
                return False
            q.append((now, cost))
            return True

    def prune(self) -> None:
        """Forget idle keys: after an hour for those built on an address, a day for volume counters."""
        now = time.time()
        with self._lock:
            for key in list(self._events):
                q = self._events[key]
                limit = 86400 if key.startswith("vol:") else 3600   # "avis:", "admin:", "login:"… keys hold an address: one hour
                if not q or now - q[-1][0] > limit:
                    self._events.pop(key, None)


def client_ip() -> str:
    return request.remote_addr or "0.0.0.0"


def same_origin() -> bool:
    """True unless the browser says the request comes from another site."""
    site = request.headers.get("Sec-Fetch-Site")
    if site and site not in ("same-origin", "none"):
        return False
    origin = request.headers.get("Origin")
    if origin:
        return urlsplit(origin).netloc == request.host
    return True


def api_guard(view):
    """For the JSON endpoints: only our own pages can call them (a page of another site
    cannot add the custom header without a permission we never give)."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("X-Requested-With") != "convertirdoc" or not same_origin():
                return jsonify(error="Requête refusée. Rechargez la page et réessayez."), 403
        return view(*args, **kwargs)

    return wrapper


def csrf_token() -> str:
    token = session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        session["csrf"] = token
    return token


def check_form() -> None:
    """Every form posts back the token of the session that displayed it."""
    sent = request.form.get("csrf", "")
    expected = session.get("csrf", "")
    if not expected or not hmac.compare_digest(sent, expected) or not same_origin():
        abort(400, description="Ce formulaire a expiré. Rechargez la page et réessayez.")


def apply_headers(resp):
    cfg = current_app.config["CD"]
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if cfg.ADS_PROVIDER == "none" and not cfg.GA_ID:
        # nothing comes from another site: lock the page down completely
        csp = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
    elif cfg.ADS_PROVIDER == "none":
        # audience measurement only: Google's measurement script and its collection addresses
        csp = (
            "default-src 'self'; script-src 'self' https://www.googletagmanager.com; style-src 'self'; font-src 'self'; "
            "img-src 'self' data: https://*.google-analytics.com https://*.googletagmanager.com; "
            "connect-src 'self' https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
    else:
        # advertising networks load scripts, frames and pictures from many addresses of their own
        csp = "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    resp.headers.setdefault("Content-Security-Policy", csp)
    if getattr(g, "no_store", False) or request.path.startswith(("/api/", "/compte", "/gestion")):
        resp.headers["Cache-Control"] = "no-store"
    return resp
