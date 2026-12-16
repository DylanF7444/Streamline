package org.personalhub.metrics

import androidx.room.Room
import androidx.room.withTransaction
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.LocalDate
import java.time.ZoneId
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PlaybackStorageTest {
    private val context=InstrumentationRegistry.getInstrumentation().targetContext
    @Test fun dstClippingPagingRetriesAndDeletion()=runBlocking<Unit>(Dispatchers.IO) {
        val db=Room.inMemoryDatabaseBuilder(context,PlaybackDatabase::class.java).build()
        try {
            val zone=ZoneId.of("America/Chicago")
            val day=LocalDate.of(2026,11,1)
            val lower=day.atStartOfDay(zone).toInstant().toEpochMilli()
            val upper=day.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
            assertEquals(25*3600000L,upper-lower)
            val dao=db.playback()
            val rows=(0..124).map { PlaybackRow(UUID.randomUUID().toString(),"org.example.player","Track $it","Artist","Album",lower+it*10000,lower+it*10000+5000) }
            dao.save(rows);dao.save(rows)
            assertEquals(125,dao.count())
            assertEquals(100,dao.day(lower,upper,0).first().size)
            assertEquals(25,dao.day(lower,upper,100).first().size)
            assertEquals(625000L,dao.total(lower,upper).first())
            dao.clear();assertEquals(0,dao.count())
        } finally { db.close() }
    }
    @Test fun transactionRollbackAndRetention()=runBlocking<Unit>(Dispatchers.IO) {
        val db=Room.inMemoryDatabaseBuilder(context,PlaybackDatabase::class.java).build()
        try {
            val row=PlaybackRow(UUID.randomUUID().toString(),"org.example.player","Track","","",1000,6000)
            try { db.withTransaction { db.playback().save(listOf(row));error("cancelled") } }
            catch (_: IllegalStateException) { }
            assertEquals(0,db.playback().count())
            db.playback().save(listOf(row));db.playback().prune(6001)
            assertEquals(0,db.playback().count())
        } finally { db.close() }
    }
}
