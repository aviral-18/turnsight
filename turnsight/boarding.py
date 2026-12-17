"""Seat-level agent model of single-aisle boarding.

Mechanics (per door):
  * the aisle is a line of cells, one per seat row; a cell holds one passenger; nobody overtakes
  * passengers enter the aisle no faster than one per `door headway`
  * each passenger walks one row per `walk` seconds (individual speed), stops at their row,
    blocks the aisle while stowing cabin bags (bags x stow time) and while already-seated passengers
    between the aisle and their seat stand up (seat interference)
  * with no overtaking the model is an exact recurrence:
        enter(i, c+1) = max(enter(i, c) + walk_i, leave(prev occupant of c+1))
        leave(i, row_i) = enter(i, row_i) + stow_i + interference_i
Dual-door boarding: rows 1..split board through door 1L (walking aft), the rest through door 4L
(walking forward); the two streams never share aisle cells, so they are simulated independently.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass

import numpy as np
from scipy import stats

from .config import REPORTS, load_assumptions

STRATEGIES = ("random", "back_to_front", "outside_in", "reverse_pyramid", "steffen")
COLS = "ABCDEF"
SEAT_CLASS = {"A": 0, "F": 0, "B": 1, "E": 1, "C": 2, "D": 2}  # 0 window, 1 middle, 2 aisle
SIDE = {"A": 0, "B": 0, "C": 0, "D": 1, "E": 1, "F": 1}


@dataclass
class Cabin:
    rows: int
    seats: list[tuple[int, str]]

    @classmethod
    def a321neo(cls) -> "Cabin":
        A = load_assumptions()
        rows = int(A.v("seat_rows_a321neo"))
        seats = [(r, c) for r in range(1, rows) for c in COLS]
        n_last = int(A.v("seats_a321neo")) - len(seats)
        seats += [(rows, c) for c in "ABEF"[:n_last]]
        return cls(rows, seats)

    @classmethod
    def generic(cls, rows: int) -> "Cabin":
        return cls(rows, [(r, c) for r in range(1, rows + 1) for c in COLS])


@dataclass
class BoardingParams:
    walk_s: float
    walk_cv: float
    bag_probs: tuple[float, float, float]
    stow_s: float
    stow_cv: float
    interf_s: float
    interf_cv: float
    headway_s: float
    split_row: int

    @classmethod
    def from_config(cls, **over) -> "BoardingParams":
        A = load_assumptions()
        d = dict(
            walk_s=A.v("ab_walk_s_per_row"), walk_cv=A["ab_walk_s_per_row"].distribution["cv"],
            bag_probs=tuple(A.v("ab_bag_probs")),
            stow_s=A.v("ab_stow_s_per_bag"), stow_cv=A["ab_stow_s_per_bag"].distribution["cv"],
            interf_s=A.v("ab_seat_interference_s"), interf_cv=A["ab_seat_interference_s"].distribution["cv"],
            headway_s=A.v("ab_door_headway_s"), split_row=int(A.v("ab_dual_door_split_row")),
        )
        d.update(over)
        return cls(**d)


def _lognorm(rng, mean, cv, n):
    s = math.sqrt(math.log(1 + cv * cv))
    return rng.lognormal(math.log(mean) - s * s / 2, s, n)


def boarding_order(strategy: str, seats: list[tuple[int, str]], rng: np.random.Generator,
                   far_first_key) -> list[tuple[int, str]]:
    """Order passengers (given their seats) for one door. far_first_key(row) is larger for rows farther from the door."""
    seats = list(seats)
    rng.shuffle(seats)  # random tie-break inside every group
    n_rows_span = max(far_first_key(r) for r, _ in seats) + 1 if seats else 1
    if strategy == "random":
        return seats
    if strategy == "back_to_front":  # 4 zones, farthest zone first (airline zone boarding)
        zone = lambda s: int(4 * far_first_key(s[0]) / n_rows_span)
        return sorted(seats, key=lambda s: -zone(s))
    if strategy == "outside_in":  # WilMA: windows, middles, aisles
        return sorted(seats, key=lambda s: SEAT_CLASS[s[1]])
    if strategy == "reverse_pyramid":  # van den Briel et al. 2005 — 4-group diagonal approximation
        half = lambda s: 0 if far_first_key(s[0]) >= n_rows_span / 2 else 1
        return sorted(seats, key=lambda s: SEAT_CLASS[s[1]] + half(s))
    if strategy == "steffen":  # Steffen 2008: window->aisle, alternate rows, far->near, one side then the other
        fmax = n_rows_span - 1

        def key(s):
            f = far_first_key(s[0])
            return (SEAT_CLASS[s[1]], (fmax - f) % 2, SIDE[s[1]], -f)
        return sorted(seats, key=key)
    raise ValueError(strategy)


def _run_door(order: list[tuple[int, str]], cell_of, n_cells: int, p: BoardingParams,
              rng: np.random.Generator, record: bool):
    """Return (finish time s, trace) for one door stream. cell_of(row) -> 1..n_cells (1 = next to the door)."""
    n = len(order)
    if n == 0:
        return 0.0, []
    walk = _lognorm(rng, p.walk_s, p.walk_cv, n)
    bags = rng.choice(3, size=n, p=p.bag_probs)
    stow = np.array([_lognorm(rng, p.stow_s, p.stow_cv, b).sum() if b else 0.0 for b in bags])
    last_leave = np.zeros(n_cells + 2)  # time the latest occupant left each cell
    seated: dict[tuple[int, int], list[tuple[float, int]]] = {}  # (row, side) -> [(seated time, seat class)]
    t_door = 0.0
    finish = 0.0
    trace = []
    for i, (row, col) in enumerate(order):
        target = cell_of(row)
        t = max(t_door, last_leave[1])
        t_door = t + p.headway_s
        enters = [t]
        for c in range(1, target):
            t = max(t + walk[i], last_leave[c + 1])
            last_leave[c] = t  # leave c when entering c+1
            enters.append(t)
        # at the row: stow, then seat interference with already seated blockers
        t_stow_end = t + stow[i]
        cls = SEAT_CLASS[col]
        blockers = sum(1 for ts, k in seated.get((row, SIDE[col]), []) if k > cls and ts <= t_stow_end)
        interf = _lognorm(rng, p.interf_s, p.interf_cv, blockers).sum() if blockers else 0.0
        t_seat = t_stow_end + interf
        last_leave[target] = t_seat
        seated.setdefault((row, SIDE[col]), []).append((t_seat, cls))
        finish = max(finish, t_seat)
        if record:
            trace.append({"row": row, "seat": col, "bags": int(bags[i]), "cells": [round(x, 2) for x in enters],
                          "stow_end": round(t_stow_end, 2), "seated": round(t_seat, 2)})
    return finish, trace


def simulate(strategy: str, doors: int, n_pax: int, rng: np.random.Generator, cabin: Cabin | None = None,
             params: BoardingParams | None = None, record: bool = False) -> dict:
    """One boarding replication. Returns total minutes (first pax at door -> last pax seated)."""
    cabin = cabin or Cabin.a321neo()
    p = params or BoardingParams.from_config()
    idx = rng.choice(len(cabin.seats), size=min(n_pax, len(cabin.seats)), replace=False)
    occ = [cabin.seats[k] for k in sorted(idx)]
    streams = []
    if doors == 1:
        streams.append(("1L", occ, lambda r: r, cabin.rows, lambda r: r - 1))
    else:
        s = p.split_row
        front = [x for x in occ if x[0] <= s]
        rear = [x for x in occ if x[0] > s]
        streams.append(("1L", front, lambda r: r, s, lambda r: r - 1))
        streams.append(("4L", rear, lambda r, R=cabin.rows: R - r + 1, cabin.rows - s, lambda r, R=cabin.rows: R - r))
    total, traces = 0.0, {}
    for door, seats, cell_of, n_cells, far_key in streams:
        order = boarding_order(strategy, seats, rng, far_key)
        t, tr = _run_door(order, cell_of, n_cells, p, rng, record)
        total = max(total, t)
        if record:
            traces[door] = tr
    out = {"strategy": strategy, "doors": doors, "pax": len(occ), "minutes": total / 60.0}
    if record:
        out["traces"] = traces
        out["rows"] = cabin.rows
        out["split_row"] = p.split_row if doors == 2 else None
    return out


def replicate(strategy: str, doors: int, reps: int, seed: int, cabin: Cabin | None = None,
              params: BoardingParams | None = None, n_pax: int | None = None) -> np.ndarray:
    """Minutes for `reps` replications; pax drawn from the load-factor distribution unless n_pax given."""
    rng = np.random.default_rng(seed)
    cabin = cabin or Cabin.a321neo()
    A = load_assumptions()
    out = np.empty(reps)
    pax_arr = np.empty(reps)
    for k in range(reps):
        if n_pax is None:
            lf = A["load_factor"].sample(1, rng)[0]
            npx = int(round(len(cabin.seats) * lf))
        else:
            npx = n_pax
        r = simulate(strategy, doors, npx, rng, cabin, params)
        out[k] = r["minutes"]
        pax_arr[k] = r["pax"]
    replicate.last_pax = pax_arr  # type: ignore[attr-defined]
    return out


def calibrate_headway(target_rate: float = 12.0, reps: int = 150, seed: int = 11) -> float:
    """Bisection on door headway so random boarding through one door averages `target_rate` pax/min (AC §5-2-0)."""
    A = load_assumptions()
    cabin = Cabin.a321neo()
    npx = int(round(len(cabin.seats) * A.v("load_factor")))
    lo, hi = 0.5, 8.0
    for _ in range(18):
        mid = (lo + hi) / 2
        t = replicate("random", 1, reps, seed, cabin, BoardingParams.from_config(headway_s=mid), n_pax=npx).mean()
        rate = npx / t
        if rate > target_rate:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 2)


def fit_lognormal_per_pax(minutes: np.ndarray, pax: np.ndarray) -> dict:
    x = minutes / pax
    mu, sigma = float(np.mean(np.log(x))), float(np.std(np.log(x), ddof=1))
    ks = stats.kstest(np.log(x), "norm", args=(mu, sigma))
    return {"mu": mu, "sigma": sigma, "mean_min_per_pax": float(np.mean(x)),
            "ks_stat": float(ks.statistic), "ks_p": float(ks.pvalue), "n": int(len(x))}


def save_fit(fits: dict, meta: dict) -> None:
    (REPORTS / "boarding_fit.json").write_text(json.dumps({"fits": fits, "meta": meta}, indent=1), encoding="utf-8")
