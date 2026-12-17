package org.personalhub.metrics

import org.junit.Assert.*
import org.junit.Test

class PlaybackTest {
    private val item=MediaObservation("org.example.player","Track","Artist",position=10_000)
    @Test fun playingPausesGapsRepeatsAndClockChanges() {
        val tracker=PlaybackTracker()
        val start=1_700_000_000_000L
        assertTrue(tracker.observe(listOf(item),start,0).isEmpty())
        assertTrue(tracker.observe(listOf(item),start+5000,5000).isEmpty())
        assertTrue(tracker.observe(listOf(item),start+10000,10000).isEmpty())
        assertTrue(tracker.observe(emptyList(),start+15000,15000).isEmpty())
        assertTrue(tracker.observe(listOf(item),start+20000,20000).isEmpty())
        assertTrue(tracker.observe(listOf(item),start+50000,50000).isEmpty())
        assertTrue(tracker.observe(listOf(item.copy(position=0)),start+55000,55000).isEmpty())
        assertTrue(tracker.observe(listOf(item.copy(position=0)),start+100000,60000).isEmpty())
    }
    @Test fun minimumMinuteIncludesPendingTimeAndRetainsIdentity() {
        val tracker=PlaybackTracker()
        val start=1_700_000_000_000L
        for (n in 0..59) assertTrue(tracker.observe(listOf(item),start+n*1000L,n*1000L).isEmpty())
        val first=tracker.observe(listOf(item),start+60000,60000).single()
        assertEquals(start,first.start)
        assertEquals(60000L,first.end-first.start)
        val next=tracker.observe(listOf(item),start+65000,65000).single()
        assertEquals(first.id,next.id)
        assertEquals(65000L,next.end-next.start)
    }
    @Test fun pendingPlaysResetAtEveryDiscontinuity() {
        for (boundary in listOf("skip","pause","rewind","gap","clock","reset")) {
            val tracker=PlaybackTracker()
            val start=1_700_000_000_000L
            for (n in 0..11) assertTrue(tracker.observe(listOf(item),start+n*5000L,n*5000L).isEmpty())
            var next=item
            var wall=60000L
            var tick=60000L
            when (boundary) {
                "skip" -> next=item.copy(title="Next")
                "pause" -> { tracker.observe(emptyList(),start+60000,60000); wall=65000; tick=65000 }
                "rewind" -> next=item.copy(position=0)
                "gap" -> { wall=80000; tick=80000 }
                "clock" -> wall=100000
                "reset" -> tracker.reset()
            }
            for (n in 0..11) assertTrue(boundary,tracker.observe(listOf(next),start+wall+n*5000L,tick+n*5000L).isEmpty())
            assertEquals(60000L,tracker.observe(listOf(next),start+wall+60000,tick+60000).single().let { it.end-it.start })
        }
    }
    @Test fun duplicateAppSessionsAreNotGuessed() {
        val tracker=PlaybackTracker()
        assertTrue(tracker.observe(listOf(item,item.copy(title="Other")),1000,0).isEmpty())
        assertTrue(tracker.observe(listOf(item),6000,5000).isEmpty())
    }
    @Test fun portableWireAndIdentity() {
        val tracker=PlaybackTracker()
        tracker.observe(listOf(item),1_700_000_000_000L,0)
        var spans=emptyList<PlayingSpan>()
        for (n in 1..12) spans=tracker.observe(listOf(item),1_700_000_000_000L+n*5000,n*5000L)
        val span=spans.single()
        val record=PlaybackWire.record("a".repeat(32),span)
        assertEquals("android",record.getString("platform"))
        assertEquals("2023-11-14T22:13:20Z",record.getString("start"))
        assertEquals("unknown",record.getString("media_kind"))
        val wrapper=PhoneFolderSnapshot.historyRecord("media_usage",PhoneFolderSnapshot.identity("media_usage",span.id),record.getString("end"),"a".repeat(32),null,record)
        assertTrue(wrapper.getJSONObject("payload").isNull("source_id"))
        assertFalse(wrapper.toString().contains("notification"))
    }
    @Test fun metadataChangesAndTenMinuteBound() {
        val tracker=PlaybackTracker()
        tracker.observe(listOf(item),1000,0)
        assertTrue(tracker.observe(listOf(item.copy(title="Other")),6000,5000).isEmpty())
        var spans=listOf<PlayingSpan>()
        for (n in 2..121) spans=tracker.observe(listOf(item.copy(title="Other")),1000+n*5000L,n*5000L)
        assertEquals(600000L,spans.single().end-spans.single().start)
        assertTrue(tracker.observe(listOf(item.copy(title="Other")),611000,610000).isEmpty())
        assertEquals(5000L,tracker.observe(listOf(item.copy(title="Other")),616000,615000).single().let { it.end-it.start })
    }
}
