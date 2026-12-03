// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.google.gson.Gson
import com.swpp.wakeup.data.local.withDiskDefaults
import com.swpp.wakeup.data.remote.AlarmLogInput
import com.swpp.wakeup.domain.model.AlarmSchedule
import com.swpp.wakeup.domain.model.ClockText
import java.time.Instant
import java.time.ZoneId

/**
 * 지금 울리는 알람 하나. 소리([AlarmRingSession]) · 알림([AlarmNotifications.ringNotification]) · 화면([AlarmActivity]) ·
 * 버튼([AlarmAnswers])이 모두 이것 하나를 본다.
 *
 * [schedule] 은 **울린 순간의 사본**이다. 울린 뒤에 동기화가 기기 사본의 시각을 옮겨도 화면과 기록은 울린 알람
 * 그대로다. 알림 버튼에 실어 보내므로(프로세스가 죽은 뒤에도 버튼이 동작해야 한다) Gson 으로 옮길 수 있는 모양을 지킨다.
 *
 * @property silenced 응답 없이 소리를 멈췄다([AlarmRingSession.AUTO_SILENCE_MINUTES]). 화면과 알림은 남아 해제 · 미루기를 받는다
 * @property late "지금 나가도 늦어요" 알람이다([LateAlarmPlan]). [schedule] 의 울릴 시각이 마지막 출발 시각이다.
 *   울림만 `late_fired` 로 올리고 끄기 · 미루기 · 응답 없음은 올리지 않는다(서버 §2)
 * @property lateLine 기상 알람에 "지금 나가도 늦을 수 있어요" 를 더한다. 마지막 출발 시각이 기상 알람과 같은 분이거나
 *   앞이라 늦음 알람을 따로 걸지 않았을 때, 또는 기상 알람이 답을 못 받은 채 늦음 알람 시각이 지났을 때다
 */
data class AlarmRing(
    val schedule: AlarmSchedule,
    val silenced: Boolean = false,
    val late: Boolean = false,
    val lateLine: Boolean = false,
) {
    /** 한 번의 울림을 가리키는 키. 같은 일정이라도 미뤄서 다시 울린 것은 다른 키다. 늦음 알람은 기상 알람과 겹치지 않게 앞을 붙인다 */
    val key: String get() = (if (late) LATE_KEY_PREFIX else "") + MissedAlarms.key(schedule)

    val eventId: Long get() = schedule.eventId

    /** 울린 시각. 미룬 알람이면 미뤄서 다시 울린 시각이다 */
    val ringAtMillis: Long get() = schedule.alarmAtMillis

    /** 알람에 일어난 일. 무엇을 서버에 올리는지는 [logKind] 가 정한다 */
    enum class Event { FIRED, DISMISSED, SNOOZED, SILENCED }

    /**
     * 알람 기록(db-schema.md A3, `POST /api/alarm-logs/batch`)에 올릴 종류. null 이면 올리지 않는다.
     *
     * 늦음 알람은 울림만 `late_fired` 로 올린다. `fired` · `dismissed` 로 올리면 서버가 일어난 시각으로 읽어 준비 학습이
     * 틀어지고(7:30 에 일어나 8:41 에 늦음 알람을 끄면 준비가 9분이 된다), 기상 통계에도 섞인다(alpha-feedback-server.md §2).
     */
    fun logKind(event: Event): String? = if (late) {
        AlarmLogInput.KIND_LATE_FIRED.takeIf { event == Event.FIRED }
    } else when (event) {
        Event.FIRED -> AlarmLogInput.KIND_FIRED
        Event.DISMISSED -> AlarmLogInput.KIND_DISMISSED
        Event.SNOOZED -> AlarmLogInput.KIND_SNOOZED
        Event.SILENCED -> AlarmLogInput.KIND_SILENCED
    }

    fun toJson(): String = gson.toJson(this)

    companion object {
        private val gson = Gson()

        private const val LATE_KEY_PREFIX = "late:"

        /** [toJson] 을 되읽는다. 모양이 다르면 null — 그 버튼은 아무것도 하지 않는다 */
        fun fromJson(raw: String?): AlarmRing? {
            if (raw.isNullOrBlank()) return null
            return runCatching {
                val parsed = gson.fromJson(raw, AlarmRing::class.java)
                // Gson 은 빠진 키를 null 로 둔다. 사본이 없으면 여기서 NPE 가 나 null 로 떨어진다.
                parsed.copy(schedule = parsed.schedule.withDiskDefaults())
            }.getOrNull()
        }
    }
}

