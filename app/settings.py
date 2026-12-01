"""Settings the owner changes from the admin pages (advertising, audience measurement).
They are stored in the database and take precedence over the .env file."""
from __future__ import annotations

import re
from typing import Dict, Tuple

from .config import AD_SLOTS

CLIENT_RE = re.compile(r"^ca-pub-\d{10,20}$")
SLOT_RE = re.compile(r"^\d{6,20}$")
GA_RE = re.compile(r"^G-[A-Z0-9]{4,20}$")
ADS_TXT_RE = re.compile(r"^[A-Za-z0-9._-]+, ?[A-Za-z0-9._-]+, ?(DIRECT|RESELLER)(, ?[A-Za-z0-9]+)?$")
KEYS = ["ADS_PROVIDER", "ADSENSE_CLIENT", "GA_ID", "ADS_TXT"] + ["ADSENSE_SLOT_" + s.upper() for s in AD_SLOTS]


def apply(cfg, values: Dict[str, str]) -> None:
    if values.get("ADS_PROVIDER") in ("none", "adsense", "custom"):
        cfg.ADS_PROVIDER = values["ADS_PROVIDER"]
        cfg.ADS_CONSENT = cfg.ADS_CONSENT_FIXED or ("external" if cfg.ADS_PROVIDER == "adsense" else "builtin")
    if "ADSENSE_CLIENT" in values:
        cfg.ADSENSE_CLIENT = values["ADSENSE_CLIENT"]
    if "GA_ID" in values:
        cfg.GA_ID = values["GA_ID"]
    if "ADS_TXT" in values:
        cfg.ADS_TXT = values["ADS_TXT"]
    for slot in AD_SLOTS:
        key = "ADSENSE_SLOT_" + slot.upper()
        if key in values:
            cfg.ADSENSE_SLOTS[slot] = values[key]


def load(db, cfg) -> None:
    rows = db.all("SELECT key, value FROM settings WHERE key IN (%s)" % ",".join("?" * len(KEYS)), KEYS)
    apply(cfg, {r["key"]: r["value"] for r in rows})


def validate(form) -> Tuple[Dict[str, str], str]:
    """Clean what the owner typed; returns (values, error message)."""
    out: Dict[str, str] = {}
    provider = form.get("ADS_PROVIDER", "none")
    if provider not in ("none", "adsense", "custom"):
        return {}, "Choix de régie inconnu."
    out["ADS_PROVIDER"] = provider
    client = form.get("ADSENSE_CLIENT", "").strip()
    if client and not CLIENT_RE.match(client):
        return {}, "L'identifiant d'éditeur AdSense doit ressembler à ca-pub-1234567890123456."
    if provider == "adsense" and not client:
        return {}, "Indiquez votre identifiant d'éditeur AdSense (ca-pub-…)."
    out["ADSENSE_CLIENT"] = client
    for slot in AD_SLOTS:
        key = "ADSENSE_SLOT_" + slot.upper()
        value = form.get(key, "").strip()
        if value and not SLOT_RE.match(value):
            return {}, f"L'identifiant du bloc « {slot} » ne doit contenir que des chiffres."
        out[key] = value
    ga = form.get("GA_ID", "").strip().upper()
    if ga and not GA_RE.match(ga):
        return {}, "L'identifiant Google Analytics doit ressembler à G-AB12CD34EF."
    out["GA_ID"] = ga
    lines = [line.strip() for line in form.get("ADS_TXT", "").replace(";", "\n").splitlines() if line.strip()]
    for line in lines:
        if not ADS_TXT_RE.match(line):
            return {}, f"Ligne ads.txt non reconnue : « {line[:60]} »."
    out["ADS_TXT"] = "\n".join(lines)
    return out, ""


def save(db, cfg, values: Dict[str, str]) -> None:
    for key, value in values.items():
        db.run("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
    apply(cfg, values)
