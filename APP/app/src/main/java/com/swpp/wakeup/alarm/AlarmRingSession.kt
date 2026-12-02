// AI-generated (Claude)
package com.swpp.wakeup.alarm

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * 울리는 알람의 상태와 소리. 프로세스에 하나다.
 *
 * ## 왜 화면이 아니라 여기인가 (알파 테스트 12-01)
 *
 * 예전에는 소리를 [AlarmActivity] 가 켰다. 잠금 화면 권한(Android 14+ 전체 화면 알림 `USE_FULL_SCREEN_INTENT`)이
 * 꺼져 있으면 시스템은 알림만 띄우고 화면을 열지 않는다. 소리를 켤 곳이 없어 알람이 아예 울리지 않았다
 * ("잠금화면 권한이 꺼져있었는데 알람이 아예 안 울리더라").
 *
 * 이제 수신기([AlarmReceiver])가 여기서 소리를 켜고, 포그라운드 서비스([AlarmRingService])가 프로세스를 붙잡고
 * 알림을 띄운다. 화면은 떠 있으면 이 상태를 그리기만 한다 — 두 번째 소리를 켜지 않는다. 알림 버튼과 화면 버튼은
 * 같은 일을 한다([AlarmAnswers]).
 *
 * ## 자동 멈춤
 *
 * [AUTO_SILENCE_MINUTES] 동안 답이 없으면 소리를 멈추고 응답 없음(`silenced`)을 적는다. 화면과 알림은 남아 해제 ·
 * 미루기를 받는다. 사람이 없는 방에서 계속 울리지 않게 하는 예전 규칙 그대로다.
 *
 * 모든 호출은 메인 스레드에서 온다(수신기 · 서비스 · 화면 · 알림 버튼). 그래서 잠그지 않는다.
 */
object AlarmRingSession {

    /** 이 시간이 지나면 소리를 멈춘다. 화면과 알림은 남는다 */
    const val AUTO_SILENCE_MINUTES = 5L

    private const val TAG = "AlarmRingSession"

    /** 기억해 두는 키 수. 하루에 울리는 알람은 몇 개뿐이다 */
    private const val MAX_KEYS = 50

    private val _current = MutableStateFlow<AlarmRing?>(null)

    /** 지금 울리는(또는 소리만 멈춘) 알람. 답하면 null 이다 */
    val current: StateFlow<AlarmRing?> = _current.asStateFlow()

    private val silencedKeys = LinkedHashSet<String>()
    private val answeredKeys = LinkedHashSet<String>()
    private val handler by lazy { Handler(Looper.getMainLooper()) }
    private var appContext: Context? = null
    private var wakeLock: PowerManager.WakeLock? = null

    /** 지금 떠 있는 서비스. 소리를 자동으로 멈추면 포그라운드에서 내린다 */
    internal var host: AlarmRingService? = null

    private val silenceRunnable = Runnable { silence() }

    /**
     * 알람을 울린다. 같은 알람이 이미 울리고 있거나 이미 답한 알람이면 아무것도 하지 않는다. 다른 알람이 울리고
     * 있었으면 넘겨받고 앞 알람을 응답 없음으로 적는다([AlarmRingRules.onIncoming]).
     *
     * @return 이제 울리는 알람. 울릴 것이 없으면 null
     */
    fun begin(context: Context, incoming: AlarmRing): AlarmRing? {
        val app = context.applicationContext
        appContext = app
        val rung = runCatching { ScheduledAlarmStore(app).handledKeys() }.getOrDefault(emptySet())
        when (val outcome = AlarmRingRules.onIncoming(_current.value, incoming, silencedKeys, rung, answeredKeys)) {
            AlarmRingRules.Outcome.Ignore -> Unit
            is AlarmRingRules.Outcome.Replace -> {
                _current.value?.let {
                    Log.i(TAG, "다른 알람이 울려 넘긴다: ${it.key} → ${outcome.next.key}")
                }
                outcome.unanswered?.let { recordSilenced(app, it) }
                _current.value = outcome.next
                ring(app)
            }
            is AlarmRingRules.Outcome.Upgrade -> {
                Log.i(TAG, "답을 못 받은 기상 알람에 늦음을 단다: ${outcome.next.key}")
                // 늦음 알람은 이 울림에 합쳐졌다. 서비스 시작이 뒤늦게 같은 늦음 알람을 들고 와도 다시 합치지 않는다.
                answeredKeys += incoming.key
                trim(answeredKeys)
                _current.value = outcome.next
                ring(app)
            }
        }
        return _current.value
    }

    /** 소리를 켜고 자동 멈춤까지의 시간을 새로 센다. 앞 알람의 타이머를 먼저 지운다 */
    private fun ring(app: Context) {
        AlarmRinger.start(app)
        holdWakeLock(app)
        handler.removeCallbacks(silenceRunnable)
        handler.postDelayed(silenceRunnable, AUTO_SILENCE_MINUTES * 60_000L)
    }

