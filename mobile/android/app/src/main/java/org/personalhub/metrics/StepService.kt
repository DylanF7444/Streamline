package org.personalhub.metrics

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.provider.Settings
import java.time.Instant
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch

/** Starts only from the visible Start counting action; no boot receiver or location. */
class StepService : Service(), SensorEventListener {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val samples = Channel<Pair<CounterCheckpoint, Instant>>(Channel.CONFLATED)
    private lateinit var sensors: SensorManager
    @Volatile private var freshStart = false

    override fun onCreate() {
        super.onCreate()
        sensors = getSystemService(SENSOR_SERVICE) as SensorManager
        scope.launch {
            for ((sample, instant) in samples) {
                try {
                    StepProfile.record(this@StepService, sample, instant, freshStart)
                    freshStart = false
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    state.value = "Storage unavailable; counting stopped. Open the app to retry."
                    stopSelf()
                    break
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val sensor = sensors.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)
        freshStart = intent != null
        if (
            !StepProfile.phone(this) ||
                sensor == null ||
                (Build.VERSION.SDK_INT >= 29 &&
                    checkSelfPermission(Manifest.permission.ACTIVITY_RECOGNITION) !=
                        PackageManager.PERMISSION_GRANTED)
        ) {
            state.value = "Counting unavailable. Check the motion permission and phone sensor."
            stopSelf()
            return START_NOT_STICKY
        }
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel("steps", "Step counting", NotificationManager.IMPORTANCE_LOW)
                .apply {
                    description = "Shown while Personal Hub counts steps on this phone"
                    setShowBadge(false)
                }
        )
        val open =
            PendingIntent.getActivity(
                this,
                0,
                Intent(this, MainActivity::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        val notification =
            Notification.Builder(this, "steps")
                .setSmallIcon(R.drawable.ic_steps)
                .setContentTitle("Personal Hub step counter")
                .setContentText("Counting on this phone. Open to review or pause.")
                .setContentIntent(open)
                .setOngoing(true)
                .setVisibility(Notification.VISIBILITY_SECRET)
                .build()
        try {
            if (Build.VERSION.SDK_INT >= 34)
                startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
            else startForeground(1, notification)
            if (!sensors.registerListener(this, sensor, SensorManager.SENSOR_DELAY_NORMAL)) {
                state.value =
                    "The phone could not start its step sensor. Try Health Connect instead."
                stopSelf()
                return START_NOT_STICKY
            }
            state.value = "Counting on this phone"
            return START_STICKY
        } catch (_: SecurityException) {
            state.value = "Motion permission was removed; counting stopped."
            stopSelf()
            return START_NOT_STICKY
        }
    }

    override fun onSensorChanged(event: SensorEvent) {
        val count = event.values.firstOrNull() ?: return
        if (!count.isFinite() || count < 0) return
        val boot = Settings.Global.getInt(contentResolver, Settings.Global.BOOT_COUNT, 0)
        // Sensor timestamps use elapsed realtime. Preserve the event's date when batched.
        val age = (SystemClock.elapsedRealtimeNanos() - event.timestamp).coerceAtLeast(0)
        samples.trySend(
            CounterCheckpoint(
                counter = count.toLong(),
                boot = boot,
                elapsedNanos = event.timestamp,
            ) to Instant.now().minusNanos(age)
        )
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        sensors.unregisterListener(this)
        samples.close()
        scope.cancel()
        if (state.value == "Counting on this phone") state.value = "Counting paused"
        super.onDestroy()
    }

    companion object {
        val state = MutableStateFlow("Counting paused. Tap Start counting after a phone restart.")
    }
}
