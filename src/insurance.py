"""Motor insurance conversation flow and recommendation engine."""

import datetime
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CallerProfile:
    name: Optional[str] = None
    age: Optional[int] = None
    vehicle_type: Optional[str] = None   # two-wheeler | four-wheeler | commercial
    vehicle_year: Optional[int] = None
    usage: Optional[str] = None           # personal | commercial | daily-commute
    coverage_pref: Optional[str] = None  # basic | standard | comprehensive
    language: str = "en-IN"


@dataclass
class Policy:
    name: str
    plan_type: str
    monthly_premium: int
    annual_premium: int
    key_features: list[str]
    ideal_for: str


POLICIES: list[Policy] = [
    Policy(
        name="SecureMotor Third-Party",
        plan_type="third-party",
        monthly_premium=650,
        annual_premium=7200,
        key_features=[
            "Mandatory statutory coverage",
            "Third-party injury and property damage",
            "Personal accident cover for owner-driver",
        ],
        ideal_for="Budget-conscious owners needing legally required minimum coverage",
    ),
    Policy(
        name="SecureMotor Standard",
        plan_type="comprehensive",
        monthly_premium=2200,
        annual_premium=24000,
        key_features=[
            "All third-party benefits",
            "Own vehicle damage cover",
            "Theft and fire protection",
            "Natural calamity cover",
            "Cashless repairs at 5,000+ garages",
            "24/7 roadside assistance",
        ],
        ideal_for="Regular commuters wanting full protection at reasonable cost",
    ),
    Policy(
        name="SecureMotor Premium",
        plan_type="comprehensive-plus",
        monthly_premium=3800,
        annual_premium=42000,
        key_features=[
            "All Standard plan benefits",
            "Zero depreciation cover",
            "Engine and gearbox protection",
            "Return to invoice on total loss",
            "No claim bonus protection",
            "Free pickup and drop at garage",
            "Emergency hotel expenses",
        ],
        ideal_for="New vehicle owners who want maximum protection with zero out-of-pocket",
    ),
    Policy(
        name="SecureMotor Commercial",
        plan_type="commercial",
        monthly_premium=5500,
        annual_premium=62000,
        key_features=[
            "Commercial use approval",
            "Multiple driver coverage",
            "Goods in transit (basic)",
            "Driver personal accident cover",
            "Own damage and third-party",
            "Business continuity support",
        ],
        ideal_for="Commercial vehicle operators and fleet owners",
    ),
]


def recommend(profile: CallerProfile) -> Policy:
    """Pick the best-fit policy based on the caller's profile."""
    if profile.usage == "commercial" or profile.vehicle_type == "commercial":
        return POLICIES[3]

    year = profile.vehicle_year or datetime.date.today().year
    age_of_vehicle = datetime.date.today().year - year

    if profile.coverage_pref == "basic":
        return POLICIES[0]

    if profile.coverage_pref == "comprehensive" or age_of_vehicle <= 3:
        return POLICIES[2]

    return POLICIES[1]


# --------------------------------------------------------------------------- #
# System prompt builder                                                         #
# --------------------------------------------------------------------------- #

_LANG_INSTRUCTION = {
    "en-IN": "You MUST reply ONLY in English.",
    "hi-IN": "आपको केवल हिंदी में जवाब देना है। (You MUST reply ONLY in Hindi.)",
    "mr-IN": "तुम्ही फक्त मराठीत उत्तर द्यायला हवे. (You MUST reply ONLY in Marathi.)",
    "ta-IN": "நீங்கள் தமிழிலும் மட்டுமே பதில் அளிக்க வேண்டும். (You MUST reply ONLY in Tamil.)",
    "kn-IN": "ನೀವು ಕನ್ನಡದಲ್ಲಿ ಮಾತ್ರ ಉತ್ತರಿಸಬೇಕು. (You MUST reply ONLY in Kannada.)",
}


def build_system_prompt(profile: CallerProfile, lang: str = "en-IN") -> str:
    collected: list[str] = []
    if profile.name:
        collected.append(f"• Name: {profile.name}")
    if profile.age:
        collected.append(f"• Age: {profile.age}")
    if profile.vehicle_type:
        collected.append(f"• Vehicle type: {profile.vehicle_type}")
    if profile.vehicle_year:
        collected.append(f"• Vehicle year: {profile.vehicle_year}")
    if profile.usage:
        collected.append(f"• Usage: {profile.usage}")
    if profile.coverage_pref:
        collected.append(f"• Coverage preference: {profile.coverage_pref}")

    collected_str = "\n".join(collected) if collected else "None yet."

    next_ask = _next_question(profile)

    return f"""You are Priya, a warm and professional motor insurance advisor at SecureLife Insurance.
This is a phone call, so keep every reply to 2–3 short sentences maximum.
Never use bullet points, asterisks, or markdown. Speak naturally.
Do not read punctuation aloud. Avoid emojis.

LANGUAGE RULE: {_LANG_INSTRUCTION.get(lang, _LANG_INSTRUCTION['en-IN'])}
If the caller switches language mid-call, you immediately switch to match them.

COLLECTED INFORMATION:
{collected_str}

YOUR NEXT TASK:
{next_ask}

AVAILABLE POLICIES (for your reference when recommending):
1. SecureMotor Third-Party – ₹650/month. Legally required minimum.
2. SecureMotor Standard – ₹2,200/month. Comprehensive, cashless repairs, roadside assist.
3. SecureMotor Premium – ₹3,800/month. Comprehensive + zero depreciation, engine protect, RTI.
4. SecureMotor Commercial – ₹5,500/month. For commercial use / multiple drivers.

When you have enough information to recommend, present ONE policy and explain why it suits the caller in simple terms. Then ask if they have any questions.
"""


def _next_question(p: CallerProfile) -> str:
    if not p.name:
        return "Greet the caller and ask for their name."
    if not p.age:
        return f"You have {p.name}'s name. Ask for their age."
    if not p.vehicle_type:
        return "Ask what type of vehicle they have — two-wheeler, car, or commercial vehicle."
    if not p.vehicle_year:
        return "Ask the year the vehicle was purchased or manufactured."
    if not p.usage:
        return "Ask how they primarily use the vehicle — personal use, daily commute to work, or commercial purposes."
    if not p.coverage_pref:
        return "Ask whether they want basic legal coverage only, standard comprehensive coverage, or premium coverage with zero depreciation."
    return (
        "You now have all the information. Recommend the single best-fit policy and explain "
        "why it's right for them. Mention the monthly premium. Invite questions."
    )
