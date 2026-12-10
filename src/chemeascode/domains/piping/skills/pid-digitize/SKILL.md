---
name: pid-digitize
description: Bring an existing P&ID that exists only as a PDF or scan into the plant repository - read each sheet in a fixed order, record what is drawn (and only that) with a confidence, then redraw it as a DEXPI sheet and fill the lists. Use for a brownfield plant, a revamp, or a vendor or legacy drawing that has to become code before it can be changed or reviewed.
---

# Digitizing an existing P&ID

## Purpose and when to use

An existing plant arrives as drawings, not files. This skill turns one P&ID sheet from a PDF or
scan into `pid/<sheet>.xml` and list entries that say what the drawing says, so that later
changes (`pid-edit`), reviews (`pid-review-design-review`) and studies (`hazop-study`) start
from code. Reading the drawing is the hard part and the agent's: symbol recognition and line
tracing are visual reasoning. Drawing the result uses the same tools as `pid-draft`.

It is not design: nothing is added, corrected or completed. A drawing error is recorded as a
question, not fixed in the redraw.

## Required inputs and missing inputs

- The PDF or images, and **which pages are P&IDs**. Drawings often sit inside a long report;
  ask for page numbers rather than reading legends, reports and layout drawings as P&IDs.
- **The legend sheet** and the company's symbol and tagging conventions where there is one. The
  legend wins over any general reading of a symbol.
- **One plant and one revision.** Never merge sheets of two plants: tags would join unrelated
  items. When the package holds two revisions of one drawing (same title and tags, different
  revision or status, such as as-built and a draft), ask which one, and record the other
  pages and why they were left out.
- The issue status from each title block (as-built, issued for construction, draft). As-built
  is a status conferred at handover, not a guarantee (`pid-review-commissioning-readiness`).

## Workflow and tools

1. **Set up the sheet split.** One drawing becomes one sheet: `cheme sheet new <sheet> --title
   '...'` adds it to `plant.yaml` (or turns a `status: planned` entry to drafted). Keep the
   status and revision it writes: the redraw is unchecked, whatever the original says. Put the
   original's drawing number, revision and status in the reading record and in a sheet note
   (`Redrawn from 660-PI-203 rev C, as-built`), not in the title block's Status or Revision.
