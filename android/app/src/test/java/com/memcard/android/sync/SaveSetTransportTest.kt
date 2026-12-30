package com.memcard.android.sync

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class SaveSetTransportTest {
    @get:Rule val tmp = TemporaryFolder()
    private val fixture = requireNotNull(javaClass.getResourceAsStream("/save_set_main.json"))
        .bufferedReader().use { it.readText() }

    @Test fun pythonContractAndStreamingRoundTrip() {
        MockWebServer().use { server ->
            val client = SaveSetTransport(server.url("/raw-v1/").newBuilder().host("127.0.0.1").build().toString(), "sample")
            val remote = JSONObject(fixture).getJSONObject("head")
            val receipt = remote.getJSONObject("receipt")
            server.enqueue(MockResponse().setBody(fixture))
            val head = client.head()
            assertEquals("Bearer sample", server.takeRequest().getHeader("Authorization"))
            server.enqueue(MockResponse().setBody("stage2"))
            val files = client.download(head, File(tmp.root, "in"))
            assertTrue(server.takeRequest().path!!.endsWith("/payload/"))
            assertEquals("stage", files.first().second.readText())
            val tree = SetTree.local(files.reversed())
            assertEquals(receipt.getString("content_id"), tree.content)
            server.enqueue(MockResponse().setBody(JSONObject().put("receipt", receipt).toString()))
            assertEquals(head.revision, client.publish(head.copy(revision = null, tree = null), tree,
                files.toMap(), receipt.getString("operation")))
            assertTrue(server.takeRequest().body.readUtf8().contains("stage2"))
            server.enqueue(MockResponse().setBody("""{"device":2,"ok":true,"revision":"${head.revision}"}"""))
            client.confirm(head)
            assertTrue(server.takeRequest().path!!.endsWith("/confirm/"))
        }
    }

    @Test fun rejectsChangedContentMalformedPathsAndRedirects() {
        for (path in listOf("../file", "bad\\name", "AUX", "a//b", "/root", "a.part")) {
            assertTrue(runCatching { SetEntry(path, 0, digest("")) }.isFailure)
        }
        val file = SetEntry("Foo", 0, digest(""))
        assertTrue(runCatching { SetTree(listOf(file, file.copy(path = "foo"))) }.isFailure)
        assertTrue(runCatching { SaveSetTransport("http://example.invalid/", "x") }.isFailure)
        MockWebServer().use { server ->
            val client = SaveSetTransport(server.url("/raw-v1/").newBuilder().host("127.0.0.1").build().toString(), "sample")
            server.enqueue(MockResponse().setBody(fixture))
            val head = client.head()
            for (text in listOf("stage", "wrong2", "stage2extra")) {
                server.enqueue(MockResponse().setBody(text))
                assertTrue(runCatching { client.download(head, tmp.newFolder()) }.isFailure)
            }
            server.enqueue(MockResponse().setResponseCode(302).setHeader("Location", server.url("/elsewhere")))
            server.enqueue(MockResponse().setBody(fixture))
            assertTrue(runCatching { client.head() }.isFailure)
            assertEquals(5, server.requestCount)
        }
    }
}
