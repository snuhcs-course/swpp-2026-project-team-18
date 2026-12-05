package com.swpp.wakeup.integration

import android.graphics.Bitmap
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.Gson
import com.swpp.wakeup.data.remote.EventDto
import com.swpp.wakeup.data.repository.EventRepository
import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.domain.model.EventSection
import com.swpp.wakeup.domain.model.MorningBlock
import com.swpp.wakeup.domain.model.MorningSession
import com.swpp.wakeup.domain.model.UpcomingEvent
import com.swpp.wakeup.testing.FakeEventsApi
import com.swpp.wakeup.testing.FakeProfileApi
import com.swpp.wakeup.ui.alarm.AlarmDecisionScreen
import com.swpp.wakeup.ui.events.AlarmConfirmContent
import com.swpp.wakeup.ui.events.AlarmConfirmView
import com.swpp.wakeup.ui.home.HomeScreen
import com.swpp.wakeup.ui.home.HomeViewModel
import com.swpp.wakeup.ui.morning.MorningProgressScreen
import com.swpp.wakeup.ui.theme.JitTheme
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

/**
 * P10/P12/P19/P21: primary actions and genuine server evidence survive long content.
 * 홈은 바닥 버튼 줄 대신 오른쪽 아래 + 하나만 떠 있다(12-05). 알람 확인은 ④ 알람 상세 · 확인 시트에서 한다.
 * ④ 알람 상세에는 바닥에 붙은 버튼 줄이 없다(알파 피드백 12-01). 시각 바꾸기 · 확인은 알람 카드 안에, 일정 수정은
 * 스크롤 끝의 타일 넷에 있다.
 */
class Iter5PinnedActionsTest {
    @get:Rule val compose = createComposeRule()
    private val now = System.currentTimeMillis()
    private val start = ZonedDateTime.now().plusDays(1).withHour(9).withMinute(0).withSecond(0).withNano(0)

    private fun event() = UpcomingEvent(
        id = 1, startTime = "09:00", dayLabel = "월", title = "읽기 모임", placeAndRoute = "도서관 · 버스",
        alarmAt = "7:40", onTimeProbability = null, tag = null, planStatus = "ok", planStatusLabel = null,
        startAtEpochSecond = now / 1000 + 10_800,
        startDate = Instant.ofEpochMilli(now + 10_800_000).atZone(ZoneId.systemDefault()).toLocalDate(),
        alarmOn = true, alarmAtEpochSecond = now / 1000 + 3_600, alarmConfirmed = false,
    )

    private fun homeState(next: UpcomingEvent = event()) = HomeViewModel.UiState(
        nickname = "검토 사용자", loading = false, hasHome = true, totalCount = 12, nextAlarm = next,
        sections = (1..6).map { index ->
            EventSection("검토 일정 $index", "12월 $index", listOf(next.copy(id = 100L + index, title = "일정 $index")))
        },
    )

    private fun plan(prepSource: String = "observed"): AlarmPlanView {
        val dto = Gson().fromJson("""{
            "id":1,"title":"읽기 모임","start_at":"${start.toOffsetDateTime()}","alarm_on":true,
            "place":{"name":"도서관","lat":37.45,"lng":126.95},
            "alarm_plan":{"status":"ok","alarm_at":"${start.minusHours(2).toOffsetDateTime()}",
                "prep_minutes":30,"travel_minutes":40,"buffer_minutes":10,"total_minutes":80,
                "prep_source":"$prepSource","travel_time_source":"kakao_transit+observed_route",
                "travel_sample_count":12,"buffer_source":"fixed","travel_mode":"버스",
                "alarm_confirmed":false,"on_time_probability":null}}
        """, EventDto::class.java)
        return EventRepository(FakeEventsApi(), FakeProfileApi()).planFrom(dto)!!
    }

