// Partly AI-generated (Claude)
package com.swpp.wakeup.integration

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.assertWidthIsAtLeast
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.swpp.wakeup.domain.model.BlockDraft
import com.swpp.wakeup.domain.model.DropCost
import com.swpp.wakeup.domain.model.RoutineBlockView
import com.swpp.wakeup.domain.model.RoutineEditorState
import com.swpp.wakeup.domain.model.RoutineWeekdays
import com.swpp.wakeup.ui.routines.BlockDraftSheet
import com.swpp.wakeup.ui.routines.RoutineEditorScreen
import com.swpp.wakeup.ui.theme.JitTheme
import org.junit.Rule
import org.junit.Test

/**
 * 루틴 블록 요일(알파 피드백, 서버 0.23.0). 360dp 화면 · 큰 글씨에서 요일 칩 일곱 칸이 48dp 이고 켜짐을 selected 로 알리는지,
 * 요일별 합계가 기준 요일을 따라 바뀌는지 본다. 서버를 부르지 않는다.
 */
class RoutineWeekdayChipsTest {
    @get:Rule val compose = createComposeRule()

    @Composable
    private fun Phone(content: @Composable () -> Unit) {
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, 1.5f)) {
            JitTheme { Box(Modifier.requiredWidth(360.dp).fillMaxHeight()) { content() } }
        }
    }

    @Composable
    private fun Sheet(initial: Set<Int>, supported: Boolean = true) {
        var draft by remember { mutableStateOf(BlockDraft(id = 1, name = "출근 준비", minText = "10", maxText = "20", weekdays = initial)) }
        BlockDraftSheet(
            draft = draft, saving = false,
            onName = {}, onMin = {}, onMax = {}, onDropCost = {}, onParallel = {}, onIncluded = {},
            onSave = {}, onDelete = {}, onDismiss = {},
            onWeekdays = { draft = draft.copy(weekdays = it) },
            weekdaysSupported = supported,
        )
    }

    @Test fun dayChipsKeep48DpTargetsAndSelectedState() {
        compose.setContent { Phone { Sheet(RoutineWeekdays.WEEKDAYS) } }

        (0..6).forEach { day ->
            val chip = compose.onNodeWithTag("block_day_$day").performScrollTo().assertIsDisplayed()
                .assertHeightIsAtLeast(48.dp).assertWidthIsAtLeast(48.dp)
            if (day < 5) chip.assertIsSelected() else chip.assertIsNotSelected()
        }
        compose.onNodeWithTag("block_preset_weekdays").assertIsSelected()

        compose.onNodeWithTag("block_day_5").performClick().assertIsSelected()
        compose.onNodeWithTag("block_preset_weekdays").assertIsNotSelected()
        compose.onNodeWithTag("block_preset_everyday").performScrollTo().performClick().assertIsSelected()
        compose.onNodeWithTag("block_day_6").assertIsSelected()
    }

    @Test fun oldServerHidesDayChips() {
        compose.setContent { Phone { Sheet(RoutineWeekdays.ALL, supported = false) } }
        compose.onNodeWithTag("block_days").assertDoesNotExist()
    }

    private fun block(id: Long, min: Int, weekdays: Set<Int>) = RoutineBlockView(
        id = id, name = "블록$id", minMinutes = min, maxMinutes = min, rangeLabel = "${min}분",
        dropCost = DropCost.MEDIUM, parallelizable = false, includedByDefault = true, order = id.toInt(),
        observationCount = 0, observedMeanLabel = null, learningNote = "기록 없음", weekdays = weekdays,
    )

    @Test fun sumFollowsTheChosenWeekday() {
        val state = RoutineEditorState(
            blocks = listOf(block(1, 10, RoutineWeekdays.ALL), block(2, 20, RoutineWeekdays.WEEKDAYS)),
            weekdaysSupported = true,
        )
        compose.setContent {
            Phone {
                RoutineEditorScreen(
                    state = state, onBack = {}, onToggleChecked = {}, onToggleIncludedByDefault = {},
                    onEditBlock = {}, onNewBlock = {}, onSaveEventBlocks = {}, onDismissMessages = {},
                    today = 4,
                )
            }
        }

        compose.onNodeWithTag("routine_sum_day").assertTextEquals("오늘(금) 기준")
        compose.onNodeWithTag("routine_sum").assertTextEquals("더하면 30분")
        compose.onNodeWithTag("routine_sum_next").assertHeightIsAtLeast(48.dp).performClick()
        compose.onNodeWithTag("routine_sum_day").assertTextEquals("토요일 기준")
        compose.onNodeWithTag("routine_sum").assertTextEquals("더하면 10분")
        // 창 높이에 맞춘 화면이라 두 번째 블록이 아래에 있을 수 있다. 스크롤해서 본다.
        compose.onNodeWithText("평일").performScrollTo().assertIsDisplayed()
    }
}