/**
 * 울리는 동안 새 알람이 들어올 때의 판단. 값만 다룬다(JVM 테스트 `AlarmRingRulesTest`).
 *
 * 예전 화면([AlarmActivity])의 `onNewIntent` 가 하던 일([AlarmHandover])을 소리를 맡은 [AlarmRingSession] 으로 옮겼다.
 */
internal object AlarmRingRules {

    /** 화면이 서비스 없이 스스로 울려도 되는 시간. 수신기가 울린 뒤 이보다 오래 지난 알람은 다시 울리지 않는다 */
    const val SCREEN_RING_WINDOW_MILLIS = 30 * 60_000L

    sealed interface Outcome {
        /** 이미 울리는 같은 알람이거나 이미 답한 알람이다. 아무것도 바꾸지 않는다 */
        data object Ignore : Outcome

        /** [next] 를 울린다. [unanswered] 는 아무도 답하지 않은 채 넘겨준 앞 알람이다(응답 없음으로 적는다) */
        data class Replace(val next: AlarmRing, val unanswered: AlarmRing?) : Outcome

        /**
         * 같은 일정의 기상 알람이 아직 답을 못 받은 채(울리거나 소리만 멈춘 채) 늦음 알람 시각이 됐다. 알람 둘을 따로
         * 울리지 않고 기상 알람에 "지금 나가도 늦을 수 있어요" 를 달아 다시 울린다. 해제하면 기상 알람의 해제 그대로다
         * (추적 · 아침 기록 · `dismissed`).
         */
        data class Upgrade(val next: AlarmRing) : Outcome
    }

    /**
     * @param current 지금 울리는(또는 소리만 멈춘) 알람
     * @param silencedKeys 응답 없음으로 이미 적은 알람의 키
     * @param rungKeys 수신기가 울렸다고 표시한 알람의 키([ScheduledAlarmStore.handledKeys])
     * @param answeredKeys 이미 답한 알람의 키. 답한 직후에 같은 알람의 시작이 늦게 닿아도 다시 울리지 않는다
     */
    fun onIncoming(
        current: AlarmRing?,
        incoming: AlarmRing,
        silencedKeys: Set<String>,
        rungKeys: Set<String>,
        answeredKeys: Set<String>,
    ): Outcome {
        if (incoming.key in answeredKeys) return Outcome.Ignore
        if (current == null) return Outcome.Replace(incoming, unanswered = null)
        if (current.key == incoming.key) return Outcome.Ignore
        if (incoming.late && !current.late && incoming.eventId == current.eventId) {
            return Outcome.Upgrade(current.copy(lateLine = true, silenced = false))
        }
        if (!incoming.late && !current.late) {
            // 기상 알람끼리는 예전 화면의 규칙 그대로다.
            val handover = AlarmHandover.of(current.schedule, incoming.schedule, silencedKeys, rungKeys)
                ?: return Outcome.Ignore
            return Outcome.Replace(incoming, unanswered = current.takeIf { handover.unanswered != null })
        }
        // 늦음 알람이 끼면 새로 울린 쪽이 넘겨받는다. 앞이 늦음 알람이면 올릴 응답 없음이 없다([AlarmRing.logKind]).
        return Outcome.Replace(incoming, unanswered = current.takeIf { it.key !in silencedKeys })
    }

    /**
     * 수신기가 서비스를 띄우지 못한 기기에서 화면이 대신 울려도 되는가. 수신기가 실제로 울린 알람이고, 아직 답하지
     * 않았고, 울린 지 오래되지 않았을 때만이다. 지난 알림을 눌러 연 화면이 다시 울리면 안 된다.
     */
    fun canRingFromScreen(ring: AlarmRing, rungKeys: Set<String>, answeredKeys: Set<String>, nowMillis: Long): Boolean =
        !ring.late && ring.key in rungKeys && ring.key !in answeredKeys &&
            nowMillis - ring.ringAtMillis in 0..SCREEN_RING_WINDOW_MILLIS
}

