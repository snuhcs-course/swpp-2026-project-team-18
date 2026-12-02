// Partly AI-generated (Claude)
package com.swpp.wakeup.integration

import android.graphics.Bitmap
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.swpp.wakeup.domain.model.RouteChoice
import com.swpp.wakeup.domain.model.RouteOption
import com.swpp.wakeup.ui.events.RouteChoiceScreen
import com.swpp.wakeup.ui.home.HomeViewModel
import com.swpp.wakeup.ui.theme.JitTheme
import java.io.File
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 경로 선택(⑬) 대중교통 탭의 카드 일곱 장과 배지 세 개(todo §2 "대중교통 후보 7개 화면 확인",
 * transit-candidates.md §7). 서버를 부르지 않고 화면만 그린다.
 *
 * 화면 사진을 앱 전용 폴더에 남긴다(`files/route-choice-*.png`). 배지가 한 줄에 들어가는지는
 * 사람이 그 사진으로 본다 — 줄바꿈 대신 잘림(maxLines 1)이라 노드 검사로는 알 수 없다.
 */
@RunWith(AndroidJUnit4::class)
class RouteChoiceLayoutTest {

    @get:Rule
    val compose = createComposeRule()

    private fun transit(index: Int, badges: List<String>) = RouteOption(
        key = "transit:case$index",
        mode = if (index % 2 == 0) "지하철+도보" else "버스+지하철+도보",
        minutes = 28 + index * 3,
        minutesLabel = "${28 + index * 3}분",
        detailLine = "2호선 → 55${index}0 · ${5 + index}.2km · 환승 ${index % 3}회 · 1,${500 + index * 50}원",
        badge = badges.firstOrNull(),
        badges = badges,
    )

    private val options = listOf(
        transit(1, listOf("최단 시간", "최소 환승", "최소 도보")),
        transit(2, listOf("지하철만", "최소 비용")),
        transit(3, listOf("버스만")),
        transit(4, listOf("최소 도보")),
        transit(5, listOf("혼합")),
        transit(6, emptyList()),
        transit(7, emptyList()),
    )

    @Test
    fun `대중교통 카드 일곱 장이 모두 그려진다`() {
        compose.setContent {
            JitTheme {
                RouteChoiceScreen(
                    state = HomeViewModel.RouteState(
                        loading = false,
                        choice = RouteChoice(
                            originLabel = "집",
                            destination = "서울대 302동",
                            options = options,
                            selectedKey = options.first().key,
                        ),
                    ),
                    onSelect = {},
                    onConfirm = {},
                    onRetry = {},
                    onBack = {},
                )
            }
        }

        compose.onNodeWithTag("route_${options.first().key}").performScrollTo().assertIsDisplayed()
        save("route-choice-top")
        options.forEach { option ->
            compose.onNodeWithTag("route_${option.key}").performScrollTo().assertIsDisplayed()
        }
        save("route-choice-bottom")
    }

    // Partly AI-generated (Claude) — 알파 피드백 "대중교통 항목 최대한 많이", 서버 0.23.0 `extra`
    @Composable
    private fun WithExtras(selectedKey: String, onSelect: (String) -> Unit = {}) {
        val extras = listOf(
            transit(8, emptyList()).copy(key = "transit:extra8", extra = true),
            transit(9, emptyList()).copy(key = "transit:extra9", extra = true),
        )
        JitTheme {
            RouteChoiceScreen(
                state = HomeViewModel.RouteState(
                    loading = false,
                    choice = RouteChoice("집", "서울대 302동", options + extras, selectedKey),
                ),
                onSelect = onSelect, onConfirm = {}, onRetry = {}, onBack = {},
            )
        }
    }

    @Test
    fun `extra 카드는 더 보기 아래에 접혀 있다가 그 자리에서 펼친다`() {
        compose.setContent { WithExtras(selectedKey = options.first().key) }

        compose.onNodeWithTag("route_transit:extra8").assertDoesNotExist()
        compose.onNodeWithTag("route_more").performScrollTo().assertIsDisplayed()
            .assertHeightIsAtLeast(48.dp).assertTextContains("더 보기 (2개)")
        compose.onNodeWithTag("route_more").performClick()
        compose.onNodeWithTag("route_transit:extra9").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("route_more_note").assertIsDisplayed()
        save("route-choice-extras")
    }

    @Test
    fun `고른 카드가 extra 면 펼친 채로 열린다`() {
        compose.setContent { WithExtras(selectedKey = "transit:extra9") }

        compose.onNodeWithTag("route_transit:extra9").performScrollTo().assertIsDisplayed()
        // "선택" 표시는 extra9 카드 안에 있어야 한다. 카드 위쪽에 있어 카드만 스크롤하면 화면 밖일 수 있으니
        // 표시 자체로 스크롤한다(12-02 에뮬레이터에서 카드 끝만 보이게 스크롤돼 실패했다).
        // 카드는 누를 수 있어 자식을 합친다. 표시는 합치기 전 트리에서 찾는다.
        compose.onNode(
            hasTestTag("route_selected") and hasAnyAncestor(hasTestTag("route_transit:extra9")),
            useUnmergedTree = true,
        ).performScrollTo().assertIsDisplayed()
    }

    private fun save(name: String) {
        val bitmap = compose.onRoot().captureToImage().asAndroidBitmap()
        val dir = InstrumentationRegistry.getInstrumentation().targetContext.filesDir
        val file = File(dir, "$name.png")
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        assertTrue(file.length() > 0)
    }
}
