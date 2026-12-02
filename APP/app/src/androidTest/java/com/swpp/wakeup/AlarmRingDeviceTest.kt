// AI-generated (Claude) — 알파 테스트 12-01 "잠금화면 권한이 꺼져있었는데 알람이 아예 안 울리더라"
package com.swpp.wakeup

import android.app.NotificationManager
import android.media.AudioAttributes
import android.media.AudioManager
import android.os.ParcelFileDescriptor
import android.service.notification.StatusBarNotification
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.swpp.wakeup.alarm.AlarmLogQueue
import com.swpp.wakeup.alarm.AlarmNotifications
import com.swpp.wakeup.alarm.AlarmRingSession
import com.swpp.wakeup.alarm.AlarmRinger
import com.swpp.wakeup.alarm.AlarmScheduler
import com.swpp.wakeup.alarm.LateAlarmPlan
import com.swpp.wakeup.alarm.ScheduledAlarmStore
import com.swpp.wakeup.data.local.TokenStore
import com.swpp.wakeup.data.remote.AlarmLogInput
import com.swpp.wakeup.domain.model.AlarmSchedule
import java.io.FileInputStream
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 잠금 화면 권한(전체 화면 알림)을 끄고 실제 AlarmManager 발화로 알람이 울리는지 본다. 서버가 필요 없다.
 *
 * - 권한은 `appops set [--uid] … USE_FULL_SCREEN_INTENT deny` 로 끈다. 화면도 끈다. 알람 화면 없이 울려야 한다.
 * - "울린다" 는 셋으로 본다. 울리는 알람이 생겼고([AlarmRingSession]), 이 앱이 알람 용도로 재생 중이고
 *   (`AudioManager.activePlaybackConfigurations`), 버튼 있는 알림이 떴다.
 * - 알림 버튼으로 끄면 화면 버튼과 같은 기록(`fired` → `dismissed`, 늦음 알람은 `late_fired` 만)이 남는다.
 *
 * 기록이 공용 서버로 올라가지 않게 로그인 토큰을 지운다(올리기는 401 로 큐에 남는다).
 */
@RunWith(AndroidJUnit4::class)
class AlarmRingDeviceTest {

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val store = ScheduledAlarmStore(context)
    private val notifications = context.getSystemService(NotificationManager::class.java)
    private val eventId = 990_001L

