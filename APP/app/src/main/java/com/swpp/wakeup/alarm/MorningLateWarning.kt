// AI-generated (Claude) — AT-20(US-17)
package com.swpp.wakeup.alarm

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import com.swpp.wakeup.data.local.MorningSessionStore
import com.swpp.wakeup.domain.model.MorningLateRisk
import com.swpp.wakeup.domain.model.MorningSession

/**
 * 아침 준비가 밀렸을 때의 알림과 점검(AT-20). **판단은 전부 [MorningLateRisk.plan]** 이 한다 — 여기는 그 결과대로
 * 알림을 띄우거나 치우고, 탭이 없어도 경고선을 넘는 순간 한 번 깨어나는 정확한 알람을 건다.
 *
 * 블록을 마치거나 · 되돌리거나 · 화면을 열 때([com.swpp.wakeup.ui.home.HomeViewModel]), 점검 시각에
 * ([MorningLateCheckReceiver]), 재부팅 뒤([BootReceiver]) 부른다. 기록이 끝나면 [MorningSessionStore.clear] 가
 * [cancel] 을 부른다.
 *
 * `setExactAndAllowWhileIdle` 은 Doze 에서 9분에 한 번까지라 추적 점검([com.swpp.wakeup.sensing.TripWatchdog])과
 * 겹치면 밀릴 수 있다. 아침에는 대개 화면을 켜고 움직이므로 Doze 가 아니다. 밀려도 다음 탭 · 화면 열기에서 따라잡는다.
 */
object MorningLateWarning {

    private const val TAG = "MorningLateWarning"
    private const val REQUEST_CHECK = 7_202

    /**
     * 저장된 기록으로 지금 할 일을 한다. 고친 기록(알림 기록)을 저장하고 돌려준다. 기록이 없으면 다 치우고 null.
     * 예외를 던지지 않는다 — 경고가 실패해도 기록은 계속돼야 한다.
     */
    fun refresh(
        context: Context,
        store: MorningSessionStore = MorningSessionStore(context),
        nowMillis: Long = System.currentTimeMillis(),
    ): MorningSession? = runCatching {
        val app = context.applicationContext
        val session = store.current()
        if (session == null) {
            cancel(app)
            return@runCatching null
        }
        val plan = MorningLateRisk.plan(session, nowMillis)
        if (plan.session != session) store.save(plan.session)
        plan.notice?.let { AlarmNotifications.postMorningLate(app, session.eventId, it.title, it.text) }
        if (plan.clearNotice) cancelNotice(app)
        val at = plan.nextCheckAtMillis
        if (at != null) scheduleCheck(app, at) else cancelCheck(app)
        plan.session
    }.getOrElse {
        Log.w(TAG, "늦음 경고를 고치지 못했다", it)
        null
    }

    /** 알림과 점검을 모두 치운다. 기록이 끝났다 */
    fun cancel(context: Context) {
        cancelNotice(context)
        cancelCheck(context)
    }

    private fun cancelNotice(context: Context) {
        runCatching {
            NotificationManagerCompat.from(context).cancel(AlarmNotifications.NOTIFICATION_MORNING_LATE)
        }
    }

    private fun scheduleCheck(context: Context, atMillis: Long) {
        val am = context.getSystemService(AlarmManager::class.java) ?: return
        runCatching { am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, atMillis, checkIntent(context)) }
            .onFailure { Log.w(TAG, "늦음 점검을 걸지 못했다", it) }
    }

    private fun cancelCheck(context: Context) {
        val am = context.getSystemService(AlarmManager::class.java) ?: return
        runCatching { am.cancel(checkIntent(context)) }
    }

    /** 기록은 한 번에 하나라 점검도 하나다. 같은 PendingIntent 로 걸어 앞 점검을 갈아 끼운다 */
    private fun checkIntent(context: Context): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            REQUEST_CHECK,
            Intent(context, MorningLateCheckReceiver::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
}

/** 탭이 없어도 준비가 경고선을 넘는 시각에 깨어난다(AT-20). 판단은 [MorningLateWarning.refresh] 가 다시 한다 */
class MorningLateCheckReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        MorningLateWarning.refresh(context.applicationContext)
    }
}
