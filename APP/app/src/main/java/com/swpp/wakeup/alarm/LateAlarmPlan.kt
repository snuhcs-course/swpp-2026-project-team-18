// AI-generated (Claude)
package com.swpp.wakeup.alarm

import com.swpp.wakeup.domain.model.AlarmSchedule

/**
 * "지금 나가도 늦어요" 알람을 언제 거는지 정한다. 값만 다룬다(JVM 테스트 `LateAlarmPlanTest`).
 * 규칙과 이유는 docs/iter5/late-alarm.md 에 있다.
 *
 * 서버 0.23.0 은 알람 계획에 마지막 출발 시각(`last_depart_at` = 일정 시작 − 이동 예상, 버퍼 없음)을 준다. 이때까지
 * 출발하지 않았으면 지금 나가도 늦는다(alpha-feedback-server.md §2).
 *
 * ## 규칙
 *
 * 1. 마지막 출발 시각이 없거나 이미 지났으면 걸지 않는다.
 * 2. 그 일정에 출발 · 도착이 이미 있거나 늦음 알람이 이미 울렸으면 걸지 않는다(일정마다 한 번, [ScheduledAlarmStore.lateSettledIds]).
 *    "안 감" 이면 서버 목록에서 빠지므로 걸 일이 없다.
 * 3. 그 일정의 기상 알람이 다음에 울릴 시각보다 **분 단위로 뒤**일 때만 따로 건다.
 * 4. 같은 분이거나 앞이면 따로 걸지 않는다. 대신 기상 알람이 울릴 때 화면과 알림에 "지금 나가도 늦을 수 있어요" 를
 *    더한다([wakeCarriesLateLine]).
 *
 * 서버 문서는 3 · 4 의 경우를 두고 "걸지 않는다" 와 "기상 알람보다 먼저 울린다" 를 함께 말한다. 4 로 정한 이유는 셋이다.
 * - 같은 분에 알람 둘이 울리지 않는다. 아직 일어나지 않은 사람에게 기상 알람보다 먼저 "늦어요" 를 울리면 일어나자마자
 *   알람 두 개를 차례로 꺼야 한다.
 * - 그래도 늦는다는 사실은 일어나는 순간 보인다.
 * - 미루기에도 같은 규칙을 쓴다. 기상 알람을 미뤄 다음 울림이 늦음 알람과 같거나 뒤가 되면 늦음 알람을 거두고 미룬
 *   알람이 그 줄을 단다([AlarmScheduler.snooze]).
 */
internal object LateAlarmPlan {

    private const val MINUTE_MILLIS = 60_000L

    sealed interface Decision {
        /** 걸지 않는다 */
        data object None : Decision

        /** 따로 걸지 않고 기상 알람에 한 줄로 합친다 */
        data object MergeIntoWake : Decision

        /** [atMillis] 에 따로 건다 */
        data class Separate(val atMillis: Long) : Decision
    }

    /** 분 단위로 자른 값. 알람은 분으로 보이므로 "같은 분" 을 이것으로 잰다 */
    fun minuteOf(millis: Long): Long = Math.floorDiv(millis, MINUTE_MILLIS)

    /**
     * @param lastDepartAtMillis 마지막 출발 시각. null 이면 서버가 계산하지 못했다
     * @param wakeRingAtMillis 그 일정의 기상 알람이 다음에 울릴 시각(미뤘으면 다시 울릴 시각). 이미 울렸으면 울린 시각
     * @param settled 출발 · 도착이 있거나 늦음 알람이 이미 울렸다
     */
    fun decide(lastDepartAtMillis: Long?, wakeRingAtMillis: Long?, nowMillis: Long, settled: Boolean): Decision {
        val late = lastDepartAtMillis ?: return Decision.None
        if (settled) return Decision.None
        if (wakeRingAtMillis != null && minuteOf(late) <= minuteOf(wakeRingAtMillis)) return Decision.MergeIntoWake
        if (late <= nowMillis) return Decision.None
        return Decision.Separate(late)
    }

