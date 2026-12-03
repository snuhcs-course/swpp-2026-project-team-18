// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.swpp.wakeup.data.remote.AlarmLogInput
import com.swpp.wakeup.domain.model.AlarmSchedule
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.OffsetDateTime

/**
 * "지금 나가도 늦어요" 알람(서버 0.23.0 `last_depart_at`)을 언제 거는지 · 합치는지 · 울리는지 · 무엇을 올리는지.
 * 규칙은 docs/iter5/late-alarm.md 에 있다.
 *
 * 예시는 서버 문서(alpha-feedback-server.md §2)의 9:00 일정, 이동 20분, 버퍼 5분이다. 출발(`depart_by`) 8:35,
 * 마지막 출발 시각 8:40.
 */
class LateAlarmPlanTest {

    private fun at(hhmm: String, second: Int = 0): Long =
        OffsetDateTime.parse("2026-12-02T$hhmm:${"%02d".format(second)}+09:00").toInstant().toEpochMilli()

    private val horizon = 7L * 24 * 60 * 60 * 1000

    private fun schedule(eventId: Long = 1, alarm: String = "07:30", lastDepart: Long? = at("08:40")) = AlarmSchedule(
        eventId = eventId,
        alarmAtMillis = at(alarm),
        departByMillis = at("08:35"),
        arriveAtMillis = at("08:55"),
        startAtMillis = at("09:00"),
        alarmLabel = alarm,
        meridiem = "AM",
        eventLine = "오전 9:00 수업 $eventId",
        placeName = "302동",
        arrivalLine = "오전 8:55 도착 예정",
        lastDepartAtMillis = lastDepart,
    )

    // --- 언제 거는가 -------------------------------------------------------------------

    @Test
    fun `기상 알람보다 뒤면 마지막 출발 시각에 따로 건다`() {
        val decision = LateAlarmPlan.decide(at("08:40"), wakeRingAtMillis = at("07:30"), nowMillis = at("07:00"), settled = false)

        assertEquals(LateAlarmPlan.Decision.Separate(at("08:40")), decision)
    }

    @Test
    fun `마지막 출발 시각이 없으면 걸지 않는다`() {
        assertEquals(LateAlarmPlan.Decision.None, LateAlarmPlan.decide(null, at("07:30"), at("07:00"), settled = false))
    }

    @Test
    fun `이미 지났으면 걸지 않는다`() {
        assertEquals(LateAlarmPlan.Decision.None, LateAlarmPlan.decide(at("08:40"), at("07:30"), at("08:40"), settled = false))
        assertEquals(LateAlarmPlan.Decision.None, LateAlarmPlan.decide(at("08:40"), at("07:30"), at("08:41"), settled = false))
    }

    @Test
    fun `출발 · 도착이 있거나 이미 울렸으면 걸지 않는다`() {
        assertEquals(LateAlarmPlan.Decision.None, LateAlarmPlan.decide(at("08:40"), at("07:30"), at("07:00"), settled = true))
    }

    // --- 기상 알람과 겹치면 합친다 -------------------------------------------------------------

    @Test
    fun `기상 알람과 같은 분이면 따로 걸지 않고 기상 알람에 합친다`() {
        // 8:40 기상 알람, 마지막 출발 시각 8:40:30 — 같은 분에 알람 둘이 울리면 안 된다
        val decision = LateAlarmPlan.decide(at("08:40", 30), at("08:40"), at("07:00"), settled = false)

        assertEquals(LateAlarmPlan.Decision.MergeIntoWake, decision)
    }

    @Test
    fun `기상 알람보다 앞이면 먼저 울리지 않고 기상 알람에 합친다`() {
        // 서버 문서의 예: 8:30 으로 굳힌 반복 일정의 한 회차가 멀어 마지막 출발 시각이 8:20
        val decision = LateAlarmPlan.decide(at("08:20"), at("08:30"), at("07:00"), settled = false)

        assertEquals(LateAlarmPlan.Decision.MergeIntoWake, decision)
    }

    @Test
    fun `한 분이라도 뒤면 따로 건다`() {
        val decision = LateAlarmPlan.decide(at("08:41"), at("08:40", 59), at("07:00"), settled = false)

        assertEquals(LateAlarmPlan.Decision.Separate(at("08:41")), decision)
    }

