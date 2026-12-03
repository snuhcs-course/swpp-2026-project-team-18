// Partly AI-generated (Claude)
package com.swpp.wakeup.integration

import android.graphics.Bitmap
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpRect
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.domain.model.ConfidenceView
import com.swpp.wakeup.domain.model.PlanRow
import com.swpp.wakeup.ui.alarm.AlarmDecisionScreen
import com.swpp.wakeup.ui.theme.JitTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/**
 * ④ "왜 오전 XX인가요?" 근거 상자(알파 피드백 12-01 "내용이 길어지면 UI 박스 크기가 위치가 조금씩 달라짐 → 고정")와
 * 넓은 화면의 폭. 상자의 크기와 자리를 화면 캡처 없이 좌표로 비교한다.
 */
@RunWith(AndroidJUnit4::class)
class AlarmDetailLayoutTest {

    @get:Rule
    val compose = createComposeRule()

    private val kinds = listOf(PlanRow.Kind.PREP, PlanRow.Kind.TRAVEL, PlanRow.Kind.BUFFER)

    private val shortSources = listOf("측정 · 준비 기록", "고정 예상 · 보정 0회", "고정 · 기본 여유")
    private val longSources = listOf("고정 · 설정한 준비 시간", "고정 예상 · 기록 12회로 보정", "측정 · 늦은 기록으로 조정")

    private fun plan(sources: List<String>, travelLabel: String = "버스 이동") = AlarmPlanView(
        eventId = 1, whenLabel = "내일", dateLabel = "12월 3일 수", eventTitle = "자료구조", eventPlace = "서울대",
        sensitivityTag = null, alarmAt = "7:40", meridiem = "AM", remaining = null, onTimeProbability = null,
        tauUsed = .9, confidence = ConfidenceView(null, "정시 도착 확률 · 아직 계산할 수 없어요"),
        breakdown = listOf(
            PlanRow("준비 시간", 30, "", PlanRow.Kind.PREP, sources[0]),
            PlanRow(travelLabel, 40, "", PlanRow.Kind.TRAVEL, sources[1]),
            PlanRow("안전 버퍼", 10, "", PlanRow.Kind.BUFFER, sources[2]),
        ),
        totalMinutes = 80, arrivalLine = null, status = "ok", statusLabel = "계산 완료",
    )

    @Composable
    private fun Viewport(width: Dp, fontScale: Float, content: @Composable () -> Unit) {
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale)) {
            JitTheme {
                Box(Modifier.requiredSize(width, 640.dp).testTag("viewport")) { content() }
            }
        }
    }

    @Composable
    private fun Screen(value: AlarmPlanView) {
        AlarmDecisionScreen(
            plan = value, onBack = {}, onChangeRisk = {}, onEditBlocks = {}, onDelete = {}, onEdit = {},
        )
    }

    /** 근거 상자들의 자리(근거 영역 기준)와 크기 */
    private fun boxes(): List<DpRect> {
        compose.onNodeWithTag("plan_metrics").performScrollTo()
        val area = compose.onNodeWithTag("plan_metrics").getUnclippedBoundsInRoot()
        return kinds.map { kind ->
            val box = compose.onNodeWithTag("plan_metric_${kind.name}").getUnclippedBoundsInRoot()
            DpRect(box.left - area.left, box.top - area.top, box.right - area.left, box.bottom - area.top)
        }
    }

    private fun assertSame(expected: List<DpRect>, actual: List<DpRect>) {
        expected.zip(actual).forEach { (a, b) ->
            assertEquals("left", a.left.value, b.left.value, .5f)
            assertEquals("top", a.top.value, b.top.value, .5f)
            assertEquals("right", a.right.value, b.right.value, .5f)
            assertEquals("bottom", a.bottom.value, b.bottom.value, .5f)
        }
    }

    private fun checkSameBounds(width: Dp, fontScale: Float) {
        val value = mutableStateOf(plan(shortSources))
        compose.setContent { Viewport(width, fontScale) { Screen(value.value) } }
        val short = boxes()
        compose.runOnIdle { value.value = plan(longSources) }
        val long = boxes()
        assertSame(short, long)
    }

    @Test fun boxesInARowKeepTheirSizeAndPlaceWhenSourcesGrow() {
        checkSameBounds(360.dp, fontScale = 1f)
        capture("why-boxes-row")
        // 한 줄에 놓이면 폭과 높이가 모두 같다
        val row = boxes()
        row.forEach { box ->
            assertEquals(row[0].top.value, box.top.value, .5f)
            assertEquals(row[0].bottom.value, box.bottom.value, .5f)
            assertEquals((row[0].right - row[0].left).value, (box.right - box.left).value, .5f)
        }
    }

    @Test fun stackedBoxesForLargeTextKeepTheirSizeAndPlaceWhenSourcesGrow() {
        checkSameBounds(360.dp, fontScale = 1.5f)
        capture("why-boxes-stacked")
        val stacked = boxes()
        assertTrue("large text stacks the boxes", stacked[1].top >= stacked[0].bottom)
    }

    @Test fun aTwoLineTravelNameKeepsTheAmountsLevel() {
        val value = mutableStateOf(plan(shortSources))
        compose.setContent { Viewport(360.dp, fontScale = 1f) { Screen(value.value) } }
        val before = boxes()
        compose.runOnIdle { value.value = plan(shortSources, travelLabel = "지하철+버스 이동") }
        val after = boxes()
        // 이름이 두 줄이 되면 셋이 함께 커지고, 옆 상자의 가로 자리는 그대로다
        before.zip(after).forEach { (a, b) ->
            assertEquals(a.left.value, b.left.value, .5f)
            assertEquals(a.right.value, b.right.value, .5f)
        }
        after.forEach { assertEquals(after[0].bottom.value, it.bottom.value, .5f) }
        // 분 숫자는 같은 높이에 온다
        val amounts = kinds.zip(listOf("30분", "40분", "10분")).map { (kind, amount) ->
            compose.onNode(
                hasText(amount) and hasAnyAncestor(hasTestTag("plan_metric_${kind.name}")), useUnmergedTree = true,
            ).getUnclippedBoundsInRoot().top.value
        }
        amounts.forEach { assertEquals(amounts[0], it, .5f) }
    }

    private fun capture(name: String) {
        compose.waitForIdle()
        val dir = File(InstrumentationRegistry.getInstrumentation().targetContext.externalCacheDir, "alarm-detail-layout")
            .apply { mkdirs() }
        File(dir, "$name.png").outputStream().use {
            compose.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    @Test fun wideScreensKeepTheDetailCenteredAtAReadableWidth() {
        val width = mutableStateOf(900.dp)
        compose.setContent { Viewport(width.value, fontScale = 1f) { Screen(plan(shortSources)) } }
        val viewport = compose.onNodeWithTag("viewport").getUnclippedBoundsInRoot()
        val content = compose.onNodeWithTag("plan_scroll").getUnclippedBoundsInRoot()
        assertTrue("content is at most 600dp wide", content.right - content.left <= 600.dp)
        assertEquals((content.left - viewport.left).value, (viewport.right - content.right).value, 1f)
        // 폰 폭에서는 제한이 닿지 않는다
        compose.runOnIdle { width.value = 360.dp }
        val phone = compose.onNodeWithTag("plan_scroll").getUnclippedBoundsInRoot()
        assertEquals(360f, (phone.right - phone.left).value, 1f)
    }
}
