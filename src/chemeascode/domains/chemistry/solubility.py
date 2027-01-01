"""Build crystallizer inputs from measured neat-solvent endpoints."""

from chemeascode.integrations.bigsol import CREDIT, Point


def fragment(
    groups: dict[str, list[Point]],
    solvent: str,
    antisolvent: str | None,
    source: str | None = None,
    antisolvent_source: str | None = None,
) -> dict:
    columns = []
    names = []
    requests = [(solvent, source, "--source")]
    if antisolvent is not None:
        requests.append((antisolvent, antisolvent_source, "--antisolvent-source"))
    for requested, selected, option in requests:
        name = next((s for s in groups if s.casefold() == requested.strip().casefold()), None)
        if name is None or name in names:
            raise ValueError(f"choose distinct measured solvents from {', '.join(groups)}")
        names.append(name)
        candidates = sorted({point.source for point in groups[name]})
        if selected is None and len(candidates) == 1:
            selected = candidates[0]
        if selected not in candidates:
            raise ValueError(f"for {name} choose {option} from {', '.join(candidates)}")
        column = {}
        for point in groups[name]:
            if point.source != selected:
                continue
            if point.kg_kg_solvent is None:
                raise ValueError(f"kg/kg_solvent unavailable for {name}, choose another solvent")
            column.setdefault(point.temperature_K, []).append(point)
        columns.append(column)
    temps = sorted(set(columns[0]).intersection(columns[-1]))
    if len(temps) < 2:
        raise ValueError("choose solvents with at least two common measured temperatures")
    refs = set()
    rows = []
    for t in temps:
        row = []
        for name, column in zip(names, columns, strict=True):
            values = {p.kg_kg_solvent for p in column[t]}
            if len(values) != 1:
                raise ValueError(
                    f"conflicting measurements at {t} K in {name}, review sources manually"
                )
            row.append(values.pop())
            refs.update(f"{name} {p.source}" for p in column[t])
        rows.append(row)
    result = {
        "unit": "kg/kg_solvent",
        "provenance": "given",
        "source": f"{CREDIT}, {groups[names[0]][0].name}, " + ", ".join(sorted(refs)),
    }
    if antisolvent is None:
        result["points"] = [[t, row[0]] for t, row in zip(temps, rows, strict=True)]
    else:
        result["table"] = {
            "antisolvent": antisolvent,
            "temperatures": temps,
            "fractions": [0, 1],
            "values": rows,
        }
    return {"solubility": result}
