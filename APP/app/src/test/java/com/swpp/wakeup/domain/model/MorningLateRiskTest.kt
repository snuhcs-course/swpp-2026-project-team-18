// AI-generated (Claude) — AT-20(US-17)
package com.swpp.wakeup.domain.model

import com.google.gson.Gson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 아침 준비가 밀렸을 때 확률을 다시 읽는 규칙과 알림 반복 막기(AT-20).
 *
 * 표는 읽기 쉽게 `[i] = i`(99 에서 멈춤)로 둔다. 일정 시작 90분 전에 일어났으니 처음 확률은 90%, 10%p 아래인 80% 는
 * 10분 밀렸을 때다.
 */
class MorningLateRiskTest {

    private val minute = 60_000L
    private val wake = 1_000_000_000L
    private val table = (0..120).map { minOf(it, 99) }

    private val blocks = listOf(
        MorningBlock(1, "샤워", 15.0),
        MorningBlock(2, "아침 식사", 10.0),
        MorningBlock(3, "세탁기", 5.0, parallelizable = true),
        MorningBlock(4, "옷 입기", 5.0),
    )

    private fun session(
        table: List<Int>? = this.table,
        startOffsetMinutes: Long? = 90,
        departByOffsetMinutes: Long? = 50,
        blocks: List<MorningBlock> = this.blocks,
    ) = MorningSession(
        eventId = 7,
        startedAtMillis = wake,
        departByMillis = departByOffsetMinutes?.let { wake + it * minute },
        plannedPrepMinutes = 30,
        blocks = blocks,
        eventStartMillis = startOffsetMinutes?.let { wake + it * minute },
        probabilityByMinutesBefore = table,
    )

    private fun at(minutes: Double): Long = wake + (minutes * minute).toLong()

    // --- 표 읽기 -----------------------------------------------------------

    @Test
    fun `표가 없으면 확률은 null 이다`() {
        assertNull(MorningLateRisk.probabilityAt(null, 30))
        assertNull(MorningLateRisk.probabilityAt(emptyList(), 30))
    }

    @Test
    fun `표 끝에서 멈춘다 - 시작이 지났으면 0 이고 표보다 길면 마지막 칸`() {
        assertEquals(0, MorningLateRisk.probabilityAt(table, 0))
        assertEquals(0, MorningLateRisk.probabilityAt(table, -5))
        assertEquals(99, MorningLateRisk.probabilityAt(table, 500))
        assertEquals(42, MorningLateRisk.probabilityAt(table, 42))
    }

    @Test
    fun `표 밖으로 밀리면 양 끝 칸을 쓴다`() {
        // 표보다 이르게 일어났으면 조금 밀려도 마지막 칸 그대로다.
        val early = session(startOffsetMinutes = 200).mark(1, at(20.0))
        val a = MorningLateRisk.assess(early, at(20.0))
        assertEquals(5, a.behindMinutes)
        assertEquals(99, a.originalProbability)
        assertEquals(99, a.currentProbability)
        // 일정 시작까지 남은 것보다 더 밀리면 0 이다.
        val late = session(startOffsetMinutes = 10).mark(1, at(30.0))
        assertEquals(0, MorningLateRisk.assess(late, at(30.0)).currentProbability)
    }

    // --- 밀린 분 -----------------------------------------------------------

    @Test
    fun `계획대로 하면 밀리지 않았고 확률도 그대로다`() {
        val s = session().mark(1, at(15.0))
        val a = MorningLateRisk.assess(s, at(15.0))
        assertEquals(0, a.behindMinutes)
        assertEquals(90, a.originalProbability)
        assertEquals(90, a.currentProbability)
        assertNull(MorningLateRisk.headline(a))
        assertNull(MorningLateRisk.probabilityLine(a))
    }

    @Test
    fun `계획보다 늦게 마치면 그만큼 늦게 일어난 것으로 읽는다`() {
        val s = session().mark(1, at(21.0))
        val a = MorningLateRisk.assess(s, at(21.0))
        assertEquals(6, a.behindMinutes)
        assertEquals(84, a.currentProbability)
        assertEquals("준비가 계획보다 6분 밀렸어요", MorningLateRisk.headline(a))
        assertEquals("정시 도착 확률이 84%로 내려갔어요 (일어났을 때 90%)", MorningLateRisk.probabilityLine(a))
    }

    @Test
    fun `하고 있는 블록은 계획 소요까지는 밀린 것이 아니다`() {
        val s = session()
        assertEquals(0, MorningLateRisk.assess(s, at(14.0)).behindMinutes)
        assertEquals(0, MorningLateRisk.assess(s, at(15.0)).behindMinutes)
        assertEquals(3, MorningLateRisk.assess(s, at(18.5)).behindMinutes)
    }

