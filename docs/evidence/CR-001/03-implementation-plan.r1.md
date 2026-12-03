VERDICT: PLAN_READY
```json
{"tasks": [{"id": "TASK-01", "description": "Extend domain and repository to support waitlist state (e.g., is_waitlisted or status field on registration or separate waitlist storage) with FIFO ordering support and cancellation promotion.", "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"], "files": ["campusflow/domain.py", "campusflow/repository.py"], "tests": ["tests/product/test_service.py"]}, {"id": "TASK-02", "description": "Update service layer and error handling / API responses so that registrations at or over capacity are placed on the waitlist (instead of rejecting with CapacityReachedError), and cancellations automatically promote the first waiting user.", "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"], "files": ["campusflow/service.py", "campusflow/api.py"], "tests": ["tests/product/test_service.py"]}, {"id": "TASK-03", "description": "Add comprehensive unit and service tests verifying all acceptance criteria for event waitlists, FIFO ordering, promotion on cancellation, and regression prevention for standard events and lists.", "requirements": ["AC-CR001.1", "AC-CR001.2", "AC-CR001.3", "AC-CR001.4", "AC-CR001.5"], "files": ["tests/product/test_service.py"], "tests": ["tests/product/test_service.py"]}], "files_to_touch": ["campusflow/domain.py", "campusflow/repository.py", "campusflow/service.py", "campusflow/api.py", "tests/product/test_service.py"], "architecture_constraints": ["Business rules remain in Service layer", "API -> Service -> Repository dependency direction strictly maintained", "No external infrastructure or secrets introduced"], "security_notes": ["Least privilege and input validation maintained across API and service layers."], "open_questions": []}
```

# Implementation Plan: CR-001 (Event Waitlist)

## Overview
CR-001 introduces an event waitlist mechanism to CampusFlow:
1. When an event is below capacity, registrations are active.
2. When an event reaches capacity, additional registrations are placed onto a FIFO waitlist instead of being rejected.
3. When an active participant cancels, the first user on the waitlist for that event is automatically promoted to active status.
4. Baseline event creation, listing, and cancellation behavior must not regress.

## Architecture & Design Rules
- **Dependency Flow**: `API -> Service -> Repository`.
- **Business Logic**: Coordinated entirely within `CampusFlowService` (`campusflow/service.py`).
- **Persistence**: SQLite database handled in `SQLiteCampusFlowRepository` (`campusflow/repository.py`).
- **Domain Models**: Immutable dataclasses in `campusflow/domain.py`.

## Tasks Breakdown

### TASK-01: Domain & Repository Extensions
- **Files**: `campusflow/domain.py`, `campusflow/repository.py`
- **Requirements**: AC-CR001.1 through AC-CR001.5
- **Description**: Update `Registration` dataclass and schema/repository queries to track status or waitlist position (e.g. distinguishing active registrations from waitlisted registrations, ensuring FIFO ordering via database ordering or timestamps/IDs, and supporting efficient status updates and promotion).

### TASK-02: Service & API Adaptation
- **Files**: `campusflow/service.py`, `campusflow/api.py`
- **Requirements**: AC-CR001.1 through AC-CR001.5
- **Description**: Update `CampusFlowService.register` so that when capacity is reached, new registrations are stored as waitlisted instead of raising `CapacityReachedError`. Update `CampusFlowService.cancel` to remove the registration and automatically promote the oldest waitlisted user (FIFO order) for that event. Ensure HTTP endpoints return appropriate status representations.

### TASK-03: Automated Test Suite Coverage
- **Files**: `tests/product/test_service.py`
- **Requirements**: AC-CR001.1 through AC-CR001.5
- **Description**: Add thorough tests covering:
  - Active registrations below capacity (`AC-CR001.1`).
  - Waitlisted registration when capacity is full (`AC-CR001.2`).
  - FIFO ordering verification (`AC-CR001.3`).
  - Cancellation promoting the first waiting user (`AC-CR001.4`).
  - Baseline event and listing regression checks (`AC-CR001.5`).