"""Language configuration and detection for the multilingual voice bot."""

from dataclasses import dataclass

import langdetect

langdetect.DetectorFactory.seed = 42  # deterministic


@dataclass
class LangConfig:
    code: str           # BCP-47
    tts_voice: str      # Google Cloud TTS voice name
    tts_lang: str       # Google TTS language code
    greeting: str       # Opening line spoken on call connect


LANG_CONFIGS: dict[str, LangConfig] = {
    "en-IN": LangConfig(
        code="en-IN",
        tts_voice="en-IN-Wavenet-D",
        tts_lang="en-IN",
        greeting=(
            "Hello! Welcome to SecureLife Motor Insurance. "
            "I'm Priya, your insurance advisor. "
            "How can I help you today?"
        ),
    ),
    "hi-IN": LangConfig(
        code="hi-IN",
        tts_voice="hi-IN-Wavenet-D",
        tts_lang="hi-IN",
        greeting=(
            "नमस्ते! सिक्योरलाइफ मोटर इंश्योरेंस में आपका स्वागत है। "
            "मैं प्रिया हूँ, आपकी बीमा सलाहकार। "
            "मैं आपकी कैसे मदद कर सकती हूँ?"
        ),
    ),
    "mr-IN": LangConfig(
        code="mr-IN",
        tts_voice="mr-IN-Wavenet-A",
        tts_lang="mr-IN",
        greeting=(
            "नमस्कार! सिक्युअरलाइफ मोटर इन्शुरन्समध्ये आपले स्वागत आहे। "
            "मी प्रिया आहे, तुमची विमा सल्लागार। "
            "मी तुम्हाला कशी मदत करू शकते?"
        ),
    ),
    "ta-IN": LangConfig(
        code="ta-IN",
        tts_voice="ta-IN-Wavenet-C",
        tts_lang="ta-IN",
        greeting=(
            "வணக்கம்! செக்யூர்லைஃப் மோட்டார் காப்பீட்டிற்கு வருக. "
            "நான் பிரியா, உங்கள் காப்பீட்டு ஆலோசகர். "
            "நான் எவ்வாறு உதவலாம்?"
        ),
    ),
    "kn-IN": LangConfig(
        code="kn-IN",
        tts_voice="kn-IN-Wavenet-A",
        tts_lang="kn-IN",
        greeting=(
            "ನಮಸ್ಕಾರ! ಸೆಕ್ಯೂರ್‌ಲೈಫ್ ಮೋಟಾರ್ ಇನ್ಶುರನ್ಸ್‌ಗೆ ಸ್ವಾಗತ. "
            "ನಾನು ಪ್ರಿಯಾ, ನಿಮ್ಮ ವಿಮಾ ಸಲಹೆಗಾರ. "
            "ನಾನು ಹೇಗೆ ಸಹಾಯ ಮಾಡಬಹುದು?"
        ),
    ),
}

# langdetect codes → our BCP-47 codes
_DETECT_MAP: dict[str, str] = {
    "en": "en-IN",
    "hi": "hi-IN",
    "mr": "mr-IN",
    "ta": "ta-IN",
    "kn": "kn-IN",
}


def detect_language(text: str) -> str:
    """Return BCP-47 code for the dominant language in text, defaulting to en-IN."""
    if not text or len(text.strip()) < 3:
        return "en-IN"
    try:
        detected = langdetect.detect(text)
        return _DETECT_MAP.get(detected, "en-IN")
    except Exception:
        return "en-IN"


def get_config(lang_code: str) -> LangConfig:
    return LANG_CONFIGS.get(lang_code, LANG_CONFIGS["en-IN"])
