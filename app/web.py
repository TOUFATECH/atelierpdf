"""Small helpers shared by the routes."""
from __future__ import annotations

import hashlib
import os
import secrets
import time
from functools import lru_cache
from typing import Optional

from flask import current_app, g, request, session
from markupsafe import Markup, escape

from .jobs import Owner


def cd():
    return current_app.extensions["cd"]


def owner(create: bool = False) -> Owner:
    v = session.get("v")
    if not v and create:
        v = secrets.token_urlsafe(18)
        session["v"] = v
    return Owner(getattr(g, "user", None), v or "")


def base_url() -> str:
    cfg = cd().cfg
    return cfg.SITE_URL or request.url_root.rstrip("/")


def absolute(path: str) -> str:
    return base_url() + path


@lru_cache(maxsize=64)
def _asset_version(path: str, mtime: float) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:10]


def asset(rel: str) -> str:
    """Address of a static file, with a fingerprint so browsers can cache it for a long time."""
    path = os.path.join(current_app.static_folder, rel)
    try:
        version = _asset_version(path, os.path.getmtime(path))
    except OSError:
        version = "0"
    return f"/static/{rel}?v={version}"


def filesize(n: Optional[int]) -> str:
    if n is None:
        return ""
    n = float(n)
    if n < 1000:
        return f"{int(n)} octets"
    for unit in ("Ko", "Mo", "Go"):
        n /= 1024.0
        if n < 1000 or unit == "Go":
            text = f"{n:.1f}".replace(".", ",") if n < 10 else f"{n:.0f}"
            return f"{text} {unit}"
    return ""


MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def date_fr(ts: Optional[int], with_time: bool = True) -> str:
    if not ts:
        return ""
    t = time.localtime(ts)
    day = "1er" if t.tm_mday == 1 else str(t.tm_mday)
    out = f"{day} {MONTHS[t.tm_mon - 1]} {t.tm_year}"
    return out + f" à {t.tm_hour:02d} h {t.tm_min:02d}" if with_time else out


def duration_fr(seconds: int) -> str:
    """90 -> « 90 secondes », 1800 -> « 30 minutes »."""
    if seconds < 120:
        return f"{seconds} secondes"
    minutes = round(seconds / 60)
    if minutes < 120:
        return f"{minutes} minutes"
    hours = round(minutes / 60)
    return f"{hours} heures"


class Ads:
    """Where advertising goes and what is put there, according to the current settings."""

    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def provider(self) -> str:
        return self.cfg.ADS_PROVIDER

    @property
    def preview(self) -> bool:
        return self.cfg.ADS_PREVIEW

    @property
    def enabled(self) -> bool:
        return self.cfg.ADS_PROVIDER != "none"

    @property
    def consent_mode(self) -> str:
        return self.cfg.ADS_CONSENT

    @property
    def external_consent(self) -> bool:
        return self.enabled and self.cfg.ADS_CONSENT == "external"

    @property
    def builtin_consent(self) -> bool:
        """The site's own banner is needed for advertising without a network window, and for
        audience measurement whenever no network window handles it."""
        if self.enabled:
            return self.cfg.ADS_CONSENT == "builtin"
        return bool(self.cfg.GA_ID)

    @property
    def allowed(self) -> bool:
        """Advertising tags are only sent to the browser once the visitor's choice permits it
        (or when the advertising network brings its own certified consent window)."""
        if not self.enabled:
            return False
        if self.consent_mode == "external":
            return True
        return request.cookies.get("cd_consent") == "1"

    def _file(self, name: str) -> str:
        path = os.path.join(self.cfg.ads_dir, name)
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return ""

    def has(self, slot: str) -> bool:
        if self.provider == "adsense":
            return bool(self.cfg.ADSENSE_CLIENT and self.cfg.ADSENSE_SLOTS.get(slot))
        if self.provider == "custom":
            return os.path.isfile(os.path.join(self.cfg.ads_dir, slot + ".html"))
        return False

    def slot(self, slot: str) -> Markup:
        if self.provider == "adsense":
            return Markup(
                '<ins class="adsbygoogle" data-ad-client="{}" data-ad-slot="{}" data-ad-format="auto" '
                'data-full-width-responsive="true"></ins>'
            ).format(self.cfg.ADSENSE_CLIENT, self.cfg.ADSENSE_SLOTS.get(slot, ""))
        if self.provider == "custom":
            return Markup(self._file(slot + ".html"))   # the site owner's own advertising code
        return Markup("")

    def head(self) -> Markup:
        if not self.allowed:
            return Markup("")
        if self.provider == "adsense" and self.cfg.ADSENSE_CLIENT:
            return Markup(
                '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={}" '
                'crossorigin="anonymous"></script>'
            ).format(self.cfg.ADSENSE_CLIENT)
        if self.provider == "custom":
            return Markup(self._file("head.html"))
        return Markup("")

    def txt(self) -> str:
        lines = [line.strip() for line in self.cfg.ADS_TXT.replace(";", "\n").splitlines() if line.strip()]
        extra = self._file("ads.txt").strip()
        if extra:
            lines += [line.strip() for line in extra.splitlines() if line.strip()]
        if self.provider == "adsense" and self.cfg.ADSENSE_CLIENT.startswith("ca-pub-"):
            own = f"google.com, {self.cfg.ADSENSE_CLIENT[3:]}, DIRECT, f08c47fec0942fa0"
            if own not in lines:
                lines.insert(0, own)
        return "\n".join(lines) + ("\n" if lines else "")


def todo(value: str, what: str) -> Markup:
    """A legal detail, or a visible reminder that the site owner still has to provide it."""
    if value:
        return escape(value)
    return Markup('<mark class="todo">[À compléter : {}]</mark>').format(what)
