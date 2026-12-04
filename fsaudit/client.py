"""Small FamilySearch API client: read-only, polite, cached.

Authentication: the script never asks for your password. You log in at
familysearch.org in your browser and give the script your session token (the
`fssessionid` cookie). See README.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Optional

import requests

BASE = "https://www.familysearch.org"
FS_JSON = "application/x-fs-v1+json"
UA = "family-search-audit/1.0 (personal genealogy consistency checker)"


class AuthError(RuntimeError):
    pass


class FamilySearchClient:
    def __init__(self, token: Optional[str], cache_dir: str | Path = ".fscache",
                 delay: float = 0.4, offline: bool = False, max_age_hours: float = 24.0):
        self.token = (token or "").strip()
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.delay = delay
        self.offline = offline
        self.max_age = max_age_hours * 3600
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"
            self.session.cookies.set("fssessionid", self.token, domain=".familysearch.org")
        self._last = 0.0
        self.calls = 0
        self.cache_hits = 0

    # -- low level -------------------------------------------------------------------
    def _cache_path(self, key: str, ext: str = "json") -> Path:
        h = hashlib.sha1(key.encode()).hexdigest()[:20]
        return self.cache / f"{h}.{ext}"

    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def _request(self, url: str, accept: str, binary: bool = False) -> requests.Response:
        if not self.token:
            raise AuthError("No token. Set FS_TOKEN or use --token (see README).")
        for attempt in range(5):
            self._throttle()
            self.calls += 1
            r = self.session.get(url, headers={"Accept": accept}, timeout=60)
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", 10)))
                continue
            if r.status_code in (500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 401:
                raise AuthError("FamilySearch rejected the token (401). It has probably "
                                "expired: log in again in your browser and copy a fresh "
                                "fssessionid.")
            return r
        return r

    def get_json(self, path: str, accept: str = FS_JSON) -> Optional[dict[str, Any]]:
        """GET a JSON resource. Returns None for 204/404/403 (missing or restricted)."""
        url = path if path.startswith("http") else BASE + path
        cp = self._cache_path(url + accept)
        if cp.exists() and (self.offline or time.time() - cp.stat().st_mtime < self.max_age):
            self.cache_hits += 1
            data = json.loads(cp.read_text(encoding="utf-8"))
            return data or None
        if self.offline:
            return None
        r = self._request(url, accept)
        if r.status_code in (204, 403, 404, 410):
            cp.write_text("{}", encoding="utf-8")
            return None
        r.raise_for_status()
        data = r.json()
        cp.write_text(json.dumps(data), encoding="utf-8")
        return data

    def get_bytes(self, url: str, accept: str = "image/jpeg") -> Optional[bytes]:
        cp = self._cache_path(url, "bin")
        if cp.exists():
            self.cache_hits += 1
            return cp.read_bytes() or None
        if self.offline:
            return None
        r = self._request(url, accept, binary=True)
        if r.status_code != 200:
            cp.write_bytes(b"")
            return None
        cp.write_bytes(r.content)
        return r.content

    def get_text(self, url: str, accept: str = "application/xml") -> Optional[str]:
        b = self.get_bytes(url, accept)
        return b.decode("utf-8", "replace") if b else None

    # -- endpoints -------------------------------------------------------------------
    def current_user(self) -> Optional[dict]:
        return self.get_json("/platform/users/current")

    def person(self, pid: str) -> Optional[dict]:
        return self.get_json(f"/platform/tree/persons/{pid}")

    def parents(self, pid: str) -> Optional[dict]:
        return self.get_json(f"/platform/tree/persons/{pid}/parents")

    def spouses(self, pid: str) -> Optional[dict]:
        return self.get_json(f"/platform/tree/persons/{pid}/spouses")

    def children(self, pid: str) -> Optional[dict]:
        return self.get_json(f"/platform/tree/persons/{pid}/children")

    def sources(self, pid: str) -> Optional[dict]:
        return self.get_json(f"/platform/tree/persons/{pid}/sources")

    def persona(self, ark_id: str) -> Optional[dict]:
        return self.get_json(f"/platform/records/personas/{ark_id}")

    def record_hints(self, pid: str) -> Optional[dict]:
        return self.get_json(
            f"/platform/tree/persons/{pid}/matches?collection="
            "https://familysearch.org/platform/collections/records",
            accept="application/x-gedcomx-atom+json")


def load_token(cli_token: Optional[str]) -> Optional[str]:
    """Token order: --token, FS_TOKEN env var, .fstoken file in the working folder."""
    if cli_token:
        return cli_token
    if os.environ.get("FS_TOKEN"):
        return os.environ["FS_TOKEN"]
    f = Path(".fstoken")
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return None
