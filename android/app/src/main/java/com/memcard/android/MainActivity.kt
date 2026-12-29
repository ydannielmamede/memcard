package com.memcard.android

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.memcard.android.ui.navigation.MemCardNavHost
import com.memcard.android.ui.theme.MemCardTheme

class MainActivity : ComponentActivity() {
    private var pendingDeepLink by mutableStateOf<Uri?>(null)
    private var pendingRoute by mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        pendingDeepLink = extractDeepLink(intent)
        pendingRoute = extractNavigateRoute(intent)
        val app = application as MemCardApp

        setContent {
            val darkMode by app.settingsPrefs.darkMode.collectAsState()
            MemCardTheme(darkTheme = darkMode) {
                MemCardNavHost(
                    initialDeepLink = pendingDeepLink,
                    pendingRoute = pendingRoute,
                    onRouteConsumed = { pendingRoute = null },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingDeepLink = extractDeepLink(intent)
        pendingRoute = extractNavigateRoute(intent)
    }

    private fun extractDeepLink(intent: Intent?): Uri? {
        val data = intent?.data ?: return null
        return if (data.scheme == "memcard" && data.host == "pair") data else null
    }

    private fun extractNavigateRoute(intent: Intent?): String? {
        val target = intent?.getStringExtra("navigate_to")?.trim()?.lowercase() ?: return null
        return target.takeIf { it in setOf("home", "games", "conflicts", "settings") }
    }
}
