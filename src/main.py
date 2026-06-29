"""
FastAPI server — two endpoints:

  POST /incoming-call   Called by Twilio when a call arrives.
                        Returns TwiML instructing Twilio to open a MediaStream
                        WebSocket to this server.

  WS   /ws             Twilio MediaStream WebSocket.
                        Hands off to the Pipecat pipeline in bot.py.
"""

import json
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import PlainTextResponse

load_dotenv()

from .bot import run_bot  # noqa: E402 (import after load_dotenv)

app = FastAPI(title="SecureLife Motor Insurance Voice Bot")


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}


# ── Twilio webhook — returns TwiML ────────────────────────────────────────────

@app.post("/incoming-call")
async def incoming_call(request: Request):
    """
    Twilio calls this URL when a call comes in to +18604671351.
    We respond with TwiML that opens a bidirectional MediaStream WebSocket
    back to /ws on this server.
    """
    # Twilio sends form-encoded body; host comes from the request headers
    # (or from PUBLIC_HOST env var when running behind a reverse proxy / ngrok).
    host = os.environ.get("PUBLIC_HOST") or request.headers.get("host", "localhost:8080")
    ws_url = f"wss://{host}/ws"

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Please wait while we connect you to our insurance advisor.</Say>
    <Connect>
        <Stream url="{ws_url}" />
    </Connect>
</Response>"""

    return PlainTextResponse(content=twiml, media_type="application/xml")


# ── Twilio MediaStream WebSocket ──────────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()

    stream_sid: str = ""
    call_sid: str = ""

    # The very first message Twilio sends is a "connected" event,
    # followed immediately by a "start" event that carries stream_sid and call_sid.
    # We need those before handing to Pipecat.
    while not stream_sid:
        raw = await websocket.receive_text()
        msg = json.loads(raw)
        event = msg.get("event", "")
        if event == "start":
            stream_sid = msg["start"]["streamSid"]
            call_sid = msg["start"]["callSid"]
        elif event == "connected":
            pass  # just acknowledge, wait for start
        elif event == "stop":
            await websocket.close()
            return

    await run_bot(websocket, stream_sid=stream_sid, call_sid=call_sid)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(
        "src.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 8080)),
        reload=False,
    )
