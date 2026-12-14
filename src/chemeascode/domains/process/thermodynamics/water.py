"""Water and steam by IAPWS-IF97, regions 1, 2 and 4, in pure Python (no optional dependency).

The equations are those of the IAPWS Industrial Formulation 1997, *Revised Release on the IAPWS
Industrial Formulation 1997 for the Thermodynamic Properties of Water and Steam* (IAPWS R7-97,
2012), published free to use by the International Association for the Properties of Water and
Steam (www.iapws.org):

- region 1, compressed liquid: the dimensionless Gibbs free energy, eq. 7 and table 2;
- region 2, superheated vapour: its ideal-gas and residual parts, eqs. 15 to 17, tables 10
  and 11;
- region 4, saturation: the saturation-temperature equation, eq. 31 and table 34.

Valid here for pressures up to 16.529 MPa (165.29 bar(a), where saturation leaves for region 3)
and temperatures from 273.15 K to 1073.15 K; outside, :class:`OutOfRange` is raised. Within it
IF97 agrees with the scientific formulation IAPWS-95 to about 0.1 % in enthalpy and entropy.

:func:`heating_mean_temperature` is what ``cheme assess lca`` prices exported steam by (ADR
0105): the mean thermodynamic temperature ``Tm = Δh/Δs`` at which feed water at the steam's
pressure takes up the heat that makes the steam.
"""

from __future__ import annotations

import math

#: Specific gas constant of water, kJ/(kg K) (IF97 eq. 1).
R = 0.461526

#: Region 4 (saturation), table 34.
_N4 = (
    0.11670521452767e4,
    -0.72421316703206e6,
    -0.17073846940092e2,
    0.12020824702470e5,
    -0.32325550322333e7,
    0.14915108613530e2,
    -0.48232657361591e4,
    0.40511340542057e6,
    -0.23855557567849,
    0.65017534844798e3,
)

#: Region 1, table 2: (I, J, n).
_R1 = (
    (0, -2, 0.14632971213167),
    (0, -1, -0.84548187169114),
    (0, 0, -0.37563603672040e1),
    (0, 1, 0.33855169168385e1),
    (0, 2, -0.95791963387872),
    (0, 3, 0.15772038513228),
    (0, 4, -0.16616417199501e-1),
    (0, 5, 0.81214629983568e-3),
    (1, -9, 0.28319080123804e-3),
    (1, -7, -0.60706301565874e-3),
    (1, -1, -0.18990068218419e-1),
    (1, 0, -0.32529748770505e-1),
    (1, 1, -0.21841717175414e-1),
    (1, 3, -0.52838357969930e-4),
    (2, -3, -0.47184321073267e-3),
    (2, 0, -0.30001780793026e-3),
    (2, 1, 0.47661393906987e-4),
    (2, 3, -0.44141845330846e-5),
    (2, 17, -0.72694996297594e-15),
    (3, -4, -0.31679644845054e-4),
    (3, 0, -0.28270797985312e-5),
    (3, 6, -0.85205128120103e-9),
    (4, -5, -0.22425281908000e-5),
    (4, -2, -0.65171222895601e-6),
    (4, 10, -0.14341729937924e-12),
    (5, -8, -0.40516996860117e-6),
    (8, -11, -0.12734301741641e-8),
    (8, -6, -0.17424871230634e-9),
    (21, -29, -0.68762131295531e-18),
    (23, -31, 0.14478307828521e-19),
    (29, -38, 0.26335781662795e-22),
    (30, -39, -0.11947622640071e-22),
    (31, -40, 0.18228094581404e-23),
    (32, -41, -0.93537087292458e-25),
)

#: Region 2, ideal-gas part, table 10: (J, n).
_R2_IDEAL = (
    (0, -0.96927686500217e1),
    (1, 0.10086655968018e2),
    (-5, -0.56087911283020e-2),
    (-4, 0.71452738081455e-1),
    (-3, -0.40710498223928),
    (-2, 0.14240819171444e1),
    (-1, -0.43839511319450e1),
    (2, -0.28408632460772),
    (3, 0.21268463753307e-1),
)

#: Region 2, residual part, table 11: (I, J, n).
_R2_RESIDUAL = (
    (1, 0, -0.17731742473213e-2),
    (1, 1, -0.17834862292358e-1),
    (1, 2, -0.45996013696365e-1),
    (1, 3, -0.57581259083432e-1),
    (1, 6, -0.50325278727930e-1),
    (2, 1, -0.33032641670203e-4),
    (2, 2, -0.18948987516315e-3),
    (2, 4, -0.39392777243355e-2),
    (2, 7, -0.43797295650573e-1),
    (2, 36, -0.26674547914087e-4),
    (3, 0, 0.20481737692309e-7),
    (3, 1, 0.43870667284435e-6),
    (3, 3, -0.32277677238570e-4),
    (3, 6, -0.15033924542148e-2),
    (3, 35, -0.40668253562649e-1),
    (4, 1, -0.78847309559367e-9),
    (4, 2, 0.12790717852285e-7),
    (4, 3, 0.48225372718507e-6),
    (5, 7, 0.22922076337661e-5),
    (6, 3, -0.16714766451061e-10),
    (6, 16, -0.21171472321355e-2),
    (6, 35, -0.23895741934104e2),
    (7, 0, -0.59059564324270e-17),
    (7, 11, -0.12621808899101e-5),
    (7, 25, -0.38946842435739e-1),
    (8, 8, 0.11256211360459e-10),
    (8, 36, -0.82311340897998e1),
    (9, 13, 0.19809712802088e-7),
    (10, 4, 0.10406965210174e-18),
    (10, 10, -0.10234747095929e-12),
    (10, 14, -0.10018179379511e-8),
    (16, 29, -0.80882908646985e-10),
    (16, 50, 0.10693031879409),
    (18, 57, -0.33662250574171),
    (20, 20, 0.89185845355421e-24),
    (20, 35, 0.30629316876232e-12),
    (20, 48, -0.42002467698208e-5),
    (21, 21, -0.59056029685639e-25),
    (22, 53, 0.37826947613457e-5),
    (23, 39, -0.12768608934681e-14),
    (24, 26, 0.73087610595061e-28),
    (24, 40, 0.55414715350778e-16),
    (24, 58, -0.94369707241210e-6),
)

