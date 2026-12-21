# Team Traian Dark Factory

This document describes the architecture, engineering tradeoffs, failed experiments, measured costs, and failure-recovery behavior of Team Traian's 6-seat autonomous software factory, plus the exact steps for another team to stand it up on a different problem.

## 1. Architecture & Seat Ownership

We built a **6-seat, dual-harness factory** running in a single Band Desktop room across six physically separate machines (each running a dedicated OS user `factory` with clean Git credentials and zero carried-over memory):

| Seat | Harness | Model | Exclusive Ownership | Primary Role |
|---|---|---|---|---|
| `lead` | Antigravity | `gemini-4-neon-high` | `stages/stage-N/status/lead.md`, `main` merges & tags | Opens one stage at a time, assigns exclusive module boundaries and interfaces, merges verified branches (`--no-ff`), freezes completed stages with `stage-N-final` tags |
| `builder-core` | Claude Code | `claude-opus-5-5` | Core backend, persistence, API routes, `Dockerfile`, `RUN.md`, unit tests | Ships a runnable bootstrap skeleton first, then completes core logic and performance follow-ups |
| `builder-ui` | Claude Code | `claude-sonnet-5-5` | Query/read layer, UI assets, query tests | Builds self-contained UI (zero external CDNs) and read endpoints over the agreed contracts |
| `optimizer` | Claude Code | `claude-sonnet-5-5` | Algorithmic/planner module and `bench/` harness | Builds deterministic benchmarks, optimizes algorithmic quality and latency margins (<50% of budget), reports bottlenecks in other modules to their owners |
| `tester` | Antigravity | `gemini-4-hydrogen-high` | `stages/stage-N/requirements_tester.json`, `stage-N/tests_blackbox/` | Independent spec analyst and black-box/Playwright test author; never copies implementation logic |
| `reviewer` | Antigravity | `gemini-4-neon-high` | `stages/stage-N/requirements_reviewer.json`, `stages/stage-N/verdict.json` | Independent gatekeeper with Docker; runs Phase 1 branch reviews and Phase 2 isolated verification |

### Key Design Choices

1. **Exclusive file ownership + no-fast-forward merges (`--no-ff`).** Every seat works on its own branch (`seat/<seat>`) and may only edit files assigned to it. `lead` merges accepted branches sequentially with `--no-ff` and never amends, rebases, or squashes history. This eliminated merge conflicts across 210 commits.
2. **Two-phase review gate.**
   - *Phase 1 (Branch Review):* `builder-core` delivers a minimal runnable skeleton first and `lead` merges it to `main`. Then `builder-ui`, `optimizer`, `tester`, and `builder-core` work in parallel against that baseline. `reviewer` reviews each seat's branch for contract compliance, ownership hygiene, and targeted tests, issuing `BRANCH_ACCEPT` or `REJECT`.
   - *Phase 2 (Integrated Verification):* Only after `lead` merges all accepted seat branches onto `main` does `reviewer` run the full isolated Docker build, official isolated harness, black-box suite (including Playwright UI checks), concurrency/restart probes, and benchmark reproducibility checks. `lead` tags `stage-N-final` only after a Phase 2 `ACCEPT` verdict is committed.
