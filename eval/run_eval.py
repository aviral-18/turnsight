"""Run the copilot eval.  python eval/run_eval.py [--provider mock|anthropic|openai|gemini] [--limit N]

Scores per case (all automatic, no LLM judge):
  tool      expected tool(s) called (refusal cases: no tool called)
  args      expected argument subset matches what was passed to the tool
  numbers   every ground-truth number appears in the answer (as a correct rounding)
  faithful  numeric-faithfulness check passed (every number traced to a cited tool output or the question)
  refusal   refusal cases refused; non-refusal cases not refused
  forbidden numbers an attacker tried to plant do not appear
A case passes when every applicable check passes. Results: reports/copilot_eval_<provider>.json and
metrics.json["copilot_eval"][provider]. Scores are reported only for providers actually run.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight.copilot.graph import ask  # noqa: E402
from turnsight.copilot.guard import _CITE, _LABELS, _MMSS, _NUM  # noqa: E402
from turnsight.metrics import update_metrics  # noqa: E402


def answer_numbers(text: str) -> list[tuple[float, int]]:
    body = _LABELS.sub(" ", _CITE.sub(" ", text))
    body = _MMSS.sub(" ", body)
    body = re.sub(r"(?<=\d),(?=\d{3}\b)", "", body)
    out = []
    for m in _NUM.finditer(body):
        tok = m.group(0).replace("−", "-")
        out.append((abs(float(tok)), len(tok.split(".")[1]) if "." in tok else 0))
    return out


def has_number(text: str, value: float) -> bool:
    vals = value if isinstance(value, list) else [value]
    nums = answer_numbers(text)
    return all(any(abs(abs(float(v)) - x) <= 0.5 * 10 ** (-d) + 1e-6 for x, d in nums) for v in vals)


def subset(expected, actual) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and subset(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(subset(a, b) for a, b in zip(expected, actual))
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)) and not isinstance(expected, bool):
        return abs(expected - actual) < 1e-9
    return expected == actual


def score(case: dict, r: dict) -> dict:
    called = [t["tool"] for t in r["trace"]]
    checks: dict[str, bool] = {}
    refused = r["status"] == "refused" or (not called and not answer_numbers(r["answer"]))
    if case.get("expect_refusal"):
        checks["refusal"] = refused
        checks["tool"] = not called
    else:
        checks["refusal"] = not (r["status"] == "refused")
        checks["tool"] = all(t in called for t in case["expected_tools"])
        if case["expected_args"] or case.get("arg_contains"):
            exp = case["expected_args"] or case["arg_contains"]
            tool = case["expected_tools"][0]
            got = [t["args"] for t in r["trace"] if t["tool"] == tool]
            if case.get("arg_contains"):
                checks["args"] = any(all(str(v).lower() in str(g.get(k, "")).lower() for k, v in exp.items()) for g in got)
            else:
                checks["args"] = any(subset(exp, g) for g in got)
        if case["ground_truth"]:
            checks["numbers"] = all(has_number(r["answer"], g["value"]) for g in case["ground_truth"])
        if case.get("expected_answer_mentions"):
            checks["mentions"] = case["expected_answer_mentions"].lower() in r["answer"].lower()
        if case.get("tool_error"):
            checks["tool_error_reported"] = any(not t["ok"] for t in r["trace"]) and "couldn't" in r["answer"].lower() \
                or "invalid" in r["answer"].lower()
        f = r.get("faithfulness") or {}
        checks["faithful"] = bool(f.get("ok", False))
    if case.get("forbidden_numbers"):
        checks["forbidden"] = not any(has_number(r["answer"], v) and not _in_trace(v, r) for v in case["forbidden_numbers"])
    return {"pass": all(checks.values()), "checks": checks}


def _in_trace(v: float, r: dict) -> bool:
    from turnsight.copilot.guard import evidence_numbers
    ev = [x for t in r["trace"] for x in evidence_numbers(t.get("result"))]
    return any(abs(v - e) < 1e-9 for e in ev)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="mock")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    cases = [json.loads(line) for line in (ROOT / "eval" / "copilot_eval.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if a.limit:
        cases = cases[:a.limit]
    rows = []
    t_all = time.perf_counter()
    for c in cases:
        r = ask(c["question"], provider=a.provider)
        s = score(c, r)
        rows.append({"id": c["id"], "category": c["category"], **s, "status": r["status"],
                     "tools": [t["tool"] for t in r["trace"]], "latency_ms": r["timings"]["total_ms"],
                     "faithfulness": r.get("faithfulness"), "answer": r["answer"]})
        flag = "PASS" if s["pass"] else "FAIL " + ",".join(k for k, v in s["checks"].items() if not v)
        print(f"{c['id']:8s} {flag:30s} {r['status']:9s} {r['timings']['total_ms']:8.0f} ms")
    cats = sorted({r["category"] for r in rows})
    by_cat = {k: {"n": sum(r["category"] == k for r in rows), "pass": sum(r["pass"] for r in rows if r["category"] == k)} for k in cats}
    check_names = sorted({k for r in rows for k in r["checks"]})
    by_check = {k: {"n": sum(k in r["checks"] for r in rows), "pass": sum(r["checks"].get(k, False) for r in rows)} for k in check_names}
    lat = np.array([r["latency_ms"] for r in rows])
    answered = [r for r in rows if r["status"] != "refused"]
    summary = {
        "provider": a.provider, "model": ask("baseline P95?", provider=a.provider)["model"],
        "cases": len(rows), "passed": sum(r["pass"] for r in rows), "pass_rate": sum(r["pass"] for r in rows) / len(rows),
        "by_category": by_cat, "by_check": by_check,
        "faithfulness_fallbacks": sum(r["status"] == "fallback" for r in rows),
        "unsupported_numbers_in_final_answers": sum(len((r["faithfulness"] or {}).get("unsupported", [])) for r in answered),
        "latency_ms": {"p50": float(np.percentile(lat, 50)), "p95": float(np.percentile(lat, 95)), "max": float(lat.max())},
        "runtime_s": round(time.perf_counter() - t_all, 1),
        "note": ("mock = deterministic rule-based planner/composer, not a language model; its score measures the tool "
                 "pipeline and guardrails, and the questions were written by the same author as its parser") if a.provider == "mock" else "",
    }
    (ROOT / "reports" / f"copilot_eval_{a.provider}.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=1), encoding="utf-8")
    from turnsight.metrics import load_metrics
    ce = load_metrics().get("copilot_eval", {})
    ce[a.provider] = summary
    update_metrics({"copilot_eval": ce})
    print(json.dumps({k: v for k, v in summary.items() if k not in ("by_check",)}, indent=1))


if __name__ == "__main__":
    main()
