import json

import pytest

from fsaudit.audit import Options
from fsaudit.client import AuthError
from fsaudit.report import render_tree_html, write_family_page, write_tree_reports
from fsaudit.tree import Stopped, TreeOptions, run_tree_audit, walk_ancestors

from .fake import FakeClient, gx_fact, gx_person


def pedigree(gens: int = 4) -> FakeClient:
    """Full binary pedigree: ID 'P<n>' is Ahnentafel number n, born 1900 - 25 * (gen - 1)."""
    c = FakeClient()
    for n in range(1, 2 ** gens):
        gen = n.bit_length()
        g = "Male" if n % 2 == 0 or n == 1 else "Female"
        c.add(gx_person(f"P{n}", f"Person{n} Silva", g,
                        [gx_fact("Birth", str(1900 - 25 * (gen - 1)), f"+{1900 - 25 * (gen - 1)}")]))
        if 2 * n + 1 < 2 ** gens:
            # mother listed first on purpose: numbering must follow gender, not order
            c.child_of(f"P{n}", f"P{2 * n + 1}", f"P{2 * n}")
            c.marry(f"P{2 * n}", f"P{2 * n + 1}")
    return c


def opts():
    return Options(hints=False)


def quiet(_m):
    pass


def test_walk_numbers_and_generations():
    anc = walk_ancestors(pedigree(4), "P1", log=quiet)
    assert [a.generation for a in anc] == [1, 2, 2, 3, 3, 3, 3] + [4] * 8
    assert {a.id: a.ahnen for a in anc} == {f"P{n}": [n] for n in range(1, 16)}


def test_walk_stops_at_to_gen():
    anc = walk_ancestors(pedigree(5), "P1", to_gen=3, log=quiet)
    assert max(a.generation for a in anc) == 3 and len(anc) == 7


def test_pedigree_collapse_gets_both_numbers():
    c = FakeClient()
    for pid, g in (("A", "Male"), ("F", "Male"), ("M", "Female"), ("GF", "Male"), ("GM", "Female")):
        c.add(gx_person(pid, f"{pid} Souza", g))
    c.child_of("A", "F", "M")
    c.child_of("F", "GF", "GM")
    c.child_of("M", "GF", "GM")        # siblings married: same grandparents twice
    c.add(gx_person("GGF", "GGF Souza", "Male"))
    c.child_of("GF", "GGF")            # above the collapse: numbers must reach him too
    anc = {a.id: a for a in walk_ancestors(c, "A", log=quiet)}
    assert anc["GF"].ahnen == [4, 6] and anc["GM"].ahnen == [5, 7]
    assert anc["GGF"].ahnen == [8, 12] and anc["GGF"].lines == 2 and anc["GF"].lines == 2


def _two_parent_sets() -> FakeClient:
    c = FakeClient()
    for pid, g in (("A", "Male"), ("F1", "Male"), ("M1", "Female"), ("F2", "Male"), ("M2", "Female")):
        c.add(gx_person(pid, f"{pid} Souza", g))
    c.child_of("A", "F1", "M1")
    c.child_of("A", "F2", "M2")
    return c


def test_only_preferred_parents_are_followed():
    c = _two_parent_sets()
    c.preferred["A"] = ["F2", "M2"]
    anc = {a.id: a for a in walk_ancestors(c, "A", log=quiet)}
    assert set(anc) == {"A", "F2", "M2"} and anc["F2"].ahnen == [2] and anc["M2"].ahnen == [3]
    assert "preferred" in anc["A"].notes[0]


def test_no_preferred_parents_follows_first_set_and_says_so():
    logs = []
    anc = {a.id: a for a in walk_ancestors(_two_parent_sets(), "A", log=logs.append)}
    assert set(anc) == {"A", "F1", "M1"}
    assert "none marked as preferred" in anc["A"].notes[0] and any("preferred" in m for m in logs)


def test_loop_in_tree_does_not_hang():
    c = FakeClient()
    for pid, g in (("A", "Male"), ("B", "Male"), ("C", "Male")):
        c.add(gx_person(pid, f"{pid} Souza", g))
    c.child_of("A", "B")
    c.child_of("B", "C")
    c.child_of("C", "B")               # B is his own grandfather (data error)
    anc = {a.id: a for a in walk_ancestors(c, "A", log=quiet)}
    assert set(anc) == {"A", "B", "C"}


