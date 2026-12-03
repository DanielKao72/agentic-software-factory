VERDICT: PLAN_READY
```json
{
  "tasks": [
    {
      "id": "TASK-01",
      "description": "Define DuplicateRegistrationError in campusflow/errors.py and add duplicate registration prevention logic in campusflow/service.py using has_registration check (rejecting ACTIVE or WAITLISTED duplicates) without changing registration counts/waitlist order, allowing re-registration after cancellation, and handling 409 status in campusflow/api.py.",
      "requirements": ["FR-03", "AC-CR003.1", "AC-CR003.2", "AC-CR003.3"],
      "files": ["campusflow/errors.py", "campusflow/service.py", "campusflow/api.py"],
      "tests": ["tests/product/test_service.py", "tests/product/test_known_gaps.py"]
    },
    {
      "id": "TASK-02",
      "description": "Update tests/product/test_known_gaps.py per Gate 1 instructions: remove xfail from test_duplicate_registration_is_rejected, check that duplicate registration raises DuplicateRegistrationError for both ACTIVE and WAITLISTED users, verify registrations and waitlist order are unchanged, verify re-registration after cancellation succeeds, and ensure regression test proves the bug is fixed.",
      "requirements": ["AC-CR003.1", "AC-CR003.2", "AC-CR003.3", "AC-CR003.4"],
      "files": ["tests/product/test_known_gaps.py"],
      "tests": ["tests/product/test_known_gaps.py"]
    }
  ],
  "files_to_touch": [
    "campusflow/errors.py",
    "campusflow/service.py",
    "campusflow/api.py",
    "tests/product/test_service.py",
    "tests/product/test_known_gaps.py"
  ],
  "architecture_constraints": [
    "Business rules live in CampusFlowService (NFR-01).",
    "API delegates to Service; Service coordinates repository operations.",
    "Do not modify files outside campusflow/ or tests/."
  ],
  "security_notes": [
    "No secrets introduced or handled."
  ],
  "open_questions": []
}
```

# Implementation Plan: CR-003 (Duplicate Registration Bug)

## Summary of Tasks
- **TASK-01**: Implement `DuplicateRegistrationError` in `campusflow/errors.py`, add duplicate registration checks (`has_registration`) in `campusflow/service.py` for both ACTIVE and WAITLISTED users, ensure cancellation allows re-registration, and handle 409 HTTP response mapping in `campusflow/api.py`.
- **TASK-02**: Update `tests/product/test_known_gaps.py` as requested by Gate 1 plan approval (remove `xfail`, verify `DuplicateRegistrationError` is raised for ACTIVE and WAITLISTED duplicate registrations, confirm that failed duplicates do not alter registration counts or waitlist order, test successful re-registration after cancellation, and ensure regression test coverage).

## Architecture & Compliance
- Follows Layered Architecture (`API -> Service -> Repository`).
- Adheres strictly to the human-approved plan (`runs/CR-003/04-human-plan-approval.md`).
- Restricts modified files strictly to `campusflow/errors.py`, `campusflow/service.py`, `campusflow/api.py`, `tests/product/test_service.py`, and `tests/product/test_known_gaps.py`.