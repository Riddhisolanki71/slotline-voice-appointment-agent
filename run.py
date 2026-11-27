"""Start Slotline: python run.py, then open http://localhost:7860"""

import uvicorn

from backend.server import create_app, voice_problem

if __name__ == "__main__":
    if problem := voice_problem():
        print(f"\nVoice is not ready: {problem}\n")
    print("Open http://localhost:7860\n")
    # Local only: the API shows patient names and has no login.
    uvicorn.run(create_app(), host="127.0.0.1", port=7860)
