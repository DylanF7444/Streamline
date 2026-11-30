package org.personalhub.metrics

import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LocationQueueTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun queueReopensAcknowledgmentsKeepHistoryAndDeletionIsIndependentOfSteps() =
        runBlocking<Unit>(Dispatchers.IO) {
            val name = "location-queue-reopen-test.db"
            context.deleteDatabase(name)
            val id = UUID.randomUUID().toString()
            val fix = LocationFix(41.88, -87.63, 10.0, System.currentTimeMillis(), 1000000000)
            val payload = LocationFilter.payload(fix, UUID.randomUUID().toString(), "UTC", id)
            try {
                Room.databaseBuilder(context, LocationDatabase::class.java, name).build().also { db
                    ->
                    db.locations().put(LocationPoint(id, fix.atMillis, payload.toString()))
                    db.close()
                }
                Room.databaseBuilder(context, LocationDatabase::class.java, name).build().also { db
                    ->
                    assertEquals(id, db.locations().pending().single().id)
                    db.locations().acknowledge(id)
                    assertTrue(db.locations().pending().isEmpty())
                    assertEquals(1, db.locations().page(0).size)
                    db.locations().clear()
                    assertEquals(0, db.locations().count())
                    db.close()
                }
            } finally {
                context.deleteDatabase(name)
            }
        }
}
