# Commander World Laboratory

**Experimental candidate / Draft / HOLD.** Four fictional worlds support
manual play, deterministic commander controls, authoring, replay and behavioural
inspection. This is software qualification. The admitted model is not bundled,
loaded or called, and no trained-model success in these worlds is claimed.

## Start the observatory

Use Python 3.12 or 3.13. The runtime requires no third-party Python packages.

On Windows, extract the evaluator ZIP and double-click **000PLAY-WORLDLAB.bat**.
From a source checkout, the same launcher works. On Linux/macOS:

    sh scripts/worldlab-play.sh

Or launch directly from the repository/package directory:

    PYTHONPATH=src python -m techrotic_training_triumvirate.worldlab serve --open

PowerShell equivalent:

    $env:PYTHONPATH = "$PWD\src"
    python -m techrotic_training_triumvirate.worldlab serve --open

The server binds to 127.0.0.1, normally port 8765. Another local port can be
selected with --port. Close the server with Ctrl+C. Nothing is installed,
downloaded, trained or scheduled by these launchers.

After installing the base package, all commands are also available under
**ttt worldlab**. The direct module entry point imports the laboratory and its
schema helpers without loading the paused training/evaluation programme.

## What to try

Select a scenario and seed, choose a commander style, then reset. Step through
the first few decisions and compare the map with the actual command receipts.
Play advances bounded simulation ticks; pause lets you inspect or intervene.
Manual orders use the same authority boundary as scripted proposals.

| Scenario | Main planning pressure |
|---|---|
| Floodplain relief | Moving supplies and coordinating repairs as access changes |
| Island expedition | Discovering useful routes and resources with partial knowledge |
| Winter relay | Managing energy, supplies and cooperative infrastructure work |
| Ashfall salvage | Salvage and delivery amid environmental disruption |

The three scripted styles are **steward**, **pathfinder** and **quartermaster**.
Their labels identify deterministic policies. Their communications are proposed
in-world speech, never authoritative acknowledgements. Personality language and
priority choices are inspectable; no human personality-quality scores are filled.

| Commander | Behaviour to compare |
|---|---|
| Juniper, the steward | Gives deadlines and crew reserves more weight; treats uncertain or hazardous routes cautiously |
| Kestrel, the pathfinder | Scouts earlier and accepts shorter uncertain routes; gives nearby surveys extra priority |
| Brass, the quartermaster | Favours projects that unlock later work, larger cargo carriers and economical supply allocation |

The commander view is the default. It displays admitted observations and
remembered terrain, with observation age and unknown cells visible. The explicit
observer view is privileged: it may reveal the full world, scheduled changes and
other information a commander has not discovered. Switching the human view does
not change the controller's input.

## Authority and failure

The environment owns terrain, resource stocks, cargo, energy, objectives,
progress, visibility and outcomes. An order has to pass exact schema, freshness,
entity, capability and resource/precondition checks before dispatch.

Acceptance is distinct from completion. Environmental changes or depleted
resources can invalidate an accepted order at execution. The next disclosed
observation contains the real failure event. Persistent objectives and
remembered observations help a commander reconsider its allocation.

There are no host-shell, arbitrary-script, filesystem, network or model-loading
operations in the command protocol. Each action names a bounded operation.
A batch contains at most eight actions and only one order per unit per tick.

The experimental protocol is **ttt-worldlab-action-v1**. It does not reinterpret
**ttt-command-v1**, the original runtime protocol, historical episodes or the
trained commander's admitted observation surface.

## Scenario studio

Export a seed-specific blueprint:

    ttt worldlab scenario floodplain-relief --seed 24301 --output relief.json

The studio provides a terrain paint surface and exposes explicit JSON
for editing and validation. Terrain,
finite resource stocks, units, objectives, cooperative worker requirements,
prerequisites, deadlines and scheduled environmental events are authored data.
An invalid document refuses before replacing the current session.
Ordinary reset preserves edits when the scenario ID and seed are unchanged.
Use the explicit catalogue regeneration control to discard those authored edits.

A full scenario is observer/author material. Never give it to a commander as an
observation. The strict loader rejects unknown fields/versions and imposes bounds
on board size, units, resources, event count and duration. All random generator
inputs are explicit seeds; recording stores the full scenario as well as its hash.

Fresh authoring may produce an impossible or strategically poor world. Schema
validity is not a proof of solvability. Compare policies and inspect the receipts.

## Replay and provenance

Exported traces are observer archives. They contain the initial scenario, exact
proposals, communications, receipts, events and hashes. Do not confuse them with
a training corpus or feed the whole archive into a commander.

    ttt worldlab run --scenario winter-relay --seed 24301 --style steward \
        --turns 160 --output winter-run.json
    ttt worldlab verify winter-run.json

On Windows, put each command on one line. Output files use exclusive creation:
select a fresh path rather than overwriting an earlier failed run.

Readback reconstructs a fresh authority and executes recorded proposals. It checks
the recorded observations/results/events/final identities instead of trusting an
asserted success flag. Prefixes can be inspected without claiming the scenario
finished. Hash integrity proves internal consistency, not who authored a trace.

Source inventories hash the executing laboratory and schema-helper files. A
caller-supplied Git revision is recorded separately; compare its source inventory
with the actual commit. Software changes can legitimately invalidate old replay
semantics, which must be explicitly versioned rather than silently accepted.

## Reproducible software experiment

The public matrix compares four authored worlds, three scripted styles and
explicit seeds. It never opens the programme's protected/frozen data.

    ttt worldlab qualify --seeds 24301 24302 24303 --turns 256 \
        --code-revision FULL_COMMIT_SHA --output build/worldlab-matrix

Use a new output directory for every run. Reports retain all cases, including
timeouts and failures, with source identities and independently verified replays.
Every case includes the final resource ledger, checked against the independently
replayed authority: initial stock equals present, consumed and destroyed stock.
The same-unit progress-after-failure diagnostic is narrowly labelled; it is not
proof that the failed objective was eventually recovered. A zero denominator is
null, not a perfect score.

Reproduce tests and static checks with the repository's dev dependencies:

    python -m pytest tests/test_worldlab*.py tests/test_experiment_pause.py
    python -m ruff check src tests
    python -m ruff format --check src tests
    python -m mypy src
    python scripts/verify_worldlab_preservation.py

The existing Base CI remains in force. Separate laboratory CI checks both Linux
and Windows, exercises the browser UI and builds a source evaluator ZIP. Browser
and qualification artifacts identify their source commit.

## Boundaries retained

PR #48's durable pause fence, experiment controller and training code are
unchanged. The original negative evidence and later bounded commander admission
are preserved. No GPU resource, model endpoint, training run, paid API or unpause
is part of this laboratory.

This candidate does not extend the admitted model's qualification to a new
observation/action vocabulary. Any future real-model integration needs explicit
execution authorization, actual available admitted artifacts and separate
compatibility/behavioural qualification. The current controls provide a working
experimental environment while that distinction remains visible.
