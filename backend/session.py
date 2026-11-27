"""State for one voice call, and the actions the agent can take during it.

The dashboard reads this state while the call is running. Like booking.py, this
has no Pipecat dependency, so it can be tested without a microphone or API keys.
"""

SLIP_FIELDS = ("patient_name", "doctor_name", "specialty", "date", "time", "reason", "id")


class CallSession:
    def __init__(self, session_id, service):
        self.id = session_id
        self.service = service
        self.status = "connecting"  # connecting | live | ended | error
        self.error = None
        self.stage = "collecting"  # collecting | review | confirmed
        self.slip = {}
        self.transcript = []

    def snapshot(self):
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "stage": self.stage,
            "slip": self.slip,
            "transcript": self.transcript,
        }

    def add_line(self, role, text):
        text = (text or "").strip()
        if text:
            self.transcript.append({"role": role, "text": text})

    def fail(self, message):
        self.status = "error"
        self.error = message

    def end(self):
        if self.status != "error":
            self.status = "ended"

    # ----- agent actions -----

    def find_doctors(self, specialty=""):
        return self.service.list_doctors(specialty)

    def check_slots(self, doctor_id, date):
        result = self.service.available_slots(doctor_id, date)
        if result["ok"]:
            doctor = next(
                d for d in self.service.list_doctors()["doctors"] if d["id"] == doctor_id
            )
            # A new lookup means the patient is choosing again, so start a fresh slip.
            keep = {} if self.stage == "confirmed" else self.slip
            self.slip = {
                **{k: v for k, v in keep.items() if k in ("patient_name", "reason")},
                "doctor_id": doctor_id,
                "doctor_name": doctor["name"],
                "specialty": doctor["specialty"],
                "date": result["date"],
            }
            self.stage = "collecting"
        return result

    def review(self, details, user_turn):
        result = self.service.review(details, user_turn)
        if result["ok"]:
            self.slip = result["appointment"]
            self.stage = "review"
        return result

    def confirm(self, draft_id, user_turn):
        result = self.service.confirm(draft_id, user_turn)
        if result["ok"]:
            self.slip = result["appointment"]
            self.stage = "confirmed"
        elif result["error"] == "slot_unavailable":
            self.slip.pop("time", None)
            self.stage = "collecting"
        return result
