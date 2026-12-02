// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.swpp.wakeup.data.remote.AlarmLogInput
import com.swpp.wakeup.domain.model.AlarmSchedule
import com.swpp.wakeup.domain.model.ScheduledBlock
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.OffsetDateTime

/**
 * 울리는 알람의 판단(알파 테스트 12-01 "잠금화면 권한이 꺼져있었는데 알람이 아예 안 울리더라").
 *
 * 소리는 이제 화면이 아니라 [AlarmRingSession] 이 켠다. 같은 알람을 수신기 · 서비스 · 화면이 각각 시작해도 한 번만
 * 울리고, 이미 답한 알람은 다시 울리지 않으며, 알림 버튼이 싣고 가는 사본이 그대로 되살아나야 한다.
 */
class AlarmRingRulesTest {

    private fun at(hhmm: String): Long =
        OffsetDateTime.parse("2026-12-02T$hhmm:00+09:00").toInstant().toEpochMilli()

    private fun schedule(eventId: Long, alarm: String) = AlarmSchedule(
        eventId = eventId,
        alarmAtMillis = at(alarm),
        departByMillis = at("08:35"),
        arriveAtMillis = null,
        startAtMillis = at("09:00"),
        alarmLabel = alarm.trimStart('0'),
        meridiem = "AM",
        eventLine = "오전 9:00 수업 $eventId",
        placeName = "302동",
        arrivalLine = "오전 8:55 도착 예정",
    )

    private val first = AlarmRing(schedule(1, "07:00"))
    private val second = AlarmRing(schedule(2, "07:02"))
    private val rung = setOf(first.key, second.key)

    @Test
    fun `아무것도 울리지 않을 때 들어온 알람을 울린다`() {
        val outcome = AlarmRingRules.onIncoming(null, first, emptySet(), rung, emptySet())

        assertEquals(AlarmRingRules.Outcome.Replace(first, unanswered = null), outcome)
    }

    @Test
    fun `수신기와 서비스와 화면이 같은 알람을 시작해도 한 번만 울린다`() {
        // Given 수신기가 07:00 알람을 울렸다
        // When 서비스 · 화면이 같은 알람으로 다시 시작한다
        val outcome = AlarmRingRules.onIncoming(first, first, emptySet(), rung, emptySet())

        // Then 소리를 다시 켜지 않는다
        assertEquals(AlarmRingRules.Outcome.Ignore, outcome)
    }

    @Test
    fun `소리가 멈춘 알람도 같은 알람이 다시 들어오면 다시 울리지 않는다`() {
        val outcome = AlarmRingRules.onIncoming(first.copy(silenced = true), first, setOf(first.key), rung, emptySet())

        assertEquals(AlarmRingRules.Outcome.Ignore, outcome)
    }

    @Test
    fun `이미 답한 알람의 시작이 늦게 닿으면 울리지 않는다`() {
        // Given 알림 버튼으로 07:00 알람을 껐다
        // When 서비스 시작이 그 뒤에 닿는다
        val outcome = AlarmRingRules.onIncoming(null, first, emptySet(), rung, answeredKeys = setOf(first.key))

        // Then 다시 울리지 않는다
        assertEquals(AlarmRingRules.Outcome.Ignore, outcome)
    }

    @Test
    fun `다른 알람이 울리면 넘겨받고 앞 알람은 응답 없음으로 넘긴다`() {
        val outcome = AlarmRingRules.onIncoming(first, second, emptySet(), rung, emptySet())

        assertEquals(AlarmRingRules.Outcome.Replace(second, unanswered = first), outcome)
    }

    @Test
    fun `이미 응답 없음으로 적은 앞 알람은 넘길 때 다시 적지 않는다`() {
        val outcome = AlarmRingRules.onIncoming(
            first.copy(silenced = true), second, silencedKeys = setOf(first.key), rungKeys = rung, answeredKeys = emptySet(),
        )

        assertEquals(AlarmRingRules.Outcome.Replace(second, unanswered = null), outcome)
    }

    @Test
    fun `화면은 수신기가 울렸고 답하지 않은 최근 알람만 스스로 울린다`() {
        val now = at("07:05")

        assertTrue(AlarmRingRules.canRingFromScreen(first, rung, emptySet(), now))
        // 울리지 않은 시각(동기화가 사본만 옮긴 뒤 알림을 누름)
        assertFalse(AlarmRingRules.canRingFromScreen(first, emptySet(), emptySet(), now))
        // 이미 답했다
        assertFalse(AlarmRingRules.canRingFromScreen(first, rung, setOf(first.key), now))
        // 30분 넘게 지난 알림을 눌러 열었다
        assertFalse(AlarmRingRules.canRingFromScreen(first, rung, emptySet(), at("07:31")))
    }

