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
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.swpp.wakeup.MainActivity
import com.swpp.wakeup.data.local.OfflineCache
import com.swpp.wakeup.data.local.TokenStore
import com.swpp.wakeup.data.repository.EventRepository
import com.swpp.wakeup.sensing.LocationPermissions
import com.swpp.wakeup.sensing.TripTrackingService
import com.swpp.wakeup.ui.theme.JitTheme
import kotlinx.coroutines.launch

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
 *
 * 늦음 알람("지금 나가도 늦어요")은 "출발할게요" 와 "안 가요" 를 받는다. "안 가요" 는 서버에 저장해야 해서 그동안
 * 소리만 멈추고, 저장하지 못하면 그 이유와 [끄기] 를 보인다.
 */
class AlarmActivity : ComponentActivity() {

    /** 늦음 알람의 "안 가요" 저장 상태 */
    private var skip by mutableStateOf(LateSkipState())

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
                        skip = skip,
                        onSkip = { skip(showing) },
                        onTurnOff = { turnOff(showing) },
                    )
                }
            }
        }
    }

    // Partly AI-generated (Claude)
    /**
     * 수신기가 서비스를 띄우지 못했고 그 프로세스도 사라진 기기에서, 소리 있는 알림을 눌러 이 화면을 열었다. 수신기가
     * 실제로 울렸고 아직 답하지 않은 기상 알람이면 여기서 다시 울린다([AlarmRingRules.canRingFromScreen]). 화면이 앞에
     * 있으므로 서비스 시작이 허용된다. 늦음 알람은 다시 울리지 않는다(일정마다 한 번).
     */
    private fun ringFromScreen(): Boolean {
        if (intent.getBooleanExtra(EXTRA_LATE, false)) return false
        val store = ScheduledAlarmStore(this)
        val schedule = store.find(intent.getLongExtra(EXTRA_EVENT_ID, -1L)) ?: return false
        val settled = runCatching { schedule.eventId in store.lateSettledIds() }.getOrDefault(false)
        val ring = AlarmRing(schedule, lateLine = LateAlarmPlan.wakeCarriesLateLine(schedule, settled))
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
        skip = LateSkipState()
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

    private fun turnOff(ring: AlarmRing) {
        AlarmAnswers.turnOff(this, ring)
        finish()
    }

    // Partly AI-generated (Claude)
    /** 늦음 알람의 "안 가요". 홈의 "안 가요" 와 같은 요청이다(skip-event-api.md §6). 저장하는 동안 소리만 멈춘다 */
    private fun skip(ring: AlarmRing) {
        if (skip.busy) return
        AlarmRingSession.quiet(this, ring)
        skip = LateSkipState(busy = true)
        val app = applicationContext
        lifecycleScope.launch {
            val repository = EventRepository(cache = OfflineCache(app, TokenStore(app).email))
            when (val saved = repository.setSkipped(ring.eventId, true)) {
                is EventRepository.Result.Success -> {
                    AlarmAnswers.skipped(app, ring)
                    finish()
                }
                is EventRepository.Result.Failure -> {
                    Log.w(TAG, "안 감 표시 실패: ${saved.message}")
                    skip = LateSkipState(error = "안 가요로 표시하지 못했어요. ${saved.message}")
                }
            }
        }
    }

    companion object {
        const val EXTRA_EVENT_ID = "event_id"

        /** 늦음 알람 화면인가. 화면이 스스로 다시 울릴지 정할 때 본다 */
        private const val EXTRA_LATE = "late"

        private const val TAG = "AlarmActivity"

        fun intent(context: Context, eventId: Long, late: Boolean = false): Intent =
            Intent(context, AlarmActivity::class.java)
                .putExtra(EXTRA_EVENT_ID, eventId)
                .putExtra(EXTRA_LATE, late)
                .addFlags(Intent.FLAG_ACTIVITY_NO_USER_ACTION)
    }
}

/**
 * 늦음 알람의 "안 가요" 저장 상태. 저장 중이면 버튼을 막고, 실패하면 [error] 와 [끄기] 를 보인다.
 */
internal data class LateSkipState(val busy: Boolean = false, val error: String? = null)
