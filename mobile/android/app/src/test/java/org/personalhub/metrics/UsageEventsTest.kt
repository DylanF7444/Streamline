package org.personalhub.metrics

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UsageEventsTest {
    private fun signal(at: Long, kind: UsageKind, app: String? = null) =
        UsageSignal(at, kind, app, app?.let { "Main" })

    private fun resume(at: Long, app: String) = signal(at, UsageKind.RESUME, app)

    private fun scan(
        vararg events: UsageSignal,
        last: String? = "app.a",
        cursor: UsageCursor = UsageCursor(0, "app.a", "Main"),
    ) = UsageEventMath.scan(UsageEventCursor(cursor, last), events.toList(), 1_000, setOf("home"))

    @Test
    fun onlyLandingInADifferentAppCounts() {
        val result =
            scan(
                signal(10, UsageKind.PAUSE, "app.a"),
                resume(11, "home"),
                resume(20, "app.a"), // Back to the same app through Home.
                resume(30, "home"),
                resume(40, "app.b"),
                resume(50, "app.b"), // Another activity of the same app.
                resume(60, "app.a"),
            )
        assertEquals(listOf(AppSwitch(40, "app.b"), AppSwitch(60, "app.a")), result.switches)
        assertEquals("app.a", result.cursor.last)
        assertTrue(result.unlocks.isEmpty())
    }

    @Test
    fun unlocksNeedALockAndKeepThePreviousApp() {
        val result =
            scan(
                signal(5, UsageKind.UNLOCK), // Already unlocked.
                signal(10, UsageKind.SCREEN_OFF),
                signal(11, UsageKind.SCREEN_ON), // Screen on again before the phone locked.
                resume(12, "app.a"),
                signal(20, UsageKind.SCREEN_OFF),
                signal(21, UsageKind.LOCK),
                signal(30, UsageKind.SCREEN_ON),
                resume(31, "app.a"),
                signal(32, UsageKind.UNLOCK),
                signal(33, UsageKind.UNLOCK), // A repeated report is not another unlock.
            )
        assertEquals(listOf(32L), result.unlocks)
        assertTrue(result.switches.isEmpty())
    }

    @Test
    fun appsBehindTheLockScreenCountOnlyOnceUnlocked() {
        val locked = UsageCursor(0, interactive = false, unlocked = false)
        val waiting =
            scan(signal(10, UsageKind.SCREEN_ON), resume(11, "app.b"), cursor = locked)
        assertTrue(waiting.switches.isEmpty() && waiting.unlocks.isEmpty())
        val opened =
            scan(
                signal(10, UsageKind.SCREEN_ON),
                resume(11, "app.b"),
                signal(12, UsageKind.UNLOCK),
                cursor = locked,
            )
        assertEquals(listOf(12L), opened.unlocks)
        assertEquals(listOf(AppSwitch(12, "app.b")), opened.switches)
    }

    @Test
    fun restartRequiresAnUnlockAndAGapStartsFresh() {
        val restarted =
            scan(
                signal(10, UsageKind.SHUTDOWN),
                signal(20, UsageKind.SCREEN_ON),
                signal(30, UsageKind.UNLOCK),
                resume(31, "app.a"),
            )
        assertEquals(listOf(30L), restarted.unlocks)
        assertTrue(restarted.switches.isEmpty())
        val fresh = scan(resume(10, "app.b"), resume(20, "app.c"), last = null, cursor = UsageCursor(0))
        assertEquals(listOf(AppSwitch(20, "app.c")), fresh.switches)
    }

    @Test
    fun splittingCollectionAnywhereGivesTheSameEvents() {
        val events =
            listOf(
                resume(10, "app.b"),
                signal(20, UsageKind.SCREEN_OFF),
                signal(20, UsageKind.LOCK),
                signal(30, UsageKind.SCREEN_ON),
                signal(31, UsageKind.UNLOCK),
                resume(32, "home"),
                resume(40, "app.c"),
            )
        val whole = scan(*events.toTypedArray())
        for (split in 0L..50L) {
            val start = UsageEventCursor(UsageCursor(0, "app.a", "Main"), "app.a")
            val first = UsageEventMath.scan(start, events, split, setOf("home"))
            val second = UsageEventMath.scan(first.cursor, events, 1_000, setOf("home"))
            assertEquals(whole.unlocks, first.unlocks + second.unlocks)
            assertEquals(whole.switches, first.switches + second.switches)
            assertEquals(whole.cursor, second.cursor)
        }
    }

    private fun resource(name: String) =
        JSONObject(
            requireNotNull(javaClass.classLoader?.getResourceAsStream(name)).bufferedReader().readText()
        )

    private val fixture = resource("usage-events.fixture.json")

    private fun fixtureSwitches(): List<AppSwitch> {
        val values = fixture.getJSONObject("input").getJSONArray("switches")
        return (0 until values.length()).map {
            val item = values.getJSONObject(it)
            AppSwitch(item.getLong("at"), item.getString("app"))
        }
    }

    private fun build(previous: JSONObject?, unlocks: List<Long>, switches: List<AppSwitch>): JSONObject {
        val input = fixture.getJSONObject("input")
        return UsageEventWire.merge(
            previous,
            input.getString("source"),
            input.getString("generation"),
            input.getLong("hour_millis"),
            unlocks,
            switches,
        )
    }

    @Test
    fun recordsMatchThePythonContractAcrossSeparateCollections() {
        val switches = fixtureSwitches()
        val first = build(null, listOf(61_005), switches.take(1))
        val data = build(JSONObject(first.toString()), listOf(1_800_000), switches.drop(1))
        val record = UsageEventWire.record(data)
        assertEquals(fixture.getString("collection"), record.getString("collection"))
        assertEquals(fixture.getString("identity"), record.getString("record_id"))
        assertEquals("2026-12-30T14:30:12Z", record.getString("updated_at"))
        assertEquals(
            SyncV2Wire.canonical(fixture.getJSONObject("payload")),
            SyncV2Wire.canonical(record.getJSONObject("payload")),
        )
    }

    @Test
    fun aFullHourNeverChangesWithoutANewRevision() {
        val full = build(null, emptyList(), (1..700L).map { AppSwitch(it + 10, "app.${it % 2}") })
        assertEquals(UsageEventWire.MAX_HOURLY_EVENTS, full.getInt("revision"))
        val later = build(JSONObject(full.toString()), emptyList(), listOf(AppSwitch(1, "app.early")))
        assertEquals(SyncV2Wire.canonical(full), SyncV2Wire.canonical(later))
    }

    @Test
    fun incrementalValidationAcceptsTheFixtureAndRejectsUnsafeChanges() {
        val schema = SyncV2Schema(resource("sync-v2-native.schema.json"))
        fun operation(changes: JSONObject = JSONObject()): JSONObject {
            val payload = JSONObject(fixture.getJSONObject("payload").toString())
            val data = payload.getJSONObject("data")
            for (key in changes.keys()) data.put(key, changes.get(key))
            return JSONObject()
                .put("profile_id", "synthetic")
                .put("device_id", "b".repeat(32))
                .put("incarnation_id", "c".repeat(32))
                .put("collection", "usage_events")
                .put("sequence", 1)
                .put("kind", "upsert")
                .put("record_id", fixture.getString("identity"))
                .put("updated_at", "2026-12-30T14:30:12Z")
                .put("payload", payload)
                .put("source_revision", data.get("revision"))
                .put("parents", JSONArray())
                .put("family_id", JSONObject.NULL)
        }
        schema.history(operation())
        val invalid = fixture.getJSONArray("invalid_data")
        for (i in 0 until invalid.length()) {
            val changes = invalid.getJSONObject(i)
            assertTrue(changes.toString(), runCatching { schema.history(operation(changes)) }.isFailure)
        }
        val moved = operation().apply { getJSONObject("payload").put("origin", "another-phone") }
        assertTrue(runCatching { schema.history(moved) }.isFailure)
    }

    @Test
    fun registrationKeepsTheReleasedCapabilityList() {
        assertFalse("usage_events" in SyncV2Wire.registered)
        assertTrue("usage_events" in SyncV2Wire.supported)
        assertEquals(6, SyncV2Wire.registered.size)
    }
}
