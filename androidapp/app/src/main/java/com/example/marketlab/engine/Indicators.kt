package com.example.marketlab.engine

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

object Indicators {
    fun ema(x: DoubleArray, n: Int): DoubleArray {
        val out = DoubleArray(x.size)
        if (x.isEmpty()) return out
        val k = 2.0 / (n + 1)
        out[0] = x[0]
        for (i in 1 until x.size) {
            out[i] = x[i] * k + out[i - 1] * (1.0 - k)
        }
        return out
    }

    fun rma(x: DoubleArray, n: Int): DoubleArray {
        val out = DoubleArray(x.size)
        if (x.isEmpty()) return out
        val a = 1.0 / n
        out[0] = x[0]
        for (i in 1 until x.size) {
            out[i] = x[i] * a + out[i - 1] * (1.0 - a)
        }
        return out
    }

    fun sma(x: DoubleArray, n: Int): DoubleArray {
        val out = DoubleArray(x.size) { Double.NaN }
        if (x.size < n) return out
        var sum = 0.0
        for (i in x.indices) {
            sum += x[i]
            if (i >= n) sum -= x[i - n]
            if (i >= n - 1) out[i] = sum / n
        }
        return out
    }

    fun rollingStd(x: DoubleArray, mean: DoubleArray, n: Int): DoubleArray {
        val out = DoubleArray(x.size) { Double.NaN }
        if (x.size < n) return out
        for (i in n - 1 until x.size) {
            val m = mean[i]
            var s = 0.0
            for (j in i - n + 1..i) {
                val d = x[j] - m
                s += d * d
            }
            out[i] = sqrt(s / n)
        }
        return out
    }

    fun atr(h: DoubleArray, l: DoubleArray, c: DoubleArray, n: Int = 14): DoubleArray {
        val tr = DoubleArray(c.size)
        for (i in c.indices) {
            val pc = if (i == 0) c[0] else c[i - 1]
            tr[i] = max(h[i] - l[i], max(abs(h[i] - pc), abs(l[i] - pc)))
        }
        return rma(tr, n)
    }

    fun rsi(c: DoubleArray, n: Int = 14): DoubleArray {
        val up = DoubleArray(c.size)
        val dn = DoubleArray(c.size)
        for (i in 1 until c.size) {
            val d = c[i] - c[i - 1]
            if (d > 0) up[i] = d else dn[i] = -d
        }
        val ru = rma(up, n)
        val rd = rma(dn, n)
        return DoubleArray(c.size) { i ->
            val denom = max(rd[i], 1e-12)
            100.0 - 100.0 / (1.0 + ru[i] / denom)
        }
    }

    fun supertrend(h: DoubleArray, l: DoubleArray, c: DoubleArray, atr10: DoubleArray, mult: Double = 3.0): Pair<DoubleArray, DoubleArray> {
        val n = c.size
        val dir = DoubleArray(n) { 1.0 }
        val line = DoubleArray(n)
        if (n == 0) return dir to line
        val fu = DoubleArray(n)
        val fd = DoubleArray(n)
        for (i in 0 until n) {
            val hl2 = (h[i] + l[i]) / 2.0
            val up = hl2 - mult * atr10[i]
            val dn = hl2 + mult * atr10[i]
            if (i == 0) {
                fu[0] = up; fd[0] = dn; dir[0] = 1.0; line[0] = up
            } else {
                fu[i] = if (c[i - 1] > fu[i - 1]) max(up, fu[i - 1]) else up
                fd[i] = if (c[i - 1] < fd[i - 1]) min(dn, fd[i - 1]) else dn
                dir[i] = when {
                    c[i] > fd[i - 1] -> 1.0
                    c[i] < fu[i - 1] -> -1.0
                    else -> dir[i - 1]
                }
                line[i] = if (dir[i] > 0) fu[i] else fd[i]
            }
        }
        return dir to line
    }

    fun adx(h: DoubleArray, l: DoubleArray, c: DoubleArray, atr14: DoubleArray): DoubleArray {
        val n = c.size
        val pdm = DoubleArray(n)
        val mdm = DoubleArray(n)
        for (i in 1 until n) {
            val up = h[i] - h[i - 1]
            val dn = l[i - 1] - l[i]
            if (up > dn && up > 0) pdm[i] = up
            if (dn > up && dn > 0) mdm[i] = dn
        }
        val rp = rma(pdm, 14)
        val rm = rma(mdm, 14)
        val dx = DoubleArray(n)
        for (i in 0 until n) {
            val a = max(atr14[i], 1e-12)
            val pdi = 100.0 * rp[i] / a
            val mdi = 100.0 * rm[i] / a
            dx[i] = 100.0 * abs(pdi - mdi) / max(pdi + mdi, 1e-12)
        }
        return rma(dx, 14)
    }

    fun vwapPerDay(h: DoubleArray, l: DoubleArray, c: DoubleArray, v: DoubleArray, dayKey: LongArray): DoubleArray {
        val out = DoubleArray(c.size)
        var cumPV = 0.0
        var cumV = 0.0
        var curDay = Long.MIN_VALUE
        for (i in c.indices) {
            if (dayKey[i] != curDay) {
                curDay = dayKey[i]
                cumPV = 0.0
                cumV = 0.0
            }
            val w = if (v[i] > 0) v[i] else 1.0
            val tp = (h[i] + l[i] + c[i]) / 3.0
            cumPV += tp * w
            cumV += w
            out[i] = cumPV / max(cumV, 1e-12)
        }
        return out
    }
}
