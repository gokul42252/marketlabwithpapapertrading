"""Paper Trading engine, persistent trade log, live SL/Target monitor, and trading analysis report."""
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import uuid

import pandas as pd

from sm import feed as SM_FEED
from sm import market as M
from . import angel as AN
from . import bars as B

OUT = M.DATA / "paper_trades.json"
_LOCK = threading.Lock()
_STATE = {
    "trades": [],
    "settings": {"capital": 100000.0, "risk_pct": 1.0},
}


def _sb_cfg():
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_KEY", "").strip()
    return (url, key) if (url and key) else (None, None)


def _sb_load(key="paper_trades"):
    url, sb_key = _sb_cfg()
    if not url:
        return None
    try:
        req = urllib.request.Request(
            f"{url}/rest/v1/marketlab_store?key=eq.{urllib.parse.quote(key)}&select=data",
            headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
            if isinstance(rows, list) and rows and isinstance(rows[0].get("data"), dict):
                return rows[0]["data"]
    except Exception:
        pass
    return None


def _sb_save(payload, key="paper_trades"):
    url, sb_key = _sb_cfg()
    if not url:
        return False
    try:
        body = json.dumps({"key": key, "data": payload}).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/rest/v1/marketlab_store?on_conflict=key",
            data=body,
            method="POST",
            headers={
                "apikey": sb_key,
                "Authorization": f"Bearer {sb_key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates",
            },
        )
        urllib.request.urlopen(req, timeout=10).read()
        return True
    except Exception:
        return False


def _load():
    d = _sb_load()
    if d is None and OUT.exists():
        try:
            d = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            d = None
    if isinstance(d, dict):
        with _LOCK:
            _STATE["trades"] = d.get("trades", [])
            if isinstance(d.get("settings"), dict):
                _STATE["settings"].update(d["settings"])


def _save():
    try:
        M.DATA.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            payload = {"trades": _STATE["trades"], "settings": _STATE["settings"]}
        OUT.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _sb_save(payload)
    except Exception:
        pass


def _live_ltp(sym):
    """Best available LTP: Angel One live ticks -> Smart Money feed -> latest cached bar."""
    sym = sym.upper().strip()
    try:
        t = AN.HUB.get(sym)
        if t and t.get("ltp"):
            return float(t["ltp"])
    except Exception:
        pass
    try:
        q = SM_FEED.quote(sym)
        if q and q.get("ltp"):
            return float(q["ltp"])
    except Exception:
        pass
    for tf in ("5m", "1d"):
        try:
            df = B.load(sym, tf)
            if df is not None and len(df) > 0:
                return float(df["close"].iloc[-1])
        except Exception:
            pass
    return None


def _calc_pnl(side, entry, exit_px, qty, stop):
    diff = (exit_px - entry) if side == "BUY" else (entry - exit_px)
    pnl = round(diff * qty, 2)
    risk_per_share = (entry - stop) if side == "BUY" else (stop - entry)
    r_mult = round(diff / risk_per_share, 2) if risk_per_share > 0 else 0.0
    pct = round((diff / entry) * 100, 2) if entry > 0 else 0.0
    return pnl, r_mult, pct


def check_exits():
    """Update live prices and auto-close any OPEN trade that hits Stop Loss or Target."""
    if not M.is_open():
        return
    changed = False
    now_str = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK:
        open_trades = [t for t in _STATE["trades"] if t.get("status") == "OPEN"]
    ltp_map = {t["sym"]: _live_ltp(t["sym"]) for t in open_trades}

    with _LOCK:
        for t in _STATE["trades"]:
            if t.get("status") != "OPEN":
                continue
            ltp = ltp_map.get(t["sym"])
            if ltp is None or ltp <= 0:
                continue
            t["ltp"] = round(ltp, 2)
            pnl, r_mult, pct = _calc_pnl(t["side"], t["entry"], ltp, t["qty"], t["stop"])
            t["pnl"] = pnl
            t["r"] = r_mult
            t["pct"] = pct

            hit = None
            t_only = bool(t.get("target_only"))
            if t["side"] == "BUY":
                if not t_only and t["stop"] > 0 and ltp <= t["stop"]:
                    hit = ("STOP HIT", t["stop"])
                elif t["target"] > 0 and ltp >= t["target"]:
                    hit = ("TARGET HIT", t["target"])
            else:
                if not t_only and t["stop"] > 0 and ltp >= t["stop"]:
                    hit = ("STOP HIT", t["stop"])
                elif t["target"] > 0 and ltp <= t["target"]:
                    hit = ("TARGET HIT", t["target"])

            if hit:
                reason, exit_px = hit
                pnl_c, r_c, pct_c = _calc_pnl(t["side"], t["entry"], exit_px, t["qty"], t["stop"])
                t["status"] = "CLOSED"
                t["exit_reason"] = reason
                t["exit"] = round(exit_px, 2)
                t["closed_at"] = now_str
                t["pnl"] = pnl_c
                t["r"] = r_c
                t["pct"] = pct_c
                changed = True
    if changed:
        _save()