2. **Read in a fixed order**, one sheet at a time, and write the reading down before drawing
   anything (a short record per sheet in `DESIGN.md` or `reviews/digitize-<sheet>.md`):
   - *Overview first*: orientation (orient by the drawing labels; the title block may be
     rotated differently), title block, legend notes that change meaning ("TYP OF 2", "greyed =
     existing"), the scope convention, the major equipment and where lines leave the sheet.
   - *Then every region*, in a grid (left to right, top to bottom). Regions overlap, so record
     an item once. For each: tagged items, untagged valves and fittings on each line, bubbles
     and the signal lines leaving them. Follow each line to the region edge and pick it up in
     the next. Note which regions were read.
   - *Zoom when unsure.* Small text, crowded areas, flow arrows and valve bodies need a closer
     view: render the region larger if your tools can, or ask for a higher-resolution scan.
     Never guess a tag you cannot read.
   - *Trace before you write*: for every line know both ends and the in-line items between
     them in flow order.
3. **Record what is drawn, with a confidence.** For each item: tag exactly as printed (with
   area prefix and suffix), class, the text printed beside it, and how sure you are: about 0.95
   crisp and confirmed twice, 0.85 clear but read once, 0.7 one character or the symbol type
   uncertain, 0.5 inferred from context. Below that, put it under *unreadable* with its
   location, not on the sheet. Rules that real drawings break:
   - A line runs from one endpoint to another (equipment, another line at a tee, an off-page
     connector, a battery limit). Split runs at equipment. Where no arrow shows direction, say
     the direction is inferred.
   - An in-line element (orifice plate, magnetic meter, in-line analyser) is on the line; its
     transmitter reads it through a signal and is not a second tap.
   - A control valve is the final element of its loop; draw it once, on its line.
   - Valve-type codes in boxes (KGV, BAV, PLV, BUV, CHV) are valve labels, not instrument tags:
     a valve body on the line is a valve, a circle is an instrument.
   - A flag naming another drawing is an off-page connector (record the drawing and the item
     at the far end). A flag naming a utility or existing system with no drawing number
     ("PLANT AIR", "FROM LIFT STATION") is a battery limit, not an off-page connector.
   - A dashed box labelled as a vendor package is one package item, connected at its boundary,
     plus any internals that carry tags.
   - Agitators, mixers and separately tagged motors sit on the item they drive.
   - Two physically different items printed with the same tag stay two items; record the
     duplicate as a question. Numbering restarted per area is not a drawing error, but the
     lists need unique tags: tell them apart (usually by the area prefix) and record how.
   - "TYP" notes: draw what is drawn, and record the note.
   - Existing, future and demolish scope shown by greyed or dashed linework or "BY OTHERS": draw
     the whole process and record the scope per item in the reading record.
4. **Redraw** with `cheme fragment` (or a generator script) exactly as in `pid-draft` step 3,
   following the original's arrangement roughly so a reader can compare the two side by side.
   Read `dexpi-xml` first. Items below confident reading get a `note` beside them on the sheet
   (`VERIFY: tag illegible on rev C`), so the uncertainty travels with the drawing.
5. **Fill the lists** (`lists-sync`) with the tags as printed, and the trips the drawing shows
   in `control/cause-effect.yaml` (`pid-draft` step 6), each marked as read from the drawing.
6. **Check the reading against the drawing**, sheet by sheet: every tagged item on the
   original is on the sheet or under *unreadable*; every line has both ends; every field
   sensor senses something; every controller has its input and output as far as the drawing
   shows; every line leaving the sheet ends at an off-page connector or a battery limit;
   off-page connectors pair up across the sheets supplied. Render the new sheet with
   `cheme render pid/<sheet>.xml --png --tiles auto` and compare each tile with the same
   region of the original.

Optional tooling: the `pid-to-kg` skill (MIT) classifies PDF pages, renders overlapping
tiles, collects OCR hints that flag tags a reading may have missed, and builds a connectivity
graph with a QA report. Its extraction record is a good intermediate for step 3. Its DEXPI
export has no drawing graphics, so the sheet is still redrawn in step 4.

## Validation and failure handling

`cheme validate` as in `pid-edit`, and fix what the drawing supports. A finding that reflects
the original (an HH/LL switch whose trip the drawing does not show, a line with no number)
stays: list it in the reading record as a question on the original, never silence it by
inventing the missing part. Never invent tags, connections or loops to make the sheet look complete.

## Outputs and provenance

`pid/<sheet>.xml` with a note naming the original drawing number, revision and status; list
entries; the reading record per sheet (source file and pages, revision used and pages left
out, regions read, items under *unreadable*, confidence below 0.85, inferred flow directions,
scope per item, questions on the original); one commit per sheet. State in the commit and to the
user that the sheet was read from a drawing by an agent and needs an engineer's check against
the original before it is used for design, operation or safety work.

## Required human judgment

Which pages and which revision; the legend where the drawing has none; every item read below
confident level; whether the original is still current against the field (a walk-down is beyond
this skill).

## References

- The pid-to-kg contributors, *P&ID to Knowledge Graph*, `skills/pid-to-kg/SKILL.md` and
  `references/extraction_procedure.md`,
  https://github.com/ScottDuncanAI/PID-to-Knowledge-Graph (MIT licence, December 2026). The
  reading order, confidence scale, modelling rules and pitfalls are adapted from it and restated
  in our own words for this platform's DEXPI workflow.
- Skills `pid-draft`, `pid-edit`, `dexpi-xml`, `lists-sync`, `pid-review-commissioning-readiness`.
- Tag letters follow the identification standard the drawing uses (often ANSI/ISA-5.1 or a
  company variant); this skill does not reproduce it.
