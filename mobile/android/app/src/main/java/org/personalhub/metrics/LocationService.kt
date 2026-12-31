package org.personalhub.metrics

import android.Manifest
import android.app.*
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.hardware.Sensor
import android.hardware.SensorManager
import android.hardware.TriggerEvent
import android.hardware.TriggerEventListener
import android.os.*
import java.time.ZoneId
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.withLock

/** Explicit visible start only. Continues with the screen off; never starts at boot. */
class LocationService : Service(), LocationListener, SharedPreferences.OnSharedPreferenceChangeListener {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val updates = Channel<LocationFix>(16)
    private lateinit var manager: LocationManager
    private val session = UUID.randomUUID().toString()
    private val sampling = LocationSamplingState()
    private val adaptive = TravelSampling()
    private lateinit var sensors: SensorManager
    private var motionSensor: Sensor? = null
    private var motionArmed = false
    private var stopped = false
    @Volatile private var failed = false
    private val motionListener = object : TriggerEventListener() {
        override fun onTrigger(event: TriggerEvent) {
            handler.post {
                motionArmed = false
                if (!stopped && prefs.getBoolean("location_requested", false)) {
                    adaptive.motion(SystemClock.elapsedRealtimeNanos())
                    applySampling()
                }
            }
        }
    }
    @Volatile private var interval = LocationFilter.intervalSeconds(false)
    private var startedAtNanos = 0L
    private var lastObservedAtNanos = 0L
    @Volatile private var quality = "waiting for a fresh location; approximate fixes are retained"
    private val handler = Handler(Looper.getMainLooper())
    private val health = object : Runnable {
        override fun run() {
            if (failed || !prefs.getBoolean("location_requested", false)) return
            val now = SystemClock.elapsedRealtimeNanos()
            val age = (now - (lastObservedAtNanos.takeIf { it > 0 } ?: startedAtNanos)) / 1_000_000_000L
            if (age >= TravelStorage.signalTimeoutSeconds(interval)) {
                if (adaptive.stationary) {
                    adaptive.motion(now)
                    applySampling()
                }
                status.value = "${recordingLabel()} · no fresh location for ${age}s; check Location and signal"
            } else status.value = "${recordingLabel()} · $quality"
            handler.postDelayed(this, 5000)
        }
    }
    private val prefs by lazy { getSharedPreferences("metrics", MODE_PRIVATE) }

    override fun onCreate() {
        super.onCreate()
        manager = getSystemService(LOCATION_SERVICE) as LocationManager
        sensors = getSystemService(SENSOR_SERVICE) as SensorManager
        motionSensor = sensors.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION)
        prefs.registerOnSharedPreferenceChangeListener(this)
        scope.launch {
            val writer = LocationWriter(LocationDatabase.get(this@LocationService).locations())
            for (fix in updates) {
                try {
                    LocationHistory.guard.withLock {
                        if (
                            prefs.getBoolean("location_requested", false) &&
                                sampling.keep(fix, interval,
                                    allowNetwork = prefs.getBoolean("location_network_fallback", true))
                        ) {
                            val payload =
                                LocationFilter.payload(
                                    fix,
                                    session,
                                    prefs.getString("timezone", ZoneId.systemDefault().id)!!,
                                )
                            writer.save(
                                LocationPoint(
                                    payload.getString("record_id"),
                                    fix.atMillis,
                                    payload.toString(),
                                ),
                                System.currentTimeMillis(), SystemClock.elapsedRealtimeNanos(),
                                { filesDir.usableSpace },
                            )
                            sampling.saved(fix)
                            quality = if (fix.provider == "gps" && fix.accuracy <= 50)
                                "GPS fix saved" else "approximate ${fix.provider} fix saved"
                            quality += " (±${fix.accuracy.toInt()} m)"
                            status.value = "${recordingLabel()} · $quality"
                        }
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: TravelStorageUnavailable) {
                    failed = true
                    status.value = error.message!!
                    stopSelf()
                    break
                } catch (_: Exception) {
                    failed = true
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
        if (intent == null || (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED &&
            checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED)) {
            status.value = "Location permission is required for travel recording."
            stopSelf()
            return START_NOT_STICKY
        }
        interval = LocationFilter.intervalSeconds(prefs.getBoolean("location_detailed", false))
        droppedSamples.value = 0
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
            check(prefs.edit().putBoolean("location_requested", true).commit())
            applySampling(force = true)
            handler.removeCallbacks(health)
            handler.post(health)
        } catch (_: Exception) {
            status.value =
                "Could not start travel recording. Check location permission and the phone's Location setting."
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun recordingLabel(): String {
        val mode = if (!prefs.getBoolean("location_adaptive", true)) "fixed interval"
            else if (adaptive.stationary) "stationary" else "moving / checking movement"
        return "Recording travel every $interval seconds · $mode"
    }

    private fun applySampling(force: Boolean = false) {
        if (stopped || failed || !prefs.getBoolean("location_requested", false)) return
        val enabled = prefs.getBoolean("location_adaptive", true)
        if (enabled && adaptive.stationary && !motionArmed && motionSensor != null) {
            motionArmed = try { sensors.requestTriggerSensor(motionListener, motionSensor) }
                catch (_: Exception) { false }
        } else if ((!enabled || !adaptive.stationary) && motionArmed) {
            sensors.cancelTriggerSensor(motionListener, motionSensor)
            motionArmed = false
        }
        val selected = adaptive.intervalSeconds(enabled,
            prefs.getBoolean("location_detailed", false), motionArmed)
        if (!force && selected == interval) return
        interval = selected
        try { requestLocationUpdates() }
        catch (_: Exception) {
            failed = true
            status.value = "Travel recording could not apply settings. Check location permission."
            stopSelf()
        }
    }

    private fun requestLocationUpdates() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED &&
            checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) !=
            PackageManager.PERMISSION_GRANTED) {
            throw SecurityException("Location permission is required")
        }
        manager.removeUpdates(this)
        val fine = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        val fallback = prefs.getBoolean("location_network_fallback", true)
        val providers = listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)
            .filter { manager.allProviders.contains(it) &&
                ((it == LocationManager.GPS_PROVIDER && fine) ||
                    (it == LocationManager.NETWORK_PROVIDER && fallback)) }
        check(providers.isNotEmpty()) { "No permitted location provider" }
        // Subscribe even while GPS is disabled, so enabling it resumes observation.
        // A network-only start is valid; do not wait for satellite lock first.
        for (provider in providers) manager.requestLocationUpdates(
            provider, interval * 1000, 0f, this, Looper.getMainLooper())
        status.value = "${recordingLabel()} · $quality"
    }

