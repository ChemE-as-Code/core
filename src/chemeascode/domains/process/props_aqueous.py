"""Stream properties of dilute aqueous solutions: the adapter of a package with
``adapter="iapws"`` (``props.adapter_for`` picks it), the one such package being
``dilute-aqueous-iapws-liquid`` (ADR 0092). Water is IAPWS-95 (:mod:`chemeascode.integrations.water`,
extra ``props``); every other component is a solute, all of them counted as one generic solute
with ASSUMED properties (:data:`.property_packages.SOLUTE_SPECIFIC_VOLUME`,
:data:`.property_packages.SOLUTE_HEAT_CAPACITY`), up to the claimed total mass fraction ``w``:

- **phase**: liquid only. A state is liquid when its pressure is at least
  :data:`.property_packages.BUBBLE_MARGIN` times water's saturation pressure at T, or, with the
  stream's phase given or assumed liquid, at least water's saturation pressure. Anything else is
  refused: no vapour, two-phase or VLE result is claimed;
- **density**: ``1/rho = (1 - w) / rho_water(T, P) + w v_s``;
- **enthalpy**, kJ/kmol: ``M_w h_water(T, P) - M_w h_water,ig(298.15 K)`` per kmol of water
  (the ideal-gas state taken from IAPWS-95 at 298.15 K and 1 Pa, so the reference is
  ``props.ENTHALPY_REFERENCE``), plus ``M_s cp_s (T - 298.15 K)`` per kmol of solute, on the
  dissolved solute at 298.15 K. The solute's offset from the ideal gas is unknown and cancels in
  every balance whose solute flows are conserved; no heat of solution or dilution is included.

Entropy, Cp/Cv, pressure-entropy and pressure-enthalpy flashes, bubble and dew points, K values
and viscosity are not claimed: each refuses with ``property-unsupported``.
"""

from __future__ import annotations

from typing import Any

from chemeascode.domains.process.model import Process
from chemeascode.domains.process.property_packages import (
    BUBBLE_MARGIN,
    SOLUTE_HEAT_CAPACITY,
    SOLUTE_SPECIFIC_VOLUME,
)
from chemeascode.domains.process.props import (
    Inputs,
    Result,
    Unsupported,
    package_of,
    range_problems,
    solution_masses,
)

#: The temperature of the enthalpy reference, K (``props.ENTHALPY_REFERENCE``).
T_REF = 298.15
#: Where IAPWS-95's vapour stands for the ideal gas at T_REF, kPa(a) (1 Pa: the departure from
#: the ideal gas is below 0.001 kJ/kmol there).
IDEAL_GAS_PRESSURE = 0.001


