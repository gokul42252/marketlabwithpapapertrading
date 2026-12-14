package com.example.marketlab.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.example.marketlab.data.YahooFetcher
import com.example.marketlab.model.Bar
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.max
import kotlin.math.min

@Composable
fun StockDetailDialog(
    sym: String,
    initialTf: String,
    subtitle: String,
    entry: Double?,
    stop: Double?,
    target: Double?,
    onDismiss: () -> Unit
) {
    var tf by remember { mutableStateOf(initialTf.ifBlank { "1d" }) }
    var bars by remember { mutableStateOf<List<Bar>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var err by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(sym, tf) {
        loading = true
        err = null
        try {
            val loaded = withContext(Dispatchers.IO) {
                when (tf) {
                    "15m" -> YahooFetcher.resample(YahooFetcher.fetchBars(sym, "5m", "15d"), 15).takeLast(90)
                    "30m" -> YahooFetcher.resample(YahooFetcher.fetchBars(sym, "5m", "20d"), 30).takeLast(90)
                    "1h" -> YahooFetcher.resample(YahooFetcher.fetchBars(sym, "5m", "30d"), 60).takeLast(90)
                    else -> YahooFetcher.fetchBars(sym, "1d", "6mo").takeLast(90)
                }
            }
            bars = loaded
        } catch (e: Exception) {
            err = e.message ?: "Failed to load chart"
        }
        loading = false
    }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false)
    ) {
        BoxWithConstraints(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            val compact = maxWidth < 600.dp
            val chartH = if (maxHeight < 520.dp) 200.dp else if (compact) 250.dp else 340.dp
            Surface(
                modifier = Modifier
                    .fillMaxWidth(if (compact) 0.96f else 0.90f)
                    .widthIn(max = 920.dp)
                    .heightIn(max = maxHeight * 0.92f)
                    .padding(if (compact) 8.dp else 16.dp),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.surface,
                tonalElevation = 6.dp
            ) {
                Column(
                    modifier = Modifier
                        .verticalScroll(rememberScrollState())
                        .padding(if (compact) 12.dp else 16.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "$sym · NSE",
                                fontSize = if (compact) 17.sp else 20.sp,
                                fontWeight = FontWeight.ExtraBold,
                                fontFamily = FontFamily.Monospace
                            )
                            Text(text = subtitle, fontSize = 11.5.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        TextButton(onClick = onDismiss) { Text("Close") }
                    }

                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("15m", "30m", "1h", "1d").forEach { t ->
                            FilterChip(
                                selected = tf == t,
                                onClick = { tf = t },
                                label = { Text(t) }
                            )
                        }
                    }

                    if (entry != null || stop != null || target != null) {
                        Spacer(Modifier.height(6.dp))
                        @OptIn(ExperimentalLayoutApi::class)
                        FlowRow(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(Color(0xFFF1F5F9), RoundedCornerShape(8.dp))
                                .padding(horizontal = 12.dp, vertical = 8.dp),
                            horizontalArrangement = Arrangement.spacedBy(16.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            if (entry != null) Text("Entry: ₹${"%.2f".format(entry)}", fontWeight = FontWeight.Bold, color = Color(0xFF1D4ED8), fontFamily = FontFamily.Monospace, fontSize = 12.5.sp)
                            if (stop != null) Text("Stop: ₹${"%.2f".format(stop)}", fontWeight = FontWeight.Bold, color = Color(0xFFB91C1C), fontFamily = FontFamily.Monospace, fontSize = 12.5.sp)
                            if (target != null) Text("Target (2R): ₹${"%.2f".format(target)}", fontWeight = FontWeight.Bold, color = Color(0xFF15803D), fontFamily = FontFamily.Monospace, fontSize = 12.5.sp)
                        }
                    }

                    Spacer(Modifier.height(10.dp))
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(chartH)
                            .background(Color(0xFFFAFAFA), RoundedCornerShape(10.dp)),
                        contentAlignment = Alignment.Center
                    ) {
                        when {
                            loading -> CircularProgressIndicator()
                            err != null -> Text("Chart error: $err", color = Color(0xFFB91C1C))
                            bars.isEmpty() -> Text("No candles available.")
                            else -> CandlestickCanvas(bars = bars, entry = entry, stop = stop, target = target)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun CandlestickCanvas(
    bars: List<Bar>,
    entry: Double?,
    stop: Double?,
    target: Double?
) {
    Canvas(
        modifier = Modifier
            .fillMaxSize()
            .padding(12.dp)
    ) {
        var lo = bars.minOf { it.low }
        var hi = bars.maxOf { it.high }
        listOfNotNull(entry, stop, target).forEach { lvl ->
            if (lvl > 0) {
                lo = min(lo, lvl)
                hi = max(hi, lvl)
            }
        }
        val span = max(hi - lo, 0.01)
        fun yOf(p: Double): Float = (size.height - ((p - lo) / span * size.height)).toFloat()

        val n = bars.size
        val step = size.width / max(n, 1)
        val bodyW = max(2f, step * 0.62f)

        for ((idx, b) in bars.withIndex()) {
            val xCenter = idx * step + step / 2f
            val isUp = b.close >= b.open
            val col = if (isUp) Color(0xFF16A34A) else Color(0xFFDC2626)
            drawLine(col, Offset(xCenter, yOf(b.high)), Offset(xCenter, yOf(b.low)), strokeWidth = 1.5f)
            val top = yOf(max(b.open, b.close))
            val bot = yOf(min(b.open, b.close))
            drawRect(col, Offset(xCenter - bodyW / 2f, top), Size(bodyW, max(2f, bot - top)))
        }

        val dash = PathEffect.dashPathEffect(floatArrayOf(12f, 8f), 0f)
        if (entry != null && entry > 0) {
            val y = yOf(entry)
            drawLine(Color(0xFF2563EB), Offset(0f, y), Offset(size.width, y), strokeWidth = 2.2f)
        }
        if (stop != null && stop > 0) {
            val y = yOf(stop)
            drawLine(Color(0xFFDC2626), Offset(0f, y), Offset(size.width, y), strokeWidth = 1.8f, pathEffect = dash)
        }
        if (target != null && target > 0) {
            val y = yOf(target)
            drawLine(Color(0xFF16A34A), Offset(0f, y), Offset(size.width, y), strokeWidth = 1.8f, pathEffect = dash)
        }
    }
}

@Composable
fun DataSourceDialog(
    currentServerUrl: String,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit
) {
    var url by remember { mutableStateOf(currentServerUrl) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Data Source Settings") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    "Leave blank to run 100% standalone on this Android tablet (fetches NSE F&O data directly from Yahoo Finance).",
                    fontSize = 13.sp
                )
                Text(
                    "Or enter your PC Market Lab URL (e.g. http://192.168.1.5:8810) to sync with your desktop server.",
                    fontSize = 12.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                OutlinedTextField(
                    value = url,
                    onValueChange = { url = it },
                    label = { Text("PC Server URL (optional)") },
                    placeholder = { Text("http://192.168.1.5:8810") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
            }
        },
        confirmButton = {
            Button(onClick = { onSave(url.trim()); onDismiss() }) { Text("Save") }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Cancel") }
        }
    )
}
