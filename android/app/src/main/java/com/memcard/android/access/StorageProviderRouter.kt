package com.memcard.android.access

import com.memcard.android.domain.model.AccessLayer

class StorageProviderRouter(
    val publicProvider: PublicFileProvider,
    val safProvider: SafDocumentProvider,
    val shizukuProvider: ShizukuStorageProvider,
    val rootProvider: RootStorageProvider,
) {
    fun providerFor(layer: AccessLayer): SaveStorageProvider = when (layer) {
        AccessLayer.PUBLIC -> publicProvider
        AccessLayer.SAF -> safProvider
        AccessLayer.SHIZUKU -> shizukuProvider
        AccessLayer.ROOT -> rootProvider
    }

    fun providerForName(layerName: String): SaveStorageProvider =
        providerFor(runCatching { AccessLayer.valueOf(layerName.uppercase()) }.getOrDefault(AccessLayer.PUBLIC))
}
