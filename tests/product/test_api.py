from fastapi.testclient import TestClient

from campusflow.api import app, service

client = TestClient(app)


def test_api_duplicate_registration_409(monkeypatch):
    event = service.create_event("Popular API Event", 2, "owner-1")
    response1 = client.post(
        f"/events/{event.id}/registrations", json={"user_id": "student-1"}
    )
    assert response1.status_code == 201

    response2 = client.post(
        f"/events/{event.id}/registrations", json={"user_id": "student-1"}
    )
    assert response2.status_code == 409


def test_api_create_event_with_and_without_priority_list(monkeypatch):
    # Without priority list
    res1 = client.post(
        "/events",
        json={"title": "Normal Event", "capacity": 10, "owner_id": "owner-1"},
    )
    assert res1.status_code == 201
    data1 = res1.json()
    assert data1["title"] == "Normal Event"
    assert "priority_user_ids" not in data1

    # With priority list
    res2 = client.post(
        "/events",
        json={
            "title": "VIP Event",
            "capacity": 5,
            "owner_id": "owner-1",
            "priority_user_ids": ["vip-1", "vip-2", "vip-1"],
        },
    )
    assert res2.status_code == 201
    data2 = res2.json()
    assert data2["title"] == "VIP Event"
    assert "priority_user_ids" not in data2


def test_api_list_events_does_not_expose_priority_list(monkeypatch):
    client.post(
        "/events",
        json={
            "title": "Secret VIP Event",
            "capacity": 5,
            "owner_id": "owner-1",
            "priority_user_ids": ["vip-1"],
        },
    )
    res = client.get("/events")
    assert res.status_code == 200
    events = res.json()
    assert len(events) > 0
    for event in events:
        assert "priority_user_ids" not in event
