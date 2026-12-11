"""Nominal diameters as lists and P&IDs write them: DN and inch sizes."""

from __future__ import annotations

import pytest

from chemeascode.domains.piping.pipe_data import node_dn, nps_to_dn, outside_diameter, parse_dn


@pytest.mark.parametrize(
    ("text", "dn"),
    [
        (80, 80.0),
        (80.0, 80.0),
        ("80", 80.0),
        ("DN80", 80.0),
        ("DN 80", 80.0),
        ("dn 80", 80.0),
        ("80 mm", 80.0),
        ('DN 600 (24")', 600.0),
        ('24"', 600.0),
        ('12"', 300.0),
        ('4"', 100.0),
        ('3"', 80.0),
        ('2"', 50.0),
        ('1"', 25.0),
        ('1 1/2"', 40.0),
        ('1-1/2"', 40.0),
        ('1 1/4"', 32.0),
        ('2 1/2"', 65.0),
        ('3/4"', 20.0),
        ('1/2"', 15.0),
        ("1 1/2", 40.0),
        ("3/4", 20.0),
        ('1½"', 40.0),
        ('¾"', 20.0),
        ("1.5 in", 40.0),
        ("24 inch", 600.0),
        ("6in", 150.0),
        ("NPS 3", 80.0),
        ("NPS 24", 600.0),
        ('48"', 1200.0),
        ("24''", 600.0),
        ("24″", 600.0),
        ("24“", 600.0),
        ('.5"', 15.0),
        ("NPS3", 80.0),
        ("NPS24", 600.0),
        ("Line NPS 24", 600.0),
        ('Class 150 3"', 80.0),
        ('300# 3"', 80.0),
        # a metric reducer is read as its first DN, not as an inch fraction
        ("100/80", 100.0),
        ("100 / 80", 100.0),
        ("150/100", 150.0),
        ("80/50", 80.0),
        ("11/2", 11.0),
        ("3/4 mm", 3.0),
        ("PN 16 DN 80", 80.0),
        ("DIN50", 50.0),
    ],
)
def test_parse_dn(text, dn):
    assert parse_dn(text) == dn


@pytest.mark.parametrize(
    "text",
    [None, "", "TBD", "DN ?", 0, -5, True, float("inf"), '4 1/3"', '4.5"', '11/2"', '7"', '100"']
    + ['1/0"', '1 3/4"'],
)
def test_parse_dn_without_a_standard_size(text):
    assert parse_dn(text) is None


def test_nps_to_dn():
    assert nps_to_dn(0.125) == 6.0
    assert nps_to_dn(3.5) == 90.0
    assert nps_to_dn(36) == 900.0
    assert nps_to_dn(80) == 2000.0
    assert nps_to_dn(2.25) is None
    assert nps_to_dn(7) is None
    assert nps_to_dn(50) is None


def test_node_dn():
    # the text's inch size wins over a numerical value
    assert node_dn(24, '24"') == 600.0
    # a numerical value in inches by the type representation
    assert node_dn(24, None, "NPS") == 600.0
    assert node_dn("1.5", None, "inch") == 40.0
    # a numerical value without an inch type is a DN
    assert node_dn(80, "DN 80") == 80.0
    assert node_dn(80, None, "DN") == 80.0
    assert node_dn(None, '1 1/2"') == 40.0
    assert node_dn(None, None) is None
    # an inch type with no standard size falls back to the text
    assert node_dn(4.5, "DN 115", "NPS") == 115.0
    assert node_dn("abc", "DN 80", "NPS") == 80.0
    # the type is matched whole: "DN in mm" is not inches
    assert node_dn("80", None, "DN in mm") == 80.0


@pytest.mark.parametrize(
    ("text", "dn"),
    [("24 NPS", 600.0), ("NPS: 24", 600.0), ("NPS-24", 600.0), ("80,50", 80.0)],
)
def test_parse_dn_more_forms(text, dn):
    assert parse_dn(text) == dn


@pytest.mark.parametrize("text", ['4/4"', "NPS 100/80"])
def test_improper_inch_fraction_is_not_read(text):
    assert parse_dn(text) is None


def test_inch_sizes_give_real_pipe_diameters():
    # a 24" line was read as DN 24 and modelled as a 27 mm pipe
    assert outside_diameter(parse_dn('24"')) == pytest.approx(0.610, abs=0.002)
