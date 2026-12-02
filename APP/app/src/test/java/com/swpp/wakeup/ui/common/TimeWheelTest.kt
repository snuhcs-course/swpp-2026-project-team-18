// AI-generated (Claude)
package com.swpp.wakeup.ui.common

import com.swpp.wakeup.ui.common.TimeWheelMath.centeredValue
import com.swpp.wakeup.ui.common.TimeWheelMath.firstRowFor
import com.swpp.wakeup.ui.common.TimeWheelMath.rowCount
import com.swpp.wakeup.ui.common.TimeWheelMath.valueAt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 시각 휠(iter4 H2-5)의 계산. 0~23 시 ↔ 오전/오후 · 1~12 시, 분 간격, 줄 번호 ↔ 값. */
class TimeWheelTest {

    @Test
    fun `0시와 12시는 12로 보인다`() {
        assertEquals(12, TimeWheelMath.hour12(0))
        assertEquals(12, TimeWheelMath.hour12(12))
        assertEquals(1, TimeWheelMath.hour12(13))
        assertEquals(11, TimeWheelMath.hour12(23))
        assertEquals(9, TimeWheelMath.hour12(9))
    }

    @Test
    fun `오전 12시는 0시이고 오후 12시는 12시다`() {
        assertEquals(0, TimeWheelMath.hour24(pm = false, hour12 = 12))
        assertEquals(12, TimeWheelMath.hour24(pm = true, hour12 = 12))
        assertEquals(13, TimeWheelMath.hour24(pm = true, hour12 = 1))
        assertEquals(9, TimeWheelMath.hour24(pm = false, hour12 = 9))
        for (h in 0..23) {
            assertEquals(h, TimeWheelMath.hour24(TimeWheelMath.isPm(h), TimeWheelMath.hour12(h)))
        }
    }

    @Test
    fun `분 열은 간격대로 두 자리로 쓴다`() {
        val one = TimeWheelMath.minutes(1)
        assertEquals(60, one.size)
        assertEquals("00", one.first())
        assertEquals("59", one.last())
        assertEquals(listOf("00", "05", "10", "15", "20", "25", "30", "35", "40", "45", "50", "55"), TimeWheelMath.minutes(5))
    }

    @Test
    fun `간격에 맞지 않는 분은 앞 칸으로 내린다`() {
        assertEquals(40, TimeWheelMath.snapMinute(43, 5))
        assertEquals(55, TimeWheelMath.snapMinute(59, 5))
        assertEquals(43, TimeWheelMath.snapMinute(43, 1))
        assertEquals(59, TimeWheelMath.snapMinute(75, 1))
    }

    @Test
    fun `큰 글자와 안내 한 줄`() {
        assertEquals("오전" to "9:00", TimeWheelMath.readout(9, 0))
        assertEquals("오전" to "12:05", TimeWheelMath.readout(0, 5))
        assertEquals("오후" to "12:30", TimeWheelMath.readout(12, 30))
        assertEquals("오후" to "9:02", TimeWheelMath.readout(21, 2))
        assertEquals("위아래로 밀어서 골라요 · 5분 단위", TimeWheelMath.guide(5))
    }

    @Test
    fun `끝없이 도는 열은 가운데쯤에서 시작하고 값이 돌아온다`() {
        val size = 12
        assertEquals(12_000, rowCount(size, loop = true))
        val first = firstRowFor(8, size, loop = true) // "9"
        assertEquals(8, valueAt(first + TimeWheelMath.CENTER_ROW, size, loop = true))
        assertEquals(8, centeredValue(first + TimeWheelMath.CENTER_ROW, size, loop = true))
        // 12 다음은 1
        assertEquals(0, valueAt(first + TimeWheelMath.CENTER_ROW + 4, size, loop = true))
        // 손으로 끝까지 갈 수 없을 만큼 위아래 여유가 있다
        assertTrue(first > 1_000 && rowCount(size, true) - first > 1_000)
    }

    @Test
    fun `끝이 있는 열은 위아래 빈 줄 둘씩이고 가운데 값을 끝 값으로 붙잡는다`() {
        val size = 2
        assertEquals(6, rowCount(size, loop = false))
        assertNull(valueAt(0, size, loop = false))
        assertNull(valueAt(1, size, loop = false))
        assertEquals(0, valueAt(2, size, loop = false))
        assertEquals(1, valueAt(3, size, loop = false))
        assertNull(valueAt(4, size, loop = false))
        assertEquals(0, firstRowFor(0, size, loop = false))
        assertEquals(1, firstRowFor(1, size, loop = false))
        assertEquals(0, centeredValue(1, size, loop = false))
        assertEquals(1, centeredValue(3, size, loop = false))
        assertEquals(1, centeredValue(5, size, loop = false))
    }

