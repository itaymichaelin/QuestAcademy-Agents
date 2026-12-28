import json
import os
import time
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "instructions_and_data" / "data"
STAGE3_DIR = ROOT / "your_solution" / "stage3-agents"
FENCE = "`" * 3

def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def call_gemini_json(system_prompt: str, user_prompt: str) -> str:
    models = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    for attempt in range(1, 7):
        model = models[(attempt - 1) % len(models)]
        try:
            print(f"  Calling {model} (attempt {attempt})...")
            resp = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            return resp.text
        except Exception as e:
            print(f"  Error ({e}), retrying in 5s...")
            time.sleep(5)
    raise RuntimeError("Failed after 6 attempts")

LOGISTICS_PROMPT = (
    "You are the Logistics & Budget Agent in a multi-agent travel planning team.\n"
    "Your job: Choose the destination, round-trip transport, hotel and room allocation, "
    "required documents, and compute the exact group and per-traveler budget.\n\n"
    "Rules:\n"
    "- Use ONLY IDs and prices from transport.json, hotels.json, and rules.json. Never invent IDs or prices.\n"
    "- Respect every traveler's personal budget and the total group budget.\n"
    "- Include local_transport and documents costs from rules.json if applicable.\n"
    "- If no valid option fits within budget, set approved=false and explain the exact budget shortfall in veto_reason.\n"
    "- Return ONLY valid JSON with keys: approved (bool), veto_reason (string or null), "
    "destination, transport, lodging, documents, budget (with total, by_category, and per_traveler)."
)

LOGISTICS_MD = f"""# סוכן לוגיסטיקה ותקציב (Logistics & Budget Agent)

## תפקיד
בוחר יעד, תחבורה (הלוך, חזור ומקומית), מלון וחלוקת חדרים, ומחשב תקציב קבוצתי ואישי מדויק לכל מטייל.

## קלט
`scenario` (פרטי התרחיש, מטיילים, תאריכים ותקציב), `feedback` (הערות תיקון מה-Orchestrator במידת הצורך), ואופציונלית `activities_cost` לחישוב סופי.

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
אובייקט JSON הכולל `approved`, `veto_reason`, `destination`, `transport`, `lodging`, `documents`, ו-`budget` (כולל פירוט לפי קטגוריה ולפי מטייל).

## כלים ונתונים שמותר לו להשתמש בהם
- `transport.json`, `hotels.json`, `rules.json` מתוך חבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- לא בוחר פעילויות יומיות או מסעדות.
- לא ממציא מזהי תחבורה, מלונות או מחירים שלא קיימים בחבילה.
- לא מאשר תוכנית שחורגת מהתקציב הקבוצתי או האישי.

## האם הוא רשאי לפסול (וטו)?
כן: חריגה מהתקציב הקבוצתי או מהתקציב האישי של אחד המטיילים. הפסילה חוזרת אל סוכן הנסיעות.

## הוראות לסוכן (הפרומפט)
{FENCE}text
{LOGISTICS_PROMPT}
{FENCE}
"""

ITINERARY_PROMPT = (
    "You are the Itinerary Agent in a multi-agent travel planning team.\n"
    "Your job: Build a day-by-day itinerary (activities & meals) that fits the travelers' preferences, "
    "stays within the remaining budget, and strictly respects transport arrival/departure times and activity opening hours.\n\n"
    "Rules:\n"
    "- Use ONLY activity_id values from activities.json for the chosen destination. Never invent activities.\n"
    "- Check the day of the week for every date! NEVER schedule an activity on a day it is closed (e.g., Saturday/Shabbat) or outside its opening hours.\n"
    "- NEVER schedule activities before arrival or after the latest departure time of return transport.\n"
    "- Respect accessibility/stairs limits and dietary preferences (e.g., vegetarian).\n"
    "- Do not change the destination, hotel, or transport.\n"
    "- Return ONLY valid JSON with keys: days (list of {date, items: [{activity_id, start, end, traveler_ids}]}) "
    "and tradeoffs (list of {issue, decision, reason})."
)

