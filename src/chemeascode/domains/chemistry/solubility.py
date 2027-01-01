"""Build crystallizer inputs from measured neat-solvent endpoints."""

from chemeascode.integrations.bigsol import CREDIT, Point


def fragment(groups: dict[str, list[Point]], solvent: str, antisolvent: str | None) -> dict:
    columns = []
    names = []
    for requested in [solvent] + ([antisolvent] if antisolvent is not None else []):
        name = next((s for s in groups if s.casefold() == requested.strip().casefold()), None)
        if name is None or name in names:
            raise ValueError(f"choose distinct measured solvents from {', '.join(groups)}")
        names.append(name)
        column = {}
        for point in groups[name]:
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
