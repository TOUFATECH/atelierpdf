"""Counting visits without cookies.

Each page seen adds one to the hour's counter, with the kind of device. To count a visitor
once a day, a scrambled fingerprint of the address and browser is kept until the day ends,
then erased; it cannot be turned back into an address."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from typing import Dict, Tuple

from .journal import device_of, is_bot

ONLINE_SECONDS = 300


class Visits:
    def __init__(self, db):
        self.db = db
        self._lock = threading.Lock()
        self._online: Dict[str, Tuple[float, bool]] = {}
        self._salt = ("", "")

    def _salt_for(self, day: str) -> str:
        if self._salt[0] != day:
            row = self.db.one("SELECT value FROM settings WHERE key='visit_salt'")
            if row and row["value"].startswith(day + ":"):
                self._salt = (day, row["value"].split(":", 1)[1])
            else:
                salt = secrets.token_hex(16)
                self.db.run("INSERT OR REPLACE INTO settings(key,value) VALUES('visit_salt',?)", (f"{day}:{salt}",))
                self._salt = (day, salt)
        return self._salt[1]

    def record(self, ip: str, user_agent: str, signed_in: bool) -> None:
        if is_bot(user_agent):
            return
        t = time.localtime()
        day, hour = time.strftime("%Y-%m-%d", t), t.tm_hour
        device = device_of(user_agent)
        with self._lock:
            key = hashlib.sha256(f"{self._salt_for(day)}|{ip}|{user_agent}".encode()).hexdigest()[:24]
            first = self.db.run("INSERT OR IGNORE INTO visit_keys(day,key) VALUES(?,?)", (day, key)) == 1
            self.db.run(
                "INSERT INTO visits(day,hour,device,views,visitors) VALUES(?,?,?,1,?) "
                "ON CONFLICT(day,hour,device) DO UPDATE SET views=views+1, visitors=visitors+?",
                (day, hour, device, 1 if first else 0, 1 if first else 0),
            )
            now = time.time()
            self._online[key] = (now, signed_in)
            if len(self._online) > 5000:
                self._online = {k: v for k, v in self._online.items() if now - v[0] < ONLINE_SECONDS}

    def online(self) -> Tuple[int, int]:
        """People seen during the last five minutes, and how many of them are signed in."""
        now = time.time()
        with self._lock:
            live = [v for v in self._online.values() if now - v[0] < ONLINE_SECONDS]
        return len(live), sum(1 for v in live if v[1])
