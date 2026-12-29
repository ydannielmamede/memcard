package com.memcard.android.ui.pairing

import android.Manifest
import android.content.pm.PackageManager
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.google.zxing.BinaryBitmap
import com.google.zxing.MultiFormatReader
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import com.memcard.android.MemCardApp
import com.memcard.android.data.network.PairingInputNormalizer
import com.memcard.android.ui.theme.BrandMark
import com.memcard.android.ui.theme.MemCardThemeColors
import com.memcard.android.ui.theme.MemCardTokens
import com.memcard.android.ui.theme.PrimaryLimeButton
import com.memcard.android.ui.theme.SecondaryNeutralButton
import kotlinx.coroutines.launch

/** Tela 01 · Pareamento direto (sem carrossel promocional — Q30). */
@Composable
fun PairingScreen(
    initialDeepLink: Uri? = null,
    onPaired: () -> Unit,
) {
    val c = MemCardThemeColors
    val context = LocalContext.current
    val app = context.applicationContext as MemCardApp
    val scope = rememberCoroutineScope()

    var showManual by remember { mutableStateOf(false) }
    var scanning by remember { mutableStateOf(false) }
    var serverUrl by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }

    val normalizedUrl = PairingInputNormalizer.normalizeServerUrl(serverUrl)
    val normalizedCode = PairingInputNormalizer.normalizePairingCode(code)

    fun submitPairing(targetServer: String, targetCode: String) {
        if (busy) return
        val cleanUrl = PairingInputNormalizer.normalizeServerUrl(targetServer)
        val cleanCode = PairingInputNormalizer.normalizePairingCode(targetCode)
        if (cleanUrl.isBlank()) {
            errorMsg = "Informe um endereço de servidor válido (ex.: 192.168.0.52:8000)."
            return
        }
        if (cleanCode.length != 8) {
            errorMsg = "O código deve ter 8 caracteres (ex.: ABCD-2345)."
            return
        }
        busy = true
        errorMsg = null
        scope.launch {
            val claim = app.apiClient.claimPairing(
                serverUrl = cleanUrl,
                code = cleanCode,
                deviceName = android.os.Build.MODEL ?: "Android",
            )
            if (!claim.ok) {
                errorMsg = claim.error
                busy = false
                return@launch
            }
            app.secretStore.saveServerUrl(cleanUrl)
            app.secretStore.saveApiToken(claim.apiToken)
            app.secretStore.saveDeviceName(claim.deviceName)
            app.secretStore.saveDeviceSlug(claim.deviceSlug)
            if (claim.webdavAvailable) {
                val wd = app.apiClient.provisionWebDav(cleanUrl, claim.apiToken)
                if (wd.ok) {
                    app.secretStore.saveWebDavCredentials(wd.baseUrl, wd.username, wd.password)
                }
            }
            busy = false
            onPaired()
        }
    }

    LaunchedEffect(initialDeepLink) {
        if (initialDeepLink != null && initialDeepLink.scheme == "memcard" && initialDeepLink.host == "pair") {
            val srv = initialDeepLink.getQueryParameter("server").orEmpty()
            val cParam = initialDeepLink.getQueryParameter("code").orEmpty()
            if (srv.isNotBlank() && cParam.isNotBlank()) {
                serverUrl = srv
                code = cParam
                submitPairing(srv, cParam)
            }
        }
    }

    val camPermLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) scanning = true else showManual = true
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.Window)
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 24.dp, vertical = 32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(18.dp),
    ) {
        BrandMark(sizeDp = 56)
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Conectar ao MemCard", style = MaterialTheme.typography.headlineMedium, color = c.TextPrimary)
            Text(
                "Sincronize seus saves de Android, RetroArch e Recomps com seu servidor pessoal.",
                style = MaterialTheme.typography.bodyMedium,
                color = c.TextSecondary,
                textAlign = TextAlign.Center,
            )
        }

        if (scanning) {
            QrScannerBox(
                onDecoded = { raw ->
                    scanning = false
                    val uri = runCatching { Uri.parse(raw) }.getOrNull()
                    if (uri != null && uri.scheme == "memcard" && uri.host == "pair") {
                        val srv = uri.getQueryParameter("server").orEmpty()
                        val cParam = uri.getQueryParameter("code").orEmpty()
                        serverUrl = srv
                        code = cParam
                        submitPairing(srv, cParam)
                    } else {
                        errorMsg = "QR Code não reconhecido. Use o código da aba Conectar do Painel Web."
                    }
                },
            )
            TextButton(onClick = { scanning = false }) { Text("Cancelar câmera", color = c.TextSecondary) }
        } else if (showManual) {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(18.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    OutlinedTextField(
                        value = serverUrl,
                        onValueChange = { serverUrl = it },
                        label = { Text("Servidor MemCard") },
                        placeholder = { Text("http://192.168.0.52:8000") },
                        supportingText = {
                            Text("Ex.: 192.168.0.52:8000 ou https://saves.meudominio.com")
                        },
                        keyboardOptions = KeyboardOptions(
                            keyboardType = KeyboardType.Uri,
                            autoCorrectEnabled = false,
                        ),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = code,
                        onValueChange = { code = it.take(128) },
                        label = { Text("Código de 8 caracteres") },
                        placeholder = { Text("ABCD-2345") },
                        supportingText = if (normalizedCode.length == 8 && code.trim().uppercase() != normalizedCode) {
                            {
                                Text(
                                    "Código detectado: ${normalizedCode.take(4)}-${normalizedCode.takeLast(4)}",
                                    fontFamily = MemCardTokens.MonoFontFamily,
                                )
                            }
                        } else {
                            null
                        },
                        keyboardOptions = KeyboardOptions(
                            capitalization = KeyboardCapitalization.Characters,
                            autoCorrectEnabled = false,
                        ),
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
        } else {
            Surface(
                color = c.Panel,
                shape = RoundedCornerShape(20.dp),
                border = BorderStroke(1.dp, c.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(28.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    Icon(
                        Icons.Default.QrCodeScanner,
                        contentDescription = null,
                        tint = if (c.IsDark) c.ElectricLime else c.TextOnLime,
                        modifier = Modifier.size(96.dp),
                    )
                    Text(
                        "Abra a aba Conectar → Mobile no Painel Web e aponte a câmera para o QR Code.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = c.TextSecondary,
                        textAlign = TextAlign.Center,
                    )
                    Text(
                        "memcard://pair?server=…",
                        fontFamily = MemCardTokens.MonoFontFamily,
                        style = MaterialTheme.typography.labelSmall,
                        color = c.TextMuted,
                    )
                }
            }
        }

        if (errorMsg != null) {
            Surface(
                color = c.SurfaceError,
                border = BorderStroke(1.dp, c.BorderDanger),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    errorMsg!!,
                    color = c.StatusDanger,
                    style = MaterialTheme.typography.bodyMedium,
                    textAlign = TextAlign.Center,
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                )
            }
        }

        Spacer(Modifier.height(8.dp))

        if (showManual) {
            PrimaryLimeButton(
                text = if (busy) "Conectando…" else "Conectar aparelho",
                enabled = !busy && normalizedUrl.isNotBlank() && normalizedCode.length == 8,
                onClick = { submitPairing(serverUrl, code) },
            )
            SecondaryNeutralButton("Voltar ao QR Code", onClick = { showManual = false; errorMsg = null })
        } else {
            PrimaryLimeButton(
                text = if (busy) "Conectando…" else "Escanear QR Code",
                enabled = !busy,
                onClick = {
                    val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                    if (granted) scanning = true else camPermLauncher.launch(Manifest.permission.CAMERA)
                },
            )
            SecondaryNeutralButton("Inserir servidor e código", onClick = { showManual = true; errorMsg = null })
        }

        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Icon(Icons.Default.Lock, contentDescription = null, tint = c.TextMuted, modifier = Modifier.size(13.dp))
            Text("Tokens protegidos pelo Android Keystore", style = MaterialTheme.typography.labelSmall, color = c.TextMuted)
        }
    }
}

