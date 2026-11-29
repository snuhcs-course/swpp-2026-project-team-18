// AI-generated (Claude) — AT-20(US-17)
package com.swpp.wakeup.integration

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.swpp.wakeup.domain.model.MorningBlock
import com.swpp.wakeup.domain.model.MorningSession
import com.swpp.wakeup.ui.morning.MorningProgressScreen
import com.swpp.wakeup.ui.theme.JitTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** 아침 기록 화면의 "준비가 밀렸어요" 카드: 표가 있으면 확률을 다시 읽고, 없으면 밀린 분만 보인다 */
@RunWith(AndroidJUnit4::class)
class MorningLateCardTest {

    @get:Rule
    val compose = createComposeRule()

    private val minute = 60_000L
    private val now = System.currentTimeMillis()

    /** 30분 전에 일어났고 샤워(계획 15분)를 25분 걸려 마쳤다 → 10분 밀림. 일정 시작은 일어난 뒤 90분 */
    private fun lateSession(table: List<Int>?) = MorningSession(
        eventId = 7,
        startedAtMillis = now - 30 * minute,
        departByMillis = now + 20 * minute,
        plannedPrepMinutes = 25,
        blocks = listOf(
            MorningBlock(1, "샤워", 15.0, doneAtMillis = now - 5 * minute),
            MorningBlock(2, "아침 식사", 10.0),
        ),
        eventStartMillis = now + 60 * minute,
        probabilityByMinutesBefore = table,
    )

    private fun show(session: MorningSession) {
        compose.setContent {
            JitTheme {
                MorningProgressScreen(session = session, onBack = {}, onMarkDone = {}, onUndo = {}, onFinish = {})
            }
        }
    }

    @Test
    fun lateBlockShowsRecomputedProbabilityWithOriginal() {
        show(lateSession(table = (0..120).map { minOf(it, 99) }))
        compose.onNodeWithTag("morning_late").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("준비가 계획보다 10분 밀렸어요").assertIsDisplayed()
        compose.onNodeWithText("정시 도착 확률이 80%로 내려갔어요 (일어났을 때 90%)").assertIsDisplayed()
    }

    @Test
    fun withoutTableOnlyMinutesBehindAreShown() {
        show(lateSession(table = null))
        compose.onNodeWithText("준비가 계획보다 10분 밀렸어요").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("정시 도착 확률", substring = true).assertDoesNotExist()
    }

    @Test
    fun onPlanShowsNoCard() {
        show(lateSession(table = null).copy(blocks = listOf(MorningBlock(1, "샤워", 40.0))))
        compose.onNodeWithTag("morning_late").assertDoesNotExist()
    }
}
