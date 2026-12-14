"""Pre-Market & Gap Scanner (9:00-9:15 AM IST and market open):

Identifies Gap-Up / Gap-Down stocks, abnormal pre-open/opening volume,
and Narrow CPR candidates ready before 9:15 AM from cached daily levels
and live Angel One / Smart Money ticks.
"""
import numpy as np
import pandas as pd

from sm import feed as SM_FEED
from sm import market as M
from . import angel as AN
from . import bars as B
from . import swing as S


def _market_phase(now):
    mins = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return "Weekend (showing latest session)"
    if 540 <= mins < 555:
        return "Pre-Open Session (9:00–9:15 AM)"
    if 555 <= mins <= 570:
        return "Market Open (9:15–9:30 AM)"
    if 570 < mins <= 930:
        return "Live Market Hours"
    return "After Hours (showing latest data)"


def scan():
    now = pd.Timestamp.now(tz=M.IST)
    try:
        fno_list = M.fno_stocks() if hasattr(M, "fno_stocks") else []
    except Exception:
        fno_list = []
    if not fno_list:
        from . import screener as SC
        fno_list = SC.BOOTSTRAP_FNO
    fno_set = set(fno_list)

    # Gather best available live quotes (Angel One HUB + Smart Money snapshot)
    live_map = {}
    for sym, tick in AN.HUB.items():
        live_map[sym] = tick
    try:
        snap = SM_FEED.snapshot(paths=False)
        for s in snap.get("stocks", []):
            sym = s.get("sym")
            if sym and sym not in live_map:
                live_map[sym] = {
                    "ltp": s.get("ltp"),
                    "open": s.get("open"),
                    "prev": s.get("prev"),
                    "vol": s.get("vol"),
                }
    except Exception:
        pass

    syms = [p.stem for p in sorted((B.ROOT / "1d").glob("*.pkl")) if p.stem not in S.SKIP]
    gap_up, gap_down, narrow_cpr, vol_leaders = [], [], [], []
    scanned = 0

    for sym in syms:
        d = B.load(sym, "1d")
        if d is None or len(d) < 25:
            continue
        d = d[d.volume > 0]
        if len(d) < 25:
            continue
        scanned += 1
        last = d.iloc[-1]
        pdh = float(last["high"])
        pdl = float(last["low"])
        pdc = float(last["close"])
        if pdc <= 0:
            continue
        vavg20 = float(d["volume"].tail(20).mean())

        # CPR & Pivot levels for today
        P = (pdh + pdl + pdc) / 3.0
        BC = (pdh + pdl) / 2.0
        TC = 2.0 * P - BC
        cpr_top = max(BC, TC)
        cpr_bot = min(BC, TC)
        cpr_width_pct = round((cpr_top - cpr_bot) / pdc * 100.0, 3)
        r1 = round(2.0 * P - pdl, 2)
        s1 = round(2.0 * P - pdh, 2)

        # Live open/LTP or latest available open vs previous close
        tk = live_map.get(sym)
        if tk and (tk.get("open") or tk.get("ltp")):
            ref_open = float(tk.get("open") or tk.get("ltp"))
            ltp = float(tk.get("ltp") or ref_open)
            prev = float(tk.get("prev") or pdc)
            vol = float(tk.get("vol") or 0)
            gap_pct = round((ref_open - prev) / prev * 100.0, 2) if prev > 0 else 0.0
            chg_pct = round((ltp - prev) / prev * 100.0, 2) if prev > 0 else 0.0
        else:
            # Fallback to latest bar open vs prior bar close
            prev = float(d.iloc[-2]["close"])
            ref_open = float(last["open"])
            ltp = pdc
            vol = float(last["volume"])
            gap_pct = round((ref_open - prev) / prev * 100.0, 2) if prev > 0 else 0.0
            chg_pct = round((ltp - prev) / prev * 100.0, 2) if prev > 0 else 0.0

        vol_ratio = round(vol / vavg20, 2) if vavg20 > 0 else 0.0
        is_fno = sym in fno_set

        row = {
            "sym": sym,
            "fno": is_fno,
            "ltp": round(ltp, 2),
            "open": round(ref_open, 2),
            "prev": round(prev, 2),
            "gap_pct": gap_pct,
            "chg_pct": chg_pct,
            "vol_ratio": vol_ratio,
            "cpr_width": cpr_width_pct,
            "cpr_top": round(cpr_top, 2),
            "cpr_bot": round(cpr_bot, 2),
            "pdh": round(pdh, 2),
            "pdl": round(pdl, 2),
            "r1": r1,
            "s1": s1,
        }

        if gap_pct >= 0.5:
            gap_up.append(row)
        elif gap_pct <= -0.5:
            gap_down.append(row)
        if cpr_width_pct <= 0.45:
            narrow_cpr.append(row)
        if vol_ratio >= 0.15:
            vol_leaders.append(row)

    gap_up.sort(key=lambda x: x["gap_pct"], reverse=True)
    gap_down.sort(key=lambda x: x["gap_pct"])
    narrow_cpr.sort(key=lambda x: x["cpr_width"])
    vol_leaders.sort(key=lambda x: x["vol_ratio"], reverse=True)

    return {
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "market_phase": _market_phase(now),
        "scanned": scanned,
        "gap_up": gap_up[:60],
        "gap_down": gap_down[:60],
        "narrow_cpr": narrow_cpr[:80],
        "vol_leaders": vol_leaders[:40],
    }