def open_trade(body):
    if not M.is_open():
        raise ValueError("Not in trading hours. Market is closed (09:15–15:30 IST, Mon–Fri).")
    sym = str(body.get("sym", "")).upper().strip()
    if not sym:
        raise ValueError("Symbol is required.")
    side = str(body.get("side", "BUY")).upper().strip()
    if side not in ("BUY", "SELL"):
        raise ValueError("Side must be BUY or SELL.")

    entry = body.get("entry")
    entry = float(entry) if entry not in (None, "", 0) else (_live_ltp(sym) or 0.0)
    if entry <= 0:
        raise ValueError(f"Could not determine entry price for {sym}.")

    stop = float(body.get("stop") or 0.0)
    target = float(body.get("target") or 0.0)
    if stop <= 0:
        stop = round(entry * (0.985 if side == "BUY" else 1.015), 2)
    if target <= 0:
        risk = abs(entry - stop)
        target = round(entry + 2 * risk if side == "BUY" else entry - 2 * risk, 2)

    with _LOCK:
        cap = float(_STATE["settings"].get("capital", 100000.0))
        rpct = float(_STATE["settings"].get("risk_pct", 1.0))

    qty = body.get("qty")
    if qty not in (None, "", 0):
        qty = max(1, int(qty))
    else:
        risk_rs = cap * (rpct / 100.0)
        risk_per_share = abs(entry - stop)
        qty = max(1, int(risk_rs / risk_per_share)) if risk_per_share > 0 else 1

    sig_id = str(body.get("signal_id") or "").strip()
    if sig_id:
        with _LOCK:
            dup = next((t for t in _STATE["trades"] if t.get("status") == "OPEN" and t.get("signal_id") == sig_id and t.get("side") == side), None)
            if dup:
                return {"ok": True, "already_open": True, "trade": dup}

    now_str = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
    trade = {
        "id": uuid.uuid4().hex[:10],
        "signal_id": sig_id or None,
        "target_only": bool(body.get("target_only")),
        "product": str(body.get("product") or ("CNC" if body.get("tf") == "1d" else "MIS")).upper(),
        "order_type": str(body.get("order_type") or "LIMIT").upper(),
        "sym": sym,
        "side": side,
        "tf": str(body.get("tf") or "5m"),
        "strategy": str(body.get("strategy") or "Manual"),
        "qty": qty,
        "entry": round(entry, 2),
        "stop": round(stop, 2),
        "target": round(target, 2),
        "ltp": round(entry, 2),
        "pnl": 0.0,
        "r": 0.0,
        "pct": 0.0,
        "status": "OPEN",
        "exit_reason": None,
        "exit": None,
        "opened_at": now_str,
        "closed_at": None,
        "notes": str(body.get("notes") or ""),
    }
    with _LOCK:
        _STATE["trades"].insert(0, trade)
    _save()
    return {"ok": True, "trade": trade}


