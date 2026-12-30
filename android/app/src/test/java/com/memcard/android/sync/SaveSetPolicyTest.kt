package com.memcard.android.sync

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Test

class SaveSetPolicyTest {
    @Test
    fun sharedDecisions() {
        val cases = JSONArray(requireNotNull(javaClass.getResourceAsStream("/save_set_decisions.json"))
            .bufferedReader().use { it.readText() })
        for (i in 0 until cases.length()) {
            val row = cases.getJSONObject(i)
            fun content(key: String) = if (row.isNull(key)) null else row.getString(key)
            val result = SaveSetPolicy.decide(
                content("base"), content("local"), content("remote"),
                row.optBoolean("readable", true), row.optBoolean("same_binding", true),
                row.optBoolean("playing", false),
            )
            assertEquals(row.getString("case"), row.getString("expect"), result.name.lowercase())
        }
    }
}
