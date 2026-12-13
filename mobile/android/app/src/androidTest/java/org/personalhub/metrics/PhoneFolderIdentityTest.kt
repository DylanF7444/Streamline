package org.personalhub.metrics

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

/** Exercise the real Android JSON environment, not just the JVM org.json library. */
@RunWith(AndroidJUnit4::class)
class PhoneFolderIdentityTest {
    @Test
    fun timezoneSlashMatchesWindowsOnAndroid() {
        assertEquals(
            "3a697dd8c64508280b5f988eb7aaf7847616521e9aecf9556690ed1297d330f6",
            PhoneFolderSnapshot.identity(
                "measurements", "fixture-phone", "steps:America/Chicago:2026-12-11",
            ),
        )
    }
}
