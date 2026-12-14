package com.example.marketlab.model

data class Bar(
    val ts: Long,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
    val label: String
)

data class BuySignal(
    val id: String,
    val sym: String,
    val tf: String,
    val strategy: String,
    val cat: String,
    val price: Double,
    val stop: Double,
    val target: Double,
    val rsi: Double?,
    val rvol: Double,
    val chgPct: Double,
    val barTs: Long,
    val barTime: String,
    val distPct: Double? = null,
    val rank: Int? = null,
    val score: Int? = null,
    val strategies: List<String> = emptyList()
)

data class GapRow(
    val sym: String,
    val ltp: Double,
    val open: Double,
    val prev: Double,
    val gapPct: Double,
    val chgPct: Double,
    val volRatio: Double,
    val cprWidth: Double,
    val cprTop: Double,
    val cprBot: Double,
    val pdh: Double,
    val pdl: Double,
    val r1: Double,
    val s1: Double
)

data class PremarketResult(
    val updatedAt: String,
    val marketPhase: String,
    val scanned: Int,
    val gapUp: List<GapRow>,
    val gapDown: List<GapRow>,
    val narrowCpr: List<GapRow>
)

data class ScreenerResult(
    val updatedAt: String,
    val scanSecs: Double,
    val scannedCount: Int,
    val buySignals: List<BuySignal>,
    val top10Buy: List<BuySignal>,
    val nearBuy: List<BuySignal>
)
