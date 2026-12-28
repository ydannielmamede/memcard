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

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        pendingDeepLink = extractDeepLink(intent)
        val app = application as MemCardApp

        setContent {
            val darkMode by app.settingsPrefs.darkMode.collectAsState()
            MemCardTheme(darkTheme = darkMode) {
                MemCardNavHost(initialDeepLink = pendingDeepLink)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        pendingDeepLink = extractDeepLink(intent)
    }

    private fun extractDeepLink(intent: Intent?): Uri? {
        val data = intent?.data ?: return null
        return if (data.scheme == "memcard" && data.host == "pair") data else null
    }
}
