VERDICT: PLAN_READY
```json
{
  "tasks": [
    {
      "id": "TASK-01",
      "description": "Update SQLiteCampusFlowRepository to create an event-specific priority table (CREATE TABLE IF NOT EXISTS event_priorities ...) and methods to store and retrieve priority user IDs for events, without altering existing events/registrations schema columns.",
      "requirements": ["AC-CR005.1"],
      "files": ["campusflow/repository.py"],
      "tests": ["tests/product/test_service.py"]
    },
    {
      "id": "TASK-02",
      "description": "Update CampusFlowService.create_event to accept optional priority_user_ids (defaulting to empty), validate/store them, and implement registration priority rules (ACTIVE vs WAITLISTED, promotion order prioritizing priority users first, then FIFO by registration id, preserving existing ACTIVE spots, CR-001 waitlist, CR-003 duplicate 409, and cancellation/re-registration group end behavior).",
      "requirements": ["AC-CR005.1", "AC-CR005.2", "AC-CR005.3", "AC-CR005.4", "AC-CR005.5"],
      "files": ["campusflow/service.py", "campusflow/repository.py"],
      "tests": ["tests/product/test_service.py"]
    },
    {
      "id": "TASK-03",
      "description": "Update FastAPI adapter in campusflow/api.py and add unit/API tests in tests/product/test_api.py and tests/product/test_service.py covering priority user registration, popular event waitlisting, promotion rules, tie-breaking FIFO, duplicate rejection (409), cancellation re-entry, and ensuring priority list is not exposed in API responses or domain/event representations.",
      "requirements": ["AC-CR005.1", "AC-CR005.2", "AC-CR005.3", "AC-CR005.4", "AC-CR005.5", "AC-CR005.6"],
      "files": ["campusflow/api.py", "tests/product/test_service.py", "tests/product/test_api.py"],
      "tests": ["tests/product/test_service.py", "tests/product/test_api.py"]
    }
  ],
  "files_to_touch": [
    "campusflow/repository.py",
    "campusflow/service.py",
    "campusflow/api.py",
    "tests/product/test_service.py",
    "tests/product/test_api.py"
  ],
  "architecture_constraints": [
    "Adhere strictly to API -> Service -> Repository dependency direction.",
    "Business rules reside in CampusFlowService; repository only handles persistence and data retrieval.",
    "Do not alter Event domain entity or expose priority list in GET /events or other responses.",
    "Use a separate event_priorities table created with CREATE TABLE IF NOT EXISTS to preserve backward compatibility with existing databases.",
    "Do not remove, rename, or weaken existing tests."
  ],
  "security_notes": [
    "Ensure input validation on priority user IDs and no secrets exposure."
  ],
  "open_questions": []
}
```

## Implementation Plan: CR-005 — Priority Access

### Summary of Scope & Gate 1 Modifications
This implementation plan satisfies Change Request CR-005 ("Priority Access") in strict accordance with the Product Owner authoritative policy (Gate 0) and the Tech Lead / Product Owner plan approval instructions (Gate 1).

### Key Architectural & Design Constraints
1. **No Domain/API Exposure of Priorities**: `domain.py` and `Event` remain unchanged. Priority user lists are **not** exposed in `GET /events` or any API responses.
2. **Backward-Compatible Database Schema**: Instead of changing `events` or `registrations` table columns, priority user IDs are stored in a new dedicated SQLite table (`event_priorities`) created with `CREATE TABLE IF NOT EXISTS`, ensuring existing `campusflow.db` files continue to function seamlessly.
3. **Service-Driven Business Logic**: Priority calculation and promotion ordering logic reside entirely within `CampusFlowService`. The repository provides raw persistence and querying methods.
4. **Promotion and Tie-Breaking Rules**:
   - Events are popular when they have no active (`ACTIVE`) free spots available (i.e. capacity is full).
   - If active spots are available, everyone registers normally (`ACTIVE`). If full, registrations are waitlisted (`WAITLISTED`).
   - When an active spot is freed up, promotion selects the waitlisted user with the highest priority first. If multiple users share the same priority (or no priority), ties are resolved FIFO (earliest registration `id` / arrival order).
   - Active users are never displaced, and capacity is never pre-allocated or reserved.
   - Preserves CR-001 waitlist behavior, CR-003 duplicate registration rejection (`409 Conflict`), and re-registration after cancellation entering at the end of their respective group.
5. **Testing**: Comprehensive tests added to `tests/product/test_service.py` and `tests/product/test_api.py`. Existing tests are never removed, renamed, or weakened.