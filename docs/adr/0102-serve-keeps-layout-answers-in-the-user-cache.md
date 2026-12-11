# 0102. `cheme serve` keeps layout answers in the user cache directory

- **Status:** Accepted
- **Date:** 2026-12-11

## Context

`GET /api/layout` of a large plant (asu-1: a 3 MB generated model, four P&ID sheets) takes 20 to
60 s to compute: the P&IDs are loaded, the layout checked and the model rules run. `cheme serve`
keeps the answer in memory and computes it in the background at start, so the layout page opens
at once while the server runs. Each restart, though, starts again from nothing, and a user who
opens the layout right after starting waits for the whole computation.

`cheme serve` is read-only: it never writes to the plant repository (AGENTS.md). A cache in the
repository (`build/`) is therefore out. The options were: recompute at every start (as before);
keep the answer in a per-user cache directory outside the repository; or make the computation
itself fast enough (worthwhile, but it does not get a 20 s computation to below a second).

## Decision

`cheme serve` (not `create_app` by default, not `cheme export-static`) keeps the working tree's
layout answer of each plant in `user_cache_dir()/serve/layout/<sha1 of the plant root>.json`:
`$CHEME_CACHE_DIR` if set, else the platform's cache directory (`foundation/userdata.py`). The
record holds the answer as JSON, what it was built from (`Snapshot.seen`: each file's blob id, size,
absence or refusal, and the file listing) and a fingerprint of cheme-as-code's own files and of
pyDEXPI's version. A server serves a kept answer only when the plant root, the code fingerprint
and every recorded file still match; otherwise it computes and writes the record again
(atomically: a temporary file, then a rename). Answers at a commit are not kept on disk.

The user cache directory holds only what can be computed again: deleting it is always safe. A
failure to read or write it is not an error; the answer is computed.

## Consequences

- Positive: a restarted server answers the layout page at once (after checking the recorded files,
  a fraction of a second) as long as the plant has not changed; the other pages are unaffected.
- Positive: the cache cannot serve a stale answer for an edited plant or for other code; the same
  check already guards the in-memory cache.
- Negative: `cheme serve` writes outside the repository: one JSON file per plant, a few MB, in the
  user's cache directory. Tests point `CHEME_CACHE_DIR` at a temporary directory (conftest).
- Negative: the record is trusted as the user's own: anyone who can write the user's cache
  directory can change what that user's viewer shows (as with the user data directory).
- Limitation: no eviction; a plant that is no longer served leaves its record until the cache
  directory is cleared.

## Evidence

- `src/chemeascode/interfaces/api/serve.py` (`_LayoutDisk`, `_code_fingerprint`, `create_app(disk_cache=)`,
  `serve`), `src/chemeascode/foundation/userdata.py` (`user_cache_dir`).
- `tests/test_layout.py::test_a_restarted_server_serves_the_layout_it_kept_on_disk`, `tests/conftest.py`.
