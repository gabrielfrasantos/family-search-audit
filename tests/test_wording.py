"""Age and gap messages always carry one unit ("years" or "months"), never both or none."""
import re

from fsaudit.audit import Options, run_audit

from .fake import FakeClient, domingos_family, gx_fact, gx_person


def _messages(client, pid):
    r = run_audit(client, pid, Options(hints=False), log=lambda *_: None)
    return [i.message for i in r.issues]


def test_units_in_age_and_gap_messages():
    msgs = _messages(domingos_family(), "L27G-L7Y")
    young = [m for m in msgs if "as father of" in m and "Would be at most" in m]
    late = [m for m in msgs if m.startswith("Born at least")]
    assert young and late
    for m in young + late:
        assert "months years" not in m and "year years" not in m
        assert re.search(r"\d+ (years?|months?)\b", m), m


def test_sub_year_age_reads_in_months():
    c = FakeClient()
    c.add(gx_person("KID", "Pedro Tenorio", "Male", [gx_fact("Birth", "1300", "+1300-06-01")]))
    c.add(gx_person("DAD", "Diego Perez de Leon", "Male", [gx_fact("Birth", "1300", "+1300-01-01")]))
    c.child_of("KID", "DAD")
    msg = next(m for m in _messages(c, "KID") if "as father of" in m)
    assert "5 months old as father of" in msg and "years" not in msg.split(" as ")[0]
