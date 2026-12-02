package com.swpp.wakeup.alarm

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/**
 * AlarmManager 가 깨우는 지점.
 *
 * `onReceive` 는 메인 스레드에서 돌고 몇 초 안에 끝나야 한다. 여기서는 울린 사실을 적고 소리를 켠 뒤
 * 포그라운드 서비스([AlarmRingService])에 넘긴다.
 *
 * **소리는 화면과 상관없이 여기서 켠다**(Partly AI-generated (Claude), 알파 테스트 12-01). 예전에는 화면
 * ([AlarmActivity])이 소리를 켰는데, 잠금 화면 권한(전체 화면 알림)이 꺼진 기기에서는 화면이 열리지 않아 알람이
 * 아예 울리지 않았다. 이제 소리 · 알림 · 버튼은 서비스가 맡고 화면은 떠 있으면 같은 알람을 그린다.
 *
 * **화면을 띄우는 방법은 여전히 두 가지다.**
 * 1. 서비스 알림의 전체 화면 인텐트 — 잠금 화면 위로 뜨는 정식 경로다.
 * 2. `startActivity` 직접 호출 — 기기가 잠기지 않았고 제약이 없을 때 즉시 뜬다.
 *
 * 둘 다 막혀도 소리와 알림 버튼(끄기 · 5분 뒤 다시)은 동작한다. 화면이 두 개 생기지는 않는다(`singleInstance`).
 */
class AlarmReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_FIRE) return

        val eventId = intent.getLongExtra(EXTRA_EVENT_ID, -1L)
        if (eventId <= 0) {
            Log.w(TAG, "eventId 없이 발화됐다. 무시한다")
            return
        }

        val store = ScheduledAlarmStore(context)
        val schedule = store.find(eventId)
        if (schedule == null) {
            // 서버 동기화가 이 알람을 지운 뒤에 발화한 경우다. 취소가 한발
            // 늦었을 뿐이므로 조용히 넘긴다.
            Log.w(TAG, "일정 $eventId 의 저장된 알람이 없다. 무시한다")
            return
        }

        Log.i(TAG, "알람 발화: 일정 $eventId ${schedule.alarmLabel}")

        // Partly AI-generated (Claude) — 울렸다는 표시. 없으면 나중에 이 알람을 강제
        // 중지로 사라진 알람과 구별하지 못하고 "안 울렸다" 고 띄운다([MissedAlarms]).
        runCatching { store.markHandled(schedule) }
            .onFailure { Log.w(TAG, "울림 표시 실패", it) }

        val ring = AlarmRing(schedule)

        // Partly AI-generated (Claude) — 울린 시각을 남긴다(db-schema.md A3). 디스크에 적고
        // 업로드는 워커가 한다. 실패해도 알람은 그대로 뜬다(`record` 가 삼킨다).
        ring.logKind(AlarmRing.Event.FIRED)?.let { AlarmLogQueue(context).record(it, schedule) }

        ringNow(context, ring)
    }

    // Partly AI-generated (Claude)
    /** 소리를 켜고 서비스로 붙잡는다. 서비스를 못 띄우면 예전처럼 소리 있는 알림과 화면으로 알린다 */
    private fun ringNow(context: Context, ring: AlarmRing) {
        AlarmNotifications.ensureChannels(context)
        if (AlarmRingSession.begin(context, ring) == null) return

        val started = runCatching { AlarmRingService.start(context, ring) }
            .onFailure { Log.e(TAG, "알람 서비스를 띄우지 못했다. 소리 있는 알림으로 알린다", it) }
            .isSuccess

        if (!started) {
            // 권한 확인을 **여기에 펼쳐 쓴다.** 도우미 함수로 빼면 lint 의
            // MissingPermission 검사가 그 경계를 넘어 보지 못해 오류로 잡는다.
            // 그 오류를 억제 주석으로 덮으면, 나중에 가드를 지워도 주석만 남아
            // 아무도 모른다. 조건을 눈에 보이는 자리에 둔다.
            val canPost = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED

            if (canPost) {
                runCatching {
                    NotificationManagerCompat.from(context).notify(
                        AlarmNotifications.NOTIFICATION_ALARM,
                        AlarmNotifications.ringNotification(context, ring, AlarmNotifications.CHANNEL_ALARM),
                    )
                }.onFailure { Log.e(TAG, "알람 알림 게시 실패", it) }
            } else {
                Log.w(TAG, "알림 권한이 없다. 전체화면 인텐트를 쓸 수 없다")
            }
        }

        // 직접 시작. 막히면 서비스 알림의 전체 화면 인텐트가 띄우고, 그것도 막히면 알림 버튼으로 답한다.
        runCatching {
            context.startActivity(
                AlarmActivity.intent(context, ring.eventId)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        }.onFailure { Log.w(TAG, "액티비티 직접 시작 실패(알림 경로로 뜬다)", it) }
    }

    companion object {
        const val ACTION_FIRE = "com.swpp.wakeup.action.ALARM_FIRE"
        const val EXTRA_EVENT_ID = "event_id"
        private const val TAG = "AlarmReceiver"
    }
}
