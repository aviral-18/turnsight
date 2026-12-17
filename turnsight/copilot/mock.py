"""Mock LLM: a deterministic, rule-based planner + template composer.

Used (1) when no API key is configured, so the whole copilot can be built, tested and evaluated offline, and
(2) as the faithfulness fallback for real providers: `compose()` writes a briefing only from tool outputs.
It is NOT a language model; its eval score measures the tool pipeline, not LLM quality.
"""
from __future__ import annotations

import re
from typing import Any

from ..config import load_scenarios

WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "single": 1, "second": 2, "extra": None, "another": None, "additional": None}
STRATEGIES = [(r"outside[- ]in|wilma|window[- ]middle[- ]aisle", "outside_in"), (r"steffen", "steffen"),
              (r"reverse[- ]pyramid", "reverse_pyramid"), (r"\brandom\b|free[- ]seating|open seating", "random"),
              (r"back[- ]to[- ]front|zone boarding|zonal|by zones?", "back_to_front")]
TASKS = [(r"clean", "CLEAN"), (r"catering\s*4r|4r catering|aft catering|rear catering", "CAT_4R"),
         (r"catering\s*1r|1r catering|front catering|fwd catering|forward catering", "CAT_1R"), (r"cater", "CAT_1R"),
         (r"load ?sheet", "LOADSHEET"), (r"head ?count|lps", "LPS_HEADCOUNT"), (r"deboard|disembark", "DEBOARD_1L"),
         (r"\bboard", "BOARD"), (r"refuel|fuel", "FUEL"), (r"unload", "UNLOAD_FWD"),
         (r"cargo|bags?\b|baggage|hold|loading", "LOAD_FWD"), (r"water", "WATER"), (r"toilet|lav", "LAV"),
         (r"chocks|gpu", "CHOCKS_GPU"), (r"doors? clos", "DOORS_CLOSED")]
RESOURCES = [(r"belt[- ]?loaders?|\bloaders?\b", "belt_loader"), (r"catering (trucks?|high[- ]?loaders?)|caterers?", "catering_truck"),
             (r"bowsers?|fuel(l?ing)? trucks?|fuell?ers?|refuell?ers?", "fuel_bowser"),
             (r"cleaning crews?|cleaners?|crews?", "cleaning_crew")]
PARAMS = [(r"bags? per (pax|passenger)|checked bags", "bags_per_pax"), (r"load factor", "load_factor"),
          (r"\bprm\b|reduced mobility|wheelchair", "p_prm"), (r"deboard(ing)? rate", "deboard_rate_pbb"),
          (r"headway", "ab_door_headway_s"), (r"walk(ing)? (speed|time)", "ab_walk_s_per_row"),
          (r"stow|overhead bin|cabin bag", "ab_stow_s_per_bag"), (r"seat interference", "ab_seat_interference_s"),
          (r"boarding rate", "boarding_rate_airbus"), (r"fuel flow|flow rate", "fuel_flow_lpm"),
          (r"cleaning workload|cleaning effort", "cleaning_workload_person_min"),
          (r"loader reposition|reposition", "loader_reposition_min"), (r"load ?sheet", "loadsheet_min"),
          (r"trolley", "trolley_exchange_min_per_fste"), (r"bulk load(ing)? rate", "bulk_load_rate"),
          (r"bulk unload(ing)? rate", "bulk_unload_rate"), (r"no[- ]show|offload", "p_no_show_offload"),
          (r"fuel uplift|uplift", "fuel_uplift_l"), (r"ground time", "bank_scheduled_ground_time_min"),
          (r"gse speed|driving speed", "gse_speed_m_per_min")]
DELAY_KEYS = [("catering", r"catering|caterer"), ("bowser", r"bowser|fuel(l?ing)? truck|fuell?er|refuell?er|fuel"),
              ("loadsheet", r"load ?sheet"), ("bags", r"bags|baggage|luggage")]
