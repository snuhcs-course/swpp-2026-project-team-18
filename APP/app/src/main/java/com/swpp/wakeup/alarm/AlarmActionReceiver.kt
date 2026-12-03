// AI-generated (Claude)
package com.swpp.wakeup.alarm

import android.Manifest
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/**
 * 울리는 알람 알림의 버튼. 화면 버튼과 같은 일을 한다([AlarmAnswers]).
 *
 * 서비스가 아니라 방송으로 받는다. 잠금 화면에서 알림 버튼이 화면(액티비티)을 열려면 잠금을 먼저 풀어야 하지만
 * 방송은 그대로 닿는다 — 울리는 알람을 끄려고 비밀번호를 넣게 하면 안 된다.
 *
 * 버튼마다 울린 알람의 사본([AlarmRing])을 싣는다. 소리를 자동으로 멈춘 뒤 프로세스가 죽었어도 버튼이 그 알람을
 * 그대로 끈다. exported=false — 우리 알림에서만 온다.
 */
class AlarmActionReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val ring = AlarmRing.fromJson(intent.getStringExtra(EXTRA_RING)) ?: run {
            Log.w(TAG, "알람 사본 없이 왔다. 무시한다: ${intent.action}")
            return
        }
        when (intent.action) {
            ACTION_DISMISS -> AlarmAnswers.dismiss(context, ring)
            ACTION_SNOOZE -> AlarmAnswers.snooze(context, ring)
            ACTION_TURN_OFF -> AlarmAnswers.turnOff(context, ring)
            ACTION_SWIPED -> repost(context, ring)
            else -> Log.w(TAG, "모르는 동작: ${intent.action}")
        }
    }

    /**
     * Android 14+ 는 잠금이 풀린 화면에서 계속 알림(ongoing)도 밀어서 지울 수 있다. 울리는 동안 지우면 소리는 나는데
     * 끌 버튼이 없다. 아직 울리는 알람이면 알림을 다시 띄운다.
     */
    private fun repost(context: Context, ring: AlarmRing) {
        val current = AlarmRingSession.current.value?.takeIf { it.key == ring.key } ?: return
        // 권한 확인을 여기에 펼쳐 쓴다(AlarmReceiver 와 같은 이유 — lint MissingPermission 이 도우미 함수를 넘어 보지 못한다).
        val canPost = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!canPost) return
        runCatching {
            NotificationManagerCompat.from(context).notify(
                AlarmNotifications.NOTIFICATION_ALARM,
                AlarmNotifications.ringNotification(context, current),
            )
        }.onFailure { Log.w(TAG, "알람 알림을 다시 띄우지 못했다", it) }
    }

    companion object {
        private const val TAG = "AlarmActionReceiver"
        private const val EXTRA_RING = "ring"

        const val ACTION_DISMISS = "com.swpp.wakeup.action.ALARM_DISMISS"
        const val ACTION_SNOOZE = "com.swpp.wakeup.action.ALARM_SNOOZE"
        const val ACTION_SWIPED = "com.swpp.wakeup.action.ALARM_SWIPED"

        /** 늦음 알람의 "끄기". 아무것도 올리지 않는다 */
        const val ACTION_TURN_OFF = "com.swpp.wakeup.action.ALARM_TURN_OFF"

        /** 동작마다 다른 요청 코드. 같은 동작은 새 알람이 덮어쓴다(알림은 한 번에 하나) */
        private val REQUEST_CODES = mapOf(
            ACTION_DISMISS to 3_101,
            ACTION_SNOOZE to 3_102,
            ACTION_SWIPED to 3_103,
            ACTION_TURN_OFF to 3_104,
        )

        fun pendingIntent(context: Context, action: String, ring: AlarmRing): PendingIntent =
            PendingIntent.getBroadcast(
                context,
                REQUEST_CODES[action] ?: 3_100,
                Intent(context, AlarmActionReceiver::class.java)
                    .setAction(action)
                    .putExtra(EXTRA_RING, ring.toJson()),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
    }
}
