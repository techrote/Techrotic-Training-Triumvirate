# Experimental commander world laboratory

## Status and boundary

COMMANDER-WORLD-RENAISSANCE-001 adds an independently reviewable experimental
environment under **techrotic_training_triumvirate.worldlab**. Disposition is
**Draft / HOLD**. The trained commander is not executed or re-admitted here.
The existing world, ttt-command-v1, runtime, training, evaluation and experiment
controller remain unchanged, including PR #48's durable pause fence. Historical
negative evidence and the later bounded admission retain their original meaning.

This package has no training, optimizer, GPU reservation, model download,
inference transport or unpause path. Its direct module entry point does not
import the paused programme. New tests include an import/read fence proving a
scripted run and its replay work without the legacy training, evaluation or
experiment modules and without reading historical evidence.

The worlds are fresh public development material. They do not replace the frozen
benchmark, become a training corpus, or extend the admitted model's measured
observation vocabulary. Future model execution requires explicit authorization,
available verified artifacts, an observation/action compatibility design and
separate behavioural qualification.

## Versioned public surfaces

| Surface | Identity | Authority |
|---|---|---|
| Scenario document | ttt.worldlab.scenario, version 1 | Human author / generator blueprint |
| Action | ttt-worldlab-action-v1 | Untrusted bounded intent |
| Observation | ttt.worldlab.observation, version 1 | Deterministic admitted projection |
| Decision | ttt-worldlab-decision-v1 | Script, manual or recorded proposal |
| Replay | ttt.worldlab.replay, schema version 1 | Observer archive, verified by execution |
| Current state identity | ttt.worldlab.state-identity, version 1 | State plus complete event-chain commitment |
| Software report | ttt.worldlab.software_qualification, version 1 | Public experimental controls only |

Authority construction revalidates a supplied Scenario dataclass through the
same strict loader used for imported JSON. Action dictionaries are validated by
Action.from_dict at the step boundary; plain dataclass construction alone is not
a validation boundary. Unknown fields, versions, illegal types,
duplicate identities and invalid relationships refuse. Boolean values do not
stand in for integers. Documents bound dimensions (at most 24 by 20), units (8),
objectives (12), duration (512 ticks), stocks, action quantities and events.

Only the authority-produced observation is passed into a controller. Full
scenario documents, seeds, future events, private snapshots, resource ledgers,
replay archives and software-report annotations stay outside that interface.
Human observer mode and the scenario studio are explicitly privileged.

## World mechanics

The grid is an abstract logistics simulation. It is not a physical terrain,
combat, collision or real-game model. Friendly units may share a tile. A move is
one cardinal step, with a duration of one to three ticks according to terrain.
The authority fixes duration at dispatch and checks passability during execution.
Movement and exertion consume energy; rest restores up to four energy.

Resources are finite. Gathering occurs on the unit's current tile; delivery and
unit-to-unit transfer require Manhattan distance at most one. Cargo capacity is
checked both on admission and where necessary again during execution. Resource
accounts distinguish material still present, committed to completed/active work,
and destroyed by fire. Every completed tick checks conservation.

Projects declare material requirements, prerequisite objectives, a worker quorum
and a required specialist capability. Every work tick needs enough assigned
workers and at least one qualified specialist. Waiting for supplies or colleagues
does not burn work energy. Materials commit once when a staffed project starts;
cancellation or fatigue retains completed work and never consumes them twice.
Zero-work delivery objectives finish after supplies and prerequisites are met.

Completed bridges change terrain; completed firebreaks clear nearby fire.
Scheduled flood, fire, storm and terrain changes can close routes, drain exposed
crews or destroy resources. These are seeded scenario events. They do not ask a
language model to invent what happened.

## Tick order and failures

A step bounds and parses the whole action batch. Oversized batches refuse before
advancing; malformed individual actions become bounded rejection receipts. At
most one command per unit is admitted in a tick. Duplicate command identities,
stale generations, unavailable references and precondition/resource violations
refuse. All commands use the same pre-step generation and deterministic unit order.

