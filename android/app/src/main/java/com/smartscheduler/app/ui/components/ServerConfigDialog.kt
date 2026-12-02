package com.smartscheduler.app.ui.components

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.smartscheduler.app.BuildConfig
import com.smartscheduler.app.SmartSchedulerApp
import com.smartscheduler.app.data.config.ServerConfigManager

@Composable
fun ServerConfigDialog(
    onDismiss: () -> Unit
) {
    val serverConfigManager = remember { SmartSchedulerApp.instance.serverConfigManager }
    var currentUrl by remember { mutableStateOf(serverConfigManager.serverUrl) }
    var errorText by remember { mutableStateOf<String?>(null) }

    AlertDialog(
        onDismissRequest = onDismiss,
        shape = RoundedCornerShape(16.dp),
        icon = {
            Icon(
                Icons.Default.Settings,
                contentDescription = "Server Settings",
                tint = MaterialTheme.colorScheme.primary
            )
        },
        title = {
            Text(
                "Backend Server Settings",
                fontWeight = FontWeight.Bold,
                style = MaterialTheme.typography.titleMedium
            )
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "Configure the backend server URL. If running via phone hotspot or Wi-Fi, enter your computer's IP address.",
                    fontSize = 13.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                OutlinedTextField(
                    value = currentUrl,
                    onValueChange = {
                        currentUrl = it
                        errorText = null
                    },
                    label = { Text("Server Base URL") },
                    placeholder = { Text("http://10.93.118.25:8000/") },
                    singleLine = true,
                    isError = errorText != null,
                    supportingText = errorText?.let { { Text(it, color = MaterialTheme.colorScheme.error) } },
                    modifier = Modifier.fillMaxWidth()
                )

                Text(
                    text = "Quick Presets:",
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedButton(
                        onClick = { currentUrl = ServerConfigManager.DEFAULT_HOTSPOT_URL },
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp)
                    ) {
                        Text("Hotspot IP", fontSize = 11.sp)
                    }

                    OutlinedButton(
                        onClick = { currentUrl = ServerConfigManager.EMULATOR_URL },
                        modifier = Modifier.weight(1f),
                        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp)
                    ) {
                        Text("Emulator", fontSize = 11.sp)
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val cleanUrl = currentUrl.trim()
                    if (cleanUrl.isBlank() || (!cleanUrl.startsWith("http://") && !cleanUrl.startsWith("https://"))) {
                        errorText = "URL must start with http:// or https://"
                        return@Button
                    }
                    if (!ServerConfigManager.isPermittedUrl(cleanUrl)) {
                        errorText = if (!BuildConfig.DEBUG) {
                            "Production builds require https:// (except localhost/10.0.2.2)"
                        } else {
                            "Invalid server URL"
                        }
                        return@Button
                    }
                    serverConfigManager.serverUrl = cleanUrl
                    onDismiss()
                },
                shape = RoundedCornerShape(8.dp)
            ) {
                Text("Save & Apply")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}