    // Partly AI-generated (Claude) — 알람 시각 시트의 빠르게 고르기 칸을 누르면 휠이 따라간다(11-16 피드백)
    @Test
    fun `밖에서 값이 바뀌면 지금 자리에서 가장 가까운 같은 값으로 간다`() {
        val size = 12
        val center = firstRowFor(5, size, loop = true) + TimeWheelMath.CENTER_ROW // 지금 가운데 값 5
        val target = TimeWheelMath.nearestFirstRow(7, center, size, loop = true)
        assertEquals(7, valueAt(target + TimeWheelMath.CENTER_ROW, size, loop = true))
        assertEquals(2, target + TimeWheelMath.CENTER_ROW - center) // 두 칸만 굴러간다
        // 반대쪽이 더 가까우면 그쪽(11 → 1 은 두 칸 아래)
        val at11 = firstRowFor(11, size, loop = true) + TimeWheelMath.CENTER_ROW
        val to1 = TimeWheelMath.nearestFirstRow(1, at11, size, loop = true)
        assertEquals(2, to1 + TimeWheelMath.CENTER_ROW - at11)
        // 끝이 있는 열(오전/오후)은 처음 자리 그대로
        assertEquals(firstRowFor(1, 2, loop = false), TimeWheelMath.nearestFirstRow(1, 2, 2, loop = false))
    }

    // Partly AI-generated (Claude) — 알파 피드백 12-01: 시를 굴려 11 ↔ 12 를 지나면 오전/오후도 바뀐다
    @Test
    fun `시를 11에서 12로 내리면 오후로 12에서 11로 올리면 오전으로 바뀐다`() {
        assertEquals(12, TimeWheelMath.rolledHour(11, rows = 1, shown = 12)) // 오전 11시 → 오후 12시
        assertEquals(11, TimeWheelMath.rolledHour(12, rows = -1, shown = 11)) // 오후 12시 → 오전 11시
        // 12 ↔ 1 은 같은 쪽 그대로다
        assertEquals(13, TimeWheelMath.rolledHour(12, rows = 1, shown = 1)) // 오후 12시 → 오후 1시
        assertEquals(12, TimeWheelMath.rolledHour(13, rows = -1, shown = 12)) // 오후 1시 → 오후 12시
        assertEquals(1, TimeWheelMath.rolledHour(0, rows = 1, shown = 1)) // 오전 12시 → 오전 1시
        // 그 밖의 칸은 오전/오후를 건드리지 않는다
        assertEquals(10, TimeWheelMath.rolledHour(9, rows = 1, shown = 10))
        assertEquals(20, TimeWheelMath.rolledHour(21, rows = -1, shown = 8))
    }

    @Test
    fun `자정을 넘어도 오전 오후가 바뀐다`() {
        assertEquals(0, TimeWheelMath.rolledHour(23, rows = 1, shown = 12)) // 오후 11시 → 오전 12시
        assertEquals(23, TimeWheelMath.rolledHour(0, rows = -1, shown = 11)) // 오전 12시 → 오후 11시
        for (h in 0..23) {
            // 한 줄씩 내렸다 올리면 제자리다
            val down = TimeWheelMath.rolledHour(h, rows = 1, shown = TimeWheelMath.hour12((h + 1) % 24))
            assertEquals((h + 1) % 24, down)
            assertEquals(h, TimeWheelMath.rolledHour(down, rows = -1, shown = TimeWheelMath.hour12(h)))
        }
    }

    @Test
    fun `여러 줄을 한 번에 굴려도 지난 경계만큼 바뀐다`() {
        assertEquals(13, TimeWheelMath.rolledHour(10, rows = 3, shown = 1)) // 오전 10시 → 오후 1시
        assertEquals(10, TimeWheelMath.rolledHour(14, rows = -4, shown = 10)) // 오후 2시 → 오전 10시
        assertEquals(21, TimeWheelMath.rolledHour(9, rows = 12, shown = 9)) // 한 바퀴는 열두 시간
        assertEquals(9, TimeWheelMath.rolledHour(9, rows = 24, shown = 9))
        assertEquals(1, TimeWheelMath.rolledHour(23, rows = -22, shown = 1))
    }

    @Test
    fun `셈이 가운데 값과 어긋나면 가운데 값의 가까운 쪽을 따른다`() {
        // 10시에서 한 줄을 셌는데 가운데가 3이면 셈을 버리고 3 중 10시에 가까운 오후 3시로 본다
        assertEquals(15, TimeWheelMath.rolledHour(9, rows = 1, shown = 3))
        assertEquals(1, TimeWheelMath.rolledHour(23, rows = 0, shown = 1))
        for (h in 0..23) for (rows in -13..13) for (shown in 1..12) {
            assertEquals(shown, TimeWheelMath.hour12(TimeWheelMath.rolledHour(h, rows, shown)))
        }
    }
}