    /**
     * 기상 알람이 울릴 때 "지금 나가도 늦을 수 있어요" 를 더하는가(규칙 4). [schedule] 은 지금 울리는 기상 알람이다.
     */
    fun wakeCarriesLateLine(schedule: AlarmSchedule, settled: Boolean): Boolean =
        decide(schedule.lastDepartAtMillis, schedule.alarmAtMillis, schedule.alarmAtMillis, settled) == Decision.MergeIntoWake

    /**
     * 동기화가 걸 늦음 알람. 사본은 기상 알람과 같은 모양이고 울릴 시각([AlarmSchedule.alarmAtMillis])이 마지막 출발
     * 시각이다([lateCopy]).
     *
     * @param schedules 서버가 준 켜진 알람. **시각이 지난 것도 넣는다** — 늦음 알람은 대개 기상 알람이 울린 뒤다
     * @param upcomingWake 이번에 건 기상 알람. 미룬 알람은 다시 울릴 시각이 들어 있다
     * @param settledEventIds 출발 · 도착이 있거나 늦음 알람이 이미 울린 일정
     * @return 울릴 시각 순, 최대 [max] 개
     */
    fun toArm(
        schedules: List<AlarmSchedule>,
        upcomingWake: List<AlarmSchedule>,
        settledEventIds: Set<Long>,
        nowMillis: Long,
        horizonMillis: Long,
        max: Int,
    ): List<AlarmSchedule> {
        val nextWake = upcomingWake.associate { it.eventId to it.alarmAtMillis }
        return schedules
            .distinctBy { it.eventId }
            .mapNotNull { s ->
                val decision = decide(
                    lastDepartAtMillis = s.lastDepartAtMillis,
                    wakeRingAtMillis = nextWake[s.eventId] ?: s.alarmAtMillis,
                    nowMillis = nowMillis,
                    settled = s.eventId in settledEventIds,
                )
                (decision as? Decision.Separate)
                    ?.takeIf { it.atMillis - nowMillis <= horizonMillis }
                    ?.let { lateCopy(s, it.atMillis) }
            }
            .sortedBy { it.alarmAtMillis }
            .take(max)
    }

    /**
     * 기상 알람을 [snoozedWake] 로 미룬 뒤에도 따로 건 늦음 알람 [late] 을 둘 것인가. 미룬 알람이 같은 분이거나 뒤면 거둔다
     * (규칙 3 · 4 를 미루기에도 그대로 쓴다).
     */
    fun keepAfterSnooze(late: AlarmSchedule, snoozedWake: AlarmSchedule): Boolean =
        minuteOf(late.alarmAtMillis) > minuteOf(snoozedWake.alarmAtMillis)

    /**
     * 울릴 때 울릴 것인가. 그 일정에 출발 · 도착이 있거나 이미 울렸으면(일정마다 한 번) 울리지 않는다.
     * `/api/routes/live` 의 늦는 분으로 거르지 않는다 — 이 시각에 나가면 도착은 시작 시각 이전이라 0분이다(서버 §2).
     */
    fun shouldRing(settled: Boolean, departed: Boolean, arrived: Boolean): Boolean = !settled && !departed && !arrived

    /** 늦음 알람의 사본. 울릴 시각과 표시 글을 마지막 출발 시각으로, 미룬 기록은 지운다 */
    fun lateCopy(schedule: AlarmSchedule, atMillis: Long): AlarmSchedule {
        val (label, meridiem) = alarmClockLabel(atMillis)
        return schedule.copy(
            alarmAtMillis = atMillis,
            alarmLabel = label,
            meridiem = meridiem,
            firstAlarmAtMillis = null,
            proposedAlarmAtMillis = null,
            proposalAnswerByMillis = null,
            proposalReason = null,
        )
    }
}
