VERDICT: IMPLEMENTED
```json
{"tasks_done": ["TASK-01", "TASK-02", "TASK-03", "TASK-04"], "files_changed": ["campusflow/domain.py", "campusflow/repository.py", "campusflow/service.py", "campusflow/api.py", "tests/product/test_service.py"], "commits": ["ab79b7b5795b592917b92bc52c7a929f767d5dbd"],
 "verification_ran": true, "findings_fixed": [], "notes": "Implemented event waitlist (ACTIVE/WAITLISTED), FIFO ordering by autoincrement registration ID, active-only capacity counting, cancellation promotion logic, and comprehensive product tests."}
```

# Coder Report — CR-001

## Summary of Work Done
- **TASK-01**: Updated `Registration` domain model with `status` (`ACTIVE` / `WAITLISTED`) and database schema/repository queries in `campusflow/repository.py` to support FIFO waitlisting and active capacity counting.
- **TASK-02**: Implemented waitlist registration and cancellation promotion logic in `CampusFlowService` (`campusflow/service.py`). Registrations when capacity is full are marked `WAITLISTED`; canceling an `ACTIVE` registration promotes the earliest `WAITLISTED` registration (lowest ID) to `ACTIVE`. Canceling a `WAITLISTED` registration removes it without promoting.
- **TASK-03**: Verified FastAPI endpoints return proper registration status upon creation.
- **TASK-04**: Replaced `test_registration_rejects_when_event_is_full` with comprehensive tests verifying below capacity active state, full event waitlisting (FIFO), cancellation promotion, waitlisted cancellation without promotion, and baseline regression protection in `tests/product/test_service.py`.