    @Composable
    private fun CompactViewport(content: @Composable () -> Unit) {
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, 1.5f)) {
            JitTheme {
                Box(Modifier.requiredSize(360.dp, 500.dp).testTag("pinned_viewport")) { content() }
            }
        }
    }

    @Composable
    private fun Home(
        state: HomeViewModel.UiState,
        onRoutine: (() -> Unit)? = {},
        onAdd: () -> Unit = {},
    ) {
        HomeScreen(
            state = state, onEventClick = {}, onAlarmToggle = { _, _ -> }, onAddEventClick = onAdd,
            onSetHomeClick = {}, onMorningClick = {}, onRetry = {},
            onRoutineClick = onRoutine, nowMillis = now,
        )
    }

    @Composable
    private fun Alarm(
        value: AlarmPlanView?, supported: Boolean = true, editBusy: Boolean = false, confirmBusy: Boolean = false,
        onConfirm: () -> Unit = {}, onChange: () -> Unit = {}, onEdit: () -> Unit = {},
    ) {
        AlarmDecisionScreen(
            plan = value, onBack = {}, onChangeRisk = onChange, onEditBlocks = {}, onDelete = {},
            onEdit = onEdit, editBusy = editBusy, confirmBusy = confirmBusy,
            serverSupportsConfirm = supported, onConfirmAlarm = onConfirm, nowMillis = now,
        )
    }

    // Partly AI-generated (Claude) — 12-05 사용자: 아래 버튼 셋 대신 오른쪽 아래 + 하나, 알람 확인은 홈에서 뺀다
    @Test fun homeFabStaysVisibleAndExpandsToRoutineAndAdd() {
        val calls = mutableListOf<String>()
        compose.setContent { CompactViewport {
            Home(homeState(), onRoutine = { calls += "routine" }, onAdd = { calls += "add" })
        } }

        // 예전 바닥 버튼 줄과 홈의 알람 확인은 없다
        listOf("home_actions", "home_confirm_alarm").forEach { compose.onNodeWithTag(it).assertDoesNotExist() }
        assertPinned("home_fab")
        listOf("home_routine", "home_add_event", "home_fab_scrim").forEach { compose.onNodeWithTag(it).assertDoesNotExist() }

        compose.onNodeWithTag("home_fab").performClick()
        listOf("home_routine", "home_add_event").forEach(::assertPinned)
        compose.onNodeWithText("아침 루틴").assertIsDisplayed()
        compose.onNodeWithText("일정 추가").assertIsDisplayed()
        // 아침 루틴은 일정 추가 위에 있고, 둘 다 + 버튼 위에 있다
        val routine = compose.onNodeWithTag("home_routine").getUnclippedBoundsInRoot()
        val add = compose.onNodeWithTag("home_add_event").getUnclippedBoundsInRoot()
        val fab = compose.onNodeWithTag("home_fab").getUnclippedBoundsInRoot()
        assertTrue(routine.bottom <= add.top && add.bottom <= fab.top)
        capture("home-fab-expanded")

        compose.onNodeWithTag("home_routine").performClick()
        compose.onNodeWithTag("home_routine").assertDoesNotExist()
        compose.onNodeWithTag("home_fab").performClick()
        compose.onNodeWithTag("home_add_event").performClick()
        compose.onNodeWithTag("home_add_event").assertDoesNotExist()
        assertEquals(listOf("routine", "add"), calls)

        // 바깥(어두운 덮개)을 누르면 아무것도 열지 않고 접힌다
        compose.onNodeWithTag("home_fab").performClick()
        compose.onNodeWithTag("home_fab_scrim").performClick()
        compose.onNodeWithTag("home_add_event").assertDoesNotExist()
        assertEquals(listOf("routine", "add"), calls)

        // 목록을 끝까지 내려도 + 는 화면 안에 있다
        compose.onNodeWithTag("home_list").performScrollToIndex(8)
        assertPinned("home_fab")
        capture("home-fab")
    }

    @Test fun homeFabOpensAddEventDirectlyWithoutRoutine() {
        var added = 0
        compose.setContent { CompactViewport { Home(homeState(), onRoutine = null, onAdd = { added++ }) } }
        compose.onNodeWithTag("home_fab").performClick()
        assertEquals(1, added)
        compose.onNodeWithTag("home_routine").assertDoesNotExist()
        compose.onNodeWithTag("home_fab_scrim").assertDoesNotExist()
    }

    @Test fun homeStillShowsTheNextAlarmWithoutTheConfirmButton() {
        compose.setContent { CompactViewport { Home(homeState()) } }
        compose.onNodeWithTag("next_alarm").assertExists()
        compose.onNodeWithTag("home_confirm_alarm").assertDoesNotExist()
    }

    // Partly AI-generated (Claude) — 알파 피드백 12-01 "아래 2개 버튼 빼고 일정 수정 포함 4개 버튼으로"
    @Test fun alarmCardOwnsChangeAndConfirmAndTheFourTilesIncludeEdit() {
        val calls = mutableListOf<String>()
        val busy = mutableStateOf(false)
        val value = plan()
        compose.setContent { CompactViewport {
            Alarm(value, editBusy = busy.value, onConfirm = { calls += "confirm" },
                onChange = { calls += "change" }, onEdit = { calls += "edit" })
        } }

        compose.onNodeWithTag("plan_actions").assertDoesNotExist()
        listOf("plan_confirm_alarm", "risk_entry").forEach { tag ->
            compose.onNode(hasTestTag(tag) and hasAnyAncestor(hasTestTag("plan_alarm_card"))).assertExists()
            compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed().assertIsEnabled()
            assertTouchHeight(tag)
            compose.onNodeWithTag(tag).performClick()
        }

        // 360dp · 글자 1.5배에서도 넷이 한 줄에 같은 폭 · 같은 높이로 들어가고 이름이 잘리지 않는다
        val tiles = listOf("event_edit", "plan_blocks", "event_skip", "event_delete")
        compose.onNodeWithTag("plan_tiles").performScrollTo().assertIsDisplayed()
        val viewport = compose.onNodeWithTag("pinned_viewport").getUnclippedBoundsInRoot()
        val bounds = tiles.map { compose.onNodeWithTag(it).assertIsDisplayed().getUnclippedBoundsInRoot() }
        bounds.forEach { tile ->
            assertEquals(bounds[0].top.value, tile.top.value, .5f)
            assertEquals(bounds[0].bottom.value, tile.bottom.value, .5f)
            assertEquals((bounds[0].right - bounds[0].left).value, (tile.right - tile.left).value, .5f)
            assertTrue("tiles keep a 48dp touch height", tile.bottom - tile.top >= 48.dp)
            assertTrue("tiles stay inside the screen", tile.left >= viewport.left && tile.right <= viewport.right)
        }
        listOf("일정 수정", "준비 항목", "안 가요", "일정 삭제").forEach(::assertLabelFits)
        compose.onNodeWithTag("event_edit").assertIsEnabled().performClick()
        assertEquals(listOf("confirm", "change", "edit"), calls)
        capture("alarm-card-actions-and-tiles")

        compose.runOnIdle { busy.value = true }
        compose.onNodeWithTag("event_edit").assertIsNotEnabled().assertTextContains("불러오는 중…")
        assertLabelFits("불러오는 중…")
    }

    @Test fun alarmConfirmationNeedsAComputedFutureEnabledUnconfirmedPlan() {
        val original = plan()
        val value = mutableStateOf<AlarmPlanView?>(original)
        val supported = mutableStateOf(true)
        compose.setContent { CompactViewport { Alarm(value.value, supported = supported.value) } }
        compose.onNodeWithTag("plan_confirm_alarm").performScrollTo().assertIsDisplayed()

        listOf(
            original.copy(alarmConfirmed = null), original.copy(alarmConfirmed = true),
            original.copy(alarmOn = false), original.copy(skipped = true),
            original.copy(alarmPassed = true), original.copy(alarmAtMillis = null),
            original.copy(alarmAtMillis = now - 1, alarmPassed = false),
            original.copy(status = "route_failed", alarmAt = null), null,
        ).forEach { next ->
            compose.runOnIdle { value.value = next }
            compose.onNodeWithTag("plan_confirm_alarm").assertDoesNotExist()
        }
        compose.runOnIdle { value.value = original; supported.value = false }
        compose.onNodeWithTag("plan_confirm_alarm").assertDoesNotExist()
    }

    @Test fun metricBoxesKeepActualAmountsAndMeasuredOrFixedSources() {
        val value = mutableStateOf(plan())
        compose.setContent { CompactViewport { Alarm(value.value) } }

        compose.onNodeWithTag("plan_metric_PREP").performScrollTo().assertIsDisplayed()
            .assertTextContains("30분").assertTextContains("측정 · 준비 기록")
        compose.onNodeWithTag("plan_metric_TRAVEL").assertTextContains("40분")
            .assertTextContains("고정 예상 · 기록 12회로 보정")
        compose.onNodeWithTag("plan_metric_BUFFER").assertTextContains("10분")
            .assertTextContains("고정 · 기본 여유")
        compose.onNodeWithTag("plan_probability").assertDoesNotExist()
        compose.onNodeWithTag("plan_probability_reason").assertExists()
        capture("alarm-source-boxes")

        compose.runOnIdle { value.value = plan(prepSource = "not_from_home") }
        compose.onNodeWithTag("plan_metric_PREP").assertDoesNotExist()
        compose.onNodeWithTag("plan_metric_TRAVEL").assertExists()
    }

    @Test fun confirmationSheetKeepsItsActionOutsideLongScrollableEvidence() {
        var confirmed = 0
        val view = AlarmConfirmView(
            eventId = 1, dayWord = "내일", alarmClock = "오전 7:43",
            subline = "읽기 모임 · 검토용 도서관 · 긴 일정 이름과 장소도 내용 영역에서 확인해요",
            cardTitle = "내일 아침", probability = null, tau = .9,
            segments = listOf(
                AlarmConfirmView.Segment(AlarmConfirmView.Kind.PREP, 30),
                AlarmConfirmView.Segment(AlarmConfirmView.Kind.TRAVEL, 40),
                AlarmConfirmView.Segment(AlarmConfirmView.Kind.BUFFER, 10),
            ),
            points = listOf(
                AlarmConfirmView.Point("7:43", "기상", 0f), AlarmConfirmView.Point("8:13", "출발", .375f),
                AlarmConfirmView.Point("8:53", "도착", .875f), AlarmConfirmView.Point("9:03", "시작", 1f),
            ),
            footer = List(6) { "선택한 출발지와 이동 경로를 기준으로 준비·이동·여유 시간을 확인해요" }.joinToString("\n"),
        )
        compose.setContent { CompactViewport {
            AlarmConfirmContent(view, onChangeTime = {}, onDetails = {}, onConfirm = { confirmed++ })
        } }

        assertPinned("alarm_confirm_ok")
        compose.onNodeWithTag("alarm_confirm_ok").performClick()
        assertEquals(1, confirmed)
        compose.onNodeWithTag("alarm_confirm_details").performScrollTo().assertIsDisplayed()
        assertPinned("alarm_confirm_ok")
        capture("confirmation-fixed-action")
    }

    @Test fun morningUndoFinishSkipAndMarkKeep48DpActionsWithLargeText() {
        val calls = mutableListOf<String>()
        val session = MorningSession(
            eventId = 1, startedAtMillis = now - 1_200_000, departByMillis = now + 900_000,
            plannedPrepMinutes = 20, blocks = listOf(
                MorningBlock(1, "세수", 5.0, doneAtMillis = now - 900_000),
                MorningBlock(2, "아침 식사", 10.0), MorningBlock(3, "외출 준비", 5.0),
            ),
        )
        compose.setContent { CompactViewport {
            MorningProgressScreen(
                session = session, onBack = {}, onMarkDone = { calls += "done:$it" },
                onUndo = { calls += "undo" }, onFinish = { calls += "finish" },
                onSkipToday = { calls += "skip" },
            )
        } }

        listOf("morning_undo", "morning_finish", "morning_skip", "morning_action").forEach { tag ->
            compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed().assertIsEnabled()
            val bounds = compose.onNodeWithTag(tag).getUnclippedBoundsInRoot()
            assertTrue("$tag needs a 48dp touch height", (bounds.bottom - bounds.top) >= 48.dp)
            compose.onNodeWithTag(tag).performClick()
        }
        assertEquals(listOf("undo", "finish", "skip", "done:2"), calls)
        capture("morning-large-text-actions")
    }

    @Test fun predepartureItineraryLivesInsideAlarmDetail() {
        val requests = mutableListOf<Long>()
        val data = plan()
        compose.setContent { CompactViewport {
            AlarmDecisionScreen(
                plan = data, nowMillis = now, onBack = {}, onChangeRisk = {}, onEditBlocks = {},
                onDelete = {}, onEdit = {}, onNeedSegments = { id, _ -> requests += id },
            )
        } }
        compose.onNodeWithTag("trip_route").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("가는 길").assertExists()
        assertEquals(listOf(data.eventId), requests)
        compose.onNodeWithTag("event_edit").performScrollTo().assertIsDisplayed()
        assertTouchHeight("event_edit")
    }

    private fun assertPinned(tag: String) {
        compose.onNodeWithTag(tag).assertIsDisplayed()
        val action = compose.onNodeWithTag(tag).getUnclippedBoundsInRoot()
        val viewport = compose.onNodeWithTag("pinned_viewport").getUnclippedBoundsInRoot()
        assertTrue("$tag must be wholly inside the viewport", action.top >= viewport.top && action.bottom <= viewport.bottom)
        assertTrue("$tag must retain its touch height", (action.bottom - action.top) >= 48.dp)
    }

    private fun assertTouchHeight(tag: String) {
        val bounds = compose.onNodeWithTag(tag).getUnclippedBoundsInRoot()
        assertTrue("$tag must retain its touch height", (bounds.bottom - bounds.top) >= 48.dp)
    }

    /**
     * 글자가 잘리거나 말줄임 없이 두 줄 안에 들고, 12sp 보다 작지 않다. 가운데 정렬 글은 문단 폭이 글자 폭보다 넓어
     * `hasVisualOverflow` 가 참으로 나올 수 있어서, 줄마다 실제 글자 폭과 말줄임을 본다.
     */
    private fun assertLabelFits(text: String) {
        val node = compose.onNodeWithText(text, useUnmergedTree = true).fetchSemanticsNode()
        val layouts = mutableListOf<TextLayoutResult>()
        node.config[SemanticsActions.GetTextLayoutResult].action?.invoke(layouts)
        val layout = layouts.single()
        assertTrue("$text wraps to at most two lines", layout.lineCount <= 2)
        assertFalse("$text must not lose lines", layout.didOverflowHeight)
        (0 until layout.lineCount).forEach { line ->
            assertFalse("$text must not be ellipsized", layout.isLineEllipsized(line))
            val width = layout.getLineRight(line) - layout.getLineLeft(line)
            assertTrue("$text line $line must fit its width", width <= layout.size.width + 1f)
        }
        // 두 줄이면 띄어쓰기에서 접는다("일정 수 / 정" 이 아니라 "일정 / 수정")
        if (layout.lineCount == 2) assertEquals("$text breaks between words", ' ', text[layout.getLineStart(1) - 1])
        assertTrue("$text keeps 12sp or larger", layout.layoutInput.style.fontSize.value >= 12f)
    }

    private fun capture(name: String) {
        compose.waitForIdle()
        val dir = File(InstrumentationRegistry.getInstrumentation().targetContext.externalCacheDir, "iter5-pinned-actions").apply { mkdirs() }
        val output = File(dir, "$name.png")
        output.outputStream().use {
            compose.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
        assertTrue(output.length() > 0)
    }
}