#: Upper pressure of region 4 here, MPa: the saturation pressure at 623.15 K, where IF97's
#: region 3 begins.
P_MAX = 16.5291643
#: Range of temperatures, K.
T_MIN, T_MAX = 273.15, 1073.15


class OutOfRange(ValueError):
    """A state outside regions 1, 2 and 4 as implemented here."""


def saturation_temperature(p: float) -> float:
    """Saturation temperature (K) at *p* (MPa), IF97 eq. 31."""
    if not 611.213e-6 <= p <= P_MAX:
        raise OutOfRange(f"saturation at {p:g} MPa is outside 611.213 Pa to {P_MAX:g} MPa")
    n = _N4
    beta = p**0.25
    e = beta**2 + n[2] * beta + n[5]
    f = n[0] * beta**2 + n[3] * beta + n[6]
    g = n[1] * beta**2 + n[4] * beta + n[7]
    d = 2 * g / (-f - math.sqrt(f**2 - 4 * e * g))
    return (n[9] + d - math.sqrt((n[9] + d) ** 2 - 4 * (n[8] + n[9] * d))) / 2


def liquid(t: float, p: float) -> tuple[float, float]:
    """Enthalpy (kJ/kg) and entropy (kJ/(kg K)) of liquid water at *t* (K) and *p* (MPa),
    region 1 (eq. 7, table 3); *t* at most the saturation temperature at *p* and 623.15 K."""
    if not T_MIN <= t <= 623.15 or p > 100:
        raise OutOfRange(f"liquid at {t:g} K, {p:g} MPa is outside region 1")
    pi, tau = p / 16.53, 1386.0 / t
    gamma = gamma_tau = 0.0
    for i, j, n in _R1:
        a = n * (7.1 - pi) ** i
        gamma += a * (tau - 1.222) ** j
        gamma_tau += a * j * (tau - 1.222) ** (j - 1)
    return R * t * tau * gamma_tau, R * (tau * gamma_tau - gamma)


def vapour(t: float, p: float) -> tuple[float, float]:
    """Enthalpy (kJ/kg) and entropy (kJ/(kg K)) of steam at *t* (K) and *p* (MPa), region 2
    (eqs. 15 to 17, table 12); *t* at least the saturation temperature at *p*."""
    if not T_MIN <= t <= T_MAX or p > P_MAX:
        raise OutOfRange(f"steam at {t:g} K, {p:g} MPa is outside region 2 as implemented")
    pi, tau = p / 1.0, 540.0 / t
    gamma = math.log(pi)
    gamma_tau = 0.0
    for j, n in _R2_IDEAL:
        gamma += n * tau**j
        gamma_tau += n * j * tau ** (j - 1)
    for i, j, n in _R2_RESIDUAL:
        a = n * pi**i
        gamma += a * (tau - 0.5) ** j
        gamma_tau += a * j * (tau - 0.5) ** (j - 1)
    return R * t * tau * gamma_tau, R * (tau * gamma_tau - gamma)


def heating_mean_temperature(
    p: float, t_steam: float, t_feed: float, *, below: float = 2.0
) -> tuple[float, float, float, float]:
    """The mean thermodynamic temperature ``Tm = Δh/Δs`` (K) of raising steam at *p* (MPa)
    and *t_steam* (K) from feed water at *t_feed* (K) and the same pressure: the temperature at
    which a Carnot engine would turn the heat into the same work (``1 - T0/Tm`` per unit heat).

    A steam temperature at or up to *below* K under saturation is read as dry saturated steam
    (a rounded saturation temperature); further below it is no steam (:class:`OutOfRange`).
    Feed water at or above saturation is taken as saturated liquid. Returns ``(Tm, Tsat, the
    steam temperature taken, the feed temperature taken)``.
    """
    t_sat = saturation_temperature(p)
    if t_steam < t_sat - below:
        raise OutOfRange(
            f"{t_steam:g} K is below the saturation temperature {t_sat:.2f} K at {p:g} MPa"
        )
    t_steam = max(t_steam, t_sat)
    t_feed = min(t_feed, t_sat)
    h_steam, s_steam = vapour(t_steam, p)
    h_feed, s_feed = liquid(t_feed, p)
    dh, ds = h_steam - h_feed, s_steam - s_feed
    if dh <= 0 or ds <= 0:
        raise OutOfRange(f"no heat taken up from {t_feed:g} K to {t_steam:g} K at {p:g} MPa")
    return dh / ds, t_sat, t_steam, t_feed
