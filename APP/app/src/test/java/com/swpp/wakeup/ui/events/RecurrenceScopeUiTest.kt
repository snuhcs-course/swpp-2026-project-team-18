// Partly AI-generated (Claude)
package com.swpp.wakeup.ui.events

import com.swpp.wakeup.data.repository.EventScope
import com.swpp.wakeup.ui.home.HomeViewModel.AddState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 반복 일정 범위 시트(iter4 A2)의 화면 쪽 규칙. 시트는 반복 회차를 고칠 때만 뜨고, 요일 칸은 범위 수정을
 * 받는 서버에서만 열린다.
 */
class RecurrenceScopeUiTest {

    private val recurringEdit = AddState(
        title = "수업",
        editingEventId = 1,
        recurring = true,
        repeatWeekdays = setOf(0, 2),
        baseWeekdays = setOf(0, 2),
        scopeSupported = true,
    )

    @Test
    fun `반복 회차 수정에서만 저장 시트 선택지가 있다`() {
        assertEquals(listOf(EventScope.THIS, EventScope.FOLLOWING), recurringEdit.saveScopeChoices)
        // 반복이 아닌 일정 수정
        assertEquals(emptyList<EventScope>(), recurringEdit.copy(recurring = false).saveScopeChoices)
        // 새 반복 일정 만들기(수정이 아님)
        assertEquals(emptyList<EventScope>(), recurringEdit.copy(editingEventId = null).saveScopeChoices)
        // 구버전 서버
        assertEquals(emptyList<EventScope>(), recurringEdit.copy(scopeSupported = false).saveScopeChoices)
    }

    @Test
    fun `요일을 바꾸면 이후 일정 모두만 남고 되돌리면 둘 다 보인다`() {
        val changed = recurringEdit.copy(repeatWeekdays = setOf(1, 3))
        assertTrue(changed.weekdaysChanged)
        assertEquals(listOf(EventScope.FOLLOWING), changed.saveScopeChoices)

        val back = changed.copy(repeatWeekdays = setOf(2, 0))
        assertFalse(back.weekdaysChanged)
        assertEquals(listOf(EventScope.THIS, EventScope.FOLLOWING), back.saveScopeChoices)
    }

    @Test
    fun `요일 칸은 범위 수정을 받는 서버의 반복 회차에서만 열린다`() {
        assertTrue(recurringEdit.canEditWeekdays)
        assertFalse(recurringEdit.copy(scopeSupported = false).canEditWeekdays)
        assertFalse(recurringEdit.copy(recurring = false).canEditWeekdays)
    }

    @Test
    fun `편집 안내 문구`() {
        // 범위를 고를 수 있는 반복 회차는 안내를 띄우지 않는다. 저장할 때 범위 시트가 묻는다(사용자 요청 11-22).
        assertNull(editNoteOf(recurringEdit))
        // 구버전 서버에서는 지금처럼 이 회차만 바뀐다고 말한다.
        assertEquals("반복 일정의 이 회차만 바뀌어요. 요일은 고칠 수 없어요", editNoteOf(recurringEdit.copy(scopeSupported = false)))
        assertEquals(
            "바꾼 항목만 저장해요. 장소나 출발지를 바꾸면 경로를 다시 골라요",
            editNoteOf(recurringEdit.copy(recurring = false)),
        )
    }

    @Test
    fun `시트 줄 이름`() {
        assertEquals("이 일정만 저장", scopeLabel(EventScope.THIS, ScopeAction.SAVE))
        assertEquals("이후 일정 모두 저장", scopeLabel(EventScope.FOLLOWING, ScopeAction.SAVE))
        assertEquals("이 일정만 삭제", scopeLabel(EventScope.THIS, ScopeAction.DELETE))
        assertEquals("이후 일정 모두 삭제", scopeLabel(EventScope.FOLLOWING, ScopeAction.DELETE))
    }

    // Partly AI-generated (Claude) — 반복 회차의 알람 시각(알파 피드백 12-01)
    @Test
    fun `알람 시각 범위 시트는 바꾸기와 되돌리기를 묻는다`() {
        assertEquals("이 일정만 바꾸기", scopeLabel(EventScope.THIS, ScopeAction.ALARM))
        assertEquals("이후 일정 모두 바꾸기", scopeLabel(EventScope.FOLLOWING, ScopeAction.ALARM))
        assertEquals("이 일정만 되돌리기", scopeLabel(EventScope.THIS, ScopeAction.ALARM_REVERT))
        assertEquals("이후 일정 모두 되돌리기", scopeLabel(EventScope.FOLLOWING, ScopeAction.ALARM_REVERT))
        assertEquals("반복 일정의 알람을 바꿔요", scopeTitle(ScopeAction.ALARM))
        assertEquals("반복 일정의 알람을 되돌려요", scopeTitle(ScopeAction.ALARM_REVERT))
        // 일정 수정 · 삭제 시트의 제목과 안내는 그대로다
        assertEquals("반복 일정을 수정해요", scopeTitle(ScopeAction.SAVE))
        assertEquals("반복 일정을 삭제해요", scopeTitle(ScopeAction.DELETE))
        assertEquals("요일을 바꾸면 이 일정부터 앞으로의 반복 일정에 적용돼요.", scopeNote(ScopeAction.SAVE, weekdaysChanged = true))
        assertEquals("이 일정만 지울지, 이 일정부터 반복을 끝낼지 골라 주세요.", scopeNote(ScopeAction.DELETE))
        ScopeAction.entries.forEach { action ->
            // 화면 말에 내부 기호가 섞이지 않는다
            assertFalse(scopeNote(action).contains("τ") || scopeTitle(action).contains("τ"))
        }
    }
}
