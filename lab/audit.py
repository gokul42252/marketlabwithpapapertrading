"""30-minute SQLite snapshot logger & End-of-Day Target Achievement Report for Screener."""
import sqlite3
import threading
import time
from pathlib import Path

import pandas as pd

from sm import market as M
from . import bars as B
from . import paper as PT

DB_PATH = M.DATA / "screener_audit.db"
_LOCK = threading.Lock()
_LAST_SNAP_TS = 0.0
_LAST_EOD_DATE = None


def _conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snap_date TEXT NOT NULL,
            snap_time TEXT NOT NULL,
            created_at TEXT NOT NULL,
            total_count INTEGER NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS snapshot_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER NOT NULL,
            snap_date TEXT NOT NULL,
            snap_time TEXT NOT NULL,
            sig_id TEXT,
            sym TEXT NOT NULL,
            side TEXT NOT NULL,
            tf TEXT NOT NULL,
            strategy TEXT NOT NULL,
            cat TEXT NOT NULL,
            entry REAL NOT NULL,
            stop REAL NOT NULL,
            target REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            hit_time TEXT,
            exit_price REAL,
            eod_close REAL
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_ss_date ON snapshot_signals(snap_date)")
    con.commit()
    return con


def save_snapshot(signals, force=False, top10=None, near=None):
    """Save only Top 10 Combo, Breakout, and Near Breakout signals every 30 min (and once at EOD), then sync to Supabase."""
    global _LAST_SNAP_TS, _LAST_EOD_DATE
    now = pd.Timestamp.now(tz=M.IST)
    snap_date = now.strftime("%Y-%m-%d")
    mins = now.hour * 60 + now.minute
    is_eod = now.weekday() < 5 and mins >= 930 and _LAST_EOD_DATE != snap_date
    ts = time.time()
    if not force and not is_eod:
        if not M.is_open():
            return {"ok": False, "skipped": "market_closed"}
        if ts - _LAST_SNAP_TS < 1740:  # ~29 min guard for 30-min cadence
            return {"ok": False, "skipped": "too_soon"}

    combined = [s for s in (signals or []) if s.get("cat") == "Breakout"]
    if top10:
        for t in top10:
            combined.append({**t, "cat": "Top 10 Combo", "id": f"COMBO|{t.get('sym')}|{t.get('side')}|{t.get('tf')}"})
    if near:
        for n in near:
            combined.append({**n, "cat": "Near Breakout", "id": f"NEAR|{n.get('sym')}|{n.get('side')}|{n.get('tf')}"})
    if not combined:
        return {"ok": False, "skipped": "no_signals"}

    snap_time = "15:30" if is_eod and not force else now.strftime("%H:%M")
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")

    with _LOCK:
        con = _conn()
        try:
            cur = con.cursor()
            cur.execute(
                "INSERT INTO snapshots (snap_date, snap_time, created_at, total_count) VALUES (?, ?, ?, ?)",
                (snap_date, snap_time, created_at, len(combined)),
            )
            sid = cur.lastrowid
            rows = []
            for x in combined:
                entry = float(x.get("trigger") or x.get("price") or 0)
                if entry <= 0:
                    continue
                rows.append((
                    sid, snap_date, snap_time, x.get("id") or "",
                    str(x.get("sym", "")), str(x.get("side", "BUY")),
                    str(x.get("tf", "15m")), str(x.get("strategy", "")),
                    str(x.get("cat", "")), round(entry, 2),
                    round(float(x.get("stop") or 0), 2),
                    round(float(x.get("target") or 0), 2),
                    "PENDING",
                ))
            cur.executemany(
                """INSERT INTO snapshot_signals
                   (snapshot_id, snap_date, snap_time, sig_id, sym, side, tf, strategy, cat, entry, stop, target, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            con.commit()
            _LAST_SNAP_TS = ts
            if is_eod:
                _LAST_EOD_DATE = snap_date
        finally:
            con.close()

    # Evaluate and upload daily summary (Top 10 Combo + Breakout + Near Breakout + overall) to Supabase
    counts = {
        "top10_combo": sum(1 for r in rows if r[8] == "Top 10 Combo"),
        "breakout": sum(1 for r in rows if r[8] == "Breakout"),
        "near_breakout": sum(1 for r in rows if r[8] == "Near Breakout"),
    }
    try:
        rep = evaluate_day(snap_date, upload_sb=True)
        return {
            "ok": True, "snapshot_id": sid, "snap_date": snap_date, "snap_time": snap_time,
            "count": len(rows), "counts": counts,
            "win_rate": rep.get("win_rate"), "eod_accuracy": rep.get("eod_accuracy"),
            "sb_configured": bool(PT._sb_cfg()[0]), "sb_synced": bool(rep.get("sb_synced")),
        }
    except Exception:
        return {
            "ok": True, "snapshot_id": sid, "snap_date": snap_date, "snap_time": snap_time,
            "count": len(rows), "counts": counts,
            "sb_configured": bool(PT._sb_cfg()[0]), "sb_synced": False,
        }


def _annotate_verdict(r):
    entry = float(r.get("entry") or 0)
    exit_px = r.get("exit_price")
    status = r.get("status") or "PENDING"
    side = r.get("side") or "BUY"
    pnl_pct = None
    if entry > 0 and exit_px is not None:
        raw = (float(exit_px) - entry) / entry * 100
        pnl_pct = round(raw if side == "BUY" else -raw, 2)
    if status == "TARGET HIT":
        verdict, ok = "CORRECT", True
    elif status == "STOP HIT":
        verdict, ok = "INCORRECT", False
    elif status == "OPEN" and pnl_pct is not None:
        if pnl_pct > 0:
            verdict, ok = "CORRECT (EOD)", True
        else:
            verdict, ok = "INCORRECT (EOD)", False
    else:
        verdict, ok = "PENDING", None
    r["pnl_pct"] = pnl_pct
    r["verdict"] = verdict
    r["prediction_correct"] = ok
    return r


def _bucket_stats(rows, match_fn):
    sub = [r for r in rows if match_fn(r)]
    w = sum(1 for r in sub if r["status"] == "TARGET HIT")
    l = sum(1 for r in sub if r["status"] == "STOP HIT")
    p = len(sub) - w - l
    cl = w + l
    correct = sum(1 for r in sub if r.get("prediction_correct") is True)
    incorrect = sum(1 for r in sub if r.get("prediction_correct") is False)
    eval_cnt = correct + incorrect
    return {
        "total": len(sub), "wins": w, "losses": l, "pending": p,
        "win_rate": round(w / cl * 100, 1) if cl else None,
        "correct": correct, "incorrect": incorrect,
        "eod_accuracy": round(correct / eval_cnt * 100, 1) if eval_cnt else None,
    }


def evaluate_day(snap_date=None, upload_sb=False):
    """Evaluate all signals logged on snap_date against that day's 5m bars and return EOD report."""
    today = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d")
    with _LOCK:
        con = _conn()
        try:
            dates = [r[0] for r in con.execute("SELECT DISTINCT snap_date FROM snapshots ORDER BY snap_date DESC").fetchall()]
            target_date = snap_date or (dates[0] if dates else today)
            snaps = [dict(r) for r in con.execute(
                "SELECT id, snap_time, created_at, total_count FROM snapshots WHERE snap_date = ? ORDER BY id DESC",
                (target_date,),
            ).fetchall()]
            rows = [dict(r) for r in con.execute(
                "SELECT * FROM snapshot_signals WHERE snap_date = ? ORDER BY id DESC",
                (target_date,),
            ).fetchall()]

            # Load 5m bars once per symbol for target_date
            syms = sorted({r["sym"] for r in rows})
            day_bars = {}
            for sym in syms:
                df5 = B.load(sym, "5m")
                if df5 is not None and len(df5) > 0:
                    idx = df5.index.tz_convert(M.IST) if df5.index.tz is not None else df5.index
                    mask = idx.strftime("%Y-%m-%d") == target_date
                    if mask.any():
                        sub = df5[mask].copy()
                        sub.index = idx[mask]
                        day_bars[sym] = sub

            updates = []
            for r in rows:
                df = day_bars.get(r["sym"])
                if df is None or len(df) == 0:
                    continue
                after = df[df.index.strftime("%H:%M") >= r["snap_time"]]
                if len(after) == 0:
                    after = df
                eod_c = round(float(after["close"].iloc[-1]), 2)
                status = "OPEN"
                hit_time = None
                exit_px = eod_c
                tgt = float(r["target"])
                stp = float(r["stop"])
                if r["side"] == "BUY":
                    for ts_idx, bar in after.iterrows():
                        if tgt > 0 and float(bar["high"]) >= tgt:
                            status, hit_time, exit_px = "TARGET HIT", ts_idx.strftime("%H:%M"), tgt
                            break
                        if stp > 0 and float(bar["low"]) <= stp:
                            status, hit_time, exit_px = "STOP HIT", ts_idx.strftime("%H:%M"), stp
                            break
                else:
                    for ts_idx, bar in after.iterrows():
                        if tgt > 0 and float(bar["low"]) <= tgt:
                            status, hit_time, exit_px = "TARGET HIT", ts_idx.strftime("%H:%M"), tgt
                            break
                        if stp > 0 and float(bar["high"]) >= stp:
                            status, hit_time, exit_px = "STOP HIT", ts_idx.strftime("%H:%M"), stp
                            break

                r["status"] = status
                r["hit_time"] = hit_time
                r["exit_price"] = round(exit_px, 2)
                r["eod_close"] = eod_c
                updates.append((status, hit_time, round(exit_px, 2), eod_c, r["id"]))

            if updates:
                con.executemany(
                    "UPDATE snapshot_signals SET status = ?, hit_time = ?, exit_price = ?, eod_close = ? WHERE id = ?",
                    updates,
                )
                con.commit()
        finally:
            con.close()

    # If local SQLite has no rows (e.g., after Render restart), try loading from Supabase
    if not rows:
        sb_idx = PT._sb_load("audit_dates") or {}
        sb_dates = [d["date"] for d in sb_idx.get("dates", []) if isinstance(d, dict) and d.get("date")]
        pick_date = snap_date or (sb_dates[0] if sb_dates else target_date)
        sb_day = PT._sb_load(f"audit_{pick_date}")
        if isinstance(sb_day, dict) and sb_day.get("rows"):
            sb_day["dates"] = sb_dates or [pick_date]
            return sb_day

    for r in rows:
        _annotate_verdict(r)

    wins = sum(1 for r in rows if r["status"] == "TARGET HIT")
    losses = sum(1 for r in rows if r["status"] == "STOP HIT")
    pending = len(rows) - wins - losses
    closed = wins + losses
    win_rate = round(wins / closed * 100, 1) if closed else None
    correct_cnt = sum(1 for r in rows if r.get("prediction_correct") is True)
    incorrect_cnt = sum(1 for r in rows if r.get("prediction_correct") is False)
    eval_cnt = correct_cnt + incorrect_cnt
    eod_accuracy = round(correct_cnt / eval_cnt * 100, 1) if eval_cnt else None

    by_bucket = {
        "top10_combo": _bucket_stats(rows, lambda r: r.get("cat") == "Top 10 Combo"),
        "breakout": _bucket_stats(rows, lambda r: r.get("cat") == "Breakout"),
        "near_breakout": _bucket_stats(rows, lambda r: r.get("cat") == "Near Breakout"),
    }

    # Group by strategy
    by_strat = {}
    for r in rows:
        b = by_strat.setdefault(r["strategy"], {"strategy": r["strategy"], "total": 0, "wins": 0, "losses": 0})
        b["total"] += 1
        if r["status"] == "TARGET HIT":
            b["wins"] += 1
        elif r["status"] == "STOP HIT":
            b["losses"] += 1
    strat_list = sorted(by_strat.values(), key=lambda x: (x["wins"], -x["losses"]), reverse=True)[:15]

    res = {
        "date": target_date,
        "dates": dates,
        "snapshots": snaps,
        "total": len(rows),
        "wins": wins,
        "losses": losses,
        "pending": pending,
        "win_rate": win_rate,
        "correct": correct_cnt,
        "incorrect": incorrect_cnt,
        "eod_accuracy": eod_accuracy,
        "by_bucket": by_bucket,
        "by_strategy": strat_list,
        "rows": rows[:300],
    }
    if upload_sb and rows:
        now_s = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
        res["updated_at"] = now_s
        sb_ok = PT._sb_save(res, key=f"audit_{target_date}")
        idx = PT._sb_load("audit_dates") or {"dates": []}
        d_map = {d["date"]: d for d in idx.get("dates", []) if isinstance(d, dict) and d.get("date")}
        d_map[target_date] = {
            "date": target_date, "total": len(rows), "wins": wins, "losses": losses,
            "pending": pending, "win_rate": win_rate, "correct": correct_cnt,
            "incorrect": incorrect_cnt, "eod_accuracy": eod_accuracy,
            "by_bucket": by_bucket, "updated_at": now_s,
        }
        sb_idx_ok = PT._sb_save({"dates": sorted(d_map.values(), key=lambda x: x["date"], reverse=True)[:90]}, key="audit_dates")
        res["sb_synced"] = bool(sb_ok and sb_idx_ok)
    return res