    @Test
    fun `합친 기상 알람은 울릴 때 늦을 수 있다는 줄을 단다`() {
        assertTrue(LateAlarmPlan.wakeCarriesLateLine(schedule(alarm = "08:30", lastDepart = at("08:20")), settled = false))
        assertTrue(LateAlarmPlan.wakeCarriesLateLine(schedule(alarm = "08:40", lastDepart = at("08:40")), settled = false))
        // 따로 건 경우 · 값이 없는 경우 · 이미 나선 경우는 달지 않는다
        assertFalse(LateAlarmPlan.wakeCarriesLateLine(schedule(alarm = "07:30"), settled = false))
        assertFalse(LateAlarmPlan.wakeCarriesLateLine(schedule(alarm = "08:30", lastDepart = null), settled = false))
        assertFalse(LateAlarmPlan.wakeCarriesLateLine(schedule(alarm = "08:30", lastDepart = at("08:20")), settled = true))
    }

    // --- 동기화 -----------------------------------------------------------------------

    @Test
    fun `동기화는 이미 울린 기상 알람 뒤의 늦음 알람도 건다`() {
        // Given 7:30 기상 알람은 울렸고(다가오는 기상 알람에 없다) 지금은 8:00
        val armed = LateAlarmPlan.toArm(
            schedules = listOf(schedule()),
            upcomingWake = emptyList(),
            settledEventIds = emptySet(),
            nowMillis = at("08:00"),
            horizonMillis = horizon,
            max = 20,
        )

        // Then 8:40 에 늦음 알람 하나. 사본의 울릴 시각이 마지막 출발 시각이다
        assertEquals(listOf(at("08:40")), armed.map { it.alarmAtMillis })
        assertEquals(1L, armed.single().eventId)
    }

    @Test
    fun `미룬 기상 알람이 마지막 출발 시각을 넘으면 동기화도 따로 걸지 않는다`() {
        // Given 8:35 기상 알람을 8:38 로 미뤘다가 다시 8:43 으로 미뤘다(기기 사본만 바뀜)
        val snoozed = schedule(alarm = "08:35").snoozedTo(at("08:43"), "8:43", "AM")

        val armed = LateAlarmPlan.toArm(
            schedules = listOf(schedule(alarm = "08:35")),
            upcomingWake = listOf(snoozed),
            settledEventIds = emptySet(),
            nowMillis = at("08:39"),
            horizonMillis = horizon,
            max = 20,
        )

        // Then 8:43 의 기상 알람이 늦을 수 있다는 줄을 단다. 8:40 에 따로 울리지 않는다
        assertTrue(armed.isEmpty())
    }

    @Test
    fun `출발 · 도착이 있는 일정은 동기화가 다시 걸지 않는다`() {
        val armed = LateAlarmPlan.toArm(
            schedules = listOf(schedule(eventId = 1), schedule(eventId = 2)),
            upcomingWake = emptyList(),
            settledEventIds = setOf(1L),
            nowMillis = at("08:00"),
            horizonMillis = horizon,
            max = 20,
        )

        assertEquals(listOf(2L), armed.map { it.eventId })
    }

    @Test
    fun `동기화는 일정마다 하나만 울릴 시각 순으로 상한까지 건다`() {
        val armed = LateAlarmPlan.toArm(
            schedules = listOf(
                schedule(eventId = 3, lastDepart = at("10:10")),
                schedule(eventId = 1, lastDepart = at("08:40")),
                schedule(eventId = 1, lastDepart = at("08:40")),
                schedule(eventId = 2, lastDepart = at("09:20")),
            ),
            upcomingWake = emptyList(),
            settledEventIds = emptySet(),
            nowMillis = at("08:00"),
            horizonMillis = horizon,
            max = 2,
        )

        assertEquals(listOf(1L, 2L), armed.map { it.eventId })
    }

    @Test
    fun `7일보다 먼 늦음 알람은 걸지 않는다`() {
        val armed = LateAlarmPlan.toArm(
            schedules = listOf(schedule(lastDepart = at("08:40") + horizon + 60_000)),
            upcomingWake = emptyList(),
            settledEventIds = emptySet(),
            nowMillis = at("08:00"),
            horizonMillis = horizon,
            max = 20,
        )

        assertTrue(armed.isEmpty())
    }

