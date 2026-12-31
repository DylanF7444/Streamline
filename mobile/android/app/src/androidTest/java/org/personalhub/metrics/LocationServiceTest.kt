package org.personalhub.metrics

import android.Manifest
import android.content.Context
import android.content.Intent
import android.location.Criteria
import android.location.Location
import android.location.LocationManager
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LocationServiceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    private fun shell(command: String) {
        ParcelFileDescriptor.AutoCloseInputStream(
                instrumentation.uiAutomation.executeShellCommand(command)
            )
            .bufferedReader()
            .use { it.readText() }
    }

    private fun waitFor(condition: () -> Boolean) {
        val deadline = SystemClock.elapsedRealtime() + 10000
        while (!condition() && SystemClock.elapsedRealtime() < deadline) Thread.sleep(50)
        assertTrue("Location lifecycle condition did not become ready: ${LocationService.status.value}", condition())
    }

    @Suppress("DEPRECATION")
    @Test
    fun visibleStartRecordsMockProviderFixAndPauseStopsCollection() =
        runBlocking<Unit>(Dispatchers.IO) {
            shell("pm grant ${context.packageName} ${Manifest.permission.ACCESS_COARSE_LOCATION}")
            shell("pm grant ${context.packageName} ${Manifest.permission.ACCESS_FINE_LOCATION}")
            shell("appops set ${context.packageName} android:mock_location allow")
            val manager = context.getSystemService(Context.LOCATION_SERVICE) as LocationManager
            val prefs = context.getSharedPreferences("metrics", Context.MODE_PRIVATE)
            LocationHistory.clear(context)
            prefs
                .edit()
                .putString("timezone", "UTC")
                .putBoolean("location_transfer", false)
                .putBoolean("location_adaptive", false)
                .putBoolean("location_detailed", false)
                .putBoolean("location_network_fallback", false)
                .commit()
            try {
                manager.addTestProvider(
                    LocationManager.GPS_PROVIDER,
                    false,
                    false,
                    false,
                    false,
                    true,
                    true,
                    true,
                    Criteria.POWER_LOW,
                    Criteria.ACCURACY_FINE,
                )
                manager.setTestProviderEnabled(LocationManager.GPS_PROVIDER, true)
                ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                    scenario.onActivity {
                        it.startForegroundService(Intent(it, LocationService::class.java))
                    }
                    // The saved request flag is committed before Android provider
                    // registration. Inject only after the listener is registered.
                    waitFor {
                        prefs.getBoolean("location_requested", false) &&
                            LocationService.status.value.startsWith("Recording travel every")
                    }
                    val fix =
                        Location(LocationManager.GPS_PROVIDER).apply {
                            latitude = 41.88
                            longitude = -87.63
                            accuracy = 10f
                            time = System.currentTimeMillis()
                            elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
                        }
                    manager.setTestProviderLocation(LocationManager.GPS_PROVIDER, fix)
                    waitFor {
                        runBlocking { LocationDatabase.get(context).locations().count() > 0 }
                    }
                    val saved = LocationDatabase.get(context).locations().page(0)
                    assertTrue(saved.isNotEmpty())
                    assertTrue(org.json.JSONObject(saved.first().payload).getBoolean("mocked"))
                    prefs.edit().putBoolean("location_detailed", true).commit()
                    waitFor { LocationService.status.value.contains("every 5 seconds") }
                    prefs.edit().putBoolean("location_adaptive", true).commit()
                    waitFor { LocationService.status.value.contains("moving / checking movement") }
                    prefs.edit().putBoolean("location_requested", false).commit()
                    context.stopService(Intent(context, LocationService::class.java))
                    waitFor { LocationService.status.value == "Travel recording paused" }
                    assertTrue(LocationHistory.sync(context).contains("uploads are off"))
                    LocationHistory.clear(context)
                    assertEquals(0, LocationDatabase.get(context).locations().count())
                }
            } finally {
                context.stopService(Intent(context, LocationService::class.java))
                manager.removeTestProvider(LocationManager.GPS_PROVIDER)
                shell("appops set ${context.packageName} android:mock_location default")
                LocationHistory.clear(context)
            }
        }
}