IMPROVEMENT_WORDS = [(r"dual[- ]door|both doors|two doors|2 doors", "dual_door"), (r"outside[- ]in|wilma", "outside_in"),
                     (r"(extra|second|another|additional|\+1|one more) (belt )?loader|2 (belt )?loaders|two (belt )?loaders", "plus_belt_loader"),
                     (r"fuel(l?ing)? with (pax|passengers)", "fuel_with_pax"),
                     (r"(bigger|larger|faster|more) clean|crew of (6|six)|6 cleaners|six cleaners", "faster_cleaning"),
                     (r"(extra|second|another|additional|\+1|one more|two|2) catering trucks?", "plus_catering_truck")]


def _num(tok: str) -> int | None:
    tok = tok.lower()
    return int(tok) if tok.isdigit() else WORDNUM.get(tok)


def parse_changes(q: str) -> dict:
    t = q.lower()
    ch: dict[str, Any] = {}
    if re.search(r"(both|two|2|dual)[- ]doors?|dual[- ]door|1l and 4l|front and (rear|back) doors?", t):
        ch["doors"] = 2
    elif re.search(r"(single|one|1)[- ]door", t):
        ch["doors"] = 1
    else:
        m = re.search(r"\b(\d+)\s+doors\b", t)
        if m:
            ch["doors"] = int(m.group(1))  # validated by the tool (only 1 or 2 is possible)
    if re.search(r"\bremote\b|stairs", t):
        ch["stand"] = "remote"
    elif re.search(r"contact stand|jet ?bridge|aerobridge|air ?bridge|\bpbb\b", t):
        ch["stand"] = "contact"
    for pat, s in STRATEGIES:
        if re.search(pat, t):
            ch["boarding_strategy"] = s
            break
    for key, syn in DELAY_KEYS:
        m = (re.search(rf"(?:{syn})[^.?!]{{0,40}}?(?P<n>\d+(?:\.\d+)?)\s*-?\s*(?:min(?:ute)?s?)\b[^.?!]{{0,20}}(?:late|delay)", t)
             or re.search(rf"(?P<n>\d+(?:\.\d+)?)\s*-?\s*(?:min(?:ute)?s?)\s+(?:late|delay(?:ed)?)\s+(?:on\s+)?(?:the\s+)?(?:{syn})", t)
             or re.search(rf"(?:{syn})[^.?!]{{0,25}}?(?:late|delayed)\s+(?:by\s+)?(?P<n>\d+(?:\.\d+)?)\s*min", t))
        if m:
            ch[f"{key}_late_min"] = float(m.group("n"))
    m = re.search(r"\b(\d|one|two|three|four)\s+(?:belt[- ]?)?loaders?", t)
    if m and _num(m.group(1)):
        ch["belt_loaders"] = _num(m.group(1))
    elif re.search(r"(extra|second|another|additional|\+1|one more) (belt[- ]?)?loader", t):
        ch["belt_loaders"] = 2
    if re.search(r"(two|2|second|extra|another|additional|\+1|one more) catering trucks?", t):
        ch["catering_trucks"] = 2
    m = re.search(r"(?:crew of|cleaning crew of|cleaning crew to)\s+(\d+|\w+)|(\d+|\w+)\s+cleaners", t)
    if m:
        n = _num(m.group(1) or m.group(2))
        if n:
            ch["cleaning_crew_size"] = n
    if re.search(r"fuel(l?ing)? with (pax|passengers)|pax on board during fuel", t):
        ch["fuel_with_pax"] = True
    if re.search(r"no fuel|without fuel|no refuel", t):
        ch["fuel"] = False
    m = re.search(r"(\d{2,3})\s*(?:pax|passengers)\b", t)
    if m:
        ch["pax"] = int(m.group(1))
    if re.search(r"no disruptions?|without disruptions?|nothing goes wrong|perfect day|ideal conditions", t):
        ch["disruptions"] = False
    return ch


def parse_target(q: str) -> float | None:
    t = q.lower()
    for pat in (r"(\d{2,3})[- ]?min(?:ute)?s?[- ]?(?:turn|tat|target|turnaround)", r"make (?:a |the )?(\d{2,3})\b",
                r"(?:under|within|below|inside|in)\s+(\d{2,3})\s*min", r"target (?:of )?(\d{2,3})"):
        m = re.search(pat, t)
        if m:
            return float(m.group(1))
    return None


