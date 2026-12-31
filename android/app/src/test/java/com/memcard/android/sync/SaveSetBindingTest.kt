package com.memcard.android.sync

import com.memcard.android.data.db.MonitoredGameEntity
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SaveSetBindingTest {
    @get:Rule val tmp = TemporaryFolder()
    private fun game(root: File) = MonitoredGameEntity(
        id = 1, title = "Pilot", category = "ANDROID", accessLayer = "PUBLIC",
        rootPath = root.absolutePath, remoteTargetPath = "android/pilot",
    )

    @Test fun restartReusesOperationAndRefusesChangedBinding() {
        val fixture = requireNotNull(javaClass.getResourceAsStream("/save_set_main.json"))
            .bufferedReader().use { it.readText() }
        MockWebServer().use { server ->
            val url = "http://127.0.0.1:${server.port}"
            val state = File(tmp.root, "link.json")
            val folder = tmp.newFolder()
            val game = game(folder)
            server.enqueue(MockResponse().setBody(fixture))
            val bound = SaveSetBinding.bind(state, game, url, "private-token", 1, "default", "default", "raw-v1")
            assertFalse(state.readText().contains("private-token"))
            server.enqueue(MockResponse().setBody(fixture))
            val head = bound.head()
            val operation = bound.operation("one", head)
            val resumed = SaveSetBinding.open(state, game, url, "new-token")
            assertEquals(operation, resumed.operation("one", head))
            assertNotEquals(operation, resumed.operation("two", head))
            assertTrue(runCatching { SaveSetBinding.open(state, game.copy(rootPath = "/other"), url, "new") }.isFailure)
            assertTrue(runCatching { SaveSetBinding.open(state, game, "$url/other", "new") }.isFailure)
            server.enqueue(MockResponse().setBody(JSONObject(fixture).put("device", 3).toString()))
            assertTrue(runCatching { resumed.head() }.isFailure)
            folder.delete()
            assertTrue(runCatching { resumed.inspect(game) }.isFailure)
        }
    }

    @Test fun recoveredReceiptDoesNotMarkNewerHeadAsApplied() {
        val fixture = requireNotNull(javaClass.getResourceAsStream("/save_set_main.json"))
            .bufferedReader().use { it.readText() }
        MockWebServer().use { server ->
            val url = "http://127.0.0.1:${server.port}"
            val file = File(tmp.root, "link.json")
            val game = game(tmp.newFolder())
            server.enqueue(MockResponse().setBody(fixture))
            val link = SaveSetBinding.bind(file, game, url, "token", 1, "default", "main", "raw-v1")
            server.enqueue(MockResponse().setBody(fixture))
            val old = link.head()
            val content = digest("previous upload")
            val operation = link.operation(content, old)
            val revision = java.util.UUID.randomUUID().toString()
            val prior = JSONObject().put("device", old.device).put("set", old.set)
                .put("revision", revision).put("head_at_decision", revision)
                .put("accepted", true).put("content_id", content).put("operation", operation)
            server.enqueue(MockResponse().setBody(JSONObject(fixture).put("operation_receipt", prior).toString()))
            val restarted = SaveSetBinding.open(file, game, url, "token")
            val current = restarted.head()
            assertEquals(content, restarted.comparisonBase(current))
            assertEquals(revision, current.recoveredRevision)
            assertNull(restarted.base)
            assertEquals(SaveSetPolicy.Decision.APPLY, SaveSetPolicy.decide(
                restarted.comparisonBase(current), content, current.tree?.content, true, true, false))
            assertEquals(SaveSetPolicy.Decision.CONFLICT, SaveSetPolicy.decide(
                restarted.comparisonBase(current), digest("offline"), current.tree?.content, true, true, false))
        }
    }

    @Test fun choiceSurvivesRestartButCannotUndoAfterAnotherRevisionOrEdit() {
        val fixture = requireNotNull(javaClass.getResourceAsStream("/save_set_main.json"))
            .bufferedReader().use { it.readText() }
        MockWebServer().use { server ->
            val url = "http://127.0.0.1:${server.port}"
            val file = File(tmp.root, "state.json")
            val game = game(tmp.newFolder())
            server.enqueue(MockResponse().setBody(fixture))
            val link = SaveSetBinding.bind(file, game, url, "token", 1, "default", "main", "raw-v1")
            server.enqueue(MockResponse().setBody(fixture))
            val head = link.head().copy(confirmed = true)
            val current = requireNotNull(head.tree)
            val alternate = current.files.mapIndexed { index, item ->
                item.path to tmp.newFile("alternative-$index").apply { writeText("previous-$index") }
            }
            val expected = requireNotNull(SetTree.local(alternate).content)
            link.preserveChoice(game.id, alternate, requireNotNull(current.content), expected, revision = head.revision)
            assertNull(link.undoRevision)
            link.acknowledge(head)
            val reopened = SaveSetBinding.open(file, game, url, "token")
            val revision = requireNotNull(reopened.undoRevision)
            assertEquals(head.revision, revision)
            val restored = reopened.undoFiles(game.id, head, current, revision, tmp.newFolder())
            assertEquals(expected, SetTree.local(restored).content)
            assertTrue(runCatching { reopened.undoFiles(game.id, head, SetTree.local(alternate), revision, tmp.newFolder()) }.isFailure)
            assertTrue(runCatching { reopened.undoFiles(game.id, head.copy(confirmed = false), current, revision, tmp.newFolder()) }.isFailure)
            val next = head.copy(revision = java.util.UUID.randomUUID().toString())
            assertTrue(runCatching { reopened.undoFiles(game.id, next, current, revision, tmp.newFolder()) }.isFailure)
            reopened.acknowledge(next)
            assertNull(reopened.undoRevision)
            val operation = java.util.UUID.randomUUID().toString()
            reopened.preserveChoice(game.id, alternate, requireNotNull(current.content), expected, operation = operation)
            reopened.acknowledge(head.copy(localOperation = null))
            assertNull(reopened.undoRevision)
            reopened.preserveChoice(game.id, alternate, requireNotNull(current.content), expected, operation = operation)
            reopened.acknowledge(next.copy(localOperation = operation))
            assertEquals(next.revision, reopened.undoRevision)
        }
    }

    @Test fun retroArchOptInDoesNotIncludeStateFiles() {
        val folder = tmp.newFolder()
        File(folder, "sample.state1").writeText("paused")
        val state = File(tmp.root, "link.json")
        val result = runCatching {
            SaveSetBinding.bind(state, game(folder), "http://127.0.0.1:1", "token", 1,
                "default", "default", "retroarch-sram-v1")
        }
        assertTrue(result.exceptionOrNull() is IllegalStateException)
        assertFalse(state.exists())
    }

    @Test fun liveDjangoReturnsProgressToLinux() {
        val fixture = System.getenv("MEMCARD_ANDROID_TEST")
        org.junit.Assume.assumeNotNull(fixture)
        val data = JSONObject(requireNotNull(fixture))
        val state = File(tmp.root, "state.json")
        val root = tmp.newFolder()
        val game = game(root)
        val binding = SaveSetBinding.bind(state, game, data.getString("url"), data.getString("key"),
            data.getLong("game"), "demo", "android", "raw-v1")
        val head = binding.head()
        val staged = binding.transport.download(head, tmp.newFolder())
        assertEquals("from-linux", staged.single().second.readText())
        val local = File(root, "slot.sav")
        staged.single().second.copyTo(local)
        assertEquals(head.tree!!.content, SetTree.local(listOf("slot.sav" to local)).content)
        binding.transport.confirm(head)
        binding.acknowledge(head)
        assertTrue(binding.head().confirmed)
        local.writeText("from-android")
        val tree = SetTree.local(listOf("slot.sav" to local))
        val operation = binding.operation(tree.content!!, head)
        val revision = binding.transport.publish(head, tree, mapOf("slot.sav" to local), operation)
        val published = binding.head()
        assertEquals(revision, published.revision)
        assertEquals(tree.content, published.tree!!.content)
        binding.transport.confirm(published)
        assertTrue(binding.head().confirmed)
    }
}
