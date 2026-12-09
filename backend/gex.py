"""Gamma-exposure math: per-strike GEX, named levels and the HVL (zero gamma).

Conventions (same as the reference board):
  call GEX  = gamma * call OI(units) * S^2 * 1%      (rupees per 1% move)
  put GEX   = gamma * put OI(units)  * S^2 * 1%      (shown as a positive size)
  net GEX   = call GEX - put GEX
  Call Resistance = strike with the largest call GEX
  Put Support     = strike with the largest put GEX
  HVL             = spot level where the re-priced net GEX profile flips sign
"""
from __future__ import annotations

import math
from datetime import date, datetime, time as dtime

from config import IST

SQRT_2PI = math.sqrt(2 * math.pi)
MARKET_CLOSE = dtime(15, 30)


def bs_gamma(S: float, K: float, T: float, sigma: float, r: float, fut: bool = False) -> float:
    """Black-Scholes gamma; with fut=True, Black-76 gamma for an option on a future priced at S."""
    if S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return 0.0
    st = sigma * math.sqrt(T)
    if fut:
        d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / st
        return math.exp(-r * T) * math.exp(-0.5 * d1 * d1) / (SQRT_2PI * S * st)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / st
    return math.exp(-0.5 * d1 * d1) / (SQRT_2PI * S * st)


def years_to_expiry(expiry: str, now: datetime, close: dtime = MARKET_CLOSE) -> float:
    exp = datetime.combine(date.fromisoformat(expiry), close, IST)
    secs = max((exp - now).total_seconds(), 15 * 60)  # floor at 15 min so gamma stays finite
    return secs / (365 * 24 * 3600)


def _fill_ivs(rows: list[dict]) -> None:
    """Fill missing IVs from the nearest strike that has one (either side)."""
    known = [(r["strike"], r[s]["iv"]) for r in rows for s in ("ce", "pe") if r[s]["iv"] > 0]
    if not known:
        return
    for r in rows:
        for s in ("ce", "pe"):
            if r[s]["iv"] <= 0:
                r[s]["iv"] = min(known, key=lambda kv: abs(kv[0] - r["strike"]))[1]


def compute_board(
    symbol: str,
    expiry: str,
    spot: float,
    rows: list[dict],
    lot: int,
    oi_in_contracts: bool,
    r: float,
    now: datetime | None = None,
    close: dtime = MARKET_CLOSE,
    fut: bool = False,
) -> dict:
    """fut=True: options on futures (MCX), OI already in contracts, gamma via Black-76."""
    now = now or datetime.now(IST)
    T = years_to_expiry(expiry, now, close)
    mult = lot if oi_in_contracts else 1
    scale = spot * spot * 0.01
    _fill_ivs(rows)

    strikes = []
    for row in rows:
        K = row["strike"]
        ce, pe = row["ce"], row["pe"]
        cg = bs_gamma(spot, K, T, ce["iv"] / 100, r, fut) if ce["iv"] > 0 else ce["gamma"]
        pg = bs_gamma(spot, K, T, pe["iv"] / 100, r, fut) if pe["iv"] > 0 else pe["gamma"]
        c_oi, p_oi = ce["oi"] * mult, pe["oi"] * mult
        call_gex = cg * c_oi * scale
        put_gex = pg * p_oi * scale
        strikes.append(
            {
                "strike": K,
                "call_gex": call_gex,
                "put_gex": put_gex,
                "net": call_gex - put_gex,
                # share (quantity) GEX: underlying units dealers trade per 1-point move
                "share_net": cg * c_oi - pg * p_oi,
                "call_gamma": cg,
                "put_gamma": pg,
                "call_oi": c_oi,
                "put_oi": p_oi,
                "call_oi_chg": (ce["oi"] - ce["prev_oi"]) * mult,
                "put_oi_chg": (pe["oi"] - pe["prev_oi"]) * mult,
                "call_iv": ce["iv"],
                "put_iv": pe["iv"],
                "call_ltp": ce["ltp"],
                "put_ltp": pe["ltp"],
            }
        )

    total_call = sum(s["call_gex"] for s in strikes)
    total_put = sum(s["put_gex"] for s in strikes)
    otm_call = sum(s["call_gex"] for s in strikes if s["strike"] > spot)
    otm_put = sum(s["put_gex"] for s in strikes if s["strike"] < spot)

    cr = max(strikes, key=lambda s: s["call_gex"], default=None)
    ps = max(strikes, key=lambda s: s["put_gex"], default=None)

    profile, hvl = gamma_profile(spot, rows, T, mult, r, fut=fut)

    if hvl is not None:
        regime = "positive" if spot >= hvl else "negative"
    else:
        regime = "positive" if total_call >= total_put else "negative"

    return {
        "symbol": symbol,
        "expiry": expiry,
        "spot": spot,
        "ts": now.timestamp(),
        "dte_hours": round(T * 365 * 24, 2),
        "strikes": strikes,
        "levels": {
            "call_resistance": {"strike": cr["strike"], "gex": cr["call_gex"]} if cr and cr["call_gex"] > 0 else None,
            "put_support": {"strike": ps["strike"], "gex": ps["put_gex"]} if ps and ps["put_gex"] > 0 else None,
            "hvl": round(hvl, 2) if hvl is not None else None,
        },
        "totals": {
            "call_gex": total_call,
            "put_gex": total_put,
            "net_gex": total_call - total_put,
            "otm_call_gex": otm_call,
            "otm_put_gex": otm_put,
            "regime": regime,
        },
        "profile": profile,
    }


def gamma_profile(spot: float, rows: list[dict], T: float, mult: float, r: float, n: int = 121, fut: bool = False):
    """Re-price every strike's gamma across hypothetical spot levels; find the sign flip."""
    ivs = [x["ce"]["iv"] for x in rows if x["ce"]["iv"] > 0 and abs(x["strike"] - spot) / spot < 0.01]
    atm_iv = (sum(ivs) / len(ivs) / 100) if ivs else 0.15
    width = min(0.10, max(0.02, 3 * atm_iv * math.sqrt(max(T, 1 / 365))))
    lo, hi = spot * (1 - width), spot * (1 + width)

    legs = []
    for x in rows:
        for side, sign in (("ce", 1), ("pe", -1)):
            oi, iv = x[side]["oi"] * mult, x[side]["iv"] / 100
            if oi > 0 and iv > 0:
                legs.append((x["strike"], iv, sign * oi))

    profile = []
    for i in range(n):
        S = lo + (hi - lo) * i / (n - 1)
        net = sum(w * bs_gamma(S, K, T, iv, r, fut) for K, iv, w in legs) * S * S * 0.01
        profile.append({"spot": round(S, 2), "net": net})

    crossings = []
    for a, b in zip(profile, profile[1:]):
        if a["net"] == 0:
            crossings.append(a["spot"])
        elif (a["net"] < 0) != (b["net"] < 0):
            t = a["net"] / (a["net"] - b["net"])
            crossings.append(a["spot"] + t * (b["spot"] - a["spot"]))
    hvl = min(crossings, key=lambda c: abs(c - spot)) if crossings else None
    return profile, hvl
