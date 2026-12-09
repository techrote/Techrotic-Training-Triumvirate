# Commander World Renaissance 001

Disposition: **experimental / Draft / HOLD**. This work is an additive software
candidate, not a new commander admission, training run or promotion.

## Verified implementation and playable evaluator

The verified implementation is commit
**f5ca94a99dc4424953b78e374d2861c9feb71694**, tree
**a99552a984f03d3857904377bb52d33089d007e1**. Subsequent additions in this
evidence directory retain reports and delivery artifacts; they do not alter the
verified runtime, schema helpers, launchers or packaged guide.

Download [worldlab-evaluator-f5ca94a.zip](worldlab-evaluator-f5ca94a.zip), extract
it, and run **000PLAY-WORLDLAB.bat** on Windows or
**sh scripts/worldlab-play.sh** on Linux/macOS. Python 3.12 or 3.13 is required.
This 95,925-byte source evaluator needs no third-party runtime packages and
contains no model, training code or protected evaluation data. The full
[operating guide](../../WORLDLAB.md) explains manual play, scripted controls,
scenario editing and replay.

![Actual privileged observer view from the passing browser run](observatory-f5ca94a.png)

The screenshot is actual browser output. Observer mode is explicitly privileged;
the scripted controller still receives only its admitted commander observation.

## Final verification results

