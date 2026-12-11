package org.personalhub.metrics

import java.time.LocalDate
import java.time.ZoneId
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.bouncycastle.crypto.generators.SCrypt
import org.json.JSONArray
import org.json.JSONObject
import java.security.SecureRandom

object Wire {
    const val encryptedFormat = "personal-hub-metrics-encrypted-v1"
    /** Preserve queue order while staying below both cloud and LAN byte limits. */
    fun transferPage(readings: List<Reading>, maxBytes: Int = 550_000): List<Reading> {
        var size = 1024 // Source, batch, snapshot and cloud-wrapper overhead.
        val selected = mutableListOf<Reading>()
        for (reading in readings.take(1000)) {
            val bytes = reading.payload.toByteArray(Charsets.UTF_8).size + 1
            if (size + bytes > maxBytes && selected.isNotEmpty()) break
            require(size + bytes <= maxBytes) { "A reading exceeds the transfer bound." }
            selected.add(reading)
            size += bytes
        }
        return selected
    }

    fun steps(day: LocalDate, zone: ZoneId, total: Long, buckets: List<StepTimeBucket> = emptyList()): JSONObject = JSONObject().apply {
        require(total >= 0)
        put("record_id", "steps:${zone.id}:$day")
        put("metric_id", "steps")
        put("revision", 1)
        put("value", total)
        put("unit", "count")
        put("start", day.atStartOfDay(zone).toInstant().toString())
        put("end", day.plusDays(1).atStartOfDay(zone).toInstant().toString())
        put("timezone", zone.id)
        put("reporting_date", day.toString())
        require(buckets.size <= 1500)
        var previous = day.atStartOfDay(zone).toInstant()
        val dayEnd = day.plusDays(1).atStartOfDay(zone).toInstant()
        for (bucket in buckets) {
            require(bucket.start >= previous && bucket.end > bucket.start && bucket.end <= dayEnd && bucket.count >= 0)
            previous = bucket.end
        }
        // Separate aggregate reads can observe a provider correction. Retain the
        // authoritative day total and retry buckets on the next reconciliation.
        if (buckets.isNotEmpty() && buckets.sumOf { it.count } <= total) {
            put("step_buckets", JSONArray(buckets.map { bucket -> JSONObject()
                .put("start", bucket.start.toString()).put("end", bucket.end.toString())
                .put("count", bucket.count) }))
        }
    }
    fun batch(source: String, readings: List<Reading>) = JSONObject().apply {
        put("format", if (readings.any { JSONObject(it.payload).has("step_buckets") }) "personal-hub-metrics-v2" else "personal-hub-metrics-v1")
        put("source_id", source)
        put("records", JSONArray(readings.map { JSONObject(it.payload) }))
    }
    fun snapshot(source: String, readings: List<Reading>) = JSONObject().apply {
        put("format", if (readings.any { JSONObject(it.payload).has("step_buckets") }) "personal-hub-metrics-snapshot-v2" else "personal-hub-metrics-snapshot-v1")
        put("source", JSONObject().put("source_id", source).put("name", "Android phone")
            .put("metric_ids", JSONArray(listOf("steps"))))
        put("definitions", JSONArray().put(JSONObject().put("metric_id", "steps").put("name", "Steps")
            .put("unit", "count").put("kind", "interval").put("aggregation", "sum")))
        put("batches", JSONArray().put(batch(source, readings)))
    }
    fun encrypt(raw: ByteArray, passphrase: String,
                salt: ByteArray = random(16), nonce: ByteArray = random(12), format: String = encryptedFormat): ByteArray {
        require(passphrase.codePointCount(0, passphrase.length) in 12..1024)
        require(raw.size <= 16 * 1024 * 1024 && salt.size == 16 && nonce.size == 12)
        val key = SCrypt.generate(passphrase.toByteArray(Charsets.UTF_8), salt, 16384, 8, 1, 32)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD(format.toByteArray())
        val encrypted = cipher.doFinal(raw)
        key.fill(0)
        return JSONObject().put("format", format)
            .put("salt", Base64.getEncoder().encodeToString(salt))
            .put("nonce", Base64.getEncoder().encodeToString(nonce))
            .put("ciphertext", Base64.getEncoder().encodeToString(encrypted)).toString().toByteArray()
    }
    private fun random(size: Int) = ByteArray(size).also { SecureRandom().nextBytes(it) }
}
