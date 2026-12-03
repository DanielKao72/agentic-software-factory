VERDICT: NO_GAPS
```json
{"gaps": [],
 "tests_added": [
  "tests/product/test_service.py::test_register_when_space_is_available",
  "tests/product/test_service.py::test_registration_rejects_when_event_is_full",
  "tests/product/test_service.py::test_cancel_waitlisted_user_removes_without_promoting"
 ],
 "masking_tests": []}
```

### Test Analysis Report for CR-001 (Event Waitlist)

1. **Requirements Coverage against AC-CR001**:
   - **AC-CR001.1 (Below capacity remains active)**: Covered by `test_register_when_space_is_available` and initial registrations in full event tests verifying `status == "ACTIVE"`.
   - **AC-CR001.2 (Full event -> WAITLISTED)**: Covered by `test_registration_rejects_when_event_is_full` where additional registrations receive `status == "WAITLISTED"`.
   - **AC-CR001.3 & AC-CR001.4 (FIFO waitlist and cancellation promotion)**: Covered by `test_registration_rejects_when_event_is_full` where canceling the active participant (`student-1`) promotes the first waiting user (`student-2`) to `ACTIVE` while keeping subsequent waiting users (`student-3`) waitlisted.
   - **AC-CR001.5 (Baseline event/list behavior does not regress)**: Covered by existing baseline and extended service tests passing successfully.
   - **Additional boundary/negative test**: `test_cancel_waitlisted_user_removes_without_promoting` explicitly verifies that canceling a waitlisted registration removes it without promoting subsequent users.

2. **Test Quality & Robustness**:
   - Tests assert both return values / domain statuses and repository state correctly.
   - No masking or brittle tests detected; all tests fail if the respective waitlist/promotion logic is broken.
   - Verification suite (`pytest` and `ruff`) passes completely.