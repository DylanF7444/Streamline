package org.personalhub.metrics

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorManager
import android.os.Build
import android.os.Bundle
import android.os.ext.SdkExtensions
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.StepsRecord
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import java.text.NumberFormat
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlinx.coroutines.*
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private val prefs by lazy { getSharedPreferences("metrics", MODE_PRIVATE) }
    private var status by
        mutableStateOf("Start counting, then connect to Personal Hub when you are ready.")
    private var busy by mutableStateOf(false)
    private var exporting by mutableStateOf(false)
    private var exportOffset = 0
    private var exportCount = 0
    private var exportPart = 1
    private var exportPassphrase = ""
    private var exportBytes: ByteArray? = null
    private var exportLocations = false
    private var pendingFolderPassphrase: String? = null
    private var pendingFolderPassphraseRequired = true
    private var folderConfigRefresh by mutableIntStateOf(0)
    private val folderPicker =
        registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
            val selectedPassphrase = pendingFolderPassphrase
            val passphraseRequired = pendingFolderPassphraseRequired
            pendingFolderPassphrase = null
            pendingFolderPassphraseRequired = true
            if (uri == null) {
                status = "Shared-folder selection canceled. No phone data was uploaded."
            } else if (passphraseRequired != (selectedPassphrase != null)) {
                status = "Folder setup was interrupted. Choose the folder again and re-enter its protection. No phone data was uploaded."
            } else {
                action {
                    try {
                        PhoneFolderSync.configure(this@MainActivity, uri, selectedPassphrase)
                        withContext(Dispatchers.Main) {
                            folderConfigRefresh += 1
                            status = "Shared folder saved. Choose phone data categories, then upload when ready."
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        withContext(Dispatchers.Main) {
                            status = "Folder setup failed. Choose the same shared folder and protection used by Windows, then retry."
                        }
                    }
                }
            }
        }
    private val locationPermission =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
            if (
                grants[Manifest.permission.ACCESS_FINE_LOCATION] == true ||
                    grants[Manifest.permission.ACCESS_COARSE_LOCATION] == true
            )
                startTravel()
            else status = "Location permission was not granted. Travel recording stays off."
        }
    private val motionPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) startCounting()
            else status = "Motion permission is needed to count steps on this phone."
        }
    private val notificationPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            status =
                if (granted) "Counting notification allowed."
                else "Notification hidden by Android. Counting can still run."
        }
    private val permission =
        registerForActivityResult(PermissionController.createRequestPermissionResultContract()) {
            status = "Permissions updated. You can collect with the permissions you granted."
        }
    private val createDocument =
        registerForActivityResult(
            ActivityResultContracts.CreateDocument("application/octet-stream"),
        ) { uri ->
            if (uri == null) {
                exportBytes = null
                exportPassphrase = ""
                exporting = false
                status = "Export cancelled; queued readings are preserved."
            } else {
                action {
                    val bytes =
                        checkNotNull(exportBytes) {
                            "Export was interrupted; start another export."
                        }
                    contentResolver.openOutputStream(uri, "w")!!.use { it.write(bytes) }
                    exportBytes = null
                    exportOffset += exportCount
                    exportPart += 1
                    prepareExport()
                }
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        if (!prefs.contains("step_source"))
            prefs
                .edit()
                .putString("step_source", if (prefs.contains("source")) "health" else "phone")
                .commit()
        if (!prefs.contains("source"))
            prefs.edit().putString("source", UUID.randomUUID().toString()).commit()
        if (!prefs.contains("timezone"))
            prefs.edit().putString("timezone", ZoneId.systemDefault().id).commit()
        StepProfile.source(this)
        Collector.schedule(this)
        AutoSync.schedule(this)
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                launch {
                    while (isActive) {
                        try {
                            withContext(Dispatchers.IO) {
                                ScreenTimeHistory(this@MainActivity).collect()
                            }
                        } catch (cancelled: CancellationException) {
                            throw cancelled
                        } catch (_: Exception) {
                            status =
                                "Screen time could not refresh. Saved history is preserved; check Usage access."
                        }
                        delay(30_000)
                    }
                }
                launch {
                    while (isActive) {
                        if (
                            !busy && !exporting && AutoSync.isDue(this@MainActivity)
                        )
                            action { AutoSync.run(this@MainActivity)?.let { status = it } }
                        delay(5_000)
                    }
                }
                while (isActive) {
                    delay(60_000)
                    if (!busy && !exporting)
                        action { Collector(this@MainActivity).run(sync = false) }
                }
            }
        }
        setContent {
            var passphrase by remember { mutableStateOf("") }
            var mode by remember { mutableStateOf(prefs.getString("mode", "snapshot")!!) }
            var phone by remember { mutableStateOf(StepProfile.phone(this)) }
            var showSetup by remember { mutableStateOf(false) }
            var showDesktop by remember { mutableStateOf(true) }
            val dao = remember(phone) { StepProfile.database(this).readings() }
            val recent by remember(dao) { dao.recent() }.collectAsState(initial = emptyList())
            val pending by remember(dao) { dao.observePending() }.collectAsState(initial = 0)
            val counting by StepService.state.collectAsState()
            var today by remember { mutableStateOf(reportingToday()) }
            LaunchedEffect(Unit) {
                while (isActive) {
                    today = reportingToday()
                    delay(30_000)
                }
            }
            val todayCount =
                recent
                    .firstOrNull {
                        JSONObject(it.payload).getString("reporting_date") == today.toString()
                    }
                    ?.let { JSONObject(it.payload).getLong("value") }
            val available = !busy && !exporting
            MaterialTheme(
                colorScheme =
                    darkColorScheme(
                        primary = Color(0xFF85E0BB),
                        background = Color(0xFF101816),
                        surface = Color(0xFF1B2723),
                    ),
            ) {
                Surface(Modifier.fillMaxSize()) {
                    Column(
                        Modifier.fillMaxSize()
                            .systemBarsPadding()
                            .imePadding()
                            .verticalScroll(rememberScrollState())
                            .padding(20.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Text(
                            "Personal Hub Companion",
                            style = MaterialTheme.typography.headlineMedium,
                        )
                        Text(today.format(DateTimeFormatter.ofPattern("EEEE, MMMM d")))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FilterChip(
                                selected = showDesktop,
                                onClick = { showDesktop = true },
                                label = { Text("Desktop") },
                            )
                            FilterChip(
                                selected = !showDesktop,
                                onClick = { showDesktop = false },
                                label = { Text("Phone & connection") },
                            )
                        }
                        if (showDesktop) {
                            MobileWorkspace(this@MainActivity, available)
                        } else {
                            Card(Modifier.fillMaxWidth()) {
                                Column(
                                    Modifier.padding(24.dp),
                                    verticalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Text("TODAY", style = MaterialTheme.typography.labelLarge)
                                    Text(
                                        todayCount?.let {
                                            NumberFormat.getIntegerInstance().format(it)
                                        } ?: "—",
                                        style = MaterialTheme.typography.displayLarge,
                                        color = MaterialTheme.colorScheme.primary,
                                    )
                                    Text(
                                        if (todayCount == null) "No steps recorded yet"
                                        else "steps recorded",
                                    )
                                    Text(
                                        if (phone) counting
                                        else "Health Connect • consolidated steps",
                                    )
                                }
                            }
                            if (phone) {
                                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Button(
                                        enabled = available && counting != "Counting on this phone",
                                        onClick = {
                                            if (
                                                Build.VERSION.SDK_INT >= 29 &&
                                                    checkSelfPermission(
                                                        Manifest.permission.ACTIVITY_RECOGNITION,
                                                    ) != PackageManager.PERMISSION_GRANTED
                                            )
                                                motionPermission.launch(
                                                    Manifest.permission.ACTIVITY_RECOGNITION,
                                                )
                                            else startCounting()
                                        },
                                    ) {
                                        Text("Start counting")
                                    }
                                    OutlinedButton(
                                        enabled = available && counting == "Counting on this phone",
                                        onClick = {
                                            stopService(
                                                Intent(this@MainActivity, StepService::class.java),
                                            )
                                            status =
                                                "Counting paused. Saved days and queued transfers are preserved."
                                        },
                                    ) {
                                        Text("Pause")
                                    }
                                }
                                Text(
                                    "Carry your phone while walking. Counts start when you enable tracking; earlier steps are not reconstructed.",
                                )
                                if (Build.VERSION.SDK_INT >= 33)
                                    TextButton(
                                        enabled = available,
                                        onClick = {
                                            notificationPermission.launch(
                                                Manifest.permission.POST_NOTIFICATIONS,
                                            )
                                        },
                                    ) {
                                        Text("Allow counting notification")
                                    }
                            }
                            Button(
                                enabled = available,
                                onClick = {
                                    action {
                                        // A missing collection permission must not strand an
                                        // existing
                                        // queue.
                                        try {
                                            Collector(this@MainActivity).run(sync = false)
                                        } catch (_: SecurityException) {
                                            // Permission UI remains available in source settings.
                                        } catch (_: IllegalStateException) {
                                            // Health Connect may be unavailable while a queue still
                                            // exists.
                                        }
                                        status = Collector(this@MainActivity).transferPending()
                                        if (mode in setOf("lan", "cloud"))
                                            LocationHistory.sync(this@MainActivity)
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text(
                                    if (mode in setOf("lan", "cloud")) "Sync with Personal Hub"
                                    else "Refresh steps",
                                )
                            }
                            Text(
                                "$pending daily update${if (pending == 1) "" else "s"} waiting to transfer",
                            )
                            Text(status, color = MaterialTheme.colorScheme.primary)
                            Text("Recent days", style = MaterialTheme.typography.titleLarge)
                            if (recent.isEmpty()) Text("Your recorded days will appear here.")
                            recent.forEach { reading ->
                                val data = JSONObject(reading.payload)
                                Row(
                                    Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    Text(data.getString("reporting_date"))
                                    Text(
                                        "${NumberFormat.getIntegerInstance().format(data.getLong("value"))} steps",
                                    )
                                }
                            }
                            HorizontalDivider()
                            ScreenTimeControls(
                                this@MainActivity,
                                available,
                                action = { block -> action(block) },
                                message = { status = it },
                            )
                            LocationControls(
                                this@MainActivity,
                                available,
                                start = {
                                    if (
                                        checkSelfPermission(
                                            Manifest.permission.ACCESS_FINE_LOCATION,
                                        ) == PackageManager.PERMISSION_GRANTED ||
                                            checkSelfPermission(
                                                Manifest.permission.ACCESS_COARSE_LOCATION,
                                            ) == PackageManager.PERMISSION_GRANTED
                                    )
                                        startTravel()
                                    else
                                        locationPermission.launch(
                                            arrayOf(
                                                Manifest.permission.ACCESS_FINE_LOCATION,
                                                Manifest.permission.ACCESS_COARSE_LOCATION,
                                            ),
                                        )
                                },
                                action = { block -> action(block) },
                                export = { selected ->
                                    exportPassphrase = selected
                                    exportOffset = 0
                                    exportPart = 1
                                    exportLocations = true
                                    exporting = true
                                    action { prepareExport() }
                                },
                                message = { status = it },
                            )
                            TextButton(enabled = available, onClick = { showSetup = !showSetup }) {
                                Text(
                                    if (showSetup) "Hide connection and source settings"
                                    else "Connect to Personal Hub / Settings",
                                )
                            }
                            if (showSetup) {
                                Text("Step source", style = MaterialTheme.typography.titleLarge)
                                listOf(
                                        true to "This phone's step sensor",
                                        false to "Health Connect (phone / watch totals)",
                                    )
                                    .forEach { (selectedPhone, label) ->
                                        ChoiceRow(phone == selectedPhone, available, label) {
                                            if (phone != selectedPhone) {
                                                stopService(
                                                    Intent(
                                                        this@MainActivity,
                                                        StepService::class.java,
                                                    ),
                                                )
                                                prefs
                                                    .edit()
                                                    .putString(
                                                        "step_source",
                                                        if (selectedPhone) "phone" else "health",
                                                    )
                                                    .commit()
                                                StepProfile.source(this@MainActivity)
                                                phone = selectedPhone
                                                status =
                                                    "Step source selected. Each source has its own history and pairing."
                                            }
                                        }
                                    }
                                Text(
                                    "Personal Hub uses one primary source for summaries. Phone and Health Connect totals are kept separate to avoid duplicates.",
                                )
                                Text("Source ID: ${StepProfile.source(this@MainActivity)}")
                                Button(
                                    onClick = {
                                        val clipboard =
                                            getSystemService(CLIPBOARD_SERVICE)
                                                as android.content.ClipboardManager
                                        clipboard.setPrimaryClip(
                                            android.content.ClipData.newPlainText(
                                                "Metrics source ID",
                                                StepProfile.source(this@MainActivity),
                                            ),
                                        )
                                    },
                                ) {
                                    Text("Copy source ID")
                                }
                                Text("Reporting timezone: ${prefs.getString("timezone", "UTC")}")
                                if (!phone) {
                                    Text(
                                        if (
                                            Build.VERSION.SDK_INT >= 34 &&
                                                SdkExtensions.getExtensionVersion(
                                                    Build.VERSION_CODES.UPSIDE_DOWN_CAKE,
                                                ) >= 20
                                        )
                                            "Built-in Health Connect phone step tracking is available on this Android version."
                                        else
                                            "Configure a step-recording app to write into Health Connect on this phone.",
                                    )
                                    Button(
                                        enabled = available,
                                        onClick = {
                                            if (
                                                HealthConnectClient.getSdkStatus(
                                                    this@MainActivity,
                                                ) == HealthConnectClient.SDK_AVAILABLE
                                            )
                                                permission.launch(
                                                    setOf(
                                                        HealthPermission.getReadPermission(
                                                            StepsRecord::class,
                                                        ),
                                                    ),
                                                )
                                            else
                                                status =
                                                    "Install or update Health Connect, then configure a step-recording source."
                                        },
                                    ) {
                                        Text("Allow step reading")
                                    }
                                    Button(
                                        enabled = available,
                                        onClick = {
                                            if (
                                                HealthConnectClient.getSdkStatus(
                                                    this@MainActivity,
                                                ) == HealthConnectClient.SDK_AVAILABLE &&
                                                    HealthConnectClient.getOrCreate(
                                                            this@MainActivity,
                                                        )
                                                        .features
                                                        .getFeatureStatus(
                                                            HealthConnectFeatures
                                                                .FEATURE_READ_HEALTH_DATA_IN_BACKGROUND,
                                                        ) ==
                                                        HealthConnectFeatures
                                                            .FEATURE_STATUS_AVAILABLE
                                            )
                                                permission.launch(
                                                    setOf(
                                                        "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND",
                                                    ),
                                                )
                                            else
                                                status =
                                                    "Background health reading is unavailable; open the app to collect."
                                        },
                                    ) {
                                        Text("Allow optional background reading")
                                    }
                                }
                                Text(
                                    "Transfer to Personal Hub",
                                    style = MaterialTheme.typography.titleLarge,
                                )
                                Text(
                                    "On Windows: Logging → Metrics → Devices and transfer. Register this Source ID with steps allowed, start the receiver on your PC's LAN address, then create a pairing string. Keep both devices on the same trusted network.",
                                )
                                Text("Transfer mode")
                                ChoiceRow(
                                    mode == "snapshot",
                                    available,
                                    "Manual encrypted snapshots",
                                ) {
                                    mode = "snapshot"
                                    prefs.edit().putString("mode", mode).apply()
                                    AutoSync.schedule(this@MainActivity)
                                }
                                ChoiceRow(mode == "lan", available, "Paired local network") {
                                    mode = "lan"
                                    prefs.edit().putString("mode", mode).apply()
                                    AutoSync.schedule(this@MainActivity)
                                }
                                ChoiceRow(mode == "cloud", available, "Encrypted cloud relay") {
                                    mode = "cloud"
                                    prefs.edit().putString("mode", mode).apply()
                                    AutoSync.schedule(this@MainActivity)
                                }
                                AutoSyncControls(
                                    this@MainActivity,
                                    available,
                                    cloud = mode == "cloud",
                                )
                                if (mode == "cloud")
                                    CloudRelayControls(
                                        this@MainActivity,
                                        available,
                                        phone,
                                        paired = { mode = "cloud" },
                                        busyChanged = { busy = it },
                                        message = { status = it },
                                    )
                                else
                                    key(phone) {
                                        PairingControls(
                                            available = available,
                                            pair = { text ->
                                                pairWithHub(this@MainActivity, text)
                                                withContext(Dispatchers.Main) { mode = "lan" }
                                            },
                                            busyChanged = { busy = it },
                                            message = { status = it },
                                        )
                                    }
                                FolderSyncControls(
                                    context = this@MainActivity,
                                    available = available,
                                    refreshKey = folderConfigRefresh,
                                    chooseFolder = { selectedPassphrase ->
                                        pendingFolderPassphrase = selectedPassphrase
                                          pendingFolderPassphraseRequired = selectedPassphrase != null
                                        folderPicker.launch(null)
                                    },
                                    action = { block -> action(block) },
                                    message = { status = it },
                                )
                                if (mode != "cloud")
                                    Button(
                                        enabled = available,
                                        onClick = {
                                            CredentialStore(this@MainActivity).clear()
                                            status =
                                                "PC credentials removed. Readings remain on this phone."
                                        },
                                    ) {
                                        Text("Forget PC connection")
                                    }
                                OutlinedTextField(
                                    passphrase,
                                    { passphrase = it },
                                    label = { Text("Snapshot passphrase (12+ characters)") },
                                    visualTransformation = PasswordVisualTransformation(),
                                    modifier = Modifier.fillMaxWidth(),
                                )
                                Button(
                                    enabled = available,
                                    onClick = {
                                        exportPassphrase = passphrase
                                        exportLocations = false
                                        passphrase = ""
                                        exportOffset = 0
                                        exportPart = 1
                                        exporting = true
                                        action {
                                            require(exportPassphrase.length in 12..1024)
                                            prepareExport()
                                        }
                                    },
                                ) {
                                    Text("Export encrypted snapshot parts")
                                }
                                Text(
                                    "Import exported .phmetrics files on Windows under Metrics → Devices and transfer, using the same passphrase.",
                                )
                                Text(
                                    "Last successful transfer: ${prefs.getString(if (phone) "last_transfer_phone" else "last_transfer", "never")}",
                                )
                                Text(
                                    prefs.getString(
                                        "last_auto_status",
                                        "Auto sync has not run yet.",
                                    )!!,
                                )
                                Text(
                                    "Privacy: local storage and encrypted transfer. Travel recording is a separate opt-in. No account or AI. Notifications hide counts and coordinates. Windows deletion does not erase phone history or Health Connect originals.",
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    private fun reportingToday(): LocalDate =
        LocalDate.now(ZoneId.of(prefs.getString("timezone", "UTC")))

    private fun startCounting() {
        val sensors = getSystemService(SENSOR_SERVICE) as SensorManager
        if (sensors.getDefaultSensor(Sensor.TYPE_STEP_COUNTER) == null) {
            status =
                "This phone has no step counter sensor. Choose Health Connect in Settings instead."
            return
        }
        try {
            startForegroundService(Intent(this, StepService::class.java))
            status = "Waiting for the step sensor. Walk a few steps with your phone."
        } catch (_: Exception) {
            status =
                "Android could not start counting. Check motion permissions and try again with the app open."
        }
    }

    private fun startTravel() {
        try {
            StepProfile.phoneSource(this)
            startForegroundService(Intent(this, LocationService::class.java))
            status =
                "Starting travel recording. Keep the recording notification available to pause."
        } catch (_: Exception) {
            status =
                "Android could not start travel recording. Check location permission and try with the app open."
        }
    }

    private fun action(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        lifecycleScope.launch {
            try {
                withContext(Dispatchers.IO) { block() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                exportPassphrase = ""
                exportBytes = null
                exporting = false
                status =
                    "Could not complete the operation. Check permissions, pairing, storage, and local connectivity. Pending readings are preserved."
            } finally {
                busy = false
            }
        }
    }

    private suspend fun prepareExport() {
        if (exportLocations) {
            val records = LocationDatabase.get(this).locations().page(exportOffset)
            exportCount = records.size
            if (records.isEmpty()) {
                exportPassphrase = ""
                exporting = false
                status =
                    if (exportOffset == 0) "No recorded locations to export."
                    else "Encrypted travel export complete. Phone history is preserved."
                return
            }
            val raw =
                LocationFilter.batch(StepProfile.phoneSource(this), records)
                    .toString()
                    .toByteArray()
            exportBytes =
                Wire.encrypt(raw, exportPassphrase, format = "personal-hub-locations-encrypted-v1")
            withContext(Dispatchers.Main) {
                createDocument.launch(
                    "travel-${StepProfile.phoneSource(this@MainActivity)}-$exportPart.phlocations",
                )
            }
            return
        }
        val records = Wire.transferPage(StepProfile.database(this).readings().page(1000, exportOffset), 8 * 1024 * 1024)
        exportCount = records.size
        if (records.isEmpty()) {
            exportPassphrase = ""
            exporting = false
            status =
                if (exportOffset == 0) "No collected readings to export."
                else "Snapshot export complete. Queued readings are preserved."
            return
        }
        val raw = Wire.snapshot(StepProfile.source(this), records).toString().toByteArray()
        exportBytes = Wire.encrypt(raw, exportPassphrase)
        withContext(Dispatchers.Main) {
            createDocument.launch(
                "metrics-${StepProfile.source(this@MainActivity)}-$exportPart.phmetrics",
            )
        }
    }
}

@Composable
private fun ChoiceRow(selected: Boolean, enabled: Boolean, label: String, onSelect: () -> Unit) {
    Row(
        modifier =
            Modifier.fillMaxWidth()
                .selectable(
                    selected = selected,
                    enabled = enabled,
                    role = Role.RadioButton,
                    onClick = onSelect,
                ),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = null, enabled = enabled)
        Text(label, Modifier.weight(1f))
    }
}
