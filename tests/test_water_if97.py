"""Water and steam by IAPWS-IF97 regions 1, 2 and 4 (thermodynamics/water.py, ADR 0105).

Checked against the computer-program verification values of the IF97 release (IAPWS R7-97,
tables 5, 15 and 35), and, where CoolProp is installed, against IAPWS-95 over 1 to 150 bar(a)
and saturation to 600 °C.
"""

import pytest

from chemeascode.domains.process.thermodynamics import water

T0 = 298.15
#: Exported steam of process-library entries, raised from feed water at 105 °C (378.15 K):
#: (bar(a), °C, Tm in K and the exergy per unit heat 1 - T0/Tm by IAPWS-95 through CoolProp
#: 8.0 HEOS). The Carnot factors at the supply temperature were 0.624, 0.432, 0.431, 0.368.
CASES = [
    ("ethylene-1 SHP", 115.0, 520.0, 566.108, 0.47333),
    ("acrylonitrile-1 HP, saturated", 41.0, 251.85, 501.606, 0.40561),
    ("mto-olefins-1 HP, saturated", 40.0, 250.45, 500.639, 0.40446),
    ("formaldehyde-1 MP, saturated", 15.0, 198.25, 462.463, 0.35530),
]


@pytest.mark.parametrize(("p", "t"), [(0.1, 372.755919), (1.0, 453.035632), (10.0, 584.149488)])
def test_saturation_temperature_matches_the_release(p: float, t: float) -> None:
    assert water.saturation_temperature(p) == pytest.approx(t, abs=1e-6)


@pytest.mark.parametrize(
    ("t", "p", "h", "s"),
    [
        (300, 3, 115.331273, 0.392294792),
        (300, 80, 184.142828, 0.368563852),
        (500, 3, 975.542239, 2.58041912),
    ],
)
def test_region_1_matches_the_release(t: float, p: float, h: float, s: float) -> None:
    assert water.liquid(t, p) == pytest.approx((h, s), rel=1e-8)


@pytest.mark.parametrize(
    ("t", "p", "h", "s"),
    [(300, 0.0035, 2549.91145, 8.52238967), (700, 0.0035, 3335.68375, 10.1749996)],
)
def test_region_2_matches_the_release(t: float, p: float, h: float, s: float) -> None:
    assert water.vapour(t, p) == pytest.approx((h, s), rel=1e-8)


@pytest.mark.parametrize(("name", "bar", "celsius", "tm", "factor"), CASES)
def test_the_mean_temperature_of_raising_library_steam(
    name: str, bar: float, celsius: float, tm: float, factor: float
) -> None:
    found, t_sat, _, t_feed = water.heating_mean_temperature(bar / 10, celsius + 273.15, 378.15)
    assert found == pytest.approx(tm, rel=1e-4), name
    assert 1 - T0 / found == pytest.approx(factor, rel=2e-4), name
    assert t_feed == 378.15 and found < max(t_sat, celsius + 273.15)


def test_rounded_saturation_and_hot_feed_water() -> None:
    t_sat = water.saturation_temperature(4.0)
    # up to 2 K under saturation: dry saturated steam
    assert water.heating_mean_temperature(4.0, t_sat - 1.5, 378.15)[2] == t_sat
    with pytest.raises(water.OutOfRange, match="below the saturation temperature"):
        water.heating_mean_temperature(4.0, t_sat - 5, 378.15)
    # feed water hotter than saturation (1 bar(a) and 105 °C): saturated liquid, latent heat only
    tm, t_sat, _, t_feed = water.heating_mean_temperature(0.1, 372.0, 378.15)
    assert t_feed == t_sat and tm == pytest.approx(t_sat, abs=0.01)


@pytest.mark.parametrize(("p", "t"), [(20.0, 900.0), (4.0, 1200.0)])
def test_outside_the_regions_is_refused(p: float, t: float) -> None:
    with pytest.raises(water.OutOfRange):
        water.heating_mean_temperature(p, t, 378.15)


def test_the_mean_temperature_agrees_with_iapws_95() -> None:
    """Within 0.01 % of IAPWS-95 (CoolProp HEOS) over 1 to 150 bar(a), saturation to 600 °C and
    feed water at 30 to 150 °C."""
    coolprop = pytest.importorskip("CoolProp.CoolProp")

    def reference(p: float, t: float, t_feed: float) -> float:
        pa, backend = p * 1e6, "HEOS::Water"
        t_sat = coolprop.PropsSI("T", "P", pa, "Q", 1, backend)
        if t <= t_sat:
            steam = [coolprop.PropsSI(k, "P", pa, "Q", 1, backend) for k in "HS"]
        else:
            steam = [coolprop.PropsSI(k, "P", pa, "T", t, backend) for k in "HS"]
        if t_feed >= t_sat:
            feed = [coolprop.PropsSI(k, "P", pa, "Q", 0, backend) for k in "HS"]
        else:
            feed = [coolprop.PropsSI(k, "P", pa, "T", t_feed, backend) for k in "HS"]
        return (steam[0] - feed[0]) / (steam[1] - feed[1])

    worst = 0.0
    for bar in (1, 2, 5, 10, 15, 20, 40, 60, 80, 100, 115, 130, 150):
        t_sat = water.saturation_temperature(bar / 10)
        for t in [t_sat, *(c + 273.15 for c in range(100, 601, 50) if c + 273.15 > t_sat)]:
            for t_feed in (303.15, 378.15, 423.15):
                tm = water.heating_mean_temperature(bar / 10, t, t_feed)[0]
                worst = max(worst, abs(tm / reference(bar / 10, t, t_feed) - 1))
    assert worst < 1e-4
