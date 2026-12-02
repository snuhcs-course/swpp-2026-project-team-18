// Partly AI-generated (Claude)
package com.swpp.wakeup.ui.alarm

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** 반복 회차의 알람 범위 시트가 이후 회차를 어떻게 바꾸는지 미리 말하는 한 줄(알파 피드백 12-01). */
class AlarmScopeTextTest {

    @Test fun `direct time says later occurrences keep the same lead before start`() {
        // 9:00 일정에 7:30 → 이후 회차도 시작 1시간 30분 전(서버가 같은 간격으로 건다)
        assertEquals(
            "이후 일정 모두를 고르면 이후 일정도 시작 1시간 30분 전에 울려요.",
            AlarmScopeText.customDetail(pickedMinutes = 7 * 60 + 30, startMinutes = 9 * 60),
        )
        // 전날 밤 알람(9:00 일정에 23:00)은 10시간 전
        assertEquals(
            "이후 일정 모두를 고르면 이후 일정도 시작 10시간 전에 울려요.",
            AlarmScopeText.customDetail(pickedMinutes = 23 * 60, startMinutes = 9 * 60),
        )
        // 시작을 모르거나 시작 뒤 시각이면 말하지 않는다(저장도 막힌다)
        assertNull(AlarmScopeText.customDetail(7 * 60, null))
        assertNull(AlarmScopeText.customDetail(9 * 60, 9 * 60))
    }

    @Test fun `quick pick says later occurrences use the same choice`() {
        assertEquals("이후 일정 모두를 고르면 이후 일정도 같은 단계(보통)로 맞춰요.", AlarmScopeText.presetDetail("보통"))
        assertEquals("이후 일정 모두를 고르면 이후 일정도 같은 단계로 맞춰요.", AlarmScopeText.presetDetail(null))
    }
}