    @Test
    fun `일찍 끝낸 블록이 다음 블록의 늦음을 메우고 앞서도 확률을 올리지 않는다`() {
        val early = session().mark(1, at(10.0))
        assertEquals(-5.0, MorningLateRisk.rawBehindMinutes(early, at(10.0)), 1e-9)
        assertEquals(0, MorningLateRisk.assess(early, at(10.0)).behindMinutes)
        assertEquals(90, MorningLateRisk.assess(early, at(10.0)).currentProbability)
        // 아침 식사 10분 계획을 13분 했다 → 3분 넘었지만 앞선 5분으로 메운다.
        val next = early.mark(2, at(23.0))
        assertEquals(0, MorningLateRisk.assess(next, at(23.0)).behindMinutes)
    }

    @Test
    fun `병렬 블록은 remainingPlannedMinutes 와 같은 기준으로 인정하지 않는다`() {
        // 샤워 · 아침 식사를 계획대로, 세탁기(병렬)에 2분을 따로 썼다.
        val s = session().mark(1, at(15.0)).mark(2, at(25.0)).mark(3, at(27.0))
        assertEquals(2, MorningLateRisk.assess(s, at(27.0)).behindMinutes)
        // 그 시점의 남은 계획 = 옷 입기 5분(병렬 제외). 화면의 순 여유 계산과 같은 집합이다.
        assertEquals(5.0, s.remainingPlannedMinutes(), 1e-9)
        // 지금 블록이 병렬이면 하는 동안 인정하는 계획이 없다.
        val onParallel = session().mark(1, at(15.0)).mark(2, at(25.0))
        assertEquals(1, MorningLateRisk.assess(onParallel, at(26.0)).behindMinutes)
    }

    @Test
    fun `다 마쳤으면 마지막으로 마친 시각에서 멈춘다`() {
        val s = session().mark(1, at(15.0)).mark(2, at(25.0)).mark(3, at(25.0)).mark(4, at(32.0))
        assertTrue(s.isComplete)
        assertEquals(2, MorningLateRisk.assess(s, at(80.0)).behindMinutes)
    }

    // --- 표가 없을 때 -------------------------------------------------------

    @Test
    fun `표가 없으면 밀린 분만 보이고 확률을 만들지 않는다`() {
        val s = session(table = null).mark(1, at(21.0))
        val a = MorningLateRisk.assess(s, at(21.0))
        assertEquals(6, a.behindMinutes)
        assertNull(a.originalProbability)
        assertNull(a.currentProbability)
        assertNotNull(MorningLateRisk.headline(a))
        assertNull(MorningLateRisk.probabilityLine(a))
    }

    @Test
    fun `표가 없으면 출발 시각을 넘기게 될 때 확률 없이 알린다`() {
        // 출발까지 50분, 계획 30분(병렬 제외) → 일어났을 때 여유 20분.
        val s = session(table = null).mark(1, at(34.0))
        assertNull(MorningLateRisk.plan(s, at(34.0)).notice)
        val past = session(table = null).mark(1, at(35.0))
        val notice = MorningLateRisk.plan(past, at(35.0)).notice
        assertEquals("준비가 20분 밀렸어요", notice?.title)
        assertEquals("이대로면 계획한 출발 시각보다 늦어요", notice?.text)
        assertFalse(notice!!.text.contains("%"))
    }

    @Test
    fun `예전 기록처럼 시작 시각이 없으면 표가 있어도 확률을 읽지 않는다`() {
        val legacy = Gson().fromJson(
            """{"eventId":7,"startedAtMillis":$wake,"departByMillis":null,"blocks":[{"blockId":1,"name":"샤워","plannedMinutes":15.0}]}""",
            MorningSession::class.java,
        ).copy(probabilityByMinutesBefore = table)
        val a = MorningLateRisk.assess(legacy, at(30.0))
        assertEquals(15, a.behindMinutes)
        assertNull(a.currentProbability)
        // 출발 시각도 없으니 알릴 근거가 없다. 점검도 걸지 않는다.
        val plan = MorningLateRisk.plan(legacy, at(30.0))
        assertNull(plan.notice)
        assertNull(plan.nextCheckAtMillis)
    }

    // --- 알림 · 반복 막기 ----------------------------------------------------

    @Test
    fun `10퍼센트포인트 내려가기 전에는 알리지 않는다`() {
        val s = session().mark(1, at(24.0)) // 9분 → 81%
        val plan = MorningLateRisk.plan(s, at(24.0))
        assertNull(plan.notice)
        assertFalse(plan.clearNotice)
    }

    @Test
    fun `10퍼센트포인트 내려가면 한 번 알리고 같은 블록에서는 다시 알리지 않는다`() {
        val s = session().mark(1, at(25.0)) // 10분 → 80%
        val first = MorningLateRisk.plan(s, at(25.0))
        assertEquals("준비가 10분 밀렸어요", first.notice?.title)
        assertEquals("지금 정시 도착 확률 80% · 일어났을 때 90%", first.notice?.text)
        assertEquals(2L, first.session.lateWarnedBlockId)
        assertEquals(10, first.session.lateWarnedBehindMinutes)

        // 같은 블록을 하는 동안 더 밀려도, 화면을 다시 열어도 다시 알리지 않는다.
        val again = MorningLateRisk.plan(first.session, at(45.0))
        assertNull(again.notice)
        assertNull(again.nextCheckAtMillis)
    }

