// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.swpp.wakeup.domain.model.AlarmSchedule
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.OffsetDateTime

/**
 * 울리는 화면과 알림의 글. 잠금 화면 권한이 없으면 알림 버튼이 유일한 답이라 화면과 같은 말을 써야 한다.
 */
class AlarmRingTextTest {

    private fun at(hhmm: String): Long =
        OffsetDateTime.parse("2026-12-02T$hhmm:00+09:00").toInstant().toEpochMilli()

    private val ring = AlarmRing(
        AlarmSchedule(
            eventId = 1,
            alarmAtMillis = at("07:30"),
            departByMillis = null,
            arriveAtMillis = null,
            startAtMillis = at("09:00"),
            alarmLabel = "7:30",
            meridiem = "AM",
            eventLine = "오전 9:00 자료구조",
            placeName = null,
            arrivalLine = "오전 8:50 도착 예정",
        ),
    )

    @Test
    fun `알림 제목은 울린 시각과 화면 머리말이다`() {
        assertEquals("오전 7:30 · 지금 일어날 시각", AlarmRingText.notificationTitle(ring))
    }

    @Test
    fun `알림 본문은 일정과 도착 예정이다`() {
        assertEquals("오전 9:00 자료구조 · 오전 8:50 도착 예정", AlarmRingText.notificationBody(ring))
        assertEquals(
            "오전 9:00 자료구조",
            AlarmRingText.notificationBody(ring.copy(schedule = ring.schedule.copy(arrivalLine = null))),
        )
    }

    @Test
    fun `미루기는 화면과 알림이 같은 분을 말한다`() {
        assertEquals("${AlarmAnswers.SNOOZE_MINUTES}분 뒤 다시", AlarmRingText.snooze)
        assertEquals("5분 뒤 다시", AlarmRingText.snooze)
    }

    @Test
    fun `해제 버튼은 추적할 수 있을 때만 이동 기록을 말한다`() {
        assertEquals("일어났어요 · 이동 기록 시작", AlarmRingText.dismissButton(canTrack = true))
        assertEquals("알람 해제", AlarmRingText.dismissButton(canTrack = false))
    }
}
