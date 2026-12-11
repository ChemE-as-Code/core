"""Nominal diameters as lists and P&IDs write them: DN and inch sizes."""

from __future__ import annotations

import pytest

from chemeascode.domains.piping.pipe_data import nps_to_dn, outside_diameter, parse_dn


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
    ],
)
def test_parse_dn(text, dn):
    assert parse_dn(text) == dn


@pytest.mark.parametrize("text", [None, "", "TBD", "DN ?", 0, -5, True, '4 1/3"', '4.5"', "11/2"])
def test_parse_dn_without_a_standard_size(text):
    assert parse_dn(text) is None


def test_nps_to_dn():
    assert nps_to_dn(0.125) == 6.0
    assert nps_to_dn(3.5) == 90.0
    assert nps_to_dn(36) == 900.0
    assert nps_to_dn(2.25) is None


def test_inch_sizes_give_real_pipe_diameters():
    # a 24" line was read as DN 24 and modelled as a 27 mm pipe
    assert outside_diameter(parse_dn('24"')) == pytest.approx(0.610, abs=0.002)
