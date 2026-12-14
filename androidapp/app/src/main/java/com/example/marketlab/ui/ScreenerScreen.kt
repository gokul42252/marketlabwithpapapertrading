package com.example.marketlab.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.example.marketlab.model.BuySignal
import com.example.marketlab.model.ScreenerResult

@Composable
fun ScreenerScreen(
    result: ScreenerResult?,
    scanning: Boolean,
    progressText: String,
    isTablet: Boolean,
    onScanNow: () -> Unit,
    onOpenChart: (BuySignal) -> Unit
) {
    var tfFilter by remember { mutableStateOf("ALL") }
    var catFilter by remember { mutableStateOf("ALL") }
    var search by remember { mutableStateOf("") }

    val baseList = remember(result, catFilter) {
        when {
            result == null -> emptyList()
            catFilter == "COMBO" -> result.top10Buy
            catFilter == "NEAR" -> result.nearBuy
            else -> result.buySignals
        }
    }

    val filtered = remember(baseList, tfFilter, catFilter, search) {
        val q = search.trim().uppercase()
        baseList.filter { s ->
            (tfFilter == "ALL" || s.tf == tfFilter) &&
                (catFilter in listOf("ALL", "COMBO", "NEAR") || s.cat == catFilter) &&
                (q.isEmpty() || s.sym.contains(q))
        }
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val w = maxWidth
        val compact = w < 600.dp
        val cols = when {
            w >= 960.dp -> 3
            w >= 600.dp -> 2
            else -> 1
        }
        val pad = if (compact) 12.dp else 16.dp

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad),
            verticalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 12.dp)
        ) {
            // Header
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(
                            "Strategy Screener",
                            fontSize = if (compact) 18.sp else 22.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                        Surface(color = Color(0xFFDCFCE7), shape = RoundedCornerShape(6.dp)) {
                            Text(
                                "BUY ONLY",
                                color = Color(0xFF15803D),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }
                    Text(
                        text = if (scanning) progressText else if (result != null) "Last: ${result.updatedAt} (${result.scanSecs}s · ${result.scannedCount} stocks)" else "Tap Scan Now to scan NSE F&O BUY setups",
                        fontSize = 11.5.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Button(
                    onClick = onScanNow,
                    enabled = !scanning,
                    contentPadding = PaddingValues(horizontal = if (compact) 12.dp else 16.dp, vertical = 8.dp)
                ) {
                    Text(if (scanning) "Scanning…" else "Scan Now", fontSize = 12.5.sp)
                }
            }

            if (scanning) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }

            // Responsive KPI Strip: 2x2 on mobile, 4-in-a-row on tablet
            if (compact) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        KpiCard("BUY Signals", "${result?.buySignals?.size ?: 0}", Color(0xFF15803D), Modifier.weight(1f))
                        KpiCard("Top 10 Combo", "${result?.top10Buy?.size ?: 0}", Color(0xFF1D4ED8), Modifier.weight(1f))
                    }
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        KpiCard("Near Breakout", "${result?.nearBuy?.size ?: 0}", Color(0xFFD97706), Modifier.weight(1f))
                        KpiCard("Filtered", "${filtered.size}", MaterialTheme.colorScheme.onSurface, Modifier.weight(1f))
                    }
                }
            } else {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    KpiCard("BUY Signals", "${result?.buySignals?.size ?: 0}", Color(0xFF15803D), Modifier.weight(1f))
                    KpiCard("Top 10 Combo", "${result?.top10Buy?.size ?: 0}", Color(0xFF1D4ED8), Modifier.weight(1f))
                    KpiCard("Near Breakout", "${result?.nearBuy?.size ?: 0}", Color(0xFFD97706), Modifier.weight(1f))
                    KpiCard("Filtered", "${filtered.size}", MaterialTheme.colorScheme.onSurface, Modifier.weight(1f))
                }
            }

            // Filters: Timeframe Dropdown + Screener Category Dropdown
            val tfOptions = listOf("ALL" to "All TF", "15m" to "15m", "30m" to "30m", "1h" to "1h", "1d" to "1d")
            val catOptions = listOf(
                "ALL" to "All Categories",
                "COMBO" to "★ Top 10 Combo",
                "Trend" to "Trend",
                "Momentum" to "Momentum",
                "Breakout" to "Breakout",
                "NEAR" to "Near Breakout",
                "SMC" to "SMC",
                "Volume" to "Volume",
                "Candle" to "Candle"
            )
            var tfExpanded by remember { mutableStateOf(false) }
            var catExpanded by remember { mutableStateOf(false) }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Box(modifier = Modifier.weight(1f)) {
                    OutlinedButton(
                        onClick = { tfExpanded = true },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(8.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp)
                    ) {
                        val lbl = tfOptions.firstOrNull { it.first == tfFilter }?.second ?: "All TF"
                        Text(lbl, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("▾", fontSize = 12.sp)
                    }
                    DropdownMenu(expanded = tfExpanded, onDismissRequest = { tfExpanded = false }) {
                        tfOptions.forEach { (k, lbl) ->
                            DropdownMenuItem(
                                text = { Text(lbl) },
                                onClick = { tfFilter = k; tfExpanded = false }
                            )
                        }
                    }
                }

                Box(modifier = Modifier.weight(1.4f)) {
                    OutlinedButton(
                        onClick = { catExpanded = true },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(8.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp)
                    ) {
                        val lbl = catOptions.firstOrNull { it.first == catFilter }?.second ?: "All Categories"
                        Text(lbl, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("▾", fontSize = 12.sp)
                    }
                    DropdownMenu(expanded = catExpanded, onDismissRequest = { catExpanded = false }) {
                        catOptions.forEach { (k, lbl) ->
                            DropdownMenuItem(
                                text = { Text(lbl) },
                                onClick = { catFilter = k; catExpanded = false }
                            )
                        }
                    }
                }
            }

            OutlinedTextField(
                value = search,
                onValueChange = { search = it },
                placeholder = { Text("Search symbol (e.g. RELIANCE, SBIN)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            if (filtered.isEmpty()) {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text(
                        if (scanning) "Scanning NSE F&O stocks for BUY setups…" else "No BUY signals match the selected filters.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            } else {
                LazyVerticalGrid(
                    columns = GridCells.Fixed(cols),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.fillMaxSize()
                ) {
                    items(filtered, key = { it.id }) { sig ->
                        BuySignalCard(sig = sig, onClick = { onOpenChart(sig) })
                    }
                }
            }
        }
    }
}

