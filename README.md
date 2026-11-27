# Slotline

A voice agent that books doctor appointments, with a live front-desk dashboard.
Built with **Pipecat** and **ElevenLabs**.

## Features

- Talk to the agent in the browser; it asks for whatever is missing
- Books only after reading the details back and hearing a reply
- Checks real availability: no past, Sunday or double-booked slots
- Live transcript, appointment slip, availability board and booking list
- Clear messages for blocked microphone, missing keys and dropped calls

## Architecture

```
Browser (mic, speaker, dashboard)
   │  WebRTC audio                      ▲  JSON polling
   ▼                                    │
Pipecat pipeline                     Starlette API
   transport in                         │
   → ElevenLabs speech-to-text          │
   → context aggregator (Silero VAD)    │
   → Gemini ── tool calls ──▶ CallSession ──▶ BookingService ──▶ SQLite
   → ElevenLabs text-to-speech
   → transport out
```

| Layer | Technology |
|---|---|
| Voice orchestration | Pipecat 1.16 |
| Speech-to-text | ElevenLabs realtime |
| Language model | Google Gemini (`gemini-3.5-flash-lite` by default) |
| Text-to-speech | ElevenLabs |
| Audio transport | SmallWebRTC (peer to peer, no extra account) |
| Server | Starlette, Uvicorn |
| Storage | SQLite |
| Frontend | HTML, CSS, JavaScript (no build step) |

## Voice pipeline

1. The browser sends microphone audio over WebRTC.
2. Silero voice activity detection and Pipecat's turn handling decide when the caller is speaking.
3. ElevenLabs turns the speech into text.
4. Gemini receives the conversation and may call `find_doctors`, `check_slots`,
   `review_appointment` or `confirm_appointment`.
5. Python code validates every action. The model cannot book on its own say-so:
   confirmation is rejected unless the caller has spoken after the review.
6. ElevenLabs speaks the reply, which streams back over WebRTC.
7. The dashboard polls the call state to show the transcript and appointment.

## Setup

Requires Python 3.11 to 3.14, a microphone, and Chrome or Edge.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
notepad .env
.venv\Scripts\python check_setup.py
.venv\Scripts\python run.py
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env    # then add your keys
.venv/bin/python check_setup.py
.venv/bin/python run.py
```

Open <http://localhost:7860> and press **Start call**.

## Environment variables

| Name | Required | Purpose |
|---|---|---|
| `ELEVENLABS_API_KEY` | Yes | Speech-to-text, text-to-speech, voice list |
| `GOOGLE_API_KEY` | Yes | Gemini |
| `ELEVENLABS_VOICE_ID` | No | Defaults to the first premade voice |
| `GEMINI_MODEL` | No | Defaults to `gemini-3.5-flash-lite` |

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests cover booking rules, call state and the HTTP API. They do not call
Pipecat, ElevenLabs or Gemini; test those with a real call.

## Project layout

```
backend/
  bot.py       Pipecat pipeline and tool functions
  booking.py   Booking rules and SQLite storage
  session.py   State of one call
  prompt.py    Agent instructions
  server.py    API and WebRTC handshake
  config.py    Environment settings
frontend/      Dashboard
tests/
```

## Limitations

- Doctors and hours are sample data in `booking.py`.
- No login. The server listens on localhost only because it shows patient names.
- No rescheduling or cancelling. Delete `data/clinic.db` to reset.
- The confirmation check proves the caller replied, not that the reply was "yes";
  the model interprets that.
- Call state is kept in memory and is lost on restart.
- English only. No TURN server, so it is not ready for public deployment.
- Free API tiers have rate and usage limits.
- This is a demo. It does not give medical advice and is not for real patient data.
