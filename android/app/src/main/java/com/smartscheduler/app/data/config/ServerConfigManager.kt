package com.smartscheduler.app.data.config

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import com.smartscheduler.app.BuildConfig
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

class ServerConfigManager(context: Context) {

    private val prefs: SharedPreferences =
        context.getSharedPreferences("server_config_prefs", Context.MODE_PRIVATE)

    companion object {
        private const val KEY_SERVER_URL = "server_url"
        const val EMULATOR_URL = "http://10.0.2.2:8000/"
        const val DEFAULT_HOTSPOT_URL = "http://10.93.118.25:8000/"
        val PRODUCTION_URL: String = BuildConfig.PRODUCTION_BASE_URL
        private val PERMITTED_LOCAL_HOSTS = setOf("10.0.2.2", "localhost", "127.0.0.1")

        fun isPermittedUrl(url: String, isDebug: Boolean = BuildConfig.DEBUG): Boolean {
            val parsed = url.trim().toHttpUrlOrNull() ?: return false
            if (parsed.scheme == "https") return true
            if (isDebug && parsed.scheme == "http") return true
            return parsed.scheme == "http" && parsed.host in PERMITTED_LOCAL_HOSTS
        }

        fun isRunningOnEmulator(): Boolean {
            return (Build.BRAND.startsWith("generic") && Build.DEVICE.startsWith("generic"))
                    || Build.FINGERPRINT.startsWith("generic")
                    || Build.FINGERPRINT.startsWith("unknown")
                    || Build.HARDWARE.contains("goldfish")
                    || Build.HARDWARE.contains("ranchu")
                    || Build.MODEL.contains("google_sdk")
                    || Build.MODEL.contains("Emulator")
                    || Build.MODEL.contains("Android SDK built for x86")
                    || Build.MANUFACTURER.contains("Genymotion")
                    || Build.PRODUCT.contains("sdk_google")
                    || Build.PRODUCT.contains("google_sdk")
                    || Build.PRODUCT.contains("sdk")
                    || Build.PRODUCT.contains("sdk_x86")
                    || Build.PRODUCT.contains("vbox86p")
                    || Build.PRODUCT.contains("emulator")
                    || Build.PRODUCT.contains("simulator")
        }
    }

    var serverUrl: String
        get() {
            val saved = prefs.getString(KEY_SERVER_URL, null)
            if (!saved.isNullOrBlank()) {
                val normalized = if (saved.endsWith("/")) saved else "$saved/"
                if (isPermittedUrl(normalized)) {
                    return normalized
                }
            }
            return defaultServerUrl()
        }
        set(value) {
            val cleanUrl = value.trim().let { if (it.endsWith("/")) it else "$it/" }
            if (isPermittedUrl(cleanUrl)) {
                prefs.edit().putString(KEY_SERVER_URL, cleanUrl).apply()
            }
        }

    fun defaultServerUrl(): String {
        if (!BuildConfig.DEBUG) {
            return PRODUCTION_URL
        }
        return if (isRunningOnEmulator()) EMULATOR_URL else DEFAULT_HOTSPOT_URL
    }

    fun resetToDefault() {
        serverUrl = defaultServerUrl()
    }
}