    @Test
    fun `기상 알람은 울림 · 끔 · 미룸 · 응답 없음을 그대로 올린다`() {
        assertEquals(AlarmLogInput.KIND_FIRED, first.logKind(AlarmRing.Event.FIRED))
        assertEquals(AlarmLogInput.KIND_DISMISSED, first.logKind(AlarmRing.Event.DISMISSED))
        assertEquals(AlarmLogInput.KIND_SNOOZED, first.logKind(AlarmRing.Event.SNOOZED))
        assertEquals(AlarmLogInput.KIND_SILENCED, first.logKind(AlarmRing.Event.SILENCED))
    }

    @Test
    fun `알림 버튼에 실은 사본이 그대로 되살아난다`() {
        // Given 블록과 미룬 기록까지 있는 알람
        val ring = AlarmRing(
            schedule(3, "07:10").copy(
                firstAlarmAtMillis = at("07:05"),
                prepBlocks = listOf(ScheduledBlock(9, "샤워", 15.0)),
            ),
            silenced = true,
        )

        // Then 같은 값으로 읽힌다
        assertEquals(ring, AlarmRing.fromJson(ring.toJson()))
    }

    @Test
    fun `모양이 다른 사본은 버튼이 아무것도 하지 않게 null 이다`() {
        assertNull(AlarmRing.fromJson(null))
        assertNull(AlarmRing.fromJson(""))
        assertNull(AlarmRing.fromJson("{not json"))
        assertNull(AlarmRing.fromJson("""{"silenced":true}"""))
    }

    // --- 늦음 알람 ---------------------------------------------------------------------

    private fun lateOf(ring: AlarmRing, hhmm: String) =
        AlarmRing(LateAlarmPlan.lateCopy(ring.schedule, at(hhmm)), late = true)

    @Test
    fun `늦음 알람은 같은 일정의 기상 알람과 다른 키다`() {
        val late = lateOf(first, "07:00")

        // 시각까지 같아도 기상 알람의 답 · 응답 없음과 섞이지 않는다
        assertTrue(late.key != first.key)
    }

    @Test
    fun `답을 못 받은 기상 알람이 있으면 늦음 알람은 따로 울리지 않고 그 알람에 줄을 달아 다시 울린다`() {
        // Given 7:00 기상 알람이 5분 동안 답이 없어 소리만 멈췄다
        val quiet = first.copy(silenced = true)

        // When 같은 일정의 늦음 알람 시각이 된다
        val outcome = AlarmRingRules.onIncoming(quiet, lateOf(first, "07:20"), setOf(first.key), rung, emptySet())

        // Then 기상 알람 그대로(해제하면 추적 · 아침 기록), 늦을 수 있다는 줄을 달고 다시 울린다
        assertEquals(AlarmRingRules.Outcome.Upgrade(first.copy(lateLine = true, silenced = false)), outcome)
    }

    @Test
    fun `다른 일정의 늦음 알람은 울리는 알람을 넘겨받는다`() {
        val late = lateOf(second, "07:20")

        val outcome = AlarmRingRules.onIncoming(first, late, emptySet(), rung, emptySet())

        assertEquals(AlarmRingRules.Outcome.Replace(late, unanswered = first), outcome)
    }

    @Test
    fun `늦음 알람을 넘겨줄 때 올릴 응답 없음은 없다`() {
        val late = lateOf(first, "07:20")

        val outcome = AlarmRingRules.onIncoming(late, second, emptySet(), rung, emptySet()) as AlarmRingRules.Outcome.Replace

        assertEquals(second, outcome.next)
        assertNull(outcome.unanswered?.logKind(AlarmRing.Event.SILENCED))
    }

    @Test
    fun `합쳐진 늦음 알람의 시작이 다시 닿아도 다시 합치지 않는다`() {
        val late = lateOf(first, "07:20")

        val outcome = AlarmRingRules.onIncoming(first.copy(lateLine = true), late, emptySet(), rung, setOf(late.key))

        assertEquals(AlarmRingRules.Outcome.Ignore, outcome)
    }

    @Test
    fun `화면은 늦음 알람을 스스로 다시 울리지 않는다`() {
        val late = lateOf(first, "07:00")

        assertFalse(AlarmRingRules.canRingFromScreen(late, setOf(late.key), emptySet(), at("07:01")))
    }

    @Test
    fun `예전 사본에 블록 키가 없어도 빈 목록으로 읽는다`() {
        val raw = """{"schedule":{"eventId":1,"alarmAtMillis":1000,"startAtMillis":2000,"alarmLabel":"7:00",
            "meridiem":"AM","eventLine":"수업"}}"""

        assertEquals(emptyList<ScheduledBlock>(), AlarmRing.fromJson(raw)?.schedule?.prepBlocks)
    }
}