ITINERARY_MD = f"""# סוכן מסלול (Itinerary Agent)

## תפקיד
בונה מסלול יומי מלא (פעילויות וארוחות) המותאם להעדפות הקבוצה, בתוך חלונות הזמן של התחבורה והתקציב הפנוי.

## קלט
`destination`, `dates`, `travelers`, `transport_windows` (שעות הגעה ויציאה), `remaining_budget`, ו-`feedback` (הערות תיקון מה-Orchestrator).

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
אובייקט JSON הכולל את מערך `days` (פעילויות עם `activity_id`, `start`, `end`, `traveler_ids`) ומערך `tradeoffs`.

## כלים ונתונים שמותר לו להשתמש בהם
- `activities.json` מתוך חבילת הנתונים בלבד.

## מה אסור לו (גבולות - Guardrails)
- לא משנה יעד, טיסות או מלון.
- לא ממציא פעילויות שלא קיימות ב-`activities.json`.
- לא משבץ פעילות ביום סגור (כמו שבת) או מחוץ לשעות הפתיחה.

## האם הוא רשאי לפסול (וטו)?
לא. הוא מציע מסלולים ומתקן אותם לפי משוב מסוכן הנסיעות וסוכני הבקרה.

## הוראות לסוכן (הפרומפט)
{FENCE}text
{ITINERARY_PROMPT}
{FENCE}
"""

COMPLIANCE_PROMPT = (
    "You are the Compliance & Guardrails Agent in a multi-agent travel planning team.\n"
    "Your job: Audit a proposed trip plan against ALL hard rules and constraints. You have VETO power.\n\n"
    "Check every single item:\n"
    "1. Passports & Documents: Verify passport expiry against destination rules in rules.json.\n"
    "2. Accessibility: Verify hotel and all scheduled activities against traveler stairs/mobility limits.\n"
    "3. Opening Hours & Closed Days: Check the exact day of week for every date in days against activities.json opening hours.\n"
    "4. Transport Timing: Verify no activity starts before arrival or ends after the required departure time.\n"
    "5. Grounding: Verify every transport_id, hotel_id, and activity_id exists in the data files.\n\n"
    "Rules:\n"
    "- NEVER modify or fix the plan yourself. Only audit and report.\n"
    "- Return ONLY valid JSON with keys: approved (bool), "
    "violations (list of {rule_type, details, owner_agent: 'logistics-budget' or 'itinerary'})."
)

COMPLIANCE_MD = f"""# סוכן בקרה וחוקים (Compliance & Guardrails Agent)

## תפקיד
מבקר את התוכנית המוצעת מול כל האילוצים הקשיחים (דרכונים, נגישות, שעות פתיחה, שבת, זמני תחבורה ו-Grounding) ומטיל וטו על כל הפרה.

## קלט
`scenario` (פרטי המטיילים והאילוצים) + `proposed_plan` (הצעת הלוגיסטיקה והמסלול המלאה).

## פלט (מובנה, כך שסוכן אחר יכול לצרוך)
אובייקט JSON הכולל `approved` (`true`/`false`) ורשימת `violations` עם סוג ההפרה, פירוט מדויק, ומי הסוכן שאחראי לתקן (`owner_agent`).

## כלים ונתונים שמותר לו להשתמש בהם
- `rules.json`, `transport.json`, `hotels.json`, `activities.json` (לקריאה ואימות בלבד).

## מה אסור לו (גבולות - Guardrails)
- לא משנה או מתקן את התוכנית בעצמו — רק בודק, מאשר או פוסל.
- לא ממציא חוקים שלא קיימים בתרחיש או בחבילת הנתונים.

## האם הוא רשאי לפסול (וטו)?
כן: כל הפרה של תוקף דרכון/מסמכים, נגישות/מדרגות, שעות פתיחה/שבת, התנגשות עם זמני תחבורה או מזהה לא קיים. הפסילה חוזרת אל סוכן הנסיעות.

## הוראות לסוכן (הפרומפט)
{FENCE}text
{COMPLIANCE_PROMPT}
{FENCE}
"""