    private fun silence() {
        val app = appContext ?: return
        val ring = _current.value ?: return
        Log.i(TAG, "${AUTO_SILENCE_MINUTES}분간 응답이 없어 소리를 멈춘다: ${ring.key}")
        AlarmRinger.stop(app)
        releaseWakeLock()
        // 아무도 끄지 않았다는 사실도 기상 반응이다(A3).
        recordSilenced(app, ring)
        val quiet = ring.copy(silenced = true)
        _current.value = quiet
        host?.onSilenced(quiet)
    }

    /**
     * 답했다(해제 · 미루기). 소리 · 타이머 · 알림 · 서비스를 끝낸다.
     *
     * @return 처음 답한 것이면 true. 같은 알람에 두 번 답하면(알림 버튼과 화면을 거의 함께 누름) false 이고,
     *   그때 부른 쪽은 기록 · 추적을 다시 하지 않는다
     */
    fun finish(context: Context, ring: AlarmRing): Boolean {
        val app = context.applicationContext
        if (!answeredKeys.add(ring.key)) return false
        trim(answeredKeys)

        val showing = _current.value
        if (showing?.key == ring.key) {
            handler.removeCallbacks(silenceRunnable)
            AlarmRinger.stop(app)
            releaseWakeLock()
            _current.value = null
            // stopService 를 쓰지 않는다. 서비스가 아직 포그라운드로 올라가기 전이면 시스템이 앱을 죽인다([AlarmRingService.onFinished]).
            host?.onFinished()
        }
        // 다른 알람이 울리고 있으면 그 알림은 둔다.
        if (showing == null || showing.key == ring.key) {
            runCatching { NotificationManagerCompat.from(app).cancel(AlarmNotifications.NOTIFICATION_ALARM) }
        }
        return true
    }

    /** 소리만 멈춘다. 답이 서버를 거쳐야 할 때(안 가요) 그 사이에 계속 울리지 않게 한다. 알림과 화면은 남는다 */
    fun quiet(context: Context, ring: AlarmRing) {
        if (_current.value?.key != ring.key) return
        handler.removeCallbacks(silenceRunnable)
        AlarmRinger.stop(context.applicationContext)
        releaseWakeLock()
        _current.value = ring.copy(silenced = true)
    }

    /** 이미 답한 알람인가 */
    fun answered(key: String): Boolean = key in answeredKeys

    /**
     * 알람이 소리를 내는 중에 앱을 열면 알람 화면을 띄운다(앱 첫 화면들의 `onResume`). 잠금 화면 권한과 알림이 모두
     * 꺼진 기기에서는 소리만 나고 끌 버튼이 보이지 않는다. 그때 앱 아이콘을 누르는 것이 끄는 길이다. 소리를 이미 멈춘
     * 알람은 띄우지 않는다 — 알림에서 답할 수 있고, 몇 시간 뒤 앱을 열 때 알람 화면이 튀어나오면 안 된다.
     */
    fun showScreenIfRinging(context: Context) {
        val ring = _current.value?.takeUnless { it.silenced } ?: return
        runCatching { context.startActivity(AlarmActivity.intent(context, ring.eventId, late = ring.late)) }
            .onFailure { Log.w(TAG, "알람 화면을 띄우지 못했다", it) }
    }

    /** 로그아웃. 앞 사용자의 알람이 계속 울리면 안 된다. 아무것도 적지 않는다 */
    fun stopAll(context: Context) {
        val app = context.applicationContext
        handler.removeCallbacks(silenceRunnable)
        AlarmRinger.stop(app)
        releaseWakeLock()
        _current.value?.let { answeredKeys += it.key }
        _current.value = null
        host?.onFinished()
        runCatching { NotificationManagerCompat.from(app).cancel(AlarmNotifications.NOTIFICATION_ALARM) }
    }

    private fun recordSilenced(app: Context, ring: AlarmRing) {
        // 한 알람을 두 번 적지 않는다. 자동 멈춤 뒤에 다른 알람이 넘겨받아도 다시 적지 않는다.
        if (!silencedKeys.add(ring.key)) return
        trim(silencedKeys)
        ring.logKind(AlarmRing.Event.SILENCED)?.let { AlarmLogQueue(app).record(it, ring.schedule) }
    }

    /**
     * 울리는 동안 CPU 를 깨워 둔다. 화면이 꺼진 채 울리면(잠금 화면 권한이 없는 기기) 자동 멈춤 타이머가 잠든 기기에서
     * 밀린다. 자동 멈춤보다 조금 길게 잡아, 놓쳐도 저절로 풀린다.
     */
    private fun holdWakeLock(app: Context) {
        val lock = wakeLock ?: app.getSystemService(PowerManager::class.java)
            ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jit:alarm-ring")
            ?.apply { setReferenceCounted(false) }
            ?.also { wakeLock = it }
            ?: return
        runCatching { lock.acquire((AUTO_SILENCE_MINUTES + 1) * 60_000L) }
    }

    private fun releaseWakeLock() {
        runCatching { wakeLock?.takeIf { it.isHeld }?.release() }
    }

    private fun trim(keys: LinkedHashSet<String>) {
        while (keys.size > MAX_KEYS) keys.remove(keys.first())
    }
}
