// AI-generated (Claude) — 알파 테스트 12-01 피드백(알람 화면의 큰 시각, 늦음 알람, 잠금 화면 권한)
package com.swpp.wakeup.integration

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.swpp.wakeup.alarm.AlarmRing
import com.swpp.wakeup.alarm.AlarmRingingScreen
import com.swpp.wakeup.alarm.LateAlarmPlan
import com.swpp.wakeup.alarm.LateSkipState
import com.swpp.wakeup.domain.model.AlarmSchedule
import com.swpp.wakeup.ui.home.HomeScreen
import com.swpp.wakeup.ui.home.HomeViewModel
import com.swpp.wakeup.ui.theme.JitTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

/**
 * 울리는 알람 화면([AlarmRingingScreen])과 홈의 잠금 화면 알람 안내.
 *
 * 소리와 서비스는 기기 확인으로 본다(docs/iter5/late-alarm.md). 여기서는 화면이 울린 알람을 그대로 그리는지 본다.
 */
@RunWith(AndroidJUnit4::class)
class AlarmRingingScreenTest {

    @get:Rule
    val compose = createComposeRule()

    private val zone = ZoneId.systemDefault()

    private fun at(hour: Int, minute: Int): Long =
        LocalDate.now(zone).atTime(LocalTime.of(hour, minute)).atZone(zone).toInstant().toEpochMilli()

    private val schedule = AlarmSchedule(
        eventId = 7,
        alarmAtMillis = at(7, 30),
        departByMillis = at(8, 35),
        arriveAtMillis = at(8, 55),
        startAtMillis = at(9, 0),
        alarmLabel = "7:30",
        meridiem = "AM",
        eventLine = "오전 9:00 자료구조",
        placeName = "302동 105호",
        arrivalLine = "오전 8:55 도착 예정",
        lastDepartAtMillis = at(8, 40),
    )

    private var dismissed = 0
    private var snoozed = 0
    private var skipped = 0
    private var turnedOff = 0

    private fun show(ring: AlarmRing, skip: LateSkipState = LateSkipState()) {
        compose.setContent {
            JitTheme {
                AlarmRingingScreen(
                    ring = ring,
                    canTrack = true,
                    onDismiss = { dismissed++ },
                    onSnooze = { snoozed++ },
                    skip = skip,
                    onSkip = { skipped++ },
                    onTurnOff = { turnedOff++ },
                )
            }
        }
    }

    @Test
    fun snoozedRingShowsTheTimeItRangNotTheStoredLabel() {
        // Given 7:30 알람을 5분 미뤄 7:36 에 다시 울렸고, 사본의 표시 글은 낡았다
        val snoozed = schedule.snoozedTo(at(7, 36), "7:36", "AM").copy(alarmLabel = "7:30")

        show(AlarmRing(snoozed))

        // Then 크게 보이는 시각은 다시 울린 시각이다
        compose.onNodeWithTag("alarm_clock").assertTextEquals("7:36")
        compose.onNodeWithTag("alarm_meridiem").assertTextEquals("오전")
        compose.onNodeWithTag("alarm_late_line").assertDoesNotExist()
    }

    @Test
    fun wakeRingThatMergedTheLateAlarmSaysItMayBeLate() {
        show(AlarmRing(schedule.copy(alarmAtMillis = at(8, 40)), lateLine = true))

        compose.onNodeWithTag("alarm_clock").assertTextEquals("8:40")
        compose.onNodeWithText("지금 나가도 늦을 수 있어요").assertIsDisplayed()
        compose.onNodeWithText("5분 뒤 다시").performScrollTo().performClick()
        assertEquals(1, snoozed)
    }

    @Test
    fun lateRingShowsTheEventAndDepartOrSkip() {
        show(AlarmRing(LateAlarmPlan.lateCopy(schedule, at(8, 40)), late = true))

        compose.onNodeWithTag("alarm_late_headline").assertTextEquals("지금 나가도 늦어요")
        compose.onNodeWithTag("alarm_late_caption").assertTextEquals("오전 8:40 · 마지막 출발 시각")
        compose.onNodeWithTag("alarm_event_line").assertTextEquals("오전 9:00 자료구조")
        // 늦음 알람에서 도착 예정은 이미 맞지 않는다. 미루기도 없다
        compose.onNodeWithText("오전 8:55 도착 예정").assertDoesNotExist()
        compose.onNodeWithText("5분 뒤 다시").assertDoesNotExist()

        compose.onNodeWithText("출발할게요").performScrollTo().performClick()
        compose.onNodeWithText("안 가요").performScrollTo().performClick()
        assertEquals(1, dismissed)
        assertEquals(1, skipped)
    }

    @Test
    fun lateRingWhileSavingSkipBlocksTheButtons() {
        show(AlarmRing(LateAlarmPlan.lateCopy(schedule, at(8, 40)), late = true), skip = LateSkipState(busy = true))

        compose.onNodeWithTag("alarm_skip").assertIsNotEnabled()
        compose.onNodeWithTag("alarm_dismiss").assertIsNotEnabled()
    }

    @Test
    fun lateRingWhoseSkipFailedOffersTurnOff() {
        show(
            AlarmRing(LateAlarmPlan.lateCopy(schedule, at(8, 40)), late = true),
            skip = LateSkipState(error = "안 가요로 표시하지 못했어요. 인터넷 연결을 확인해 주세요"),
        )

        compose.onNodeWithTag("alarm_skip_error").assertIsDisplayed()
        compose.onNodeWithText("안 가요").assertDoesNotExist()
        compose.onNodeWithTag("alarm_turn_off").performScrollTo().performClick()
        assertEquals(1, turnedOff)
    }

    @Test
    fun homeAsksToTurnOnTheLockScreenAlarmOnlyWhenNotificationsAreOn() {
        var opened = false
        var notifications by mutableStateOf(true)
        compose.setContent {
            JitTheme {
                HomeScreen(
                    state = HomeViewModel.UiState(nickname = "진호", loading = false, hasHome = true, totalCount = 0),
                    onEventClick = {}, onAlarmToggle = { _, _ -> }, onAddEventClick = {}, onSetHomeClick = {},
                    onMorningClick = {}, onRetry = {},
                    notificationsEnabled = notifications,
                    fullScreenAlarmAllowed = false,
                    onEnableFullScreenAlarm = { opened = true },
                )
            }
        }

        compose.onNodeWithText("잠금 화면에 알람이 뜨지 않아요").assertIsDisplayed()
        compose.onNodeWithText("알람 소리는 그대로 울려요", substring = true).assertIsDisplayed()
        compose.onNodeWithTag("home_enable_full_screen").performClick()
        assertTrue(opened)

        // 알림이 꺼져 있으면 알림부터 말한다
        notifications = false
        compose.onNodeWithTag("home_full_screen_banner").assertDoesNotExist()
        compose.onNodeWithTag("home_enable_notifications").assertIsDisplayed()
    }
}
