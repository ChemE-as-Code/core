"""Nominal diameters as lists and P&IDs write them: DN and inch sizes."""

from __future__ import annotations

import pytest

from chemeascode.domains.piping.pipe_data import (
    node_dn,
    nps_to_dn,
    outside_diameter,
    parse_dn,
    standard_dn,
)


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
    # ASME B16.47 covers every even size from NPS 26 to 60
    assert nps_to_dn(50) == 1250.0 and nps_to_dn(54) == 1350.0 and nps_to_dn(58) == 1450.0
    assert nps_to_dn(62) is None and nps_to_dn(66) is None and nps_to_dn(49) is None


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


@pytest.mark.parametrize(
    ("nps", "od"),
    [(38, 0.9652), (42, 1.0668), (46, 1.1684), (52, 1.3208), (54, 1.3716), (60, 1.524)],
)
def test_large_inch_sizes_have_their_own_outside_diameter(nps, od):
    # these DNs had no row and took the next larger one (NPS 52 as 1422 mm)
    assert outside_diameter(nps_to_dn(nps)) == pytest.approx(od, abs=1e-4)


@pytest.mark.parametrize(
    ("standard", "dn", "inch"),
    [
        ("Iso6708ObjectDn600", 600.0, False),
        ("Plant/Enumerations.NominalDiameterStandardClassification.Din2448ObjectDn80", 80.0, False),
        ("Nps24Artefact", 600.0, True),
        ("Nps1_1_PER_2Artefact", 40.0, True),
        ("Nps1_PER_2Artefact", 15.0, True),
        ("Nps3_PER_4Artefact", 20.0, True),
        ("Plant/Enumerations.NominalDiameterStandardClassification.Nps54Artefact", 1350.0, True),
        ("Nps7Artefact", None, True),  # not a standard size
        ("Nps1_1_PER_0Artefact", None, True),
        ("Iso6708ObjectDn0", None, False),
        ("Class150LbsArtefact", None, False),
        ("", None, False),
        (None, None, False),
    ],
)
def test_standard_dn(standard, dn, inch):
    assert standard_dn(standard) == (dn, inch)


def test_standard_dn_of_the_pydexpi_enumeration():
    from pydexpi.pydexpi_classes.pydexpi_classes import NominalDiameterStandardClassification

    for member in NominalDiameterStandardClassification:
        dn, _ = standard_dn(member)
        assert dn is not None, member  # every DEXPI literal is read
    assert standard_dn(NominalDiameterStandardClassification.NPS2_1_PER_2ARTEFACT) == (65.0, True)


def test_node_dn_with_the_standard():
    nps24 = "Plant/Enumerations.NominalDiameterStandardClassification.Nps24Artefact"
    # an inch standard makes a bare value inches, unless the kind says DN
    assert node_dn(24, None, None, nps24) == 600.0
    assert node_dn("24", "24", None, nps24) == 600.0
    assert node_dn(None, "24", None, nps24) == 600.0
    assert node_dn(600, None, "DN", nps24) == 600.0
    # a value already written as the DN of an inch standard stays that DN (not NPS 80)
    assert node_dn(80, None, None, "Nps3Artefact") == 80.0
    assert node_dn(3, None, None, "Nps3Artefact") == 80.0
    assert node_dn(None, "80", None, "Nps3Artefact") == 80.0
    assert node_dn("80", None, "DN80", "Nps3Artefact") == 80.0
    # a metric standard keeps a bare value a DN
    assert node_dn(80, None, None, "Iso6708ObjectDn80") == 80.0
    # the standard is the size when nothing else gives one
    assert node_dn(None, None, None, nps24) == 600.0
    assert node_dn(None, "", None, "Din2448ObjectDn50") == 50.0
    # an explicit inch text still wins; a value that disagrees is read as written
    assert node_dn(None, '2"', None, "Iso6708ObjectDn80") == 50.0
    assert node_dn(100, None, "DN", "Iso6708ObjectDn80") == 100.0


@pytest.mark.parametrize(
    ("numeric", "text", "kind", "standard", "dn"),
    [
        # a stale standard left on a copied object never overrides a size written as a DN
        ("20", "DN 20", "DN", "Iso6708ObjectDn500", 20.0),
        ("20", "DN 20", "DN", "Nps20Artefact", 20.0),
        ("32", "DN 32", "DN", "Iso6708ObjectDn800", 32.0),
        ("8", "DN 8", "DN", "Din2448ObjectDn200", 8.0),
        # the numerical value comes before a bare text that happens to agree with the standard
        ("100", "80", "DN", "Iso6708ObjectDn80", 100.0),
        # with no kind, a value that is not the inch standard's NPS is read as written
        ("250", None, None, "Nps24Artefact", 250.0),
        (None, "65", None, "Nps2Artefact", 65.0),
        ("20", None, None, "Nps4Artefact", 20.0),
        ("50", None, None, "Nps8Artefact", 50.0),
    ],
)
def test_node_dn_a_disagreeing_standard_is_not_an_override(numeric, text, kind, standard, dn):
    assert node_dn(numeric, text, kind, standard) == dn


def test_layout_nozzle_reads_an_inch_standard():
    from types import SimpleNamespace

    from chemeascode.domains.spatial.pid_nozzles import nozzle_dn

    node = SimpleNamespace(
        nominalDiameterNumericalValueRepresentation="6",
        nominalDiameterRepresentation=None,
        nominalDiameterTypeRepresentation=None,
        nominalDiameterStandard="Nps6Artefact",
    )
    assert nozzle_dn(SimpleNamespace(nodes=[node])) == 150
