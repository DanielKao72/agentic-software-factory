# Architecture

## Product

```text
FastAPI adapter
      |
      v
CampusFlowService        <- business rules
      |
      v
SQLiteCampusFlowRepository
      |
      v
SQLite
```

Rules: API does not implement business policy; Repository does not decide business policy; Service coordinates behavior.

## Factory

```text
Change Request -> Intake -> Planner -> HUMAN GATE -> Coder -> Verification
                                                   -> Reviewer + Security
                                                   -> HUMAN REVIEW
                                                   -> Fix / Re-review
                                                   -> HUMAN RELEASE
                                                   -> PR Evidence
```

The Reviewer must inspect requirements, architecture, changed code, tests, verification evidence and actual APIs/dependencies. It must not treat the Coder's own claims as proof.

### Control model

`factory_app/orchestrator.py` is deterministic code and the only writer of `runs/<CR>/factory-state.json`. Agents return reports; they do not choose the next step. `factory_app/state.py` rejects any transition that is not declared, and a `WAITING_*` status can only be left through a recorded human decision.

| Gate | Status | Decided by | Purpose |
|---|---|---|---|
| Gate 0 | `WAITING_CLARIFICATION` | Product Owner | Resolve ambiguous requirements |
| Gate 1 | `WAITING_PLAN_APPROVAL` | Product Owner + Tech Lead | Approve, modify or reject the plan |
| Gate 2 | `WAITING_FINDING_DECISIONS` | Human Reviewer | Decide each review and security finding |
| Gate 3 | `WAITING_RELEASE_DECISION` | Release Manager | Decide READY or NOT_READY |

Review stage: the orchestrator first runs Semgrep (Docker), pip-audit and detect-secrets and saves `semgrep.json`, `pip-audit.json` and `secrets.json`. A scanner that cannot run is recorded as `TOOL_UNAVAILABLE`, never as clean. Reviewer (`08-review-report.md`) and Security (`09-security-report.md`) then run in separate fresh sessions. Neither sees the Coder's report or the other's output. Their findings are consolidated in `findings.json`, and Gate 2 requires a decision for every finding (`factory decide`, logged in `10-human-review-decisions.md`). ACCEPTED and MODIFIED findings are the only ones the fix round may address.

Fix loop (bounded by `MAX_FIX_ROUNDS`): in `FIXING` the Coder receives only the authorized findings (with the human reason, which is the instruction for MODIFIED ones) and may write only the approved plan's files plus the files those findings name, still limited to `campusflow/` and `tests/` (`11-fix-report.md`). `REVERIFYING` re-runs the deterministic gate and the scanners (`12-re-verification.txt`); a failure returns to `FIXING` up to `MAX_VERIFY_ATTEMPTS`, then `NOT_READY`. A fix never reaches re-review while it fails. In `REREVIEWING`, Reviewer and Security run again in fresh sessions, each re-checking only its own authorized findings (RESOLVED / NOT_RESOLVED) and reporting new problems (`13-re-review.md`); they still never see the Coder's reports. Any new or unresolved finding goes back to Gate 2. Authorizing fixes beyond `MAX_FIX_ROUNDS` ends the run as `NOT_READY`.

Evidence and release: `factory_app/evidence.py` generates `traceability.md` (Requirement/AC -> Task -> Code -> Test -> Finding -> Human decision) and `factory-run.json` (section 14 format) deterministically from the run's own artifacts, and computes which required artifacts are missing. The Evidence agent then writes `14-evidence-summary.md`; it recommends but does not decide, and if it omits missing evidence this is recorded. At Gate 3 the Release Manager runs `factory release`; READY is refused while a deterministic blocker remains (verification not PASS, undecided or unresolved authorized findings, missing evidence), NOT_READY is always possible, and the decision is saved in `15-release-decision.json`.

| Artifact | Produced by |
|---|---|
| `00`-`09`, `findings.json`, scanner JSON | M1-M3 stages |
| `10-human-review-decisions.md` | Gate 2 (human, CLI) |
| `11-fix-report.md` | Coder, fix rounds |
| `12-re-verification.txt`, `12-junit.xml` | deterministic gate + scanners |
| `13-re-review.md` | Reviewer + Security (composed by the orchestrator) |
| `traceability.md`, `factory-run.json` | `factory_app/evidence.py` (no LLM) |
| `14-evidence-summary.md` | Evidence agent |
| `15-release-decision.json` | Gate 3 (human, CLI) |

Earlier rounds of an agent artifact are kept as `<name>.rN.<ext>`; nothing is overwritten silently. Every human decision is recorded with the person's name, role and reason (`--by "<name> / <role>"`).

`WAITING_HUMAN` is the escalation path when an agent hits a stop condition. `READY_FOR_HUMAN_MERGE` is the furthest the factory can go; it never merges. Roles and agents are listed in `docs/TEAM.md`.