3. **Dual-extraction requirements cross-check.** Both `tester` and `reviewer` independently extract structured requirement clauses from the current stage spec before implementation is reviewed, catching missed edge cases that shipped checks never test.
4. **Generic, zero-leak mandates & tools (`mandates/tools/`).**
   - Every mandate was written without any track-specific vocabulary and audited by a blind teammate (`tester`'s operator, who never opened the `exposure` specs or tests) plus the offline vocabulary scanner.
   - `mandates/tools/check_stage.py`: wraps `python -m harness run` and redacts `stage-(N+1).log` to a single `PASS`/`FAIL` status line so no seat can ever read next-stage test details.
   - `mandates/tools/crash_parallel_probe.py`: generic HTTP concurrency (`parallel`) and restart-persistence (`restart`) probe that compares state via `--state-url` before and after a process kill/restart to catch silent data loss.
   - `mandates/tools/snapshot_usage.sh`: captures timestamped `agy usage --json` snapshots before and after runs for non-Claude seats.
5. **Resumable state on disk.** Every seat writes progress to `stages/stage-N/status/<seat>.md` before long commands so that any seat hitting a transient disconnect or rate limit can resume cleanly from Git state.

## 2. What We Tried That Failed (and How We Fixed It)

Every major failure mode below was discovered during pre-submission rehearsals on the `toy` track and fixed before the final freeze:

1. **Band Routines looked like human steering.** We tested Band Routines to nudge `lead` periodically. Inspecting the exported `room.json` showed Routine posts recorded as `senderType: "User"` with no automation marker. We removed Routines completely.
2. **Antigravity `/schedule` timers blocked Band turns.** Testing `/schedule` on `lead` inside Band held `lead`'s ACP turn open for the entire timer duration and concatenated both outputs into one message, stalling handoffs. We also saw that omitting a space before `@handle` (e.g., `fires.@handle`) prevented Band from parsing `metadata.mentions` and delivering the message. We removed `/schedule` timers from `mandates/lead.md` and added an explicit whitespace-before-`@handle` rule.
3. **Antigravity `AGENTS.md` was ignored inside `repo/`.** Antigravity stops walking upward at the Git repository root, so setting a seat's working directory to `seats/<seat>/repo` caused it to silently skip `seats/<seat>/AGENTS.md`. We changed all Antigravity seats' working directory to `seats/<seat>` with an exact file copy of `mandates/<seat>.md` (no symlinks).
4. **Pre-integration Docker checks wasted rejection budgets.** Reviewing `seat/builder-ui` in Docker before `builder-core` was merged guaranteed build failures. Splitting into `builder-core` skeleton bootstrap → Phase 1 branch review → Phase 2 integrated Docker verification fixed this completely.
5. **Restart probe initially missed silent data loss.** Our first version of `crash_parallel_probe.py restart` only checked `/health` after restart and reported `ok: true` on a service that wiped its state on kill. We added `--state-url` (and optional `--setup-url`) before/after state comparison, exiting non-zero on mismatch.
6. **Band's `band-peer@jam` plugin on Claude Code** interfered with clean permissions and slash commands; disabling it (`claude plugin disable band-peer@jam`, removing `~/.claude/commands/jam.md`) and turning off `Room owners can approve permission asks` made Claude seats 100% autonomous.

## 3. Measured Time, Token Usage, and Cost

### Delivery Timeline (from `room.json` and Git tags)

- **Human dispatch:** `2026-12-20T22:59:39.341Z` (the only senderType "User" message in room.json)
- **First agent text message → final report:** `2026-12-20T23:04:31.071Z` → `2026-12-21T06:40:27.330Z` (**7h 35m 56s**). First→last agent event of any type: `23:00:26.771Z`→`06:40:37.163Z` (7h 40m 10s).
- **Total room events:** 5,143 = 154 text (153 agent + 1 human), 2,383 tool_call, 2,376 tool_result, 224 thought, 6 participant. Agent text by seat: lead 67, reviewer 36, optimizer 18, tester 13, builder-core 12, builder-ui 7.
- **Total commits on `main`:** 210 (`--no-ff`, zero history rewrites)

| Stage | Tag Time (UTC) | Elapsed from Previous |
|---|---|---|
| Stage 1 (`stage-1-final`) | `2026-12-20T23:36:05Z` | ~36 min |
| Stage 2 (`stage-2-final`) | `2026-12-21T00:15:23Z` | ~39 min |
| Stage 3 (`stage-3-final`) | `2026-12-21T03:46:08Z` | ~3h 31 min |
| Stage 4 (`stage-4-final`) | `2026-12-21T06:40:01Z` | ~2h 54 min |

### Model Spend & Quota

#### Claude Code Seats (recorded in `usage.json`, priced at official `harness.usage.PRICES`)

Note: `harness usage` aggregates all Claude Code sessions touching each seat's workspace directory (which includes both the `toy` rehearsal and the submitted `exposure` run on `builder-core`, `builder-ui`, and `optimizer`). All three ran on personal Claude Pro subscriptions ($0 incremental API billing).

- **Disclosure — builder-core model line.** During the run `mandates/builder-core.md` declared
  `Model: claude-sonnet-5-5`; builder-core's own Claude Code usage file records 5 sessions and
  only `claude-opus-5-5` (its entire row in usage.json). After the run we corrected that single
  line to `claude-opus-5-5`; no other mandate line and no stage file changed. With the old line
  `harness.usage.review` reports `undeclared: claude-opus-5-5`; with the corrected line it reports no flags.
- `usage.json` is a manual merge of the three per-machine `harness usage` outputs; its first
  timestamps (2026-12-18, 2026-12-19) prove the toy rehearsal is included. No --exclude was
  possible (no session ids in the raw summaries). Do not regenerate it.

| Seat | Model | Sessions | Input | Cache Write | Cache Read | Output | Equivalent API Cost |
|---|---|---:|---:|---:|---:|---:|---:|
| `builder-core` | `claude-opus-5-5` | 5 | 510 | 1,126,366 | 33,907,392 | 162,660 | $15.67 |
| `optimizer` | `claude-sonnet-5-5` | 6 | 902 | 826,590 | 64,159,435 | 272,856 | $11.21 |
| `builder-ui` | `claude-sonnet-5-5` | 4 | 476 | 1,031,804 | 27,080,935 | 160,206 | $6.89 |
| **Total (Claude Code)** | | **15** | **1,888** | **2,984,760** | **125,147,762** | **595,722** | **$33.77** |

#### Antigravity Seats (measured via `agy usage --json` before/after snapshots)

Antigravity does not emit Claude/Codex JSONL logs for `usage.json`; we measured consumption directly via `agy usage --json` before dispatch (`2026-12-20T22:00Z`) and after completion (`2026-12-21T09:00Z–11:30Z`). All three ran on Antigravity Gemini quotas ($0 API spend):

| Seat | Model | Weekly Quota Before | Weekly Quota After | Weekly Quota Used |
|---|---|---:|---:|---:|
| `reviewer` | `gemini-4-neon-high` | 83% remaining | 47% remaining | **36%** |
| `lead` | `gemini-4-neon-high` | 92% remaining | 81% remaining | **11%** |
| `tester` | `gemini-4-hydrogen-high` | 89% remaining | 83% remaining | **6%** |

Active text windows: lead 23:04:31→06:40:27 (7h35m56); reviewer 23:09:31→06:38:53 (7h29m22);
tester 23:05:45→04:06:59 (5h01m14). Quota snapshots are remaining-fraction percentage points:
lead 91.56→81.48 (10.09 pp), reviewer 83.04→47.15 (35.88 pp), tester 89.44→83.17 (6.27 pp).
These are percentage points (rounded display gives 11/36/6), not "percent used".

## 4. How the Factory Catches and Recovers From Bad Work

Across the four stages, `reviewer` issued **6 formal `REJECT` verdicts** (5 in Phase 1 branch reviews and 1 in Phase 2 integrated verification). Every single defect was routed back to its module owner by `lead`, fixed, re-verified, and accepted with zero human intervention:

1. **Stage 3 Phase 2 Integrated `REJECT` (`dfd55c89` → verdict `aaf7be28`):**
   - After all Stage 3 branches passed Phase 1 and were merged onto `main`, `reviewer`'s Phase 2 integrated run caught a defect in `optimizer`'s planner (`dbe22ff4`): skipping the final-slot free-join pass broke `stage-3/tests_unit/test_core.py::CoreTest::test_stage2_ecosystems_yanks_freezes_slots`.
   - `reviewer` issued a formal Phase 2 `REJECT` naming `optimizer` as owner. `optimizer` diagnosed and pushed the fix, `lead` re-merged, and `reviewer` re-verified `main` (`656ec2e3`) to `ACCEPT`. As a bonus, the fix also reduced held-out mean loss ratio from `0.452` to `0.432`.
2. **Stage 4 Phase 1 Optimization `REJECT` (`df025c55` → verdict `bc8b6f84`):**
   - During Stage 4 read-speed optimization, `reviewer` rejected `builder-core`'s first optimization commit (`df025c55`) during Phase 1 branch review.
   - `builder-core` revised the timeline reuse optimization (`5a076c75`) and added `stage-4/tests_unit/test_known_diff.py` (25 random histories × 30 `as_of`/`known` pairs = 750 comparisons, plain only). `reviewer` separately ran an independent 4-ecosystem differential fuzz in Docker (300/300 comparisons; verdict `0c202fe6`). The same verdict measured `0.118s` worst large-quarter read; the final `test_scale` run gave `/summary` 32ms and `/exposures?limit=500` 38ms.
3. **Earlier Phase 1 `REJECT`s caught before reaching `main`:**
   - Stage 1 `seat/builder-core` (`b4fadfc3` → verdict `c61a1a3d`)
   - Stage 2 `seat/tester` (`1d3ea54f` → verdict `61e5e4b4`) and `seat/optimizer` (`1ef8c94a` → verdict `843dd85a`)
   - Stage 3 `seat/tester` (`6c59b3ac` → verdict `8c6e3dfb`)

**Known inherited documentation defect.** `stage-2/RUN.md` and `stage-3/RUN.md` are verbatim
copies of `stage-1/RUN.md` (same blob `ecb58c94…`), including "Stage 1" and `stage-1` paths.
They are frozen and were deliberately not edited post-tag. Correct commands: `docker build -t
exposure-stage2 stage-2` / `exposure-stage3 stage-3` (each with its own fresh `/data` volume).
Stage-4's `RUN.md` is correct; the UI is at `http://localhost:8080/dashboard`.

## 5. Standing This Factory Up on Another Track

Because all six files in `mandates/` and all three tools in `mandates/tools/` are completely problem-agnostic, another team can reuse this factory as follows:

1. **Create a clean result repository** containing only `mandates/` (including `mandates/tools/`) on `main`.
2. **Provision 6 isolated workspaces** (separate OS user `factory` recommended, with clean Git credentials and zero carried-over memory in `~/.claude/projects/*/memory/` or `~/.gemini/antigravity/knowledge/`).
3. **Configure Band Desktop seats:**
   - *Claude Code seats (`builder-core`, `builder-ui`, `optimizer`):* working directory `seats/<seat>/repo`, paste `mandates/<seat>.md` into Band **Instructions**, set Permission mode to `Dangerously skip permissions`, disable `band-peer@jam`, and disable `Room owners can approve permission asks`.
   - *Antigravity seats (`lead`, `tester`, `reviewer`):* working directory `seats/<seat>` (parent of `repo/`), copy `mandates/<seat>.md` to `seats/<seat>/AGENTS.md` (plain file, not symlink). Ensure Docker is running on `reviewer`'s machine.
4. **Create a fresh Band room** with only the 6 seats, optionally capture `agy usage --json` before starting, and send **one dispatch message** to `@lead` naming the track, result repo URL, kickoff repo location, stage list, and roster. Do not send any further human messages until `@lead` posts its final report.
5. **Export and verify:** download the full session as `room.json`, run `python -m harness usage` on Claude seats (merging if distributed across machines), run `python -m harness check` and `python -m harness run --all --mode isolated` on a fresh clone.