class AqueousAdapter:
    """IAPWS-95 water with a generic solute, for the process's solvent package."""

    def __init__(self, process: Process) -> None:
        from chemeascode.integrations import water

        if not water.installed():
            raise Unsupported(
                "property-unsupported",
                "chemicals is not installed: install cheme-as-code with the props extra "
                "(uv tool install 'cheme-as-code[props]')",
            )
        self.process = process
        self.package = package_of(process)
        self._ideal_gas: float | None = None

    @property
    def solvent_molar_mass(self) -> float:
        assert self.package.solvent is not None
        return self.package.molar_masses[self.package.solvent]

    def ideal_gas_enthalpy(self) -> float:
        """Water's ideal-gas enthalpy at 298.15 K on IAPWS-95's reference, kJ/kg."""
        from chemeascode.integrations.water import state

        if self._ideal_gas is None:
            self._ideal_gas = state(T_REF, IDEAL_GAS_PRESSURE).enthalpy
        return self._ideal_gas

    def flash(self, inputs: Inputs, phase: str | None = None) -> Result:
        """The liquid's density and enthalpy at *inputs*; :class:`Unsupported` outside the claim.
        With *phase* ``liquid`` (given or assumed) the pressure needs to clear only water's
        saturation pressure, not the margin."""
        from chemeascode.integrations.water import WaterError, saturation_pressure, state

        problems = range_problems(self.process, inputs)
        if problems:
            raise Unsupported(*problems[0])
        if phase == "vapor":
            raise Unsupported(
                "property-unsupported",
                f"phase vapor is not claimed (package {self.package.id} claims liquid only)",
            )
        t, p = inputs.temperature, inputs.pressure
        where = f"{t:.3f} K, {p:g} kPa(a)"
        p_sat = saturation_pressure(t)
        factor = 1.0 if phase == "liquid" else BUBBLE_MARGIN
        if p < factor * p_sat:
            raise Unsupported(
                "property-phase" if phase == "liquid" else "property-unsupported",
                f"{where}: water's saturation pressure there is {p_sat:.4g} kPa(a); package "
                f"{self.package.id} claims a liquid only at or above "
                + (
                    "it"
                    if phase == "liquid"
                    else f"{BUBBLE_MARGIN:g} times it (a volatile solute's share of the bubble "
                    "pressure; give the stream's phase as liquid, given or assumed, if it is)"
                ),
            )
        solvent, solutes, lacking = solution_masses(self.process, inputs.fractions)
        if lacking:  # range_problems refused it already
            raise Unsupported("property-unsupported", f"no molar_mass for {', '.join(lacking)}")
        solute_mass = sum(solutes.values())
        molar_mass = solvent + solute_mass  # kg per kmol of mixture
        w = solute_mass / molar_mass
        try:
            liquid = state(t, p)
        except WaterError as failure:
            raise Unsupported("property-unsupported", str(failure)) from None
        density = 1.0 / ((1.0 - w) / liquid.density + w * SOLUTE_SPECIFIC_VOLUME)
        enthalpy = solvent * (liquid.enthalpy - self.ideal_gas_enthalpy())
        enthalpy += solute_mass * SOLUTE_HEAT_CAPACITY * (t - T_REF)
        return Result(
            molar_mass=molar_mass,
            phase="liquid",
            vapor_fraction=0.0,
            density=density,
            enthalpy=enthalpy,
        )

    def heat_capacity(self, inputs: Inputs) -> float:
        """The solution's isobaric heat capacity, kJ/(kg K): ``(1 - w) cp_water + w cp_s``."""
        from chemeascode.integrations.water import state

        problems = range_problems(self.process, inputs)
        if problems:
            raise Unsupported(*problems[0])
        solvent, solutes, _ = solution_masses(self.process, inputs.fractions)
        w = sum(solutes.values()) / (solvent + sum(solutes.values()))
        cp = state(inputs.temperature, inputs.pressure).heat_capacity
        return (1.0 - w) * cp + w * SOLUTE_HEAT_CAPACITY

    def _not_claimed(self, what: str) -> Unsupported:
        return Unsupported(
            "property-unsupported",
            f"{what}: package {self.package.id} claims liquid density and enthalpy only",
        )

    def entropy(self, inputs: Inputs, phase: str | None = None) -> float:
        raise self._not_claimed("entropy")

    def heat_capacity_ratio(self, inputs: Inputs) -> float:
        raise self._not_claimed("Cp/Cv")

    def flash_ps(self, pressure: float, entropy: float, fractions: dict[str, float]) -> Result:
        raise self._not_claimed("a pressure-entropy flash")

    def flash_ph(self, pressure: float, enthalpy: float, fractions: dict[str, float]) -> Result:
        raise self._not_claimed("a pressure-enthalpy flash")

    def saturation_temperature(
        self, pressure: float, fractions: dict[str, float], vapor_fraction: float = 0.0
    ) -> float:
        raise self._not_claimed("saturation temperature")

    def bubble_pressure(self, temperature: float, fractions: dict[str, float]) -> float:
        raise self._not_claimed("bubble pressure")

    def k_values(
        self, pressure: float, fractions: dict[str, float], vapor_fraction: float = 0.0
    ) -> tuple[float, dict[str, float]]:
        raise self._not_claimed("equilibrium ratios")

    def liquid_viscosity(
        self, temperature: float, fractions: dict[str, float]
    ) -> tuple[float, str]:
        raise self._not_claimed("liquid viscosity")

    def _raw(self, fractions: dict[str, float], **spec: float) -> Any:
        raise self._not_claimed("a flash at " + ", ".join(sorted(spec)))

    def _checked(self, temperature: float, pressure: float, fractions: dict[str, float]) -> None:
        problems = range_problems(self.process, Inputs(temperature, pressure, fractions))
        if problems:
            raise Unsupported(*problems[0])