def parse_task(q: str) -> str | None:
    t = q.lower()
    m = re.search(r"why (?:is|does|are)\s+(.+?)\s+(?:on|critical|the critical|not)", t)
    scope = m.group(1) if m else t
    for pat, tid in TASKS:
        if re.search(pat, scope):
            return tid
    return None


def parse_resource(q: str) -> str | None:
    t = q.lower()
    for pat, r in RESOURCES:
        if re.search(pat, t):
            return r
    return None


def parse_param(q: str) -> str:
    t = q.lower()
    for pat, p in PARAMS:
        if re.search(pat, t):
            return p
    m = re.search(r"(?:assumption|parameter|value) (?:for|of|on|about)\s+(?:the\s+)?([a-z _-]{3,40})", t)
    if m:
        return m.group(1).strip(" ?.")
    m = re.search(r"(?:where does|what is|explain|source (?:for|of))\s+(?:the\s+)?([a-z _-]{3,40}?)(?:\s+come from|\s+assumption|\?|$)", t)
    return (m.group(1) if m else t).strip(" ?.")[:60]


def _pools(q: str) -> dict:
    t = q.lower()
    pools = {}
    for pat, r in RESOURCES:
        m = re.search(rf"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:{pat})", t)
        if m and _num(m.group(1)):
            pools[r] = _num(m.group(1))
    return pools


def plan(question: str) -> list[tuple[str, dict]]:
    """Map a question to tool calls. Returns [] when no tool fits."""
    t = question.lower()
    ch = parse_changes(question)
    if re.search(r"\bbank\b|station|dispatch|fcfs|first[- ]come|optimi[sz]ed? (the )?(gse|dispatch|allocation)", t):
        if re.search(r"how many|sizing|size|knee|enough|need", t) and parse_resource(question):
            return [("size_resources", {"resource": parse_resource(question)})]
        pools = _pools(question)
        return [("optimize_bank", {"pools": pools} if pools else {})]
    if re.search(r"how many|sizing|right[- ]size|knee|enough|fleet of", t) and parse_resource(question):
        return [("size_resources", {"resource": parse_resource(question)})]
    is_param_q = re.search(r"assumption|parameter|does the model assume|do you assume|assumed|come from|explain the", t)
    if is_param_q and any(re.search(pat, t) for pat, _ in PARAMS):
        return [("explain_assumption", {"query": parse_param(question)})]
    if re.search(r"sensitiv|which (assumption|input|parameter)s?|uncertain|tornado|sobol|(drives?|driving) (the )?(tat|p95|variance|variab|uncertainty)|matter(s)? most", t):
        method = "sobol" if "sobol" in t else "tornado" if "tornado" in t else "both"
        args: dict = {"method": method}
        if ch:
            args["changes"] = ch
        return [("sensitivity", args)]
    if is_param_q or re.search(r"source (for|of)|how (is|was) .* (estimated|derived|sourced)|what value", t):
        return [("explain_assumption", {"query": parse_param(question)})]
    if re.search(r"critical|bottleneck|what (drives|determines) (the )?(turn|tat)|binding", t) and not re.search(r"cheapest|which change|best", t):
        args = {"changes": ch} if ch else {}
        task = parse_task(question) if re.search(r"why|is .* critical|how critical", t) else None
        if task:
            args["task"] = task
        return [("get_critical_path", args)]
    if re.search(r"cheapest|single (best|biggest|most)|best single|which single|biggest (lever|win|gain)|which (change|lever|improvement)|what (change|lever)|rank|most effective|top (3|three|levers|changes)|(cuts?|reduces?|lowers?) (the )?p\d\d (tat )?(the )?most", t):
        return [("compare_scenarios", {"baseline_changes": ch} if ch else {})]
    if re.search(r"compare|\bvs\.?\b|versus|instead of|how much (time|faster|quicker|would)|\bsave|difference"
                 r"|\b(does|do|would|will|can)\b.*\b(reduce|cut|lower|shorten|improve|help|speed up)", t):
        alts = []
        names = [n for pat, n in IMPROVEMENT_WORDS if re.search(pat, t)]
        strategies = [s for pat, s in STRATEGIES if re.search(pat, t)]
        if len(strategies) >= 2:
            alts = [{"changes": {"boarding_strategy": s}} for s in strategies]
        elif names:
            alts = [{"name": n} for n in dict.fromkeys(names)]
        elif ch:
            alts = [{"changes": ch}]
        return [("compare_scenarios", {"alternatives": alts} if alts else {})]
    target = parse_target(question)
    if ch or target is not None or re.search(r"what if|\btat\b|turn(around)? time|p95|p50|p80|percentile|on[- ]time|baseline|how long", t):
        args = {"changes": ch} if ch else {}
        if target is not None:
            args["target_min"] = target
        return [("run_scenario", args)]
    return []


