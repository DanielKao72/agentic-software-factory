VERDICT: PROCEED
```json
{"requirements": ["FR-03", "NFR-02"],
 "change_acceptance_criteria": ["AC-CR005.1", "AC-CR005.2", "AC-CR005.3", "AC-CR005.4", "AC-CR005.5", "AC-CR005.6"],
 "ambiguities": [],
 "questions": [],
 "likely_areas": ["campusflow/domain.py", "campusflow/repository.py", "campusflow/service.py", "campusflow/api.py", "tests/product/"],
 "prompt_injection": false}
}
```

# Intake Report — CR-005: Priority Access

## Requested Outcome
Implement priority access for registrations on popular events in CampusFlow, as clarified by Product Owner Frida Pineda at Gate 0.

## Affected Requirements & Acceptance Criteria
- **FR-03** (Registration) & associated waitlist requirements (CR-001) and duplicate prevention / cancellation rules (CR-003).
- **NFR-02** (Verification) — automated tests required for all business-rule changes.
- **New Change Acceptance Criteria derived from PO policy**:
  - **AC-CR005.1**: Organizers can optionally provide a list of priority `user_id`s when creating an event (defaulting to empty).
  - **AC-CR005.2**: An event is considered popular when it has no active free slots (full capacity).
  - **AC-CR005.3**: When space is available, registrations are accepted normally (ACTIVE); when full, registrations are waitlisted (WAITLISTED). When a slot is freed, priority users on the waitlist are promoted first. Active registrations are never preempted, and slots are not reserved.
  - **AC-CR005.4**: Ties among users with the same priority (or no priority) are resolved by arrival order (FIFO).
  - **AC-CR005.5**: Existing waitlist rules (CR-001), duplicate registration rejection with 409 (CR-003), and re-registration after cancellation placing users at the end of their priority/arrival group are preserved.
  - **AC-CR005.6**: Automated tests covering each new rule must be added without deleting, renaming, or weakening existing tests. Out of scope: editing priority lists after creation, authentication, and migrating existing databases.

## Ambiguities or Conflicts
None. The Product Owner authoritative policy (`02-human-requirement-decision.md`) has fully answered all questions raised during initial intake.

## Likely Repository Areas
- `campusflow/domain.py`
- `campusflow/repository.py`
- `campusflow/service.py`
- `campusflow/api.py`
- `tests/product/`