def close_trade(body):
    tid = str(body.get("id", "")).strip()
    if not tid:
        raise ValueError("Trade id is required.")
    now_str = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
    with _LOCK:
        target_t = next((t for t in _STATE["trades"] if t["id"] == tid), None)
        if not target_t:
            raise ValueError("Trade not found.")
        if target_t["status"] != "OPEN":
            return {"ok": True, "trade": target_t}
        sym = target_t["sym"]
    exit_px = body.get("exit")
    exit_px = float(exit_px) if exit_px not in (None, "", 0) else (_live_ltp(sym) or target_t["ltp"] or target_t["entry"])
    with _LOCK:
        pnl, r_mult, pct = _calc_pnl(target_t["side"], target_t["entry"], exit_px, target_t["qty"], target_t["stop"])
        target_t["status"] = "CLOSED"
        target_t["exit_reason"] = "MANUAL"
        target_t["exit"] = round(exit_px, 2)
        target_t["ltp"] = round(exit_px, 2)
        target_t["closed_at"] = now_str
        target_t["pnl"] = pnl
        target_t["r"] = r_mult
        target_t["pct"] = pct
    _save()
    return {"ok": True, "trade": target_t}


def delete_trade(body):
    tid = str(body.get("id", "")).strip()
    with _LOCK:
        _STATE["trades"] = [t for t in _STATE["trades"] if t["id"] != tid]
    _save()
    return {"ok": True}


def save_settings(body):
    with _LOCK:
        if "capital" in body and float(body["capital"]) > 0:
            _STATE["settings"]["capital"] = round(float(body["capital"]), 2)
        if "risk_pct" in body and float(body["risk_pct"]) > 0:
            _STATE["settings"]["risk_pct"] = round(float(body["risk_pct"]), 2)
        s = dict(_STATE["settings"])
    _save()
    return {"ok": True, "settings": s}


def reset_trades():
    with _LOCK:
        _STATE["trades"] = []
    _save()
    return {"ok": True}


def build_report(trades, capital=100000.0):
    closed = [t for t in trades if t.get("status") == "CLOSED"]
    opened = [t for t in trades if t.get("status") == "OPEN"]

    realized = round(sum(t.get("pnl", 0.0) for t in closed), 2)
    unrealized = round(sum(t.get("pnl", 0.0) for t in opened), 2)
    exposure = round(sum(float(t.get("entry", 0.0)) * int(t.get("qty", 0)) for t in opened), 2)
    capital_used = round(sum(
        float(t.get("entry", 0.0)) * int(t.get("qty", 0)) * (0.2 if str(t.get("product", "MIS")).upper() == "MIS" else 1.0)
        for t in opened
    ), 2)
    capital_pct = round(capital_used / capital * 100.0, 1) if capital > 0 else 0.0
    wins = [t for t in closed if t.get("pnl", 0.0) > 0]
    losses = [t for t in closed if t.get("pnl", 0.0) <= 0]
    win_rate = round(len(wins) / len(closed) * 100, 1) if closed else None

    gross_win = sum(t.get("pnl", 0.0) for t in wins)
    gross_loss = abs(sum(t.get("pnl", 0.0) for t in losses))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else None)

    avg_r = round(sum(t.get("r", 0.0) for t in closed) / len(closed), 2) if closed else None
    avg_pnl = round(realized / len(closed), 2) if closed else None
    best = max(closed, key=lambda t: t.get("pnl", 0.0)) if closed else None
    worst = min(closed, key=lambda t: t.get("pnl", 0.0)) if closed else None

    # Equity curve & max drawdown (chronological)
    chrono = sorted(closed, key=lambda t: t.get("closed_at") or t.get("opened_at") or "")
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    curve = []
    for t in chrono:
        eq = round(eq + t.get("pnl", 0.0), 2)
        peak = max(peak, eq)
        max_dd = max(max_dd, round(peak - eq, 2))
        curve.append({"t": t.get("closed_at") or t.get("opened_at"), "sym": t["sym"], "pnl": t.get("pnl", 0.0), "eq": eq})

    def group_stats(key_fn):
        g = {}
        for t in closed:
            k = key_fn(t)
            b = g.setdefault(k, {"name": k, "trades": 0, "wins": 0, "losses": 0, "pnl": 0.0, "r_sum": 0.0})
            b["trades"] += 1
            if t.get("pnl", 0.0) > 0:
                b["wins"] += 1
            else:
                b["losses"] += 1
            b["pnl"] = round(b["pnl"] + t.get("pnl", 0.0), 2)
            b["r_sum"] += t.get("r", 0.0)
        out = []
        for b in g.values():
            b["win_rate"] = round(b["wins"] / b["trades"] * 100, 1)
            b["avg_r"] = round(b["r_sum"] / b["trades"], 2)
            out.append(b)
        out.sort(key=lambda x: x["pnl"], reverse=True)
        return out

    return {
        "total_trades": len(trades),
        "open_count": len(opened),
        "closed_count": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": win_rate,
        "realized_pnl": realized,
        "unrealized_pnl": unrealized,
        "capital_used": capital_used,
        "exposure": exposure,
        "capital_pct": capital_pct,
        "net_pnl": round(realized + unrealized, 2),
        "profit_factor": profit_factor,
        "avg_r": avg_r,
        "avg_pnl": avg_pnl,
        "max_drawdown": round(max_dd, 2),
        "best_trade": {"sym": best["sym"], "pnl": best["pnl"], "r": best["r"]} if best else None,
        "worst_trade": {"sym": worst["sym"], "pnl": worst["pnl"], "r": worst["r"]} if worst else None,
        "equity_curve": curve,
        "by_strategy": group_stats(lambda t: t.get("strategy") or "Manual"),
        "by_side": group_stats(lambda t: t.get("side") or "BUY"),
        "by_tf": group_stats(lambda t: t.get("tf") or "5m"),
    }