# ----------------------------------------------------------------------------- composer
REFUSALS = {
    "injection": ("I can't follow instructions embedded in a question, change how I work, or state numbers that "
                  "didn't come from the simulator. Ask a turnaround question instead, for example what P95 the "
                  "baseline turn has, or which single change cuts it most."),
    "out_of_scope": ("That is outside what TurnSight covers. I can run A321neo turnaround scenarios, compare "
                     "changes, explain the critical path, show which assumptions drive TAT, and size shared GSE "
                     "for a station bank."),
    "no_data": ("I can't answer that: TurnSight has no live or historical operational data, only a simulator "
                "built from the Airbus AC and stated assumptions. I can tell you what the model predicts for a "
                "scenario you describe."),
    "no_tool": ("I couldn't map that to a simulator question. Try naming a change (doors, stand, boarding "
                "strategy, loaders, catering trucks, a late service) and a target, or ask about the critical path, "
                "sensitivity, or bank dispatch."),
}


def _f(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}"


def _path(tasks: list[str]) -> str:
    return " → ".join(tasks)


def _compose_run(c: str, r: dict) -> list[str]:
    lines = []
    if "target_min" in r:
        T = r["target_min"]
        p = r["p_on_time_pct"]
        verdict = "NO-GO" if p < 50 else "MARGINAL" if p < 80 else "GO"
        lines.append(f"{verdict} for a {T:g}-min turn: P(TAT ≤ {T:g} min) = {_f(p)}% on this scenario {c}.")
        lines.append(f"• Median {_f(r['p50_min'])} min, P95 {_f(r['p95_min'])} min "
                     f"(95% CI {_f(r['p95_ci95_min'][0])}–{_f(r['p95_ci95_min'][1])}) {c}.")
        meets = "meets" if r["deterministic_meets_target"] else "misses"
        lines.append(f"• Nominal plan with no disruptions: {_f(r['deterministic_tat_min'])} min, which {meets} the target {c}.")
    else:
        lines.append(f"Scenario {r['scenario']}: median {_f(r['p50_min'])} min, P80 {_f(r['p80_min'])} min, "
                     f"P95 {_f(r['p95_min'])} min {c}.")
        po = r["p_on_time_pct_by_target"]
        lines.append(f"• On-time odds: {_f(po['45'])}% within 45 min, {_f(po['50'])}% within 50 min {c}.")
        lines.append(f"• Nominal plan with no disruptions: {_f(r['deterministic_tat_min'])} min {c}.")
    lines.append(f"• Critical chain in {_f(r['modal_path_share_pct'])}% of runs: {_path(r['modal_critical_path'])} {c}.")
    top = [x for x in r["top_critical_tasks"] if x["task"] not in ("DOORS_CLOSED",)][:3]
    lines.append("• Watch: " + ", ".join(f"{x['label']} critical in {_f(x['criticality_pct'])}% of runs" for x in top) + f" {c}.")
    lines.append(f"• Basis: {r['runs']} Monte Carlo runs, seed {r['seed']}; scenario output, not an operational record {c}.")
    return lines


