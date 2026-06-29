# SecureLife Motor Insurance Voice Bot — Project Guide

## What this project does
A multilingual AI voice bot that answers incoming Twilio phone calls, automatically detects the caller's language (English, Hindi, Marathi, Tamil, Kannada), collects their motor insurance requirements through conversation, and recommends the best-fit policy using a rule-based engine. The recommendation is delivered by Anthropic Claude in the caller's own language.

## Stack
- **Pipecat 1.4.0** — voice pipeline framework
- **Google Cloud STT V2** — speech-to-text, all 5 Indian languages, auto-detection
- **Google Cloud TTS** — text-to-speech, Wavenet voices per language, switches mid-call
- **Anthropic Claude Haiku** (`claude-haiku-4-5-20251001`) — fast LLM for voice conversation
- **Twilio MediaStream** — phone call audio over WebSocket
- **FastAPI + uvicorn** — web server for TwiML webhook and WebSocket
- **Silero VAD** — voice activity detection
- **langdetect** — text-based language detection fallback

## Project structure
```
src/
  main.py      — FastAPI server: /incoming-call webhook + /ws WebSocket
  bot.py       — Pipecat pipeline definition and run_bot() entry point
  insurance.py — CallerProfile, Policy data, recommend(), build_system_prompt()
  language.py  — LangConfig, LANG_CONFIGS, detect_language(), get_config()
transcripts/   — Per-call JSON files saved on call end (gitignored)
```

## How a call flows
1. Caller dials +18604671351
2. Twilio POSTs to `/incoming-call` → returns TwiML with MediaStream WebSocket URL
3. Twilio opens WebSocket to `/ws`
4. `main.py` waits for Twilio `start` event to get `stream_sid` and `call_sid`
5. `run_bot()` builds the Pipecat pipeline and starts it
6. Bot sends English greeting immediately via `TextFrame`
7. Caller speaks → Silero VAD detects end of speech → Google STT transcribes
8. `LanguageSwitchProcessor` detects language, switches TTS voice + system prompt if changed
9. Transcription added to `LLMContext` → Claude responds → Google TTS speaks
10. Claude collects 6 fields: name, age, vehicle_type, vehicle_year, usage, coverage_pref
11. Claude calls `save_caller_info()` function tool → `recommend()` runs → policy returned
12. Claude presents recommendation in caller's language
13. On hang-up, transcript saved to `transcripts/<call_sid>_<timestamp>.json`

## Conversation flow (fields collected in order)
name → age → vehicle_type → vehicle_year → usage → coverage_pref → recommend()

## Policy recommendation logic (src/insurance.py → recommend())
- commercial vehicle or usage → SecureMotor Commercial (₹5,500/month)
- basic coverage preference → SecureMotor Third-Party (₹650/month)
- comprehensive preference OR vehicle ≤ 3 years old → SecureMotor Premium (₹3,800/month)
- everything else → SecureMotor Standard (₹2,200/month)

## Environment variables required
| Variable | Purpose |
|---|---|
| `TWILIO_ACCOUNT_SID` | Twilio account identifier |
| `TWILIO_AUTH_TOKEN` | Twilio auth token |
| `TWILIO_PHONE_NUMBER` | Twilio phone number |
| `ANTHROPIC_API_KEY` | Claude API key |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to GCP service account JSON |
| `PORT` | Server port (default 8080) |
| `PUBLIC_HOST` | ngrok hostname without https:// |

## Running locally
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # fill in credentials
ngrok http 8080       # copy hostname to PUBLIC_HOST in .env
python -m uvicorn src.main:app --host 0.0.0.0 --port 8080
```

## Running with Docker
```bash
docker-compose up --build
```

## Testing without a phone
```python
# Make Twilio call your Indian number (requires verified number on trial accounts)
from twilio.rest import Client
client = Client("ACCOUNT_SID", "AUTH_TOKEN")
call = client.calls.create(
    to="+91XXXXXXXXXX",
    from_="+18604671351",
    url="https://<ngrok-host>/incoming-call"
)
```

## Key design decisions
- **Rule-based recommend() over pure AI** — insurance needs explainable, consistent decisions
- **Function calling for recommendation trigger** — Claude calls `save_caller_info()` only when all 6 fields are collected; our code runs the logic
- **langdetect on transcribed text** — used as the language detection layer since Google STT V2 returns the detected language per utterance
- **TTSUpdateSettingsFrame** — Pipecat 1.4.0 API for switching TTS voice mid-call without restarting the pipeline
- **Pipecat over LiveKit** — Twilio MediaStream WebSocket transport is built-in; LiveKit requires SIP trunking
