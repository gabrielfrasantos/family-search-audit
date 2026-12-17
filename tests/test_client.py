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

    def get(url, headers=None, timeout=None, **kw):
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
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    c, calls = make(tmp_path, [R(429, headers={"Retry-After": "7"}), R(200, {"persons": [{"id": "C"}]})])
    assert c.person("C") == {"persons": [{"id": "C"}]}      # answer after the retry
    assert len(calls) == 2 and 7.0 in waits                  # waited what the server asked


def test_retry_after_http_date(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    c, calls = make(tmp_path, [R(429, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}),
                               R(200, {"persons": []})])
    c.person("D")
    assert len(calls) == 2 and 0.0 in waits                  # date in the past: no crash, no wait


def test_network_error_is_retried(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr("time.sleep", lambda s: None)
    c, calls = make(tmp_path, [])
    answers = [requests.ConnectionError("reset"), R(200, {"persons": [{"id": "E"}]})]

    def get(url, headers=None, timeout=None, **kw):
        calls.append(url)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    c.session.get = get
    assert c.person("E")["persons"][0]["id"] == "E" and len(calls) == 2


def test_empty_200_body(tmp_path):
    r = R(200)
    r.content = b""
    c, _ = make(tmp_path, [r])
    assert c.person("F") is None


def test_refresh_reuses_answers_within_the_run(tmp_path):
    c, calls = make(tmp_path, [R(200, {"persons": [{"id": "G"}]})])
    c.person("G")
    c2 = FamilySearchClient("tok", tmp_path, delay=0, refresh=True)
    answers = [R(200, {"persons": [{"id": "G2"}]})]
    seen = []
    c2.session.get = lambda url, headers=None, timeout=None, **kw: (seen.append(url), answers.pop(0))[1]
    assert c2.person("G")["persons"][0]["id"] == "G2"       # old cache ignored
    assert c2.person("G")["persons"][0]["id"] == "G2" and len(seen) == 1   # reused in-run


def test_preferred_parents_from_location_header(tmp_path):
    loc = "https://www.familysearch.org/platform/tree/child-and-parents-relationships/FAKE-ABC"
    c, calls = make(tmp_path, [R(200, {"users": [{"id": "cis.X", "treeUserId": "U1"}]}),
                               R(303, headers={"Location": loc}), R(204)])
    assert c.preferred_parents_rel("FAKE-111") == "FAKE-ABC"
    assert "/users/U1/preferred-parent-relationships/FAKE-111" in calls[1]
    assert c.preferred_parents_rel("FAKE-111") == "FAKE-ABC" and len(calls) == 2   # cached
    assert c.preferred_parents_rel("FAKE-222") is None                              # none set


def test_refresh_ids_fetches_only_those_people_again(tmp_path):
    c, _ = make(tmp_path, [R(200, {"persons": [{"id": "A"}]}), R(200, {"persons": [{"id": "B"}]})])
    c.person("A"), c.person("B")
    c2 = FamilySearchClient("tok", tmp_path, delay=0, refresh_ids=["b", ""])
    answers = [R(200, {"persons": [{"id": "B2"}]})]
    seen = []
    c2.session.get = lambda url, headers=None, timeout=None, **kw: (seen.append(url), answers.pop(0))[1]
    assert c2.person("A")["persons"][0]["id"] == "A"         # cache
    assert c2.person("B")["persons"][0]["id"] == "B2"        # fetched again
    assert len(seen) == 1
