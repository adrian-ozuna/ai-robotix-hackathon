import pytest

from reviewer.checks.compare import compare, parse_value


def test_parse_ci():
    p = parse_value("0.901 (95% CI 0.886-0.916)")
    assert p.value == 0.901 and p.tolerance == pytest.approx(0.0005)
    assert p.ci == (0.886, 0.916)


def test_parse_forms():
    assert parse_value("P < 0.001").op == "<"
    assert parse_value("P ≤ 0.05").op == "<="
    p = parse_value("82%")
    assert p.percent and p.value == 82 and p.tolerance == 0.5
    assert parse_value("1,234 patients").value == 1234
    p = parse_value("1.2 × 10−5")
    assert p.value == pytest.approx(1.2e-5) and p.tolerance == pytest.approx(0.05e-5)
    assert parse_value("3e-4").value == pytest.approx(3e-4)
    assert parse_value("P = 10^-8").value == pytest.approx(1e-8)
    assert parse_value("−0.5").value == -0.5
    assert parse_value("0·05").value == 0.05
    assert parse_value("OR 2.1 [1.2 to 3.4]").ci == (1.2, 3.4)
    assert parse_value("n/a") is None


def test_percent_vs_fraction():
    assert compare("82%", "0.82").status == "match"
    assert compare("82%", 0.8249).status == "match"
    assert compare("82%", 0.83).status == "mismatch"
    assert compare("82%", "45").status == "not_comparable"


def test_rounding():
    assert compare("0.90", "0.901").status == "match"
    assert compare("0.901", 0.9016).status == "mismatch"
    assert compare("12", 12.4).status == "match"
    assert compare("12", 12.6).status == "mismatch"


def test_p_values():
    assert compare("P < 0.001", 0.0004).status == "match"
    r = compare("P < 0.001", 0.002)
    assert r.status == "mismatch" and "does not satisfy" in r.note
    assert compare("P < 0.001", "P<0.0001").status == "match"
    assert compare("P = 0.004", "P < 0.01").status == "not_comparable"


def test_ci_mismatch():
    r = compare("0.901 (95% CI 0.886-0.916)", "0.901 (0.880-0.916)")
    assert r.status == "mismatch" and "CI differs" in r.note
    assert compare("0.901 (95% CI 0.886-0.916)", "0.90 (0.886–0.916)").status == "match"


def test_unparsable():
    assert compare("none", "0.5").status == "not_comparable"


def test_flattened_superscript_powers():
    for t in ("P < 10−77", "P < 10-77", "10⁻⁷⁷"):
        v = parse_value(t)
        assert v.value == 1e-77, t
    assert parse_value("P < 10−77").op == "<"
    assert parse_value("10–20").value == 10.0  # an en-dash range is not a power
    assert parse_value("1.2×10−5").value == 1.2e-05
    assert compare("P < 10−77", "4.39e-77").status == "mismatch"
    assert compare("P < 10−77", "4e-80").status == "match"
