package com.swpp.wakeup.alarm

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.swpp.wakeup.MainActivity
import com.swpp.wakeup.sensing.LocationPermissions
import com.swpp.wakeup.sensing.TripTrackingService
import com.swpp.wakeup.ui.theme.JitTheme

/**
 * 알람이 울릴 때 뜨는 전체화면.
 *
 * 잠금화면 위에 뜨고 화면을 켠다. `singleInstance` + 빈 `taskAffinity` 라서
 * 앱의 화면 스택과 섞이지 않는다 — 해제한 뒤 뒤로 가기를 눌렀을 때 알람이
 * 다시 나오면 안 된다.
 *
 * **소리를 켜지 않는다**(Partly AI-generated (Claude), 알파 테스트 12-01). 소리와 상태는 수신기가 켠
 * [AlarmRingSession] 에 있고, 이 화면은 지금 울리는 알람을 그리기만 한다. 잠금 화면 권한이 꺼져 이 화면이 뜨지
 * 않아도 알람은 울리고 알림 버튼으로 끈다. 화면이 떠 있는 동안 다른 알람이 울리면 세션이 넘겨받고 화면도 따라
 * 그린다. 알림 버튼으로 답하면 세션이 비고 화면도 닫힌다.
 *
 * **뒤로 가기를 막는다.** 알람은 눌러서 해제해야 사라진다. 뒤로 가기로
 * 지워지면 사용자는 껐다고 생각하지만 아무 기록도 남지 않는다.
 *
 * 해제하면 [TripTrackingService] 가 시작된다. 아침이 시작되는 지점이 알람
 * 해제이고, 여기서부터 "언제 나갔는지" 를 볼 수 있다([AlarmAnswers]).
 */
class AlarmActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // 매니페스트 속성만으로는 기기에 따라 동작하지 않는다. 코드에서도 켠다.
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        enableEdgeToEdge()

        if (AlarmRingSession.current.value == null && !ringFromScreen()) {
            Log.w(TAG, "울리는 알람이 없다. 화면을 닫는다")
            finish()
            return
        }

        setContent {
            JitTheme {
                val ring by AlarmRingSession.current.collectAsStateWithLifecycle()
                val showing = ring
                if (showing == null) {
                    // 알림 버튼으로 답했거나 로그아웃으로 끝났다.
                    LaunchedEffect(Unit) { finish() }
                } else {
                    AlarmRingingScreen(
                        ring = showing,
                        canTrack = showing.schedule.canTrack && LocationPermissions.granted(this),
                        onDismiss = { dismiss(showing) },
                        onSnooze = { snooze(showing) },
                    )
                }
            }
        }
    }

    // Partly AI-generated (Claude)
    /**
     * 수신기가 서비스를 띄우지 못했고 그 프로세스도 사라진 기기에서, 소리 있는 알림을 눌러 이 화면을 열었다. 수신기가
     * 실제로 울렸고 아직 답하지 않은 알람이면 여기서 다시 울린다([AlarmRingRules.canRingFromScreen]). 화면이 앞에 있으므로
     * 서비스 시작이 허용된다.
     */
    private fun ringFromScreen(): Boolean {
        val store = ScheduledAlarmStore(this)
        val schedule = store.find(intent.getLongExtra(EXTRA_EVENT_ID, -1L)) ?: return false
        val ring = AlarmRing(schedule)
        val answered = if (AlarmRingSession.answered(ring.key)) setOf(ring.key) else emptySet()
        if (!AlarmRingRules.canRingFromScreen(ring, store.handledKeys(), answered, System.currentTimeMillis())) return false
        AlarmRingSession.begin(this, ring) ?: return false
        runCatching { AlarmRingService.start(this, ring) }
            .onFailure { Log.w(TAG, "화면에서 알람 서비스를 띄우지 못했다. 화면이 떠 있는 동안 울린다", it) }
        return true
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        // singleInstance 라서 두 번째 발화 · 알림 누름이 같은 인스턴스로 들어온다. 무엇을 그릴지는 세션이 정한다
        // ([AlarmRingSession.begin] → [AlarmHandover]). 여기서는 소리를 켜지 않는다.
        setIntent(intent)
    }

    private fun dismiss(ring: AlarmRing) {
        val morning = AlarmAnswers.dismiss(this, ring)
        if (morning) {
            // 알람 액티비티는 별도 태스크(taskAffinity="")라서 여기서 화면을
            // 더 쌓지 않는다. 앱 태스크의 MainActivity 를 아침 기록 경로로 연다.
            startActivity(MainActivity.morningIntent(this, ring.eventId))
        }
        finish()
    }

    private fun snooze(ring: AlarmRing) {
        AlarmAnswers.snooze(this, ring)
        finish()
    }

    companion object {
        const val EXTRA_EVENT_ID = "event_id"

        private const val TAG = "AlarmActivity"

        fun intent(context: Context, eventId: Long): Intent =
            Intent(context, AlarmActivity::class.java)
                .putExtra(EXTRA_EVENT_ID, eventId)
                .addFlags(Intent.FLAG_ACTIVITY_NO_USER_ACTION)
    }
}
