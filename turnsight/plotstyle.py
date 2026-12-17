"""Matplotlib style shared by every report chart (same visual language as the web app).

Palette validated with the dataviz validator (light surface #F6F4EF / dark #1C1D1F):
accent #2B6CA3 vs critical #D55E00 — all checks pass, all pairs, both modes.
Charts use emphasis (accent vs context grey) instead of many categorical hues.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "reports" / "figures"

SURFACE = "#F6F4EF"
INK = "#1B1B1A"
INK2 = "#5E5B55"
HAIR = "#D9D5CC"
CONTEXT = "#A8A49B"
ACCENT = "#2B6CA3"
CRITICAL = "#D55E00"
ON_TIME, AT_RISK, LATE = "#1E7B4F", "#B8860B", "#A3214F"

_fonts_done = False


def setup() -> None:
    global _fonts_done
    if not _fonts_done:
        for f in (ROOT / "assets" / "fonts").glob("*.ttf"):
            font_manager.fontManager.addfont(str(f))
        _fonts_done = True
    plt.rcParams.update({
        "font.family": "IBM Plex Sans", "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "semibold",
        "axes.titlelocation": "left", "axes.labelsize": 8.5, "axes.labelcolor": INK2,
        "axes.edgecolor": HAIR, "axes.linewidth": 0.8, "axes.facecolor": SURFACE, "figure.facecolor": SURFACE,
        "axes.grid": True, "grid.color": HAIR, "grid.linewidth": 0.6, "grid.linestyle": "-",
        "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "xtick.major.size": 0, "ytick.major.size": 0, "axes.spines.top": False, "axes.spines.right": False,
        "text.color": INK, "legend.frameon": False, "legend.fontsize": 8, "savefig.dpi": 160,
        "savefig.facecolor": SURFACE, "savefig.bbox": "tight",
    })


MONO = {"family": "IBM Plex Mono"}


def footnote(fig, text: str) -> None:
    fig.text(0.01, -0.02, text, fontsize=7, color=INK2, ha="left", va="top", wrap=True)


def save(fig, name: str) -> Path:
    FIG.mkdir(parents=True, exist_ok=True)
    p = FIG / f"{name}.png"
    fig.savefig(p)
    plt.close(fig)
    return p