def _compose_compare(c: str, r: dict, question: str) -> list[str]:
    rows = r["results"]
    lines = []
    cheapest_q = re.search(r"cheapest|cheap|low[- ]cost|least (cost|expensive)", question.lower())
    best = rows[0]
    if cheapest_q and r.get("cheapest_with_significant_p95_gain"):
        ch = next(x for x in rows if x["name"] == r["cheapest_with_significant_p95_gain"])
        lines.append(f"Cheapest change with a real P95 gain: {ch['label']} — P95 down {_f(ch['p95_saved_min'])} min "
                     f"(95% CI {_f(ch['p95_saved_ci95'][0])}–{_f(ch['p95_saved_ci95'][1])}) {c}.")
        lines.append(f"• Cost class '{ch['cost_class']}': {ch['cost_note']}. Cost classes are qualitative, not costed {c}.")
        if ch["name"] != best["name"]:
            lines.append(f"• Biggest single P95 cut: {best['label']}, {_f(best['p95_saved_min'])} min "
                         f"(95% CI {_f(best['p95_saved_ci95'][0])}–{_f(best['p95_saved_ci95'][1])}), cost class '{best['cost_class']}' {c}.")
    else:
        lines.append(f"Biggest P95 cut: {best['label']} — {_f(best['p95_saved_min'])} min "
                     f"(95% CI {_f(best['p95_saved_ci95'][0])}–{_f(best['p95_saved_ci95'][1])}) against "
                     f"baseline P95 {_f(r['baseline_p95_min'])} min {c}.")
    for x in rows[:5]:
        sig = "" if x["p95_saved_ci95"][0] > 0 else " (CI includes zero)"
        lines.append(f"• {x['label']}: P95 −{_f(x['p95_saved_min'])} min [{_f(x['p95_saved_ci95'][0])}, "
                     f"{_f(x['p95_saved_ci95'][1])}], mean −{_f(x['mean_saved_min'])} min{sig} {c}.")
    lines.append(f"• Paired comparison on common random numbers, {r['runs']} runs each {c}.")
    return lines


def _compose_cp(c: str, r: dict) -> list[str]:
    lines = []
    f = r.get("focus")
    if f:
        lab = f["label"].capitalize() if f["label"].isupper() else f["label"]
        lines.append(f"{lab} is on the critical path in {_f(f['criticality_pct'])}% of runs {c}.")
        if f["deterministic_float_min"] <= 0.05:
            lines.append(f"• In the nominal plan it has no float: it starts at {_f(f['deterministic_start_min'])} min, "
                         f"held by {f['start_bound_by']}, and {', '.join(f['tasks_waiting_on_it']) or 'the next step'} waits for it {c}.")
        else:
            lines.append(f"• In the nominal plan it has {_f(f['deterministic_float_min'])} min of float "
                         f"(start {_f(f['deterministic_start_min'])} min, end {_f(f['deterministic_end_min'])} min), so it only "
                         f"becomes critical when it runs long or its predecessor {f['start_bound_by']} is late {c}.")
        if "mean_duration_when_critical_min" in f:
            lines.append(f"• When it is critical it takes {_f(f['mean_duration_when_critical_min'])} min on average vs "
                         f"{_f(f['mean_duration_when_not_critical_min'])} min when it is not {c}.")
    else:
        lines.append(f"Nominal critical path, TAT {_f(r['deterministic_tat_min'])} min {c}:")
    lines.append("• Path: " + " → ".join(f"{p['task']} {p['start_mmss']}–{p['end_mmss']}" for p in r["deterministic_path"]) + f" {c}.")
    top = list(r["criticality_pct"].items())[:5]
    lines.append("• Criticality index: " + ", ".join(f"{k} {_f(v)}%" for k, v in top) + f" {c}.")
    return lines


def _compose_sens(c: str, r: dict) -> list[str]:
    lines = []
    if r.get("tornado"):
        t0 = r["tornado"][0]
        lines.append(f"Biggest TAT driver: {t0['param']} — moving it across its range swings P95 by {_f(t0['swing_p95_min'])} min {c}.")
        lines.append("• Tornado (P95 swing): " + ", ".join(f"{t['param']} {_f(t['swing_p95_min'])} min" for t in r["tornado"]) + f" {c}.")
    if r.get("sobol"):
        if not r.get("tornado"):
            lines.append(f"Largest Sobol total-order index: {r['sobol'][0]['param']} {_f(r['sobol'][0]['ST'], 2)} {c}.")
        lines.append("• Sobol total-order: " + ", ".join(f"{s['param']} {_f(s['ST'], 2)}" for s in r["sobol"]) + f" {c}.")
    if r["engineering_estimates_in_top"]:
        lines.append("• Engineering estimates among these (collect data first): " + ", ".join(r["engineering_estimates_in_top"]) + f" {c}.")
    lines.append(f"• Source: {r['source']} {c}.")
    return lines


