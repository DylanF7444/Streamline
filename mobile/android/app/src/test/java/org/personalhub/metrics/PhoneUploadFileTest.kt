package org.personalhub.metrics

import java.time.LocalDate
import java.util.Base64
import java.util.zip.GZIPInputStream
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class PhoneUploadFileTest {
    private val fixture = JSONObject(requireNotNull(javaClass.classLoader?.getResourceAsStream("phone-upload-v1.fixture.json")).bufferedReader().readText())
    private fun unzip(bytes: ByteArray) = GZIPInputStream(bytes.inputStream()).use { it.readBytes() }

    @Test fun sectionsMatchTheDesktopReader() {
        val values = fixture.getJSONArray("entries")
        val entries = (0 until values.length()).map { values.getJSONObject(it) }.map {
            PhoneUploadFile.Entry(it.getString("kind"), it.getString("object_id"), it.getString("envelope").toByteArray())
        }
        assertEquals(fixture.getString("text"), String(PhoneUploadFile.text(entries)))
        assertEquals(fixture.getString("text"), String(unzip(PhoneUploadFile.section(entries))))
        assertEquals(fixture.getString("text"), String(unzip(Base64.getDecoder().decode(fixture.getString("member")))))
        // Sections simply follow each other in the day's file.
        val twice = unzip(PhoneUploadFile.section(entries) + PhoneUploadFile.section(entries))
        assertEquals(fixture.getString("text").repeat(2), String(twice))
    }
    @Test fun entriesThatCouldBreakTheLineFormatAreRefused() {
        for (entry in listOf(
            PhoneUploadFile.Entry("other", "a".repeat(32), "{}".toByteArray()),
            PhoneUploadFile.Entry("objects", "a".repeat(31), "{}".toByteArray()),
            PhoneUploadFile.Entry("objects", "a".repeat(32), "{\n}".toByteArray()),
            PhoneUploadFile.Entry("objects", "a".repeat(32), byteArrayOf()),
        )) assertTrue(runCatching { PhoneUploadFile.text(listOf(entry)) }.isFailure)
        assertEquals("phone-2027-01-02-${"b".repeat(32)}.phub", PhoneUploadFile.name(LocalDate.of(2027, 1, 2), "b".repeat(32)))
        assertTrue(runCatching { PhoneUploadFile.name(LocalDate.of(2027, 1, 2), "../x") }.isFailure)
    }
    @Test fun phoneShowsSevenDaysIncludingToday() {
        val today = LocalDate.of(2027, 1, 3)
        assertEquals(LocalDate.of(2026, 12, 28), RecentDays.oldest(today))
        assertTrue(RecentDays.shows("2026-12-28", today)); assertFalse(RecentDays.shows("2026-12-27", today))
    }
}
