from fsaudit.dates import bounds, parse_formal, span


def test_a_range_covers_its_whole_width():
    d = parse_formal("+1700/+1750", "between 1700 and 1750")
    assert d.qualifier == "range" and not d.exact
    lo, hi = bounds(d)
    assert lo == 1700.0 and hi == 1751.0


def test_a_reversed_range_is_read_in_order():
    assert bounds(parse_formal("+1750/+1700")) == (1700.0, 1751.0)


def test_a_wide_range_does_not_create_a_false_conflict():
    born = parse_formal("+1700/+1750")
    child = parse_formal("+1765")
    lo, hi = span(born, child)            # parent's age at the child's birth
    assert lo <= 20 <= hi                 # a parent born in 1745 is possible


def test_a_short_range_keeps_month_precision():
    d = parse_formal("+1800-03/+1800-05")
    lo, hi = bounds(d)
    assert round(lo, 3) == round(1800 + 2 / 12, 3) and round(hi, 3) == round(1800 + 5 / 12, 3)