def test_generation_range_and_report(tmp_path):
    logs = []
    tr = run_tree_audit(pedigree(4), "P1", opts(), TreeOptions(from_gen=2, to_gen=3), tmp_path,
                        log=logs.append, write_family_page=write_family_page,
                        write_index=write_tree_reports)
    assert sorted(tr.summaries) == ["P2", "P3", "P4", "P5", "P6", "P7"]
    assert {s["generation"] for s in tr.summaries.values()} == {2, 3}
    assert (tmp_path / "tree_P1" / "family_P4.html").exists()
    html = (tmp_path / "tree_P1.html").read_text(encoding="utf-8")
    assert "Generation 3" in html and "gen_03.html" in html and "gen_01.html" not in html
    gen3 = (tmp_path / "tree_P1" / "gen_03.html").read_text(encoding="utf-8")
    assert "Person7 Silva" in gen3 and "Person2 Silva" not in gen3.split("<h2>Ancestors")[1]
    assert (tmp_path / "tree_P1" / "gen_02.md").exists()
    problems = gen3.split("Problems and checks")[1].split("Research leads")[0]
    assert "Person1 Silva" not in problems and "Person8 Silva" not in problems   # out of range
    assert any("auditing" in m and "gen 3" in m for m in logs)          # progress is logged
    assert any("left" in m for m in logs)                                # with an ETA


class ExpiringClient(FakeClient):
    """Token 'dies' after N person reads, like a session expiring mid-run."""

    def __init__(self, base: FakeClient, budget: int):
        self.__dict__.update(base.__dict__)
        self.budget, self.token = budget, "old"

    def set_token(self, t):
        self.token, self.budget = t, 10 ** 9

    def person(self, pid):
        self.budget -= 1
        if self.budget < 0:
            raise AuthError("expired")
        return super().person(pid)


def test_token_expiry_then_resume(tmp_path):
    c = ExpiringClient(pedigree(4), budget=60)
    with pytest.raises(Stopped) as e:
        run_tree_audit(c, "P1", opts(), TreeOptions(), tmp_path, log=quiet,
                       write_index=write_tree_reports)
    assert e.value.kind == "auth"
    first = set(e.value.result.summaries)
    assert first and e.value.result.pending
    assert json.loads((tmp_path / "tree_P1" / "state.json").read_text())["start"] == "P1"
    # second run with --resume: done ancestors are skipped, the rest are audited
    logs = []
    c2 = pedigree(4)
    tr = run_tree_audit(c2, "P1", opts(), TreeOptions(resume=True), tmp_path, log=logs.append)
    assert len(tr.summaries) == 15 and not tr.pending
    assert sum("already audited" in m for m in logs) == len(first)


def test_token_renewed_interactively(tmp_path):
    c = ExpiringClient(pedigree(3), budget=20)
    tr = run_tree_audit(c, "P1", opts(), TreeOptions(), tmp_path, log=quiet,
                        ask_token=lambda: "fresh")
    assert c.token == "fresh" and len(tr.summaries) == 7


def test_one_broken_ancestor_does_not_stop_the_run(tmp_path):
    c = pedigree(3)
    orig = c.spouses          # only asked for the focus person of a family audit

    def spouses(pid):
        if pid == "P3":
            raise ValueError("boom")
        return orig(pid)
    c.spouses = spouses
    tr = run_tree_audit(c, "P1", opts(), TreeOptions(), tmp_path, log=quiet)
    assert "P3" in tr.failed and len(tr.summaries) == 6
    assert "failed" in render_tree_html(tr)


def test_cli_tree(tmp_path, monkeypatch, capsys):
    from fsaudit import cli
    fake = pedigree(3)
    fake.current_user = lambda: None
    fake.set_token = lambda t: None
    monkeypatch.setattr(cli, "FamilySearchClient", lambda *a, **k: fake)
    rc = cli.main(["P1", "--to-gen", "2", "--token", "secret-tok", "--no-hints",
                   "--out", str(tmp_path), "--cache", str(tmp_path / "c")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Tree report" in out and "secret-tok" not in out
    assert (tmp_path / "tree_P1" / "audit.log").read_text(encoding="utf-8").count("auditing") == 3


def test_resume_command_hides_token():
    from fsaudit.cli import _resume_command
    cmd = _resume_command(["X", "--tree", "--token", "abc", "--to-gen", "5"])
    assert "abc" not in cmd and cmd.endswith("--to-gen 5 --resume")


def test_walk_follows_merged_ids():
    c = pedigree(3)
    c.merged["OLD-P2"] = "P2"
    c.parent_rels = [(ch, ["OLD-P2" if p == "P2" else p for p in ps]) for ch, ps in c.parent_rels]
    anc = {a.id: a for a in walk_ancestors(c, "P1", log=quiet)}
    assert "OLD-P2" not in anc and anc["P2"].ahnen == [2] and anc["P4"].ahnen == [4]
    assert "merged from OLD-P2" in anc["P2"].notes
