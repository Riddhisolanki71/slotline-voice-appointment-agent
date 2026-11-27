"""Web server: serves the dashboard, a small JSON API and the WebRTC handshake."""

import asyncio
import contextlib
import logging

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .booking import SLOT_TIMES, BookingService
from .config import ROOT, missing_keys
from .session import CallSession

log = logging.getLogger("slotline")

# Pipecat is imported here so the dashboard still opens, and says what is wrong,
# when the voice packages are not installed.
try:
    from pipecat.transports.smallwebrtc.request_handler import (
        SmallWebRTCRequest,
        SmallWebRTCRequestHandler,
    )

    from .bot import run_bot

    VOICE_IMPORT_ERROR = None
except Exception as exc:  # missing or incompatible package
    VOICE_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


def voice_problem():
    if VOICE_IMPORT_ERROR:
        return "Voice packages are not installed. Run: pip install -r requirements.txt"
    if missing := missing_keys():
        return f"Add {' and '.join(missing)} to .env, then restart."
    return None


def create_app(db_path=None):
    if db_path is None:
        (ROOT / "data").mkdir(exist_ok=True)
        db_path = ROOT / "data" / "clinic.db"
    service = BookingService(db_path)
    sessions = {}
    tasks = {}
    handler = None if VOICE_IMPORT_ERROR else SmallWebRTCRequestHandler()

    async def health(request):
        problem = voice_problem()
        return JSONResponse({"voice_ready": problem is None, "problem": problem})

    async def clinic(request):
        return JSONResponse(
            {"doctors": service.list_doctors()["doctors"], "slot_times": SLOT_TIMES}
        )

    async def slots(request):
        day = request.query_params.get("date", "")
        by_doctor = {}
        for doctor in service.list_doctors()["doctors"]:
            result = service.available_slots(doctor["id"], day)
            if not result["ok"]:
                return JSONResponse(result, status_code=400)
            by_doctor[doctor["id"]] = result["slots"]
        return JSONResponse({"ok": True, "date": day, "open": by_doctor})

    async def appointments(request):
        return JSONResponse({"appointments": service.list_appointments()})

    async def session_state(request):
        session = sessions.get(request.path_params["session_id"])
        if not session:
            return JSONResponse({"error": "unknown_session"}, status_code=404)
        return JSONResponse(session.snapshot())

    async def end_session(request):
        session_id = request.path_params["session_id"]
        if task := tasks.get(session_id):
            task.cancel()
        if session := sessions.get(session_id):
            session.end()
        return JSONResponse({"ok": True})

    async def run_call(connection, session):
        try:
            await run_bot(connection, session)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.exception("Call failed")
            session.fail(str(exc) if isinstance(exc, RuntimeError) else
                         "The voice agent stopped unexpectedly. See the server log.")
        finally:
            session.end()
            tasks.pop(session.id, None)
            with contextlib.suppress(Exception):
                await connection.disconnect()

    async def offer(request):
        if problem := voice_problem():
            return JSONResponse({"error": problem}, status_code=503)
        try:
            body = await request.json()
            webrtc_request = SmallWebRTCRequest(sdp=body["sdp"], type=body["type"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "Invalid connection request."}, status_code=400)

        async def on_connection(connection):
            log.info(f"WEBRTC CONNECTION ID: {connection.pc_id!r}")

            session = sessions[connection.pc_id] = CallSession(connection.pc_id, service)
            tasks[session.id] = asyncio.create_task(run_call(connection, session))

        answer = await handler.handle_web_request(
           request=webrtc_request,
           webrtc_connection_callback=on_connection
        )

        log.info(f"WEBRTC ANSWER ID: {answer.get('pc_id')!r}")

        return JSONResponse(answer)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        yield
        for task in list(tasks.values()):
            task.cancel()
        if handler:
            await handler.close()

    app = Starlette(
        routes=[
            Route("/api/health", health),
            Route("/api/clinic", clinic),
            Route("/api/slots", slots),
            Route("/api/appointments", appointments),
            Route("/api/offer", offer, methods=["POST"]),
            Route("/api/sessions/{session_id}", session_state),
            Route("/api/sessions/{session_id}/end", end_session, methods=["POST"]),
            Mount("/", StaticFiles(directory=ROOT / "frontend", html=True)),
        ],
        lifespan=lifespan,
    )
    app.state.sessions = sessions
    app.state.service = service
    return app
