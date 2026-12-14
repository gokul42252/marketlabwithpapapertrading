package com.example.marketlab.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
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
import com.example.marketlab.model.GapRow
import com.example.marketlab.model.PremarketResult

@Composable
fun PremarketScreen(
    result: PremarketResult?,
    loading: Boolean,
    progressText: String,
    isTablet: Boolean,
    onRefresh: () -> Unit,
    onOpenChart: (GapRow) -> Unit
) {
    var tab by remember { mutableStateOf(0) }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val compact = maxWidth < 600.dp
        val pad = if (compact) 12.dp else 16.dp

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad),
            verticalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 12.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                    Text(
                        "Pre-Market & Gap Scanner",
                        fontSize = if (compact) 18.sp else 22.sp,
                        fontWeight = FontWeight.ExtraBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Text(
                        text = if (loading) progressText else if (result != null) "${result.marketPhase} · ${result.updatedAt} (${result.scanned})" else "Gap-Up, Gap-Down & Narrow CPR",
                        fontSize = 11.5.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Button(
                    onClick = onRefresh,
                    enabled = !loading,
                    contentPadding = PaddingValues(horizontal = if (compact) 12.dp else 16.dp, vertical = 8.dp)
                ) {
                    Text(if (loading) "Scanning…" else "Refresh", fontSize = 12.5.sp)
                }
            }

            if (loading) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                GapKpi("Gap-Up ≥0.5%", "${result?.gapUp?.size ?: 0}", Color(0xFF15803D), Modifier.weight(1f))
                GapKpi("Gap-Down ≤-0.5%", "${result?.gapDown?.size ?: 0}", Color(0xFFB91C1C), Modifier.weight(1f))
                GapKpi("Narrow CPR", "${result?.narrowCpr?.size ?: 0}", Color(0xFF1D4ED8), Modifier.weight(1f))
            }

            if (!compact) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    GapPanel(
                        title = "GAP-UP LEADERS",
                        headerBg = Color(0xFFDCFCE7),
                        headerInk = Color(0xFF15803D),
                        rows = result?.gapUp ?: emptyList(),
                        onRowClick = onOpenChart,
                        modifier = Modifier.weight(1f).fillMaxHeight()
                    )
                    GapPanel(
                        title = "GAP-DOWN LEADERS",
                        headerBg = Color(0xFFFEE2E2),
                        headerInk = Color(0xFFB91C1C),
                        rows = result?.gapDown ?: emptyList(),
                        onRowClick = onOpenChart,
                        modifier = Modifier.weight(1f).fillMaxHeight()
                    )
                }
                GapPanel(
                    title = "NARROW CPR CANDIDATES (CPR Width ≤ 0.45%)",
                    headerBg = Color(0xFFDBEAFE),
                    headerInk = Color(0xFF1D4ED8),
                    rows = result?.narrowCpr ?: emptyList(),
                    showCpr = true,
                    onRowClick = onOpenChart,
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(0.85f)
                )
            } else {
                PrimaryTabRow(selectedTabIndex = tab) {
                    Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("Gap-Up (${result?.gapUp?.size ?: 0})", fontSize = 12.sp) })
                    Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Gap-Down (${result?.gapDown?.size ?: 0})", fontSize = 12.sp) })
                    Tab(selected = tab == 2, onClick = { tab = 2 }, text = { Text("CPR (${result?.narrowCpr?.size ?: 0})", fontSize = 12.sp) })
                }
                when (tab) {
                    0 -> GapPanel("GAP-UP LEADERS", Color(0xFFDCFCE7), Color(0xFF15803D), result?.gapUp ?: emptyList(), onRowClick = onOpenChart, modifier = Modifier.weight(1f))
                    1 -> GapPanel("GAP-DOWN LEADERS", Color(0xFFFEE2E2), Color(0xFFB91C1C), result?.gapDown ?: emptyList(), onRowClick = onOpenChart, modifier = Modifier.weight(1f))
                    else -> GapPanel("NARROW CPR CANDIDATES", Color(0xFFDBEAFE), Color(0xFF1D4ED8), result?.narrowCpr ?: emptyList(), showCpr = true, onRowClick = onOpenChart, modifier = Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun GapKpi(label: String, value: String, color: Color, modifier: Modifier = Modifier) {
    Surface(modifier = modifier, shape = RoundedCornerShape(10.dp), color = MaterialTheme.colorScheme.surface, tonalElevation = 2.dp) {
        Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
            Text(label.uppercase(), fontSize = 9.5.sp, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(value, fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, color = color, fontFamily = FontFamily.Monospace)
        }
    }
}

@Composable
private fun GapPanel(
    title: String,
    headerBg: Color,
    headerInk: Color,
    rows: List<GapRow>,
    showCpr: Boolean = false,
    onRowClick: (GapRow) -> Unit,
    modifier: Modifier = Modifier
) {
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        color = MaterialTheme.colorScheme.surface,
        tonalElevation = 2.dp
    ) {
        Column {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(headerBg)
                    .padding(horizontal = 12.dp, vertical = 9.dp),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(title, fontWeight = FontWeight.ExtraBold, fontSize = 12.5.sp, color = headerInk, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text("${rows.size}", fontWeight = FontWeight.Bold, fontSize = 12.5.sp, color = headerInk)
            }
            if (rows.isEmpty()) {
                Box(modifier = Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
                    Text("No stocks found.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            } else {
                LazyColumn(modifier = Modifier.fillMaxSize()) {
                    items(rows, key = { it.sym }) { r ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onRowClick(r) }
                                .padding(horizontal = 12.dp, vertical = 9.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(modifier = Modifier.weight(1.2f).padding(end = 6.dp)) {
                                Text(r.sym, fontWeight = FontWeight.ExtraBold, fontFamily = FontFamily.Monospace, color = Color(0xFF1D4ED8))
                                if (showCpr) {
                                    Text("CPR ${r.cprBot}–${r.cprTop} · R1 ${r.r1} / S1 ${r.s1}", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, fontFamily = FontFamily.Monospace, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                } else {
                                    Text("Open ${r.open} · Prev ${r.prev}", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, fontFamily = FontFamily.Monospace, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                }
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                if (showCpr) {
                                    Text("${r.cprWidth}% CPR", fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace, color = Color(0xFF1D4ED8))
                                } else {
                                    Text(
                                        "${if (r.gapPct >= 0) "+" else ""}${"%.2f".format(r.gapPct)}%",
                                        fontWeight = FontWeight.ExtraBold,
                                        fontFamily = FontFamily.Monospace,
                                        color = if (r.gapPct >= 0) Color(0xFF15803D) else Color(0xFFB91C1C)
                                    )
                                }
                                Text("LTP ₹${r.ltp} · Vol ${r.volRatio}x", fontSize = 11.sp, fontFamily = FontFamily.Monospace, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                        HorizontalDivider(color = Color(0xFFF1F5F9))
                    }
                }
            }
        }
    }
}
