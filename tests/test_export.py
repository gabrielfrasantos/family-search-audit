"""--export-site: the JSON a family-history site reads."""
import json

from fsaudit import export
from fsaudit.audit import Options, run_audit
from fsaudit.cli import main
from fsaudit.tree import TreeOptions, run_tree_audit

from .fake import domingos_family
from .test_tree import pedigree


def quiet(_m):
    pass


def test_family_export_has_every_scored_person_and_marks_relatives_partial():
    res = run_audit(domingos_family(), "DEMO-001", Options(hints=False), log=quiet)
    data = export.from_result(res)
    assert data["version"] == 1 and data["mode"] == "family" and data["root"] == "DEMO-001"
    people = data["people"]
    assert set(people) == set(res.scores)
    focus = people["DEMO-001"]
    assert focus["partial"] is False and all(p["partial"] for k, p in people.items() if k != "DEMO-001")
    assert focus["score"] == res.scores["DEMO-001"].total
    assert focus["document"] + focus["consistency"] + focus["link"] >= focus["score"]
    # injected problems of the fixture reach the export, info notes do not
    assert {"age-parent-young", "source-other-person"} & {p["code"] for p in focus["problems"]}
    assert all(p["severity"] in ("error", "warning") for p in focus["problems"])
    assert len(focus["leads"]) <= export.MAX_LEADS
    assert all(l["url"].startswith("https://") for l in focus["leads"] if l["url"])


def test_tree_export_has_line_confidence_and_generation(tmp_path):
    tr = run_tree_audit(pedigree(3), "P1", Options(hints=False), TreeOptions(), tmp_path, log=quiet)
    data = export.from_tree(tr)
    assert data["mode"] == "tree" and set(data["people"]) == {f"P{n}" for n in range(1, 8)}
    assert data["people"]["P1"]["line"] == 1.0 and data["people"]["P1"]["generation"] == 1
    for n in range(2, 8):
        p = data["people"][f"P{n}"]
        assert p["generation"] == n.bit_length()
        assert 0 < p["line"] <= data["people"][f"P{n // 2}"]["line"]


def test_export_is_stable_json(tmp_path):
    res = run_audit(domingos_family(), "DEMO-001", Options(hints=False), log=quiet)
    a = export.from_result(res)
    b = export.from_result(run_audit(domingos_family(), "DEMO-001", Options(hints=False), log=quiet))
    a.pop("created"), b.pop("created")
    assert a == b
    p = export.write(export.from_result(res), tmp_path / "out" / "audit.json")
    assert json.loads(p.read_text(encoding="utf-8"))["people"]["DEMO-001"]["label"]
    assert not list((tmp_path / "out").glob("*.tmp"))


def test_cli_writes_the_export_offline(tmp_path, monkeypatch):
    """--offline with a warm cache: the CLI path that a site update would use."""
    from fsaudit import cli

    monkeypatch.setattr(cli, "FamilySearchClient", lambda *a, **k: domingos_family())
    out = tmp_path / "audit.json"
    code = main(["DEMO-001", "--offline", "--no-hints", "--out", str(tmp_path / "r"),
                 "--export-site", str(out)])
    assert code == 0
    assert "DEMO-001" in json.loads(out.read_text(encoding="utf-8"))["people"]


def test_resuming_a_finished_tree_run_rebuilds_the_export_without_new_audits(tmp_path):
    run_tree_audit(pedigree(3), "P1", Options(hints=False), TreeOptions(), tmp_path, log=quiet)
    logs = []
    tr = run_tree_audit(pedigree(3), "P1", Options(hints=False), TreeOptions(resume=True), tmp_path,
                        log=logs.append)
    assert len(tr.summaries) == 7 and not any("auditing" in m for m in logs)
    assert set(export.from_tree(tr)["people"]) == {f"P{n}" for n in range(1, 8)}
