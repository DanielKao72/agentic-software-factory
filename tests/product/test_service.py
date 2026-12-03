import pytest

from campusflow.errors import (
    EventNotFoundError,
    InvalidEventError,
    RegistrationNotFoundError,
)
from campusflow.repository import SQLiteCampusFlowRepository
from campusflow.service import CampusFlowService


@pytest.fixture
def service():
    return CampusFlowService(SQLiteCampusFlowRepository())


def test_create_and_list_event(service):
    event = service.create_event("AI Meetup", 2, "prof-1")
    assert event.id == 1
    assert service.list_events() == [event]


def test_event_capacity_must_be_positive(service):
    with pytest.raises(InvalidEventError):
        service.create_event("Invalid", 0, "prof-1")


def test_register_when_space_is_available(service):
    event = service.create_event("Bachata Tech", 2, "owner-1")
    registration = service.register(event.id, "student-1")
    assert registration.user_id == "student-1"
    assert registration.status == "ACTIVE"


def test_registration_rejects_unknown_event(service):
    with pytest.raises(EventNotFoundError):
        service.register(999, "student-1")


def test_registration_rejects_when_event_is_full(service):
    event = service.create_event("Small Event", 1, "owner-1")
    reg1 = service.register(event.id, "student-1")
    assert reg1.status == "ACTIVE"

    # Full capacity -> WAITLISTED (AC-CR001.2)
    reg2 = service.register(event.id, "student-2")
    assert reg2.status == "WAITLISTED"

    reg3 = service.register(event.id, "student-3")
    assert reg3.status == "WAITLISTED"

    # FIFO waitlist order (AC-CR001.3): student-2 is first waiting.
    # Cancel active participant (student-1) -> promotes first
    # waiting user (student-2) to ACTIVE (AC-CR001.4)
    service.cancel(event.id, "student-1")

    # Verify student-2 is now ACTIVE
    assert service.repository.get_registration(event.id, "student-2").status == "ACTIVE"
    # student-3 remains WAITLISTED
    assert service.repository.get_registration(event.id, "student-3").status == "WAITLISTED"
    # student-1 is removed
    assert not service.repository.has_registration(event.id, "student-1")


def test_cancel_waitlisted_user_removes_without_promoting(service):
    event = service.create_event("Workshop", 1, "owner-1")
    service.register(event.id, "student-1")  # ACTIVE
    service.register(event.id, "student-2")  # WAITLISTED
    service.register(event.id, "student-3")  # WAITLISTED

    # Cancel waitlisted student-2
    service.cancel(event.id, "student-2")
    assert not service.repository.has_registration(event.id, "student-2")

    # student-1 remains ACTIVE, student-3 remains WAITLISTED (no promotion)
    assert service.repository.get_registration(event.id, "student-1").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "student-3").status == "WAITLISTED"


def test_cancel_existing_registration(service):
    event = service.create_event("Workshop", 2, "owner-1")
    service.register(event.id, "student-1")
    service.cancel(event.id, "student-1")
    assert not service.repository.has_registration(event.id, "student-1")


def test_cancel_missing_registration_is_clear(service):
    event = service.create_event("Workshop", 2, "owner-1")
    with pytest.raises(RegistrationNotFoundError):
        service.cancel(event.id, "student-1")


# CR-005 Priority Access Tests


def test_no_priority_list_conserves_arrival_order(service):
    event = service.create_event("Event A", 1, "owner-1")
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "user-2")  # WAITLISTED (arrived 1st)
    service.register(event.id, "user-3")  # WAITLISTED (arrived 2nd)

    service.cancel(event.id, "user-1")
    # user-2 arrived first among waitlisted, so user-2 gets promoted
    assert service.repository.get_registration(event.id, "user-2").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "user-3").status == "WAITLISTED"


def test_priority_user_promoted_before_arrival_order(service):
    event = service.create_event("Event B", 1, "owner-1", priority_user_ids=["vip-1"])
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "regular-2")  # WAITLISTED (arrived earlier)
    service.register(event.id, "vip-1")  # WAITLISTED (arrived later, but is priority)

    service.cancel(event.id, "user-1")
    # vip-1 has priority, so vip-1 gets promoted ahead of regular-2
    assert service.repository.get_registration(event.id, "vip-1").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "regular-2").status == "WAITLISTED"


def test_arrival_order_within_each_group(service):
    event = service.create_event(
        "Event C", 1, "owner-1", priority_user_ids=["vip-2", "vip-1"]
    )
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "vip-2")  # WAITLISTED (priority, arrived 1st)
    service.register(event.id, "vip-1")  # WAITLISTED (priority, arrived 2nd)
    service.register(event.id, "reg-1")  # WAITLISTED (regular)

    service.cancel(event.id, "user-1")
    # vip-2 and vip-1 are both priority; among them vip-2 arrived first (FIFO)
    assert service.repository.get_registration(event.id, "vip-2").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "vip-1").status == "WAITLISTED"
    assert service.repository.get_registration(event.id, "reg-1").status == "WAITLISTED"


def test_active_users_never_lose_place(service):
    event = service.create_event("Event D", 2, "owner-1", priority_user_ids=["vip-1"])
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "user-2")  # ACTIVE
    service.register(event.id, "vip-1")  # WAITLISTED

    # active users are not displaced when vip-1 registers
    assert service.repository.get_registration(event.id, "user-1").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "user-2").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "vip-1").status == "WAITLISTED"


def test_event_priority_isolation(service):
    event1 = service.create_event("Event 1", 1, "owner-1", priority_user_ids=["user-x"])
    event2 = service.create_event("Event 2", 1, "owner-1")  # no priority list

    reg1 = service.register(event1.id, "user-x")
    reg2 = service.register(event2.id, "user-x")
    assert reg1.status == "ACTIVE"
    assert reg2.status == "ACTIVE"


def test_cancel_waitlisted_user_does_not_promote(service):
    event = service.create_event("Event E", 1, "owner-1", priority_user_ids=["vip-1"])
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "vip-1")  # WAITLISTED
    service.register(event.id, "reg-1")  # WAITLISTED

    # Cancel waitlisted vip-1
    service.cancel(event.id, "vip-1")
    # user-1 remains ACTIVE, reg-1 remains WAITLISTED (no promotion since active didn't cancel)
    assert service.repository.get_registration(event.id, "user-1").status == "ACTIVE"
    assert service.repository.get_registration(event.id, "reg-1").status == "WAITLISTED"


def test_reregistration_after_cancellation_enters_at_end_of_group(service):
    event = service.create_event("Event F", 1, "owner-1")
    service.register(event.id, "user-1")  # ACTIVE
    service.register(event.id, "user-2")  # WAITLISTED
    service.register(event.id, "user-3")  # WAITLISTED

    # user-2 cancels
    service.cancel(event.id, "user-2")
    assert not service.repository.has_registration(event.id, "user-2")

    # user-2 re-registers -> goes to the end of the waitlist (after user-3)
    service.register(event.id, "user-2")
    regs = service.repository.list_registrations(event.id)
    assert regs[1].user_id == "user-3"
    assert regs[2].user_id == "user-2"