@Composable
private fun KpiCard(label: String, value: String, color: Color, modifier: Modifier = Modifier) {
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(10.dp),
        color = MaterialTheme.colorScheme.surface,
        tonalElevation = 2.dp
    ) {
        Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
            Text(label.uppercase(), fontSize = 10.sp, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(value, fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = color, fontFamily = FontFamily.Monospace)
        }
    }
}

@Composable
private fun BuySignalCard(sig: BuySignal, onClick: () -> Unit) {
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick),
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surface,
        tonalElevation = 2.dp
    ) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.weight(1f)) {
                    if (sig.rank != null) {
                        Box(
                            modifier = Modifier
                                .background(Color(0xFFFEF3C7), RoundedCornerShape(5.dp))
                                .padding(horizontal = 6.dp, vertical = 2.dp)
                        ) {
                            Text("#${sig.rank} · ${sig.score}pt", fontSize = 10.5.sp, fontWeight = FontWeight.Bold, color = Color(0xFF92400E))
                        }
                    }
                    Text(sig.sym, fontSize = 15.5.sp, fontWeight = FontWeight.ExtraBold, fontFamily = FontFamily.Monospace, color = Color(0xFF1D4ED8), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Box(
                        modifier = Modifier
                            .background(Color(0xFFDBEAFE), RoundedCornerShape(4.dp))
                            .padding(horizontal = 5.dp, vertical = 2.dp)
                    ) {
                        Text(sig.tf, fontSize = 10.5.sp, fontWeight = FontWeight.Bold, color = Color(0xFF1D4ED8))
                    }
                }
                Text(
                    "${if (sig.chgPct >= 0) "+" else ""}${"%.2f".format(sig.chgPct)}%",
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 13.sp,
                    color = if (sig.chgPct >= 0) Color(0xFF15803D) else Color(0xFFB91C1C)
                )
            }

            Text(
                "${sig.strategy}  [${sig.cat}]",
                fontSize = 12.5.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text("Entry: ₹${"%.2f".format(sig.price)}", fontSize = 11.5.sp, fontFamily = FontFamily.Monospace)
                Text("SL: ₹${"%.2f".format(sig.stop)}", fontSize = 11.5.sp, fontFamily = FontFamily.Monospace, color = Color(0xFFB91C1C))
                Text("Tgt: ₹${"%.2f".format(sig.target)}", fontSize = 11.5.sp, fontFamily = FontFamily.Monospace, color = Color(0xFF15803D), fontWeight = FontWeight.Bold)
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text("RSI: ${sig.rsi?.let { "%.1f".format(it) } ?: "—"} · RVOL: ${"%.2f".format(sig.rvol)}x", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(sig.barTime, fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, fontFamily = FontFamily.Monospace)
            }
        }
    }
}
