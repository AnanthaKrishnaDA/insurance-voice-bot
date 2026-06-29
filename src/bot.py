"""
Pipecat pipeline for the multilingual motor insurance voice bot.

Audio flow (Twilio call):
  Twilio MediaStream WebSocket
    → TwilioFrameSerializer (μ-law ↔ PCM)
    → Silero VAD
    → Google Cloud STT V2  (en-IN primary + hi-IN, mr-IN, ta-IN, kn-IN alternatives)
    → LanguageSwitchProcessor  (detects language, updates TTS voice + system prompt)
    → Anthropic Claude Haiku  (insurance conversation in caller's language)
    → Google Cloud TTS  (language-matched Indian voice)
    → Twilio MediaStream WebSocket (output)
"""

import json
import os
from datetime import datetime

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    Frame,
    TextFrame,
    TranscriptionFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.google.stt import GoogleSTTService
from pipecat.services.google.tts import GoogleTTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

from .insurance import CallerProfile, build_system_prompt, recommend
from .language import detect_language, get_config

# Map BCP-47 codes → Language enum values for Google STT
_LANG_ENUMS = [
    Language.EN_IN,
    Language.HI_IN,
    Language.MR_IN,
    Language.TA_IN,
    Language.KN_IN,
]


# ─────────────────────────────────────────────────────────────────────────────
# Session transcript
# ─────────────────────────────────────────────────────────────────────────────

class SessionTranscript:
    def __init__(self):
        self.start_time = datetime.utcnow().isoformat()
        self.entries: list[dict] = []
        self.recommendation: dict | None = None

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
                    "recommendation": self.recommendation,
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
      1. Detect language from transcribed text via langdetect.
      2. If language changed:
           - Push TTSUpdateSettingsFrame to switch the Google TTS voice.
           - Update the LLMContext system message so Claude responds in the new language.
      3. Log to session transcript.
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
                logger.info(f"Language: {self._lang_state['current']} → {detected}")
                self._lang_state["current"] = detected
                self._profile.language = detected

                # Switch TTS voice to match the new language
                cfg = get_config(detected)
                await self.push_frame(
                    TTSUpdateSettingsFrame(
                        settings=GoogleTTSService.Settings(voice=cfg.tts_voice)
                    ),
                    direction,
                )

                # Refresh system prompt so Claude responds in the detected language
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
            self._transcript.add("assistant", frame.text, self._lang_state["current"])
        await self.push_frame(frame, direction)


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline entry point
# ─────────────────────────────────────────────────────────────────────────────

async def run_bot(websocket, stream_sid: str, call_sid: str):
    """Build and run the Pipecat pipeline for one Twilio call."""

    lang_state = {"current": "en-IN"}
    profile = CallerProfile()
    transcript = SessionTranscript()

    creds_path = os.environ["GOOGLE_APPLICATION_CREDENTIALS"]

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

    # ── Google Cloud STT — all 5 Indian languages, auto-detect ────────────
    stt = GoogleSTTService(
        credentials_path=creds_path,
        sample_rate=8000,
        settings=GoogleSTTService.Settings(
            languages=_LANG_ENUMS,
            model="latest_long",
            enable_automatic_punctuation=True,
        ),
    )

    # ── Function tool: save_caller_info ───────────────────────────────────
    # Claude calls this once it has collected all 6 fields.
    # We run recommend() here and return the result so Claude can present it.
    async def handle_save_caller_info(
        function_name, tool_call_id, args, llm_obj, context_obj, result_callback
    ):
        profile.name = args.get("name", profile.name)
        profile.age = args.get("age", profile.age)
        profile.vehicle_type = args.get("vehicle_type", profile.vehicle_type)
        profile.vehicle_year = args.get("vehicle_year", profile.vehicle_year)
        profile.usage = args.get("usage", profile.usage)
        profile.coverage_pref = args.get("coverage_pref", profile.coverage_pref)

        policy = recommend(profile)
        transcript.recommendation = {
            "policy": policy.name,
            "monthly_premium": policy.monthly_premium,
            "features": policy.key_features,
        }
        logger.info(f"Recommendation: {policy.name}")

        result = (
            f"Recommended policy: {policy.name}. "
            f"Monthly premium: ₹{policy.monthly_premium}. "
            f"Key benefits: {', '.join(policy.key_features[:3])}. "
            f"Ideal for: {policy.ideal_for}. "
            f"Now present this recommendation naturally to the caller and invite questions."
        )
        await result_callback(result)

    save_caller_info_tool = FunctionSchema(
        name="save_caller_info",
        description=(
            "Call this once you have collected all 6 fields: name, age, vehicle_type, "
            "vehicle_year, usage, and coverage_pref. This will return the recommended policy."
        ),
        properties={
            "name":          {"type": "string",  "description": "Caller's full name"},
            "age":           {"type": "integer", "description": "Caller's age"},
            "vehicle_type":  {"type": "string",  "description": "two-wheeler, four-wheeler, or commercial"},
            "vehicle_year":  {"type": "integer", "description": "Year of vehicle manufacture or purchase"},
            "usage":         {"type": "string",  "description": "personal, daily-commute, or commercial"},
            "coverage_pref": {"type": "string",  "description": "basic, standard, or comprehensive"},
        },
        required=["name", "age", "vehicle_type", "vehicle_year", "usage", "coverage_pref"],
        handler=handle_save_caller_info,
    )

    # ── LLM — Anthropic Claude Haiku (fast, cheap, great for voice) ───────
    initial_prompt = build_system_prompt(profile, "en-IN")
    context = LLMContext(
        messages=[{"role": "system", "content": initial_prompt}],
        tools=ToolsSchema(standard_tools=[save_caller_info_tool]),
    )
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

    # ── Google Cloud TTS — starts with English, switches voice per language
    initial_cfg = get_config("en-IN")
    tts = GoogleTTSService(
        credentials_path=creds_path,
        voice_id=initial_cfg.tts_voice,
        sample_rate=8000,
        settings=GoogleTTSService.Settings(speaking_rate=1.05),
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
        logger.info("Twilio client connected — sending greeting")
        await task.queue_frame(TextFrame(get_config("en-IN").greeting))

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(t, client):
        logger.info("Twilio client disconnected")
        transcript.save(call_sid)
        await task.cancel()

    runner = PipelineRunner()
    await runner.run(task)
