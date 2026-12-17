"""Capture UI screenshots of every screen in both themes (needs the API on :8000 and `vite preview` on :4173).

    python scripts/screenshots.py [--url http://127.0.0.1:4173] [--out docs/screenshots]

Also fails loudly on browser console errors, so it doubles as a UI smoke test.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SHOTS = [  # (file stem, hash, wait-for text, extra action, viewport height)
    ("01_turn_studio", "studio", "Critical path sets", "play", 1240),
    ("02_boarding_lab", "boarding", "finishes first in this run", "race", 860),
    ("03_risk", "risk", "of turns finish within", None, 900),
    ("04_compare", "compare", "cuts P95 the most", None, 900),
    ("05_station_bank", "bank", "redistributes it", None, 1420),
    ("06_assumptions", "assumptions", "moves P95 the most", None, 1000),
    ("07_copilot", "compare", "cuts P95 the most", "copilot", 900),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:4173")
    ap.add_argument("--out", default="docs/screenshots")
    ap.add_argument("--themes", default="light,dark")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for theme in a.themes.split(","):
            ctx = b.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            for stem, h, wait, action, height in SHOTS:
                page.set_viewport_size({"width": 1600, "height": height})
                dock = "" if action == "copilot" else "&nodock=1"
                page.goto(f"{a.url}/?theme={theme}{dock}#{h}")
                page.wait_for_selector(f"text={wait}", timeout=120_000)
                if action == "play":
                    page.keyboard.press("Space")
                    page.wait_for_timeout(9000)
                    page.keyboard.press("Space")
                elif action == "race":
                    page.wait_for_timeout(800)
                    page.keyboard.press("Space")
                    page.wait_for_timeout(7000)
                    page.keyboard.press("Space")
                elif action == "copilot":
                    page.keyboard.press("/")
                    page.wait_for_timeout(200)
                    page.keyboard.type("What's the single cheapest change to cut P95 TAT?")
                    page.keyboard.press("Enter")
                    page.wait_for_selector("text=VERIFIED", timeout=120_000)
                    page.locator(".msg-a .cite").first.click()
                    page.wait_for_timeout(300)
                else:
                    page.wait_for_timeout(1200)
                path = out / f"{stem}_{theme}.png"
                page.screenshot(path=str(path), full_page=True)
                print("wrote", path)
            ctx.close()
        b.close()
    if errors:
        print("\nBROWSER ERRORS:\n" + "\n".join(errors))
        return 1
    print("no browser console errors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
