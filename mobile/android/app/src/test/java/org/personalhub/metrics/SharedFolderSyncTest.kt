package org.personalhub.metrics

import java.util.Base64
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class SharedFolderSyncTest {
    private val fixture by lazy {
        JSONObject(
            javaClass.classLoader!!
                .getResource("phone-folder-sync.fixture.json")!!
                .readText(),
        )
    }

    @Test
    fun encryptedFolderBundleMatchesDesktopScryptAndAesGcmFixture() {
        val expected = fixture.getJSONObject("bundle")
        val bundle = expected.toString().toByteArray(Charsets.US_ASCII)
        val plaintext = fixture.getString("plaintext").toByteArray(Charsets.UTF_8)
        assertArrayEquals(
            plaintext,
            SharedFolderBundle.decrypt(bundle, fixture.getString("passphrase")),
        )
        val encrypted = SharedFolderBundle.encrypt(
            plaintext,
            fixture.getString("passphrase"),
            Base64.getUrlDecoder().decode(expected.getString("salt")),
            Base64.getUrlDecoder().decode(expected.getString("nonce")),
        )
        val actual = JSONObject(encrypted.toString(Charsets.US_ASCII))
        for (key in listOf("format", "kdf", "cipher", "salt", "nonce", "ciphertext")) {
            assertEquals(expected.getString(key), actual.getString(key))
        }
    }

    @Test
    fun folderBundleRejectsWrongPassphraseAndTampering() {
        val bundle = fixture.getJSONObject("bundle").toString().toByteArray(Charsets.US_ASCII)
        assertThrows(IllegalArgumentException::class.java) {
            SharedFolderBundle.decrypt(bundle, "different shared folder password")
        }
        val damaged = JSONObject(fixture.getJSONObject("bundle").toString())
            .put("ciphertext", "AA==")
            .toString()
            .toByteArray(Charsets.US_ASCII)
        assertThrows(Exception::class.java) {
            SharedFolderBundle.decrypt(damaged, fixture.getString("passphrase"))
        }
    }

    @Test
    fun unencryptedModeUsesTheDesktopEnvelopeOnlyWhenExplicitlySelected() {
        val plain = "{\"device_id\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\"}"
            .toByteArray(Charsets.UTF_8)
        val bundle = SharedFolderBundle.encrypt(plain, null)
        val envelope = JSONObject(bundle.toString(Charsets.US_ASCII))
        assertEquals("personal-hub-sync-unencrypted-v1", envelope.getString("format"))
        assertArrayEquals(plain, SharedFolderBundle.decrypt(bundle, null))
        assertThrows(IllegalArgumentException::class.java) {
            SharedFolderBundle.decrypt(bundle, fixture.getString("passphrase"))
        }
    }

    @Test
    fun phoneHistoryIdentityMatchesTheDesktopContract() {
        assertEquals(
            "25b07ec9f4f12dc651946d5fa31f9cee9f853fc69d6e4a7d8ea47e871ffd97bf",
            PhoneFolderSnapshot.identity("metric_sources", "fixture-phone"),
        )
        assertEquals(
            "3a697dd8c64508280b5f988eb7aaf7847616521e9aecf9556690ed1297d330f6",
            PhoneFolderSnapshot.identity("measurements", "fixture-phone", "steps:America/Chicago:2026-12-11"),
        )
        assertEquals(
            "1821e7c3b3d015fd74a6aceb26fbb8c73375d7fec18f3e02f3bc8c6c1eac3aaf",
            PhoneFolderSnapshot.identity("measurements", "phone-é😀", "quote\"\\\n\u0001/"),
        )
    }
}