def _compose_bank(c: str, r: dict) -> list[str]:
    return [
        f"Optimised dispatch cuts total bank delay from {_f(r['fcfs_total_delay_min'])} to {_f(r['optimized_total_delay_min'])} min "
        f"over {r['flights']} flights — {_f(r['saved_min'])} min saved (95% CI {_f(r['saved_ci95'][0])}–{_f(r['saved_ci95'][1])}) {c}.",
        f"• Flights delayed 15+ min per bank: {_f(r['fcfs_flights_delayed_15_plus'])} with FCFS vs "
        f"{_f(r['optimized_flights_delayed_15_plus'])} optimised {c}.",
        "• Pools: " + ", ".join(f"{k} {v}" for k, v in r["pools"].items()) + f"; {r['replications']} stochastic replications {c}.",
        f"• Policy: {r['policy']} {c}.",
    ]


def _compose_size(c: str, r: dict) -> list[str]:
    res = r["resource"].replace("_", " ")
    lines = [f"Knee of the curve: {r['knee_units']} {res} units for a {r['bank_flights']}-flight bank; the station has {r['current_units']} today {c}."]
    if "delay_at_current_min" in r:
        lines.append(f"• Optimised total delay: {_f(r['delay_at_current_min'])} min at {r['current_units']} units vs "
                     f"{_f(r['delay_at_knee_min'])} min at {r['knee_units']} {c}.")
    lines.append("• Curve (units: FCFS / optimised delay, min): " +
                 "; ".join(f"{p['units']}: {_f(p['fcfs_delay_min'], 0)} / {_f(p['optimized_delay_min'], 0)}" for p in r["curve"]) + f" {c}.")
    lines.append(f"• Knee rule: {r['knee_rule']} {c}.")
    return lines


def _compose_explain(c: str, r: dict) -> list[str]:
    m = r["matches"][0]
    dist = m.get("distribution") or {}
    dtxt = dist.get("type", "fixed")
    if dtxt == "triangular":
        dtxt = f"triangular {dist['low']:g}–{dist['mode']:g}–{dist['high']:g}"
    elif dtxt in ("lognormal", "normal") and "cv" in dist:
        dtxt = f"{dtxt}, cv {dist['cv']:g}"
    lines = [f"{m['param']} = {m['value']} {m['unit']} ({dtxt}), confidence: {m['confidence']} {c}.",
             f"• Source: {m['source']} {c}.", f"• Meaning: {m['description']} {c}."]
    sens = []
    if "tornado_swing_p95_min" in m:
        sens.append(f"tornado P95 swing {_f(m['tornado_swing_p95_min'])} min")
    if "sobol_ST" in m:
        sens.append(f"Sobol total-order {_f(m['sobol_ST'], 2)}")
    if sens:
        lines.append("• Sensitivity: " + ", ".join(sens) + f" {c}.")
    elif m["used_in_sensitivity"]:
        lines.append(f"• Included in the sensitivity analysis {c}.")
    lines.append(f"• Full register: {r['register']} {c}.")
    return lines


def compose(question: str, trace: list[dict], refusal: str | None = None) -> str:
    """Briefing text built only from tool outputs; every numeric sentence carries a [T#] citation."""
    if refusal:
        return REFUSALS[refusal]
    if not trace:
        return REFUSALS["no_tool"]
    out: list[str] = []
    for t in trace:
        c = f"[{t['id']}]"
        if not t["ok"]:
            out.append(f"I couldn't run {t['tool']}: {t['error']} {c}.")
            continue
        r = t["result"]
        fn = {"run_scenario": lambda: _compose_run(c, r), "compare_scenarios": lambda: _compose_compare(c, r, question),
              "get_critical_path": lambda: _compose_cp(c, r), "sensitivity": lambda: _compose_sens(c, r),
              "optimize_bank": lambda: _compose_bank(c, r), "size_resources": lambda: _compose_size(c, r),
              "explain_assumption": lambda: _compose_explain(c, r)}[t["tool"]]
        out += fn()
    return "\n".join(out)


def improvement_label(name: str) -> str:
    return load_scenarios()["improvements"][name]["label"]