After dispatch, time advances, environmental changes resolve, unit orders
execute, cooperative work advances, deadlines and terminal conditions resolve,
and observations refresh. Completion on an objective's exact deadline is allowed.
Every declared objective is required; a failed deadline terminates the scenario.
Stepping a finished scenario refuses until reset.

Admission is never a success claim. Two units may both receive accepted orders
to collect the last material or fill the same demand; later execution resolves
the race, and the loser receives a real failure with cargo/resources preserved.
A route may flood after a move was accepted. Transferring to a unit that moved
away can fail after dispatch. Tests retain these causal differences and verify
subsequent recovery.

## Observations, memory and personality

Passive visibility has Manhattan radius three for scouts and two for other
roles; an explicit scout sweep reaches radius five. Undiscovered terrain is
absent. Remembered cells retain their last observed values and timestamps rather
than silently revealing later changes. Declared mission locations, requirements
and status broadcasts are public; local stock/work quantities remain unseen or
last observed until a crew reaches them.

Public and observer event sequences have separate identifiers, so invisible
events do not reveal themselves through gaps in public numbering. Private event
streams are never substituted for observation.events in commander displays or
controller inputs. Tests compare worlds with different hidden cells and events
while their admitted projections remain identical.

CommanderMemory retains objective state, knowledge with observation age and
source hash, intentions and actual failure evidence. Intentions do not update
world facts. Memory exports are diagnostics, not trusted restore files. Imported
replays restore authority only; the observatory explicitly marks commander
memory unavailable. The three scripted doctrines vary
objective priorities, exploration, energy reserves and allocation preferences.
Speech is bounded inert team communication. Authority receipts establish command
acceptance or rejection; authority events establish execution failure, progress
or completion.

RecordedCommander accepts exact observation-hash-bound decisions. It refuses
missing records, stale generations and observation mismatches instead of
repairing tactical values or silently switching to a script. Attribution in an
imported record is a declaration, not proof that a particular model authored it.

## Replay and identities

The recorder stores the explicit initial blueprint, source revision label,
observation hashes, proposed actions/communications, exact authority results and
a chained trace identity. Verification constructs a fresh authority and executes
every stored action; recomputing outer hashes cannot legitimize fabricated
outcomes. Imported replay is read-only; resetting explicitly starts a new world.

The current-state digest includes a versioned state representation and a chained
commitment to every authoritative event. It is distinct from hashing the verbose
observer snapshot. This avoids serializing the complete historical log every
tick while preserving causal provenance. Full observer exports retain the log.
Forking a candidate state detaches mutable state while retaining prior immutable
events. Recorder capacity failures must leave both authority and history intact.

JSON inputs reject duplicate keys, non-finite values, unsupported objects,
excessive nesting and over-budget structures. Replay files are capped at 16 MiB;
normal HTTP requests at 512 KiB. Input limits are part of the format, not a claim
that every maximum-size custom world fits every maximum-duration recording.

## Observatory and reproducibility

The dependency-free server binds to loopback and serves local static assets.
Mutation endpoints validate the host, origin, content type, length and a per-server
request token. No scenario text becomes HTML, JavaScript or a host operation.
The app supports manual queues, scripted step/play/pause, explicit observer mode,
scenario JSON editing, verified trace import/export and replay seeking.

ttt worldlab provides scenario export, recorded runs, readback and a public
scenario/style/seed matrix. Reports identify the actual executing source files,
the caller's commit label and each replay hash. Zero observed failures yields a
null recovery denominator. Same-unit progress after failure is labelled as that
narrow diagnostic, not objective-specific recovery or trained-model competence.

Use [the operator guide](../WORLDLAB.md) for launch and reproduction commands.
The separate CPU-only workflow exercises Linux, Windows and a real browser;
the existing Base CI remains unchanged. Preservation checks compare original Git
tree identities without opening protected evidence. Model, human-character and
game-integration admission remain outside these software results.
