"""Render the number-bearing documents from templates + reports/metrics.json, so every figure is written by code.

    python scripts/render_docs.py           # render docs/templates/*.tmpl -> their targets
    python scripts/render_docs.py --check   # fail if any rendered target differs from the file on disk, or if a
                                            # template contains a bare number that is not on the allow-list

Template syntax: {{ expr }} is evaluated with `m` (metrics, attribute access) and the format helpers below.
Bare numbers in template prose are allowed only when they are identifiers or definitions, not results (see ALLOWED).
"""
from __future__ import annotations

import argparse
import base64
import difflib
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from turnsight.config import load_assumptions  # noqa: E402
from turnsight.metrics import load_metrics  # noqa: E402
from turnsight.config import load_scenarios  # noqa: E402

TEMPLATES = ROOT / "docs" / "templates"
TARGETS = {  # template -> output
    "README.md.tmpl": ROOT / "README.md",
    "leadership_memo.md.tmpl": ROOT / "docs" / "leadership_memo.md",
    "resume_bullets.md.tmpl": ROOT / "docs" / "resume_bullets.md",
    "demo_script.md.tmpl": ROOT / "docs" / "demo_script.md",
    "STUDY_GUIDE.html.tmpl": ROOT / "study" / "STUDY_GUIDE.html",
}
EXPR = re.compile(r"\{\{(.+?)\}\}", re.S)
# Bare numbers that may appear in template prose: identifiers (A321neo, P95, 1L/4L, T1, IATA delay code threshold),
# definitions and method parameters - not results. Anything else must come from {{ }}.
ALLOWED = re.compile(r"""(?x)
    \b(?:A3[12]\dneo|A3[12]\d|P\d{2}|[1-4][LR]|T\d|S[1-9]|ST|S1|TS\d{3}|IATA|ISO|3\.1[12]|19|5\.5|ES20\d\d)\b   # identifiers / versions
""")


class AD(dict):
    """dict with attribute access (recursive)."""

    def __getattr__(self, k: str) -> Any:
        try:
            v = self[k]
        except KeyError as e:
            raise AttributeError(k) from e
        return AD(v) if isinstance(v, dict) else [AD(x) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v

    def __getitem__(self, k: Any) -> Any:
        v = dict.__getitem__(self, k)
        return AD(v) if isinstance(v, dict) else v


def f(x: float, d: int = 1) -> str:
    return f"{x:,.{d}f}"


def pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f}%"


def cr(x: float, d: int = 1) -> str:
    """INR crore (1 crore = 10 million)."""
    return f"₹{x / 1e7:,.{d}f} cr"


def inr(x: float) -> str:
    return f"₹{x:,.0f}"


def ci(pair: list[float], d: int = 1) -> str:
    return f"{pair[0]:.{d}f}–{pair[1]:.{d}f}"


def i(x: float) -> str:
    return f"{round(x):,}"


def img(name: str) -> str:
    """Project figure as a data: URI (the study guide is self-contained)."""
    return "data:image/png;base64," + base64.b64encode((ROOT / "reports" / "figures" / f"{name}.png").read_bytes()).decode()


def js(x: Any) -> str:
    return json.dumps(x, default=float)


QA_CATS: list[tuple[str, int]] = []


def qa_html(text: str) -> str:
    """Parse the compact Q&A format into <details> blocks.
    '## Category' starts a category; 'Q:', 'A:', 'X:' (cross-question, 'question -- answer'), 'T:' (trap) lines; a
    blank line ends an item. Text is already rendered (numbers filled in) and may contain inline HTML."""
    out, cat, item, n = [], "", None, 0

    def flush() -> None:
        nonlocal item, n
        if not item:
            return
        n += 1
        xs = "".join(f"<li><b>{x.split(' -- ')[0]}</b>{(' ' + x.split(' -- ', 1)[1]) if ' -- ' in x else ''}</li>" for x in item["X"])
        out.append(f'<details class="qa" data-cat="{html.escape(cat)}" id="q{n}"><summary><span class="qn">Q{n}</span> {item["Q"]}</summary>'
                   f'<div class="ans"><p>{item["A"]}</p>' + (f'<div class="xq"><span class="lab">Cross-questions</span><ul>{xs}</ul></div>' if xs else "")
                   + (f'<p class="trap"><span class="lab">Trap</span> {item["T"]}</p>' if item.get("T") else "") + "</div></details>")
        item = None

    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            flush()
            cat = line[3:].strip()
            QA_CATS.append((cat, 0))
            out.append(f'<h3 class="qcat" id="cat-{re.sub(r"[^a-z]+", "-", cat.lower()).strip("-")}">{html.escape(cat)}</h3>')
        elif line.startswith("Q: "):
            flush()
            item = {"Q": line[3:], "A": "", "X": [], "T": ""}
        elif item is not None and line.startswith("A: "):
            item["A"] = line[3:]
        elif item is not None and line.startswith("X: "):
            item["X"].append(line[3:])
        elif item is not None and line.startswith("T: "):
            item["T"] = line[3:]
        elif item is not None and line and not line.startswith(("Q:", "##")):
            item["A"] += " " + line  # continuation of the answer
        elif not line:
            flush()
    flush()
    return f'<p class="muted" id="qa-count">{n} questions</p>' + "\n".join(out)


