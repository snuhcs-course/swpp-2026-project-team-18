// AI-generated (Claude)
package com.swpp.wakeup.alarm

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import com.swpp.wakeup.data.local.ArrivalStore
import com.swpp.wakeup.data.local.TripProgressStore
import com.swpp.wakeup.sensing.TripGeofence
import com.swpp.wakeup.sensing.TripLiveState

/**
 * 늦음 알람("지금 나가도 늦어요")과 이동 기록을 잇는 곳. 규칙은 [LateAlarmPlan] 에 있다.
 *
 * - 집을 나섰거나 도착했으면 그 일정의 늦음 알람을 푼다([settle]). 추적 서비스와 도착 기록이 부른다.
 * - 늦음 알람이 울릴 때 그 일정을 이미 나섰는지 본다([departed]).
 * - "안 감" 은 [AlarmScheduler.cancelEvent] 가 늦음 알람까지 푼다.
 */
internal object LateAlarms {

    private const val TAG = "LateAlarms"

    private val mainHandler by lazy { Handler(Looper.getMainLooper()) }

    /**
     * 그 일정을 나섰거나 도착했다. 늦음 알람을 풀고 다시 걸지 않는다. 마침 울리고 있으면 끈다(기록은 올리지 않는다).
     * 어느 스레드에서 불러도 된다.
     */
    fun settle(context: Context, eventId: Long) {
        if (eventId <= 0L) return
        val app = context.applicationContext
        runCatching { AlarmScheduler(app).settleLate(eventId) }
            .onFailure { Log.w(TAG, "늦음 알람을 풀지 못했다: 일정 $eventId", it) }
        runCatching {
            mainHandler.post {
                AlarmRingSession.current.value
                    ?.takeIf { it.late && it.eventId == eventId }
                    ?.let {
                        Log.i(TAG, "울리는 중에 이동이 기록돼 늦음 알람을 끈다: 일정 $eventId")
                        AlarmAnswers.turnOff(app, it)
                    }
            }
        }
    }

    /** 이 기기가 그 일정의 출발을 봤는가. 추적 중 단계와 프로세스가 죽어도 남는 이동 사본을 함께 본다 */
    fun departed(context: Context, eventId: Long): Boolean {
        val live = TripLiveState.pointFor(eventId)?.phase
        if (live != null && live != TripGeofence.Phase.BEFORE_DEPARTURE) return true
        return runCatching { TripProgressStore(context).current(eventId)?.movingSinceMillis != null }
            .getOrDefault(false)
    }

    /** 이 기기가 그 일정의 도착을 적었는가 */
    fun arrived(context: Context, eventId: Long): Boolean =
        TripLiveState.arrivalFor(eventId) != null ||
            runCatching { eventId in ArrivalStore(context).all() }.getOrDefault(false)
}
