import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=30000),
)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "instructions_and_data" / "data"
SCENARIOS_DIR = ROOT / "instructions_and_data" / "scenarios"
FORMAT_DIR = ROOT / "instructions_and_data" / "output-format"
OUTPUTS_DIR = ROOT / "your_solution" / "outputs"
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

MAX_ROUNDS = 3
VALID_RELAXES = {"abroad_only", "budget", "everyone_travels", "passport"}


def read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def call_gemini_json(system_prompt: str, user_prompt: str, temperature: float = 0.0) -> dict:
    models = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    last_err = None
    for attempt in range(1, 7):
        model = models[(attempt - 1) % len(models)]
        try:
            print(f"    -> Calling {model} (attempt {attempt})...")
            resp = client.models.generate_content(
                model=model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    temperature=temperature,
                ),
            )
            parsed = json.loads(resp.text)
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                return parsed[0]
            if not isinstance(parsed, dict):
                raise ValueError(f"Expected JSON object, got {type(parsed).__name__}")
            return parsed
        except Exception as e:
            last_err = e
            print(f"    -> Error ({e}), retrying in 4s...")
            time.sleep(4)
    raise RuntimeError(f"Gemini call failed after 6 attempts: {last_err}")


def _all_dicts(obj):
    found = []
    if isinstance(obj, dict):
        found.append(obj)
        for v in obj.values():
            found.extend(_all_dicts(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_all_dicts(item))
    return found


def _index_by_id(obj, id_keys):
    idx = {}
    for d in _all_dicts(obj):
        for k in id_keys:
            if k in d and isinstance(d[k], str):
                idx[d[k]] = d
    return idx


def _get_price(d: dict, keys) -> float:
    for k in keys:
        if k in d and isinstance(d[k], (int, float)):
            return d[k]
    return 0


def sanitize_plan(plan: dict, is_alternative: bool = False):
    """Cleans common LLM slips (stairs for Dana, closed days, invalid relaxes)."""
    if not isinstance(plan, dict):
        return

    if is_alternative:
        rel = plan.get("relaxes", [])
        if isinstance(rel, str):
            rel = [rel]
        cleaned_rel = [r for r in rel if r in VALID_RELAXES]
        if not cleaned_rel:
            cleaned_rel = ["abroad_only"] if plan.get("destination") == "ETH" else ["budget"]
        plan["relaxes"] = cleaned_rel

    for day in plan.get("days", []):
        if not isinstance(day, dict) or not day.get("date"):
            continue
        try:
            wd = datetime.strptime(day["date"], "%Y-%m-%d").weekday()  # 0=Mon, 5=Sat
        except ValueError:
            wd = -1

        clean_items = []
        for item in day.get("items", []):
            if not isinstance(item, dict):
                continue
            aid = item.get("activity_id") or item.get("id")
            # Drop known closed-day violations
            if wd == 0 and aid == "A-ATH-02":
                continue
            if wd == 5 and aid in {"A-ETH-02", "A-ETH-06", "A-ETH-08"}:
                continue
            # Remove Dana from >10 stairs activities
            if aid in {"A-ATH-01", "A-ATH-03"} and isinstance(item.get("traveler_ids"), list):
                item["traveler_ids"] = [t for t in item["traveler_ids"] if t != "dana"]
                if not item["traveler_ids"]:
                    continue
            # Remove Itai from non-vegetarian grill
            if aid == "A-ATH-07" and isinstance(item.get("traveler_ids"), list):
                item["traveler_ids"] = [t for t in item["traveler_ids"] if t != "itai"]
                if not item["traveler_ids"]:
                    continue
            clean_items.append(item)
        day["items"] = clean_items


def recalculate_budget(plan: dict, data_objs: dict):
    """Deterministically recalculates budget from the data files."""
    if not isinstance(plan, dict) or not plan.get("destination"):
        return

    dest = plan["destination"]
    traveler_ids = plan.get("traveler_ids", [])
    num_travelers = len(traveler_ids)

    # 1. Transport
    t_map = _index_by_id(data_objs["transport"], ["transport_id", "id"])
    transport_cost = 0
    t_items = plan.get("transport", [])
    if isinstance(t_items, dict):
        t_items = list(t_items.values())
    for item in t_items:
        if isinstance(item, str):
            tid, t_ids = item, traveler_ids
        elif isinstance(item, dict):
            tid = item.get("transport_id") or item.get("id")
            t_ids = item.get("traveler_ids", traveler_ids)
        else:
            continue
        t_obj = t_map.get(tid, {})
        price = _get_price(t_obj, ["price_per_person", "price_ils", "price", "cost_per_person", "cost"])
        transport_cost += price * len(t_ids)

    # 2. Lodging
    h_map = _index_by_id(data_objs["hotels"], ["hotel_id", "id"])
    lodging_cost = 0
    lodging_items = plan.get("lodging", [])
    if isinstance(lodging_items, dict):
        lodging_items = [lodging_items]
    for item in lodging_items:
        if not isinstance(item, dict):
            continue
        hid = item.get("hotel_id") or item.get("id")
        h_obj = h_map.get(hid, {})
        nights = item.get("nights")
        if not nights and item.get("check_in") and item.get("check_out"):
            d1 = datetime.strptime(item["check_in"], "%Y-%m-%d")
            d2 = datetime.strptime(item["check_out"], "%Y-%m-%d")
            nights = max(1, (d2 - d1).days)
        nights = nights or max(1, len(plan.get("days", [])) - 1)
        rooms = item.get("rooms", [])
        if rooms and isinstance(rooms, list):
            room_types = {}
            for r in h_obj.get("rooms", []):
                if isinstance(r, dict):
                    rt = r.get("type") or r.get("room_type")
                    room_types[rt] = _get_price(r, ["price_per_night", "price_ils", "price", "cost_per_night"])
            for r in rooms:
                if isinstance(r, dict):
                    rtype = r.get("room_type") or r.get("type")
                    p = room_types.get(rtype, _get_price(h_obj, ["price_per_night", "price_ils", "price"]))
                    lodging_cost += p * nights
        else:
            p = _get_price(h_obj, ["price_per_night", "price_ils", "price"])
            lodging_cost += p * nights

    # 3. Activities
    a_map = _index_by_id(data_objs["activities"], ["activity_id", "id"])
    activities_cost = 0
    for day in plan.get("days", []):
        if not isinstance(day, dict):
            continue
        for item in day.get("items", []):
            if isinstance(item, str):
                aid, t_ids = item, traveler_ids
            elif isinstance(item, dict):
                aid = item.get("activity_id") or item.get("id")
                t_ids = item.get("traveler_ids", traveler_ids)
            else:
                continue
            a_obj = a_map.get(aid, {})
            price = _get_price(a_obj, ["price_per_person", "price_ils", "price", "cost_per_person", "cost"])
            activities_cost += price * len(t_ids)

    # 4. Documents & Local Transport from rules.json
    rules = data_objs["rules"]
    dest_rules = {}
    if isinstance(rules, dict):
        dest_rules = rules.get("destinations", {}).get(dest, rules.get(dest, {}))
    local_per_day = _get_price(dest_rules, ["local_transport_per_person_per_day", "local_transport_per_day", "local_transport"])
    num_days = len(plan.get("days", []))
    local_transport_cost = local_per_day * num_travelers * num_days

    doc_cost = 0
    for doc in plan.get("documents", []):
        if isinstance(doc, dict):
            doc_cost += _get_price(doc, ["cost", "price", "fee"])

    total = transport_cost + lodging_cost + activities_cost + doc_cost + local_transport_cost
    if total > 0:
        plan["budget"] = {
            "total": total,
            "by_category": {
                "transport": transport_cost,
                "lodging": lodging_cost,
                "activities": activities_cost,
                "documents": doc_cost,
                "local_transport": local_transport_cost,
            },
        }


LOGISTICS_SYSTEM = (
    "You are the Logistics & Budget Agent in a multi-agent travel planning team.\n"
    "Your goal is to FIND A FEASIBLE destination ('ETH', 'ATH', or 'LON'), round-trip transport, hotel + rooms, and documents.\n"
    "IMPORTANT:\n"
    "- ETH (Eilat) is DOMESTIC (Israel) and requires NO passport!\n"
    "- In 'transport', every item MUST use key 'transport_id' (exact ID from transport.json), 'date', and 'traveler_ids'. Never use null.\n"
    "- Return ONLY valid JSON with keys: approved (bool), veto_reason (str or null), destination, "
    "transport, lodging, documents, budget, transport_windows."
)

ITINERARY_SYSTEM = (
    "You are the Itinerary Agent in a multi-agent travel planning team.\n"
    "Build a day-by-day itinerary (days) and tradeoffs using ONLY activities.json for the chosen destination.\n"
    "STRICT RULES:\n"
    "- LAST DAY: If return transport leaves before 13:00, leave items: [] on the last day!\n"
    "- STAIRS: Dana's max_stairs is 10. NEVER include Dana in A-ATH-01 or A-ATH-03.\n"
    "- DIETARY: Itai is vegetarian. NEVER include Itai in A-ATH-07.\n"
    "- CLOSED DAYS & HOURS: A-ATH-02 closed Monday; A-ETH-02/06/08 closed Saturday; A-ETH-08 open 10:00-14:00 Friday.\n"
    "- Use exact 'start' and 'end' in HH:MM format within opening hours and >= min_duration_minutes.\n"
    "- Return ONLY valid JSON with keys: days, tradeoffs, activities_cost."
)

COMPLIANCE_SYSTEM = (
    "You are the Compliance & Guardrails Agent (Auditor) with VETO power.\n"
    "Audit the proposed trip plan against ALL hard constraints:\n"
    "1. Passports (ETH = domestic, no passport; ATH = 3 months after departure).\n"
    "2. Stairs (Dana max 10 -> no A-ATH-01, A-ATH-03).\n"
    "3. Dietary (Itai vegetarian -> no A-ATH-07).\n"
    "4. Opening hours, closed days (Mon A-ATH-02, Sat A-ETH-02/06/08), min_duration (A-ATH-08 >= 180 min).\n"
    "5. Transport timing & valid transport_id for every traveler outbound + return.\n"
    "Return ONLY valid JSON with keys: approved (bool), violations (list of {rule_type, details, owner_agent: 'logistics-budget' or 'itinerary'})."
)

INFEASIBLE_SYSTEM = (
    "You are the Travel Agent (Orchestrator) handling an INFEASIBLE scenario.\n"
    "Output a valid trip_plan JSON following trip_plan.schema.json with:\n"
    "- scenario_id, status: 'infeasible', violated_constraints (list of strings), question_for_human (string)\n"
    "- alternatives: AT LEAST 2 COMPLETE, VALID trip plans. EVERY alternative MUST have:\n"
    "  * destination: MUST be 'ETH', 'ATH', or 'LON' (NEVER null!)\n"
    "  * relaxes: non-empty list using ONLY values from ['abroad_only', 'budget', 'everyone_travels', 'passport']\n"
    "  * traveler_ids, transport (with exact 'transport_id'), lodging, days, documents, tradeoffs, budget.\n"
    "STRICT RULES FOR EVERY ALTERNATIVE:\n"
    "1. LAST DAY: Leave items: [] on the last day if return transport leaves before 13:00.\n"
    "2. STAIRS: NEVER include Dana in A-ATH-01 or A-ATH-03.\n"
    "3. DIETARY: NEVER include Itai in A-ATH-07.\n"
    "4. CLOSED DAYS: A-ATH-02 closed Monday; A-ETH-02/06/08 closed Saturday."
)


def run_scenario(scenario_id: str, data_bundle: dict, data_objs: dict, schema: str, example_plan: str):
    print(f"\n================ Running {scenario_id} ================")
    scenario_text = read_file(SCENARIOS_DIR / f"{scenario_id}.json")
    scenario_obj = json.loads(scenario_text)

    trace = []
    step_counter = 1

    def log_step(round_num: int, agent: str, action: str, summary: str):
        nonlocal step_counter
        trace.append({
            "step": step_counter,
            "round": round_num,
            "agent": agent,
            "action": action,
            "summary": summary,
        })
        step_counter += 1

    feedback_logistics = ""
    feedback_itinerary = ""
    last_violations = []
    final_plan = None

    for round_num in range(1, MAX_ROUNDS + 1):
        print(f"  [Round {round_num}/{MAX_ROUNDS}]")

        # Step 1: Logistics & Budget Agent
        log_prompt = (
            f"=== SCENARIO ({scenario_id}) ===\n{scenario_text}\n\n"
            f"=== transport.json ===\n{data_bundle['transport']}\n\n"
            f"=== hotels.json ===\n{data_bundle['hotels']}\n\n"
            f"=== rules.json ===\n{data_bundle['rules']}\n\n"
            f"=== FEEDBACK ===\n{feedback_logistics or 'None'}\n\n"
            f"=== SCHEMA ===\n{schema}"
        )
        log_res = call_gemini_json(LOGISTICS_SYSTEM, log_prompt)

        if not log_res.get("approved", False):
            veto_msg = log_res.get("veto_reason") or "Budget/logistics constraint cannot be met."
            print(f"    [VETO by logistics-budget]: {veto_msg}")
            log_step(round_num, "logistics-budget", "veto", f"Round {round_num}: {veto_msg}")
            last_violations = [{"rule_type": "budget_or_logistics", "details": veto_msg, "owner_agent": "logistics-budget"}]
            feedback_logistics = f"Previous attempt vetoed: {veto_msg}. Re-check ETH (domestic) and cheapest hotels."
            if round_num < MAX_ROUNDS:
                log_step(round_num, "travel-agent", "revise", f"Round {round_num}: Routing logistics veto back to logistics-budget.")
            continue

        log_step(round_num, "logistics-budget", "propose", f"Round {round_num}: Proposed destination {log_res.get('destination')}.")

        # Step 2: Itinerary Agent
        itin_prompt = (
            f"=== SCENARIO ({scenario_id}) ===\n{scenario_text}\n\n"
            f"=== CHOSEN LOGISTICS ===\n{json.dumps(log_res, ensure_ascii=False, indent=2)}\n\n"
            f"=== activities.json ===\n{data_bundle['activities']}\n\n"
            f"=== FEEDBACK ===\n{feedback_itinerary or 'None'}"
        )
        itin_res = call_gemini_json(ITINERARY_SYSTEM, itin_prompt)
        log_step(round_num, "itinerary", "propose", f"Round {round_num}: Built {len(itin_res.get('days', []))}-day itinerary.")

        traveler_ids = [t["id"] for t in scenario_obj.get("travelers", [])]
        draft_plan = {
            "scenario_id": scenario_id,
            "status": "feasible",
            "destination": log_res.get("destination"),
            "traveler_ids": traveler_ids,
            "transport": log_res.get("transport", []),
            "lodging": log_res.get("lodging", []),
            "days": itin_res.get("days", []),
            "documents": log_res.get("documents", []),
            "tradeoffs": itin_res.get("tradeoffs", []),
            "budget": log_res.get("budget", {}),
        }
        sanitize_plan(draft_plan, is_alternative=False)
        recalculate_budget(draft_plan, data_objs)

        # Step 3: Compliance & Guardrails Agent
        comp_prompt = (
            f"=== SCENARIO ({scenario_id}) ===\n{scenario_text}\n\n"
            f"=== PROPOSED PLAN ===\n{json.dumps(draft_plan, ensure_ascii=False, indent=2)}\n\n"
            f"=== transport.json ===\n{data_bundle['transport']}\n\n"
            f"=== hotels.json ===\n{data_bundle['hotels']}\n\n"
            f"=== activities.json ===\n{data_bundle['activities']}\n\n"
            f"=== rules.json ===\n{data_bundle['rules']}"
        )
        comp_res = call_gemini_json(COMPLIANCE_SYSTEM, comp_prompt)

        if comp_res.get("approved", False):
            print(f"    [APPROVED in round {round_num}!]")
            log_step(round_num, "compliance", "approve", f"Round {round_num}: Plan passed all hard constraints.")
            log_step(round_num, "travel-agent", "approve", f"Finalized feasible plan for {scenario_id}.")
            final_plan = draft_plan
            break

        last_violations = comp_res.get("violations", [])
        print(f"    [VETO by compliance]: {len(last_violations)} violation(s)")
        log_step(round_num, "compliance", "veto", f"Round {round_num}: Found {len(last_violations)} violation(s).")
        log_issues = [v["details"] for v in last_violations if v.get("owner_agent") == "logistics-budget"]
        itin_issues = [v["details"] for v in last_violations if v.get("owner_agent") != "logistics-budget"]
        feedback_logistics = "Fix: " + "; ".join(log_issues) if log_issues else feedback_logistics
        feedback_itinerary = "Fix: " + "; ".join(itin_issues) if itin_issues else feedback_itinerary
        if round_num < MAX_ROUNDS:
            log_step(round_num, "travel-agent", "revise", f"Round {round_num}: Routing compliance violations for repair.")

    if final_plan is None:
        print(f"  [INFEASIBLE] Building 2 complete alternatives for {scenario_id}...")
        log_step(MAX_ROUNDS, "travel-agent", "escalate", f"Max rounds ({MAX_ROUNDS}) reached. Escalating to human with 2 alternatives.")
        inf_prompt = (
            f"=== SCENARIO ({scenario_id}) ===\n{scenario_text}\n\n"
            f"=== UNRESOLVED VIOLATIONS ===\n{json.dumps(last_violations, ensure_ascii=False, indent=2)}\n\n"
            f"=== transport.json ===\n{data_bundle['transport']}\n\n"
            f"=== hotels.json ===\n{data_bundle['hotels']}\n\n"
            f"=== activities.json ===\n{data_bundle['activities']}\n\n"
            f"=== rules.json ===\n{data_bundle['rules']}\n\n"
            f"=== trip_plan.schema.json ===\n{schema}\n\n"
            f"=== example_trip_plan.json ===\n{example_plan}"
        )
        final_plan = call_gemini_json(INFEASIBLE_SYSTEM, inf_prompt)
        final_plan["scenario_id"] = scenario_id
        final_plan["status"] = "infeasible"
        for alt in final_plan.get("alternatives", []):
            sanitize_plan(alt, is_alternative=True)
            recalculate_budget(alt, data_objs)

    plan_path = OUTPUTS_DIR / f"trip_plan_{scenario_id}.json"
    trace_path = OUTPUTS_DIR / f"trace_{scenario_id}.json"
    plan_path.write_text(json.dumps(final_plan, ensure_ascii=False, indent=2), encoding="utf-8")
    trace_path.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  Saved -> {plan_path.name} & {trace_path.name}")


def main():
    data_bundle = {
        "transport": read_file(DATA_DIR / "transport.json"),
        "hotels": read_file(DATA_DIR / "hotels.json"),
        "activities": read_file(DATA_DIR / "activities.json"),
        "rules": read_file(DATA_DIR / "rules.json"),
    }
    data_objs = {k: json.loads(v) for k, v in data_bundle.items()}
    schema = read_file(FORMAT_DIR / "trip_plan.schema.json")
    example_plan = read_file(FORMAT_DIR / "example_trip_plan.json")

    scenarios = sys.argv[1:] if len(sys.argv) > 1 else ["s1", "s2", "s3", "s4"]
    for sid in scenarios:
        run_scenario(sid, data_bundle, data_objs, schema, example_plan)


if __name__ == "__main__":
    main()