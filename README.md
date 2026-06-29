# SecureLife Motor Insurance Voice Bot

A multilingual AI voice bot for motor insurance that handles incoming Twilio calls, automatically detects the caller's language, and guides them through a structured policy recommendation flow.

**Supported languages:** English (en-IN), Hindi (hi-IN), Marathi (mr-IN), Tamil (ta-IN), Kannada (kn-IN)  
**Insurance type:** Motor (two-wheeler, four-wheeler, commercial)  
**Stack:** Python · Pipecat · Deepgram STT/TTS · Anthropic Claude Haiku · Twilio · FastAPI

---

## Architecture

```
Incoming call (+18604671351)
       │
       ▼
  Twilio webhook → POST /incoming-call
       │  (returns TwiML with MediaStream WebSocket URL)
       ▼
  WebSocket /ws
       │
  TwilioFrameSerializer (μ-law ↔ PCM)
       │
  Silero VAD
       │
  Deepgram STT  (nova-2, language=multi — auto-detects en/hi/mr/ta/kn)
       │
  LanguageSwitchProcessor
  (langdetect on transcribed text → updates system prompt language)
       │
  Anthropic Claude Haiku
  (insurance conversation — responds in caller's detected language)
       │
  Deepgram TTS  (aura-asteria-en voice)
       │
  TwilioFrameSerializer → Twilio MediaStream
```

Session transcript saved to `transcripts/<call_sid>_<timestamp>.json` on call end.

---

## Prerequisites

| Service | What you need |
|---------|--------------|
| Twilio | Account SID, Auth Token, Phone Number |
| Deepgram | API key (free tier covers demo usage) |
| Anthropic | API key |
| ngrok | For exposing localhost to Twilio |

---

## Local Setup

### 1. Clone and install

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

### 3. Expose port 8080 with ngrok

```bash
ngrok http 8080
# e.g. https://abc123.ngrok.io  →  set PUBLIC_HOST=abc123.ngrok.io in .env
```

### 4. Configure Twilio webhook

In [Twilio Console](https://console.twilio.com) → Phone Numbers → your number:
- **Voice webhook URL:** `https://abc123.ngrok.io/incoming-call`
- **HTTP method:** POST

### 5. Start the server

```bash
python -m uvicorn src.main:app --host 0.0.0.0 --port 8080
```

Call your Twilio number — the bot answers in English and switches language automatically when you speak Hindi, Marathi, Tamil, or Kannada.

---

## Docker

```bash
docker-compose up --build
```

Transcripts are persisted to `./transcripts/` on the host.

---

## Conversation Flow

The bot collects information in this order, then recommends a policy:

1. **Name** — caller's full name
2. **Age**
3. **Vehicle type** — two-wheeler, car, or commercial vehicle
4. **Vehicle year** — manufacturing / purchase year
5. **Usage** — personal, daily commute, or commercial
6. **Coverage preference** — basic, standard, or comprehensive

---

## Policy Options

| Policy | Type | Monthly Premium |
|--------|------|----------------|
| SecureMotor Third-Party | Third-party only (legally required) | ₹650 |
| SecureMotor Standard | Comprehensive — cashless repairs, roadside assist | ₹2,200 |
| SecureMotor Premium | Comprehensive + zero depreciation, engine protect | ₹3,800 |
| SecureMotor Commercial | Commercial use, multiple drivers | ₹5,500 |

Recommendation logic:
- Commercial vehicle / usage → SecureMotor Commercial
- Basic preference → Third-Party
- New vehicle (≤ 3 years) or comprehensive preference → Premium
- All other cases → Standard

---

## Session Output

Each call produces a JSON file in `transcripts/`:

```json
{
  "call_sid": "CA...",
  "start_time": "2026-06-29T10:00:00",
  "end_time":   "2026-06-29T10:05:30",
  "transcript": [
    {"ts": "...", "role": "assistant", "lang": "en-IN", "text": "Hello! Welcome to SecureLife..."},
    {"ts": "...", "role": "user",      "lang": "hi-IN", "text": "नमस्ते, मेरा नाम रोहन है"},
    {"ts": "...", "role": "assistant", "lang": "hi-IN", "text": "नमस्ते रोहन जी..."}
  ]
}
```

---

## Environment Variables

| Variable | Description |
|----------|-------------|
| `TWILIO_ACCOUNT_SID` | Twilio Account SID |
| `TWILIO_AUTH_TOKEN` | Twilio Auth Token |
| `TWILIO_PHONE_NUMBER` | Your Twilio phone number |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `DEEPGRAM_API_KEY` | Deepgram API key |
| `PORT` | Server port (default: 8080) |
| `PUBLIC_HOST` | ngrok hostname (no `https://`) for Twilio MediaStream WebSocket |
