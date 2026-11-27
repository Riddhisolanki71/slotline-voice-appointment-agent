"""The Pipecat voice pipeline.

Browser mic -> WebRTC -> ElevenLabs speech-to-text -> Gemini (with booking
tools) -> ElevenLabs text-to-speech -> WebRTC -> browser speaker.
"""

from datetime import datetime

import aiohttp
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.google.llm import GoogleLLMService
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.workers.runner import WorkerRunner

from .config import setting
from .prompt import build_system_prompt

DEFAULT_MODEL = "gemini-3.5-flash-lite"


async def pick_voice(api_key):
    """Use ELEVENLABS_VOICE_ID if set, otherwise the first premade voice.

    Premade voices work through the API on the free plan; library voices do not.
    """
    if voice := setting("ELEVENLABS_VOICE_ID"):
        return voice
    async with aiohttp.ClientSession() as http:
        async with http.get(
            "https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": api_key}
        ) as response:
            if response.status != 200:
                raise RuntimeError(
                    "Could not list ElevenLabs voices. Check the key's permissions "
                    "or set ELEVENLABS_VOICE_ID."
                )
            voices = (await response.json())["voices"]
    premade = [v for v in voices if v.get("category") == "premade"]
    if not premade:
        raise RuntimeError("No premade voice found. Set ELEVENLABS_VOICE_ID.")
    return premade[0]["voice_id"]


def patient_turns(context):
    """How many times the patient has spoken, taken from the conversation history."""
    return sum(
        1 for m in context.get_messages() if isinstance(m, dict) and m.get("role") == "user"
    )


def booking_tools(session):
    """Functions the model may call. Pipecat builds each schema from the docstring."""

    async def find_doctors(params: FunctionCallParams, specialty: str):
        """List the clinic's doctors.

        Args:
            specialty: Specialty to filter by, such as Cardiologist. Empty for all doctors.
        """
        await params.result_callback(session.find_doctors(specialty))

    async def check_slots(params: FunctionCallParams, doctor_id: str, date: str):
        """Get the open appointment times for a doctor on one date.

        Args:
            doctor_id: The doctor's id, such as dr-sharma.
            date: The date as YYYY-MM-DD.
        """
        await params.result_callback(session.check_slots(doctor_id, date))

    async def review_appointment(
        params: FunctionCallParams,
        patient_name: str,
        doctor_id: str,
        date: str,
        time: str,
        reason: str,
    ):
        """Validate the details and prepare a draft to read back. Does not book.

        Args:
            patient_name: The patient's name as they said it.
            doctor_id: The doctor's id, such as dr-sharma.
            date: The date as YYYY-MM-DD.
            time: The start time as 24 hour HH:MM.
            reason: A short reason for the visit.
        """
        details = {
            "patient_name": patient_name,
            "doctor_id": doctor_id,
            "date": date,
            "time": time,
            "reason": reason,
        }
        await params.result_callback(session.review(details, patient_turns(params.context)))

    async def confirm_appointment(params: FunctionCallParams, draft_id: str):
        """Book a reviewed draft, only after the patient has said yes.

        Args:
            draft_id: The draft_id returned by review_appointment.
        """
        await params.result_callback(session.confirm(draft_id, patient_turns(params.context)))

    return [find_doctors, check_slots, review_appointment, confirm_appointment]


async def run_bot(connection, session):
    """Run one call from connect to hang-up."""
    api_key = setting("ELEVENLABS_API_KEY")
    # Look this up before the transport exists, so no connection event is missed.
    voice = await pick_voice(api_key)

    transport = SmallWebRTCTransport(
        webrtc_connection=connection,
        params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
    )
    stt = ElevenLabsRealtimeSTTService(
        api_key=api_key,
        settings=ElevenLabsRealtimeSTTService.Settings(language=Language.EN),
    )
    llm = GoogleLLMService(
        api_key=setting("GOOGLE_API_KEY"),
        settings=GoogleLLMService.Settings(
            model=setting("GEMINI_MODEL", DEFAULT_MODEL),
            system_instruction=build_system_prompt(datetime.now()),
        ),
    )
    tts = ElevenLabsTTSService(
        api_key=api_key,
        settings=ElevenLabsTTSService.Settings(voice=voice),
    )

    context = LLMContext(tools=booking_tools(session))
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer()),
    )

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            assistant_aggregator,
        ]
    )
    worker = PipelineWorker(pipeline, params=PipelineParams(), idle_timeout_secs=180)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)

    @user_aggregator.event_handler("on_user_turn_stopped")
    async def on_user_turn(aggregator, strategy, message):
        session.add_line("patient", message.content)

    @assistant_aggregator.event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn(aggregator, message):
        session.add_line("agent", message.content)

    @worker.event_handler("on_pipeline_error")
    async def on_error(worker, frame):
        logger.error(f"Pipeline error: {frame.error}")
        session.error = "A voice service reported an error. See the server log."

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        session.status = "live"
        context.add_message(
            {
                "role": "developer",
                "content": "Greet the caller as Mira in one short sentence and ask how you can help.",
            }
        )
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        await runner.cancel()

    await runner.run()