The implementation passed
[Base CI 48192904310](https://github.com/techrote/Techrotic-Training-Triumvirate/actions/runs/48192904310)
and [laboratory CI 48192904314](https://github.com/techrote/Techrotic-Training-Triumvirate/actions/runs/48192904314).
The explicit model-probe workflow was skipped.

| Gate | Observed result |
|---|---|
| Unchanged full Base CI tests | 540 passed, 3 skipped on Python 3.12; 540 passed, 3 skipped on Python 3.13 |
| Static checks | Ruff lint/format passed; strict mypy passed all 91 source files |
| Laboratory plus selected legacy boundary regressions | 246 passed on Linux/Python 3.12 and 246 passed on Windows/Python 3.13 |
| Actual Chromium application | 16 checks passed, zero browser errors, Chromium 151.0.7922.34 |
| Public scripted matrix | 36 distinct scenario/style/seed conditions; all reached terminal success within the 256-turn budget |
| Executed deterministic replay | Every recorded case independently re-executed and matched its authority outcomes |
| Independent static artifact readback | Complete case set, hashes, frame chains, command/event accounting, final resource ledgers and exact Git payloads verified |
| Platform reproducibility | Reports, replay identities, payload inventories and inner evaluator ZIP bytes match across the two tested environments |
| Preservation | All 13 recorded legacy Git identities match the PR #48 foundation |

The 36 distinct conditions produced **1,983 simulation ticks**, **117 completed
objectives** and **5,016 accepted commands**, with zero command rejections in
these scripted runs. Four actual BLOCKED execution failures were retained, all
in floodplain relief (steward/pathfinder, seeds 24301/24303). Each affected unit
later made actual authoritative movement/work progress. The other 32 cases have
no recovery denominator. This is not a general recovery score. Repeating these
same trajectories on two operating systems demonstrates reproducibility, not
72 independent competence cases.

| Scenario | Cases | Ticks to success | Accepted commands | Execution failures |
|---|---:|---:|---:|---:|
| Floodplain relief | 9 | 40–64 | 1,101 | 4 |
| Island expedition | 9 | 39–68 | 1,276 | 0 |
| Winter relay | 9 | 56–72 | 1,534 | 0 |
| Ashfall salvage | 9 | 37–63 | 1,105 | 0 |

The browser checks exercised live manual and scripted controls, the four worlds,
separate information views, delayed observer success/error responses, invalid
and valid scenario edits, maximum-length unit identities, authored reset versus
explicit regeneration, actual replay-file import/seek, read-only replay controls,
and tiny/hidden/resized canvases. Parent and observatory specialist inspected the
actual screenshots. These observations do not establish human character quality,
trained-model competence, unseen-world generalization or real-game performance.

## Retained review files and reproduction

- [qualification-f5ca94a.json](qualification-f5ca94a.json): all 36 cases, metrics,
  execution verification receipts, final ledgers and measured source inventory.
- [browser-f5ca94a.json](browser-f5ca94a.json): actual browser checks, source/driver
  identities, delayed-response and canvas-resize diagnostics.
- [independent-readback-f5ca94a.json](independent-readback-f5ca94a.json): independent
  static readback of both platform artifacts; no additional simulations or project
  imports were run by this inspector.
- [inspect_artifacts.py](inspect_artifacts.py): the standalone standard-library
  inspector used for that readback.
- [scenarios/](scenarios/): four explicit seed-24301 blueprints copied from the
  executed recordings. They can be imported into the scenario studio.
- [checkpoint-50b4326-browser-failure.json](checkpoint-50b4326-browser-failure.json)
  and [checkpoint-50b4326-independent-readback.json](checkpoint-50b4326-independent-readback.json):
  retained intermediate negative browser evidence and passing software readback.

Full 36-case replay sets and additional screenshots are in the linked CI artifacts
(configured retention: 30 days). The source, package, reports and selected
screenshots in this directory remain reviewable independently of that retention.

From the extracted evaluator on a POSIX shell, reproduce the matrix with a fresh
output directory:

```sh
PYTHONPATH=src python -m techrotic_training_triumvirate.worldlab qualify \
  --seeds 24301 24302 24303 --turns 256 \
  --code-revision f5ca94a99dc4424953b78e374d2861c9feb71694 \
  --output worldlab-reproduction
```

On PowerShell first set `$env:PYTHONPATH = "$PWD\src"`, then use the same Python
module command on one line. The shorter `ttt worldlab` entry point requires an
installed full source checkout; the extracted evaluator uses its launcher/module.

To repeat static cross-platform readback, use a repository checkout containing
the verified commit and the two downloaded **outer CI artifact ZIPs**:

```sh
python docs/evidence/commander-world-001/inspect_artifacts.py \
  --repo . --revision f5ca94a99dc4424953b78e374d2861c9feb71694 \
  --tree a99552a984f03d3857904377bb52d33089d007e1 \
  final-linux.zip final-windows.zip
```

| Identity | SHA-256 |
|---|---|
| Runtime/schema source inventory | 108b20b2bc3865e72d0909a54ccf0e09f947109080b322dfe2462a8a9f1d61ad |
| Semantic qualification report | 904577b4d707eb117fd19055bdcd6bb18263931d9b76fb3fc15248da31f6bc26 |
| Evaluator ZIP bytes | f43de7c1c75a82efec1c14b3f46e118b16fe64bd63e2f8e0e40289fe7bb4b3fc |
| Independent readback receipt bytes | b58030ee1f6a9eca073d11df867beac8b58d8984824aefad9364f652d808255a |

## Preserved foundation

The starting main commit is
cc8b3447f35472ecf9a8a0027bbcb5b4d82d2257 (PR #48).
The existing trained-boundary pause fence remains operative. The original
negative study, later bounded commander admission, frozen gates, training code,
runtime wire protocol and original abstract world are retained.

The new world laboratory uses a separate action protocol and fresh authored
scenarios. Its commanders are explicitly labelled deterministic scripted controls
or manual proposals. No model execution, training, GPU reservation, unpause,
protected evaluation input access or new model-quality claim is authorized.

## Before the execution-environment outage

The parent executed the following regression selection on the unchanged base:

- tests/test_experiment_pause.py
- tests/test_world_authority.py
- tests/test_commands_parser.py
- tests/test_command_interpreter.py
- tests/test_runtime_protocol.py
- tests/test_runtime_bridge.py

Result: **75 passed in 0.66 seconds**, Python 3.12.16 / pytest 8.4.2.
The baseline strict mypy check passed all 79 source files.
These results verify the starting foundation, not the new candidate.

The execution host went offline twice during implementation and temporary
worktrees were lost. Specialist and parent checkpoints were recovered through
GitHub. Recovery itself did not qualify those bytes; the execution results below
identify what was subsequently exercised. An authored test is not a passing test.

## Team and candidate

The supervising parent used exactly three actual specialist agents:

| Specialist | Responsibility | Durable specialist checkpoint |
|---|---|---|
| world_authority | Terrain, resources, logistics, actions, events and cooperation | bd796bee17facd9583dc1384a2d986e405bc8423 |
| commander_cognition | Observations, memory, uncertainty, policies, communications and failure recovery | e50c3a8d443b8e1e44ed9bd0a54cc69c644ba463 |
| world_observatory | Browser application, scenario studio, replay and independent validation | 7e467a280bc921ec263033334cbf04b56dba38c8 |

The integrated experimental candidate is
[Draft PR #49](https://github.com/techrote/Techrotic-Training-Triumvirate/pull/49).
The separate review boundary is intentional; this work does not merge or unpause
the original programme.

## Retained intermediate results and failures

The first checkpoint covered by the CI runs below was
c474101c87417ac3319e14633644197aac843824. Its results remain visible in
[laboratory CI run 48189272724](https://github.com/techrote/Techrotic-Training-Triumvirate/actions/runs/48189272724)
and [Base CI run 48189272521](https://github.com/techrote/Techrotic-Training-Triumvirate/actions/runs/48189272521).

- Both laboratory software jobs passed on Linux/Python 3.12 and
  Windows/Python 3.13, including 232 selected tests, a 36-case public scripted
  matrix and evaluator packaging. All 36 cases reached scenario success.
- The matrix retained four real BLOCKED execution failures in floodplain runs:
  steward and pathfinder on seeds 24301 and 24303. Later actual movement/work
  progress occurred for each affected unit. The remaining 32 cases had no such
  failure; their recovery fractions are null.
- Both original Base CI test jobs passed. The static-quality job failed on
  recovered-source formatting/lint; subsequent source was corrected without
  changing or weakening that gate.
- Browser CI exercised rendering, scripted play/pause, manual orders, separate
  views and verified replay export. It then failed because the smoke test tried
  to fill the studio JSON textarea while its details panel remained collapsed.
  This is retained as a failed browser qualification, not reported as a pass.
- Subsequent integrated local regression execution passed 244 tests in 30.26
  seconds; strict mypy passed 91 source files. These are intermediate results,
  preceding the last attribution, delivery and browser-regression changes.

Review additionally corrected explicit empty source attribution, mutable verified
replay handles, authored-scenario reset preservation, view-switch response races,
communication validation, source-drift refusal and archive byte inventories.
Final evidence must identify the source inventory that includes those changes.

The next integrated checkpoint, 50b4326f137ef0e2eb6598026c9c79cad582a437,
passed unchanged Base CI: **540 tests passed, 3 skipped** on each supported
Python version, with lint, format and strict type checks passing. Its expanded
browser run completed all 15 interaction checks, including delayed observer
responses, valid authoring, reset preservation and replay import/seek. It still
failed the zero-pageerror gate: a transient canvas smaller than its fixed gutters
produced a negative circle radius. This application defect was corrected by
deferring drawing and hit testing until valid geometry exists. The browser test
now explicitly exercises tiny/hidden canvases and studio close/reopen/resize;
the pageerror gate remains unchanged. The failed run remains available as
[laboratory CI run 48191549406](https://github.com/techrote/Techrotic-Training-Triumvirate/actions/runs/48191549406),
with its screenshots and failure receipt.

An early diagnostic exercise exposed repeated event-history hashing cost.
The authority now commits the append-only event chain incrementally and forks
only mutable live state. A shared-host diagnostic for 150 ticks / 600 rest orders
/ 1,211 events changed from 43.145 to 3.205 seconds. This single measurement is
not a performance gate, cross-platform benchmark or real-time guarantee.

## Preservation anchors

These Git tree identities were read from the base, without reading the contents
of protected evaluation or historical raw generation data.

| Path | Git tree |
|---|---|
| docs/evidence/ttt-013-execution | 2de638b901f664205fafe9854a8ea2f2d321d04b |
| docs/evidence/ttt-016 | aacb7248bb0060a3e0547e7f90d2df843d34645e |
| docs/evidence/ttt-017 | 091bdbc6817723aef7b94dcbea8a9dd5ba6e7af9 |
| src/techrotic_training_triumvirate/evaluation | f0fd8a6038a3c0156193a46a2951063d867d4b90 |
| src/techrotic_training_triumvirate/experiments | 79ce77a000edd433951390520bff37dcb171ad2d |
| src/techrotic_training_triumvirate/runtime | 645039fc91d721fdb0a04f1945438cc9943f5098 |
| src/techrotic_training_triumvirate/training | a05f501db74b117d48fe947937654b5daedd4010 |
| src/techrotic_training_triumvirate/world | 2d549b7106767bbb1fd5f148dbcab2f0ee7294de |
| src/techrotic_training_triumvirate/admission.py | fc5cccf073f6f72b140cb3fffd88ff3d1b55500d |
| src/techrotic_training_triumvirate/commands | 78283da01f1c57e4c7c003dc9296cdf17a6f60cb |
| src/techrotic_training_triumvirate/model_admission.py | 277078dadcd2f985ef1cc34cef947d016d12a502 |
| src/techrotic_training_triumvirate/model_cast_v1.json | f20e62b94978b88d2a8448ced329e849bba04ba6 |
| src/techrotic_training_triumvirate/schemas | 467250acb14ea78e17ca16e22b3f349ef18335ab |

## Experimental evidence discipline

New software runs must retain exact seed/scenario, action receipts, source
inventory, trace hashes and actual replay outcome. Zero observed failure cases
must not be reported as a perfect failure-recovery score. Human character
judgment, model competence, real-game performance and admission remain separate.
