import pytest

from campusflow.errors import DuplicateRegistrationError
from campusflow.repository import SQLiteCampusFlowRepository
from campusflow.service import CampusFlowService


def test_duplicate_registration_is_rejected():
    service = CampusFlowService(SQLiteCampusFlowRepository())
    event = service.create_event("Popular Event", 3, "owner-1")
    service.register(event.id, "student-1")
    with pytest.raises(DuplicateRegistrationError):
        service.register(event.id, "student-1")
    assert len(service.repository.list_registrations(event.id)) == 1


def test_duplicate_registration_waitlisted_is_rejected():
    service = CampusFlowService(SQLiteCampusFlowRepository())
    event = service.create_event("Popular Event", 1, "owner-1")
    service.register(event.id, "student-1")  # ACTIVE
    service.register(event.id, "student-2")  # WAITLISTED
    with pytest.raises(DuplicateRegistrationError):
        service.register(event.id, "student-2")
    # Verify registrations and waitlist order are unchanged
    regs = service.repository.list_registrations(event.id)
    assert len(regs) == 2
    assert regs[0].user_id == "student-1" and regs[0].status == "ACTIVE"
    assert regs[1].user_id == "student-2" and regs[1].status == "WAITLISTED"


def test_reregistration_after_cancellation_succeeds():
    service = CampusFlowService(SQLiteCampusFlowRepository())
    event = service.create_event("Popular Event", 1, "owner-1")
    service.register(event.id, "student-1")
    service.cancel(event.id, "student-1")
    reg = service.register(event.id, "student-1")
    assert reg.status == "ACTIVE"
    assert service.repository.has_registration(event.id, "student-1")
