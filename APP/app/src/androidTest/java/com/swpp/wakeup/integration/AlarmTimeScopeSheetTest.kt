// Partly AI-generated (Claude)
package com.swpp.wakeup.integration

import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.swpp.wakeup.data.repository.EventScope
import com.swpp.wakeup.domain.model.RiskOptionView
import com.swpp.wakeup.domain.model.RiskOptionsView
import com.swpp.wakeup.ui.alarm.AlarmTimeSheet
import com.swpp.wakeup.ui.theme.JitTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 반복 회차의 알람 시각 시트(알파 피드백 12-01). [맞추기] · [기본 추천으로 되돌리기] 를 누르면 일정 수정 · 삭제와 같은
 * "이 일정만 / 이후 일정 모두" 시트가 뜨고, 고르기 전에는 아무것도 보내지 않는다. 빠르게 고르기 칸도 같다.
 */
@RunWith(AndroidJUnit4::class)
class AlarmTimeScopeSheetTest {

    @get:Rule
    val compose = createComposeRule()

    private val options = RiskOptionsView(
        options = listOf(
            RiskOptionView("safe", "안전", "7:00", "AM", 97, null, .97),
            RiskOptionView("normal", "보통", "7:10", "AM", 90, null, .90),
            RiskOptionView("gamble", "도박", "7:25", "AM", 65, null, .65),
        ),
        selectedKey = "normal", recommendedKey = "normal", autoAdjusted = false, autoReason = null, distribution = null,
    )

    /** 보낸 것: "preset:normal:following" · "custom:430:this" · "revert:null" */
    private val sent = mutableListOf<String>()

    private fun show(scopes: List<EventScope>) = compose.setContent {
        JitTheme {
            AlarmTimeSheet(
                subtitle = "수업", options = options, onDismiss = {},
                onConfirm = { key, scope -> sent += "preset:$key:${scope?.wire}" },
                onConfirmCustom = { minutes, scope -> sent += "custom:$minutes:${scope?.wire}" },
                onRevert = { scope -> sent += "revert:${scope?.wire}" },
                initialMinutesOfDay = 430, startMinutesOfDay = 540, customSupported = true, userAlarm = true,
                scopeChoices = scopes,
            )
        }
    }

    @Test fun recurringOccurrenceAsksBeforeSavingADirectTime() {
        show(listOf(EventScope.THIS, EventScope.FOLLOWING))
        compose.onNodeWithTag("alarm_time_confirm").performClick()
        compose.waitForIdle()
        assertTrue("nothing is sent before a scope is chosen", sent.isEmpty())
        compose.onNodeWithText("반복 일정의 알람을 바꿔요").assertExists()
        compose.onNodeWithTag("scope_this").assertTextEquals("이 일정만 바꾸기")
        compose.onNodeWithTag("scope_following").assertTextEquals("이후 일정 모두 바꾸기")
        // 9:00 일정의 7:10 → 이후 회차도 시작 1시간 50분 전
        compose.onNodeWithTag("scope_sheet_detail")
            .assertTextEquals("이후 일정 모두를 고르면 이후 일정도 시작 1시간 50분 전에 울려요.")
        compose.onNodeWithTag("scope_following").performClick()
        compose.waitForIdle()
        assertEquals(listOf("custom:430:following"), sent)
        compose.onNodeWithTag("scope_sheet").assertDoesNotExist()
    }

    @Test fun aQuickPickAsksTheSameQuestion() {
        show(listOf(EventScope.THIS, EventScope.FOLLOWING))
        compose.onNodeWithTag("alarm_time_quick_safe").performClick()
        compose.onNodeWithTag("alarm_time_confirm").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("scope_sheet_detail")
            .assertTextEquals("이후 일정 모두를 고르면 이후 일정도 같은 단계(여유 있게)로 맞춰요.")
        compose.onNodeWithTag("scope_this").performClick()
        compose.waitForIdle()
        assertEquals(listOf("preset:safe:this"), sent)
    }

    @Test fun revertAsksAndCancelSendsNothing() {
        show(listOf(EventScope.THIS, EventScope.FOLLOWING))
        compose.onNodeWithTag("alarm_time_revert").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("반복 일정의 알람을 되돌려요").assertExists()
        compose.onNodeWithTag("scope_following").assertTextEquals("이후 일정 모두 되돌리기")
        compose.onNodeWithTag("scope_cancel").performClick()
        compose.waitForIdle()
        assertTrue(sent.isEmpty())
        compose.onNodeWithTag("alarm_time_revert").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("scope_following").performClick()
        compose.waitForIdle()
        assertEquals(listOf("revert:following"), sent)
    }

    @Test fun oneOffEventsAndOlderServersSaveWithoutAsking() {
        show(emptyList())
        compose.onNodeWithTag("alarm_time_confirm").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("scope_sheet").assertDoesNotExist()
        compose.onNodeWithTag("alarm_time_revert").performClick()
        compose.waitForIdle()
        assertEquals(listOf("custom:430:null", "revert:null"), sent)
    }
}
