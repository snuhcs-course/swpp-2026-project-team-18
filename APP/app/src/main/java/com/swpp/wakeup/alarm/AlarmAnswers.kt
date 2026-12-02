// AI-generated (Claude)
package com.swpp.wakeup.alarm

import android.content.Context
import android.util.Log
import com.swpp.wakeup.data.local.ActiveTripStore
import com.swpp.wakeup.data.local.MorningSessionStore
import com.swpp.wakeup.sensing.LocationPermissions
import com.swpp.wakeup.sensing.TripLiveState
import com.swpp.wakeup.sensing.TripTrackingService

/**
 * 울리는 알람에 답하기. 화면 버튼([AlarmActivity])과 알림 버튼([AlarmActionReceiver])이 **같은 함수**를 부른다 —
 * 미루는 분, 올리는 기록(`dismissed` · `snoozed`), 이동 추적과 아침 기록의 시작이 어디서 눌러도 같다.
 *
 * 한 알람에는 한 번만 답한다([AlarmRingSession.finish]). 알림 버튼과 화면을 거의 함께 눌러도 기록은 하나다.
 *
 * 늦음 알람("지금 나가도 늦어요")은 해제가 "출발할게요"(추적을 시작하거나 이어 감)이고, 미루지 않으며, 어떤 답도
 * 올리지 않는다(`late_fired` 는 울릴 때 수신기가 올린다).
 */
internal object AlarmAnswers {

    private const val TAG = "AlarmAnswers"

    /** 미루기 간격 */
    const val SNOOZE_MINUTES = 5

    /**
     * 알람을 끄고 이동 추적과 아침 기록을 시작한다.
     *
     * 아침 기록은 **준비 시간 학습의 유일한 재료**다. 여기서 시작하지 않으면 사용자가 나중에 기록할 계기가 없다.
     * 블록이 없으면 기록을 만들지 않는다.
     *
     * @return 아침 기록을 시작했으면 true. 화면에서 누른 경우 기록 화면을 연다. 알림에서 누른 경우는 열지 않는다
     *   (알림 버튼에서 화면을 여는 것은 Android 12+ 가 막는다) — 홈의 "아침 기록" 줄로 들어간다
     */
    fun dismiss(context: Context, ring: AlarmRing): Boolean {
        val app = context.applicationContext
        if (ring.late) {
            depart(app, ring)
            return false
        }
        if (!AlarmRingSession.finish(app, ring)) return false
        val schedule = ring.schedule
        // 끈 시각(A3). 울림 → 끄기 → 출발 사이를 나누는 재료다.
        ring.logKind(AlarmRing.Event.DISMISSED)?.let { AlarmLogQueue(app).record(it, schedule) }

        if (schedule.canTrack && LocationPermissions.granted(app)) {
            // 알림 버튼에서 누르면 백그라운드 시작이라 기기에 따라 막힐 수 있다. 막혀도 알람은 꺼진 채로 둔다.
            runCatching { TripTrackingService.start(app, schedule) }
                .onFailure { Log.w(TAG, "추적을 시작하지 못했다. 앱을 열면 다시 시작할 수 있다", it) }
        } else {
            Log.i(TAG, "추적을 시작하지 않는다 (기준점 ${schedule.canTrack}, 권한 ${LocationPermissions.granted(app)})")
        }

        return runCatching { MorningSessionStore(app).start(schedule) != null }
            .onFailure { Log.w(TAG, "아침 기록을 시작하지 못했다", it) }
            .getOrDefault(false)
    }

    /** [SNOOZE_MINUTES] 분 뒤로 미룬다. 미루기 전에 적는다 — 기록의 `alarm_at` 이 지금 울린 알람이다(A3) */
    fun snooze(context: Context, ring: AlarmRing) {
        val app = context.applicationContext
        // 늦음 알람은 미루지 않는다. 미루면 그만큼 더 늦는다.
        if (ring.late) {
            turnOff(app, ring)
            return
        }
        if (!AlarmRingSession.finish(app, ring)) return
        ring.logKind(AlarmRing.Event.SNOOZED)?.let {
            AlarmLogQueue(app).record(it, ring.schedule, snoozeMinutes = SNOOZE_MINUTES)
        }
        AlarmScheduler(app).snooze(ring.schedule, SNOOZE_MINUTES)
    }

    /**
     * 늦음 알람의 "출발할게요". 기록은 올리지 않는다(서버 §2 — 끄기를 일어난 시각으로 읽으면 준비 학습이 틀어진다).
     * 그 일정을 이미 따라가고 있으면 그대로 두고, 아니면 이동 추적을 시작한다. 강제 종료로 끊긴 추적이면 잇는다.
     */
    private fun depart(app: Context, ring: AlarmRing) {
        if (!AlarmRingSession.finish(app, ring)) return
        val schedule = ring.schedule
        if (!schedule.canTrack || !LocationPermissions.granted(app)) {
            Log.i(TAG, "추적을 시작하지 않는다 (기준점 ${schedule.canTrack}, 권한 ${LocationPermissions.granted(app)})")
            return
        }
        runCatching {
            when {
                TripLiveState.trackingEventId.value == ring.eventId -> Log.i(TAG, "이미 이 일정을 따라가고 있다")
                ActiveTripStore(app).current()?.eventId == ring.eventId -> TripTrackingService.resume(app, schedule)
                else -> TripTrackingService.start(app, schedule)
            }
        }.onFailure { Log.w(TAG, "추적을 시작하지 못했다. 앱을 열면 다시 시작할 수 있다", it) }
    }

    /** 늦음 알람의 "끄기". 소리만 끈다. 아무것도 올리지 않고 추적도 건드리지 않는다 */
    fun turnOff(context: Context, ring: AlarmRing) {
        AlarmRingSession.finish(context.applicationContext, ring)
    }

    /**
     * 늦음 알람의 "안 가요" 를 서버에 저장한 뒤. 홈에서 "안 가요" 를 눌렀을 때와 같이 그 일정의 알람 · 추적 · 아침 기록을
     * 끝낸다(HomeViewModel `runSkip`).
     */
    fun skipped(context: Context, ring: AlarmRing) {
        val app = context.applicationContext
        AlarmRingSession.finish(app, ring)
        runCatching { AlarmScheduler(app).cancelEvent(ring.eventId) }
            .onFailure { Log.e(TAG, "안 감 일정의 알람 해제 실패", it) }
        if (TripLiveState.trackingEventId.value == ring.eventId) {
            runCatching { TripTrackingService.stop(app) }
                .onFailure { Log.w(TAG, "안 감 일정의 추적 중지 실패", it) }
        }
        runCatching { MorningSessionStore(app).closeFor(ring.eventId) }
            .onFailure { Log.w(TAG, "안 감 일정의 아침 기록 정리 실패", it) }
    }
}
