"""
Pipecat pipeline for the multilingual motor insurance voice bot.

Audio flow (Twilio call):
  Twilio MediaStream WebSocket
    → TwilioFrameSerializer (μ-law ↔ PCM)
    → Silero VAD
    → Deepgram STT  (multilingual with detect_language=true)
    → LanguageSwitchProcessor  (detects language from text, updates system prompt)
    → Anthropic Claude Haiku  (insurance conversation in caller's language)
    → Deepgram TTS
    → Twilio MediaStream WebSocket (output)
"""

import asyncio
import json
import os
from datetime import datetime

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    EndFrame,
    Frame,
    OutputAudioRawFrame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.deepgram.tts import DeepgramTTSService
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

from .insurance import CallerProfile, build_system_prompt
from .language import detect_language, get_config, LANG_CONFIGS


# ─────────────────────────────────────────────────────────────────────────────
# Session transcript
# ─────────────────────────────────────────────────────────────────────────────

class SessionTranscript:
    def __init__(self):
        self.start_time = datetime.utcnow().isoformat()
        self.entries: list[dict] = []

    def add(self, role: str, text: str, lang: str = "en-IN"):
        self.entries.append({
            "ts": datetime.utcnow().isoformat(),
            "role": role,
            "lang": lang,
            "text": text,
        })

    def save(self, call_sid: str) -> str:
        ts = self.start_time[:19].replace(":", "-")
        path = f"transcripts/{call_sid}_{ts}.json"
        os.makedirs("transcripts", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "call_sid": call_sid,
                    "start_time": self.start_time,
                    "end_time": datetime.utcnow().isoformat(),
                    "transcript": self.entries,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
        logger.info(f"Transcript saved → {path}")
        return path


# ─────────────────────────────────────────────────────────────────────────────
# Language-switch processor
# ─────────────────────────────────────────────────────────────────────────────

class LanguageSwitchProcessor(FrameProcessor):
    """
    Sits between STT and the user context aggregator.
    On every TranscriptionFrame:
      1. Detect language from the text via langdetect.
      2. If language changed, update the system message in LLMContext so Claude
         responds in the correct language from the next turn onward.
      3. Log to transcript.
    """

    def __init__(
        self,
        context: LLMContext,
        profile: CallerProfile,
        transcript: SessionTranscript,
        lang_state: dict,
    ):
        super().__init__()
        self._context = context
        self._profile = profile
        self._transcript = transcript
        self._lang_state = lang_state

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            text = frame.text.strip()
            detected = detect_language(text)

            if detected != self._lang_state["current"]:
                logger.info(
                    f"Language: {self._lang_state['current']} → {detected}"
                )
                self._lang_state["current"] = detected
                self._profile.language = detected

                # Refresh system prompt with new language
                new_prompt = build_system_prompt(self._profile, detected)
                msgs = self._context.messages
                if msgs and msgs[0]["role"] == "system":
                    msgs[0]["content"] = new_prompt
                else:
                    self._context.messages.insert(
                        0, {"role": "system", "content": new_prompt}
                    )

            self._transcript.add("user", text, self._lang_state["current"])

        await self.push_frame(frame, direction)


# ─────────────────────────────────────────────────────────────────────────────
# Assistant transcript logger
# ─────────────────────────────────────────────────────────────────────────────

class AssistantLogger(FrameProcessor):
    """Logs LLM text output to the session transcript before it reaches TTS."""

    def __init__(self, transcript: SessionTranscript, lang_state: dict):
        super().__init__()
        self._transcript = transcript
        self._lang_state = lang_state

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TextFrame) and frame.text.strip():
            self._transcript.add(
                "assistant", frame.text, self._lang_state["current"]
            )
        await self.push_frame(frame, direction)


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline entry point
# ─────────────────────────────────────────────────────────────────────────────

async def run_bot(websocket, stream_sid: str, call_sid: str):
    """Build and run the Pipecat pipeline for one Twilio call."""

    lang_state = {"current": "en-IN"}
    profile = CallerProfile()
    transcript = SessionTranscript()

    # ── Transport ──────────────────────────────────────────────────────────
    serializer = TwilioFrameSerializer(
        stream_sid=stream_sid,
        call_sid=call_sid,
        account_sid=os.environ["TWILIO_ACCOUNT_SID"],
        auth_token=os.environ["TWILIO_AUTH_TOKEN"],
    )

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(),
            serializer=serializer,
        ),
    )

    # ── Deepgram STT — multilingual with auto-detection ────────────────────
    # nova-2 with language="multi" enables Deepgram's multilingual detection
    stt = DeepgramSTTService(
        api_key=os.environ["DEEPGRAM_API_KEY"],
        encoding="mulaw",
        sample_rate=8000,
        settings=DeepgramSTTService.Settings(
            model="nova-2",
            language="multi",
            punctuate=True,
            smart_format=True,
        ),
    )

    # ── LLM (Anthropic Claude Haiku — fast and cheap for voice) ───────────
    initial_prompt = build_system_prompt(profile, "en-IN")
    context = LLMContext(messages=[{"role": "system", "content": initial_prompt}])
    context_pair = LLMContextAggregatorPair(context)

    llm = AnthropicLLMService(
        api_key=os.environ["ANTHROPIC_API_KEY"],
        model="claude-haiku-4-5-20251001",
        settings=AnthropicLLMService.Settings(max_tokens=300, temperature=0.7),
    )

    # ── Language switch processor ──────────────────────────────────────────
    lang_switch = LanguageSwitchProcessor(
        context=context,
        profile=profile,
        transcript=transcript,
        lang_state=lang_state,
    )

    # ── Deepgram TTS ───────────────────────────────────────────────────────
    tts = DeepgramTTSService(
        api_key=os.environ["DEEPGRAM_API_KEY"],
        voice="aura-asteria-en",   # warm female voice
        sample_rate=8000,
    )

    # ── Assistant transcript logger ────────────────────────────────────────
    asst_logger = AssistantLogger(transcript=transcript, lang_state=lang_state)

    # ── Pipeline ───────────────────────────────────────────────────────────
    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            lang_switch,
            context_pair.user(),
            llm,
            asst_logger,
            tts,
            transport.output(),
            context_pair.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(allow_interruptions=True),
    )

    @transport.event_handler("on_client_connected")
    async def on_connected(t, client):
        cfg = get_config("en-IN")
        logger.info("Twilio client connected — sending greeting")
        await task.queue_frame(TextFrame(cfg.greeting))

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(t, client):
        logger.info("Twilio client disconnected")
        transcript.save(call_sid)
        await task.cancel()

    runner = PipelineRunner()
    await runner.run(task)