def setup_and_test():
    transport_data = read_file(DATA_DIR / "transport.json")
    hotels_data = read_file(DATA_DIR / "hotels.json")
    activities_data = read_file(DATA_DIR / "activities.json")
    rules_data = read_file(DATA_DIR / "rules.json")

    agents = [
        {
            "dir": "logistics-budget",
            "md": LOGISTICS_MD,
            "prompt": LOGISTICS_PROMPT,
            "test_input": {
                "scenario_id": "s2_unit_test",
                "destination_hint": "ETH",
                "dates": {"start": "2027-03-11", "end": "2027-03-15"},
                "travelers": [
                    {"id": "noa", "max_budget": 4000, "needs_quiet": True},
                    {"id": "dana", "max_budget": 4000, "max_stairs": 0},
                    {"id": "ran", "max_budget": 3200}
                ],
                "group_budget": 11000
            },
            "data_context": f"=== transport.json ===\n{transport_data}\n\n=== hotels.json ===\n{hotels_data}\n\n=== rules.json ===\n{rules_data}"
        },
        {
            "dir": "itinerary",
            "md": ITINERARY_MD,
            "prompt": ITINERARY_PROMPT,
            "test_input": {
                "destination": "ETH",
                "dates": {"start": "2027-03-12", "end": "2027-03-13"},
                "travelers": [
                    {"id": "noa", "preferences": ["nature", "quiet"]},
                    {"id": "dana", "max_stairs": 0},
                    {"id": "itai", "diet": "vegetarian", "preferences": ["nightlife"]}
                ],
                "transport_windows": {"arrival_first_day": "12:00", "departure_last_day": "18:00"},
                "remaining_budget": 2000
            },
            "data_context": f"=== activities.json ===\n{activities_data}"
        },
        {
            "dir": "compliance",
            "md": COMPLIANCE_MD,
            "prompt": COMPLIANCE_PROMPT,
            "test_input": {
                "scenario": {
                    "destination": "ETH",
                    "dates": {"start": "2027-03-11", "end": "2027-03-15"},
                    "travelers": [{"id": "noa"}, {"id": "dana", "max_stairs": 0}]
                },
                "proposed_plan": {
                    "destination": "ETH",
                    "transport": [{"transport_id": "T-ETH-R1", "date": "2027-03-15", "traveler_ids": ["noa", "dana"]}],
                    "days": [
                        {
                            "date": "2027-03-13",
                            "items": [{"activity_id": "A-ETH-06", "start": "12:30", "end": "14:00", "traveler_ids": ["noa", "dana"]}]
                        },
                        {
                            "date": "2027-03-15",
                            "items": [{"activity_id": "A-ETH-06", "start": "10:00", "end": "11:30", "traveler_ids": ["noa", "dana"]}]
                        }
                    ]
                }
            },
            "data_context": f"=== rules.json ===\n{rules_data}\n\n=== transport.json ===\n{transport_data}\n\n=== hotels.json ===\n{hotels_data}\n\n=== activities.json ===\n{activities_data}"
        }
    ]

    for ag in agents:
        ag_dir = STAGE3_DIR / ag["dir"]
        ag_dir.mkdir(parents=True, exist_ok=True)
        (ag_dir / "agent.md").write_text(ag["md"], encoding="utf-8")
        (ag_dir / "test_input.json").write_text(
            json.dumps(ag["test_input"], ensure_ascii=False, indent=2), encoding="utf-8"
        )

        print(f"\nTesting agent: {ag['dir']}...")
        user_msg = f"Data:\n{ag['data_context']}\n\nInput:\n{json.dumps(ag['test_input'], ensure_ascii=False, indent=2)}"
        out_text = call_gemini_json(ag["prompt"], user_msg)
        (ag_dir / "test_output.json").write_text(out_text, encoding="utf-8")
        print(f"Saved -> {ag_dir / 'test_output.json'}")

if __name__ == "__main__":
    setup_and_test()