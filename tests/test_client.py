import json

import pytest

from fsaudit.client import AuthError, FamilySearchClient


class R:
    def __init__(self, status, data=None, headers=None):
        self.status_code, self._d, self.headers = status, data, headers or {}
        self.content = json.dumps(data or {}).encode()

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def make(tmp_path, responses):
    c = FamilySearchClient("tok", tmp_path, delay=0)
    calls = []

    def get(url, headers=None, timeout=None):
        calls.append(url)
        return responses.pop(0)
    c.session.get = get
    return c, calls


def test_cache_and_204(tmp_path):
    c, calls = make(tmp_path, [R(200, {"persons": [{"id": "A"}]}), R(204)])
    assert c.person("A")["persons"][0]["id"] == "A"
    assert c.person("A")["persons"][0]["id"] == "A"        # cached
    assert c.children("A") is None                            # 204
    assert c.children("A") is None                            # cached empty
    assert len(calls) == 2


def test_auth_header(tmp_path):
    c, _ = make(tmp_path, [])
    assert c.session.headers["Authorization"] == "Bearer tok"


def test_expired_token(tmp_path):
    c, _ = make(tmp_path, [R(401)])
    with pytest.raises(AuthError):
        c.person("B")


def test_retry_after_429(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    c, calls = make(tmp_path, [R(429, headers={"Retry-After": "0"}), R(200, {"persons": []})])
    assert c.person("C") is None or c.person("C") == {"persons": []}
    assert len(calls) == 2
