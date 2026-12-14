package com.example.marketlab

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.example.marketlab.data.YahooFetcher
import com.example.marketlab.engine.ScreenerEngine
import com.example.marketlab.model.PremarketResult
import com.example.marketlab.model.ScreenerResult
import com.example.marketlab.ui.DataSourceDialog
import com.example.marketlab.ui.PremarketScreen
import com.example.marketlab.ui.ScreenerScreen
import com.example.marketlab.ui.StockDetailDialog
import com.example.marketlab.ui.theme.MarketLabTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private data class ChartTarget(
    val sym: String,
    val tf: String,
    val subtitle: String,
    val entry: Double?,
    val stop: Double?,
    val target: Double?
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MarketLabTheme {
                MarketLabApp()
            }
        }
    }
}

@Composable
fun MarketLabApp() {
    val scope = rememberCoroutineScope()
    val isTablet = LocalConfiguration.current.screenWidthDp >= 600

    var selectedTab by remember { mutableStateOf(0) } // 0 = Screener (BUY), 1 = Pre-Market & Gaps
    var serverUrl by remember { mutableStateOf("") }
    var showSettings by remember { mutableStateOf(false) }

    var screenerResult by remember { mutableStateOf<ScreenerResult?>(null) }
    var screenerScanning by remember { mutableStateOf(false) }
    var screenerProgress by remember { mutableStateOf("") }
    var screenerError by remember { mutableStateOf<String?>(null) }

    var premarketResult by remember { mutableStateOf<PremarketResult?>(null) }
    var premarketLoading by remember { mutableStateOf(false) }
    var premarketProgress by remember { mutableStateOf("") }

    var chartTarget by remember { mutableStateOf<ChartTarget?>(null) }

    fun runScreenerScan() {
        if (screenerScanning) return
        scope.launch {
            screenerScanning = true
            screenerError = null
            screenerProgress = "Starting BUY-only scan…"
            try {
                val res = withContext(Dispatchers.IO) {
                    if (serverUrl.isNotBlank()) {
                        YahooFetcher.fetchFromServerScreener(serverUrl)
                    } else {
                        ScreenerEngine.scanScreener { cur, tot ->
                            screenerProgress = "Scanning $cur / $tot NSE F&O stocks…"
                        }
                    }
                }
                screenerResult = res
            } catch (e: Exception) {
                screenerError = e.message ?: "Scan failed"
            }
            screenerScanning = false
        }
    }

    fun runPremarketScan() {
        if (premarketLoading) return
        scope.launch {
            premarketLoading = true
            premarketProgress = "Scanning Pre-Market gaps & CPR…"
            try {
                val res = withContext(Dispatchers.IO) {
                    if (serverUrl.isNotBlank()) {
                        YahooFetcher.fetchFromServerPremarket(serverUrl)
                    } else {
                        ScreenerEngine.scanPremarket { cur, tot ->
                            premarketProgress = "Scanning $cur / $tot stocks…"
                        }
                    }
                }
                premarketResult = res
            } catch (_: Exception) {
            }
            premarketLoading = false
        }
    }

    LaunchedEffect(Unit) {
        runScreenerScan()
        runPremarketScan()
    }

    Scaffold(
        modifier = Modifier.fillMaxSize(),
        bottomBar = {
            if (!isTablet) {
                NavigationBar {
                    NavigationBarItem(
                        selected = selectedTab == 0,
                        onClick = { selectedTab = 0 },
                        icon = { Text("▲", fontSize = 16.sp, fontWeight = FontWeight.Bold) },
                        label = { Text("Screener (BUY)") }
                    )
                    NavigationBarItem(
                        selected = selectedTab == 1,
                        onClick = { selectedTab = 1 },
                        icon = { Text("⇄", fontSize = 16.sp, fontWeight = FontWeight.Bold) },
                        label = { Text("Pre-Market") }
                    )
                    NavigationBarItem(
                        selected = false,
                        onClick = { showSettings = true },
                        icon = { Text("⚙", fontSize = 16.sp) },
                        label = { Text("Source") }
                    )
                }
            }
        }
    ) { innerPadding ->
        Row(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            if (isTablet) {
                NavigationRail(
                    header = {
                        Text(
                            "ML",
                            fontWeight = FontWeight.ExtraBold,
                            fontSize = 18.sp,
                            modifier = Modifier.padding(vertical = 12.dp)
                        )
                    }
                ) {
                    NavigationRailItem(
                        selected = selectedTab == 0,
                        onClick = { selectedTab = 0 },
                        icon = { Text("▲", fontSize = 18.sp, fontWeight = FontWeight.Bold) },
                        label = { Text("Screener\n(BUY)") }
                    )
                    NavigationRailItem(
                        selected = selectedTab == 1,
                        onClick = { selectedTab = 1 },
                        icon = { Text("⇄", fontSize = 18.sp, fontWeight = FontWeight.Bold) },
                        label = { Text("Pre-Market\n& Gaps") }
                    )
                    Spacer(Modifier.weight(1f))
                    NavigationRailItem(
                        selected = false,
                        onClick = { showSettings = true },
                        icon = { Text("⚙", fontSize = 18.sp) },
                        label = { Text("Source") }
                    )
                }
            }

            Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                when (selectedTab) {
                    0 -> ScreenerScreen(
                        result = screenerResult,
                        scanning = screenerScanning,
                        progressText = screenerError ?: screenerProgress,
                        isTablet = isTablet,
                        onScanNow = { runScreenerScan() },
                        onOpenChart = { sig ->
                            chartTarget = ChartTarget(
                                sym = sig.sym,
                                tf = sig.tf,
                                subtitle = "${sig.strategy} · ${sig.cat}",
                                entry = sig.price,
                                stop = sig.stop,
                                target = sig.target
                            )
                        }
                    )
                    else -> PremarketScreen(
                        result = premarketResult,
                        loading = premarketLoading,
                        progressText = premarketProgress,
                        isTablet = isTablet,
                        onRefresh = { runPremarketScan() },
                        onOpenChart = { row ->
                            chartTarget = ChartTarget(
                                sym = row.sym,
                                tf = "1d",
                                subtitle = "Gap ${if (row.gapPct >= 0) "+" else ""}${row.gapPct}% · CPR ${row.cprWidth}% (PDL ${row.pdl} – PDH ${row.pdh})",
                                entry = row.ltp,
                                stop = row.pdl,
                                target = row.r1
                            )
                        }
                    )
                }
            }
        }
    }

    chartTarget?.let { ct ->
        StockDetailDialog(
            sym = ct.sym,
            initialTf = ct.tf,
            subtitle = ct.subtitle,
            entry = ct.entry,
            stop = ct.stop,
            target = ct.target,
            onDismiss = { chartTarget = null }
        )
    }

    if (showSettings) {
        DataSourceDialog(
            currentServerUrl = serverUrl,
            onSave = { newUrl ->
                serverUrl = newUrl
                runScreenerScan()
                runPremarketScan()
            },
            onDismiss = { showSettings = false }
        )
    }
}
