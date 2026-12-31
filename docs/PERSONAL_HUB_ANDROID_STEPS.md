# Personal Hub Steps for Android

## Sensor daily replay — December 28, 2026

Companion **0.11.5 (31)** retains timestamped phone-sensor counter differences alongside
the existing daily total. While counting is enabled, each processed sensor callback saves
the total, replay intervals and a durable timestamp/timezone checkpoint in one transaction.
Adjacent observations ending in the same UTC minute are grouped, preserving their actual
first/last event times. This gives approximately one-minute replay resolution during normal
walking, with no fixed sensor polling timer. Delayed/batched callbacks retain the entire
observed interval; counts are never spread into invented individual step times.

After the existing approved **Refresh and upload to shared folder**, sync that folder on
Windows and open **Logging → Daily overview**, select the date and enable **Steps**.
Its timestamped counter advances at each interval's recorded end. The daily total remains
separate and includes untimed counts; source coverage is **Incomplete** when those totals
differ. The same recorded intervals are available to the selected-source replay GIF.

The database upgrades in place from schema 1/2 to 3, preserving histories, source identities,
delivery revisions and the previous cumulative counter. Previously recorded steps remain
daily-only. On upgrade the first callback supplies a timing baseline; its counter difference
still enters the daily total. Pauses, reboots and counter resets establish fresh baselines.
Differences crossing midnight or a reporting-timezone change, wall-clock discontinuities,
and differences without a timed checkpoint remain daily-only. Same-day recovery gaps keep
their real interval. Existing intervals never overlap or move backward after clock changes.
At most 1,500 intervals are retained per source/day (enough for a 25-hour day of minute
observations); additional fragmented intervals remain in the daily total. No old timing is
reconstructed, and no new permission, source, sharing choice or network request is added.

Install over the existing companion, then tap **Start counting** if counting is paused.
Real-phone screen-off delivery, battery behavior and pedometer accuracy remain device checks.
The dated LAN/cloud instructions below describe earlier releases; current delivery uses
the [shared folder](PERSONAL_HUB_DEVICE_SYNC.md).

November 28, 2026: companion 0.5.0 adds optional **Encrypted cloud relay** for steps and separately approved travel across internet networks. Cellular/VPN need separate opt-in. See [cloud relay setup](PERSONAL_HUB_CLOUD_RELAY.md); LAN instructions below describe the existing local-network mode.

Personal Hub Companion 0.4.2 counts steps directly using the phone's step counter sensor and
transfers daily totals to Personal Hub's existing Metrics page. Android 9 or later is
required. There is no account, hosted service or AI dependency. Optional travel recording is
separate from steps and off by default; see [Location history](PERSONAL_HUB_LOCATION_HISTORY.md).

## Install and count

