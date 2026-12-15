package org.personalhub.metrics

import android.Manifest
import android.app.*
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.*
import java.time.ZoneId
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.withLock

/** Explicit visible start only. Continues with the screen off; never starts at boot. */
class LocationService : Service(), LocationListener {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val updates = Channel<LocationFix>(16)
    private lateinit var manager: LocationManager
    private val session = UUID.randomUUID().toString()
    private var previous: LocationFix? = null
    private var interval = LocationFilter.intervalSeconds(false)
    private var startedAtNanos = 0L
    private val prefs by lazy { getSharedPreferences("metrics", MODE_PRIVATE) }

    override fun onCreate() {
        super.onCreate()
        manager = getSystemService(LOCATION_SERVICE) as LocationManager
        scope.launch {
            for (fix in updates) {
                try {
                    LocationHistory.guard.withLock {
                        if (
                            prefs.getBoolean("location_requested", false) &&
                                LocationFilter.keep(previous, fix, interval)
                        ) {
                            val dao = LocationDatabase.get(this@LocationService).locations()
                            dao.prune(System.currentTimeMillis() - 90L * 86400000)
                            check(dao.count() < 100000) { "location storage full" }
                            val payload =
                                LocationFilter.payload(
                                    fix,
                                    session,
                                    prefs.getString("timezone", ZoneId.systemDefault().id)!!,
                                )
                            dao.put(
                                LocationPoint(
                                    payload.getString("record_id"),
                                    fix.atMillis,
                                    payload.toString(),
                                )
                            )
                            previous = fix
                            status.value = "Recording travel history on this phone"
                        }
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    status.value =
                        "Location storage unavailable or full. Recording stopped; saved data is preserved."
                    stopSelf()
                    break
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "pause") {
            stopSelf()
            return START_NOT_STICKY
        }
        if (
            intent == null ||
                (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) !=
                    PackageManager.PERMISSION_GRANTED &&
                    checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) !=
                        PackageManager.PERMISSION_GRANTED)
        ) {
            status.value = "Location permission is required. Start recording from the open app."
            stopSelf()
            return START_NOT_STICKY
        }
        interval = LocationFilter.intervalSeconds(prefs.getBoolean("location_detailed", false))
        startedAtNanos = SystemClock.elapsedRealtimeNanos()
        val notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel("location", "Travel recording", NotificationManager.IMPORTANCE_LOW)
        )
        val open =
            PendingIntent.getActivity(
                this,
                2,
                Intent(this, MainActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
        val pause =
            PendingIntent.getService(
                this,
                3,
                Intent(this, LocationService::class.java).setAction("pause"),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
        val notification =
            Notification.Builder(this, "location")
                .setSmallIcon(R.drawable.ic_steps)
                .setContentTitle("Personal Hub is recording location")
                .setContentText("Travel recording is on. Tap Pause to stop.")
                .setContentIntent(open)
                .addAction(Notification.Action.Builder(null, "Pause recording", pause).build())
                .setOngoing(true)
                .setVisibility(Notification.VISIBILITY_SECRET)
                .build()
        try {
            if (Build.VERSION.SDK_INT >= 29)
                startForeground(2, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
            else startForeground(2, notification)
            val providers =
                listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER).filter {
                    manager.allProviders.contains(it) &&
                        manager.isProviderEnabled(it) &&
                        (it != LocationManager.GPS_PROVIDER ||
                            checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
                                PackageManager.PERMISSION_GRANTED)
                }
            check(providers.isNotEmpty()) { "enable phone location" }
            check(prefs.edit().putBoolean("location_requested", true).commit())
            for (provider in providers) manager.requestLocationUpdates(
                provider,
                interval * 1000,
                0f,
                this,
                Looper.getMainLooper(),
            )
            status.value = "Recording enabled; waiting for a location fix"
        } catch (_: Exception) {
            status.value =
                "Could not start travel recording. Check location permission and the phone's Location setting."
            stopSelf()
        }
        return START_NOT_STICKY
    }

    override fun onLocationChanged(location: Location) {
        val age = SystemClock.elapsedRealtimeNanos() - location.elapsedRealtimeNanos
        if (
            !location.hasAccuracy() ||
                age !in 0..30_000_000_000L ||
                location.elapsedRealtimeNanos < startedAtNanos
        )
            return
        updates.trySend(
            LocationFix(
                location.latitude,
                location.longitude,
                location.accuracy.toDouble(),
                location.time,
                location.elapsedRealtimeNanos,
                location.provider ?: "gps",
                if (Build.VERSION.SDK_INT >= 31) location.isMock else location.isFromMockProvider,
            )
        )
    }

    override fun onProviderDisabled(provider: String) {
        status.value = "Location provider disabled; recording may have gaps."
    }

    override fun onProviderEnabled(provider: String) = Unit

    @Deprecated("Legacy Android callback")
    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        manager.removeUpdates(this)
        prefs.edit().putBoolean("location_requested", false).commit()
        updates.close()
        scope.cancel()
        if (status.value.startsWith("Recording") || status.value.startsWith("Location provider"))
            status.value = "Travel recording paused"
        super.onDestroy()
    }

    companion object {
        val status = MutableStateFlow("Travel recording is off")
    }
}
