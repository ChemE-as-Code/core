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
from chemeascode.foundation.units import to_kelvin, to_kpa_abs

#: Release -> (databank prefix, pure-component bank). Only V14 has been run.
RELEASES = {"V14": ("APV140", "PURE40")}
#: The simulator model's property package -> the Aspen property method.
METHODS = {
    "Peng-Robinson (PR)": "PENG-ROB",
    "Soave-Redlich-Kwong (SRK)": "RK-SOAVE",
    "NRTL": "NRTL",
    "UNIQUAC": "UNIQUAC",
}
#: Activity-coefficient method -> the binary-parameter bank it retrieves from (ideal vapour: the
#: VLE-IG set): without it in DATABANKS and PROP-SOURCES, V14 says every NRTL pair is zero
#: (GM05I.1). Hayden-O'Connell variants (NRTL-HOC) would take VLE-HOC; none is drafted.
BINARY_BANKS = {"NRTL": "VLE-IG", "UNIQUAC": "VLE-IG"}
#: The binary parameter each of these retrieves. A COM run of the ``.bkp`` does not retrieve it
#: as the batch engine does (core#593), so the draft asks the engine to print it
#: (``PROPERTY-REP PARAMS``) for the engineer to write into the input.
ACTIVITY_PARAMETER = {"NRTL": "NRTL", "UNIQUAC": "UNIQ"}
#: Aspen property method -> its binary parameter of kij (KAIJ, KBIJ, KCIJ, TLOWER, TUPPER;
#: kij = kji), which the plant's interaction_parameters are written as.
KIJ_PARAMETERS = {"PENG-ROB": "PRKBV", "RK-SOAVE": "RKSKBV"}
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
    "multi_stream_exchanger": "MHEATX",
    "shortcut_column": "DSTWU",
    "distillation_column": "RADFRAC",
    "component_separator": "SEP",
    "conversion_reactor": "RSTOIC",
    "equilibrium_reactor": "REQUIL",
    "gibbs_reactor": "RGIBBS",
}
#: CAS -> the Aspen alias seen to name that compound on V14 (a one-component flash at 101.325 kPa
#: gave its normal boiling point), for formulas isomers share: the formula alone names another
#: isomer or none (C12H18 is 1,3,5-triethylbenzene, C8H18O a 380 K ether; C8H10, C2H6O and
#: C2H4O2 are no aliases), and the draft asks for no review of these.
KNOWN_ALIASES = {
    "75-07-0": "C2H4O-1",  # acetaldehyde (293.9 K)
    "75-21-8": "C2H4O-2",  # ethylene oxide (283.2 K)
    "64-17-5": "C2H6O-2",  # ethanol
    "64-19-7": "C2H4O2-1",  # acetic acid
    "123-72-8": "C4H8O-1",  # n-butanal
    "78-84-2": "C4H8O-2",  # isobutanal
    "71-36-3": "C4H10O-1",  # n-butanol
    "78-83-1": "C4H10O-3",  # isobutanol
    "141-78-6": "C4H8O2-3",  # ethyl acetate
    "104-76-7": "C8H18O-3",  # 2-ethylhexanol (457.6 K)
    "109-21-7": "C8H16O2-D1",  # n-butyl butyrate (438.0 K)
    "1310-73-2": "NAOH",  # sodium hydroxide (the Hill formula HNaO is no alias)
    "71-43-2": "C6H6",  # benzene
    "108-88-3": "C7H8",  # toluene
    "100-42-5": "C8H8",  # styrene
    "92-52-4": "C12H10",  # biphenyl (Aspen: diphenyl)
    "115-07-1": "C3H6-2",  # propylene
    "100-41-4": "C8H10-4",  # ethylbenzene
    "98-82-8": "C9H12-2",  # cumene (isopropylbenzene)
    "105-05-5": "C10H14-8",  # 1,4-diethylbenzene
    "100-18-5": "C12H18-D2",  # 1,4-diisopropylbenzene
    "717-74-8": "C15H24-D1",  # 1,3,5-triisopropylbenzene
    "605-01-6": "C16H26-D1",  # pentaethylbenzene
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
    #: feed stream.quantity cells that are calculated, so the mapping writes nothing from them
    unwritten: list[str] = field(default_factory=list)
    #: stream.quantity cells of outlets without flow in the case: Aspen gives them no state
    stateless: list[str] = field(default_factory=list)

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

    def __call__(self, kind: str, raw: str, width: int = 8) -> str:
        """The Aspen id of *raw*; *width*: its most characters (an MHEATX's id takes four on
        V14)."""
        key = (kind, raw)
        if key in self.ids:
            return self.ids[key]
        used = self.used.setdefault(kind, set())
        name = raw.upper()

        def fits(name: str) -> bool:
            return bool(_ID.match(name)) and len(name) <= width and name not in used

        if not fits(name):
            base = re.sub(r"[^A-Z0-9-]", "-", raw.upper()).strip("-") or "X"
            name, n = base[:width], 1
            while not fits(name):
                suffix = str(n)
                name, n = base[: width - len(suffix)].rstrip("-") + suffix, n + 1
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
        out.unwritten = writer.unwritten
        out.stateless = writer.stateless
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
        #: stream.quantity cells of a feed that are calculated, so not written (the input
        #: file's value stands)
        self.unwritten: list[str] = []
        #: outlet stream.quantity cells not read back: the stream has no flow in the case
        self.stateless: list[str] = []
        #: (block, inlets, outlets) as written, for the tears Aspen needs
        self.edges: list[tuple[str, list[str], list[str]]] = []
        self.components: dict[str, str] = {}
        self.method = ""
        #: the PROP-DATA paragraph of the plant's kij, or ""
        self.properties = ""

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
            self.names("block", u["id"], 4 if u["type"] == "multi_stream_exchanger" else 8)
        for u in self.model["units"]:
            self._unit(u)
        self._interaction_parameters()
        if self.method in BINARY_BANKS:
            parameter = ACTIVITY_PARAMETER[self.method]
            self.review(
                f"{self.method} takes its {parameter} binary parameters from "
                f"{BINARY_BANKS[self.method]}, which Aspen's batch engine retrieves but a COM "
                "run of the .bkp does not: run as drafted, the liquid would be ideal (core#593)",
                [],
                f"run the draft once in the engine (it has PROPERTY-REP PARAMS), copy the "
                f"retrieved {parameter} tables into PROP-DATA {parameter}-1 as BPVAL rows (both "
                "directions), then save the .bkp; simulate refuses a model without them",
            )

    def _interaction_parameters(self) -> None:
        """The plant's kij (process/simulation.yaml) as a PROP-DATA paragraph, which replaces
        what Aspen retrieves for those pairs; Aspen keeps its own for every other pair."""
        pairs = self.model.get("interaction_parameters") or []
        if not pairs:
            return
        parameter = KIJ_PARAMETERS.get(self.method)
        if parameter is None:
            self.review(
                f"interaction_parameters are not carried: no kij parameter is drafted for "
                f"{self.method}",
                [],
                "enter the kij of process/simulation.yaml in Methods > Parameters > Binary "
                "Interaction",
            )
            return
        rows = []
        for p in pairs:
            a, b = (self._cid(c) for c in p["components"])
            # KAIJ KBIJ KCIJ TLOWER TUPPER: kij constant over Aspen's default range (0-1000 K)
            rows.append(f"    BPVAL {a} {b} {num(p['kij'])} 0. 0. 0. 1000.")
        self.properties = "\n".join(
            [f"PROP-DATA {parameter}-1", "    IN-UNITS SI", f"    PROP-LIST {parameter}", *rows]
        )
        self.comments.append(
            f"{parameter}: the kij of process/simulation.yaml for "
            + ", ".join("/".join(p["components"]) for p in pairs)
            + "; every other pair keeps Aspen's"
        )

    def _components(self) -> None:
        formulas: dict[str, str] = {}
        missing = []
        checked: set[str] = set()  # aliases from KNOWN_ALIASES
        # every component of process/materials.yaml, not only the model's (those in a feed): the
        # mapping lists them all (ADR 0097), and Aspen reads a mole fraction only of its own
        used = [c["id"] for c in self.model["compounds"]]
        cas = {c["id"]: c["cas"] for c in self.model["compounds"]}
        for cid, comp in self.process.components().items():
            if cid not in cas:
                used.append(cid)
                cas[cid] = getattr(comp, "cas", None) or ""
        self.all_components = used
        for c in ({"id": cid, "cas": cas[cid]} for cid in used):
            known = KNOWN_ALIASES.get(c["cas"])
            if known and c["id"] not in self.aliases:
                checked.add(c["id"])
            alias = self.aliases.get(c["id"]) or known or (_formula(c["cas"]) if c["cas"] else None)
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
        isomeric = [
            cid
            for cid, a in formulas.items()
            if cid not in checked and cid not in self.aliases and _carbons(a) >= 2
        ]
        if isomeric:
            comps = self.process.components()
            tb = {
                cid: comps[cid].normal_boiling_point
                for cid in isomeric
                if cid in comps and getattr(comps[cid], "normal_boiling_point", None)
            }
            named = ", ".join(
                f"{cid} ({self.formulas[cid]}, Tb {tb[cid]:.1f} K)"
                if cid in tb
                else f"{cid} ({self.formulas[cid]})"
                for cid in isomeric
            )
            self.review(
                f"{named}: the alias is the formula, which isomers share; Aspen may find another "
                "compound or none",
                isomeric,
                "check in Components > Specifications that Aspen found the compound you mean: "
                "its normal boiling point (a one-component flash at 101.325 kPa) should be "
                "within a few K of materials.yaml's; give --alias ID=ALIAS where it is not (Aspen "
                "names isomers FORMULA-1, FORMULA-2, ...)",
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

    def _pressure(self, sid: str) -> float | None:
        """A stream's pressure (Pa) in the case, as :meth:`_temperature`."""
        for s in self.model["streams"]:
            if s["id"] == sid and s.get("feed"):
                return s["feed"]["pressure_Pa"]
        for r in self.model.get("recycles", []):
            if r["stream"] == sid and r["guess"].get("pressure_Pa") is not None:
                return r["guess"]["pressure_Pa"]
        fs = self.process.flowsheet
        stream = next((s for s in fs.streams if s.id == sid), None)
        state = stream.state.get(self.case) if stream is not None else None
        q = getattr(state, "pressure", None)
        kpa = to_kpa_abs(q.value, q.unit or fs.units.pressure) if q is not None else None
        return kpa * 1000.0 if kpa is not None else None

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
        if "stages" in spec:
            self._cooled_compressor(u, uid, spec, ins, outs)
            return
        if len(outs) != 1:
            self.refuse(
                f"{uid} (compressor): a condensate outlet needs coolers (stages, "
                "outlet_temperature)",
                [uid],
                "give the compressor its coolers, or remove the second outlet",
            )
            return
        body = [
            "PARAM TYPE=ISENTROPIC " + self._pressure_set(spec) + f" SEFF={num(spec['efficiency'])}"
        ]
        if spec.get("drive_efficiency"):
            body[0] += f" MEFF={num(spec['drive_efficiency'])}"
        bid = self._block(uid, "COMPR", ins, outs, body)
        self._energy(u, "energy", bid, "BRAKE_POWER")

    def _cooled_compressor(self, u, uid, spec, ins, outs) -> None:
        """A compressor with coolers as one MCOMPR: DWSIM's stages of equal pressure ratio,
        each cooled to the outlet temperature with the cooler's pressure drop, the ratio such
        that the gas leaves the last cooler at the outlet pressure. MCOMPR's own equal ratio
        leaves the coolers' drops out, so each stage's discharge pressure is written."""
        if spec.get("path") == "polytropic":
            self.refuse(
                f"{uid} (compressor): the polytropic path of a cooled compressor is not drafted",
                [uid],
                "give an isentropic efficiency, or set MCOMPR's polytropic model in Aspen",
            )
            return
        n, drop = int(spec["stages"]), spec.get("cooler_pressure_drop_Pa") or 0.0
        start = self._pressure(u["inlets"][0])
        target = spec.get("outlet_pressure_Pa")
        if start is not None and target is None:
            target = start + spec["pressure_increase_Pa"]
        if start is None or target is None:
            self.refuse(
                f"{uid} (compressor): no inlet pressure in case {self.case} to set the stage "
                "pressures from",
                [uid],
                "run cheme process simulate --fill first, or give the inlet pressure",
            )
            return
        discharges = _stage_discharges(start, target, drop, n)
        if discharges is None:
            self.refuse(
                f"{uid} (compressor): the outlet pressure is below the inlet less the coolers' "
                "pressure drops",
                [uid],
                "check outlet_pressure and pressure_drop",
            )
            return
        meff = f" MEFF={num(spec['drive_efficiency'])}" if spec.get("drive_efficiency") else ""
        stages = [
            f"{k} PRES={num(p)} SEFF={num(spec['efficiency'])}{meff}"
            for k, p in enumerate(discharges, 1)
        ]
        coolers = [
            f"{k} TEMP={num(spec['outlet_temperature_K'])} PDROP={num(drop)}"
            for k in range(1, n + 1)
        ]
        products = f"{outs[0]} {n}" + (f" / {outs[1]} GLOBAL L" if len(outs) == 2 else "")
        body = [
            f"PARAM NSTAGE={n} TYPE=ISENTROPIC PRES={num(discharges[-1])}",
            f"FEEDS {ins[0]} 1",
            f"PRODUCTS {products}",
            "COMPR-SPECS " + " / &\n        ".join(stages),
            "COOLER-SPECS " + " / &\n        ".join(coolers),
        ]
        bid = self._block(uid, "MCOMPR", ins, outs, body)
        self._energy(u, "energy", bid, "WNET")  # the stages' brake power, so MEFF included
        self._energy(u, "cooling", bid, "QNET")
        self.comments.append(
            f"{uid}: MCOMPR of {n} stage(s), the discharge pressures from the inlet pressure of "
            f"case {self.case} ({num(start)} Pa)"
            + ("; each cooler's liquid leaves by " + outs[1] if len(outs) == 2 else "")
        )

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
        products = self._column_flows(u)
        if self.method in BINARY_BANKS:
            # V14's DSTWU gives a negative minimum stage count with activity coefficients (#580)
            recoveries = {cid: self._recovery(products, cid) for cid in self.all_components}
            if any(recoveries[key] is None for key in (spec["light_key"], spec["heavy_key"])):
                self.refuse(
                    f"{uid}: {self.method} shortcut needs outlet component flows for SEP",
                    [uid],
                    "run cheme process simulate --fill first",
                )
                return
            split = {cid: value for cid, value in recoveries.items() if value is not None}
            self._component_separator(u, uid, {"recoveries": split}, ins, outs)
            self.review(
                f"{uid}: {self.method} shortcut uses the case split in SEP without column duties",
                [uid],
                "check the split and calculate condenser and reboiler duties separately",
            )
            return
        lk, hk = self._cid(spec["light_key"]), self._cid(spec["heavy_key"])
        top, bottom = products
        if self.method == "PENG-ROB":
            present = {
                self.formulas[c]
                for c, value in (bottom or {}).items()
                if value > 0 and c in self.formulas
            }
            if "H2O" in present and present.intersection({"C2H6S-2", "CH4S", "H2S"}):
                if top is None:
                    self.refuse(
                        f"{uid}: water and sulfide may split into two liquids in the bottoms",
                        [uid],
                        "fill both product flows and compositions to draft a SEP",
                    )
                    return
                recoveries = {}
                for c in self.all_components:
                    distillate = top.get(c, 0.0)
                    total = distillate + bottom.get(c, 0.0)
                    if total:
                        recoveries[c] = distillate / total
                self._component_separator(u, uid, {"recoveries": recoveries}, ins, outs)
                self.review(
                    f"{uid}: water and sulfide may split into two liquids in the bottoms. "
                    "SEP fixes the case split and omits column duties and purity specs",
                    [uid],
                    "check the split and flash duties or use three-phase RADFRAC",
                )
                return
            self.review(
                f"{uid}: a subcooled feed can give negative Underwood Rmin (UDL01.7)",
                [uid],
                "check feed subcooling and any Aspen reset of the minimum reflux",
            )
        recovl = self._recovery(products, spec["light_key"])
        recovh = self._recovery(products, spec["heavy_key"])
        if recovl is None or recovh is None:
            recovl = 0.999 if recovl is None else recovl
            recovh = 0.01 if recovh is None else recovh
            self.review(
                f"{uid} (shortcut column): the case gives no distillate and bottoms flows to "
                "start the key recoveries from; the design specs start from "
                f"RECOVL {num(recovl)} and RECOVH {num(recovh)}",
                [uid],
                "run cheme process simulate --fill first, or start DSTWU near the expected split",
            )
        recovl = min(max(recovl, 1e-9), 1 - 1e-9)
        recovh = min(max(recovh, 1e-9), 1 - 1e-9)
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

    def _distillation_column(self, u, uid, spec, ins, outs) -> None:
        """A rigorous column as RADFRAC: stage 1 the condenser (where there is one), the last
        the reboiler; the feeds on their stages; the condenser and reboiler pressures with a
        linear profile between; the side draws at their flows; the two specs as COL-SPECS."""
        n, condenser, reboiler = spec["stages"], spec["condenser"], spec["reboiler"]
        cspec, rspec, vapor = spec.get("condenser_spec"), spec.get("reboiler_spec"), None
        roles = {"partial": 3, "none": 2}.get(condenser, 2)
        main, draws = outs[:roles], outs[roles:]
        if condenser == "partial":  # vapour, liquid distillate, bottoms
            products = [f"{main[0]} 1 V", f"{main[1]} 1 L", f"{main[2]} {n} L"]
        elif condenser == "none":  # the top stage's vapour, bottoms
            products = [f"{main[0]} 1 V", f"{main[1]} {n} L"]
        else:
            products = [f"{main[0]} 1 L", f"{main[1]} {n} L"]
        for sid, draw in zip(draws, spec.get("side_draws") or [], strict=True):
            phase = "V" if draw["phase"] == "vapor" else "L"
            basis = "MASS" if draw["basis"] == "mass" else "MOLE"
            products.append(
                f"{sid} {draw['stage']} {phase} {basis}-FLOW={num(draw['value'] / 3600.0)}"
            )
        col: list[str] = []
        if condenser == "partial":
            vapor = spec["vapor_flow"]
            flow = _flow_spec(cspec)
            if flow is None or flow[0] != vapor["basis"]:
                self.refuse(
                    f"{uid} (distillation column): a partial condenser is drafted with a "
                    "distillate flow of the vapour product's basis only",
                    [uid],
                    "give condenser_spec.flow in the vapor_flow's basis (mass or molar), or set "
                    "the condenser in Aspen",
                )
                return
            basis = "MASS" if vapor["basis"] == "mass" else "MOLE"
            total = flow[1] + vapor["value"]
            col += [
                f"{basis}-D={num(total / 3600.0)}",
                f"{basis}-RDV={num(vapor['value'] / total)}",
            ]
        elif condenser != "none":
            col.append(self._col_spec(uid, cspec, "condenser"))
        if reboiler:
            col.append(self._col_spec(uid, rspec, "reboiler"))
        if any(c is None for c in col):
            return
        feeds = " / ".join(
            f"{sid} {stage} ON-STAGE" for sid, stage in zip(ins, spec["feed_stages"], strict=True)
        )
        aspen_condenser = {"total": "TOTAL", "partial": "PARTIAL-V-L"}.get(condenser, "NONE")
        config = f"CONDENSER={aspen_condenser}"
        if not reboiler:
            config += " REBOILER=NONE"
        body = [
            f"PARAM NSTAGE={n}",
            f"COL-CONFIG {config}",
            f"FEEDS {feeds}",
            "PRODUCTS " + " / ".join(products),
            f"P-SPEC 1 {num(spec['condenser_pressure_Pa'])} / {n} "
            f"{num(spec['reboiler_pressure_Pa'])}",
            "COL-SPECS " + " ".join(col),  # type: ignore[arg-type]
        ]
        bid = self._block(uid, "RADFRAC", ins, outs, body)
        if condenser != "none":
            self._energy(u, "condenser", bid, "COND_DUTY")
        if reboiler:
            self._energy(u, "reboiler", bid, "REB_DUTY")
        link = spec.get("heat_integration")
        if link:
            self.review(
                f"{uid} (distillation column): its reboiler is heated by the condenser of "
                f"{link['condenser_of']}; RADFRAC solves both columns on their own specs",
                [uid, link["condenser_of"]],
                "compare the two duties, or join them with a heat stream in Aspen",
            )

    def _col_spec(self, uid: str, given: dict[str, Any] | None, end: str) -> str | None:
        """One end's spec as a COL-SPECS keyword (SI: kg/s, kmol/s, W), or None (refused)."""
        kind, value = (given or {}).get("type"), (given or {}).get("value")
        product = "D" if end == "condenser" else "B"
        if kind == "Stream_Ratio":
            return f"MOLE-RR={num(value)}"
        if kind == "Product_Mass_Flow_Rate":
            return f"MASS-{product}={num(value / 3600.0)}"
        if kind == "Product_Molar_Flow_Rate":
            return f"MOLE-{product}={num(value / 3600.0)}"
        if kind == "Heat_Duty":
            return (
                f"Q1={num(-value * 1000.0)}" if end == "condenser" else f"QN={num(value * 1000.0)}"
            )
        self.refuse(
            f"{uid} (distillation column): a {end} spec of type {kind} needs a design spec; the "
            "draft writes reflux ratio, product flow and duty",
            [uid],
            f"give the {end} a reflux ratio, flow or duty, or add the design spec in Aspen",
        )
        return None

    def _multi_stream_exchanger(self, u, uid, spec, ins, outs) -> None:
        """MHEATX, each inlet paired with its outlet: a side with an outlet temperature is hot
        when that is below its inlet's, the side without one is hot or cold as the case's
        outlet temperature says; the energy balance gives that side's outlet."""
        hot, cold, unknown = [], [], []
        for i, side in enumerate(spec["sides"]):
            t_in = self._temperature(u["inlets"][i])
            t_out = side.get("outlet_temperature_K")
            given = t_out is not None
            if t_out is None:
                t_out = self._temperature(u["outlets"][i])
            if t_in is None or t_out is None or t_in == t_out:
                unknown.append(u["inlets"][i])
                continue
            text = f"{ins[i]} {outs[i]}" + (f" TEMP={num(t_out)}" if given else "")
            text += f" {self._pres(side)}"
            (hot if t_out < t_in else cold).append(text)
        if unknown or not hot or not cold:
            self.refuse(
                f"{uid} (multi-stream exchanger): cannot tell the hot and the cold sides"
                + (
                    f" ({', '.join(unknown)} without inlet or outlet temperature)"
                    if unknown
                    else ""
                ),
                [uid],
                "run cheme process simulate --fill first, or give the outlet temperatures",
            )
            return
        body = [
            "HOT-SIDE " + " / &\n        ".join(hot),
            "COLD-SIDE " + " / &\n        ".join(cold),
        ]
        bid = self._block(uid, "MHEATX", ins, outs, body)
        # Aspen solves MHEATX as a heater per side with an outlet temperature and one for the
        # side without, which takes their heat: only that one joins the streams, so a recycle
        # through a specified side has no cycle in Aspen's flowsheet (tear pruning, _needed)
        self.edges.pop()
        heats = []
        for i, side in enumerate(spec["sides"]):
            if side.get("outlet_temperature_K") is not None:
                heats.append(f"{bid}#Q{i}")
                self.edges.append((f"{bid}#{i}", [ins[i]], [outs[i], heats[-1]]))
        for i, side in enumerate(spec["sides"]):
            if side.get("outlet_temperature_K") is None:
                self.edges.append((f"{bid}#{i}", [ins[i], *heats], [outs[i]]))
        self.comments.append(f"{uid}: MHEATX without a zone analysis (no approach check)")

    def _column_flows(self, u: dict[str, Any]) -> list[dict[str, float] | None]:
        """The component flows of a column's distillate (its first outlet) and bottoms in the
        case's stream values, each None where they are not given."""
        from chemeascode.domains.process.model import stream_flows

        streams = {s.id: s for s in self.process.flowsheet.streams}
        products = []
        for sid in u["outlets"][:2]:
            stream = streams.get(sid)
            found = stream_flows(self.process, stream, self.case) if stream else None
            products.append(found.components if found else None)
        return products

    def _recovery(self, products: list[dict[str, float] | None], cid: str) -> float | None:
        """The share of *cid* that goes to the distillate of *products* (``_column_flows``), or
        None where it is not given."""
        if None in products:
            return None
        flows = [product.get(cid, 0.0) for product in products]
        total = sum(flows)
        if total <= 0:
            return None
        return flows[0] / total

    def _component_separator(self, u, uid, spec, ins, outs) -> None:
        target = outs[spec.get("recovery_outlet", 0)]
        comps = self.all_components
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

    def _reactor_heat(self, u: dict[str, Any], kind: str, spec: dict[str, Any]) -> str | None:
        uid = u["id"]
        mode = spec.get("mode")
        if mode == "outlet_temperature":
            return f"TEMP={num(spec['outlet_temperature_K'])}"
        if mode == "adiabatic":
            return "DUTY=0."
        # isothermal: the outlet at the inlet temperature, which Aspen's reactors have no
        # keyword for; the case's inlet temperature is written
        found = {self._temperature(s) for s in u["inlets"]}
        if len(found) == 1 and None not in found:
            t = found.pop()
            self.review(
                f"{uid} ({kind}): isothermal, written as the outlet temperature {num(t)} K, the "
                f"inlet's in case {self.case}",
                [uid],
                "keep the reactor temperature with its inlet if the inlet changes (a "
                "Calculator block, or rerun the draft)",
            )
            return f"TEMP={num(t)}"
        self.refuse(
            f"{uid} ({kind}): mode isothermal needs one inlet temperature in case {self.case}, "
            "to write as the outlet temperature",
            [uid],
            f"give specs.{uid}.mode: outlet_temperature with outlet_temperature, or run cheme "
            "process simulate --fill first",
        )
        return None

    def _with_flash(self, uid: str, model: str, ins, outs, body: list[str]) -> str:
        """A reactor block with one outlet; two outlets (vapour, liquid) are its product
        flashed adiabatically at the reactor's outlet pressure, as DWSIM's reactor splits
        them. Returns the reactor's block id."""
        if len(outs) == 1:
            return self._block(uid, model, ins, outs, body)
        mid = self.names("stream", f"{uid}P")
        bid = self._block(uid, model, ins, [mid], body)
        fid = self.names("block", f"{uid}-F")
        self._block(uid, "FLASH2", [mid], outs, ["PARAM PRES=0. DUTY=0."], bid=fid)
        self.comments.append(
            f"{uid}: {model} {bid}, its product {mid} split into vapour and liquid by the "
            f"adiabatic flash {fid}"
        )
        return bid

    def _conversion_reactor(self, u, uid, spec, ins, outs) -> None:
        heat = self._reactor_heat(u, "conversion reactor", spec)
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
        bid = self._with_flash(uid, "RSTOIC", ins, outs, body)
        self._energy(u, "energy", bid, "QCALC")

    def _equilibrium_reactor(self, u, uid, spec, ins, outs) -> None:
        heat = self._reactor_heat(u, "equilibrium reactor", spec)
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
        heat = self._reactor_heat(u, "Gibbs reactor", spec)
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
        if products and products != set(self.all_components):
            self.review(
                f"{uid}: RGIBBS considers every component a product; the model names "
                f"{', '.join(sorted(products))}",
                [uid],
                "restrict the products (Products tab) to the model's components",
            )
        bid = self._with_flash(uid, "RGIBBS", ins, outs, [f"PARAM {heat} {self._pres(spec)}"])
        self._energy(u, "energy", bid, "QCALC")

    # -- output --------------------------------------------------------------------------------

    def _feed_basis(self, sid: str) -> str:
        """The basis a feed's composition is written in: the case's own, so the mapping's write
        of that composition matches it (a ``mass_fraction`` case gives ``MASS-FRAC``)."""
        cell = self._cell(sid, "composition")
        if cell is not None and cell.get("provenance") != "calculated":
            return cell.get("basis") or "mole_fraction"
        return "mole_fraction"

    def _feed(self, sid: str, state: dict[str, Any], guess: bool = False) -> str:
        """A feed stream, or with *guess* a tear's first guess (always in mole fractions)."""
        values = state["mole_fractions"]
        token = "MOLE-FRAC"
        if not guess and self._feed_basis(sid) == "mass_fraction":
            values = (self._cell(sid, "composition") or {}).get("values") or values
            token = "MASS-FRAC"
        fractions = " / ".join(f"{self._cid(c)} {num(x)}" for c, x in values.items() if x > 0)
        return "\n".join(
            [
                f"STREAM {self._sid(sid)}",
                f"    SUBSTREAM MIXED TEMP={num(state['temperature_K'])} "
                f"PRES={num(state['pressure_Pa'])} MASS-FLOW={num(state['mass_flow_kg_s'])}",
                f"    {token} {fractions}",
            ]
        )

    def text(self) -> str:
        prefix, pure = RELEASES[self.release]
        binary = [BINARY_BANKS[self.method]] if self.method in BINARY_BANKS else []
        banks = [f"'{prefix} {b}'" for b in (pure, "AQUEOUS", "SOLIDS", "INORGANIC", *binary)]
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
            *(["PROPERTY-REP PARAMS"] if self.method in BINARY_BANKS else []),
            *([self.properties] if self.properties else []),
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
                lines.append(self._feed(r["stream"], r["guess"], guess=True))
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

    def _cell(self, stream: str, quantity: str) -> dict[str, Any] | None:
        for s in self.process.flowsheet.streams:
            if s.id == stream:
                cell = s.model_dump(mode="json", by_alias=True, exclude_defaults=True)
                cell = ((cell.get("state") or {}).get(self.case) or {}).get(quantity)
                return cell if isinstance(cell, dict) else None
        return None

    def _authored(self, stream: str, quantity: str) -> bool:
        """Whether the case's *quantity* of *stream* is the engineer's value (any provenance
        but calculated): the draft reads no Aspen result into it, and lists it in
        :attr:`skipped`, since ``cheme validate`` refuses an output onto it."""
        cell = self._cell(stream, quantity)
        if cell is not None and cell.get("provenance") != "calculated":
            self.skipped.append(f"{stream}.{quantity}")
            return True
        return False

    def _no_flow(self, stream: str) -> bool:
        cell = self._cell(stream, "flow")
        return cell is not None and cell.get("value") == 0

    def _writable(self, stream: str, quantity: str) -> bool:
        """Whether a feed's *quantity* can be written from the case: the mapping writes only
        authored values (ADR 0097). A feed value calculated outside the simulated part (by
        ``cheme process propagate``, as a boundary stream from an excluded step) stays the
        input file's value, listed in :attr:`unwritten`."""
        cell = self._cell(stream, quantity)
        if cell is not None and cell.get("provenance") == "calculated":
            self.unwritten.append(f"{stream}.{quantity}")
            return False
        return True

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
            items = [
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
                items.append(
                    {
                        "path": f"{base}\\TOTFLOW\\MIXED",
                        "unit": "kg/sec",
                        "require": [{"path": f"{base}\\FLOWBASE\\MIXED", "token": "MASS"}],
                        "from": {"stream": sid, "quantity": "flow"},
                    }
                )
            basis = self._feed_basis(sid)
            token = "MASS-FRAC" if basis == "mass_fraction" else "MOLE-FRAC"
            items.append(
                {
                    "path": f"{base}\\FLOW\\MIXED\\{{component}}",
                    "basis": basis,
                    "require": [{"path": f"{base}\\BASIS\\MIXED", "token": token}],
                    "from": {"stream": sid, "quantity": "composition"},
                }
            )
            writes += [w for w in items if self._writable(sid, w["from"]["quantity"])]
        outputs: list[dict[str, Any]] = []
        # a stream without flow in the case (an all-liquid reactor's vapour outlet) has no state
        # in Aspen: RES_TEMP reads None (seen on V14), so only its flow is read back
        empty = {s for s in self.translation.outlets if self._no_flow(s)}
        for quantity, node, unit in (
            ("temperature", "RES_TEMP", "K"),
            ("pressure", "RES_PRES", "N/sqm"),
            ("flow", "RES_MASSFLOW", "kg/sec"),
            ("composition", "MOLEFRAC\\MIXED\\{component}", None),
        ):
            free = [s for s in self.translation.outlets if not self._authored(s, quantity)]
            if quantity != "flow":
                self.stateless += [f"{s}.{quantity}" for s in free if s in empty]
                free = [s for s in free if s not in empty]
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
            # the plant's loops pass only through exchanger sides Aspen solves on their own
            # (HEATER pairs, MHEATX): the model needs no tear, so the worker expects no
            # convergence block (ADR 0112)
            **({"acyclic": True} if self._acyclic() else {}),
        }

    def _acyclic(self) -> bool:
        from .aspen import recycle

        if not self.edges or _cyclic(self.edges, set()):
            return False
        simulated = {u["id"] for u in self.model["units"]}
        left_out = [s.id for s in self.process.flowsheet.steps if s.id not in simulated]
        return bool(recycle(self.process, left_out))


def _flow_spec(given: dict[str, Any] | None) -> tuple[str, float] | None:
    """A column end's flow spec as (basis, kg/h or kmol/h), or None when it is no flow."""
    kind = (given or {}).get("type")
    if kind == "Product_Mass_Flow_Rate":
        return "mass", given["value"]  # type: ignore[index]
    if kind == "Product_Molar_Flow_Rate":
        return "mole", given["value"]  # type: ignore[index]
    return None


def _stage_discharges(start: float, target: float, drop: float, n: int) -> list[float] | None:
    """The discharge pressures of *n* compressor stages of one pressure ratio, each followed by
    a cooler of pressure drop *drop*, so that the gas leaves the last cooler at *target* (as
    DWSIM's worker sets them); None where *target* is below what the drops leave of *start*."""

    def end(ratio: float) -> float:
        p = start
        for _ in range(n):
            p = p * ratio - drop
        return p

    if end(1.0) > target + 1.0:
        return None
    lo, hi = 1.0, 2.0
    while end(hi) < target:
        hi *= 2.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if end(mid) < target else (lo, mid)
    out, p = [], start
    for _ in range(n):
        out.append(p * hi)
        p = p * hi - drop
    return out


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
