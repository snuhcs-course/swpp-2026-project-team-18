// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.swpp.wakeup.domain.model.AlarmSchedule
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.OffsetDateTime
import java.time.ZoneId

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

    private val seoul = ZoneId.of("Asia/Seoul")

    @Test
    fun `알림 제목은 울린 시각과 화면 머리말이다`() {
        assertEquals("오전 7:30 · 지금 일어날 시각", AlarmRingText.notificationTitle(ring, seoul))
    }

    @Test
    fun `큰 시각은 이 알람이 울린 시각이다`() {
        assertEquals("오전" to "7:30", AlarmRingText.clock(ring, seoul))
        assertEquals("오후" to "12:05", AlarmRingText.clock(ring.copy(schedule = ring.schedule.copy(alarmAtMillis = at("12:05"))), seoul))
    }

    @Test
    fun `저장된 표시 글이 울린 시각과 달라도 울린 시각을 보인다`() {
        // Given 울린 뒤 동기화가 사본의 표시 글만 07:45 로 바꿨다(울린 알람은 07:30)
        val stale = ring.copy(schedule = ring.schedule.copy(alarmLabel = "7:45"))

        // Then 화면은 울린 시각 그대로다
        assertEquals("오전" to "7:30", AlarmRingText.clock(stale, seoul))
    }

    @Test
    fun `미뤄서 다시 울린 알람은 다시 울린 시각을 보인다`() {
        // Given 07:30 알람을 07:31 에 5분 미뤘다
        val snoozed = ring.schedule.snoozedTo(atMillis = at("07:36"), label = "7:36", meridiem = "AM")

        // Then 07:36 이 크게 보인다
        assertEquals("오전" to "7:36", AlarmRingText.clock(AlarmRing(snoozed), seoul))
        assertEquals("오전 7:36 · 지금 일어날 시각", AlarmRingText.notificationTitle(AlarmRing(snoozed), seoul))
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
