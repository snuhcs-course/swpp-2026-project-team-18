// Partly AI-generated (Claude)
package com.swpp.wakeup.domain.model

import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 루틴 블록의 요일(알파 피드백 "무슨 요일에 할지를 체크하면 자동으로 계산", alpha-feedback-server.md §4).
 *
 * 합계는 서버 `RoutineBlock.included_on` 과 같은 규칙이어야 한다 — 기본 포함이고 그 요일일 때. 다르면 편집 화면의
 * "더하면 N분" 과 그 요일 알람의 준비 시간이 어긋나 보인다.
 */
class RoutineWeekdaysTest {

    private fun block(
        id: Long,
        min: Int,
        max: Int,
        included: Boolean = true,
        weekdays: Set<Int> = RoutineWeekdays.ALL,
        checked: Boolean = included,
    ) = RoutineBlockView(
        id = id,
        name = "블록$id",
        minMinutes = min,
        maxMinutes = max,
        rangeLabel = "$min~${max}분",
        dropCost = DropCost.MEDIUM,
        parallelizable = false,
        includedByDefault = included,
        order = id.toInt(),
        observationCount = 0,
        observedMeanLabel = null,
        learningNote = "note",
        checked = checked,
        weekdays = weekdays,
    )

    private val MON = 0
    private val SAT = 5

    private val blocks = listOf(
        block(1, 10, 15), // 매일
        block(2, 20, 30, weekdays = RoutineWeekdays.WEEKDAYS), // 출근 준비, 평일만
        block(3, 40, 40, weekdays = RoutineWeekdays.WEEKEND), // 운동, 주말만
        block(4, 5, 5, included = false), // 기본 포함이 아니면 요일과 관계없이 빠진다
        block(5, 7, 7, weekdays = emptySet()), // 어느 요일에도 기본으로 넣지 않음
    )

    @Test
    fun `요일별 합은 기본 포함이고 그 요일인 블록만 더한다`() {
        val state = RoutineEditorState(blocks = blocks, weekdaysSupported = true)

        assertEquals(listOf(1L, 2L), state.includedOn(MON).map { it.id })
        assertEquals("더하면 30~45분", state.sumLabelOn(MON))
        assertEquals(listOf(1L, 3L), state.includedOn(SAT).map { it.id })
        assertEquals("더하면 50~55분", state.sumLabelOn(SAT))
    }

    @Test
    fun `요일을 주지 않으면 전처럼 체크만 더한다`() {
        val state = RoutineEditorState(blocks = blocks)
        assertEquals("더하면 77~92분", state.sumLabelOn(null))
        assertEquals(state.sumLabelOn(null), state.simpleSumLabel)
        assertEquals(4, state.includedCount)
    }

    @Test
    fun `그 요일에 넣을 블록이 없으면 합계가 없다`() {
        val state = RoutineEditorState(blocks = listOf(block(1, 10, 20, weekdays = RoutineWeekdays.WEEKEND)))
        assertNull(state.sumLabelOn(MON))
    }

    @Test
    fun `일정별 모드는 서버 체크를 그대로 쓴다`() {
        // 서버가 그 일정의 요일과 일정별 체크까지 따져 checked 를 준다. 앱이 요일로 다시 거르면 직접 켠 블록이 빠진다.
        val state = RoutineEditorState(
            blocks = listOf(block(1, 10, 20, weekdays = RoutineWeekdays.WEEKEND, checked = true)),
            eventId = 7,
            weekdaysSupported = true,
        )
        assertEquals("더하면 10~20분", state.sumLabelOn(MON))
        assertFalse(state.showsWeekdaySum)
    }

    @Test
    fun `요일별 합계는 매일이 아닌 기본 포함 블록이 있고 서버가 받을 때만 보인다`() {
        assertTrue(RoutineEditorState(blocks = blocks, weekdaysSupported = true).showsWeekdaySum)
        assertFalse("구버전 서버", RoutineEditorState(blocks = blocks, weekdaysSupported = false).showsWeekdaySum)
        assertFalse(
            "모두 매일이면 어느 요일이든 같다",
            RoutineEditorState(blocks = listOf(block(1, 10, 15)), weekdaysSupported = true).showsWeekdaySum,
        )
        assertFalse(
            "기본 포함이 아닌 블록의 요일은 쓰이지 않는다",
            RoutineEditorState(
                blocks = listOf(block(1, 10, 15), block(2, 5, 5, included = false, weekdays = RoutineWeekdays.WEEKEND)),
                weekdaysSupported = true,
            ).showsWeekdaySum,
        )
    }

    @Test
    fun `서버가 0 23 0 이상이어야 요일을 받는다`() {
        assertTrue(RoutineWeekdays.supported("0.23.0"))
        assertTrue(RoutineWeekdays.supported("0.24.1"))
        assertFalse(RoutineWeekdays.supported("0.22.0"))
        assertFalse("모르면 그리지 않는다", RoutineWeekdays.supported(null))
    }

    @Test
    fun `서버 값과 요일 집합을 오간다`() {
        assertEquals(RoutineWeekdays.ALL, RoutineWeekdays.fromWire(null))
        assertEquals(setOf(0, 6), RoutineWeekdays.fromWire(listOf(6, 0, 9, -1)))
        assertEquals(emptySet<Int>(), RoutineWeekdays.fromWire(emptyList()))
        assertEquals(listOf(0, 2, 6), RoutineWeekdays.toWire(setOf(6, 2, 0)))
        assertEquals(setOf(0, 1), RoutineWeekdays.toggle(setOf(0), 1))
        assertEquals(setOf(0), RoutineWeekdays.toggle(setOf(0, 1), 1))
    }

    @Test
    fun `요일 이름과 바로 고르기`() {
        assertEquals("매일", RoutineWeekdays.label(RoutineWeekdays.ALL))
        assertEquals("평일", RoutineWeekdays.label(setOf(4, 3, 2, 1, 0)))
        assertEquals("주말", RoutineWeekdays.label(setOf(5, 6)))
        assertEquals("요일 없음", RoutineWeekdays.label(emptySet()))
        assertEquals("월·수·금", RoutineWeekdays.label(setOf(4, 0, 2)))
        assertEquals(
            listOf(RoutineWeekdays.ALL, setOf(0, 1, 2, 3, 4), setOf(5, 6)),
            RoutineWeekdays.Preset.entries.map { it.days },
        )
    }

    @Test
    fun `합계 기준 요일 문구와 폼 안내`() {
        // 2026-12-01 은 화요일
        val today = RoutineWeekdays.of(LocalDate.of(2026, 12, 1))
        assertEquals(1, today)
        assertEquals("오늘(화) 기준", RoutineWeekdays.basisLabel(today, today))
        assertEquals("토요일 기준", RoutineWeekdays.basisLabel(SAT, today))
        assertEquals("평일 일정에만 기본으로 넣어요", RoutineWeekdays.hint(RoutineWeekdays.WEEKDAYS, includedByDefault = true))
        assertEquals("요일과 관계없이 모든 일정에 기본으로 넣어요", RoutineWeekdays.hint(RoutineWeekdays.ALL, true))
        assertEquals("어느 요일에도 기본으로 넣지 않아요", RoutineWeekdays.hint(emptySet(), true))
        assertTrue(RoutineWeekdays.hint(RoutineWeekdays.WEEKDAYS, includedByDefault = false).startsWith("기본 포함이 꺼져"))
    }
}