For phone downloads, use the private [APK Updates folder](https://drive.google.com/drive/folders/1sXUFjjcMN3th-z9klKYip2NGhLEXx_fr)
in `dafuh@illinois.edu` Drive and download **PersonalHubCompanion-latest.apk**. Future Codex
Android updates replace that same file. See [Android delivery](PERSONAL_HUB_ANDROID_DISTRIBUTION.md).

1. Build the debug APK with `scripts/build_android_steps.ps1`, or use its output at
   `dist/android/PersonalHubSteps-debug.apk`. Transfer the APK to your phone, open it and
   allow installation from that file source if Android asks. Debug signing is for personal
   testing; a public release needs a separately managed release signing key.
2. Open **Personal Hub Companion**, tap **Start counting**, and allow physical activity access.
   Optional notification permission makes the counting indicator visible in the shade.
3. Carry the phone while walking. Today and the seven most recent recorded days update
   from private local storage. **Pause** stops the sensor listener and foreground service.
   Start counting again after a phone reboot or an Android force-stop.

Counting begins with a baseline when enabled. The cumulative hardware value is never
imported as steps from before that session. Pausing and starting establishes another
baseline, preserving the day's saved total. Reboots and sensor resets cannot subtract
steps or import a previous boot's counter. A process restart can recover its durable
checkpoint; Android and manufacturer battery policies still make collection best effort.
Counters may report steps with a delay. Days with no sample remain unavailable, not zero.

The reporting timezone is fixed at first launch. Each received counter difference belongs
to the sensor event's date in that timezone, with real local-midnight bounds across DST.
The hardware supplies cumulative counts, not individual step times: a batch or a recovery
gap crossing midnight is attributed to the event's date. Exact attribution during such gaps
cannot be reconstructed. The first partial day contains only recorded tracking sessions.

## Send totals to Windows

Open **Connect to Personal Hub / Settings** on the phone. Choose either method:

- **Paired local network:** Copy the displayed Source ID. In Windows Personal Hub, open
  **Logging → Metrics → Devices and transfer**, register that exact ID with `steps` allowed,
  select the PC's LAN interface address and start the receiver. Select the registered source
  and create its five-minute pairing string. Paste that string on Android, tap **Pair with
  Personal Hub**. Pairing selects **Paired local network** automatically; **Sync with
  Personal Hub** is available for an immediate manual transfer.
  Pasting alone does not start pairing. The pairing card shows progress and its result
  immediately beside the button and scrolls the result into view. Errors distinguish invalid
  strings, a different Source ID, PC loopback addresses, expired/used tokens, certificate
  verification, unreachable PCs and timeouts. Copy a fresh string after it expires; raw
  exception details and credentials are never included in these messages.
  Keep the PC and phone on the same trusted network. The receiver must be running; Windows
  Firewall may need a private-network rule for the selected port. Do not forward the port
  through a router. Pairing and transfer use pinned HTTPS and a source-scoped credential.
- **Manual encrypted snapshots:** Enter a passphrase of at least twelve characters, then
  export snapshot parts through Android's file picker. Move the `.phmetrics` file(s) to the
  PC by USB or your chosen file transport. Use **Import encrypted snapshot file** in Metrics
  and enter the same passphrase. Review and approve the source when prompted.

Open **Logging → Metrics → Overview**, choose **Steps** and the phone source, and select
**Use selected source for summaries**. Optionally enable **Show this metric in Daily
overview**. Revised daily totals replace earlier revisions. Retrying transfers, or importing
the same readings through both methods, does not add the day twice.

Pairing persists across app restarts, phone/PC reboots and APK upgrades. The pairing string's
five-minute expiry does not expire the saved connection. Keep the PC address and port stable;
changing them, revoking/forgetting a connection or clearing app data requires pairing again.
On Windows, enable **Start LAN receiver automatically when Hub opens** to restore the receiver
after restarting Hub. Stop disables that startup option; lock/network pause temporarily stop it.

In LAN mode, **Auto sync on local network** defaults on, with a saved **Sync interval** of
15, 30 or 60 minutes (15 by default). It transfers over reachable Wi-Fi/Ethernet, including
LANs without internet; cellular/VPN connections are skipped. Android may delay background
work for battery restrictions, and a force-stop pauses it until reopening. Auto-sync off
and snapshot mode leave collection running with no automatic upload; manual sync is available.
Local reading refresh remains once a minute with the app open and about every 15 minutes in
the background, independently of transfer. Counts queue on the phone while the PC is closed,
paused, locked or unreachable. An acknowledged upload marks only that revision delivered;
later steps create a new pending revision. Export preserves both pending and delivered
history. See [Metrics](PERSONAL_HUB_METRICS.md) for receiver, retention and deletion behavior.

## Use a watch or Health Connect instead

In phone Settings, select **Health Connect (phone / watch totals)**, allow step reading,
and optionally allow background reading. On devices without a step counter sensor this
is the supported alternative; configure a recording app or compatible watch to supply
Health Connect steps. The companion only reads Health Connect; it does not write phone
sensor counts back into it.

Each mode has its own Source ID, local database and paired connection. Switching modes
stops direct phone counting and preserves both histories. Register/pair the selected mode
separately. Existing 0.1.0 installations retain their original Health Connect identity and
history after upgrade. Personal Hub chooses one primary source rather than adding phone
and watch totals together. Select Health Connect as primary for its consolidated totals.

## Build and verify

Install JDK 17, Android SDK platform 36 and build tools 35.0.0. Set `JAVA_HOME` and
`ANDROID_HOME`, then run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_android_steps.ps1
```

The checked-in Gradle 8.11.1 wrapper verifies the distribution's SHA-256 checksum and
downloads dependencies on first build. Source is under `mobile/android`; APK/build outputs,
SDK configuration and signing material remain outside version control. To run device tests
with a test emulator or phone attached:

```powershell
Set-Location mobile/android
./gradlew.bat --no-daemon :app:connectedDebugAndroidTest
```

JVM tests cover counter baselines, positive differences, retries, out-of-order events,
reboots, resets and malformed values, plus existing DST and encryption fixtures. Android
tests cover daily revisions, midnight, pause/reboot, checkpoint persistence, queue behavior
and separate source identities. Desktop tests cover receiver authorization, encryption,
revision replacement, primary-source summaries, deletion suppression and privacy controls.

A real phone walk test remains necessary: grant/deny/revoke motion permission, count with
the screen off, pause/resume, restart the phone, verify background behavior, then send a
day by both transports and compare the one total in Hub. Emulator sensor availability is
not evidence of physical pedometer accuracy. Check Health Connect grants separately.

## Privacy

Phone readings and the sensor checkpoint stay in app-private SQLite databases. Credentials
use Android Keystore encryption; device backup is disabled. The ongoing notification
contains no step count, and the app screen is protected against screenshots. No step data
is sent until you explicitly export it or select paired LAN transfer. Location permissions
are used only by separately enabled travel recording; counting steps does not require them.
There is no microphone, contact, sleep or body-sensor permission. Clearing Android app storage removes
phone histories and connection state and creates new source identities next launch; it
does not remove readings already accepted by Hub. Uninstalling also removes local phone
data. Exported files and Health Connect originals require their own deletion.

Android implementation references: [step counter semantics](https://developer.android.com/develop/sensors-and-location/sensors/sensors_motion)
and [health foreground service permissions](https://developer.android.com/develop/background-work/services/fgs/service-types#health).
