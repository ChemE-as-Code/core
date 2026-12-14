# 0108. Railways, car parks and truck loading bays in the site plan

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

The site plan (`layout/site-plan.yaml`) declares the site, plot areas, roads and pipe racks.
Plants that ship product by rail (ammonia, fertilisers, chlorine, LPG) have a siding on the plot,
and most plants have a car park and a truck loading bay. None of these could be declared: a
siding could only be drawn as a road, and a car park or loading bay only as a `reserved` or
`storage` area, so the checks treated a siding as a road and nothing said where the vehicles go.
The viewer's realistic look draws the site around the plant from the site plan (ADR-free
viewer work, #531) and needed these to draw rail cars, cars and tankers where the plant has
them, not where the viewer guesses.

Options considered: area kinds only (a siding is a strip along a polyline, not a box); a `kind`
on `roads` (a track is not a carriageway: other width, no road clash wording, no kerbs); a
separate list of railways (chosen).

## Decision

- `site-plan.yaml` takes an optional `railways:` list. A railway has `id`, `title`, `points`
  (its centreline, at least two distinct points), `gauge` (default 1.435 m) and `width`, the
  strip kept clear along the track for the ballast bed and the rolling stock (default 4 m,
  ASSUMED); `gauge` must be less than `width`.
- `Area.kind` adds `parking` (a car park) and `loading` (a truck loading bay).
- A `loading` area may overlap another area (`cheme.layout-area-overlap` skips it, as it
  skips a bund): a truck loading bay usually lies within the storage area it serves.
- `cheme validate` treats a railway like a road for placement: equipment and buildings on its
  clear strip are `cheme.layout-clash` errors ("stands on railway RW-1"), a railway outside the
  site is `cheme.layout-outside-site`, a repeated railway id `cheme.layout-duplicate`.
- `/api/layout` answers `railways` (each with `clash`, like the roads). The viewer draws a
  railway on the roads layer: a ballast bed and two rails in every look; in the realistic look
  also sleepers, the track running on beyond the site, and a few rail tank cars on its longest
  straight. It draws cars in the bays of a `parking` area and tankers in the lanes of a
  `loading` area in the realistic look; they are scenery, not engineering data.

## Consequences

- Positive: a plant can say where its siding, car park and loading bay are; the clash check
  keeps equipment and buildings off the track; the realistic look shows them.
- Positive: additive and optional. Existing site plans stay valid and unchanged.
- Negative: one more list in the site plan for agents and the schema to know.
- Known limitations and follow-ups: railways are not in the generated model
  (`layout/plant-model.yaml`) and so not in the 2D plan drawing (`cheme layout plan`) or the
  model rules; a separation cannot name a railway yet; level crossings and the clearance between
  a track and a road or rack running alongside are not checked.

## Evidence

- `src/chemeascode/domains/spatial/schemas.py` (`Railway`, `SitePlan.railways`, `Area.kind`),
  `layout_validate.py` (`railways()`, the clash, duplicate and outside-site checks),
  `interfaces/api/serve.py` (`railways` in `/api/layout`).
- `tests/test_layout.py` (railway and area-kind tests).
- Viewer: `viewer/src/lib/layoutScene.ts` (railway items), `layoutSite.ts` and
  `layoutScenery.ts` (sleepers, rail cars, cars, tankers), `viewer/tests/layoutSite.test.ts`.
- `src/chemeascode/domains/spatial/skills/layout-yaml/SKILL.md`.
