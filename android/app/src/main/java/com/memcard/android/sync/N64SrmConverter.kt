package com.memcard.android.sync

/**
 * Port direto de panel/saves/services/converters.py para conversão N64
 * raw (.eep / .sra / .fla / .mpk / .bin) <-> .srm (Mupen64Plus-Next, 0x48800 bytes).
 */
object N64SrmConverter {
    const val SRM_TOTAL_SIZE: Int = 0x48800 // 296.960 bytes

    data class Region(val offset: Int, val size: Int, val extension: String)

    val REGIONS: Map<String, Region> = mapOf(
        "eeprom" to Region(0x00000, 0x00800, ".eep"),
        "mpk" to Region(0x00800, 0x08000, ".mpk"),
        "sram" to Region(0x20800, 0x08000, ".sra"),
        "flashram" to Region(0x28800, 0x20000, ".fla"),
    )

    private val SIZE_TO_TYPE: Map<Int, String> = mapOf(
        512 to "eeprom",
        2048 to "eeprom",
        32768 to "sram",
        131072 to "flashram",
    )

    fun swapWords32(data: ByteArray): ByteArray {
        require(data.size % 4 == 0) { "Dados precisam ser múltiplos de 4 bytes para swap32." }
        val out = ByteArray(data.size)
        var i = 0
        while (i < data.size) {
            out[i] = data[i + 3]
            out[i + 1] = data[i + 2]
            out[i + 2] = data[i + 1]
            out[i + 3] = data[i]
            i += 4
        }
        return out
    }

    private fun regionHasData(bytes: ByteArray, offset: Int, size: Int): Boolean {
        for (i in offset until (offset + size)) {
            val v = bytes[i].toInt() and 0xFF
            if (v != 0x00 && v != 0xFF) return true
        }
        return false
    }

    fun rawToSrm(
        rawData: ByteArray,
        saveType: String = "auto",
        baseSrm: ByteArray? = null,
        swap32: Boolean = false,
        sourceExt: String = "",
    ): Pair<ByteArray, String> {
        val resolved = if (saveType.equals("auto", ignoreCase = true)) {
            when (sourceExt.lowercase()) {
                ".mpk" -> "mpk"
                ".eep" -> "eeprom"
                ".sra" -> "sram"
                ".fla" -> "flashram"
                else -> SIZE_TO_TYPE[rawData.size]
                    ?: throw IllegalArgumentException("Tipo N64 desconhecido para ${rawData.size} bytes.")
            }
        } else {
            saveType.lowercase()
        }

        val region = REGIONS[resolved]
            ?: throw IllegalArgumentException("Tipo N64 inválido: $resolved")

        val payload = if (swap32) swapWords32(rawData) else rawData
        require(payload.size <= region.size) {
            "Save raw (${payload.size} B) excede a região $resolved (${region.size} B)."
        }

        val buf = if (baseSrm != null) {
            require(baseSrm.size == SRM_TOTAL_SIZE) {
                ".srm base inválido: esperado $SRM_TOTAL_SIZE B, obtido ${baseSrm.size} B."
            }
            baseSrm.copyOf()
        } else {
            ByteArray(SRM_TOTAL_SIZE) { 0xFF.toByte() }
        }

        buf.fill(0xFF.toByte(), region.offset, region.offset + region.size)
        System.arraycopy(payload, 0, buf, region.offset, payload.size)
        return buf to resolved
    }

    fun srmToRaw(
        srmData: ByteArray,
        saveType: String = "auto",
        eepromSize: Int = 2048,
        swap32: Boolean = false,
    ): Triple<ByteArray, String, String> {
        require(srmData.size == SRM_TOTAL_SIZE) {
            ".srm N64 inválido: esperado $SRM_TOTAL_SIZE B, obtido ${srmData.size} B."
        }
        val resolved = if (saveType.equals("auto", ignoreCase = true)) {
            listOf("flashram", "sram", "eeprom", "mpk").firstOrNull { key ->
                val r = REGIONS.getValue(key)
                regionHasData(srmData, r.offset, r.size)
            } ?: throw IllegalArgumentException("Nenhuma região preenchida encontrada no .srm.")
        } else {
            saveType.lowercase()
        }
        val region = REGIONS[resolved]
            ?: throw IllegalArgumentException("Tipo N64 inválido: $resolved")
        var chunk = srmData.copyOfRange(region.offset, region.offset + region.size)
        if (resolved == "eeprom" && (eepromSize == 512 || eepromSize == 2048)) {
            chunk = chunk.copyOfRange(0, eepromSize)
        }
        if (swap32) {
            chunk = swapWords32(chunk)
        }
        return Triple(chunk, resolved, region.extension)
    }
}