/** 울리는 화면과 알림의 글. 값만 다룬다(JVM 테스트 `AlarmRingTextTest`) */
internal object AlarmRingText {

    const val HEADLINE = "지금 일어날 시각"

    /** 늦음 알람의 큰 글 */
    const val LATE_HEADLINE = "지금 나가도 늦어요"

    /** 늦음 알람을 따로 걸지 않은 기상 알람에 더하는 줄([LateAlarmPlan.wakeCarriesLateLine]) */
    const val LATE_LINE = "지금 나가도 늦을 수 있어요"

    /** 늦음 알람의 해제. 누르면 이동 추적을 시작하거나 이어 간다 */
    const val DEPART = "출발할게요"

    /** 늦음 알람의 "안 감". 홈의 "안 가요" 와 같다 */
    const val SKIP = "안 가요"

    /** 늦음 알람을 아무것도 하지 않고 끈다. 알림 버튼, 그리고 "안 가요" 를 저장하지 못했을 때 */
    const val TURN_OFF = "끄기"

    /** 미루기 버튼. 화면과 알림이 같은 말을 쓴다 */
    val snooze: String get() = "${AlarmAnswers.SNOOZE_MINUTES}분 뒤 다시"

    /** 알림의 해제 버튼 */
    const val NOTIFICATION_DISMISS = "끄기"

    /**
     * 큰 시각을 ("오전", "7:30") 으로. **이 알람이 울린 시각**이다(알파 테스트 12-01 "알람 화면의 큰 시각").
     *
     * 저장해 둔 표시 글(`alarmLabel`)을 쓰지 않고 울린 시각([AlarmRing.ringAtMillis])에서 바로 만든다. 표시 글은 계획을 받을 때
     * 만든 문자열이라 울린 뒤의 동기화 · 제안 마감이 기기 사본을 바꾸면 화면이 울린 알람과 다른 시각을 보였다.
     * 미뤄서 다시 울린 알람은 다시 울린 시각이다.
     */
    fun clock(ring: AlarmRing, zone: ZoneId = ZoneId.systemDefault()): Pair<String, String> {
        val local = Instant.ofEpochMilli(ring.ringAtMillis).atZone(zone)
        return ClockText.meridiem(local.hour) to ClockText.clock(local.hour, local.minute)
    }

    /** "오전 7:30 · 지금 일어날 시각". 늦음 알람은 "지금 나가도 늦어요" */
    fun notificationTitle(ring: AlarmRing, zone: ZoneId = ZoneId.systemDefault()): String {
        if (ring.late) return LATE_HEADLINE
        val (word, digits) = clock(ring, zone)
        return "$word $digits · $HEADLINE"
    }

    /**
     * "오전 9:00 자료구조 · 오전 8:50 도착 예정". 늦을 수 있으면 그 줄을 맨 앞에 둔다 — 접힌 알림에도 보인다.
     * 늦음 알람은 일정(시작 시각과 제목)과 장소다.
     */
    fun notificationBody(ring: AlarmRing): String {
        val schedule = ring.schedule
        if (ring.late) return listOfNotNull(schedule.eventLine, schedule.placeName).joinToString(" · ")
        val body = listOfNotNull(schedule.eventLine, schedule.arrivalLine).joinToString(" · ")
        return if (ring.lateLine) "$LATE_LINE\n$body" else body
    }

    /** 늦음 알람의 큰 글 위 한 줄. "오전 8:40 · 마지막 출발 시각" */
    fun lateCaption(ring: AlarmRing, zone: ZoneId = ZoneId.systemDefault()): String {
        val (word, digits) = clock(ring, zone)
        return "$word $digits · 마지막 출발 시각"
    }

    /** 알림 버튼 두 개(해제, 그 밖). 화면 버튼과 같은 일을 한다 */
    fun notificationActions(ring: AlarmRing): Pair<String, String> =
        if (ring.late) DEPART to TURN_OFF else NOTIFICATION_DISMISS to snooze

    /** 화면의 해제 버튼. 해제하면 이동 기록이 시작되는지 미리 말한다 */
    fun dismissButton(canTrack: Boolean): String = if (canTrack) "일어났어요 · 이동 기록 시작" else "알람 해제"
}