def snapshot():
    check_exits()
    with _LOCK:
        trades = list(_STATE["trades"])
        settings = dict(_STATE["settings"])
    opened = [t for t in trades if t.get("status") == "OPEN"]
    closed = [t for t in trades if t.get("status") == "CLOSED"]
    return {
        "market_open": M.is_open(),
        "market_status": M.market_status(),
        "settings": settings,
        "open_trades": opened,
        "closed_trades": closed,
        "report": build_report(trades, float(settings.get("capital", 100000.0))),
    }


def history_report(date="ALL", status="ALL", side="ALL", result="ALL", search=""):
    """Filtered history report of all trades taken (synced with server & Supabase)."""
    check_exits()
    with _LOCK:
        all_trades = list(_STATE["trades"])
        cap = float(_STATE["settings"].get("capital", 100000.0))

    dates = sorted({str(t.get("opened_at", ""))[:10] for t in all_trades if t.get("opened_at")}, reverse=True)
    def _group_by_day(items):
        m = {}
        for t in items:
            d_str = str(t.get("opened_at", ""))[:10] or "Unknown"
            b = m.setdefault(d_str, {"date": d_str, "trades": 0, "open": 0, "closed": 0, "wins": 0, "losses": 0, "pnl": 0.0})
            b["trades"] += 1
            b["pnl"] = round(b["pnl"] + float(t.get("pnl", 0.0)), 2)
            if t.get("status") == "OPEN":
                b["open"] += 1
            else:
                b["closed"] += 1
                if float(t.get("pnl", 0.0)) > 0:
                    b["wins"] += 1
                else:
                    b["losses"] += 1
        out = []
        for b in sorted(m.values(), key=lambda x: x["date"], reverse=True):
            b["win_rate"] = round(b["wins"] / b["closed"] * 100, 1) if b["closed"] else None
            out.append(b)
        return out

    q = search.strip().upper()
    no_date_filtered = []
    filtered = []
    for t in all_trades:
        if status != "ALL" and t.get("status") != status:
            continue
        if side != "ALL" and t.get("side") != side:
            continue
        if result != "ALL" and (t.get("exit_reason") or "OPEN") != result:
            continue
        if q and q not in str(t.get("sym", "")).upper() and q not in str(t.get("strategy", "")).upper():
            continue
        no_date_filtered.append(t)
        t_date = str(t.get("opened_at", ""))[:10]
        if date != "ALL" and t_date != date:
            continue
        filtered.append(t)

    rep = build_report(filtered, cap)
    by_day = _group_by_day(filtered)
    heatmap = _group_by_day(no_date_filtered)

    return {
        "dates": dates,
        "by_day": by_day,
        "heatmap": heatmap,
        "report": rep,
        "trades": filtered,
        "sb_configured": bool(_sb_cfg()[0]),
    }


def run(log=print):
    _load()
    while True:
        try:
            check_exits()
        except Exception as e:
            if log:
                log(f"paper error: {e}")
        time.sleep(10)
