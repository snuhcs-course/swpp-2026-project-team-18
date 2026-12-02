// AI-generated (Claude)
package com.swpp.wakeup.alarm

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat

/**
 * 알람이 울리는 동안 앱을 붙잡는 포그라운드 서비스. 소리와 상태는 [AlarmRingSession] 에 있고, 이 서비스는 그 알림을
 * 포그라운드 알림으로 띄워 프로세스가 죽지 않게 한다.
 *
 * ## 왜 서비스인가
 *
 * 잠금 화면 권한이 꺼진 기기에서는 알람 화면이 열리지 않는다. 화면 없이 소리만 내는 프로세스는 수신기가 끝나는 순간
 * 백그라운드가 되어 얼거나 죽는다. 포그라운드 서비스면 소리가 끝까지 난다. 알림 권한이 꺼져 있어도 서비스는 돈다
 * (알림만 보이지 않는다).
 *
 * ## 종류: `mediaPlayback`
 *
 * Android 14+(targetSdk 34 이상)는 포그라운드 서비스마다 종류를 요구한다. 알람 소리를 재생하는 일이라
 * `mediaPlayback`(`FOREGROUND_SERVICE_MEDIA_PLAYBACK`, 실행 중 확인할 권한 없음)을 쓴다. 정확 알람(`setAlarmClock`)이
 * 깨운 수신기에서 시작하는 것은 백그라운드 시작 금지의 예외다. 이 종류에는 실행 시간 제한(Android 15 의 `dataSync` ·
 * `mediaProcessing`)이 없다. 부팅 방송에서는 시작할 수 없지만(Android 15) 알람 수신기와 알람 화면에서만 시작하므로
 * 해당하지 않는다. `systemExempted`(정확 알람 권한이 있는 앱의 알람)도 맞지만 실행 중 확인이 실패하면 서비스가 죽으므로 쓰지 않는다.
 *
 * 소리를 자동으로 멈추면 포그라운드에서 내린다. 알림은 남겨 두어(분리) 해제 · 미루기를 받는다.
 */
class AlarmRingService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    /**
     * 포그라운드로 올라가 있는가. `startForegroundService` 로 시작한 서비스를 `startForeground` 전에 멈추면 시스템이 앱을
     * 죽인다(`ForegroundServiceDidNotStartInTimeException`, 기기 확인에서 실제로 났다). 그래서 밖에서 `stopService` 하지
     * 않고, 답이 오면 올라가 있을 때만 스스로 내린다([onFinished]). 아직이면 [onStartCommand] 가 올렸다 바로 내린다.
     */
    private var promoted = false

    /** 마지막으로 받은 시작. 그보다 새 시작이 오는 중이면 [stopSelf] 가 멈추지 않는다 — 그 시작이 스스로 정리한다 */
    private var lastStartId = 0

    override fun onCreate() {
        super.onCreate()
        AlarmRingSession.host = this
        AlarmNotifications.ensureChannels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        lastStartId = startId
        val incoming = AlarmRing.fromJson(intent?.getStringExtra(EXTRA_RING))
        // 수신기가 이미 울렸으면 같은 알람이라 그대로다([AlarmRingSession.begin]).
        val ring = incoming?.let { AlarmRingSession.begin(this, it) } ?: AlarmRingSession.current.value

        // startForegroundService 로 시작했으면 곧 포그라운드로 올라가야 한다. 울릴 것이 없어도 한 번 올렸다 내린다.
        promoted = runCatching {
            ServiceCompat.startForeground(
                this,
                if (ring != null) AlarmNotifications.NOTIFICATION_ALARM else AlarmNotifications.NOTIFICATION_RING_IDLE,
                if (ring != null) AlarmNotifications.ringNotification(this, ring) else AlarmNotifications.ringIdleNotification(this),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK,
            )
        }.onFailure { Log.e(TAG, "포그라운드로 올리지 못했다. 소리는 이 프로세스가 사는 동안 난다", it) }.isSuccess

        when {
            ring == null -> stopNow(ServiceCompat.STOP_FOREGROUND_REMOVE)
            ring.silenced || !promoted -> stopNow(ServiceCompat.STOP_FOREGROUND_DETACH)
        }
        return START_NOT_STICKY
    }

    /** 자동 멈춤. 알림을 소리 없는 상태로 바꿔 두고 포그라운드에서 내린다 */
    internal fun onSilenced(ring: AlarmRing) {
        if (!promoted) return // 아직 시작을 받지 않았다. 시작이 소리 없는 알람을 보고 스스로 내린다
        runCatching {
            ServiceCompat.startForeground(
                this,
                AlarmNotifications.NOTIFICATION_ALARM,
                AlarmNotifications.ringNotification(this, ring),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK,
            )
        }
        stopNow(ServiceCompat.STOP_FOREGROUND_DETACH)
    }

    /** 답했다([AlarmRingSession.finish]). 올라가 있으면 알림과 함께 내린다 */
    internal fun onFinished() {
        if (promoted) stopNow(ServiceCompat.STOP_FOREGROUND_REMOVE)
    }

    private fun stopNow(behavior: Int) {
        runCatching { ServiceCompat.stopForeground(this, behavior) }
        promoted = false
        stopSelf(lastStartId)
    }

    override fun onDestroy() {
        if (AlarmRingSession.host === this) AlarmRingSession.host = null
        super.onDestroy()
    }

    companion object {
        private const val TAG = "AlarmRingService"
        private const val EXTRA_RING = "ring"

        /** 서비스를 띄운다. 백그라운드 시작이 막히면 예외를 그대로 던진다 — 부른 쪽이 다른 길로 알린다 */
        fun start(context: Context, ring: AlarmRing) {
            ContextCompat.startForegroundService(
                context,
                Intent(context, AlarmRingService::class.java).putExtra(EXTRA_RING, ring.toJson()),
            )
        }
    }
}
