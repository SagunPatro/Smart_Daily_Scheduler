package com.smartscheduler.app.data.api

import com.smartscheduler.app.data.config.ServerConfigManager
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HostSelectionInterceptorTest {

    private fun executeInterceptedRequest(
        targetBaseUrl: String,
        originalRequest: Request
    ): Request {
        var capturedRequest: Request? = null
        val client = OkHttpClient.Builder()
            .addInterceptor(HostSelectionInterceptor { targetBaseUrl })
            .addInterceptor { chain ->
                capturedRequest = chain.request()
                Response.Builder()
                    .request(chain.request())
                    .protocol(Protocol.HTTP_1_1)
                    .code(200)
                    .message("OK")
                    .body("{}".toResponseBody("application/json".toMediaType()))
                    .build()
            }
            .build()

        client.newCall(originalRequest).execute().close()
        return capturedRequest!!
    }

    @Test
    fun `switching to production HTTPS preserves path query headers and body`() {
        val body = """{"task_name":"Study","duration":30}"""
            .toRequestBody("application/json".toMediaType())
        val original = Request.Builder()
            .url("http://10.0.2.2:8000/schedule?save=true&mode=strict")
            .header("Authorization", "Bearer test-jwt-token")
            .post(body)
            .build()

        val rewritten = executeInterceptedRequest("https://api.smartscheduler.app/", original)

        assertEquals("https", rewritten.url.scheme)
        assertEquals("api.smartscheduler.app", rewritten.url.host)
        assertEquals(443, rewritten.url.port)
        assertEquals("/schedule", rewritten.url.encodedPath)
        assertEquals("save=true&mode=strict", rewritten.url.encodedQuery)
        assertEquals("POST", rewritten.method)
        assertEquals("Bearer test-jwt-token", rewritten.header("Authorization"))
        assertEquals(body.contentLength(), rewritten.body?.contentLength())
    }

    @Test
    fun `switching to physical device LAN URL updates host and port while preserving path`() {
        val original = Request.Builder()
            .url("http://10.0.2.2:8000/schedules/42?include_warnings=true")
            .get()
            .build()

        val rewritten = executeInterceptedRequest("http://10.93.118.25:8000/", original)

        assertEquals("http", rewritten.url.scheme)
        assertEquals("10.93.118.25", rewritten.url.host)
        assertEquals(8000, rewritten.url.port)
        assertEquals("/schedules/42", rewritten.url.encodedPath)
        assertEquals("include_warnings=true", rewritten.url.encodedQuery)
        assertEquals("GET", rewritten.method)
    }

    @Test
    fun `isPermittedUrl restricts cleartext HTTP in release while allowing local dev in debug`() {
        // Debug allows HTTPS, emulator, and LAN HTTP
        assertTrue(ServerConfigManager.isPermittedUrl("https://api.smartscheduler.app/", isDebug = true))
        assertTrue(ServerConfigManager.isPermittedUrl("http://10.0.2.2:8000/", isDebug = true))
        assertTrue(ServerConfigManager.isPermittedUrl("http://10.93.118.25:8000/", isDebug = true))

        // Release allows HTTPS and explicit loopback/emulator, blocks LAN and remote HTTP
        assertTrue(ServerConfigManager.isPermittedUrl("https://api.smartscheduler.app/", isDebug = false))
        assertTrue(ServerConfigManager.isPermittedUrl("http://10.0.2.2:8000/", isDebug = false))
        assertTrue(ServerConfigManager.isPermittedUrl("http://localhost:8000/", isDebug = false))
        assertTrue(ServerConfigManager.isPermittedUrl("http://127.0.0.1:8000/", isDebug = false))
        assertFalse(ServerConfigManager.isPermittedUrl("http://10.93.118.25:8000/", isDebug = false))
        assertFalse(ServerConfigManager.isPermittedUrl("http://api.smartscheduler.app/", isDebug = false))
    }
}
