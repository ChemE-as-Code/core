# A plant's own dynamic model, as a project worker

What [ADR 0116](../../docs/adr/0116-a-plants-own-dynamic-model-runs-as-a-project-worker-and-publishes-no-stream.md)
decided, in the smallest plant that shows it: `process/simulation.yaml` names
`simulator: project-worker` and declares the plant's own module in the portable `worker:` block
of [ADR 0072](../../docs/adr/0072-shared-project-worker-execution-and-results.md).

```sh
export CHEME_WORKER_PYTHON=$(which python3)
cheme process simulate --fill            # records the run under process/simulation-runs/
cheme process simulate --check           # runs it and writes nothing
```

`demo_worker.py` is a stirred tank whose tracer decays by a first-order reaction, integrated
with explicit Euler, in the standard library and with no solver installation. It writes a
`cheme/trajectory/v1` CSV into the evidence folder the request assigns it, reports its outcome
and messages — and returns **no stream value**.

That is the point of the example. The run is recorded in full: the model, its files and its
options are hashed, the trajectory is checked against its manifest, the evidence is archived,
and a changed model file makes the record stale. No cell of `process/flowsheet.yaml` changes,
because a dynamic model of one unit is not the flowsheet's steady case and the step between them
is a design decision rather than a unit conversion. A worker that returns stream values under
this adapter is refused, naming the streams.

`cheme maturity` is unchanged by such a run and says why: its `predictive` level asks that the
*flowsheet* be simulated, which this does not do and is not meant to.
