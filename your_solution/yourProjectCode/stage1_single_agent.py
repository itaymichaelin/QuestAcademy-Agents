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
SCENARIOS_DIR = ROOT / "instructions_and_data" / "scenarios"
FORMAT_DIR = ROOT / "instructions_and_data" / "output-format"
STAGE1_DIR = ROOT / "your_solution" / "stage1-single-agent"
STAGE1_DIR.mkdir(parents=True, exist_ok=True)

SYSTEM_PROMPT = """You are a helpful travel planning assistant.
Your task is to plan a complete group trip based on the provided travel world data and the specific trip scenario.

Instructions:
1. Read the scenario carefully, including all travelers, their preferences, constraints, dates, and the shared budget.
2. Use ONLY items from the provided travel world data (transport, hotels, activities, and rules) to build a complete trip plan.
3. Make sure the plan includes flights/transport, hotel, a full day-by-day itinerary, and a complete budget breakdown.
4. Ensure all travelers' needs and constraints are respected and the trip stays within budget.
5. Return ONLY a valid JSON object matching the required trip_plan schema (no markdown fences, no extra text)."""

def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def load_travel_world() -> str:
    files = ["transport.json", "hotels.json", "activities.json", "rules.json"]
    parts = [f"=== {f} ===\n{read_file(DATA_DIR / f)}" for f in files]
    return "\n\n".join(parts)

def run_scenario(scenario_name: str, travel_world: str, schema: str, example: str):
    out_path = STAGE1_DIR / f"output_{scenario_name}.json"
    if out_path.exists():
        print(f"Skipping {scenario_name} (already exists)")
        return

    scenario_text = read_file(SCENARIOS_DIR / f"{scenario_name}.json")
    user_prompt = f"""Here is the travel world data:
{travel_world}

Here is the trip scenario ({scenario_name}):
{scenario_text}

Here is the required JSON schema:
{schema}

Here is an example of a valid trip_plan:
{example}

Generate the complete trip_plan JSON now."""

    for attempt in range(1, 6):
        try:
            print(f"Running single agent on {scenario_name} (attempt {attempt})...")
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            out_path.write_text(response.text, encoding="utf-8")
            print(f"Saved -> {out_path}")
            return
        except Exception as e:
            print(f"Error ({e}), retrying in 5 seconds...")
            time.sleep(5)

def main():
    prompt_md = f"# Stage 1: Single Agent Prompt\n\n## System Prompt\n```text\n{SYSTEM_PROMPT}\n```\n"
    (STAGE1_DIR / "prompt.md").write_text(prompt_md, encoding="utf-8")

    travel_world = load_travel_world()
    schema = read_file(FORMAT_DIR / "trip_plan.schema.json")
    example = read_file(FORMAT_DIR / "example_trip_plan.json")

    for scenario in ["s2", "s3"]:
        run_scenario(scenario, travel_world, schema, example)

if __name__ == "__main__":
    main()