@Composable
private fun QrScannerBox(onDecoded: (String) -> Unit) {
    val lifecycleOwner = LocalLifecycleOwner.current
    val reader = remember { MultiFormatReader() }
    var decodedOnce by remember { mutableStateOf(false) }

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(280.dp)
            .clip(RoundedCornerShape(20.dp)),
    ) {
        AndroidView(
            factory = { ctx ->
                val previewView = PreviewView(ctx)
                val providerFuture = ProcessCameraProvider.getInstance(ctx)
                providerFuture.addListener({
                    val provider = providerFuture.get()
                    val preview = Preview.Builder().build().also {
                        it.setSurfaceProvider(previewView.surfaceProvider)
                    }
                    val analysis = ImageAnalysis.Builder()
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .build()
                        .also { ia ->
                            ia.setAnalyzer(ContextCompat.getMainExecutor(ctx)) { image ->
                                if (!decodedOnce) {
                                    val buffer = image.planes[0].buffer
                                    val data = ByteArray(buffer.remaining()).also { buffer.get(it) }
                                    val source = PlanarYUVLuminanceSource(
                                        data, image.width, image.height, 0, 0, image.width, image.height, false,
                                    )
                                    val bitmap = BinaryBitmap(HybridBinarizer(source))
                                    val res = runCatching { reader.decodeWithState(bitmap) }.getOrNull()
                                    if (res != null) {
                                        decodedOnce = true
                                        onDecoded(res.text)
                                    }
                                    reader.reset()
                                }
                                image.close()
                            }
                        }
                    runCatching {
                        provider.unbindAll()
                        provider.bindToLifecycle(lifecycleOwner, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                    }
                }, ContextCompat.getMainExecutor(ctx))
                previewView
            },
            modifier = Modifier.fillMaxSize(),
        )
    }
}
