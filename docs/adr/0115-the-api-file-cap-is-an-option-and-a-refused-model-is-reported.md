# 0114. The API's file cap is an option, and a refused layout model is reported

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

The API reads no file larger than `MAX_FILE_BYTES`, which was 5 MB: a guard against spending a
request's memory and time on one file. One file of a plant grows without a bound the author
controls -- the generated `layout/plant-model.yaml`, which holds every equipment part, routed
pipe, support, platform and zone of the plant. A plant of 122 items (process-library's
penicillin-g-1) generates 6.3 MB of it; the count grows with the items, the pipes and the steel,
so any fixed cap is wrong for some plant that is otherwise ordinary.

Above the cap, `_small` raised `ApiError(400)`, `_layout_model` caught it and answered `None`, and
`GET /api/layout` returned `"model": null` with no zones and no model findings -- the same answer
as for a plant that has never run `cheme layout build`. The viewer then drew what it draws without
a model: the placement primitives, equipment boxes on the plot, with no pipes, no steel, no
platforms and no zones, and said nothing. `GET /api/layout/plan.svg` answered `404 no
layout/plant-model.yaml at working tree` about a file that was in front of it. A reader saw a
plant whose piping looked unmodelled, and nothing on screen contradicted that reading.

`cheme export-static` already had `--max-file-mb`, but it only chose which files were copied out
as text: the app it exported from was built with the module default, so raising the flag did not
put the model into the exported layout answer either.

## Decision

- `create_app(max_file_bytes=...)` takes the cap; `None` reads `MAX_FILE_BYTES` at call time (a
  test may patch it). `cheme serve --max-file-mb` and `serve(max_file_bytes=...)` pass it on.
- `MAX_FILE_BYTES` is 32 MB. The cap has to clear the largest plant anyone serves rather than the
  median one; a refusal that is wrong costs the whole 3D view, a cap that is generous costs the
  memory of one parse of one's own file on one's own machine.
- A refusal names the file, its size, the cap and the option: `... is 6.3 MB, larger than the
  5 MB this server reads: raise --max-file-mb`.
- `GET /api/layout` carries `model_unavailable`: why `model` is null although the file is there
  (above the cap, or not UTF-8), and null when there is nothing to say. The viewer shows it on the
  layout page, together with what is missing from the drawing without a model. The endpoints that
  need the model (`plan.svg`, `section.svg`, `mto`, ...) answer 400 with that reason instead of
  404 "no layout/plant-model.yaml".
- The cap is part of what a kept layout answer is for: `_LayoutDisk` records it and reuses an
  answer only under the same cap. The files a refused answer was built from are unchanged, so
  without this a server started with a larger `--max-file-mb` would serve yesterday's answer and
  still show no model.
- `cheme export-static` builds its app with the larger of its `--max-file-mb` and
  `MAX_FILE_BYTES`: which files are copied out as text is a different question from how large a
  file the API may read to build an answer.

## Consequences

- Positive: a plant with a generated model of up to 32 MB is served whole, without an option, and
  a larger one is served with `--max-file-mb`.
- Positive: an incomplete 3D view says that it is incomplete. The viewer's fallback to the
  placements stays, but it is no longer silent.
- Negative: the default allows one request to parse a 32 MB YAML file, which is seconds and
  hundreds of MB of objects while it is parsed (cached afterwards, as before). That is a local
  read-only server over one's own repository, which is the case the cap was never about.
- Negative: one more field in the layout answer for the viewer to carry (`model_unavailable`;
  older servers leave it out, and the viewer treats its absence as nothing to say).
- Open: the layout answer of a large plant is itself megabytes of JSON over the wire
  (6.8 MB for penicillin-g-1). Nothing here makes it smaller; a model served in parts, or with
  the detail the view asks for, is a separate change.

## Evidence

- `src/chemeascode/interfaces/api/serve.py` (`MAX_FILE_BYTES`, `create_app`, `_too_large`,
  `_small`, `_layout_model_read`, `_model_or_404`, `_LayoutDisk`, `serve`),
  `src/chemeascode/interfaces/api/export_static.py`, `src/chemeascode/interfaces/cli/__init__.py`.
- `viewer/src/api.ts` (`Layout.model_unavailable`), `viewer/src/views/LayoutView.vue`.
- `tests/test_layout.py::test_a_layout_model_above_the_cap_is_reported_not_passed_over`,
  `::test_the_layout_kept_on_disk_belongs_to_the_cap_it_was_built_under`,
  `tests/test_serve.py::test_file_errors`.
- Found on process-library's penicillin-g-1: a 6.3 MB model, a 3D view with no pipes and no
  message saying why.