    override fun onSharedPreferenceChanged(sharedPreferences: SharedPreferences?, key: String?) {
        if (key !in setOf("location_detailed", "location_network_fallback", "location_adaptive") ||
            !prefs.getBoolean("location_requested", false)) return
        handler.post {
            if (prefs.getBoolean("location_requested", false)) {
                try { applySampling(force = true) }
                catch (_: Exception) {
                    status.value = "Travel recording could not apply settings. Check location permission."
                    stopSelf()
                }
            }
        }
    }

    override fun onLocationChanged(location: Location) {
        val age = SystemClock.elapsedRealtimeNanos() - location.elapsedRealtimeNanos
        if (
            !location.hasAccuracy() ||
                age !in 0..30_000_000_000L ||
                location.elapsedRealtimeNanos < startedAtNanos
        )
            return
        val fix = LocationFix(
            location.latitude, location.longitude, location.accuracy.toDouble(), location.time,
            location.elapsedRealtimeNanos, location.provider ?: "gps",
            if (Build.VERSION.SDK_INT >= 31) location.isMock else location.isFromMockProvider,
        )
        if (!LocationFilter.valid(fix)) return
        lastObservedAtNanos = maxOf(lastObservedAtNanos, fix.elapsedNanos)
        adaptive.observe(fix)
        applySampling()
        val queued = updates.trySend(
            fix
        )
        if (queued.isFailure) {
            droppedSamples.value += 1
            status.value = "${recordingLabel()} · storage queue busy; a sample was dropped"
        }
    }

    override fun onProviderDisabled(provider: String) {
        status.value = "Recording travel every $interval seconds · $provider disabled; other enabled providers remain active"
    }

    override fun onProviderEnabled(provider: String) = Unit

    @Deprecated("Legacy Android callback")
    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        stopped = true
        sensors.cancelTriggerSensor(motionListener, motionSensor)
        manager.removeUpdates(this)
        handler.removeCallbacksAndMessages(null)
        prefs.unregisterOnSharedPreferenceChangeListener(this)
        prefs.edit().putBoolean("location_requested", false).commit()
        updates.close()
        scope.cancel()
        if (status.value.startsWith("Recording") || status.value.startsWith("Location provider"))
            status.value = "Travel recording paused"
        super.onDestroy()
    }

    companion object {
        val status = MutableStateFlow("Travel recording is off")
        val droppedSamples = MutableStateFlow(0)
    }
}