    private fun shell(command: String): String =
        ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(command))
            .use { FileInputStream(it.fd).bufferedReader().readText() }

    private fun <T : Any> waitFor(what: String, timeoutMillis: Long = 60_000, probe: () -> T?): T {
        val deadline = System.currentTimeMillis() + timeoutMillis
        while (System.currentTimeMillis() < deadline) {
            probe()?.let { return it }
            Thread.sleep(250)
        }
        throw AssertionError("기다렸지만 오지 않았다: $what")
    }

    private fun schedule(alarmAt: Long, lastDepart: Long? = null) = AlarmSchedule(
        eventId = eventId,
        alarmAtMillis = alarmAt,
        departByMillis = alarmAt + 30 * 60_000,
        arriveAtMillis = alarmAt + 55 * 60_000,
        startAtMillis = alarmAt + 60 * 60_000,
        alarmLabel = "7:30",
        meridiem = "AM",
        eventLine = "오전 9:00 기기 확인",
        placeName = null,
        arrivalLine = null,
        lastDepartAtMillis = lastDepart,
    )

    private fun ringNotification(): StatusBarNotification? =
        notifications.activeNotifications.firstOrNull { it.id == AlarmNotifications.NOTIFICATION_ALARM }

    private fun playingAlarmSound(): Boolean =
        context.getSystemService(AudioManager::class.java).activePlaybackConfigurations
            .any { it.audioAttributes.usage == AudioAttributes.USAGE_ALARM }

    private fun logKinds(): List<String> =
        AlarmLogQueue(context).pending().filter { it.event == eventId }.map { it.kind }

    private fun clean() {
        AlarmRingSession.stopAll(context)
        AlarmScheduler(context).cancelAll()
        store.wipe()
        AlarmLogQueue(context).wipe()
    }

    @Before
    fun setUp() {
        TokenStore(context).clear()
        shell("pm grant ${context.packageName} android.permission.POST_NOTIFICATIONS")
        // 설치(-g)가 uid 단위로 허용해 두면 패키지 단위 거부보다 그쪽이 먼저다. 둘 다 끈다.
        shell("appops set --uid ${context.packageName} USE_FULL_SCREEN_INTENT deny")
        shell("appops set ${context.packageName} USE_FULL_SCREEN_INTENT deny")
        clean()
    }

    @After
    fun tearDown() {
        clean()
        shell("appops set --uid ${context.packageName} USE_FULL_SCREEN_INTENT default")
        shell("appops set ${context.packageName} USE_FULL_SCREEN_INTENT default")
        shell("input keyevent KEYCODE_WAKEUP")
    }

    @Test
    fun wakeAlarmRingsWithoutTheLockScreenPermissionAndTheNotificationTurnsItOff() {
        // Given 잠금 화면 권한이 꺼져 있고 화면도 꺼졌다
        assertFalse("잠금 화면 권한이 꺼지지 않았다", notifications.canUseFullScreenIntent())
        store.replaceAll(listOf(schedule(alarmAt = System.currentTimeMillis() + 5_000)))
        AlarmScheduler(context).rearm()
        shell("input keyevent KEYCODE_SLEEP")

        // When 알람 시각이 된다
        val ring = waitFor("울리는 알람") { AlarmRingSession.current.value }

        // Then 알람 화면 없이도 알람 용도로 소리가 나고, 버튼 있는 알림이 뜬다
        assertEquals(eventId, ring.eventId)
        assertFalse(ring.late)
        // 세션은 소리를 켜기 직전에 생긴다. 알람음 준비가 끝날 때까지 기다린다
        waitFor("알람 소리", 10_000) { AlarmRinger.isRinging.takeIf { it } }
        waitFor("알람 용도 재생", 10_000) { playingAlarmSound().takeIf { it } }
        val posted = waitFor("알람 알림", 10_000) { ringNotification() }
        assertEquals(listOf("끄기", "5분 뒤 다시"), posted.notification.actions.map { it.title.toString() })

        // When 알림의 "끄기"
        posted.notification.actions[0].actionIntent.send()

        // Then 소리가 멈추고, 화면 버튼과 같은 기록이 남는다
        waitFor("알람 끝", 10_000) { (AlarmRingSession.current.value == null).takeIf { it } }
        assertFalse(AlarmRinger.isRinging)
        waitFor("알림 치움", 10_000) { (ringNotification() == null).takeIf { it } }
        assertEquals(listOf(AlarmLogInput.KIND_FIRED, AlarmLogInput.KIND_DISMISSED), logKinds())
    }

    @Test
    fun snoozeFromTheNotificationRearmsFiveMinutesLater() {
        store.replaceAll(listOf(schedule(alarmAt = System.currentTimeMillis() + 5_000)))
        AlarmScheduler(context).rearm()

        waitFor("울리는 알람") { AlarmRingSession.current.value }
        val posted = waitFor("알람 알림", 10_000) { ringNotification() }
        val before = System.currentTimeMillis()
        posted.notification.actions[1].actionIntent.send()

        waitFor("알람 끝", 10_000) { (AlarmRingSession.current.value == null).takeIf { it } }
        // 소리를 먼저 끄고 다시 거는 것은 그 뒤다
        val again = waitFor("미룬 알람 사본", 10_000) { store.find(eventId)?.takeIf { it.firstAlarmAtMillis != null } }
        assertTrue("5분 뒤로 다시 걸지 않았다", again.alarmAtMillis - before in 4 * 60_000L..6 * 60_000L)
        assertEquals(listOf(AlarmLogInput.KIND_FIRED, AlarmLogInput.KIND_SNOOZED), logKinds())
    }

    @Test
    fun lateAlarmRingsAndUploadsOnlyLateFired() {
        // Given 기상 알람은 이미 울렸고, 마지막 출발 시각에 늦음 알람이 걸렸다
        val now = System.currentTimeMillis()
        val wake = schedule(alarmAt = now - 30 * 60_000, lastDepart = now + 5_000)
        store.replaceLate(listOf(LateAlarmPlan.lateCopy(wake, now + 5_000)))
        AlarmScheduler(context).rearm()
        shell("input keyevent KEYCODE_SLEEP")

        // When 그 시각이 된다(출발 · 도착 기록 없음)
        val ring = waitFor("늦음 알람") { AlarmRingSession.current.value }

        // Then "지금 나가도 늦어요" 가 울리고 `late_fired` 만 남는다
        assertTrue(ring.late)
        waitFor("알람 소리", 10_000) { AlarmRinger.isRinging.takeIf { it } }
        val posted = waitFor("늦음 알림", 10_000) { ringNotification() }
        assertEquals("지금 나가도 늦어요", posted.notification.extras.getString("android.title"))
        assertEquals(listOf("출발할게요", "끄기"), posted.notification.actions.map { it.title.toString() })

        posted.notification.actions[1].actionIntent.send()
        waitFor("알람 끝", 10_000) { (AlarmRingSession.current.value == null).takeIf { it } }
        assertEquals(listOf(AlarmLogInput.KIND_LATE_FIRED), logKinds())
        // 일정마다 한 번이다
        assertTrue(eventId in store.lateSettledIds())
    }
}
