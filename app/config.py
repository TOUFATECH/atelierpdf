"""Settings, all read from environment variables (see .env.example)."""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
from typing import Dict, List, Optional


def _s(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _i(name: str, default: int) -> int:
    try:
        return int(_s(name, str(default)))
    except ValueError:
        return default


def _b(name: str, default: bool) -> bool:
    v = _s(name, "1" if default else "0").lower()
    return v in ("1", "true", "yes", "oui", "on")


# languages offered for scanned documents: code -> (label, tesseract languages)
OCR_CHOICES = {
    "fra": ("Français", "fra+eng"),
    "eng": ("Anglais", "eng"),
    "spa": ("Espagnol", "spa+eng"),
    "deu": ("Allemand", "deu+eng"),
    "ita": ("Italien", "ita+eng"),
    "por": ("Portugais", "por+eng"),
    "ara": ("Arabe", "ara+fra"),
}

AD_SLOTS = ("haut", "outil", "contenu1", "contenu2", "lateral", "bas")


class Config:
    def __init__(self, **over):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.APP_ROOT = root
        # ---- identity
        self.SITE_NAME = _s("SITE_NAME", "AtelierPDF")
        self.SITE_URL = _s("SITE_URL").rstrip("/")            # e.g. https://convertirdoc.fr
        self.CONTACT_EMAIL = _s("CONTACT_EMAIL")
        # ---- storage
        self.DATA_DIR = os.path.abspath(_s("DATA_DIR", os.path.join(root, "var", "data")))
        self.JOBS_DIR = os.path.abspath(_s("JOBS_DIR", os.path.join(root, "var", "jobs")))
        # ---- limits
        self.MAX_FILE_MB = _i("MAX_FILE_MB", 100)
        self.MAX_PAGES = _i("MAX_PAGES", 200)
        self.JOB_TIMEOUT = _i("JOB_TIMEOUT", 300)
        self.JOB_WORKERS = _i("JOB_WORKERS", max(1, min(4, os.cpu_count() or 1)))
        self.JOB_MEMORY_MB = _i("JOB_MEMORY_MB", 4096)
        self.QUEUE_MAX = _i("QUEUE_MAX", 40)
        self.QUEUE_TIMEOUT = _i("QUEUE_TIMEOUT", 600)
        self.VISITOR_MAX_ACTIVE = _i("VISITOR_MAX_ACTIVE", 3)
        self.VISITOR_DAILY_MB = _i("VISITOR_DAILY_MB", 1024)   # per visitor or account, per 24 h (0 = off)
        self.RATE_JOBS_PER_HOUR = _i("RATE_JOBS_PER_HOUR", 120)  # per IP address (0 = off)
        # ---- how long converted files live
        self.ANON_KEEP_MINUTES = _i("ANON_KEEP_MINUTES", 30)
        self.LEAVE_GRACE_SECONDS = _i("LEAVE_GRACE_SECONDS", 90)
        # ---- accounts (optional for visitors)
        self.ACCOUNTS_ENABLED = _b("ACCOUNTS_ENABLED", True)
        self.ACCOUNT_QUOTA_MB = _i("ACCOUNT_QUOTA_MB", 1024)
        self.ACCOUNT_KEEP_DAYS = _i("ACCOUNT_KEEP_DAYS", 30)          # 0 = until the user deletes
        self.ACCOUNT_KEEP_FILES_DEFAULT = _b("ACCOUNT_KEEP_FILES_DEFAULT", True)
        self.ACCOUNT_HISTORY_DAYS = _i("ACCOUNT_HISTORY_DAYS", 365)
        self.ACCOUNT_INACTIVE_DAYS = _i("ACCOUNT_INACTIVE_DAYS", 730)
        # ---- ratings and comments left by visitors
        self.REVIEWS_ENABLED = _b("REVIEWS_ENABLED", True)
        self.REVIEWS_PUBLISH_DAYS = _i("REVIEWS_PUBLISH_DAYS", 7)       # a comment not read by then is not published
        self.REVIEWS_KEEP_DAYS = _i("REVIEWS_KEEP_DAYS", 1095)          # how long a rating or comment is kept
        self.REVIEWS_MIN_FOR_STARS = _i("REVIEWS_MIN_FOR_STARS", 5)     # ratings needed before search engines are told the average
        self.ADMIN_PASSWORD = _s("ADMIN_PASSWORD")                      # opens /gestion (comments to read, figures); empty = closed
        # ---- the owner's journal and visit counters (the confidentiality page states what is on)
        self.JOURNAL_ENABLED = _b("JOURNAL_ENABLED", True)              # one line per file sent: name, formats, result, device
        self.JOURNAL_IP = _b("JOURNAL_IP", True)                        # ...and the visitor's IP address
        self.JOURNAL_KEEP_DAYS = _i("JOURNAL_KEEP_DAYS", 90)
        self.VISITS_ENABLED = _b("VISITS_ENABLED", True)                # pages seen and visitors, counted without cookies
        self.GA_ID = _s("GA_ID")                                        # Google Analytics measurement id (G-XXXXXXXXXX)
        # ---- runtime
        self.JANITOR_SECONDS = float(_s("JANITOR_SECONDS", "5") or 5)   # how often deletions are carried out
        self.EMBEDDED_WORKER = _b("EMBEDDED_WORKER", True)
        # set to 1 only when conversions run in the separate container without network access
        # (deploy/docker-compose.yml does): the confidentiality page then says so
        self.WORKER_ISOLATED = _b("WORKER_ISOLATED", False)
        self.COOKIE_SECURE = _b("COOKIE_SECURE", True)
        self.TRUST_PROXY = _b("TRUST_PROXY", False)
        self.SECRET_KEY = _s("SECRET_KEY")
        # ---- e-mail (only used for "mot de passe oublié")
        self.SMTP_HOST = _s("SMTP_HOST")
        self.SMTP_PORT = _i("SMTP_PORT", 587)
        self.SMTP_USER = _s("SMTP_USER")
        self.SMTP_PASSWORD = _s("SMTP_PASSWORD")
        self.SMTP_FROM = _s("SMTP_FROM")
        # ---- advertising
        self.ADS_PROVIDER = _s("ADS_PROVIDER", "none").lower()        # none | adsense | custom
        self.ADS_CONSENT = _s("ADS_CONSENT").lower()                  # builtin | external (default depends on provider)
        self.ADS_PREVIEW = _b("ADS_PREVIEW", False)                   # show where the ads will be
        self.ADSENSE_CLIENT = _s("ADSENSE_CLIENT")                    # ca-pub-0000000000000000
        self.ADSENSE_SLOTS = {k: _s("ADSENSE_SLOT_" + k.upper()) for k in AD_SLOTS}
        self.ADS_TXT = _s("ADS_TXT")
        # ---- search engines
        self.GOOGLE_SITE_VERIFICATION = _s("GOOGLE_SITE_VERIFICATION")
        self.BING_SITE_VERIFICATION = _s("BING_SITE_VERIFICATION")
        self.NOINDEX = _b("NOINDEX", False)                           # keep a test site out of search engines
        # ---- legal notices (shown as "à compléter" while empty)
        self.LEGAL = {
            "publisher": _s("LEGAL_PUBLISHER"),          # name or company name
            "status": _s("LEGAL_STATUS"),                # legal form, share capital
            "address": _s("LEGAL_ADDRESS"),
            "registration": _s("LEGAL_REGISTRATION"),    # SIREN / SIRET, RCS
            "vat": _s("LEGAL_VAT"),
            "director": _s("LEGAL_DIRECTOR"),            # directeur de la publication
            "phone": _s("LEGAL_PHONE"),
            "host_name": _s("LEGAL_HOST_NAME"),
            "host_address": _s("LEGAL_HOST_ADDRESS"),
            "host_phone": _s("LEGAL_HOST_PHONE"),
            "host_country": _s("LEGAL_HOST_COUNTRY"),    # where the server is
            "dpo": _s("LEGAL_DPO"),
            "court": _s("LEGAL_COURT"),                  # competent courts, for the terms of use
        }
        self.LEGAL_LOGS_DAYS = _i("LEGAL_LOGS_DAYS", 0)   # how long the web server keeps access logs (0 = none)
        self.LEGAL_BACKUP_DAYS = _i("LEGAL_BACKUP_DAYS", 0)   # how long server backups are kept (0 = no backups)
        for k, v in over.items():
            setattr(self, k, v)
        if self.ADS_PROVIDER not in ("none", "adsense", "custom"):
            self.ADS_PROVIDER = "none"
        self.ADS_CONSENT_FIXED = self.ADS_CONSENT if self.ADS_CONSENT in ("builtin", "external") else ""
        if self.ADS_CONSENT not in ("builtin", "external"):
            # Google only serves ads in Europe through a Google-certified consent platform
            self.ADS_CONSENT = "external" if self.ADS_PROVIDER == "adsense" else "builtin"
        self._ocr: Optional[List[Dict[str, str]]] = None

    # ------------------------------------------------------------------ derived
    @property
    def max_file_bytes(self) -> int:
        return self.MAX_FILE_MB * 1024 * 1024

    @property
    def quota_bytes(self) -> int:
        return self.ACCOUNT_QUOTA_MB * 1024 * 1024

    @property
    def db_path(self) -> str:
        return os.path.join(self.DATA_DIR, "site.sqlite3")

    @property
    def files_dir(self) -> str:
        return os.path.join(self.DATA_DIR, "files")

    @property
    def ads_dir(self) -> str:
        return os.path.join(self.DATA_DIR, "ads")

    @property
    def smtp_ready(self) -> bool:
        return bool(self.SMTP_HOST and self.SMTP_FROM)

    @property
    def legal_missing(self) -> List[str]:
        need = ["publisher", "address", "director", "host_name", "host_address", "host_phone"]
        out = [k for k in need if not self.LEGAL.get(k)]
        if not self.CONTACT_EMAIL:
            out.append("contact_email")
        return out

    def ocr_languages(self) -> List[Dict[str, str]]:
        """Languages installed on this server, French first."""
        if self._ocr is None:
            installed = set()
            if shutil.which("tesseract"):
                try:
                    res = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10)
                    installed = {line.strip() for line in (res.stdout + res.stderr).splitlines()}
                except (OSError, subprocess.SubprocessError):
                    installed = set()
            self._ocr = [
                {"code": code, "label": label, "langs": langs}
                for code, (label, langs) in OCR_CHOICES.items()
                if all(part in installed for part in langs.split("+"))
            ]
        return self._ocr

    def ensure_dirs(self) -> None:
        for d in (self.DATA_DIR, self.files_dir, self.JOBS_DIR):
            os.makedirs(d, mode=0o700, exist_ok=True)

    def load_secret(self) -> str:
        """The key that signs session cookies: from the environment, or created once and kept."""
        if self.SECRET_KEY:
            return self.SECRET_KEY
        path = os.path.join(self.DATA_DIR, "secret.key")
        try:
            with open(path, encoding="ascii") as fh:
                key = fh.read().strip()
            if len(key) >= 32:
                return key
        except OSError:
            pass
        key = secrets.token_urlsafe(48)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(key)
        return key
