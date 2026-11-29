package com.swpp.wakeup.alarm

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.swpp.wakeup.reminder.WeeklyReportReminder

/**
 * 재부팅·앱 교체·시각 변경 후 알람을 다시 등록한다.
 *
 * **왜 필요한가.** 등록한 알람은 시스템에 남지만 재부팅하면 전부 사라진다.
 * 이 리시버가 없으면 밤에 기기를 다시 켠 사용자는 다음 아침에 알람을 못 받는다.
 * 그 한 번이 이 앱의 신뢰를 끝낸다.
 *
 * `TIME_SET`·`TIMEZONE_CHANGED` 도 받는다. 알람은 절대 시각(epoch)으로
 * 등록되므로 시간대가 바뀌면 사용자가 기대하는 벽시계 시각과 어긋난다.
 * 저장된 값으로 다시 등록해 맞춘다.
 *
 * 일요일 주간 리포트 알림([WeeklyReportReminder])도 같은 이유로 여기서 다시 건다.
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action ?: return
        if (action !in HANDLED) {
            Log.w(TAG, "예상하지 않은 액션: $action")
            return
        }

        AlarmNotifications.ensureChannels(context)
        val restored = AlarmScheduler(context).restoreAll()
        Log.i(TAG, "$action → 알람 ${restored}건 재등록")
        // 주간 리포트 알림도 다시 건다. 시간대가 바뀌면 그 시간대의 일요일 12:00 으로 맞춘다. (Partly AI-generated (Claude))
        WeeklyReportReminder.scheduleNext(context)
        // 진행 중인 아침 기록의 늦음 점검도 다시 건다(AT-20). 알람과 같이 재부팅에 사라진다.
        MorningLateWarning.refresh(context.applicationContext)
        // 재부팅 · 앱 업데이트로 끊긴 추적을 앱을 열지 않고 잇는다(11-17). 이 두 방송은 포그라운드 서비스 시작이 허용된다.
        if (action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            com.swpp.wakeup.sensing.TripWatchdog.resumeIfCut(context.applicationContext, action)
        }
    }

    private companion object {
        const val TAG = "BootReceiver"
        val HANDLED = setOf(
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            Intent.ACTION_TIME_CHANGED,
            Intent.ACTION_TIMEZONE_CHANGED,
        )
    }
}
