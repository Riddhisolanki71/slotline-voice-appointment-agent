from datetime import datetime

from backend.booking import BookingService
from backend.prompt import build_system_prompt
from backend.session import CallSession

NOW = datetime(2026, 11, 27, 11, 15)
DETAILS = {
    "patient_name": "Asha Rao",
    "doctor_id": "dr-khan",
    "date": "2026-11-28",
    "time": "16:30",
    "reason": "Skin rash",
}


def make_session():
    return CallSession("s1", BookingService(clock=lambda: NOW))


def test_slip_moves_from_collecting_to_confirmed():
    session = make_session()
    session.check_slots("dr-khan", "2026-11-28")
    assert session.slip["doctor_name"] == "Dr. Sara Khan"
    assert session.stage == "collecting"

    draft = session.review(DETAILS, user_turn=3)
    assert session.stage == "review"

    session.confirm(draft["draft_id"], user_turn=4)
    assert session.stage == "confirmed"
    assert session.slip["id"].startswith("APT-")


def test_early_confirmation_leaves_slip_in_review():
    session = make_session()
    draft = session.review(DETAILS, user_turn=3)
    session.confirm(draft["draft_id"], user_turn=3)
    assert session.stage == "review"
    assert "id" not in session.slip


def test_second_lookup_after_booking_starts_a_fresh_slip():
    session = make_session()
    draft = session.review(DETAILS, user_turn=1)
    session.confirm(draft["draft_id"], user_turn=2)
    session.check_slots("dr-iyer", "2026-11-30")
    assert session.stage == "collecting"
    assert "patient_name" not in session.slip and "id" not in session.slip


def test_transcript_ignores_empty_lines_and_error_is_kept():
    session = make_session()
    session.add_line("agent", "")
    session.add_line("agent", None)
    session.add_line("patient", " Hello ")
    assert session.snapshot()["transcript"] == [{"role": "patient", "text": "Hello"}]
    session.fail("boom")
    session.end()
    assert session.status == "error"


def test_prompt_has_correct_dates_and_doctors():
    prompt = build_system_prompt(NOW)
    assert "Saturday 28 November 2026 = 2026-11-28" in prompt
    assert "dr-menon" in prompt
