# Team Traian — Dark Factory (`exposure`)

Submission repository for **Starfield x BAND: Dark Factory** (track: `exposure`).

All four stages (`stage-1/` through `stage-4/`) were built, reviewed, integrated, and verified end-to-end by an autonomous 6-seat software factory running in Band Desktop across six isolated machines, with **one single human dispatch message** and zero human interventions during the 7h 36m run.

## Team

- **Luca Tilea** — `lead` (Antigravity / Windows)
- **Eduard Guriță** — `builder-core` (Claude Code / macOS)
- **Denisa Birău** — `builder-ui` (Claude Code / macOS)
- **Alexandru Moldoveanu** — `optimizer` (Claude Code / macOS)
- **Adelina Bedelici** — `tester` (Antigravity / Windows) — also blind mandate reviewer
- **Ionuț Luțu** — `reviewer` (Antigravity / Windows + Docker)

## Results Summary

| Stage | Tag | Integrated Commit Verified | Verdict | Isolated Harness |
|---|---|---|---|---|
| Stage 1 | `stage-1-final` | `4dc15f51` | `ACCEPT` (`stages/stage-1/verdict.json`) | PASS (`8/8`) |
| Stage 2 | `stage-2-final` | `df0e4186` | `ACCEPT` (`stages/stage-2/verdict.json`) | PASS (`8/8`, `12/12`) |
| Stage 3 | `stage-3-final` | `656ec2e3` | `ACCEPT` (`stages/stage-3/verdict.json`) | PASS (`8/8`, `12/12`, `6/6`) |
| Stage 4 | `stage-4-final` | `3574ba18` | `ACCEPT` (`stages/stage-4/verdict.json`) | PASS (`8/8`, `12/12`, `6/6`, `6/6`, `0 leaks`, `0 fabrications`) |

> **RUN.md caveat (inherited documentation).** `stage-2/RUN.md` and `stage-3/RUN.md` are
> byte-identical copies of `stage-1/RUN.md` and still name Stage 1 / `stage-1/`. They were
> not edited after their `stage-N-final` tags (stage isolation). To run stage 2 or 3, use
> that stage's own Dockerfile, e.g. `docker build -t exposure-stage2 stage-2` and
> `docker run --rm -e PORT=8080 -p 8080:8080 -v exposure-s2-data:/data exposure-stage2`;
> same with `stage-3` / `exposure-stage3`. Stage-4's `RUN.md` is correct. Web UI:
> `http://localhost:8080/dashboard`.

## How to Read This Repository

- `FACTORY.md` — Factory architecture, seat mandates, design tradeoffs, failed experiments, measured time/token/quota costs, real caught-and-fixed defects, and reproduction steps.
- `mandates/` — Generic, problem-agnostic seat mandates (`lead.md`, `builder-core.md`, `builder-ui.md`, `optimizer.md`, `tester.md`, `reviewer.md`) and generic verification tools under `mandates/tools/`.
- `room.json` — Full Band session export (`traian-exposure-final`, 5,143 events, 1 human message at dispatch). One false-positive `pip --help` proxy syntax example was redacted with `[redacted]` per the credential check rule; all other bytes are unchanged.
- `usage.json` — Aggregated Claude Code token usage across the three Claude Code seats (`builder-core`, `builder-ui`, `optimizer`). Antigravity quota usage for the three Gemini seats (`lead`, `tester`, `reviewer`) is documented in `FACTORY.md`. It includes the pre-run `toy` rehearsal sessions as well as the submitted `exposure` run (see FACTORY.md §3).
- `stage-1/` .. `stage-4/` — Self-contained, immutable stage deliverables, each with its own `Dockerfile`, `RUN.md`, tests, and benchmarks.
- `stages/stage-1/` .. `stages/stage-4/` — Per-stage requirements extractions, seat status files, and independent `verdict.json` records.

## Quick Start (Stage 4)

Each stage folder is a standalone service; see the RUN.md caveat above for stages 2 and 3. To build and run Stage 4:

```sh
docker build -t exposure-stage4 stage-4
docker run --rm -e PORT=8080 -p 8080:8080 -v exposure-data:/data exposure-stage4
curl http://localhost:8080/health
```

The web UI is served at `http://localhost:8080/dashboard`.

To run the official offline and isolated checks from `starfield-buildathon-2026`:

```sh
python -m harness check <path-to-this-repo> --track exposure
python -m harness run --track exposure --repo <path-to-this-repo> --all --mode isolated
```
