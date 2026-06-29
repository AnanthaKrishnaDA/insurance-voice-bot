# SecureLife Motor Insurance Voice Bot

A multilingual AI voice bot for motor insurance that handles incoming Twilio calls, automatically detects the caller's language, and guides them through a policy recommendation flow.

**Supported languages:** English (en-IN), Hindi (hi-IN), Marathi (mr-IN), Tamil (ta-IN), Kannada (kn-IN)  
**Insurance type:** Motor (two-wheeler, four-wheeler, commercial)  
**Stack:** Python · Pipecat · Google Cloud STT/TTS · Anthropic Claude · Twilio · FastAPI

---

## Architecture

```
Incoming call (+18604671351)
       │
       ▼
  Twilio webhook → POST /incoming-call
       │  (returns TwiML with MediaStream URL)
       ▼
  WebSocket /ws  ←──────────────────────────────┐
       │                                         │
  TwilioFrameSerializer (μ-law ↔ PCM)           │
       │                                         │
  Silero VAD                                     │
       │                                         │
  Google Cloud STT V2                            │
  (auto-detects en/hi/mr/ta/kn)                 │
       │                                         │
  LanguageSwitchProcessor                        │
  (updates voice + system prompt)                │
       │                                         │
  Anthropic Claude Haiku                         │
  (insurance conversation flow)                  │
       │                                         │
  MultilingualGoogleTTS                          │
  (language-matched voice)                       │
       │                                         │
  TwilioFrameSerializer ─────────────────────────┘
```

Session transcript + recommendation saved to `transcripts/` as JSON.

---

## Prerequisites

| Service | What you need |
|---------|--------------|
| Twilio | Account SID, Auth Token, Phone Number (+18604671351) |
| Google Cloud | Project ID, Service Account JSON with Speech + TTS APIs enabled |
| Anthropic | API key |
| ngrok (local) | For exposing localhost to Twilio |

---

## Local Setup

### 1. Clone and install dependencies

```bash
git clone <repo-url>
cd insurance-voicebot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your real credentials
```

### 3. Google Cloud setup

1. Create a GCP project (or use existing)
2. Enable **Cloud Speech-to-Text API** and **Cloud Text-to-Speech API**
3. Create a Service Account → download the JSON key
4. Set `GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json` in `.env`
5. Set `GOOGLE_CLOUD_PROJECT=your-project-id` in `.env`

### 4. Expose local server with ngrok

```bash
ngrok http 8080
# Copy the https URL, e.g. https://abc123.ngrok.io
# Set PUBLIC_HOST=abc123.ngrok.io in .env
```

### 5. Configure Twilio webhook

In the [Twilio Console](https://console.twilio.com) → Phone Numbers → +18604671351:
- **Voice webhook URL:** `https://abc123.ngrok.io/incoming-call`
- **HTTP method:** POST

### 6. Start the server

```bash
python -m uvicorn src.main:app --host 0.0.0.0 --port 8080
```

Call **+18604671351** — the bot answers and adapts to your language automatically.

---

## Docker

```bash
docker-compose up --build
```

Transcripts are persisted to `./transcripts/` on the host via volume mount.

---

## Session Output

Each call produces a JSON file in `transcripts/`:

```json
{
  "call_sid": "CA...",
  "start_time": "2026-06-29T10:00:00",
  "end_time":   "2026-06-29T10:05:30",
  "transcript": [
    {"ts": "...", "role": "assistant", "lang": "en-IN", "text": "Hello! Welcome to..."},
    {"ts": "...", "role": "user",      "lang": "hi-IN", "text": "नमस्ते, मेरा नाम रोहन है"},
    ...
  ],
  "recommendation": null
}
```

---

## Policy Options

| Policy | Type | Monthly |
|--------|------|---------|
| SecureMotor Third-Party | Third-party only | ₹650 |
| SecureMotor Standard | Comprehensive | ₹2,200 |
| SecureMotor Premium | Comprehensive + zero-dep | ₹3,800 |
| SecureMotor Commercial | Commercial use | ₹5,500 |

The bot collects: name → age → vehicle type → vehicle year → usage → coverage preference, then recommends the best-fit policy.

---

## Environment Variables

| Variable | Description |
|----------|-------------|
| `TWILIO_ACCOUNT_SID` | Twilio Account SID |
| `TWILIO_AUTH_TOKEN` | Twilio Auth Token |
| `TWILIO_PHONE_NUMBER` | Your Twilio phone number |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to GCP service account JSON |
| `GOOGLE_CLOUD_PROJECT` | GCP project ID |
| `PORT` | Server port (default: 8080) |
| `PUBLIC_HOST` | Public hostname for Twilio MediaStream WebSocket |
