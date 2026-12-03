VERDICT: PLAN_READY
```json
{
  "tasks": [
    {
      "id": "TASK-01",
      "description": "Update Event domain entity and repository schema/methods to store and retrieve priority user IDs for events.",
      "requirements": ["AC-CR005.1", "AC-CR005.2", "AC-CR005.3", "AC-CR005.4", "AC-CR005.5"],
      "files": [
        "campusflow/domain.py",
        "campusflow/repository.py"
      ],
      "tests": [
        "tests/product/test_service.py"
      ]
    },
    {
      "id": "TASK-02",
      "description": "Update service and API adapter to support optional priority user IDs on event creation, event listing, and waitlist promotion prioritizing priority users over non-priority users while preserving FIFO tie-breaking, duplicate registration handling, and cancellation behavior.",
      "requirements": ["AC-CR005.1", "AC-CR005.2", "AC-CR005.3", "AC-CR005.4", "AC-CR005.5"],
      "files": [
        "campusflow/service.py",
        "campusflow/api.py"
      ],
      "tests": [
        "tests/product/test_service.py"
      ]
    },
    {
      "id": "TASK-03",
      "description": "Add comprehensive automated product tests covering event creation with priority user IDs, popular event full capacity waitlisting, priority promotion order on spot release, FIFO tie-breaking within priority and non-priority groups, duplicate registration rejection, and cancellation re-registration behavior without modifying existing tests.",
      "requirements": ["AC-CR005.6"],
      "files": [
        "tests/product/test_service.py"
      ],
      "tests": [
        "tests/product/test_service.py"
      ]
    }
  ],
  "files_to_touch": [
    "campusflow/domain.py",
    "campusflow/repository.py",
    "campusflow/service.py",
    "campusflow/api.py",
    "tests/product/test_service.py"
  ],
  "architecture_constraints": [
    "Adhere to NFR-01: API -> Service -> Repository dependency direction.",
    "Business rules and policy coordination reside strictly in CampusFlowService.",
    "Repository handles SQLite persistence and query ordering.",
    "API adapter handles request validation and HTTP status code translation."
  ],
  "security_notes": [
    "NFR-03: No secrets introduced or handled.",
    "Input validation enforced for event creation and registration payloads."
  ],
  "open_questions": []
}
```

# Implementation Plan: CR-005 — Priority Access

## Overview
CR-005 introduces priority access to events based on an authoritative Product Owner policy defined in Gate 0. Specifically:
1. When creating an event, organizers can specify an optional list of priority user IDs (`priority_user_ids`), defaulting to an empty list.
2. Event discovery (`list_events` / `get_event`) exposes event details including priority configuration.
3. When capacity is available, anyone registers normally (`ACTIVE`). When full, registrations are waitlisted (`WAITLISTED`).
4. When a spot is freed up (via cancellation), priority users on the waitlist are promoted first before non-priority users.
5. Ties among people with the same priority (or no priority) are resolved on a first-come, first-served basis (FIFO order of arrival/waitlisting).
6. Retention of CR-001 waitlist behavior, CR-003 duplicate registration rejection (409 conflict), and re-registration after cancellation entering at the end of their respective group.
7. Existing tests are preserved, unrenamed, and unweakened, with new comprehensive product tests covering all rules.

## Task Breakdown

### TASK-01: Update Domain Entity and Repository
- **Requirements**: AC-CR005.1, AC-CR005.2, AC-CR005.3, AC-CR005.4, AC-CR005.5
- **Files**: `campusflow/domain.py`, `campusflow/repository.py`
- **Description**:
  - Update `Event` dataclass to include `priority_user_ids: list[str]`.
  - Update `SQLiteCampusFlowRepository` schema (`events` table or a related `event_priorities` table, or JSON/CSV storage) to persist and retrieve priority user IDs for each event.
  - Update `create_event`, `get_event`, and `list_events` repository methods to handle `priority_user_ids`.
  - Update `promote_next_waitlisted` repository method to select the next waitlisted registration adhering to priority order (priority users first, then non-priority users) and FIFO order within each group (ordered by registration ID).

### TASK-02: Update Service Layer and API Adapter
- **Requirements**: AC-CR005.1, AC-CR005.2, AC-CR005.3, AC-CR005.4, AC-CR005.5
- **Files**: `campusflow/service.py`, `campusflow/api.py`
- **Description**:
  - Update `CampusFlowService.create_event` to accept `priority_user_ids` (defaulting to empty list if not provided or None) and validate inputs.
  - Update `EventCreate` Pydantic model in `campusflow/api.py` to accept optional `priority_user_ids: list[str] = Field(default_factory=list)`.
  - Ensure registration, duplicate check (409), capacity checks, and cancellation / promotion logic coordinate correctly through the service and repository.

### TASK-03: Add Comprehensive Product Tests
- **Requirements**: AC-CR005.6
- **Files**: `tests/product/test_service.py`
- **Description**:
  - Add product tests covering:
    - Event creation with priority user IDs and verification in event listing.
    - Popular event full capacity waitlisting.
    - Promotion of priority waitlisted users before non-priority waitlisted users upon cancellation.
    - FIFO tie-breaking within priority and non-priority groups.
    - Retention of duplicate registration rejection (409) and cancellation / re-registration rules.
    - Verification that existing tests remain intact and passing.