    @Test
    fun `다음 블록에서는 5분 이상 더 밀려야 다시 알린다`() {
        val warned = MorningLateRisk.plan(session().mark(1, at(25.0)), at(25.0)).session
        // 아침 식사 10분 계획을 14분 → 14분 밀림. 지난 알림(10분)보다 4분 더라 알리지 않는다.
        val small = warned.mark(2, at(39.0))
        assertNull(MorningLateRisk.plan(small, at(39.0)).notice)
        // 15분 밀림이면 다시 알리고 같은 id 의 알림을 고쳐 쓴다.
        val more = warned.mark(2, at(40.0))
        val plan = MorningLateRisk.plan(more, at(40.0))
        assertEquals("준비가 15분 밀렸어요", plan.notice?.title)
        assertEquals(3L, plan.session.lateWarnedBlockId)
    }

    @Test
    fun `경고선 아래로 돌아오면 남은 알림을 치운다`() {
        val warned = MorningLateRisk.plan(session().mark(1, at(25.0)), at(25.0)).session
        // 아침 식사(계획 10분)를 5분 만에 끝내 밀림이 10분 → 5분으로 줄었다.
        val caughtUp = warned.mark(2, at(30.0))
        val plan = MorningLateRisk.plan(caughtUp, at(30.0))
        assertTrue(plan.clearNotice)
        assertNull(plan.session.lateWarnedBehindMinutes)
        assertNull(plan.notice)
    }

    @Test
    fun `다 마치면 경고를 치우고 점검을 걸지 않는다`() {
        val s = session().mark(1, at(30.0)).mark(2, at(40.0)).mark(3, at(40.0)).mark(4, at(45.0))
        val plan = MorningLateRisk.plan(s, at(45.0))
        assertTrue(plan.clearNotice)
        assertNull(plan.notice)
        assertNull(plan.nextCheckAtMillis)
    }

    // --- 탭이 없을 때의 점검 -------------------------------------------------

    @Test
    fun `탭이 없어도 경고선을 넘는 시각에 점검을 건다`() {
        // 샤워 15분 계획 + 경고선 10분 → 25분에 넘는다(1초 여유).
        val plan = MorningLateRisk.plan(session(), at(3.0))
        assertNull(plan.notice)
        assertEquals(at(25.0) + 1_000, plan.nextCheckAtMillis)
        // 그 시각에 다시 보면 알린다. 바로 앞에서는 알리지 않는다.
        assertNotNull(MorningLateRisk.plan(session(), plan.nextCheckAtMillis!!).notice)
        assertNull(MorningLateRisk.plan(session(), at(24.9)).notice)
    }

    @Test
    fun `마칠 때마다 점검 시각을 다시 계산한다`() {
        // 샤워를 18분에 마쳤다(3분 밀림) → 아침 식사 10분 계획 뒤 7분 더 밀리면 경고선이다 → 35분.
        val s = session().mark(1, at(18.0))
        assertEquals(at(35.0) + 1_000, MorningLateRisk.plan(s, at(18.0)).nextCheckAtMillis)
    }

    @Test
    fun `표가 없으면 순 여유가 0 이 되는 순간에 점검한다`() {
        val s = session(table = null)
        // 샤워 15분 + 일어났을 때 여유 20분 = 35분. 화면의 순 여유도 그때 0 이다.
        val next = MorningLateRisk.plan(s, at(1.0)).nextCheckAtMillis
        assertEquals(at(35.0) + 1_000, next)
    }

    @Test
    fun `일정 시작 뒤로는 점검을 걸지 않는다`() {
        // 시작 20분 전에 일어났고 처음 확률 20%, 10% 가 되려면 10분 밀려야 한다 → 25분 > 시작 20분.
        val s = session(startOffsetMinutes = 20)
        assertNull(MorningLateRisk.plan(s, at(1.0)).nextCheckAtMillis)
    }

    @Test
    fun `처음 확률이 10 보다 낮으면 더 내려갈 곳이 없어 알리지 않는다`() {
        val s = session(startOffsetMinutes = 5).mark(1, at(30.0))
        val plan = MorningLateRisk.plan(s, at(30.0))
        assertNull(plan.notice)
        assertNull(plan.nextCheckAtMillis)
    }

    @Test
    fun `behind minutes are exact at every millisecond, not one less from float error`() {
        // 샤워(계획 15분)를 25분 걸려 마치고 아침 식사(계획 10분)를 5분째 하는 중 → 정확히 10분 밀림.
        // 분으로 따로 나눠 빼던 때는 1분 안의 밀리초 중 약 12% 에서 9분이 됐다(12-02 기기 테스트).
        val s = MorningSession(
            eventId = 7,
            startedAtMillis = wake,
            departByMillis = wake + 50 * minute,
            plannedPrepMinutes = 25,
            blocks = listOf(
                MorningBlock(1, "샤워", 15.0, doneAtMillis = wake + 25 * minute),
                MorningBlock(2, "아침 식사", 10.0),
            ),
        )
        for (ms in 0L until minute step 7) {
            val now = wake + 30 * minute + ms
            assertEquals("ms=$ms", 10, MorningLateRisk.assess(s, now).behindMinutes)
        }
    }
}
