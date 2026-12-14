"""An Aspen Plus input file drafted from the simulator model, for an engineer to review (ADR 0109).

``cheme process aspen-input`` writes one case of the simulator model (:mod:`.translate`, the
model DWSIM and IDAES take) in Aspen Plus input language: components and property method, the
flowsheet, the feeds, every unit as an Aspen block, the recycle tears with their first guesses
and an explicit convergence block. It also drafts the ``aspen:`` section of
``process/simulation.yaml`` that maps the model (ADR 0097). The draft is a starting point, not a
run input: the engineer opens it in Aspen Plus, reviews it, saves the ``.bkp`` and commits that.

Only blocks and keywords that ran on Aspen Plus V14 (build 40.0.0.359) are written; anything
else is a ``cheme.aspen-input-unsupported`` finding and no file is written. What Aspen does
differently from DWSIM, or what the draft cannot carry, is a ``cheme.aspen-input-review``
warning that names the block to check. Observed behaviour this module depends on:

- without ``DATABANKS``, Aspen V14 retrieves from its legacy ``ASPENPCD`` bank only, so binary
  parameters are missing; the draft names the enterprise banks;
- an outlet of ``HEATX`` other than the first feeding a block stops V14's engine in flowsheet
  analysis without a message, so a two-stream exchanger is written as two ``HEATER`` blocks
  joined by a heat stream (an energy balance, as DWSIM's exchanger; no approach check);
- ``REQUIL`` takes exactly two outlets (vapour, liquid): a vapour-only reactor gets an extra,
  empty liquid outlet; its stoichiometry records are ``component coefficient phase``;
- ``DSTWU`` takes recoveries; the model's key mole fractions are met by two design specs;
- a turbine's ``DELP`` is the pressure decrease (positive).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from chemeascode.domains.process.simulation import SIMULATION_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.units import to_kelvin

#: Release -> (databank prefix, pure-component bank). Only V14 has been run.
RELEASES = {"V14": ("APV140", "PURE40")}
#: The simulator model's property package -> the Aspen property method.
METHODS = {
    "Peng-Robinson (PR)": "PENG-ROB",
    "Soave-Redlich-Kwong (SRK)": "RK-SOAVE",
    "NRTL": "NRTL",
    "UNIQUAC": "UNIQUAC",
}
#: Unit kinds the draft writes, and the Aspen block each becomes.
BLOCKS = {
    "compressor": "COMPR",
    "expander": "COMPR",
    "pump": "PUMP",
    "heater": "HEATER",
    "cooler": "HEATER",
    "valve": "VALVE",
    "mixer": "MIXER",
    "splitter": "FSPLIT",
    "flash": "FLASH2",
    "heat_exchanger": "HEATER",
    "shortcut_column": "DSTWU",
    "component_separator": "SEP",
    "conversion_reactor": "RSTOIC",
    "equilibrium_reactor": "REQUIL",
    "gibbs_reactor": "RGIBBS",
}
UNSUPPORTED = "cheme.aspen-input-unsupported"
REVIEW = "cheme.aspen-input-review"
RENAMED = "cheme.aspen-input-renamed"
#: Aspen ids: letters, digits and hyphens, at most eight characters.
_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,7}$")


@dataclass
class AspenDraft:
    """The drafted input file, the drafted ``aspen:`` section and what to review."""

    text: str = ""
    mapping: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    #: (kind, cheme id) -> Aspen id, where they differ.
    renamed: dict[tuple[str, str], str] = field(default_factory=dict)
    #: stream.quantity cells of the case that are authored, so the mapping reads nothing into
    skipped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.text) and not any(f.level == "error" for f in self.findings)


def num(value: float) -> str:
    """A real in input language: at most 10 significant digits, always with a decimal point."""
    text = f"{value:.10g}".upper()
    return text if any(c in text for c in ".eE") else text + "."


class _Names:
    """Aspen ids per namespace (blocks, streams, components, flowsheet operations)."""

    def __init__(self) -> None:
        self.ids: dict[tuple[str, str], str] = {}
        self.used: dict[str, set[str]] = {}
        self.renamed: dict[tuple[str, str], str] = {}

    def __call__(self, kind: str, raw: str) -> str:
        key = (kind, raw)
        if key in self.ids:
            return self.ids[key]
        used = self.used.setdefault(kind, set())
        name = raw.upper()
        if not _ID.match(name) or name in used:
            base = re.sub(r"[^A-Z0-9-]", "-", raw.upper()).strip("-") or "X"
            name, n = base[:8], 1
            while not _ID.match(name) or name in used:
                suffix = str(n)
                name, n = base[: 8 - len(suffix)].rstrip("-") + suffix, n + 1
        if name != raw:
            self.renamed[key] = name
        used.add(name)
        self.ids[key] = name
        return name


def draft(
    process: Any,
    translation: Any,
    *,
    case: str,
    plant: str,
    release: str = "V14",
    aliases: dict[str, str] | None = None,
) -> AspenDraft:
    """The Aspen Plus input of *translation* (a :class:`.translate.Translation` of *case*) and
    its drafted ``aspen:`` section; findings name what the draft refuses or leaves to review.
    *aliases*: component id -> Aspen databank alias, over the formula looked up by CAS."""
    out = AspenDraft()
    model = translation.model if translation is not None else None
    if model is None:
        out.findings.append(
            Finding(
                SIMULATION_FILE,
                "error",
                UNSUPPORTED,
                f"case {case} does not translate to a simulator model",
                hint="cheme process simulate --check lists why; the draft needs the model",
            )
        )
        return out
    writer = _Writer(process, translation, model, case, plant, release, aliases or {})
    writer.run()
    out.findings = writer.findings
    out.renamed = writer.names.renamed
    out.findings += [
        Finding(
            "process/flowsheet.yaml",
            "info",
            RENAMED,
            f"{kind} {raw} is {name} in the Aspen input",
            ids=[raw],
            hint="Aspen ids take at most 8 characters A-Z, 0-9 and '-'; the mapping uses "
            "Aspen's id",
        )
        for (kind, raw), name in sorted(writer.names.renamed.items())
    ]
    if not any(f.level == "error" for f in out.findings):
        out.text = writer.text()
        out.mapping = writer.mapping()
        out.skipped = writer.skipped
    return out


class _Writer:
    def __init__(self, process, translation, model, case, plant, release, aliases) -> None:
        self.process = process
        self.translation = translation
        self.model = model
        self.case = case
        self.plant = plant
        self.release = release
        self.aliases = aliases
        self.names = _Names()
        self.findings: list[Finding] = []
        self.flowsheet: list[str] = []
        self.paragraphs: list[str] = []
        self.heat: list[str] = []
        self.specs: list[str] = []
        self.comments: list[str] = []
        self.energy_outputs: list[dict[str, Any]] = []
        #: stream.quantity cells of the case that are authored, so not read back from Aspen
        self.skipped: list[str] = []
        #: (block, inlets, outlets) as written, for the tears Aspen needs
        self.edges: list[tuple[str, list[str], list[str]]] = []
        self.components: dict[str, str] = {}
        self.method = ""

    # -- findings ----------------------------------------------------------------------------

    def refuse(self, message: str, ids: list[str], hint: str) -> None:
        self.findings.append(
            Finding(SIMULATION_FILE, "error", UNSUPPORTED, message, ids=ids, hint=hint)
        )

    def review(self, message: str, ids: list[str], hint: str) -> None:
        self.findings.append(
            Finding(SIMULATION_FILE, "warning", REVIEW, message, ids=ids, hint=hint)
        )
        self.comments.append(f"REVIEW {message}")

    # -- the parts -----------------------------------------------------------------------------

    def run(self) -> None:
        if self.release not in RELEASES:
            self.refuse(
                f"release {self.release}: the draft is verified on {', '.join(RELEASES)} only",
                [],
                f"give --release {next(iter(RELEASES))}",
            )
            return
        package = self.model.get("property_package") or ""
        self.method = METHODS.get(package, "")
        if not self.method:
            self.refuse(
                f"property package {package}: no Aspen property method is drafted for it",
                [],
                f"the draft writes {', '.join(METHODS)}; choose the method in Aspen yourself",
            )
        self._components()
        # every cheme id first, so a generated id never takes one of them
        for s in self.model["streams"]:
            if s["kind"] == "material":
                self.names("stream", s["id"])
        for u in self.model["units"]:
            self.names("block", u["id"])
        for u in self.model["units"]:
            self._unit(u)
        if self.model.get("interaction_parameters"):
            self.review(
                "interaction_parameters are not carried: Aspen retrieves its own binary "
                "parameters (PENG-ROB: PRKBV from EOS-LIT)",
                [],
                "compare Aspen's parameters (Methods > Parameters > Binary Interaction) with "
                "the ones in process/simulation.yaml, and enter them where they should apply",
            )

    def _components(self) -> None:
        formulas: dict[str, str] = {}
        missing = []
        for c in self.model["compounds"]:
            alias = self.aliases.get(c["id"]) or _formula(c["cas"])
            if alias is None:
                missing.append(c["id"])
                continue
            formulas[c["id"]] = alias
        if missing:
            self.refuse(
                f"no Aspen alias for {', '.join(missing)}: the formula lookup by CAS needs the "
                "`props` extra (chemicals)",
                missing,
                "install cheme-as-code[props], or give --alias ID=ALIAS",
            )
        shared: dict[str, list[str]] = {}
        for cid, alias in formulas.items():
            shared.setdefault(alias.upper(), []).append(cid)
        for alias, cids in shared.items():
            if len(cids) > 1:
                self.refuse(
                    f"{', '.join(cids)} share the formula {alias}: Aspen names isomers "
                    f"{alias}-1, {alias}-2, ...",
                    cids,
                    "give each one --alias ID=ALIAS (its Aspen alias or databank name)",
                )
        for cid in formulas:
            self.components[cid] = self.names("component", cid)
        self.formulas = {cid: alias.upper() for cid, alias in formulas.items()}
        isomeric = [cid for cid, a in formulas.items() if _carbons(a) >= 4]
        if isomeric:
            self.review(
                f"{', '.join(isomeric)}: the alias is the formula, which isomers share",
                isomeric,
                "check in Components > Specifications that Aspen found the compound you mean "
                "(Aspen names isomers FORMULA-1, FORMULA-2, ...); give --alias where it did not",
            )

    def _sid(self, sid: str) -> str:
        return self.names("stream", sid)

    def _bid(self, uid: str) -> str:
        return self.names("block", uid)

    def _cid(self, cid: str) -> str:
        return self.components.get(cid, cid)

    def _pres(self, spec: dict[str, Any], drop_key: str = "pressure_drop_Pa") -> str:
        """``PRES=`` as Aspen reads it: a value of zero or below is a pressure drop."""
        drop = spec.get(drop_key) or 0.0
        return f"PRES={num(-drop)}" if drop else "PRES=0."

    def _temperature(self, sid: str) -> float | None:
        """A stream's temperature (K) in the case: a feed's, a recycle guess or the value in
        the flowsheet (given, assumed or calculated)."""
        for s in self.model["streams"]:
            if s["id"] == sid and s.get("feed"):
                return s["feed"]["temperature_K"]
        for r in self.model.get("recycles", []):
            if r["stream"] == sid:
                return r["guess"].get("temperature_K")
        fs = self.process.flowsheet
        stream = next((s for s in fs.streams if s.id == sid), None)
        state = stream.state.get(self.case) if stream is not None else None
        q = getattr(state, "temperature", None)
        return to_kelvin(q.value, q.unit or fs.units.temperature) if q is not None else None

    def _block(
        self,
        uid: str,
        model: str,
        ins: list[str],
        outs: list[str],
        body: list[str],
        bid: str | None = None,
    ) -> str:
        bid = bid or self._bid(uid)
        self.edges.append((bid, list(ins), list(outs)))
        self.flowsheet.append(f"    BLOCK {bid} IN={' '.join(ins)} OUT={' '.join(outs)}")
        self.paragraphs.append("\n".join([f"BLOCK {bid} {model}", *(f"    {b}" for b in body)]))
        return bid

    def _energy(self, u: dict[str, Any], key: str, bid: str, node: str) -> None:
        energy = u.get("energies", {}).get(key)
        if not energy:
            return
        sign = 1 if energy in self.translation.entering else -1
        self.energy_outputs.append(
            {
                "path": f"\\Data\\Blocks\\{bid}\\Output\\{node}",
                "unit": "Watt",
                **({"sign": -1} if sign < 0 else {}),
                "to": {"stream": energy, "quantity": "duty"},
            }
        )

    def _unit(self, u: dict[str, Any]) -> None:
        kind, uid, spec = u["type"], u["id"], u["spec"]
        ins = [self._sid(s) for s in u["inlets"]]
        outs = [self._sid(s) for s in u["outlets"]]
        if kind not in BLOCKS:
            self.refuse(
                f"{uid} ({kind}): the draft writes no Aspen block for it",
                [uid],
                f"the draft writes {', '.join(sorted(BLOCKS))}; add the block in Aspen yourself",
            )
            return
        handler = getattr(self, f"_{kind}")
        handler(u, uid, spec, ins, outs)

    # -- units ---------------------------------------------------------------------------------

    def _compressor(self, u, uid, spec, ins, outs) -> None:
        if "stages" in spec or len(outs) != 1:
            self.refuse(
                f"{uid} (compressor): an intercooled machine (stages, condensate outlet) is not "
                "drafted",
                [uid],
                "model it as compressors and coolers, or use MCOMPR in Aspen",
            )
            return
        body = [
            "PARAM TYPE=ISENTROPIC " + self._pressure_set(spec) + f" SEFF={num(spec['efficiency'])}"
        ]
        if spec.get("drive_efficiency"):
            body[0] += f" MEFF={num(spec['drive_efficiency'])}"
        bid = self._block(uid, "COMPR", ins, outs, body)
        self._energy(u, "energy", bid, "BRAKE_POWER")

    def _pressure_set(self, spec: dict[str, Any]) -> str:
        if "outlet_pressure_Pa" in spec:
            return f"PRES={num(spec['outlet_pressure_Pa'])}"
        return f"DELP={num(spec['pressure_increase_Pa'])}"

    def _expander(self, u, uid, spec, ins, outs) -> None:
        if "outlet_pressure_Pa" in spec:
            pressure = f"PRES={num(spec['outlet_pressure_Pa'])}"
        else:
            pressure = f"DELP={num(spec['pressure_drop_Pa'])}"  # a turbine's DELP is the drop
        body = [
            f"PARAM TYPE=ISENTROPIC {pressure} SEFF={num(spec['efficiency'])} MODEL-TYPE=TURBINE"
        ]
        if spec.get("drive_efficiency"):
            body[0] += f" MEFF={num(spec['drive_efficiency'])}"
        bid = self._block(uid, "COMPR", ins, outs, body)
        self._energy(u, "energy", bid, "BRAKE_POWER")

    def _pump(self, u, uid, spec, ins, outs) -> None:
        body = [f"PARAM {self._pressure_set(spec)} EFF={num(spec['efficiency'])}"]
        if spec.get("drive_efficiency"):
            self.review(
                f"{uid} (pump): drive_efficiency is not carried; the mapped duty is the shaft "
                "power",
                [uid],
                "set the driver efficiency (DEFF) in Aspen and map its electricity, or keep "
                "the shaft power",
            )
        bid = self._block(uid, "PUMP", ins, outs, body)
        self._energy(u, "energy", bid, "BRAKE_POWER")

    def _heating(self, spec: dict[str, Any]) -> str:
        if "outlet_temperature_K" in spec:
            return f"TEMP={num(spec['outlet_temperature_K'])}"
        return f"DUTY={num(spec['duty_kW'] * 1000.0)}"

    def _heater(self, u, uid, spec, ins, outs) -> None:
        body = [f"PARAM {self._heating(spec)} {self._pres(spec)}"]
        model = "HEATER" if len(outs) == 1 else "FLASH2"  # gas, then condensate
        bid = self._block(uid, model, ins, outs, body)
        self._energy(u, "energy", bid, "QCALC")

    _cooler = _heater

    def _valve(self, u, uid, spec, ins, outs) -> None:
        if "outlet_pressure_Pa" in spec:
            body = [f"PARAM P-OUT={num(spec['outlet_pressure_Pa'])}"]
        else:
            body = [f"PARAM P-DROP={num(spec['pressure_drop_Pa'])}"]
        self._block(uid, "VALVE", ins, outs, body)

    def _mixer(self, u, uid, spec, ins, outs) -> None:
        self._block(uid, "MIXER", ins, outs, [])

    def _splitter(self, u, uid, spec, ins, outs) -> None:
        fractions = spec["fractions"]
        pairs = [f"{outs[i]} {num(fractions[i])}" for i in range(len(outs) - 1)]
        self._block(uid, "FSPLIT", ins, outs, ["FRAC " + " / ".join(pairs)])

    def _flash(self, u, uid, spec, ins, outs) -> None:
        t, p = spec.get("temperature_K"), spec.get("pressure_Pa")
        if t is not None and p is not None:
            param = f"TEMP={num(t)} PRES={num(p)}"
        elif t is not None:
            param = f"TEMP={num(t)} PRES=0."
        elif p is not None:
            param = f"PRES={num(p)} DUTY=0."
        else:
            param = "PRES=0. DUTY=0."  # adiabatic at the lowest inlet pressure, as DWSIM
        bid = self._block(uid, "FLASH2", ins, outs, [f"PARAM {param}"])  # vapour, then liquid
        self._energy(u, "energy", bid, "QCALC")

    def _heat_exchanger(self, u, uid, spec, ins, outs) -> None:
        t = [self._temperature(s) for s in u["inlets"]]
        if None in t or t[0] == t[1]:
            unknown = [s for s, x in zip(u["inlets"], t, strict=True) if x is None]
            why = f"no temperature for {', '.join(unknown)}" if unknown else "equal temperatures"
            self.refuse(
                f"{uid} (heat exchanger): cannot tell the hot inlet: the case gives {why}",
                [uid],
                "run cheme process simulate --fill first, or give the inlet temperatures",
            )
            return
        hot = 0 if t[0] > t[1] else 1
        cold = 1 - hot
        hbid = self.names("block", f"{uid}-H")
        cbid = self.names("block", f"{uid}-C")
        side = {"hot": (ins[hot], outs[hot], hbid), "cold": (ins[cold], outs[cold], cbid)}
        if "duty_kW" in spec:
            w = spec["duty_kW"] * 1000.0
            for name, duty in (("hot", -w), ("cold", w)):
                s_in, s_out, bid = side[name]
                drop = {"pressure_drop_Pa": spec.get(f"{name}_pressure_drop_Pa", 0.0)}
                self._block(
                    uid,
                    "HEATER",
                    [s_in],
                    [s_out],
                    [f"PARAM DUTY={num(duty)} {self._pres(drop)}"],
                    bid=bid,
                )
            joined = "with the duty on both"
        else:
            q = self.names("stream", f"Q{uid}")
            self.heat.append(q)
            joined = f"joined by heat stream {q}"
            given = "hot" if "hot_outlet_temperature_K" in spec else "cold"
            other = "cold" if given == "hot" else "hot"
            s_in, s_out, bid = side[given]
            drop = {"pressure_drop_Pa": spec.get(f"{given}_pressure_drop_Pa", 0.0)}
            temperature = spec[f"{given}_outlet_temperature_K"]
            self._block(
                uid,
                "HEATER",
                [s_in],
                [s_out, q],
                [f"PARAM TEMP={num(temperature)} {self._pres(drop)}"],
                bid=bid,
            )
            s_in, s_out, bid = side[other]
            drop = {"pressure_drop_Pa": spec.get(f"{other}_pressure_drop_Pa", 0.0)}
            self._block(uid, "HEATER", [s_in, q], [s_out], [f"PARAM {self._pres(drop)}"], bid=bid)
        self.comments.append(
            f"{uid}: two-stream exchanger as {hbid} (hot, {u['inlets'][hot]}) and {cbid} "
            f"(cold, {u['inlets'][cold]}) {joined}; no approach check"
        )

    def _shortcut_column(self, u, uid, spec, ins, outs) -> None:
        lk, hk = self._cid(spec["light_key"]), self._cid(spec["heavy_key"])
        recovl = self._recovery(u, spec["light_key"])
        recovh = self._recovery(u, spec["heavy_key"])
        if recovl is None or recovh is None:
            recovl, recovh = recovl or 0.999, recovh or 0.01
            self.review(
                f"{uid} (shortcut column): the case gives no distillate and bottoms flows to "
                "start the key recoveries from; the design specs start from "
                f"RECOVL {num(recovl)} and RECOVH {num(recovh)}",
                [uid],
                "run cheme process simulate --fill first, or start DSTWU near the expected split",
            )
        param = (
            f"PARAM LIGHTKEY={lk} RECOVL={num(recovl)} HEAVYKEY={hk} RECOVH={num(recovh)} "
            f"PTOP={num(spec['condenser_pressure_Pa'])} PBOT={num(spec['reboiler_pressure_Pa'])} "
            f"RR={num(spec['reflux_ratio'])}"
        )
        if spec["condenser"] == "partial":
            param += " RDV=1."  # all-vapour distillate
        bid = self._block(uid, "DSTWU", ins, outs, [param])  # distillate, then bottoms
        limits = ("1E-10", "0.9999999999")
        for target, stream, key, variable in (
            (spec["light_key_in_bottoms"], outs[1], lk, "RECOVL"),
            (spec["heavy_key_in_distillate"], outs[0], hk, "RECOVH"),
        ):
            ds = self.names("spec", f"{uid}{variable[-1]}")
            # 1 % of the target: near full recovery the key's fraction follows 1 - RECOVL, and a
            # tighter tolerance asks for RECOVL beyond the secant's step (V14 stopped with
            # "manipulated parameter not changing" at 1e-4 on methanol-1's C202)
            tol = max(abs(target) * 1e-2, 1e-12)
            self.specs.append(
                "\n".join(
                    [
                        f"DESIGN-SPEC {ds}",
                        f"    DEFINE X MOLE-FRAC STREAM={stream} SUBSTREAM=MIXED COMPONENT={key}",
                        f'    SPEC "X" TO "{num(target)}"',
                        f'    TOL-SPEC "{num(tol)}"',
                        f"    VARY BLOCK-VAR BLOCK={bid} VARIABLE={variable} SENTENCE=PARAM",
                        f'    LIMITS "{limits[0]}" "{limits[1]}"',
                    ]
                )
            )
        self.comments.append(
            f"{uid}: DSTWU takes recoveries; design specs vary RECOVL and RECOVH to the "
            "model's key mole fractions"
        )
        self._energy(u, "reboiler", bid, "REB_DUTY")
        self._energy(u, "condenser", bid, "COND_DUTY")

    def _recovery(self, u: dict[str, Any], cid: str) -> float | None:
        """The share of *cid* that goes to a column's distillate (its first outlet) in the
        case's stream values, or None where they are not given."""
        from chemeascode.domains.process.model import stream_flows

        streams = {s.id: s for s in self.process.flowsheet.streams}
        flows = []
        for sid in u["outlets"][:2]:
            stream = streams.get(sid)
            found = stream_flows(self.process, stream, self.case) if stream else None
            if found is None or found.components is None:
                return None
            flows.append(found.components.get(cid, 0.0))
        total = sum(flows)
        if total <= 0:
            return None
        return min(max(flows[0] / total, 1e-9), 1 - 1e-9)

    def _component_separator(self, u, uid, spec, ins, outs) -> None:
        target = outs[spec.get("recovery_outlet", 0)]
        comps = [c["id"] for c in self.model["compounds"]]
        recoveries = spec["recoveries"]
        body = [
            f"FRAC STREAM={target} SUBSTREAM=MIXED COMPS={' '.join(self._cid(c) for c in comps)} "
            f"FRACS={' '.join(num(recoveries.get(c, 0.0)) for c in comps)}"
        ]
        self._block(uid, "SEP", ins, outs, body)
        if u.get("energies", {}).get("energy"):
            self.review(
                f"{uid} (component separator): its energy imbalance is not mapped (its sign is "
                "not established)",
                [uid],
                "map the separator's duty yourself if the study needs it",
            )

    def _reactor_heat(self, uid: str, kind: str, spec: dict[str, Any]) -> str | None:
        mode = spec.get("mode")
        if mode == "outlet_temperature":
            return f"TEMP={num(spec['outlet_temperature_K'])}"
        if mode == "adiabatic":
            return "DUTY=0."
        self.refuse(
            f"{uid} ({kind}): mode isothermal (outlet at the inlet temperature) has no Aspen "
            "keyword in this block",
            [uid],
            f"give specs.{uid}.mode: outlet_temperature with outlet_temperature",
        )
        return None

    def _conversion_reactor(self, u, uid, spec, ins, outs) -> None:
        heat = self._reactor_heat(uid, "conversion reactor", spec)
        if len(outs) != 1:
            self.refuse(
                f"{uid} (conversion reactor): RSTOIC has one outlet; the step has {len(outs)}",
                [uid],
                "give the reactor one outlet and a flash after it",
            )
            return
        if heat is None:
            return
        body = [f"PARAM {heat} {self._pres(spec)}"]
        for n, r in enumerate(spec["reactions"], 1):
            terms = " / ".join(f"{self._cid(c)} {num(v)}" for c, v in r["stoichiometry"].items())
            body.append(f"STOIC {n} MIXED {terms}")
        for n, r in enumerate(spec["reactions"], 1):
            body.append(f"CONV {n} MIXED {self._cid(r['base'])} {num(r['conversion'])}")
        if len(spec["reactions"]) > 1:
            self.review(
                f"{uid} (conversion reactor): RSTOIC applies the conversions in parallel on the "
                "inlet unless SERIES=YES",
                [uid],
                "set Reactions > Reactions occur in series where the model means them in turn",
            )
        bid = self._block(uid, "RSTOIC", ins, outs, body)
        self._energy(u, "energy", bid, "QCALC")

    def _equilibrium_reactor(self, u, uid, spec, ins, outs) -> None:
        heat = self._reactor_heat(uid, "equilibrium reactor", spec)
        if heat is None:
            return
        reactions = spec["reactions"]
        body = [f"PARAM NREAC={len(reactions)} {heat} {self._pres(spec)}"]
        for n, r in enumerate(reactions, 1):
            terms = " / ".join(f"{self._cid(c)} {num(v)} *" for c, v in r["stoichiometry"].items())
            body.append(f"STOIC {n} {terms}")
        approaches = [f"{n} {num(r.get('approach_K') or 0.0)}" for n, r in enumerate(reactions, 1)]
        body.append("TAPP-SPEC " + " / ".join(approaches))
        given = [r["id"] for r in reactions if r.get("ln_k")]
        if given:
            self.review(
                f"{uid}: REQUIL takes the equilibrium constants from Gibbs energies; the "
                f"correlation of {', '.join(given)} is not carried",
                [uid, *given],
                "compare the equilibrium with the correlation, or model the reactor otherwise",
            )
        if len(outs) == 1:  # REQUIL takes a vapour and a liquid outlet
            outs = [*outs, self.names("stream", f"{uid}L")]
            self.comments.append(f"{uid}: liquid outlet {outs[1]} added (REQUIL takes two)")
        bid = self._block(uid, "REQUIL", ins, outs, body)
        self._energy(u, "energy", bid, "QCALC")

    def _gibbs_reactor(self, u, uid, spec, ins, outs) -> None:
        heat = self._reactor_heat(uid, "Gibbs reactor", spec)
        if heat is None:
            return
        if len(outs) != 1:
            self.refuse(
                f"{uid} (Gibbs reactor): the draft writes one outlet; the step has {len(outs)}",
                [uid],
                "give the reactor one outlet and a flash after it",
            )
            return
        products = set(spec.get("components") or [])
        if products and products != {c["id"] for c in self.model["compounds"]}:
            self.review(
                f"{uid}: RGIBBS considers every component a product; the model names "
                f"{', '.join(sorted(products))}",
                [uid],
                "restrict the products (Products tab) to the model's components",
            )
        bid = self._block(uid, "RGIBBS", ins, outs, [f"PARAM {heat} {self._pres(spec)}"])
        self._energy(u, "energy", bid, "QCALC")

    # -- output --------------------------------------------------------------------------------

    def _feed(self, sid: str, state: dict[str, Any]) -> str:
        fractions = " / ".join(
            f"{self._cid(c)} {num(x)}" for c, x in state["mole_fractions"].items() if x > 0
        )
        return "\n".join(
            [
                f"STREAM {self._sid(sid)}",
                f"    SUBSTREAM MIXED TEMP={num(state['temperature_K'])} "
                f"PRES={num(state['pressure_Pa'])} MASS-FLOW={num(state['mass_flow_kg_s'])}",
                f"    MOLE-FRAC {fractions}",
            ]
        )

    def text(self) -> str:
        prefix, pure = RELEASES[self.release]
        banks = [f"'{prefix} {b}'" for b in (pure, "AQUEOUS", "SOLIDS", "INORGANIC")]
        title = re.sub(r"[^A-Za-z0-9 ._()-]", "", f"{self.plant} case {self.case}")
        lines = [
            f"; {self.plant}, case {self.case}: drafted by cheme process aspen-input from",
            "; process/flowsheet.yaml and process/simulation.yaml (simulator model "
            f"{self.translation.fingerprint}).",
            "; A draft to review in Aspen Plus, then save as .bkp and commit (ADR 0109).",
            *(
                f"; renamed {kind} {raw} -> {name}"
                for (kind, raw), name in sorted(self.names.renamed.items())
            ),
            *(f"; {c}" for c in self.comments),
            "",
            f"TITLE '{title}'",
            "IN-UNITS SI",
            "DEF-STREAMS CONVEN ALL",
            *([f"DEF-STREAMS HEAT {' '.join(self.heat)}"] if self.heat else []),
            "DATABANKS " + " / ".join(banks) + " / NOASPENPCD",
            "PROP-SOURCES " + " / ".join(banks),
            "COMPONENTS",
            " /\n".join(f"    {self.components[c]} {a}" for c, a in self.formulas.items()),
            f"PROPERTIES {self.method}",
            "FLOWSHEET",
            *self.flowsheet,
        ]
        for s in self.model["streams"]:
            if s.get("feed"):
                lines.append(self._feed(s["id"], s["feed"]))
        tears = self.model.get("recycles", [])
        tears = self._needed(tears)
        keys = ("temperature_K", "pressure_Pa", "mass_flow_kg_s", "mole_fractions")
        for r in tears:  # the first guess of each tear, as Aspen's estimate
            if all(r["guess"].get(k) is not None for k in keys):
                lines.append(self._feed(r["stream"], r["guess"]))
        lines += self.paragraphs
        lines += self.specs
        if tears:
            block = self.names("conv", "TEARS")
            lines += [
                f"CONVERGENCE {block} BROYDEN",
                "    TEAR " + " / ".join(self._sid(r["stream"]) for r in tears),
                "    PARAM MAXIT=200",
            ]
        return "\n".join(lines) + "\n"

    def _needed(self, tears: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The model's tears that Aspen's flowsheet needs: Aspen refuses a tear on no cycle of
        its own (the two-heater exchanger leaves no cycle through the exchanger), so a tear is
        dropped when the others already break every cycle."""
        keep = list(tears)
        for r in list(tears):
            rest = {self._sid(t["stream"]) for t in keep if t is not r}
            if not _cyclic(self.edges, rest):
                keep.remove(r)
                self.comments.append(
                    f"tear {r['stream']} not needed in Aspen's flowsheet (the other tears break "
                    "every cycle)"
                )
        return keep

    def _authored(self, stream: str, quantity: str) -> bool:
        """Whether the case's *quantity* of *stream* is the engineer's value (any provenance
        but calculated): the draft reads no Aspen result into it, and lists it in
        :attr:`skipped`, since ``cheme validate`` refuses an output onto it."""
        for s in self.process.flowsheet.streams:
            if s.id == stream:
                cell = s.model_dump(mode="json", by_alias=True, exclude_defaults=True)
                cell = ((cell.get("state") or {}).get(self.case) or {}).get(quantity)
                if isinstance(cell, dict) and cell.get("provenance") != "calculated":
                    self.skipped.append(f"{stream}.{quantity}")
                    return True
        return False

    def mapping(self) -> dict[str, Any]:
        """The drafted ``aspen:`` section: components, the feeds as writes, every simulated
        stream and every mapped duty as outputs."""
        fs = self.process.flowsheet
        from chemeascode.domains.process.schema import FLOW_UNITS

        writes: list[dict[str, Any]] = []
        mass = FLOW_UNITS.get(fs.units.flow, ("", 1.0))[0] == "mass"
        for s in self.model["streams"]:
            if not s.get("feed"):
                continue
            sid, aid = s["id"], self._sid(s["id"])
            base = f"\\Data\\Streams\\{aid}\\Input"
            writes += [
                {
                    "path": f"{base}\\TEMP\\MIXED",
                    "unit": "K",
                    "from": {"stream": sid, "quantity": "temperature"},
                },
                {
                    "path": f"{base}\\PRES\\MIXED",
                    "unit": "N/sqm",
                    "from": {"stream": sid, "quantity": "pressure"},
                },
            ]
            if mass:
                writes.append(
                    {
                        "path": f"{base}\\TOTFLOW\\MIXED",
                        "unit": "kg/sec",
                        "require": [{"path": f"{base}\\FLOWBASE\\MIXED", "token": "MASS"}],
                        "from": {"stream": sid, "quantity": "flow"},
                    }
                )
            writes.append(
                {
                    "path": f"{base}\\FLOW\\MIXED\\{{component}}",
                    "basis": "mole_fraction",
                    "require": [{"path": f"{base}\\BASIS\\MIXED", "token": "MOLE-FRAC"}],
                    "from": {"stream": sid, "quantity": "composition"},
                }
            )
        outputs: list[dict[str, Any]] = []
        for quantity, node, unit in (
            ("temperature", "RES_TEMP", "K"),
            ("pressure", "RES_PRES", "N/sqm"),
            ("flow", "RES_MASSFLOW", "kg/sec"),
            ("composition", "MOLEFRAC\\MIXED\\{component}", None),
        ):
            free = [s for s in self.translation.outlets if not self._authored(s, quantity)]
            plain = [s for s in free if self._sid(s) == s]
            groups = [("{stream}", plain)] if plain else []
            groups += [(self._sid(s), [s]) for s in free if s not in plain]
            for aspen, cheme in groups:
                target = {"streams": cheme} if aspen == "{stream}" else {"stream": cheme[0]}
                outputs.append(
                    {
                        "path": f"\\Data\\Streams\\{aspen}\\Output\\{node}",
                        **({"unit": unit} if unit else {"basis": "mole_fraction"}),
                        "to": {**target, "quantity": quantity},
                    }
                )
        outputs += [o for o in self.energy_outputs if not self._authored(o["to"]["stream"], "duty")]
        name = self.plant
        return {
            "release": self.release,
            "model": f"{name} Aspen Plus {self.method} (drafted by cheme process aspen-input; "
            "review before use)",
            "input": f"process/aspen/{name}.bkp",
            "files": [f"process/aspen/{name}.bkp"],
            "components": dict(self.components),
            "writes": writes,
            "outputs": outputs,
        }


def _cyclic(edges: list[tuple[str, list[str], list[str]]], torn: set[str]) -> bool:
    """Whether the blocks joined by their streams (heat streams included), less the *torn*
    streams, still hold a cycle."""
    producer = {s: b for b, _, outs in edges for s in outs}
    after: dict[str, set[str]] = {b: set() for b, _, _ in edges}
    for b, ins, _ in edges:
        for s in ins:
            if s in producer and s not in torn:
                after[producer[s]].add(b)
    state: dict[str, int] = {}

    def visit(b: str) -> bool:
        state[b] = 1
        for nxt in after[b]:
            if state.get(nxt) == 1 or (nxt not in state and visit(nxt)):
                return True
        state[b] = 2
        return False

    return any(b not in state and visit(b) for b in after)


def _formula(cas: str) -> str | None:
    """The molecular formula of *cas* (chemicals, extra ``props``), or None."""
    try:
        from chemicals.identifiers import search_chemical
    except ImportError:
        return None
    try:
        return search_chemical(cas).formula
    except Exception:  # noqa: BLE001 - an unknown CAS is a missing alias
        return None


def _carbons(formula: str) -> int:
    """Carbon atoms of a Hill formula (``C4H10`` 4, ``Cl2`` 0)."""
    found = re.match(r"^C(\d*)(?![a-z])", formula)
    return int(found.group(1) or 1) if found else 0
