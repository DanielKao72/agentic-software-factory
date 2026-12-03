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

`factory_app/orchestrator.py` is the deterministic writer of run transitions. The human-operated base migration checkpoints base provenance through the same persistence layer. Agents return reports; they do not choose the next step. `factory_app/state.py` rejects any transition that is not declared, and a `WAITING_*` status can only be left through a recorded human decision.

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

While Gate 3 is pending and the review left no findings, `factory rework` records
the human instruction and sends the run back to the Coder. The Coder must produce
a new commit, and the controller repeats test analysis, verification, review and
evidence consolidation. A recorded `NOT_READY` is terminal.


### Worktree isolation and verification context

The controller injects the repository root, run ID and workspace into each agent session.
Workspace tools require the exact registered linked worktree and branch
`factory/<CR>` in that repository. Paths are restricted to the authorized roots.
Workspace and artifact tools refuse symlinks and Windows reparse points along those paths,
and writes refuse hard-linked files. Existing role and plan allowlists still apply.
The path checks assume the local operator and other host processes do not replace
directories during a tool call.

For Coder, the orchestrator projects `07-verification.txt` and `12-re-verification.txt`
into bounded text. JUnit supplies the outcome counts and failing tests when available
and consistent. Otherwise the projection uses pytest text and identifies the fallback.
It lists representative failures before repetitions and reports omitted details.
Full text and JUnit evidence are preserved. Agents can read authorized report pages
using the `next_offset` returned by `read_repo_file` (up to 4,000 characters per page).
The deterministic verification gate continues to run its original commands and criteria.

Evidence Consolidator receives a prioritized initial request capped at 60,000 serialized
characters. It gets `evidence.missing` first, followed by the current verification, human
decisions, findings and traceability when they fit. Archived verification reports and
other files that do not fit remain available under the same read permissions. The artifact
inventory in `factory-run.json` retains their paths and hashes. Evidence can read allowed
run artifacts in 4,000-character pages. The context logs record which files were provided
and which were left available on demand. The global request cap also applies to later turns.

| Setting | Default | Effect |
|---|---:|---|
| `FACTORY_VERIFICATION_CONTEXT_CHARS` | 8000 | Maximum characters per report projection, minimum 512 |
| `FACTORY_MODEL_MAX_INPUT_CHARS` | 80000 | Local cap on serialized ADK contents, instructions and tool declarations per request. Set to 0 to disable. This is a size guard, not a Gemini token measurement. |
| `FACTORY_INPUT_TOKEN_RETRIES` | 1 | Same-model retries on input-token 429 before trying the configured fallback chain |
| `FACTORY_MAX_AGENT_STEPS` | 30 | ADK model calls per invocation. Set to 15 to conserve free-tier quota. |

Request-per-minute 429s retain exponential backoff. Input-token 429s and daily
quota exhaustion can move to a configured alternative. A local request-size violation,
exhausted quota or ADK call limit pauses the CLI with exit code 75 and a recovery hint.
The controller checkpoints the current stage. A resume starts a fresh agent session and
retains any worktree edits already made by tools. Inspect those edits before resuming.

### Human-authorized base migration

Pytest runs inside the run worktree. Updating the controller alone leaves its old factory
suite in that worktree. Git also uses the common ancestor for the factory's three-dot diff.
The migration command adds the reviewed infrastructure commit as a second parent of a
human-attributed integration commit. The original run head is the first parent. The run
keeps its registered branch and its exact diff from the new base, including file modes
and binary data. The original Coder and Test Analyst commits remain reachable.

Run the preview from the controller checkout. Use the full SHA of a reviewed
infrastructure-only descendant of the current base:

    python scripts/factory.py migrate-base CR-002 --to <SHA> --dry-run

The preview uses temporary Git objects, checks that infrastructure files do not overlap
committed or pending run changes, tests the checkout update without applying it and
prints an approval digest. The target history is restricted to factory modules, scripts,
factory tests, CI workflows and the architecture/repository-map documents. Product
changes, project requirements, dependency changes and unrelated paths require separate
coordination. This command supports initialized runs paused before review in IMPLEMENTING,
TEST_ANALYSIS, VERIFYING or VERIFY_FAILED. Complete any active Git operation first.
Use Git 2.38 or newer with modern merge-tree support.

A Tech Lead applies the exact reviewed preview by recording their name and reason:

    python scripts/factory.py migrate-base CR-002 --to <SHA> --apply --approve <DIGEST> --by "Name / Tech Lead" --reason "Approved infrastructure update"

The CLI checks the declared role and digest. Identity relies on the operator and local
repository access controls, as with the other human decisions. Worktree edits and the
index must remain under exclusive operator control during migration. Factory CLI writers
serialize by run. Direct Git commands or older controllers do not participate in that lock.

Under each run, migrations/<id>/before contains the historical artifacts and original state.
The manifest records their hashes, human authorization, old and new bases and heads,
and backup refs under refs/factory-migrations/. Pending product edits are kept in place,
including staged and untracked changes, and verified by checksums. Back them up separately
before beginning if they are important. No run status, decisions, metrics or retry budget
changes during migration.

Until another verification runs, the displayed result is historical. New reports and
run summaries record the current base and evaluated HEAD. The existing baseline counts
retain their original base label. A later run can generate new verification evidence
without replacing the historical snapshot.

If interrupted, inspect status and the pending manifest before continuing:

    python scripts/factory.py migrate-base CR-002 --recover --by "Name / Tech Lead" --reason "Reviewed interrupted migration"

Recovery finalizes a committed checkpoint or rolls back an uncommitted checkout using
the previous ref and the unchanged pending-file fingerprint. A mixed checkout or
unrelated edits stops for manual inspection so recovery cannot overwrite newer work.
Review the backup refs and manifest in that case. The recovery command does not
resume agents. The normal controller remains the entry point for a separately approved
resume.
