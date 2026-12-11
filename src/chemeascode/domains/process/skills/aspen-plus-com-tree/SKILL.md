---
name: aspen-plus-com-tree
description: Inspect, build or edit an Aspen Plus model through its COM automation tree (Apwn.Document) from Python with pywin32 - add blocks and streams, connect ports, set inputs in the tree's units, fill tables, run and read results - with the pitfalls observed on V14. Use when a reviewed .bkp must be changed or examined by a script, or when a tree path, unit or status in a mapping needs checking.
---

# Aspen Plus COM tree

## Purpose and when to use

Aspen Plus exposes its whole model as a tree of nodes (Variable Explorer) through COM. cheme's
`aspen-plus` adapter writes and reads mapped nodes of a reviewed `.bkp` (ADR 0097). This skill
covers scripted work on that tree outside the adapter:

- checking that a path, unit or token in `process/simulation.yaml` exists, and what it holds;
- making a small, reviewable change to a reviewed model (a new block or stream, a spec);
- learning the input-language keywords of a block that was built in the GUI.

To draft a whole model, use `cheme process aspen-input` (skill `aspen-plus-input-language`):
an input file is reviewable text, and the batch engine reports errors by line. Building a whole
flowsheet node by node is the route ADR 0097 and ADR 0103 chose against.

## Required inputs and missing inputs

- Windows with Aspen Plus and its licence, and a Python with pywin32. Use the interpreter that
  `CHEME_ASPEN_PYTHON` names, never the plant's YAML.
- A copy of the model. Work on a copy, and save the result under a new name for review.
- The release's ProgID: V14 is `Apwn.Document.40.0`.
- Never script against AspenTech's shipped example files for anything you commit: their
  captures, screenshots and messages stay local.

## Workflow and tools

1. Start a new server, never attach to the user's open Aspen. Record the AspenPlus.exe process
   ids before you start, and end only the ones your script added: `Quit` can leave the process
   running.
2. `app.InitFromArchive2(path)` opens a `.bkp` or `.inp`. Set `app.Visible` and
   `app.SuppressDialogs = 1` after it: before the load they fail (error 2002).
3. Find nodes with `app.Tree.FindNode(r"\Data\Blocks\B1\Input\PRES")`. Each node has `.Value`,
   `.UnitString` and `.AttributeValue(n)`. `AttributeValue(12)` of a block or convergence node
   is its status bits: `0x2081` ran clean, `0x202082` incomplete or no results.
4. To add, use the parent's `Elements`:
   - block: `app.Tree.FindNode(r"\Data\Blocks").Elements.Add("B1!HEATER")`;
   - material stream: `app.Tree.FindNode(r"\Data\Streams").Elements.Add("S1!MATERIAL")`;
   - connection: `FindNode(r"\Data\Blocks\B1\Ports\F(IN)").Elements.Add("S1")`. Port names
     are per block, for example `F(IN)`, `P(OUT)`, `V(OUT)`, `L(OUT)`.
5. Set inputs in the units the node shows. Values written through the tree are in SI (K, Pa,
   kg/s and so on) whatever the unit set. Check `.UnitString` and do not assume.
6. Streams: set `\Input\BASIS\MIXED` (for example `MOLE-FRAC`) **before** writing
   `\Input\FLOW\MIXED\<component>`. Flashes need their spec option (`SPEC_OPT`) as well as
   the two values.
7. Tables (stoichiometry, splits): `node.Elements.InsertRow(0, i)`, then
   `node.Elements.SetLabel(0, i, False, label)`, then `node.Elements.Item(label).Value = x`.
8. Run: `app.Engine.Run2()`. **A model built or restructured through the tree may not run
   until it is saved and reopened.** On V14, `Run2` returned after a few seconds with no
   results. After `app.SaveAs(new)` and `InitFromArchive2(new)`, the same model ran.
9. Learn the keywords of what you built: `app.Export(4, path)` writes the model in input
   language. Compare it with the draft's forms (skill `aspen-plus-input-language`).
10. Close with `app.Close()` and `app.Quit()`, then end your leftover processes.

## Validation and failure handling

- Read the run's messages and each block's status bits. Do not trust one bit or a block's
  "success": a tear loop at its iteration cap can leave every unit block green, and only the
  convergence block shows the failure (ADR 0097).
- Loading an `.inp` with an input error fails with 2041 "Unable to open file" and no message.
  Run the batch engine for the line (skill `aspen-plus-input-language`).
- "Unable to load simulation engine" through COM was, in the V14 probe, the `HEATX`
  second-outlet stop of the batch engine. Check the model's input before suspecting the
  installation.
- Load times varied from 15 s to several minutes (licence checkout). Use a timeout that ends
  Aspen's process, not only your script.
- pywin32: use late binding (`win32com.client.dynamic.Dispatch` on a fresh server). A stale
  `gen_py` cache gives wrong member names.

## Outputs and provenance

- A changed model saved under a new name, for review. The reviewed version is committed as
  the study's `.bkp` (ADR 0097).
- Observations worth recording: ProgIDs, tree paths, `UnitString`s, tokens, status bits,
  HRESULTs and whether a call blocks. Record them in the plant's notes or in core's Aspen
  docs, never with the user, machine or licence-server names.
- Not committed: run files (`.his`, `.sum`, `.scr`), captures of AspenTech's examples, and
  databank contents.

## Required human judgment

- Every change to a reviewed model is reviewed again in Aspen before it is committed.
- Whether a tree path is the right variable for a mapping (input or result, which basis).
- Whether a status or message means the result can be used.

## References

- ADR 0097 (reviewed, mapped model files) and ADR 0103 (drafted input files).
- `docs/framework/aspen.md` (mapping, units, convergence) and `docs/framework/aspen-verify-live.md`.
- Skills `aspen-plus-input-language` and `process-simulation`.
- AspenTech, *Aspen Plus Automation* documentation (shipped with Aspen Plus).
