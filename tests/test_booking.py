from datetime import datetime

import pytest

from backend.booking import BookingService

NOW = datetime(2026, 11, 27, 11, 15)  # a Friday

DETAILS = {
    "patient_name": "Asha Rao",
    "doctor_id": "dr-sharma",
    "date": "2026-11-28",
    "time": "10:30",
    "reason": "Fever",
}


@pytest.fixture
def service():
    return BookingService(clock=lambda: NOW)


def test_review_then_confirm_books_the_slot(service):
    draft = service.review(DETAILS, user_turn=4)
    assert draft["ok"]
    assert service.list_appointments() == []  # reviewing alone books nothing

    result = service.confirm(draft["draft_id"], user_turn=5)
    assert result["ok"]
    assert result["appointment"]["id"].startswith("APT-")
    assert len(service.list_appointments()) == 1
    assert "10:30" not in service.available_slots("dr-sharma", "2026-11-28")["slots"]


def test_cannot_confirm_before_patient_replies(service):
    draft = service.review(DETAILS, user_turn=4)
    result = service.confirm(draft["draft_id"], user_turn=4)
    assert result["error"] == "awaiting_patient"
    assert service.list_appointments() == []


def test_missing_details_are_listed(service):
    result = service.review({"patient_name": "Asha"}, user_turn=1)
    assert result["missing"] == ["doctor_id", "date", "time", "reason"]


@pytest.mark.parametrize(
    "change, error",
    [
        ({"date": "2026-11-26"}, "past_date"),
        ({"date": "2026-11-29"}, "closed"),
        ({"date": "2027-03-01"}, "too_far"),
        ({"date": "tomorrow"}, "invalid_date"),
        ({"time": "14:00"}, "slot_unavailable"),
        ({"date": "2026-11-27", "time": "10:30"}, "slot_unavailable"),  # already past
        ({"doctor_id": "dr-nobody"}, "unknown_doctor"),
        ({"patient_name": "123"}, "invalid_name"),
    ],
)
def test_invalid_requests_are_rejected(service, change, error):
    assert service.review({**DETAILS, **change}, user_turn=1)["error"] == error


def test_changed_details_replace_the_old_draft(service):
    old = service.review(DETAILS, user_turn=4)
    service.review({**DETAILS, "time": "11:00"}, user_turn=5)
    assert service.confirm(old["draft_id"], user_turn=6)["error"] == "unknown_draft"


def test_no_double_booking(service):
    first = service.review(DETAILS, user_turn=1)
    service.confirm(first["draft_id"], user_turn=2)
    assert service.review(DETAILS, user_turn=3)["error"] == "slot_unavailable"


def test_slot_taken_between_review_and_confirm(tmp_path):
    path = tmp_path / "clinic.db"
    a = BookingService(path, clock=lambda: NOW)
    b = BookingService(path, clock=lambda: NOW)
    draft_a = a.review(DETAILS, user_turn=1)
    draft_b = b.review(DETAILS, user_turn=1)
    assert a.confirm(draft_a["draft_id"], user_turn=2)["ok"]
    assert b.confirm(draft_b["draft_id"], user_turn=2)["error"] == "slot_unavailable"


def test_specialty_search(service):
    assert service.list_doctors("cardio")["doctors"][0]["id"] == "dr-iyer"
    assert service.list_doctors("dentist")["error"] == "no_match"
