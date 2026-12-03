VERDICT: PLAN_READY
```json
{
 "tasks": [
  {
   "id": "TASK-01",
   "description": "Update domain model Registration and database schema in repository to include status (ACTIVE|WAITLISTED) and provide helper/query updates for FIFO waitlisting and active capacity counting.",
   "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"],
   "files": ["campusflow/domain.py", "campusflow/repository.py"],
   "tests": ["tests/product/test_service.py"]
  },
  {
   "id": "TASK-02",
   "description": "Update service layer (CampusFlowService) to implement waitlist registration logic (ACTIVE if capacity allows, else WAITLISTED via FIFO by registration ID), and cancellation promotion logic (canceling an ACTIVE registration promotes the first WAITLISTED registration to ACTIVE; canceling a WAITLISTED registration removes it without promoting).",
   "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"],
   "files": ["campusflow/service.py"],
   "tests": ["tests/product/test_service.py"]
  },
  {
   "id": "TASK-03",
   "description": "Update FastAPI endpoint in campusflow/api.py to return registration details including status in the 201 response.",
   "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"],
   "files": ["campusflow/api.py"],
   "tests": ["tests/product/test_service.py"]
  },
  {
   "id": "TASK-04",
   "description": "Update product tests in tests/product/test_service.py to replace test_registration_rejects_when_event_is_full with waitlist tests covering below capacity, full event waitlisting (FIFO), cancellation promotion of active participant, and baseline regression protection.",
   "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"],
   "files": ["tests/product/test_service.py"],
   "tests": ["tests/product/test_service.py"]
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
  "Business rules remain in Service (API -> Service -> Repository).",
  "Capacity counts only ACTIVE registrations.",
  "FIFO ordering based on autoincrement registration ID.",
  "Only canceling an ACTIVE registration promotes the first WAITLISTED user."
 ],
 "security_notes": [
  "No secrets introduced; least privilege maintained."
 ],
 "open_questions": []
}
```

# Implementation Plan for CR-001 (Event Waitlist)

## Overview
This implementation plan follows the Tech Lead's Gate 1 modifications and satisfies all acceptance criteria for CR-001.

## Tasks Breakdown

### TASK-01: Update Domain and Repository (`campusflow/domain.py`, `campusflow/repository.py`)
- **Requirements**: AC-CR001.1 through AC-CR001.5.
- **Changes**:
  - Update `Registration` dataclass in `campusflow/domain.py` to include `status: str` (e.g., `"ACTIVE"` or `"WAITLISTED"`).
  - Update `SQLiteCampusFlowRepository` schema creation to include `status TEXT NOT NULL DEFAULT 'ACTIVE'`.
  - Update repository methods (`add_registration`, `list_registrations`, count queries) to handle and filter by `status` as required, ensuring FIFO ordering via autoincrement `id`.

### TASK-02: Update Service Business Logic (`campusflow/service.py`)
- **Requirements**: AC-CR001.1 through AC-CR001.5.
- **Changes**:
  - `register`: Check active registration count (`count_active_registrations`) against event capacity. If capacity allows, add with status `"ACTIVE"`; if full, add to waitlist with status `"WAITLISTED"` (FIFO order by registration ID).
  - `cancel`: Check if the canceled registration was `"ACTIVE"`. If an `"ACTIVE"` registration is canceled and there are waiting registrations (`"WAITLISTED"`), promote the earliest `"WAITLISTED"` registration (lowest registration ID) to `"ACTIVE"`. If a `"WAITLISTED"` registration is canceled, simply remove it without promoting.

### TASK-03: Update API Adapter (`campusflow/api.py`)
- **Requirements**: AC-CR001.5.
- **Changes**:
  - Ensure the registration endpoint correctly returns the registration object (including `status`) with status code 201.

### TASK-04: Update Product Tests (`tests/product/test_service.py`)
- **Requirements**: AC-CR001.1 through AC-CR001.5.
- **Changes**:
  - Replace `test_registration_rejects_when_event_is_full` with comprehensive tests verifying:
    1. Registrations below capacity remain active (AC-CR001.1).
    2. Full event places additional registrations on waitlist (`WAITLISTED`, AC-CR001.2).
    3. Waitlist is FIFO ordered (AC-CR001.3).
    4. Canceling an active participant promotes the first waiting user to active (AC-CR001.4).
    5. Baseline event/list behavior and cancellations do not regress (AC-CR001.5).