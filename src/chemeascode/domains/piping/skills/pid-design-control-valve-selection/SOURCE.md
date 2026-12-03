# Source

The "Sizing recipe (flow coefficient)" paragraph in `SKILL.md` is adapted from:

- Engineering Skills, `skills/control-valve-sizing-isa75/SKILL.md` and
  `references/equation_family.md`, https://github.com/jskherman/engg-skills (commit
  `e756d8888a29232c776a7707209ea22d0645304d`).
- Copyright 2026 Jesh (GitHub: jskherman). Licensed under the Apache License, Version 2.0,
  https://www.apache.org/licenses/LICENSE-2.0. The upstream NOTICE.md states that the content
  is provided "AS IS" for preliminary analysis and does not replace qualified engineering
  judgment, standards or vendor data.

Modified: reworded, condensed and reordered into a numbered recipe for core; the liquid basic
equation (Kv from flow, relative density and drop) added; the script interface (`cv.py`, uv,
JSON output) removed; Kv/Cv as a unit conversion, flashing, cavitation index, gas choking limit,
the 20 to 80 % opening band and the pitfalls restated in our own words. No text is copied
verbatim. The ISA 75.01.01 / IEC 60534-2-1 equations are cited, not reproduced.
