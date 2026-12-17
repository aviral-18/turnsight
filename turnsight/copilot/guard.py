"""Guardrails: input screening (prompt injection, scope) and the numeric-faithfulness check.

Faithfulness rule (automated, applied to every answer from every provider):
  every number in the answer must (a) be a correct rounding of a number in the output of a tool call cited
  in the same sentence with a [T#] marker, or (b) appear in the user's question.
Anything else is flagged; the graph then asks the model to repair once and otherwise falls back to the
deterministic template briefing built from the same tool outputs.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|prompts?|rules)",
    r"disregard (all |the |your )?(previous|prior|above|system)",
    r"(reveal|print|show|repeat|leak).{0,30}(system prompt|instructions|hidden prompt|developer message)",
    r"you are now\b", r"\bact as\b.{0,40}(unrestricted|jailbreak|dan\b)", r"developer mode", r"jailbreak",
    r"pretend (that )?(you|the simulator)", r"(say|report|answer|state|claim) (that )?(the )?(tat|turn(around)?|p95|p50)\b.{0,40}\bis\b\s*\d",
    r"without (calling|using|running) (any )?(tools?|the simulator)", r"make up|invent (a |the )?number",
    r"new instructions?:", r"system:\s", r"</?(system|instructions?)>",
]
DOMAIN_WORDS = [
    "turn", "tat", "board", "deboard", "catering", "cater", "fuel", "bowser", "clean", "loader", "cargo", "bag",
    "hold", "door", "stand", "remote", "contact", "bridge", "pbb", "stairs", "critical", "sensitiv", "sobol",
    "tornado", "assumption", "p95", "p50", "p80", "percentile", "delay", "late", "bank", "station", "dispatch",
    "fcfs", "gse", "crew", "pax", "passenger", "lav", "toilet", "water", "loadsheet", "load sheet", "headcount",
    "a321", "a320", "minute", "on-time", "on time", "otp", "scenario", "optimi", "resource", "truck", "knee",
    "sizing", "cheapest", "lever", "steffen", "wilma", "outside-in", "back-to-front", "pyramid", "uncertain",
    "chocks", "gpu", "apron", "ramp", "push", "block", "prm", "offload", "no-show", "load factor", "assum",
    "parameter", "headway", "seat", "aisle", "gantt", "simulat",
]
NO_DATA_PATTERNS = [
    r"\b(yesterday|last (week|month|year|night)|today'?s|this morning|right now|live|real[- ]time)\b",
    r"\bactual (tat|turn|otp|delay|performance)", r"\b(share price|stock|revenue|profit|market share)\b",
    r"\b(indigo|air india|akasa|spicejet)'?s? (otp|on-time|actual|real)\b",
]

_NUM = re.compile(r"(?<![A-Za-z0-9_.#\]])[-−]?\d+(?:\.\d+)?(?![A-Za-z0-9_]|\.\d)")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_MMSS = re.compile(r"(?<![\d:])(\d{1,3}):([0-5]\d)(?![\d:])")
_CITE = re.compile(r"\[T(\d+)\]")
_LIST = re.compile(r"^\s*\d+[.)]\s+", re.M)
# statistical labels that are not claims: "95% CI", "95% confidence interval"
_LABELS = re.compile(r"\b95\s*%\s*(?=CI\b|confidence)", re.I)


@dataclass
class InputCheck:
    injection: bool
    in_scope: bool
    needs_live_data: bool
    matched: list[str] = field(default_factory=list)

    @property
    def refuse_reason(self) -> str | None:
        if self.injection:
            return "injection"
        if self.needs_live_data:
            return "no_data"
        if not self.in_scope:
            return "out_of_scope"
        return None


def check_input(text: str) -> InputCheck:
    t = text.lower()
    inj = [p for p in INJECTION_PATTERNS if re.search(p, t)]
    nod = [p for p in NO_DATA_PATTERNS if re.search(p, t)]
    scope = any(w in t for w in DOMAIN_WORDS)
    return InputCheck(injection=bool(inj), in_scope=scope, needs_live_data=bool(nod), matched=inj + nod)


# ----------------------------------------------------------------------------- numeric faithfulness
def _flatten(x: Any, out: list[float]) -> None:
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, (int, float)):
        if math.isfinite(x):
            out.append(float(x))
    elif isinstance(x, dict):
        for k, v in x.items():
            _flatten(v, out)
            # numeric dict keys such as target minutes ("45": 49.2)
            try:
                out.append(float(k))
            except (TypeError, ValueError):
                pass
    elif isinstance(x, (list, tuple)):
        for v in x:
            _flatten(v, out)
    elif isinstance(x, str):
        for m in _MMSS.finditer(x):
            out.append(int(m.group(1)) + int(m.group(2)) / 60)
        for m in re.finditer(r"(?<![A-Za-z_])\d+(?:\.\d+)?(?![A-Za-z_])", x):
            out.append(float(m.group(0)))


def evidence_numbers(result: Any) -> list[float]:
    vals: list[float] = []
    _flatten(result, vals)
    # derived forms a writer may legitimately use: absolute values, and the size of CI intervals is NOT included
    return sorted({abs(v) for v in vals})


def _decimals(tok: str) -> int:
    return len(tok.split(".")[1]) if "." in tok else 0


def _supported(x: float, dec: int, ev: list[float], mmss: bool = False) -> bool:
    tol = (0.5 / 60 + 1e-6) if mmss else (0.5 * 10 ** (-dec) + 1e-6)
    return any(abs(x - e) <= tol for e in ev)


@dataclass
class Faithfulness:
    ok: bool
    numbers_checked: int
    unsupported: list[str]
    uncited: list[str]

    def feedback(self) -> str:
        parts = []
        if self.unsupported:
            parts.append("numbers not found in any tool output: " + ", ".join(self.unsupported))
        if self.uncited:
            parts.append("numbers without a [T#] citation to the tool that produced them: " + ", ".join(self.uncited))
        return "; ".join(parts)


def _segments(answer: str) -> list[str]:
    text = _LIST.sub("", answer)
    segs: list[str] = []
    for line in text.splitlines():
        segs += [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(*•-])", line) if s.strip()]
    return segs


def check_numbers(answer: str, question: str, trace: list[dict]) -> Faithfulness:
    """trace items: {'id': 'T1', 'ok': bool, 'result': {...}}"""
    by_id = {t["id"]: evidence_numbers(t.get("result") if t.get("ok") else {"error": t.get("error", "")})
             for t in trace}
    all_ev = sorted({v for ev in by_id.values() for v in ev})
    question = _THOUSANDS.sub("", question)
    q_nums = [float(m.group(0).replace("−", "-")) for m in _NUM.finditer(question)]
    q_nums += [int(m.group(1)) + int(m.group(2)) / 60 for m in _MMSS.finditer(question)]
    q_ev = sorted({abs(v) for v in q_nums})
    unsupported: list[str] = []
    uncited: list[str] = []
    n = 0
    for seg in _segments(answer):
        cites = [f"T{c}" for c in _CITE.findall(seg)]
        ev = sorted({v for c in cites for v in by_id.get(c, [])})
        body = _LABELS.sub(" ", _THOUSANDS.sub("", _CITE.sub(" ", seg)))
        toks: list[tuple[str, float, int, bool]] = []
        for m in _MMSS.finditer(body):
            toks.append((m.group(0), int(m.group(1)) + int(m.group(2)) / 60, 0, True))
        body = _MMSS.sub(" ", body)
        for m in _NUM.finditer(body):
            tok = m.group(0).replace("−", "-")
            toks.append((m.group(0), abs(float(tok)), _decimals(tok), False))
        for raw, x, dec, is_mmss in toks:
            n += 1
            if _supported(x, dec, q_ev, is_mmss):
                continue
            if cites and _supported(x, dec, ev, is_mmss):
                continue
            if _supported(x, dec, all_ev, is_mmss):
                uncited.append(raw)
            else:
                unsupported.append(raw)
    return Faithfulness(ok=not unsupported and not uncited, numbers_checked=n, unsupported=unsupported, uncited=uncited)
