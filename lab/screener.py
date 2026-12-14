"""TradingView-style multi-strategy screener + auto-updating Buy/Sell trade signal log.

Combines classic TradingView screeners (RSI, MACD, EMA/SMA crosses, Supertrend, BB Squeeze,
ADX, Ichimoku, Stoch RSI, RSI Divergence, Volume spikes) with Market Lab's intraday &
Smart Money Concepts (ORB, VWAP, VWAP Bands, BOS, Order Block, FVG, Liquidity Sweeps,
Double Top/Bottom, Bull/Bear Flag, Inside Bar, NR7, VCP, PWH/PWL) across 5m, 15m, and 1d
timeframes for both BUY (long) and SELL (short) setups, plus live outcome tracking.
"""
import json
import threading
import time
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

from sm import feed as SM_FEED
from sm import market as M
from sx import live as SX_LIVE
from . import angel as AN
from . import audit as AUDIT
from . import bars as B
from . import features as F
from . import strategies as ST
from . import swing as S

OUT = M.DATA / "screener_signals.json"
WA_CFG = M.DATA / "whatsapp_settings.json"
MAX_SIGNALS = 600
_LOCK = threading.Lock()
_STATE = {
    "signals": [],
    "near": [],
    "best_times": {},
    "updated_at": None,
    "scanning": False,
    "scan_phase": "",
    "scan_done": 0,
    "scan_total": 0,
    "scan_pct": 0,
    "scan_secs": 0.0,
    "scanned_1d": 0,
    "scanned_intraday": 0,
}

