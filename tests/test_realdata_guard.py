"""The pre-commit guard that keeps real family data out of this public repository."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_real_data", ROOT / "scripts" / "check_real_data.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.mark.parametrize("token", ["DEMO-001", "XXXX-002", "DMRC-0001", "DMIM-0001-002", "TEST-0004",
                                   "FAKE-ABC", "1925-2023", "UTF-8", "ABCD-EFG"])
def test_fictional_ids_and_look_alikes_pass(token):
    assert guard.scan_text(f"see {token} here", set(), set()) == []


@pytest.mark.parametrize("token", ["K2Q7-9ZB", "1:1:Q2W3-4E5R", "3:1:9Z9Z-Y1Y1-X2X"])
def test_real_looking_familysearch_ids_are_blocked(token):
    assert guard.scan_text(f"ark:/61903/{token}", set(), set()) == [(1, "id")]


def test_ids_listed_in_local_data_are_blocked_even_with_a_fictional_prefix():
    assert guard.scan_text("x DEMO-777 y", set(), {"DEMO-777"}) == [(1, "id")]


def test_names_from_local_data_are_blocked_whatever_the_accents_and_case():
    terms = guard.deny_terms({"Clara Joaquina Ventura", "Bento"})
    assert terms == {"clara joaquina ventura", "clara ventura"}       # a lone given name is not blocked
    text = "ok\n# CLARA  Joaquína VENTURA was baptised\nClara Ventura\nClarabela Ventura"
    assert guard.scan_text(text, terms, set()) == [(2, "name"), (3, "name")]


def test_tokens_are_blocked_but_placeholders_pass():
    assert guard.scan_text("FS_TOKEN=3f1c2b9e-77aa-4c1d-9a2e-0b1c2d3e4f5a", set(), set()) == [(1, "token")]
    assert guard.scan_text("export FS_TOKEN=paste-your-fssessionid-here", set(), set()) == []


def test_site_and_gedcomx_files_feed_the_deny_list():
    names, ids = set(), set()
    guard._walk({"people": [["DEMO-501", "Clara Ventura", 1850]],
                 "persons": [{"id": "DEMO-502", "names": [{"nameForms": [{"fullText": "Rafael Ventura"}]}]}]},
                names, ids)
    assert names == {"Clara Ventura", "Rafael Ventura"} and ids == {"DEMO-501", "DEMO-502"}


def test_the_repository_itself_is_clean():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_real_data.py"), "--all"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
