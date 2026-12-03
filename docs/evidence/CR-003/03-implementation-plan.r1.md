VERDICT: PLAN_READY
```json
{
  "tasks": [
    {
      "id": "TASK-01",
      "description": "Define DuplicateRegistrationError in campusflow/errors.py and map it in campusflow/api.py HTTP adapter",
      "requirements": ["AC-CR003.2"],
      "files": ["campusflow/errors.py", "campusflow/api.py"],
      "tests": ["tests/product/test_service.py"]
    },
    {
      "id": "TASK-02",
      "description": "Implement duplicate registration check in CampusFlowService.register (and repository if needed or using existing has_registration) to reject duplicate registrations with DuplicateRegistrationError",
      "requirements": ["AC-CR003.1", "AC-CR003.2", "AC-CR003.3"],
      "files": ["campusflow/service.py"],
      "tests": ["tests/product/test_service.py"]
    },
    {
      "id": "TASK-03",
      "description": "Add comprehensive unit and regression tests covering AC-CR003.1, AC-CR003.2, AC-CR003.3, and AC-CR003.4 in tests/product/test_service.py",
      "requirements": ["AC-CR003.1", "AC-CR003.2", "AC-CR003.3", "AC-CR003.4"],
      "files": ["tests/product/test_service.py"],
      "tests": ["tests/product/test_service.py"]
    }
  ],
  "files_to_touch": [
    "campusflow/errors.py",
    "campusflow/service.py",
    "campusflow/api.py",
    "tests/product/test_service.py"
  ],
  "architecture_constraints": [
    "NFR-01: Business rules live in Service. Dependency direction: API -> Service -> Repository.",
    "Product code never imports factory code."
  ],
  "security_notes": [
    "NFR-03: Secrets stay out of source control. Agent roles follow least privilege."
  ],
  "open_questions": []
}
```

# Implementation Plan: CR-003 (Duplicate Registration Bug)

## Overview
CR-003 addresses the known starter gap where duplicate registrations for the same user and event are permitted. This plan defines `DuplicateRegistrationError`, updates the service layer to verify whether a user is already registered before attempting registration, maps the error in the FastAPI adapter (`campusflow/api.py`), and adds robust test coverage for all acceptance criteria (`AC-CR003.1` through `AC-CR003.4`).

## Tasks Breakdown

### TASK-01: Error definition & API mapping
- **Files**: `campusflow/errors.py`, `campusflow/api.py`
- **Requirements**: AC-CR003.2
- **Description**: Subclass `CampusFlowError` to create `DuplicateRegistrationError` in `campusflow/errors.py`. In `campusflow/api.py`, catch `DuplicateRegistrationError` and raise an appropriate HTTP exception (400 Bad Request).

### TASK-02: Service logic validation
- **Files**: `campusflow/service.py`
- **Requirements**: AC-CR003.1, AC-CR003.2, AC-CR003.3
- **Description**: In `CampusFlowService.register`, check if `self.repository.has_registration(event_id, user_id)` is true. If so, raise `DuplicateRegistrationError`. Ensure first registration succeeds and different users can register without interference.

### TASK-03: Unit & regression tests
- **Files**: `tests/product/test_service.py`
- **Requirements**: AC-CR003.1, AC-CR003.2, AC-CR003.3, AC-CR003.4
- **Description**: Add unit tests verifying:
  1. First registration succeeds (`AC-CR003.1`).
  2. Duplicate registration raises `DuplicateRegistrationError` (`AC-CR003.2`).
  3. Different users can still register successfully (`AC-CR003.3`).
  4. Regression tests ensure the defect is fixed and prevent regression (`AC-CR003.4`).