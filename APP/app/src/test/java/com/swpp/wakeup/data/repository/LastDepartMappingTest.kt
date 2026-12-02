// AI-generated (Claude)
package com.swpp.wakeup.data.repository

import com.google.gson.Gson
import com.swpp.wakeup.data.remote.EventDto
import com.swpp.wakeup.data.remote.ProfileDto
import com.swpp.wakeup.testing.InMemoryPrefs
import com.swpp.wakeup.alarm.ScheduledAlarmStore
import com.swpp.wakeup.testing.prefsContext
import java.time.OffsetDateTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * 마지막 출발 시각(`alarm_plan.last_depart_at`, 서버 0.23.0)이 기기 알람 사본까지 닿는지.
 * 늦음 알람([com.swpp.wakeup.alarm.LateAlarmPlan])은 이 값 하나로 걸린다.
 */
class LastDepartMappingTest {
    private val gson = Gson()
    private val zone = ZoneId.of("Asia/Seoul")
    private val profile = gson.fromJson("""{"has_home":true,"home_lat":37.5,"home_lng":127.0}""", ProfileDto::class.java)

    private fun event(lastDepart: String?): EventDto = gson.fromJson("""{
        "id":1,"title":"수업","start_at":"2030-01-01T00:00:00Z","source":"manual",
        "alarm_enabled":true,"alarm_on":true,
        "place":{"name":"302동","lat":37.6,"lng":127.1},
        "alarm_plan":{"status":"ok","alarm_at":"2029-12-31T22:30:00Z","depart_by":"2029-12-31T23:35:00Z",
          ${if (lastDepart == null) "" else "\"last_depart_at\":$lastDepart,"}
          "prep_minutes":40}
    }""", EventDto::class.java)

    @Test
    fun `마지막 출발 시각을 epoch 밀리초로 옮긴다`() {
        val schedule = event("\"2029-12-31T23:40:00Z\"").toSchedule(zone, profile)!!

        assertEquals(OffsetDateTime.parse("2029-12-31T23:40:00Z").toInstant().toEpochMilli(), schedule.lastDepartAtMillis)
    }

    @Test
    fun `구버전 서버 · null · 읽을 수 없는 값이면 null 이다`() {
        for (raw in listOf(null, "null", "\"어제\"")) {
            assertNull(raw, event(raw).toSchedule(zone, profile)!!.lastDepartAtMillis)
        }
    }

    @Test
    fun `예전 버전이 저장한 사본에는 키가 없어 null 로 읽힌다`() {
        val prefs = InMemoryPrefs()
        prefs.edit().putString(
            "schedules",
            """[{"eventId":1,"alarmAtMillis":1000,"startAtMillis":5000,"alarmLabel":"7:00","meridiem":"AM",
               "eventLine":"수업"}]""",
        ).apply()

        assertNull(ScheduledAlarmStore(prefsContext(prefs)).all().single().lastDepartAtMillis)
    }
}