# Complete strategy catalog exposed to the UI
CATALOG = [
    # --- Trend / MA ---
    {"id": "Golden/Death Cross", "name": "Golden / Death Cross (50/200)", "cat": "Trend", "tfs": ["1d"],
     "desc": "50 SMA crossing above 200 SMA (BUY) or below 200 SMA (SELL)."},
    {"id": "EMA 9/21 Cross", "name": "EMA 9/21 Crossover", "cat": "Trend", "tfs": ["5m", "15m", "1d"],
     "desc": "Fast 9 EMA crossing above (BUY) or below (SELL) 21 EMA."},
    {"id": "EMA20 Pullback", "name": "EMA 20 Pullback", "cat": "Trend", "tfs": ["5m", "15m", "1d"],
     "desc": "Trend continuation bounce off the 20 EMA in direction of 50 EMA."},
    {"id": "Supertrend Flip", "name": "Supertrend Flip (10,3)", "cat": "Trend", "tfs": ["5m", "15m", "1d"],
     "desc": "Supertrend flipping bullish (BUY) or bearish (SELL)."},
    {"id": "ADX Strong Trend", "name": "ADX Strong Trend (>25)", "cat": "Trend", "tfs": ["5m", "15m", "1d"],
     "desc": "ADX > 25 with +DI/-DI alignment and 9 EMA trigger."},
    {"id": "Ichimoku Cloud", "name": "Ichimoku Cloud Breakout", "cat": "Trend", "tfs": ["5m", "15m", "1d"],
     "desc": "Tenkan > Kijun & close breaking above Kumo cloud (BUY) or below (SELL)."},
    {"id": "Heikin-Ashi", "name": "Heikin-Ashi Momentum", "cat": "Trend", "tfs": ["15m", "30m", "1h"],
     "desc": "First no-wick Heikin-Ashi trend candle after a reversal."},
    # --- Momentum / Oscillators ---
    {"id": "RSI Extreme", "name": "RSI(14) Oversold / Overbought", "cat": "Momentum", "tfs": ["1d"],
     "desc": "RSI(14) crossing up from <30 (BUY) or down from >70 (SELL)."},
    {"id": "RSI Divergence", "name": "RSI Bullish / Bearish Divergence", "cat": "Momentum", "tfs": ["5m", "15m", "1d"],
     "desc": "Price makes lower low while RSI makes higher low (BUY), or inverse (SELL)."},
    {"id": "Stoch RSI Cross", "name": "Stochastic RSI Cross", "cat": "Momentum", "tfs": ["5m", "15m", "1d"],
     "desc": "Stoch RSI %K crossing %D from oversold (<20 BUY) or overbought (>80 SELL)."},
    {"id": "RSI2 Dip/Spike", "name": "Connors RSI(2) Reversal", "cat": "Momentum", "tfs": ["5m", "15m", "1d"],
     "desc": "Extreme 2-period RSI washout (<10 BUY) or spike (>90 SELL) with trend filter."},
    {"id": "MACD Cross", "name": "MACD Signal Cross", "cat": "Momentum", "tfs": ["5m", "15m", "1d"],
     "desc": "MACD line crossing above (BUY) or below (SELL) signal line."},
    {"id": "VWAP Pullback", "name": "VWAP Pullback", "cat": "Momentum", "tfs": ["15m", "30m", "1h"],
     "desc": "Intraday pullback to VWAP followed by a rejection candle."},
    {"id": "VWAP Reclaim", "name": "VWAP Reclaim / Loss", "cat": "Momentum", "tfs": ["15m", "30m", "1h"],
     "desc": "Price crossing back above VWAP (BUY) or breaking below VWAP (SELL)."},
    {"id": "VWAP+EMA+RSI", "name": "VWAP + EMA + RSI Combo", "cat": "Momentum", "tfs": ["15m", "30m", "1h"],
     "desc": "Triple confluence: price vs VWAP, 9/21 EMA stack, and RSI crossing 50."},
    {"id": "VWAP 2σ Reversion", "name": "VWAP ±2σ Band Reversion", "cat": "Momentum", "tfs": ["15m", "30m", "1h"],
     "desc": "Mean reversion when price stretches past ±2σ VWAP band and snaps back."},
    # --- Breakouts & Volatility ---
    {"id": "ORB 15m", "name": "ORB 15m Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Opening 15-minute range high (BUY) or low (SELL) breakout."},
    {"id": "ORB 30m", "name": "ORB 30m Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Opening 30-minute range high (BUY) or low (SELL) breakout."},
    {"id": "ORB+VWAP+RVOL", "name": "ORB + VWAP + RVOL (>1.5x)", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "15m ORB confirmed by VWAP alignment and >= 1.5x relative volume."},
    {"id": "Gap & Go", "name": "Gap & Go", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Opening gap >0.4% breaking first candle's high/low in gap direction."},
    {"id": "Opening Drive", "name": "Opening Drive", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Strong first-bar directional drive (>70% body, >1 ATR)."},
    {"id": "PDH/PDL Break", "name": "Prev Day High / Low Break", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Breaking above previous day high (BUY) or below previous day low (SELL)."},
    {"id": "PWH/PWL Break", "name": "Prev Week High / Low Break", "cat": "Breakout", "tfs": ["1d"],
     "desc": "Daily close breaking previous calendar week's high (BUY) or low (SELL)."},
    {"id": "CPR Breakout", "name": "Narrow CPR Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Breakout from a narrow Central Pivot Range (<0.4% width)."},
    {"id": "BB Squeeze", "name": "Bollinger Squeeze Breakout", "cat": "Breakout", "tfs": ["5m", "15m", "1d"],
     "desc": "Bollinger Bands expanding out of Keltner squeeze."},
    {"id": "Donchian 20", "name": "20-Bar Donchian Breakout", "cat": "Breakout", "tfs": ["5m", "15m", "1d"],
     "desc": "Close breaking the 20-bar high (BUY) or 20-bar low (SELL)."},
    {"id": "Bull/Bear Flag", "name": "Bull / Bear Flag Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Sharp >2 ATR pole followed by tight 4-bar flag consolidation break."},
    {"id": "Inside Bar", "name": "Inside Bar Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Breakout from a tight inside bar range."},
    {"id": "NR7 + ORB", "name": "NR7 + ORB Breakout", "cat": "Breakout", "tfs": ["15m", "30m", "1h"],
     "desc": "Narrowest daily range in 7 days followed by 15m ORB breakout."},
    {"id": "52W High/Low", "name": "52-Week High / Low Break", "cat": "Breakout", "tfs": ["1d"],
     "desc": "Daily close breaking 252-day high (BUY) or 252-day low (SELL)."},
    {"id": "VCP Tightening", "name": "VCP Tightening Break", "cat": "Breakout", "tfs": ["1d"],
     "desc": "Minervini-style volatility contraction near 52W high on volume."},
    # --- Smart Money Concepts (SMC) ---
    {"id": "BOS", "name": "Break of Structure (BOS)", "cat": "SMC", "tfs": ["15m", "30m", "1h"],
     "desc": "Decisive close through confirmed fractal swing high (BUY) or low (SELL)."},
    {"id": "Order Block", "name": "Order Block Retest", "cat": "SMC", "tfs": ["15m", "30m", "1h"],
     "desc": "Pullback into the last opposing candle before a BOS impulse."},
    {"id": "FVG Retest", "name": "Fair Value Gap (FVG) Retest", "cat": "SMC", "tfs": ["15m", "30m", "1h"],
     "desc": "First dip/rally into a 3-candle imbalance zone that rejects."},
    {"id": "Liquidity Sweep", "name": "PDL / PDH Liquidity Sweep", "cat": "SMC", "tfs": ["15m", "30m", "1h"],
     "desc": "Wick sweep below PDL (BUY) or above PDH (SELL) closing back inside."},
    {"id": "Double Top/Bottom", "name": "Double Bottom / Top", "cat": "SMC", "tfs": ["15m", "30m", "1h"],
     "desc": "Two equal swing lows/highs followed by neckline break."},
    # --- Volume & Candles ---
    {"id": "Volume Spike", "name": "Volume Spike (>2x Avg)", "cat": "Volume", "tfs": ["1d"],
     "desc": "2x+ 20-day average volume with >1.5% directional candle."},
    {"id": "Engulfing", "name": "Engulfing Pattern", "cat": "Candle", "tfs": ["5m", "15m", "1d"],
     "desc": "Bullish (BUY) or Bearish (SELL) engulfing candle at key EMA/VWAP."},
    {"id": "Hammer/Star @VWAP", "name": "Hammer / Shooting Star @VWAP", "cat": "Candle", "tfs": ["15m", "30m", "1h"],
     "desc": "Pin-bar rejection wick right at intraday VWAP."},
    {"id": "Morning/Evening Star", "name": "Morning / Evening Star", "cat": "Candle", "tfs": ["15m", "30m", "1h"],
     "desc": "3-bar reversal star pattern."},
    {"id": "3 Soldiers/Crows", "name": "3 Soldiers / 3 Crows", "cat": "Candle", "tfs": ["15m", "30m", "1h"],
     "desc": "Three consecutive strong directional closes aligned with VWAP."},
]


def _stoch_rsi_sig(rsi):
    """Return (k, d) 14-period StochRSI smoothed by 3."""
    s = pd.Series(rsi)
    lo = s.rolling(14).min()
    hi = s.rolling(14).max()
    raw = (s - lo) / (hi - lo).replace(0, np.nan) * 100.0
    k = raw.rolling(3).mean().values
    d = pd.Series(k).rolling(3).mean().values
    return k, d


def _ichimoku(h, l, c):
    hs, ls = pd.Series(h), pd.Series(l)
    tenkan = ((hs.rolling(9).max() + ls.rolling(9).min()) / 2).values
    kijun = ((hs.rolling(26).max() + ls.rolling(26).min()) / 2).values
    span_a = F.shift((tenkan + kijun) / 2, 26)
    span_b = F.shift(((hs.rolling(52).max() + ls.rolling(52).min()) / 2).values, 26)
    return tenkan, kijun, span_a, span_b


def _rsi_divergence_bull(l, c, rsi, lookback=14):
    """Bullish divergence on latest bar: recent low < prior low while RSI is higher."""
    n = len(c)
    if n < lookback + 10:
        return False
    i = n - 1
    w1_l = np.min(l[i - 4:i + 1])
    w1_r = np.min(rsi[i - 4:i + 1])
    w2_l = np.min(l[i - lookback - 4:i - 4])
    w2_r = np.min(rsi[i - lookback - 4:i - 4])
    return (w1_l < w2_l) and (w1_r > w2_r + 2.0) and (w1_r < 42.0) and (c[i] > c[i - 1])


def _vwap_band_rev(f):
    """VWAP +-2 sigma reversion (on normal/mirrored chart: dip below -2σ VWAP band closing back up)."""
    c, l, vwap = f["c"], f["l"], f["vwap"]
    sd = pd.Series(c - vwap).groupby(f["day"]).transform(lambda x: x.expanding().std()).values
    band = vwap - 2.0 * np.nan_to_num(sd, nan=0.0)
    sig = (f["k"] >= 4) & (F.shift(l) < F.shift(band)) & (c > band) & (c > f["o"]) & (sd > 0)
    return sig, l - 0.15 * f["atr"]


def _ichimoku_long(f):
    t, k, sa, sb = _ichimoku(f["h"], f["l"], f["c"])
    kumo_top = np.maximum(sa, sb)
    c = f["c"]
    sig = (c > kumo_top) & (t > k) & ((F.shift(c) <= F.shift(kumo_top)) | (F.shift(t) <= F.shift(k)))
    return ST.nz(sig), np.minimum(k, kumo_top) - 0.1 * f["atr"]


def _stoch_rsi_long(f):
    k, d = _stoch_rsi_sig(f["rsi"])
    sig = ST.nz(ST.cross_up(k, d)) & (F.shift(k) < 22.0)
    return sig, f["low3"] - 0.2 * f["atr"]


def _rsi_div_long(f):
    sig = np.zeros(f["n"], bool)
    if _rsi_divergence_bull(f["l"], f["c"], f["rsi"]):
        sig[-1] = True
    return sig, f["low6"] - 0.15 * f["atr"]


INTRADAY_STRATS = [
    ("ORB 15m", "Breakout", ST.orb15),
    ("ORB 30m", "Breakout", ST.orb30),
    ("ORB+VWAP+RVOL", "Breakout", ST.orb_vwap_rvol),
    ("Gap & Go", "Breakout", ST.gap_and_go),
    ("Opening Drive", "Breakout", ST.open_drive),
    ("PDH/PDL Break", "Breakout", ST.pdh_break),
    ("CPR Breakout", "Breakout", ST.cpr_break),
    ("BB Squeeze", "Breakout", ST.bb_squeeze),
    ("Donchian 20", "Breakout", ST.donchian),
    ("Bull/Bear Flag", "Breakout", ST.flag),
    ("Inside Bar", "Breakout", ST.inside_break),
    ("NR7 + ORB", "Breakout", ST.nr7_orb),
    ("VWAP Pullback", "Momentum", ST.vwap_pullback),
    ("VWAP Reclaim", "Momentum", ST.vwap_reclaim),
    ("VWAP+EMA+RSI", "Momentum", ST.momentum_combo),
    ("VWAP 2σ Reversion", "Momentum", _vwap_band_rev),
    ("MACD Cross", "Momentum", ST.macd_cross),
    ("RSI2 Dip/Spike", "Momentum", ST.rsi2_dip),
    ("Stoch RSI Cross", "Momentum", _stoch_rsi_long),
    ("RSI Divergence", "Momentum", _rsi_div_long),
    ("EMA 9/21 Cross", "Trend", ST.ema_cross),
    ("EMA20 Pullback", "Trend", ST.ema20_pullback),
    ("Supertrend Flip", "Trend", ST.supertrend_flip),
    ("ADX Strong Trend", "Trend", ST.adx_trend),
    ("Ichimoku Cloud", "Trend", _ichimoku_long),
    ("Heikin-Ashi", "Trend", ST.heikin_ashi),
    ("BOS", "SMC", ST.bos),
    ("Order Block", "SMC", ST.order_block),
    ("FVG Retest", "SMC", ST.fvg_retest),
    ("Liquidity Sweep", "SMC", ST.sweep_pdl),
    ("Double Top/Bottom", "SMC", ST.double_bottom),
    ("Engulfing", "Candle", ST.engulf_ema),
    ("Hammer/Star @VWAP", "Candle", ST.hammer_vwap),
    ("Morning/Evening Star", "Candle", ST.morning_star),
    ("3 Soldiers/Crows", "Candle", ST.soldiers),
]


def _load_saved():
    if OUT.exists():
        try:
            data = json.loads(OUT.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("signals"), list):
                with _LOCK:
                    _STATE["signals"] = data["signals"][:MAX_SIGNALS]
                    _STATE["near"] = data.get("near", [])[:200]
                    _STATE["updated_at"] = data.get("updated_at")
        except Exception:
            pass


def _save_saved():
    try:
        M.DATA.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            payload = {"signals": _STATE["signals"][:MAX_SIGNALS], "near": _STATE["near"][:200], "updated_at": _STATE["updated_at"]}
        OUT.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass


def _daily_signals_for(sym, df, fno_set):
    """Evaluate daily TradingView + Swing strategies on the latest bar for both BUY and SELL."""
    if df is None or len(df) < 210:
        return []
    d = df.tail(280)
    o = d["open"].values.astype(float)
    h = d["high"].values.astype(float)
    l = d["low"].values.astype(float)
    c = d["close"].values.astype(float)
    v = d["volume"].values.astype(float)
    n = len(c)
    i = n - 1
    if i < 205 or c[i] <= 0:
        return []

    tr = np.maximum(h - l, np.maximum(np.abs(h - F.shift(c, 1, c[0])), np.abs(l - F.shift(c, 1, c[0]))))
    atr = F.rma(tr, 14)
    if not np.isfinite(atr[i]) or atr[i] <= 0:
        return []

    ema9 = F.ema(c, 9)
    ema20 = F.ema(c, 20)
    ema21 = F.ema(c, 21)
    ema50 = F.ema(c, 50)
    sma50 = pd.Series(c).rolling(50).mean().values
    sma200 = pd.Series(c).rolling(200).mean().values
    vavg20 = pd.Series(v).rolling(20).mean().values
    rvol = float(v[i] / vavg20[i]) if np.isfinite(vavg20[i]) and vavg20[i] > 0 else 1.0

    diff = np.diff(c, prepend=c[0])
    rsi14 = 100 - 100 / (1 + F.rma(np.maximum(diff, 0), 14) / np.maximum(F.rma(np.maximum(-diff, 0), 14), 1e-12))
    rsi2 = 100 - 100 / (1 + F.rma(np.maximum(diff, 0), 2) / np.maximum(F.rma(np.maximum(-diff, 0), 2), 1e-12))
    sk, sd_r = _stoch_rsi_sig(rsi14)
    macd = F.ema(c, 12) - F.ema(c, 26)
    macds = F.ema(macd, 9)
    st_dir, st_line = F.supertrend(h, l, c, F.rma(tr, 10), 3.0)
    tenkan, kijun, span_a, span_b = _ichimoku(h, l, c)

    sma20 = pd.Series(c).rolling(20).mean().values
    sd20 = pd.Series(c).rolling(20).std().values
    bbu, bbl = sma20 + 2 * sd20, sma20 - 2 * sd20
    kcu, kcl = ema20 + 1.5 * atr, ema20 - 1.5 * atr
    squeeze = (bbu < kcu) & (bbl > kcl)

    up_m, dn_m = h - F.shift(h, 1, h[0]), F.shift(l, 1, l[0]) - l
    pdm = np.where((up_m > dn_m) & (up_m > 0), up_m, 0)
    mdm = np.where((dn_m > up_m) & (dn_m > 0), dn_m, 0)
    pdi = 100 * F.rma(pdm, 14) / np.maximum(atr, 1e-12)
    mdi = 100 * F.rma(mdm, 14) / np.maximum(atr, 1e-12)
    adx = F.rma(100 * np.abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12), 14)

    hh20_prev = float(np.max(h[i - 20:i]))
    ll20_prev = float(np.min(l[i - 20:i]))
    hh252_prev = float(np.max(h[max(0, i - 252):i]))
    ll252_prev = float(np.min(l[max(0, i - 252):i]))

    # Previous calendar week high/low
    wk = d.index.isocalendar().week.values
    yr = d.index.isocalendar().year.values
    wk_id = yr * 100 + wk
    cur_wk = wk_id[i]
    prev_wks = wk_id[wk_id < cur_wk]
    pwh = pwl = np.nan
    if len(prev_wks):
        pw_mask = wk_id == prev_wks[-1]
        pwh = float(np.max(h[pw_mask]))
        pwl = float(np.min(l[pw_mask]))

    ts = int(d.index[i].tz_convert("UTC").tz_localize(None).value // 10**9) if d.index.tz is not None else int(d.index[i].value // 10**9)
    bar_str = d.index[i].strftime("%Y-%m-%d")
    chg_pct = round(float((c[i] / c[i - 1] - 1) * 100), 2)
    rsi_val = round(float(rsi14[i]), 1)
    is_fno = sym in fno_set
    a = float(atr[i])
    px = float(c[i])

    hits = []

    def add(side, strat, cat, stop_px):
        if not np.isfinite(stop_px):
            return
        risk = (px - stop_px) if side == "BUY" else (stop_px - px)
        if risk <= 0 or risk / px > 0.20:
            return
        tgt = (px + 2 * risk) if side == "BUY" else (px - 2 * risk)
        hits.append({
            "id": f"{sym}|1d|{side}|{strat}|{ts}",
            "sym": sym, "tf": "1d", "side": side, "strategy": strat, "cat": cat,
            "price": round(px, 2), "stop": round(float(stop_px), 2), "target": round(float(tgt), 2),
            "rsi": rsi_val, "rvol": round(rvol, 2), "chg_pct": chg_pct,
            "fno": is_fno, "bar_ts": ts, "bar_time": bar_str, "status": "ACTIVE",
        })

    # Trend
    if np.isfinite(sma50[i - 1]) and np.isfinite(sma200[i - 1]):
        if sma50[i] > sma200[i] and sma50[i - 1] <= sma200[i - 1]:
            add("BUY", "Golden/Death Cross", "Trend", float(np.min(l[i - 5:i + 1])) - 0.2 * a)
        if sma50[i] < sma200[i] and sma50[i - 1] >= sma200[i - 1]:
            add("SELL", "Golden/Death Cross", "Trend", float(np.max(h[i - 5:i + 1])) + 0.2 * a)
    if ema9[i] > ema21[i] and ema9[i - 1] <= ema21[i - 1]:
        add("BUY", "EMA 9/21 Cross", "Trend", float(np.min(l[i - 5:i + 1])) - 0.1 * a)
    if ema9[i] < ema21[i] and ema9[i - 1] >= ema21[i - 1]:
        add("SELL", "EMA 9/21 Cross", "Trend", float(np.max(h[i - 5:i + 1])) + 0.1 * a)
    if l[i] <= ema20[i] and c[i] > ema20[i] and c[i] > o[i] and ema20[i] > ema50[i]:
        add("BUY", "EMA20 Pullback", "Trend", float(np.min(l[i - 3:i + 1])) - 0.2 * a)
    if h[i] >= ema20[i] and c[i] < ema20[i] and c[i] < o[i] and ema20[i] < ema50[i]:
        add("SELL", "EMA20 Pullback", "Trend", float(np.max(h[i - 3:i + 1])) + 0.2 * a)
    if st_dir[i] > 0 and st_dir[i - 1] < 0:
        add("BUY", "Supertrend Flip", "Trend", float(st_line[i]))
    if st_dir[i] < 0 and st_dir[i - 1] > 0:
        add("SELL", "Supertrend Flip", "Trend", float(st_line[i]))
    if adx[i] > 25 and pdi[i] > mdi[i] and c[i] > ema9[i] and c[i - 1] <= ema9[i - 1]:
        add("BUY", "ADX Strong Trend", "Trend", float(np.min(l[i - 3:i + 1])) - 0.2 * a)
    if adx[i] > 25 and mdi[i] > pdi[i] and c[i] < ema9[i] and c[i - 1] >= ema9[i - 1]:
        add("SELL", "ADX Strong Trend", "Trend", float(np.max(h[i - 3:i + 1])) + 0.2 * a)
    if np.isfinite(span_a[i]) and np.isfinite(span_b[i]) and np.isfinite(span_a[i - 1]) and np.isfinite(span_b[i - 1]):
        ktop, kbot = max(span_a[i], span_b[i]), min(span_a[i], span_b[i])
        ktop_p, kbot_p = max(span_a[i - 1], span_b[i - 1]), min(span_a[i - 1], span_b[i - 1])
        if c[i] > ktop and tenkan[i] > kijun[i] and (c[i - 1] <= ktop_p or tenkan[i - 1] <= kijun[i - 1]):
            add("BUY", "Ichimoku Cloud", "Trend", min(float(kijun[i]), ktop) - 0.1 * a)
        if c[i] < kbot and tenkan[i] < kijun[i] and (c[i - 1] >= kbot_p or tenkan[i - 1] >= kijun[i - 1]):
            add("SELL", "Ichimoku Cloud", "Trend", max(float(kijun[i]), kbot) + 0.1 * a)

    # Momentum
    if rsi14[i] > 30 and rsi14[i - 1] <= 30:
        add("BUY", "RSI Extreme", "Momentum", float(np.min(l[i - 3:i + 1])) - 0.2 * a)
    if rsi14[i] < 70 and rsi14[i - 1] >= 70:
        add("SELL", "RSI Extreme", "Momentum", float(np.max(h[i - 3:i + 1])) + 0.2 * a)
    if _rsi_divergence_bull(l, c, rsi14):
        add("BUY", "RSI Divergence", "Momentum", float(np.min(l[i - 5:i + 1])) - 0.2 * a)
    if _rsi_divergence_bull(-h, -c, 100.0 - rsi14):
        add("SELL", "RSI Divergence", "Momentum", float(np.max(h[i - 5:i + 1])) + 0.2 * a)
    if np.isfinite(sk[i - 1]) and np.isfinite(sd_r[i - 1]):
        if sk[i] > sd_r[i] and sk[i - 1] <= sd_r[i - 1] and sk[i - 1] < 22:
            add("BUY", "Stoch RSI Cross", "Momentum", float(np.min(l[i - 3:i + 1])) - 0.2 * a)
        if sk[i] < sd_r[i] and sk[i - 1] >= sd_r[i - 1] and sk[i - 1] > 78:
            add("SELL", "Stoch RSI Cross", "Momentum", float(np.max(h[i - 3:i + 1])) + 0.2 * a)
    if rsi2[i - 1] < 10 and c[i] > o[i] and c[i] > ema50[i]:
        add("BUY", "RSI2 Dip/Spike", "Momentum", px - 1.5 * a)
    if rsi2[i - 1] > 90 and c[i] < o[i] and c[i] < ema50[i]:
        add("SELL", "RSI2 Dip/Spike", "Momentum", px + 1.5 * a)
    if macd[i] > macds[i] and macd[i - 1] <= macds[i - 1] and c[i] > ema50[i]:
        add("BUY", "MACD Cross", "Momentum", float(np.min(l[i - 5:i + 1])) - 0.1 * a)
    if macd[i] < macds[i] and macd[i - 1] >= macds[i - 1] and c[i] < ema50[i]:
        add("SELL", "MACD Cross", "Momentum", float(np.max(h[i - 5:i + 1])) + 0.1 * a)

    # Breakouts
    if squeeze[i - 1] and c[i] > bbu[i]:
        add("BUY", "BB Squeeze", "Breakout", float(sma20[i]))
    if squeeze[i - 1] and c[i] < bbl[i]:
        add("SELL", "BB Squeeze", "Breakout", float(sma20[i]))
    if c[i] > hh20_prev and c[i - 1] <= hh20_prev:
        add("BUY", "Donchian 20", "Breakout", float(np.min(l[i - 5:i + 1])) - 0.1 * a)
    if c[i] < ll20_prev and c[i - 1] >= ll20_prev:
        add("SELL", "Donchian 20", "Breakout", float(np.max(h[i - 5:i + 1])) + 0.1 * a)
    if np.isfinite(pwh) and c[i] > pwh and c[i - 1] <= pwh:
        add("BUY", "PWH/PWL Break", "Breakout", float(np.min(l[i - 3:i + 1])) - 0.2 * a)
    if np.isfinite(pwl) and c[i] < pwl and c[i - 1] >= pwl:
        add("SELL", "PWH/PWL Break", "Breakout", float(np.max(h[i - 3:i + 1])) + 0.2 * a)
    if c[i] > hh252_prev and c[i - 1] <= hh252_prev:
        add("BUY", "52W High/Low", "Breakout", px - 1.5 * a)
    if c[i] < ll252_prev and c[i - 1] >= ll252_prev:
        add("SELL", "52W High/Low", "Breakout", px + 1.5 * a)

    hh10, ll10 = float(np.max(h[i - 10:i])), float(np.min(l[i - 10:i]))
    if c[i] > sma200[i] and sma50[i] > sma200[i] and c[i] >= 0.92 * hh252_prev and (hh10 - ll10) < 3.6 * a and c[i] > hh10 and rvol >= 1.3:
        add("BUY", "VCP Tightening", "Breakout", ll10 - 0.3 * a)

    # Volume & Candle
    if rvol >= 2.0 and chg_pct >= 1.5 and c[i] > o[i]:
        add("BUY", "Volume Spike", "Volume", float(l[i]) - 0.1 * a)
    if rvol >= 2.0 and chg_pct <= -1.5 and c[i] < o[i]:
        add("SELL", "Volume Spike", "Volume", float(h[i]) + 0.1 * a)
    body = abs(c[i] - o[i])
    rng = max(h[i] - l[i], 1e-12)
    if c[i] > o[i] and c[i - 1] < o[i - 1] and c[i] >= o[i - 1] and o[i] <= c[i - 1] and body > 0.5 * rng:
        add("BUY", "Engulfing", "Candle", min(float(l[i]), float(l[i - 1])) - 0.1 * a)
    if c[i] < o[i] and c[i - 1] > o[i - 1] and c[i] <= o[i - 1] and o[i] >= c[i - 1] and body > 0.5 * rng:
        add("SELL", "Engulfing", "Candle", max(float(h[i]), float(h[i - 1])) + 0.1 * a)

    return hits


def _intraday_signals_for(sym, df, daily, tf, tf_min, fno_set):
    """Run all intraday + SMC strategies on the latest bar for both BUY and SELL."""
    if df is None or len(df) < 80:
        return []
    df_tail = df.tail(900)
    daily_tail = daily.tail(120) if daily is not None and len(daily) > 60 else None
    is_fno = sym in fno_set
    hits = []

    for side, sign, df_use, d_use in (
        ("BUY", 1, df_tail, daily_tail),
        ("SELL", -1, F.mirror(df_tail), F.mirror(daily_tail) if daily_tail is not None else None),
    ):
        try:
            f = F.build(df_use, d_use, tf_min=tf_min, sign=sign)
        except Exception:
            continue
        n = f["n"]
        if n < 30:
            continue
        i = n - 1
        px = float(df_tail["close"].iloc[-1])
        if px <= 0 or not np.isfinite(f["atr"][i]):
            continue
        rsi_val = round(float(f["rsi"][i]), 1) if np.isfinite(f["rsi"][i]) else None
        rvol = round(float(f["rvol"][i]), 2) if np.isfinite(f["rvol"][i]) else 1.0
        chg_pct = round(float(f["chg"][i] * sign), 2) if np.isfinite(f["chg"][i]) else 0.0
        ts = int(f["ts"][i])
        bar_str = df_tail.index[i].strftime("%Y-%m-%d %H:%M")

        for name, cat, fn in INTRADAY_STRATS:
            try:
                sig, stop_arr = fn(f)
                if not bool(sig[i]):
                    continue
                st_raw = float(stop_arr[i])
                if not np.isfinite(st_raw):
                    continue
                stop_px = st_raw if sign == 1 else -st_raw
                risk = (px - stop_px) if side == "BUY" else (stop_px - px)
                if risk <= 0 or risk / px > 0.12:
                    continue
                tgt = (px + 2 * risk) if side == "BUY" else (px - 2 * risk)
                hits.append({
                    "id": f"{sym}|{tf}|{side}|{name}|{ts}",
                    "sym": sym, "tf": tf, "side": side, "strategy": name, "cat": cat,
                    "price": round(px, 2), "stop": round(float(stop_px), 2), "target": round(float(tgt), 2),
                    "rsi": rsi_val, "rvol": rvol, "chg_pct": chg_pct,
                    "fno": is_fno, "bar_ts": ts, "bar_time": bar_str, "status": "ACTIVE",
                })
            except Exception:
                continue
    return hits


_ENTRY_BUCKETS = [
    (555, 570, "09:15–09:30"),
    (570, 600, "After 09:30"),
    (600, 630, "After 10:00"),
    (630, 690, "After 10:30"),
    (690, 795, "After 11:30"),
    (795, 870, "After 13:15"),
    (870, 920, "After 14:30"),
]


def _best_entry_times(df5):
    """Project best intraday entry window per side from 60-day 5m bars."""
    if df5 is None or len(df5) < 120:
        return {}
    try:
        idx = df5.index.tz_convert(M.IST) if df5.index.tz is not None else df5.index
        c = df5["close"].to_numpy(dtype=float)
        mins = idx.hour * 60 + idx.minute
        dates = idx.date
        eod_map = {}
        for dt, px in zip(dates, c):
            eod_map[dt] = px
        eod = np.array([eod_map[dt] for dt in dates], dtype=float)
        fwd = np.where(c > 0, (eod - c) / c, 0.0)
        out = {}
        for side, sgn in (("BUY", 1.0), ("SELL", -1.0)):
            best_lbl, best_score, best_wr = None, -1e9, 0
            for lo, hi, lbl in _ENTRY_BUCKETS:
                mask = (mins >= lo) & (mins < hi)
                if not np.any(mask):
                    continue
                b_dates = dates[mask]
                b_vals = fwd[mask] * sgn
                _, first_idx = np.unique(b_dates, return_index=True)
                vals = b_vals[first_idx]
                if len(vals) < 10:
                    continue
                wr = float(np.mean(vals > 0))
                avg = float(np.mean(vals))
                score = wr * 0.5 + avg * 100.0
                if score > best_score:
                    best_score = score
                    best_lbl = lbl
                    best_wr = int(round(wr * 100))
            if best_lbl:
                out[side] = f"{best_lbl} ({best_wr}%)"
        return out
    except Exception:
        return {}


def _resample(df5, rule):
    if df5 is None or len(df5) < 60:
        return None
    return df5.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    ).dropna(subset=["open", "high", "low", "close"])


def _update_outcomes(signals, daily_map, bar5_map):
    """Check subsequent bars for ACTIVE signals to mark TARGET HIT (+2R) or STOP HIT (-1R)."""
    for s in signals:
        if s.get("status", "ACTIVE") != "ACTIVE":
            continue
        sym, tf, bar_ts = s["sym"], s["tf"], s.get("bar_ts", 0)
        df = daily_map.get(sym) if tf == "1d" else bar5_map.get(sym)
        if df is None or len(df) == 0:
            continue
        ts_arr = (df.index.tz_convert("UTC").tz_localize(None).values.astype("datetime64[s]").astype("int64")
                  if df.index.tz is not None else df.index.values.astype("datetime64[s]").astype("int64"))
        after = df[ts_arr > bar_ts]
        if len(after) == 0:
            continue
        hi = after["high"].values.astype(float)
        lo = after["low"].values.astype(float)
        stop_px, tgt_px = float(s["stop"]), float(s["target"])
        if s["side"] == "BUY":
            for h_v, l_v in zip(hi, lo):
                if l_v <= stop_px:
                    s["status"] = "STOP HIT"
                    break
                if h_v >= tgt_px:
                    s["status"] = "TARGET HIT"
                    break
        else:
            for h_v, l_v in zip(hi, lo):
                if h_v >= stop_px:
                    s["status"] = "STOP HIT"
                    break
                if l_v <= tgt_px:
                    s["status"] = "TARGET HIT"
                    break


def _daily_near_for(sym, df, fno_set):
    """Find daily setups that are right near a breakout/breakdown trigger."""
    if df is None or len(df) < 210:
        return []
    d = df.tail(265)
    h = d["high"].values.astype(float)
    l = d["low"].values.astype(float)
    c = d["close"].values.astype(float)
    v = d["volume"].values.astype(float)
    i = len(c) - 1
    if i < 205 or c[i] <= 0:
        return []

    tr = np.maximum(h - l, np.maximum(np.abs(h - F.shift(c, 1, c[0])), np.abs(l - F.shift(c, 1, c[0]))))
    atr = F.rma(tr, 14)
    a = float(atr[i])
    if not np.isfinite(a) or a <= 0:
        return []
    px = float(c[i])
    sma20 = pd.Series(c).rolling(20).mean().values
    sd20 = pd.Series(c).rolling(20).std().values
    sma50 = pd.Series(c).rolling(50).mean().values
    sma200 = pd.Series(c).rolling(200).mean().values
    ema20 = F.ema(c, 20)
    vavg20 = pd.Series(v).rolling(20).mean().values
    rvol = round(float(v[i] / vavg20[i]), 2) if np.isfinite(vavg20[i]) and vavg20[i] > 0 else 1.0
    diff = np.diff(c, prepend=c[0])
    rsi14 = 100 - 100 / (1 + F.rma(np.maximum(diff, 0), 14) / np.maximum(F.rma(np.maximum(-diff, 0), 14), 1e-12))
    rsi_val = round(float(rsi14[i]), 1)
    chg_pct = round(float((c[i] / c[i - 1] - 1) * 100), 2)
    bar_str = d.index[i].strftime("%Y-%m-%d")
    is_fno = sym in fno_set

    hh10, ll10 = float(np.max(h[i - 9:i + 1])), float(np.min(l[i - 9:i + 1]))
    hh20, ll20 = float(np.max(h[i - 19:i + 1])), float(np.min(l[i - 19:i + 1]))
    hh252, ll252 = float(np.max(h[max(0, i - 251):i + 1])), float(np.min(l[max(0, i - 251):i + 1]))
    squeeze_now = bool((sma20[i] + 2 * sd20[i] < ema20[i] + 1.5 * a) and (sma20[i] - 2 * sd20[i] > ema20[i] - 1.5 * a))

    out = []

    def add(side, name, trig, stop_px, dist):
        risk = (trig - stop_px) if side == "BUY" else (stop_px - trig)
        if risk <= 0 or risk / trig > 0.15:
            return
        tgt = (trig + 2 * risk) if side == "BUY" else (trig - 2 * risk)
        out.append({
            "sym": sym, "tf": "1d", "side": side,
            "strategy": f"{name} ({dist:.2f}% away · Trig {trig:.2f})",
            "cat": "NEAR", "price": round(px, 2), "trigger": round(trig, 2),
            "stop": round(float(stop_px), 2), "target": round(float(tgt), 2),
            "dist_pct": round(dist, 2), "rsi": rsi_val, "rvol": rvol,
            "chg_pct": chg_pct, "fno": is_fno, "bar_time": bar_str, "status": "NEAR",
        })

    # VCP Tightening near 10D high
    if c[i] > sma200[i] and sma50[i] > sma200[i] and px >= 0.92 * hh252 and (hh10 - ll10) < 3.8 * a:
        dist = (hh10 - px) / px * 100
        if 0.01 < dist <= 2.0:
            add("BUY", "Near VCP High", hh10 + 0.05, ll10 - 0.3 * a, dist)

    # Near 20-Day Donchian High / Low
    d_hi = (hh20 - px) / px * 100
    if 0.01 < d_hi <= 1.2:
        add("BUY", "Near 20D High", hh20 + 0.05, float(np.min(l[i - 5:i + 1])) - 0.1 * a, d_hi)
    d_lo = (px - ll20) / px * 100
    if 0.01 < d_lo <= 1.2:
        add("SELL", "Near 20D Low", ll20 - 0.05, float(np.max(h[i - 5:i + 1])) + 0.1 * a, d_lo)

    # Near 52-Week High / Low
    d_52h = (hh252 - px) / px * 100
    if 0.01 < d_52h <= 1.8:
        add("BUY", "Near 52W High", hh252 + 0.05, px - 1.5 * a, d_52h)
    d_52l = (px - ll252) / px * 100
    if 0.01 < d_52l <= 1.8:
        add("SELL", "Near 52W Low", ll252 - 0.05, px + 1.5 * a, d_52l)

    # BB Squeeze coiling
    if squeeze_now and np.isfinite(sma20[i]) and np.isfinite(sd20[i]):
        if px >= sma20[i]:
            trig = float(sma20[i] + 2 * sd20[i])
            add("BUY", "BB Squeeze Coiling", trig, float(sma20[i]), max(0.05, (trig - px) / px * 100))
        else:
            trig = float(sma20[i] - 2 * sd20[i])
            add("SELL", "BB Squeeze Coiling", trig, float(sma20[i]), max(0.05, (px - trig) / px * 100))

    return out


def _intraday_near_for(sym, df, tf, fno_set):
    """Find intraday setups within 0.5% of PDH/PDL or ORB15."""
    if df is None or len(df) < 40:
        return []
    d = df.tail(160)
    h = d["high"].values.astype(float)
    l = d["low"].values.astype(float)
    c = d["close"].values.astype(float)
    v = d["volume"].values.astype(float)
    i = len(c) - 1
    px = float(c[i])
    if px <= 0:
        return []
    tr = np.maximum(h - l, np.maximum(np.abs(h - F.shift(c, 1, c[0])), np.abs(l - F.shift(c, 1, c[0]))))
    a = float(F.rma(tr, 14)[i])
    if not np.isfinite(a) or a <= 0:
        return []
    dates = d.index.date
    today = dates[i]
    prev_mask = dates < today
    today_mask = dates == today
    if not np.any(prev_mask) or np.sum(today_mask) < 4:
        return []
    prev_dates = np.unique(dates[prev_mask])
    last_prev = dates == prev_dates[-1]
    pdh, pdl, pdc = float(np.max(h[last_prev])), float(np.min(l[last_prev])), float(c[last_prev][-1])
    nb15 = 3 if tf == "5m" else 1
    or15h = float(np.max(h[today_mask][:nb15]))
    or15l = float(np.min(l[today_mask][:nb15]))
    bar_str = d.index[i].strftime("%Y-%m-%d %H:%M")
    chg_pct = round((px / pdc - 1) * 100, 2) if pdc > 0 else 0.0
    vavg = np.mean(v[max(0, i - 20):i]) if i > 5 else 1.0
    rvol = round(float(v[i] / vavg), 2) if vavg > 0 else 1.0
    is_fno = sym in fno_set

    out = []

    def add(side, name, trig, stop_px, dist):
        risk = (trig - stop_px) if side == "BUY" else (stop_px - trig)
        if risk <= 0 or risk / trig > 0.08:
            return
        tgt = (trig + 2 * risk) if side == "BUY" else (trig - 2 * risk)
        out.append({
            "sym": sym, "tf": tf, "side": side,
            "strategy": f"{name} ({dist:.2f}% away · Trig {trig:.2f})",
            "cat": "NEAR", "price": round(px, 2), "trigger": round(trig, 2),
            "stop": round(float(stop_px), 2), "target": round(float(tgt), 2),
            "dist_pct": round(dist, 2), "rsi": None, "rvol": rvol,
            "chg_pct": chg_pct, "fno": is_fno, "bar_time": bar_str, "status": "NEAR",
        })

    if 0.01 < (pdh - px) / px * 100 <= 0.55:
        add("BUY", "Near PDH Break", pdh, px - 1.2 * a, (pdh - px) / px * 100)
    if 0.01 < (px - pdl) / px * 100 <= 0.55:
        add("SELL", "Near PDL Break", pdl, px + 1.2 * a, (px - pdl) / px * 100)
    if 0.01 < (or15h - px) / px * 100 <= 0.45:
        add("BUY", "Near ORB 15m", or15h, (or15h + or15l) / 2, (or15h - px) / px * 100)
    if 0.01 < (px - or15l) / px * 100 <= 0.45:
        add("SELL", "Near ORB 15m", or15l, (or15h + or15l) / 2, (px - or15l) / px * 100)
    return out


BOOTSTRAP_FNO = [
    "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL", "ITC",
    "LT", "AXISBANK", "KOTAKBANK", "BAJFINANCE", "MARUTI", "SUNPHARMA", "TITAN",
    "TATASTEEL", "ADANIENT", "ADANIPORTS", "WIPRO", "HCLTECH", "NTPC", "POWERGRID",
    "ONGC", "COALINDIA", "JSWSTEEL", "HINDALCO", "ASIANPAINT", "ULTRACEMCO", "M&M",
    "TRENT", "BEL", "HAL", "BHEL", "DLF", "JIOFIN", "INDUSINDBK", "TECHM", "CIPLA",
    "DRREDDY", "BAJAJ-AUTO", "EICHERMOT", "BPCL", "IOC", "GRASIM", "DIVISLAB",
    "APOLLOHOSP", "BANKBARODA", "PNB", "CANBK", "TATAPOWER",
]


def scan_once(log=None):
    """Scan cached 1d and 5m/15m bars, appending any newly triggered BUY/SELL trades."""
    with _LOCK:
        if _STATE["scanning"]:
            return False
        _STATE["scanning"] = True
    def _prog(phase, done, total):
        pct = int(round(done / total * 100)) if total > 0 else 0
        with _LOCK:
            _STATE["scan_phase"] = phase
            _STATE["scan_done"] = done
            _STATE["scan_total"] = total
            _STATE["scan_pct"] = min(100, max(0, pct))

    t0 = time.time()
    new_hits = []
    near_hits = []
    n1d = n5m = 0
    try:
        try:
            fno_list = M.fno_stocks() if hasattr(M, "fno_stocks") else []
        except Exception:
            fno_list = []
        fno_set = set(fno_list) if fno_list else set(BOOTSTRAP_FNO)
        syms_1d = [p.stem for p in sorted((B.ROOT / "1d").glob("*.pkl")) if p.stem not in S.SKIP]
        if len(syms_1d) < 10:
            if log:
                log("screener: bootstrapping 1d & 5m bars for top 50 F&O stocks (fresh data dir)...")
            for idx, sym in enumerate(BOOTSTRAP_FNO, 1):
                _prog("Downloading F&O bars", idx, len(BOOTSTRAP_FNO))
                try:
                    d1 = B.download(sym, "1d")
                    if d1 is not None and len(d1) > 0:
                        B.save(sym, "1d", d1)
                    d5 = B.download(sym, "5m")
                    if d5 is not None and len(d5) > 0:
                        B.save(sym, "5m", d5)
                except Exception:
                    pass
            syms_1d = [p.stem for p in sorted((B.ROOT / "1d").glob("*.pkl")) if p.stem not in S.SKIP]
        daily_map = {}
        for idx, sym in enumerate(syms_1d, 1):
            if idx == 1 or idx % 5 == 0 or idx == len(syms_1d):
                _prog("Scanning daily (1d)", idx, len(syms_1d))
            d = B.load(sym, "1d")
            if d is not None and len(d) > 0:
                d = d[d.volume > 0]
                d = d[~d.index.duplicated(keep="last")]
                daily_map[sym] = d
                new_hits.extend(_daily_signals_for(sym, d, fno_set))
                near_hits.extend(_daily_near_for(sym, d, fno_set))
                n1d += 1

        syms_5m = [p.stem for p in sorted((B.ROOT / "5m").glob("*.pkl")) if p.stem not in B.INDICES]
        if fno_list:
            syms_5m = [s for s in syms_5m if s in fno_set]
        syms_5m = syms_5m[:230]
        bar5_map = {}
        best_times_map = {}
        for idx, sym in enumerate(syms_5m, 1):
            if idx == 1 or idx % 3 == 0 or idx == len(syms_5m):
                _prog("Scanning intraday (15m/30m/1h)", idx, len(syms_5m))
            df5 = B.load(sym, "5m")
            if df5 is None or len(df5) < 80:
                continue
            df5 = df5[~df5.index.duplicated(keep="last")].sort_index()
            bar5_map[sym] = df5.tail(400)
            bt = _best_entry_times(df5)
            if bt:
                best_times_map[sym] = bt
            d = daily_map.get(sym)
            for tf_name, rule, tf_min in (("15m", "15min", 15), ("30m", "30min", 30), ("1h", "60min", 60)):
                dfr = _resample(df5, rule)
                if dfr is not None:
                    new_hits.extend(_intraday_signals_for(sym, dfr, d, tf_name, tf_min, fno_set))
                    near_hits.extend(_intraday_near_for(sym, dfr, tf_name, fno_set))
            n5m += 1

        now_str = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
        added_buys = []
        with _LOCK:
            had_prior = bool(_STATE["signals"])
            existing = {x["id"]: x for x in _STATE["signals"] if x.get("tf") != "5m"}
            added = 0
            for h in new_hits:
                if h["id"] not in existing:
                    h["detected_at"] = now_str
                    existing[h["id"]] = h
                    added += 1
                    if h.get("side") == "BUY":
                        added_buys.append(h)
            merged = sorted(existing.values(), key=lambda x: (x.get("bar_ts", 0), x.get("sym", "")), reverse=True)[:MAX_SIGNALS]
            _update_outcomes(merged, daily_map, bar5_map)
            _STATE["signals"] = merged
            near_snap = sorted(near_hits, key=lambda x: x.get("dist_pct", 99))[:200]
            _STATE["near"] = near_snap
            if best_times_map:
                _STATE["best_times"] = best_times_map
            _STATE["updated_at"] = now_str
            _STATE["scan_secs"] = round(time.time() - t0, 1)
            _STATE["scanned_1d"] = n1d
            _STATE["scanned_intraday"] = n5m
        _save_saved()
        try:
            t10_b, t10_s = _top10_combos(merged)
            AUDIT.save_snapshot(merged, top10=t10_b + t10_s, near=near_snap)
        except Exception as e:
            if log:
                log(f"audit snapshot error: {e}")
        if had_prior and added_buys:
            _notify_whatsapp_buys(added_buys, merged, log=log)
        if log:
            log(f"screener: scanned {n1d} 1d + {n5m} 5m/15m in {_STATE['scan_secs']}s (+{added} new signals, total {len(_STATE['signals'])})")
        return True
    finally:
        with _LOCK:
            _STATE["scanning"] = False


def _top10_combos(sigs, tf="ALL", side="ALL", fno=False, search=""):
    """Score combinations of strategies per (sym, side) and pick Top 10 BUY & Top 10 SELL."""
    q = search.strip().upper()
    groups = {}
    for s in sigs:
        if tf != "ALL" and s["tf"] != tf:
            continue
        if side != "ALL" and s["side"] != side:
            continue
        if fno and not s.get("fno"):
            continue
        if q and q not in s["sym"]:
            continue
        groups.setdefault((s["sym"], s["side"]), []).append(s)

    ranked = {"BUY": [], "SELL": []}
    for (sym, sd), items in groups.items():
        # Sort newest first so latest signal provides entry/stop/target/price
        items_sorted = sorted(items, key=lambda x: x.get("bar_ts", 0), reverse=True)
        lead = items_sorted[0]
        strats = list(dict.fromkeys(x["strategy"] for x in items_sorted))
        cats = list(dict.fromkeys(x["cat"] for x in items_sorted))
        tfs = list(dict.fromkeys(x["tf"] for x in items_sorted))
        rvol = max((x.get("rvol") or 0) for x in items_sorted)
        active = any(x.get("status", "ACTIVE") == "ACTIVE" for x in items_sorted)

        # Combination score: rewards multiple strategies, multi-category & multi-TF agreement, volume, liquidity
        score = (
            len(strats) * 25
            + (15 if len(tfs) >= 2 else 0)
            + (15 if len(cats) >= 2 else 0)
            + (10 if rvol >= 1.5 else 0)
            + (5 if lead.get("fno") else 0)
            + (10 if active else 0)
        )
        ranked[sd].append({
            **lead,
            "score": score,
            "strat_count": len(strats),
            "strategy": f"{len(strats)}x Combo: " + " + ".join(strats[:4]) + (f" (+{len(strats)-4})" if len(strats) > 4 else ""),
            "strategies": strats,
            "categories": cats,
            "tfs": tfs,
            "cat": f"{len(cats)} Cats",
        })

    for sd in ("BUY", "SELL"):
        ranked[sd].sort(key=lambda x: (x["score"], x["strat_count"], x.get("bar_ts", 0)), reverse=True)
        ranked[sd] = ranked[sd][:10]
        for idx, item in enumerate(ranked[sd], 1):
            item["rank"] = idx
    return ranked["BUY"], ranked["SELL"]


def query(tf="ALL", side="ALL", cat="ALL", strat="ALL", fno=False, search=""):
    with _LOCK:
        sigs = list(_STATE["signals"])
        near_list = list(_STATE["near"])
        best_times = dict(_STATE.get("best_times") or {})
        meta = {
            "updated_at": _STATE["updated_at"],
            "scanning": _STATE["scanning"],
            "scan_phase": _STATE["scan_phase"],
            "scan_done": _STATE["scan_done"],
            "scan_total": _STATE["scan_total"],
            "scan_pct": _STATE["scan_pct"],
            "scan_secs": _STATE["scan_secs"],
            "scanned_1d": _STATE["scanned_1d"],
            "scanned_intraday": _STATE["scanned_intraday"],
        }
    top10_buy, top10_sell = _top10_combos(sigs, tf=tf, side=side, fno=fno, search=search)

    q = search.strip().upper()
    if cat == "COMBO":
        filtered = top10_buy + top10_sell
        buy_list = top10_buy
        sell_list = top10_sell
    elif cat == "NEAR":
        filtered = []
        for s in near_list:
            if tf != "ALL" and s["tf"] != tf:
                continue
            if side != "ALL" and s["side"] != side:
                continue
            if fno and not s.get("fno"):
                continue
            if q and q not in s["sym"]:
                continue
            filtered.append(s)
        buy_list = [x for x in filtered if x["side"] == "BUY"]
        sell_list = [x for x in filtered if x["side"] == "SELL"]
    else:
        filtered = []
        for s in sigs:
            if tf != "ALL" and s["tf"] != tf:
                continue
            if side != "ALL" and s["side"] != side:
                continue
            if cat != "ALL" and s["cat"] != cat:
                continue
            if strat != "ALL" and s["strategy"] != strat:
                continue
            if fno and not s.get("fno"):
                continue
            if q and q not in s["sym"]:
                continue
            filtered.append(s)

        buy_list = [x for x in filtered if x["side"] == "BUY"]
        sell_list = [x for x in filtered if x["side"] == "SELL"]

    wins = sum(1 for x in filtered if x.get("status") == "TARGET HIT")
    losses = sum(1 for x in filtered if x.get("status") == "STOP HIT")
    closed = wins + losses
    win_rate = round(wins / closed * 100, 1) if closed else None

    conf_map = {}
    for x in filtered:
        key = (x["sym"], x["side"], x["tf"])
        c = conf_map.setdefault(key, {"sym": x["sym"], "side": x["side"], "tf": x["tf"], "price": x["price"],
                                      "chg_pct": x["chg_pct"], "strategies": [], "bar_time": x["bar_time"]})
        if x["strategy"] not in c["strategies"]:
            c["strategies"].append(x["strategy"])
    confluence = sorted([v for v in conf_map.values() if len(v["strategies"]) >= 2],
                        key=lambda v: len(v["strategies"]), reverse=True)[:30]

    def _ltp(sym, cache):
        if sym in cache:
            return cache[sym]
        val = None
        try:
            t = AN.TICKS.get(sym)
            if t and t.get("ltp"):
                val = float(t["ltp"])
        except Exception:
            pass
        if val is None:
            try:
                st = SX_LIVE.price(sym)
                if st and st.get("ltp"):
                    val = float(st["ltp"])
            except Exception:
                pass
        if val is None:
            try:
                m = (SM_FEED.STATE.get("meta") or {}).get(sym)
                if m and m.get("ltp"):
                    val = float(m["ltp"])
            except Exception:
                pass
        cache[sym] = val
        return val

    ltp_cache = {}
    def _with_ltp(rows):
        out = []
        for x in rows:
            px = _ltp(x["sym"], ltp_cache)
            bt = x.get("best_time") or (best_times.get(x["sym"]) or {}).get(x["side"])
            out.append({**x, "ltp": round(px, 2) if px else x["price"], "best_time": bt})
        return out

    return {
        **meta,
        "market_open": M.is_open(),
        "market_status": M.market_status(),
        "total": len(filtered),
        "buy_count": len(buy_list),
        "sell_count": len(sell_list),
        "win_rate": win_rate,
        "closed_count": closed,
        "wins": wins,
        "losses": losses,
        "buy_list": _with_ltp(buy_list[:200]),
        "sell_list": _with_ltp(sell_list[:200]),
        "top10_buy": top10_buy,
        "top10_sell": top10_sell,
        "confluence": confluence,
        "catalog": CATALOG,
    }


def clear():
    with _LOCK:
        _STATE["signals"] = []
    _save_saved()
    return {"ok": True}


# ----------------------------------------------------------------------------- WhatsApp (CallMeBot) alerts
def _load_wa():
    default = {"enabled": False, "phone": "", "apikey": "", "mode": "confluence",
               "tfs": ["15m", "30m", "1h", "1d"], "fno_only": False, "last_sent": None, "last_error": None}
    if WA_CFG.exists():
        try:
            d = json.loads(WA_CFG.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                default.update(d)
        except Exception:
            pass
    return default


def _save_wa(cfg):
    M.DATA.mkdir(parents=True, exist_ok=True)
    WA_CFG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def get_whatsapp_status():
    cfg = _load_wa()
    key = cfg.get("apikey") or ""
    masked = ("*" * max(0, len(key) - 4) + key[-4:]) if key else ""
    return {
        "enabled": bool(cfg.get("enabled")),
        "phone": cfg.get("phone", ""),
        "has_key": bool(key),
        "apikey_masked": masked,
        "mode": cfg.get("mode", "confluence"),
        "tfs": cfg.get("tfs", ["5m", "15m", "1d"]),
        "fno_only": bool(cfg.get("fno_only")),
        "last_sent": cfg.get("last_sent"),
        "last_error": cfg.get("last_error"),
    }


def save_whatsapp(body):
    cfg = _load_wa()
    if "phone" in body:
        cfg["phone"] = str(body["phone"]).strip().replace(" ", "")
    if "apikey" in body and str(body["apikey"]).strip():
        cfg["apikey"] = str(body["apikey"]).strip()
    if "enabled" in body:
        cfg["enabled"] = bool(body["enabled"])
    if "mode" in body and body["mode"] in ("confluence", "all"):
        cfg["mode"] = body["mode"]
    if "tfs" in body and isinstance(body["tfs"], list):
        cfg["tfs"] = [t for t in body["tfs"] if t in ("15m", "30m", "1h", "1d")] or ["15m", "30m", "1h", "1d"]
    if "fno_only" in body:
        cfg["fno_only"] = bool(body["fno_only"])
    _save_wa(cfg)
    return {"ok": True, **get_whatsapp_status()}


def _send_whatsapp(text, phone, apikey):
    p = urllib.parse.quote(phone.strip())
    k = urllib.parse.quote(apikey.strip())
    t = urllib.parse.quote(text)
    url = f"https://api.callmebot.com/whatsapp.php?phone={p}&text={t}&apikey={k}"
    req = urllib.request.Request(url, headers={"User-Agent": "MarketLab/1.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        body = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400 or "error" in body.lower():
            raise RuntimeError(body[:160] or f"HTTP {resp.status}")
        return body


def test_whatsapp(body=None):
    cfg = _load_wa()
    if body:
        save_whatsapp(body)
        cfg = _load_wa()
    phone, apikey = cfg.get("phone", ""), cfg.get("apikey", "")
    if not phone or not apikey:
        raise ValueError("Enter both your WhatsApp phone number (with country code) and CallMeBot API key.")
    now_str = pd.Timestamp.now(tz=M.IST).strftime("%H:%M:%S IST")
    _send_whatsapp(f"Market Lab test alert ({now_str}): WhatsApp BUY signal notifications are connected.", phone, apikey)
    cfg["last_sent"] = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
    cfg["last_error"] = None
    _save_wa(cfg)
    return {"ok": True, **get_whatsapp_status()}


def _notify_whatsapp_buys(added_buys, all_signals, log=None):
    cfg = _load_wa()
    if not cfg.get("enabled") or not cfg.get("phone") or not cfg.get("apikey"):
        return
    tfs = set(cfg.get("tfs") or ["15m", "30m", "1h", "1d"])
    fno_only = bool(cfg.get("fno_only"))
    cand = [x for x in added_buys if x["tf"] in tfs and (not fno_only or x.get("fno"))]
    if not cand:
        return

    lines = []
    if cfg.get("mode", "confluence") == "confluence":
        # Group new BUY signals with all BUY signals on the same (sym, tf, bar_ts)
        by_key = {}
        for s in all_signals:
            if s.get("side") == "BUY" and s.get("tf") in tfs:
                by_key.setdefault((s["sym"], s["tf"], s.get("bar_ts")), []).append(s)
        seen = set()
        for h in cand:
            key = (h["sym"], h["tf"], h.get("bar_ts"))
            if key in seen:
                continue
            seen.add(key)
            grp = by_key.get(key, [h])
            if len(grp) >= 2:
                strats = " + ".join(dict.fromkeys(g["strategy"] for g in grp))
                lines.append(f"• {h['sym']} ({h['tf']}) [{len(grp)} strats: {strats}] @ {h['price']} | SL {h['stop']} | Tgt {h['target']}")
    else:
        for h in cand:
            lines.append(f"• {h['sym']} ({h['tf']}) · {h['strategy']} @ {h['price']} | SL {h['stop']} | Tgt {h['target']}")

    if not lines:
        return
    extra = len(lines) - 8
    msg = "Market Lab BUY Alerts:\n" + "\n".join(lines[:8])
    if extra > 0:
        msg += f"\n...and {extra} more in Screener."
    try:
        _send_whatsapp(msg, cfg["phone"], cfg["apikey"])
        cfg["last_sent"] = pd.Timestamp.now(tz=M.IST).strftime("%Y-%m-%d %H:%M:%S")
        cfg["last_error"] = None
        if log:
            log(f"whatsapp: sent {min(len(lines), 8)} BUY alert(s)")
    except Exception as e:
        cfg["last_error"] = str(e)[:140]
        if log:
            log(f"whatsapp error: {e}")
    _save_wa(cfg)


# ----------------------------------------------------------------------------- Direct AI API (Gemini / OpenAI)
AI_CFG = M.DATA / "ai_settings.json"


def _load_ai():
    import os
    default = {"provider": "gemini", "model": "gemini-3.5-flash-lite", "gemini_key": ""}
    if AI_CFG.exists():
        try:
            d = json.loads(AI_CFG.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                default.update(d)
        except Exception:
            pass
    if not default.get("gemini_key"):
        default["gemini_key"] = os.environ.get("GEMINI_API_KEY", "").strip()
    return default


def _save_ai(cfg):
    try:
        AI_CFG.parent.mkdir(parents=True, exist_ok=True)
        AI_CFG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_ai_status():
    cfg = _load_ai()
    return {
        "provider": "gemini",
        "model": cfg.get("model", "gemini-3.5-flash-lite"),
        "has_gemini_key": bool(cfg.get("gemini_key")),
    }


def save_ai_settings(body):
    cfg = _load_ai()
    cfg["provider"] = "gemini"
    if body.get("model"):
        cfg["model"] = str(body["model"]).strip()
    if body.get("gemini_key"):
        cfg["gemini_key"] = str(body["gemini_key"]).strip()
    _save_ai(cfg)
    return {"ok": True, **get_ai_status()}


def analyze_ai(body):
    cfg = _load_ai()
    model = str(body.get("model") or cfg.get("model") or "gemini-3.5-flash-lite").strip()
    key = cfg.get("gemini_key")
    if not key:
        return {"ok": False, "needs_key": True, "provider": "gemini", "error": "No Gemini API key configured yet."}

    sym = str(body.get("sym") or "").upper().strip()
    if not sym:
        raise ValueError("Symbol is required.")

    # Enrich with local company research if available
    res_block = ""
    try:
        from . import research as RS
        r = RS.report(sym, fresh=False)
        if isinstance(r, dict) and not r.get("error"):
            sw = r.get("swot") or {}
            tech = r.get("tech") or {}
            res_block = (
                f"\nCompany Fundamentals:\n"
                f"Name: {r.get('name') or sym} | Sector: {r.get('sector') or '-'} | Industry: {r.get('industry') or '-'}\n"
                f"Fundamental Score: {r.get('total') or '-'}/100 ({r.get('grade') or '-'}) | MCap: ₹{r.get('mcap_cr') or '-'} cr | P/E: {r.get('pe') or '-'} (Sector: {r.get('sector_pe') or '-'})\n"
                f"52W Range: ₹{r.get('low52') or '-'} – ₹{r.get('high52') or '-'} | Delivery %: {r.get('delivery') or '-'}% | 1Y Return: {tech.get('ret1y') or '-'}%\n"
                f"Strengths: {'; '.join((sw.get('Strengths') or [])[:3]) or '-'}\n"
                f"Weaknesses: {'; '.join((sw.get('Weaknesses') or [])[:3]) or '-'}\n"
            )
    except Exception:
        pass

    prompt = (
        f"You are an expert NSE equity & intraday technical analyst. Analyze this BUY setup from my Top 10 Combo Screener:\n\n"
        f"Symbol: {sym} | Rank: #{body.get('rank') or '-'} (Score: {body.get('score') or '-'} pt)\n"
        f"Timeframes: {body.get('tfs') or body.get('tf') or '-'}\n"
        f"Triggered Strategies: {body.get('strategies') or body.get('strategy') or '-'}\n"
        f"LTP: ₹{body.get('ltp')} | Entry: ₹{body.get('entry')} | Stop Loss: ₹{body.get('stop')} | Target: ₹{body.get('target')}\n"
        f"RSI(14): {body.get('rsi')} | RVOL: {body.get('rvol')}x | Day Chg: {body.get('chg_pct')}%\n"
        f"Projected Best Entry Window (60d): {body.get('best_time') or 'N/A'}\n"
        f"{res_block}\n"
        f"Respond concisely with these exact 4 sections:\n"
        f"1. **Verdict & Conviction:** BUY / WAIT / SKIP and Conviction Score (1-10)\n"
        f"2. **Bullish Confluence:** Why the strategies, volume, and fundamentals align\n"
        f"3. **Trap / Risk Warnings:** Any red flags (RSI stretch, low RVOL, overhead resistance, sector/news risk)\n"
        f"4. **Execution Plan:** Exact entry trigger, strict stop-loss invalidation, and whether to wait for the Best Entry window"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(key)}"
    payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.3}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return {"ok": True, "provider": "gemini", "model": model, "analysis": text}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", "ignore")
        raise ValueError(f"Gemini API HTTP {e.code}: {err_body[:180]}")


def audit_snapshot_now():
    with _LOCK:
        sigs = list(_STATE["signals"])
        near_list = list(_STATE["near"])
    t10_b, t10_s = _top10_combos(sigs)
    return AUDIT.save_snapshot(sigs, force=True, top10=t10_b + t10_s, near=near_list)


def run(log=print):
    """Background loop: loads saved signals, scans immediately, then rescans periodically."""
    _load_saved()
    time.sleep(3)
    while True:
        try:
            scan_once(log=log)
        except Exception as e:
            log(f"screener error: {e}")
        now = pd.Timestamp.now(tz=M.IST)
        mins = now.hour * 60 + now.minute
        in_market = now.weekday() < 5 and 555 <= mins <= 935
        time.sleep(180 if in_market else 900)
