package com.memcard.android.ui.navigation

import android.net.Uri
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.memcard.android.MemCardApp
import com.memcard.android.ui.conflicts.ConflictsScreen
import com.memcard.android.ui.games.GameDetailScreen
import com.memcard.android.ui.games.GameTimelineScreen
import com.memcard.android.ui.games.GamesScreen
import com.memcard.android.ui.home.HomeScreen
import com.memcard.android.ui.manual.ManualAddWizardScreen
import com.memcard.android.ui.pairing.PairingScreen
import com.memcard.android.ui.settings.SettingsScreen
import com.memcard.android.ui.theme.MemCardNavBar
import com.memcard.android.ui.theme.MemCardThemeColors

@Composable
fun MemCardNavHost(
    initialDeepLink: Uri? = null,
    pendingRoute: String? = null,
    onRouteConsumed: () -> Unit = {},
) {
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val navController = rememberNavController()
    val backStack by navController.currentBackStackEntryAsState()
    val currentRoute = backStack?.destination?.route ?: "home"
    val openConflicts by app.database.cachedConflictDao().observeOpenCount().collectAsState(initial = 0)

    val startDest = if (app.secretStore.isPaired() && initialDeepLink == null) "home" else "pairing"
    val showBottomBar = currentRoute in setOf("home", "games", "conflicts", "settings")

    LaunchedEffect(pendingRoute) {
        val target = pendingRoute ?: return@LaunchedEffect
        if (app.secretStore.isPaired()) {
            navController.navigate(target) {
                popUpTo("home") { saveState = true }
                launchSingleTop = true
                restoreState = true
            }
        }
        onRouteConsumed()
    }

    Scaffold(
        containerColor = MemCardThemeColors.Window,
        bottomBar = {
            if (showBottomBar) {
                MemCardNavBar(
                    currentRoute = currentRoute,
                    openConflictsCount = openConflicts,
                    onNavigate = { target ->
                        navController.navigate(target) {
                            popUpTo("home") { saveState = true }
                            launchSingleTop = true
                            restoreState = true
                        }
                    },
                )
            }
        },
    ) { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
        ) {
            NavHost(navController = navController, startDestination = startDest) {
                composable("pairing") {
                    PairingScreen(
                        initialDeepLink = initialDeepLink,
                        onPaired = {
                            navController.navigate("home") {
                                popUpTo("pairing") { inclusive = true }
                            }
                        },
                    )
                }
                composable("home") {
                    HomeScreen(
                        onOpenConflicts = { navController.navigate("conflicts") },
                        onOpenGame = { id -> navController.navigate("game/$id") },
                    )
                }
                composable("games") {
                    GamesScreen(
                        onOpenGame = { id -> navController.navigate("game/$id") },
                        onOpenManualWizard = { navController.navigate("manual_add") },
                    )
                }
                composable("conflicts") { ConflictsScreen() }
                composable("settings") {
                    SettingsScreen(onRepair = { navController.navigate("pairing") })
                }
                composable("manual_add") {
                    ManualAddWizardScreen(
                        onCancel = { navController.popBackStack() },
                        onSaved = { id ->
                            navController.popBackStack()
                            navController.navigate("game/$id")
                        },
                    )
                }
                composable(
                    route = "game/{gameId}",
                    arguments = listOf(navArgument("gameId") { type = NavType.LongType }),
                ) { entry ->
                    val id = entry.arguments?.getLong("gameId") ?: return@composable
                    GameDetailScreen(
                        gameId = id,
                        onBack = { navController.popBackStack() },
                        onOpenTimeline = { targetId -> navController.navigate("game/$targetId/timeline") },
                    )
                }
                composable(
                    route = "game/{gameId}/timeline",
                    arguments = listOf(navArgument("gameId") { type = NavType.LongType }),
                ) { entry ->
                    val id = entry.arguments?.getLong("gameId") ?: return@composable
                    GameTimelineScreen(
                        gameId = id,
                        onBack = { navController.popBackStack() },
                    )
                }
            }
        }
    }
}