    @Test
    fun `늦음 알람 사본은 미룬 기록과 제안을 지운다`() {
        val source = schedule().copy(
            firstAlarmAtMillis = at("07:25"),
            proposedAlarmAtMillis = at("07:20"),
            proposalAnswerByMillis = at("07:00"),
            proposalReason = "길이 막혀요",
        )

        val late = LateAlarmPlan.lateCopy(source, at("08:40"))

        assertEquals(at("08:40"), late.alarmAtMillis)
        assertEquals(at("08:40"), late.plannedAlarmAtMillis)
        assertNull(late.firstAlarmAtMillis)
        assertNull(late.proposedAlarmAtMillis)
        assertNull(late.proposalAnswerByMillis)
        assertEquals(source.eventLine, late.eventLine)
    }

    // --- 미루기 -----------------------------------------------------------------------

    @Test
    fun `기상 알람을 미룬 시각이 늦음 알람보다 앞이면 늦음 알람을 둔다`() {
        val late = LateAlarmPlan.lateCopy(schedule(), at("08:40"))
        val snoozed = schedule(alarm = "08:30").snoozedTo(at("08:35"), "8:35", "AM")

        assertTrue(LateAlarmPlan.keepAfterSnooze(late, snoozed))
    }

    @Test
    fun `기상 알람을 미룬 시각이 늦음 알람과 같은 분이거나 뒤면 늦음 알람을 거둔다`() {
        val late = LateAlarmPlan.lateCopy(schedule(), at("08:40"))

        assertFalse(LateAlarmPlan.keepAfterSnooze(late, schedule(alarm = "08:35").snoozedTo(at("08:40", 20), "8:40", "AM")))
        assertFalse(LateAlarmPlan.keepAfterSnooze(late, schedule(alarm = "08:38").snoozedTo(at("08:43"), "8:43", "AM")))
    }

    // --- 울릴 때 --------------------------------------------------------------------

    @Test
    fun `출발 · 도착 · 이미 울림이 하나도 없을 때만 울린다`() {
        assertTrue(LateAlarmPlan.shouldRing(settled = false, departed = false, arrived = false))
        assertFalse(LateAlarmPlan.shouldRing(settled = false, departed = true, arrived = false))
        assertFalse(LateAlarmPlan.shouldRing(settled = false, departed = false, arrived = true))
        assertFalse(LateAlarmPlan.shouldRing(settled = true, departed = false, arrived = false))
    }

    // --- 올리는 기록 -------------------------------------------------------------------

    @Test
    fun `늦음 알람은 울림만 late_fired 로 올리고 끄기 · 미루기 · 응답 없음은 올리지 않는다`() {
        val ring = AlarmRing(LateAlarmPlan.lateCopy(schedule(), at("08:40")), late = true)

        assertEquals(AlarmLogInput.KIND_LATE_FIRED, ring.logKind(AlarmRing.Event.FIRED))
        assertNull(ring.logKind(AlarmRing.Event.DISMISSED))
        assertNull(ring.logKind(AlarmRing.Event.SNOOZED))
        assertNull(ring.logKind(AlarmRing.Event.SILENCED))
    }

    @Test
    fun `늦음 알람 기록의 alarm_at 은 마지막 출발 시각이다`() {
        val ring = AlarmRing(LateAlarmPlan.lateCopy(schedule(), at("08:40")), late = true)

        val log = alarmLogOf(ring.logKind(AlarmRing.Event.FIRED)!!, ring.schedule, nowMillis = at("08:40", 1))

        assertEquals(AlarmLogInput.KIND_LATE_FIRED, log.kind)
        assertEquals(at("08:40"), OffsetDateTime.parse(log.alarmAt).toInstant().toEpochMilli())
        assertNull(log.snoozeMinutes)
    }

    @Test
    fun `늦을 수 있다는 줄을 단 기상 알람은 그대로 기상 알람 기록이다`() {
        val ring = AlarmRing(schedule(alarm = "08:30", lastDepart = at("08:20")), lateLine = true)

        assertEquals(AlarmLogInput.KIND_FIRED, ring.logKind(AlarmRing.Event.FIRED))
        assertEquals(AlarmLogInput.KIND_DISMISSED, ring.logKind(AlarmRing.Event.DISMISSED))
    }
}
