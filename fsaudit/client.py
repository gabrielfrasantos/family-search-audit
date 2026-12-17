"""Small FamilySearch API client: read-only, polite, cached.

Authentication: the script never asks for your password. You log in at
familysearch.org in your browser and give the script your session token (the
`fssessionid` cookie). See README.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Iterable
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import requests

BASE = "https://www.familysearch.org"
FS_JSON = "application/x-fs-v1+json"
UA = "family-search-audit/1.0 (personal genealogy consistency checker)"


class AuthError(RuntimeError):
    pass


class FamilySearchClient:
    def __init__(self, token: str | None, cache_dir: str | Path = ".fscache",
                 delay: float = 0.4, offline: bool = False, max_age_hours: float = 24.0,
                 refresh: bool = False, log: Callable[[str], None] = lambda _m: None,
                 refresh_ids: Iterable[str] = ()):
        self.token = (token or "").strip()
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.delay = delay
        self.offline = offline
        self.max_age = max_age_hours * 3600
        # --refresh: ignore what was cached *before* this run, but still reuse answers
        # fetched during it (the same person is asked for several times in one audit).
        self.refresh = refresh
        # --refresh-ids: fetch these people again (just edited), reuse the cache for the rest
        self.refresh_ids = {i.strip().upper() for i in refresh_ids if i.strip()}
        self._written: set[Path] = set()
        self.log = log
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})
        self.set_token(self.token)
        self._last = 0.0
        self.calls = 0
        self.cache_hits = 0

    def set_token(self, token: str) -> None:
        """Use a new session token (e.g. after the old one expired mid-run)."""
        self.token = (token or "").strip()
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"
            self.session.cookies.set("fssessionid", self.token, domain=".familysearch.org")

    # -- low level -------------------------------------------------------------------
    def _fresh(self, cp: Path, url: str = "") -> bool:
        if not cp.exists():
            return False
        if self.offline or cp in self._written:
            return True
        if self.refresh or (url and any(f"/{i}/" in url + "/" or url.endswith(f"/{i}")
                                        for i in self.refresh_ids)):
            return False
        return time.time() - cp.stat().st_mtime < self.max_age

    def _store(self, cp: Path, data: bytes) -> None:
        """Atomic write: an interrupted run must never leave a half-written cache file."""
        tmp = cp.with_suffix(cp.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, cp)
        self._written.add(cp)

    def _cache_path(self, key: str, ext: str = "json") -> Path:
        h = hashlib.sha1(key.encode()).hexdigest()[:20]
        return self.cache / f"{h}.{ext}"

    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def _request(self, url: str, accept: str, binary: bool = False,
                 allow_redirects: bool = True) -> requests.Response:
        if not self.token:
            raise AuthError("No token. Set FS_TOKEN or use --token (see README).")
        attempts = 6
        for attempt in range(attempts):
            self._throttle()
            self.calls += 1
            try:
                r = self.session.get(url, headers={"Accept": accept}, timeout=60,
                                     allow_redirects=allow_redirects)
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt == attempts - 1:
                    raise
                wait = min(120, 5 * 2 ** attempt)
                self.log(f"    network problem ({type(e).__name__}); retrying in {wait}s "
                         f"(attempt {attempt + 2}/{attempts})")
                time.sleep(wait)
                continue
            if r.status_code == 429 and attempt < attempts - 1:
                wait = _retry_after(r.headers.get("Retry-After"), 10)
                self.log(f"    FamilySearch asks to slow down (429); waiting {wait:.0f}s")
                time.sleep(wait)
                continue
            if r.status_code in (500, 502, 503, 504) and attempt < attempts - 1:
                wait = min(120, 2 ** (attempt + 1))
                self.log(f"    server error {r.status_code}; retrying in {wait}s")
                time.sleep(wait)
                continue
            if r.status_code == 401:
                raise AuthError("FamilySearch rejected the token (401). It has probably "
                                "expired: log in again in your browser and copy a fresh "
                                "fssessionid.")
            return r
        return r

    def get_json(self, path: str, accept: str = FS_JSON) -> dict[str, Any] | None:
        """GET a JSON resource. Returns None for 204/404/403 (missing or restricted)."""
        url = path if path.startswith("http") else BASE + path
        cp = self._cache_path(url + accept)
        if self._fresh(cp, url):
            try:
                data = json.loads(cp.read_text(encoding="utf-8"))
                self.cache_hits += 1
                return data or None
            except (OSError, ValueError):
                pass       # unreadable cache entry: fetch again
        if self.offline:
            return None
        r = self._request(url, accept)
        if r.status_code in (204, 403, 404, 410):
            self._store(cp, b"{}")
            return None
        r.raise_for_status()
        if not (r.content or b"").strip():        # 200 with an empty body = nothing there
            self._store(cp, b"{}")
            return None
        try:
            data = r.json()
        except ValueError as e:                   # not cached: may be a passing glitch
            raise RuntimeError(f"FamilySearch answered {url} with something that is not "
                               f"JSON (HTTP {r.status_code})") from e
        self._store(cp, json.dumps(data).encode("utf-8"))
        return data

    def get_bytes(self, url: str, accept: str = "image/jpeg") -> bytes | None:
        """Binary resources (images, tiles) do not change: cached without expiry.
        Only permanent refusals are cached as empty; transient failures are retried next time."""
        cp = self._cache_path(url, "bin")
        if cp.exists() and (not self.refresh or self.offline or cp in self._written):
            self.cache_hits += 1
            return cp.read_bytes() or None
        if self.offline:
            return None
        r = self._request(url, accept, binary=True)
        if r.status_code != 200:
            if r.status_code in (204, 403, 404, 410):
                self._store(cp, b"")
            return None
        self._store(cp, r.content)
        return r.content

    def get_text(self, url: str, accept: str = "application/xml") -> str | None:
        b = self.get_bytes(url, accept)
        return b.decode("utf-8", "replace") if b else None

    # -- endpoints -------------------------------------------------------------------
    def current_user(self) -> dict | None:
        return self.get_json("/platform/users/current")

    def person(self, pid: str) -> dict | None:
        return self.get_json(f"/platform/tree/persons/{pid}")

    def parents(self, pid: str) -> dict | None:
        return self.get_json(f"/platform/tree/persons/{pid}/parents")

    def spouses(self, pid: str) -> dict | None:
        return self.get_json(f"/platform/tree/persons/{pid}/spouses")

    def children(self, pid: str) -> dict | None:
        return self.get_json(f"/platform/tree/persons/{pid}/children")

    def sources(self, pid: str) -> dict | None:
        return self.get_json(f"/platform/tree/persons/{pid}/sources")

    def persona(self, ark_id: str) -> dict | None:
        return self.get_json(f"/platform/records/personas/{ark_id}")

    def tree_user_id(self) -> str | None:
        if not hasattr(self, "_tree_uid"):
            me = self.current_user() or {}
            u = (me.get("users") or [{}])[0]
            self._tree_uid = u.get("treeUserId") or u.get("id")
        return self._tree_uid

    def preferred_parents_rel(self, pid: str) -> str | None:
        """Id of the child-and-parents relationship the user marked as preferred for pid,
        or None when none is set (or it cannot be read). The API answers with a Location
        header pointing at the relationship."""
        uid = self.tree_user_id()
        if not uid:
            return None
        url = f"{BASE}/platform/tree/users/{uid}/preferred-parent-relationships/{pid}"
        cp = self._cache_path(url + "#preferred")
        if self._fresh(cp):
            try:
                self.cache_hits += 1
                return json.loads(cp.read_text(encoding="utf-8")).get("id")
            except (OSError, ValueError):
                pass
        if self.offline:
            return None
        r = self._request(url, FS_JSON, allow_redirects=False)
        rid = None
        for h in ("Location", "Content-Location", "X-Entity-Id"):
            m = re.search(r"child-and-parents-relationships/([^/?#]+)", r.headers.get(h, "") or "")
            if m:
                rid = m.group(1)
                break
        if not rid and r.status_code == 200 and (r.content or b"").strip():
            try:
                rels = r.json().get("childAndParentsRelationships") or []
                rid = rels[0].get("id") if rels else None
            except (ValueError, AttributeError):
                rid = None
        if r.status_code < 500:
            self._store(cp, json.dumps({"id": rid}).encode("utf-8"))
        return rid

    def record_hints(self, pid: str) -> dict | None:
        return self.get_json(
            f"/platform/tree/persons/{pid}/matches?collection="
            "https://familysearch.org/platform/collections/records",
            accept="application/x-gedcomx-atom+json")


def _retry_after(value: str | None, default: float) -> float:
    """Retry-After is either seconds or an HTTP date."""
    if not value:
        return default
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except Exception:
        return default


def load_token(cli_token: str | None) -> str | None:
    """Token order: --token, FS_TOKEN env var, .fstoken file in the working folder."""
    if cli_token:
        return cli_token
    if os.environ.get("FS_TOKEN"):
        return os.environ["FS_TOKEN"]
    f = Path(".fstoken")
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return None
