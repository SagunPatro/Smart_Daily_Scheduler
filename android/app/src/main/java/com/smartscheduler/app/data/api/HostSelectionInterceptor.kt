package com.smartscheduler.app.data.api

import com.smartscheduler.app.data.config.ServerConfigManager
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.Interceptor
import okhttp3.Response

/**
 * Interceptor that dynamically swaps the host, scheme, and port of outgoing
 * requests to match the current server URL configured by the user in ServerConfigManager.
 */
class HostSelectionInterceptor(
    private val serverUrlProvider: () -> String
) : Interceptor {

    constructor(serverConfigManager: ServerConfigManager) : this({ serverConfigManager.serverUrl })

    override fun intercept(chain: Interceptor.Chain): Response {
        var request = chain.request()
        val configuredUrl = serverUrlProvider().toHttpUrlOrNull()
        if (configuredUrl != null) {
            val newUrl = request.url.newBuilder()
                .scheme(configuredUrl.scheme)
                .host(configuredUrl.host)
                .port(configuredUrl.port)
                .build()
            request = request.newBuilder().url(newUrl).build()
        }
        return chain.proceed(request)
    }
}