PARTIALS = ROOT / "docs" / "templates" / "study"


def namespace() -> dict[str, Any]:
    m = AD(load_metrics())
    A = load_assumptions()
    S = load_scenarios()
    ns: dict[str, Any] = {"m": m, "A": A, "S": S, "f": f, "pct": pct, "cr": cr, "inr": inr, "ci": ci, "i": i, "round": round,
                          "abs": abs, "min": min, "max": max, "len": len, "sorted": sorted, "sum": sum, "zip": zip,
                          "enumerate": enumerate, "next": next, "any": any, "all": all, "dict": dict, "list": list, "str": str, "img": img, "js": js}
    ns["inc"] = lambda name: render((PARTIALS / name).read_text(encoding="utf-8"), ns)
    ns["qa"] = lambda *names: qa_html("\n\n".join(render((PARTIALS / n).read_text(encoding="utf-8"), ns) for n in names))
    # Shortcuts (pure lookups into metrics.json / config, no new numbers).
    if "optimizer" in m:
        bank = m.optimizer.bank
        pol = bank.chosen_policy
        ns.update(bank=bank, pol=pol, cmpb=bank.comparison_vs_fcfs[pol],
                  sz={r: {p["units"]: p for p in d["points"]} for r, d in m.optimizer.sizing.items()},
                  turn_delta=[(fl["flight"], b - a) for fl, a, b in zip(bank.schedule, bank.stochastic.fcfs.per_turn_delay_mean,
                                                                        bank.stochastic[pol].per_turn_delay_mean)])
    if "mc" in m:
        ns.update(comps=m.mc.comparisons, top3=list(m.mc.top3_single_changes_by_p95),
                  tor=sorted(m.mc.tornado, key=lambda t: -t["swing_p95"]),
                  label=lambda k: m.mc.scenarios[k]["scenario"],
                  cost=lambda k: S["improvements"][k].get("cost_class", "").replace("_", " "))
    if "value" in m:
        ns.update(val=m.value, lstep={st_["from_units"]: st_ for st_ in m.value.belt_loader_sizing.steps})
    return ns


def render(text: str, ns: dict[str, Any]) -> str:
    def sub(mt: re.Match) -> str:
        expr = mt.group(1).strip()
        try:
            return str(eval(expr, {"__builtins__": {}, **ns}))  # noqa: S307 - our own templates only
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"template expression failed: {{{{ {expr} }}}}: {type(e).__name__}: {e}")
    return EXPR.sub(sub, text)


def bare_numbers(text: str) -> list[str]:
    """Numbers in template prose outside {{ }}, code fences, Mermaid blocks, URLs and HTML/JS/CSS attributes."""
    t = EXPR.sub(" ", text)
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t, flags=re.S)
    t = re.sub(r"<!--toy-->.*?<!--/toy-->", " ", t, flags=re.S)  # labelled illustrative examples
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"`[^`]*`", " ", t)
    t = re.sub(r"https?://\S+|\]\([^)]*\)", " ", t)
    t = re.sub(r"\$\$.*?\$\$|\$[^$\n]+\$|\\\(.*?\\\)|\\\[.*?\\\]", " ", t, flags=re.S)  # KaTeX
    t = ALLOWED.sub(" ", t)
    return [x.rstrip(",") for x in re.findall(r"(?<![\w.#-])\d[\d,]*(?:\.\d+)?(?![\w])", t)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--allow-literals", default="", help="comma-separated literal numbers to accept (prose constants)")
    a = ap.parse_args()
    ns = namespace()
    bad = 0
    literal_ok = set(filter(None, a.allow_literals.split(","))) | PROSE_CONSTANTS
    for part in sorted(PARTIALS.glob("*")) if PARTIALS.exists() else []:
        stray = [n for n in bare_numbers(part.read_text(encoding="utf-8")) if n not in literal_ok]
        if stray:
            print(f"[study/{part.name}] bare numbers not from metrics.json: {sorted(set(stray))}")
            bad += 1
    for name, target in TARGETS.items():
        tp = TEMPLATES / name
        if not tp.exists():
            continue
        src = tp.read_text(encoding="utf-8")
        out = render(src, ns)
        stray = [n for n in bare_numbers(src) if n not in literal_ok]
        if stray:
            print(f"[{name}] bare numbers not from metrics.json: {sorted(set(stray))}")
            bad += 1
        if a.check:
            cur = target.read_text(encoding="utf-8") if target.exists() else ""
            if cur != out:
                diff = list(difflib.unified_diff(cur.splitlines(), out.splitlines(), str(target), "rendered", lineterm="", n=0))
                print(f"[{name}] {target.relative_to(ROOT)} is stale ({len(diff)} diff lines); run scripts/render_docs.py")
                print("\n".join(diff[:20]))
                bad += 1
            else:
                print(f"[{name}] {target.relative_to(ROOT)} matches metrics.json")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(out, encoding="utf-8")
            print(f"wrote {target.relative_to(ROOT)}")
    return 1 if bad else 0


# Prose constants: definitions and counts that describe the method, not results (each is stated in config or code).
PROSE_CONSTANTS = {
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "15", "20", "30", "45", "50", "60", "95", "100", "220",
}

if __name__ == "__main__":
    sys.exit(main())
