package com.example.marketlab.engine

import com.example.marketlab.data.NseUniverse
import com.example.marketlab.data.YahooFetcher
import com.example.marketlab.model.Bar
import com.example.marketlab.model.BuySignal
import com.example.marketlab.model.GapRow
import com.example.marketlab.model.PremarketResult
import com.example.marketlab.model.ScreenerResult
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.round

object ScreenerEngine {
    private val istTz = TimeZone.getTimeZone("Asia/Kolkata")

    private fun r2(v: Double) = round(v * 100.0) / 100.0
    private fun r3(v: Double) = round(v * 1000.0) / 1000.0

    private fun nowStr(): String = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).apply {
        timeZone = istTz
    }.format(Date())

    private fun marketPhase(): String {
        val cal = Calendar.getInstance(istTz)
        val dow = cal.get(Calendar.DAY_OF_WEEK)
        if (dow == Calendar.SATURDAY || dow == Calendar.SUNDAY) return "Weekend (latest session)"
        val mins = cal.get(Calendar.HOUR_OF_DAY) * 60 + cal.get(Calendar.MINUTE)
        return when {
            mins in 540 until 555 -> "Pre-Open (9:00–9:15 AM)"
            mins in 555..570 -> "Market Open (9:15–9:30 AM)"
            mins in 571..930 -> "Live Market Hours"
            else -> "After Hours (latest data)"
        }
    }

    /** BUY-only Screener across 1d, 5m, 15m (processes 1 stock at a time to keep RAM low). */
    fun scanScreener(
        stocks: List<String> = NseUniverse.FNO_STOCKS,
        onProgress: (Int, Int) -> Unit = { _, _ -> }
    ): ScreenerResult {
        val t0 = System.currentTimeMillis()
        val allBuys = ArrayList<BuySignal>()
        val nearBuys = ArrayList<BuySignal>()
        var scanned = 0

        for ((idx, sym) in stocks.withIndex()) {
            onProgress(idx + 1, stocks.size)
            val dBars = try { YahooFetcher.fetchBars(sym, "1d", "1y") } catch (_: Exception) { emptyList() }
            if (dBars.size >= 205) {
                evalDailyBuy(sym, dBars, allBuys, nearBuys)
                scanned++
            }
            val m5Bars = try { YahooFetcher.fetchBars(sym, "5m", "15d") } catch (_: Exception) { emptyList() }
            if (m5Bars.size >= 60) {
                for ((tfName, mins) in listOf("15m" to 15, "30m" to 30, "1h" to 60)) {
                    val resBars = YahooFetcher.resample(m5Bars, mins)
                    if (resBars.size >= 25) {
                        evalIntradayBuy(sym, tfName, resBars, allBuys, nearBuys)
                    }
                }
            }
        }

        allBuys.sortWith(compareByDescending<BuySignal> { it.barTs }.thenBy { it.sym })
        nearBuys.sortBy { it.distPct ?: 99.0 }
        val top10 = buildTop10Buy(allBuys)
        val secs = r2((System.currentTimeMillis() - t0) / 1000.0)

        return ScreenerResult(
            updatedAt = nowStr(),
            scanSecs = secs,
            scannedCount = scanned,
            buySignals = allBuys.take(300),
            top10Buy = top10,
            nearBuy = nearBuys.take(120)
        )
    }

    /** Pre-Market & Gap Scanner: Gap-Up, Gap-Down, and Narrow CPR. */
    fun scanPremarket(
        stocks: List<String> = NseUniverse.FNO_STOCKS,
        onProgress: (Int, Int) -> Unit = { _, _ -> }
    ): PremarketResult {
        val gapUp = ArrayList<GapRow>()
        val gapDown = ArrayList<GapRow>()
        val narrowCpr = ArrayList<GapRow>()
        var scanned = 0

        for ((idx, sym) in stocks.withIndex()) {
            onProgress(idx + 1, stocks.size)
            val dBars = try { YahooFetcher.fetchBars(sym, "1d", "2mo") } catch (_: Exception) { emptyList() }
            if (dBars.size < 22) continue
            scanned++

            val last = dBars.last()
            val prevBar = dBars[dBars.size - 2]
            val pdh = prevBar.high
            val pdl = prevBar.low
            val pdc = prevBar.close
            if (pdc <= 0) continue

            val p = (pdh + pdl + pdc) / 3.0
            val bc = (pdh + pdl) / 2.0
            val tc = 2.0 * p - bc
            val cprTop = max(bc, tc)
            val cprBot = min(bc, tc)
            val cprWidth = r3((cprTop - cprBot) / pdc * 100.0)

            val vAvg20 = dBars.dropLast(1).takeLast(20).map { it.volume }.average().coerceAtLeast(1.0)
            val gapPct = r2((last.open - pdc) / pdc * 100.0)
            val chgPct = r2((last.close - pdc) / pdc * 100.0)
            val volRatio = r2(last.volume / vAvg20)

            val row = GapRow(
                sym = sym,
                ltp = r2(last.close),
                open = r2(last.open),
                prev = r2(pdc),
                gapPct = gapPct,
                chgPct = chgPct,
                volRatio = volRatio,
                cprWidth = cprWidth,
                cprTop = r2(cprTop),
                cprBot = r2(cprBot),
                pdh = r2(pdh),
                pdl = r2(pdl),
                r1 = r2(2.0 * p - pdl),
                s1 = r2(2.0 * p - pdh)
            )

            if (gapPct >= 0.5) gapUp.add(row)
            else if (gapPct <= -0.5) gapDown.add(row)
            if (cprWidth <= 0.45) narrowCpr.add(row)
        }

        gapUp.sortByDescending { it.gapPct }
        gapDown.sortBy { it.gapPct }
        narrowCpr.sortBy { it.cprWidth }

        return PremarketResult(
            updatedAt = nowStr(),
            marketPhase = marketPhase(),
            scanned = scanned,
            gapUp = gapUp,
            gapDown = gapDown,
            narrowCpr = narrowCpr
        )
    }

    private fun evalDailyBuy(sym: String, bars: List<Bar>, out: MutableList<BuySignal>, nearOut: MutableList<BuySignal>) {
        val n = bars.size
        val o = DoubleArray(n) { bars[it].open }
        val h = DoubleArray(n) { bars[it].high }
        val l = DoubleArray(n) { bars[it].low }
        val c = DoubleArray(n) { bars[it].close }
        val v = DoubleArray(n) { bars[it].volume }
        val i = n - 1
        val px = c[i]
        if (px <= 0) return

        val atr = Indicators.atr(h, l, c, 14)
        val a = atr[i]
        if (!a.isFinite() || a <= 0) return

        val ema9 = Indicators.ema(c, 9)
        val ema20 = Indicators.ema(c, 20)
        val ema21 = Indicators.ema(c, 21)
        val ema50 = Indicators.ema(c, 50)
        val sma20 = Indicators.sma(c, 20)
        val sd20 = Indicators.rollingStd(c, sma20, 20)
        val sma50 = Indicators.sma(c, 50)
        val sma200 = Indicators.sma(c, 200)
        val vavg20 = Indicators.sma(v, 20)
        val rvol = if (vavg20[i].isFinite() && vavg20[i] > 0) r2(v[i] / vavg20[i]) else 1.0

        val rsi14 = Indicators.rsi(c, 14)
        val rsi2 = Indicators.rsi(c, 2)
        val macd = DoubleArray(n) { Indicators.ema(c, 12)[it] - Indicators.ema(c, 26)[it] }
        val macds = Indicators.ema(macd, 9)
        val (stDir, stLine) = Indicators.supertrend(h, l, c, Indicators.atr(h, l, c, 10), 3.0)
        val adx = Indicators.adx(h, l, c, atr)

        val chgPct = r2((c[i] / c[i - 1] - 1.0) * 100.0)
        val rsiVal = r2(rsi14[i])
        val ts = bars[i].ts
        val lbl = bars[i].label

        fun addBuy(strat: String, cat: String, stopPx: Double) {
            if (!stopPx.isFinite()) return
            val risk = px - stopPx
            if (risk <= 0 || risk / px > 0.20) return
            val tgt = px + 2.0 * risk
            out.add(BuySignal("$sym|1d|$strat|$ts", sym, "1d", strat, cat, r2(px), r2(stopPx), r2(tgt), rsiVal, rvol, chgPct, ts, lbl))
        }

        fun minLow(from: Int, to: Int): Double {
            var m = Double.MAX_VALUE
            for (k in max(0, from)..to) m = min(m, l[k])
            return m
        }

        fun maxHigh(from: Int, to: Int): Double {
            var m = -Double.MAX_VALUE
            for (k in max(0, from)..to) m = max(m, h[k])
            return m
        }

        // Trend (BUY)
        if (sma50[i - 1].isFinite() && sma200[i - 1].isFinite() && sma50[i] > sma200[i] && sma50[i - 1] <= sma200[i - 1]) {
            addBuy("Golden Cross (50/200)", "Trend", minLow(i - 5, i) - 0.2 * a)
        }
        if (ema9[i] > ema21[i] && ema9[i - 1] <= ema21[i - 1]) {
            addBuy("EMA 9/21 Cross", "Trend", minLow(i - 5, i) - 0.1 * a)
        }
        if (l[i] <= ema20[i] && c[i] > ema20[i] && c[i] > o[i] && ema20[i] > ema50[i]) {
            addBuy("EMA20 Pullback", "Trend", minLow(i - 3, i) - 0.2 * a)
        }
        if (stDir[i] > 0 && stDir[i - 1] < 0) {
            addBuy("Supertrend Flip", "Trend", stLine[i])
        }
        if (adx[i] > 25.0 && c[i] > ema9[i] && c[i - 1] <= ema9[i - 1] && ema20[i] > ema50[i]) {
            addBuy("ADX Strong Trend", "Trend", minLow(i - 3, i) - 0.2 * a)
        }

        // Momentum (BUY)
        if (rsi14[i] > 30.0 && rsi14[i - 1] <= 30.0) {
            addBuy("RSI Oversold (<30)", "Momentum", minLow(i - 3, i) - 0.2 * a)
        }
        if (rsi2[i - 1] < 10.0 && c[i] > o[i] && c[i] > ema50[i]) {
            addBuy("RSI2 Dip", "Momentum", px - 1.5 * a)
        }
        if (macd[i] > macds[i] && macd[i - 1] <= macds[i - 1] && c[i] > ema50[i]) {
            addBuy("MACD Cross", "Momentum", minLow(i - 5, i) - 0.1 * a)
        }
        // Bullish RSI Divergence
        if (i >= 20) {
            val w1L = minLow(i - 4, i); val w2L = minLow(i - 18, i - 5)
            var w1R = 100.0; for (k in i - 4..i) w1R = min(w1R, rsi14[k])
            var w2R = 100.0; for (k in i - 18..i - 5) w2R = min(w2R, rsi14[k])
            if (w1L < w2L && w1R > w2R + 2.0 && w1R < 42.0 && c[i] > c[i - 1]) {
                addBuy("RSI Divergence", "Momentum", minLow(i - 5, i) - 0.2 * a)
            }
        }

        // Breakouts (BUY)
        val hh20Prev = maxHigh(i - 20, i - 1)
        if (c[i] > hh20Prev && c[i - 1] <= hh20Prev) {
            addBuy("Donchian 20", "Breakout", minLow(i - 5, i) - 0.1 * a)
        }
        val hh252Prev = maxHigh(max(0, i - 252), i - 1)
        if (c[i] > hh252Prev && c[i - 1] <= hh252Prev) {
            addBuy("52W High Break", "Breakout", px - 1.5 * a)
        }
        val sqPrev = sma20[i - 1].isFinite() && sd20[i - 1].isFinite() &&
            (sma20[i - 1] + 2 * sd20[i - 1] < ema20[i - 1] + 1.5 * atr[i - 1]) &&
            (sma20[i - 1] - 2 * sd20[i - 1] > ema20[i - 1] - 1.5 * atr[i - 1])
        if (sqPrev && sma20[i].isFinite() && c[i] > sma20[i] + 2 * sd20[i]) {
            addBuy("BB Squeeze", "Breakout", sma20[i])
        }
        val hh10Prev = maxHigh(i - 10, i - 1)
        val ll10Prev = minLow(i - 10, i - 1)
        if (sma200[i].isFinite() && sma50[i].isFinite() && c[i] > sma200[i] && sma50[i] > sma200[i] &&
            c[i] >= 0.92 * hh252Prev && (hh10Prev - ll10Prev) < 3.6 * a && c[i] > hh10Prev && rvol >= 1.3
        ) {
            addBuy("VCP Tightening", "Breakout", ll10Prev - 0.3 * a)
        }

        // Volume & Candle (BUY)
        if (rvol >= 2.0 && chgPct >= 1.5 && c[i] > o[i]) {
            addBuy("Volume Spike", "Volume", l[i] - 0.1 * a)
        }
        val body = abs(c[i] - o[i])
        val rng = max(h[i] - l[i], 1e-12)
        if (c[i] > o[i] && c[i - 1] < o[i - 1] && c[i] >= o[i - 1] && o[i] <= c[i - 1] && body > 0.5 * rng) {
            addBuy("Bullish Engulfing", "Candle", min(l[i], l[i - 1]) - 0.1 * a)
        }

        // Near Breakout (BUY)
        fun addNear(name: String, trig: Double, stopPx: Double, dist: Double) {
            val risk = trig - stopPx
            if (risk <= 0 || risk / trig > 0.15) return
            nearOut.add(
                BuySignal(
                    "$sym|1d|NEAR|$name", sym, "1d",
                    "$name (${r2(dist)}% away · Trig ${r2(trig)})", "NEAR",
                    r2(px), r2(stopPx), r2(trig + 2 * risk), rsiVal, rvol, chgPct, ts, lbl, distPct = r2(dist)
                )
            )
        }
        val hh10 = maxHigh(i - 9, i); val ll10 = minLow(i - 9, i)
        if (sma200[i].isFinite() && sma50[i].isFinite() && c[i] > sma200[i] && sma50[i] > sma200[i] &&
            px >= 0.92 * maxHigh(max(0, i - 251), i) && (hh10 - ll10) < 3.8 * a
        ) {
            val dist = (hh10 - px) / px * 100.0
            if (dist in 0.01..2.0) addNear("Near VCP High", hh10 + 0.05, ll10 - 0.3 * a, dist)
        }
        val hh20 = maxHigh(i - 19, i)
        val d20 = (hh20 - px) / px * 100.0
        if (d20 in 0.01..1.2) addNear("Near 20D High", hh20 + 0.05, minLow(i - 5, i) - 0.1 * a, d20)
    }

    private fun evalIntradayBuy(sym: String, tf: String, bars: List<Bar>, out: MutableList<BuySignal>, nearOut: MutableList<BuySignal>) {
        val n = bars.size
        val o = DoubleArray(n) { bars[it].open }
        val h = DoubleArray(n) { bars[it].high }
        val l = DoubleArray(n) { bars[it].low }
        val c = DoubleArray(n) { bars[it].close }
        val v = DoubleArray(n) { bars[it].volume }
        val dayKey = LongArray(n) { (bars[it].ts + 19800L) / 86400L }
        val i = n - 1
        val px = c[i]
        if (px <= 0) return

        val atr = Indicators.atr(h, l, c, 14)
        val a = atr[i]
        if (!a.isFinite() || a <= 0) return

        val vwap = Indicators.vwapPerDay(h, l, c, v, dayKey)
        val ema9 = Indicators.ema(c, 9)
        val ema20 = Indicators.ema(c, 20)
        val ema21 = Indicators.ema(c, 21)
        val ema50 = Indicators.ema(c, 50)
        val rsi14 = Indicators.rsi(c, 14)
        val (stDir, stLine) = Indicators.supertrend(h, l, c, Indicators.atr(h, l, c, 10), 3.0)

        // Today's bars & previous day high/low
        val today = dayKey[i]
        var todayStart = i
        while (todayStart > 0 && dayKey[todayStart - 1] == today) todayStart--
        val kToday = i - todayStart
        if (todayStart == 0) return
        val prevDay = dayKey[todayStart - 1]
        var pdh = -Double.MAX_VALUE; var pdl = Double.MAX_VALUE; val pdc = c[todayStart - 1]
        var pIdx = todayStart - 1
        while (pIdx >= 0 && dayKey[pIdx] == prevDay) {
            pdh = max(pdh, h[pIdx]); pdl = min(pdl, l[pIdx]); pIdx--
        }

        val nb15 = if (tf == "5m") 3 else 1
        var or15h = -Double.MAX_VALUE; var or15l = Double.MAX_VALUE
        if (kToday >= nb15) {
            for (k in todayStart until todayStart + nb15) {
                or15h = max(or15h, h[k]); or15l = min(or15l, l[k])
            }
        }

        val chgPct = r2((px / pdc - 1.0) * 100.0)
        val rsiVal = r2(rsi14[i])
        val vAvg = (max(0, i - 20) until i).map { v[it] }.average().coerceAtLeast(1.0)
        val rvol = r2(v[i] / vAvg)
        val ts = bars[i].ts
        val lbl = bars[i].label

        fun minLow(from: Int, to: Int): Double {
            var m = Double.MAX_VALUE
            for (k in max(0, from)..to) m = min(m, l[k])
            return m
        }

        fun addBuy(strat: String, cat: String, stopPx: Double) {
            if (!stopPx.isFinite()) return
            val risk = px - stopPx
            if (risk <= 0 || risk / px > 0.12) return
            out.add(BuySignal("$sym|$tf|$strat|$ts", sym, tf, strat, cat, r2(px), r2(stopPx), r2(px + 2.0 * risk), rsiVal, rvol, chgPct, ts, lbl))
        }

        if (kToday >= nb15 && c[i] > or15h && c[i - 1] <= or15h) {
            addBuy("ORB 15m", "Breakout", (or15h + or15l) / 2.0)
        }
        if (kToday > 0 && c[i] > pdh && c[i - 1] <= pdh) {
            addBuy("PDH Breakout", "Breakout", minLow(i - 3, i) - 0.2 * a)
        }
        if (kToday >= 3 && c[i] > vwap[i] && c[i - 1] <= vwap[i - 1]) {
            addBuy("VWAP Reclaim", "Momentum", minLow(i - 3, i) - 0.2 * a)
        }
        if (kToday >= 3 && l[i] <= vwap[i] * 1.0008 && c[i] > vwap[i] && c[i] > o[i]) {
            addBuy("VWAP Pullback", "Momentum", minLow(i - 3, i) - 0.2 * a)
        }
        if (c[i] > vwap[i] && ema9[i] > ema21[i] && rsi14[i] > 50.0 && rsi14[i - 1] <= 50.0) {
            addBuy("VWAP+EMA+RSI", "Momentum", minLow(i - 5, i) - 0.1 * a)
        }
        if (ema9[i] > ema21[i] && ema9[i - 1] <= ema21[i - 1]) {
            addBuy("EMA 9/21 Cross", "Trend", minLow(i - 5, i) - 0.1 * a)
        }
        if (l[i] <= ema20[i] && c[i] > ema20[i] && c[i] > o[i] && ema20[i] > ema50[i]) {
            addBuy("EMA20 Pullback", "Trend", minLow(i - 3, i) - 0.2 * a)
        }
        if (stDir[i] > 0 && stDir[i - 1] < 0) {
            addBuy("Supertrend Flip", "Trend", stLine[i])
        }
        if (kToday > 0 && l[i] < pdl && c[i] > pdl) {
            addBuy("PDL Liquidity Sweep", "SMC", l[i] - 0.1 * a)
        }
        val body = abs(c[i] - o[i]); val rng = max(h[i] - l[i], 1e-12)
        val lw = min(o[i], c[i]) - l[i]; val uw = h[i] - max(o[i], c[i])
        if (lw >= 2.0 * body && uw <= 0.25 * rng && rng > 0.5 * a && l[i] <= vwap[i] * 1.001 && c[i] > vwap[i]) {
            addBuy("Hammer @VWAP", "Candle", l[i] - 0.1 * a)
        }

        // Near Breakout (BUY)
        val dPdh = (pdh - px) / px * 100.0
        if (dPdh in 0.01..0.55) {
            val st = px - 1.2 * a
            val risk = pdh - st
            if (risk > 0) nearOut.add(BuySignal("$sym|$tf|NEAR|PDH", sym, tf, "Near PDH Break (${r2(dPdh)}% away · Trig ${r2(pdh)})", "NEAR", r2(px), r2(st), r2(pdh + 2 * risk), rsiVal, rvol, chgPct, ts, lbl, distPct = r2(dPdh)))
        }
        if (kToday >= nb15) {
            val dOrb = (or15h - px) / px * 100.0
            if (dOrb in 0.01..0.45) {
                val st = (or15h + or15l) / 2.0
                val risk = or15h - st
                if (risk > 0) nearOut.add(BuySignal("$sym|$tf|NEAR|ORB", sym, tf, "Near ORB 15m (${r2(dOrb)}% away · Trig ${r2(or15h)})", "NEAR", r2(px), r2(st), r2(or15h + 2 * risk), rsiVal, rvol, chgPct, ts, lbl, distPct = r2(dOrb)))
            }
        }
    }

    private fun buildTop10Buy(buys: List<BuySignal>): List<BuySignal> {
        val grouped = buys.groupBy { it.sym }
        val scored = grouped.map { (sym, items) ->
            val lead = items.maxBy { it.barTs }
            val strats = items.map { it.strategy }.distinct()
            val cats = items.map { it.cat }.distinct()
            val tfs = items.map { it.tf }.distinct()
            val maxRvol = items.maxOf { it.rvol }
            val score = strats.size * 25 + (if (tfs.size >= 2) 15 else 0) + (if (cats.size >= 2) 15 else 0) + (if (maxRvol >= 1.5) 10 else 0) + 5
            lead.copy(
                cat = "${cats.size} Cats",
                strategy = "${strats.size}x Combo: " + strats.take(3).joinToString(" + ") + (if (strats.size > 3) " (+${strats.size - 3})" else ""),
                score = score,
                strategies = strats
            )
        }.sortedWith(compareByDescending<BuySignal> { it.score ?: 0 }.thenByDescending { it.strategies.size }.thenByDescending { it.barTs })
            .take(10)

        return scored.mapIndexed { idx, s -> s.copy(rank = idx + 1) }
    }
}
