package com.swpp.wakeup.ui.home

import com.swpp.wakeup.domain.model.UpcomingEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test
import java.time.LocalDate

// Partly AI-generated (Claude)
class ConfirmedAlarmTest {

    private fun event(id: Long, confirmed: Boolean?) = UpcomingEvent(
        id = id,
        startTime = "09:00",
        dayLabel = "월",
        title = "수원역",
        placeAndRoute = "수원역",
        alarmAt = "07:34",
        onTimeProbability = null,
        tag = null,
        planStatus = "ok",
        planStatusLabel = null,
        startAtEpochSecond = 0,
        startDate = LocalDate.of(2026, 11, 30),
        alarmOn = true,
        alarmConfirmed = confirmed,
    )

    @Test
    fun `the confirmed event drops its confirm button at once`() {
        val marked = ConfirmedAlarm.mark(event(1, confirmed = false), eventId = 1)
        assertEquals(true, marked?.alarmConfirmed)
    }

    @Test
    fun `another event is left as it is`() {
        val next = event(2, confirmed = false)
        assertSame(next, ConfirmedAlarm.mark(next, eventId = 1))
    }

    @Test
    fun `no next alarm stays none`() {
        assertNull(ConfirmedAlarm.mark(null, eventId = 1))
    }
}
