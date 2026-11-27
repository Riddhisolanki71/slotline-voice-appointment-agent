"""Checks packages and API keys before you start a call: python check_setup.py"""

import importlib
import json
import sys
import urllib.error
import urllib.request

from backend.config import missing_keys, setting

failed = False


def report(ok, label, detail=""):
    global failed
    failed = failed or not ok
    print(f"[{'OK' if ok else 'FAIL'}] {label}" + (f": {detail}" if detail else ""))


def get_json(url, headers):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
        return json.load(r)


report(sys.version_info >= (3, 11), "Python 3.11 or newer", sys.version.split()[0])

try:
    importlib.import_module("backend.bot")
    report(True, "Pipecat voice pipeline imports")
except Exception as exc:
    report(False, "Pipecat voice pipeline imports", f"{type(exc).__name__}: {exc}")

for key in missing_keys():
    report(False, f"{key} is set in .env")

if key := setting("ELEVENLABS_API_KEY"):
    try:
        voices = get_json("https://api.elevenlabs.io/v1/voices", {"xi-api-key": key})["voices"]
        chosen = setting("ELEVENLABS_VOICE_ID") or next(
            v["voice_id"] for v in voices if v.get("category") == "premade"
        )
        report(True, "ElevenLabs key can list voices")
        # A real two-letter request proves text-to-speech works on this plan.
        request = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{chosen}",
            data=json.dumps({"text": "Hi", "model_id": "eleven_flash_v2_5"}).encode(),
            headers={"xi-api-key": key, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as r:
            report(bool(r.read()), "ElevenLabs text-to-speech")
    except urllib.error.HTTPError as exc:
        report(False, "ElevenLabs", f"HTTP {exc.code} {exc.read().decode()[:200]}")
    except Exception as exc:
        report(False, "ElevenLabs", str(exc))

if key := setting("GOOGLE_API_KEY"):
    model = setting("GEMINI_MODEL", "gemini-3.5-flash-lite")
    try:
        request = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps({"contents": [{"parts": [{"text": "Say OK"}]}]}).encode(),
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as r:
            report(r.status == 200, f"Gemini model {model}")
    except urllib.error.HTTPError as exc:
        report(False, f"Gemini model {model}", f"HTTP {exc.code} {exc.read().decode()[:200]}")
    except Exception as exc:
        report(False, f"Gemini model {model}", str(exc))

print("\nSpeech-to-text is only tested by making a real call.")
sys.exit(1 if failed else 0)
