"""Appointment booking rules and storage.

Plain Python and SQLite, with no voice or web dependencies, so it can be tested
on its own. Every method returns a dict with an "ok" flag so the result can be
passed straight back to the language model as a tool response.
"""

import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta

DOCTORS = [
    {"id": "dr-sharma", "name": "Dr. Ananya Sharma", "specialty": "General Physician"},
    {"id": "dr-iyer", "name": "Dr. Karthik Iyer", "specialty": "Cardiologist"},
    {"id": "dr-khan", "name": "Dr. Sara Khan", "specialty": "Dermatologist"},
    {"id": "dr-menon", "name": "Dr. Rahul Menon", "specialty": "Pediatrician"},
]

# Half-hour slots, 10:00-12:30 and 16:00-18:30. The clinic is closed on Sundays.
SLOT_TIMES = [f"{h:02d}:{m:02d}" for h in (10, 11, 12, 16, 17, 18) for m in (0, 30)]
MAX_DAYS_AHEAD = 30
REQUIRED_FIELDS = ("patient_name", "doctor_id", "date", "time", "reason")


def _error(code, message, **extra):
    return {"ok": False, "error": code, "message": message, **extra}


class BookingService:
    def __init__(self, db_path=":memory:", clock=datetime.now):
        self._clock = clock
        self._drafts = {}
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS appointments (
                id TEXT PRIMARY KEY,
                patient_name TEXT NOT NULL,
                doctor_id TEXT NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot
                ON appointments (doctor_id, date, time);
            """
        )

    # ----- lookups -----

    def list_doctors(self, specialty=None):
        wanted = (specialty or "").strip().lower()
        matches = [d for d in DOCTORS if wanted in d["specialty"].lower()]
        if not matches:
            return _error("no_match", "No doctor has that specialty.", doctors=DOCTORS)
        return {"ok": True, "doctors": matches}

    def available_slots(self, doctor_id, date_str):
        if not self._doctor(doctor_id):
            return _error("unknown_doctor", "Unknown doctor.", doctors=DOCTORS)
        day, problem = self._parse_date(date_str)
        if problem:
            return problem
        taken = {
            row["time"]
            for row in self._db.execute(
                "SELECT time FROM appointments WHERE doctor_id = ? AND date = ?",
                (doctor_id, day.isoformat()),
            )
        }
        now = self._clock()
        slots = [
            t
            for t in SLOT_TIMES
            if t not in taken
            and (day > now.date() or t > now.strftime("%H:%M"))
        ]
        return {"ok": True, "doctor_id": doctor_id, "date": day.isoformat(), "slots": slots}

    def list_appointments(self):
        rows = self._db.execute("SELECT * FROM appointments ORDER BY date, time")
        return [self._describe(dict(row)) for row in rows]

    # ----- two-step booking: review, then confirm -----

    def review(self, details, user_turn):
        """Validate the details and hold them as a draft for the patient to approve.

        `user_turn` counts how many times the patient has spoken so far.
        """
        clean = {k: str(details.get(k) or "").strip() for k in REQUIRED_FIELDS}
        missing = [k for k, v in clean.items() if not v]
        if missing:
            return _error("missing_details", "Ask the patient for these.", missing=missing)
        if not re.search(r"[^\W\d_]", clean["patient_name"]):
            return _error("invalid_name", "Ask for the patient's name again.")

        available = self.available_slots(clean["doctor_id"], clean["date"])
        if not available["ok"]:
            return available
        clean["date"] = available["date"]
        if clean["time"] not in available["slots"]:
            return _error(
                "slot_unavailable",
                "That time is not open. Offer one of the available slots.",
                slots=available["slots"],
            )

        draft_id = uuid.uuid4().hex[:8]
        # Only the newest draft can be confirmed, so stale details never get booked.
        self._drafts = {draft_id: {**clean, "user_turn": user_turn}}
        return {"ok": True, "draft_id": draft_id, "appointment": self._describe(clean)}

    def confirm(self, draft_id, user_turn):
        draft = self._drafts.get(draft_id)
        if not draft:
            return _error("unknown_draft", "Review the details again before confirming.")
        if user_turn <= draft["user_turn"]:
            return _error(
                "awaiting_patient",
                "Read the details back and wait for the patient to say yes.",
            )

        record = {k: draft[k] for k in REQUIRED_FIELDS}
        record["id"] = "APT-" + uuid.uuid4().hex[:6].upper()
        record["created_at"] = self._clock().isoformat(timespec="seconds")
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO appointments VALUES (:id, :patient_name, :doctor_id,"
                    " :date, :time, :reason, :created_at)",
                    record,
                )
        except sqlite3.IntegrityError:
            del self._drafts[draft_id]
            return _error("slot_unavailable", "That slot was just taken. Pick another.")
        del self._drafts[draft_id]
        return {"ok": True, "appointment": self._describe(record)}

    # ----- helpers -----

    def _doctor(self, doctor_id):
        return next((d for d in DOCTORS if d["id"] == doctor_id), None)

    def _parse_date(self, value):
        try:
            day = date.fromisoformat(value)
        except (TypeError, ValueError):
            return None, _error("invalid_date", "Use the date format YYYY-MM-DD.")
        today = self._clock().date()
        if day < today:
            return None, _error("past_date", "That date has passed.")
        if day > today + timedelta(days=MAX_DAYS_AHEAD):
            return None, _error("too_far", f"Bookings open {MAX_DAYS_AHEAD} days ahead.")
        if day.weekday() == 6:
            return None, _error("closed", "The clinic is closed on Sundays.")
        return day, None

    def _describe(self, record):
        doctor = self._doctor(record["doctor_id"])
        return {**record, "doctor_name": doctor["name"], "specialty": doctor["specialty"]}
