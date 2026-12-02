// AI-generated (Claude) — AT-20(US-17) 아침 준비가 밀릴 때 정시 도착 확률 다시 보기
package com.swpp.wakeup.domain.model

import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/**
 * 아침 준비가 계획보다 밀렸을 때 정시 도착 확률을 **기기에서** 다시 읽는다(AT-20).
 *
 * ## 규칙
 *
 * 준비가 계획보다 d 분 밀렸다는 것은 d 분 늦게 일어난 것과 같다. 그래서 서버가 준 1분 단위 표
 * ([MorningSession.probabilityByMinutesBefore], `[i]` = 일정 시작 i 분 전에 일어날 때의 확률)에서
 * **(일어난 시각부터 일정 시작까지의 분) − d** 칸을 읽는다. 앱이 분포로 계산하지 않는다 — 표의 값을 그대로 쓴다.
 *
 * d 는 "일어난 뒤 흐른 시간 − 계획상 그만큼 끝났어야 할 일" 이다.
 * - 마친 블록은 계획 소요만큼 인정한다(실제로 더 걸렸으면 그만큼 밀린 것이다).
 * - 지금 하는 블록은 계획 소요까지만 인정한다. 계획 안에서 하고 있으면 밀린 것이 아니다.
 * - 병렬 블록은 인정하지 않는다. [MorningSession.remainingPlannedMinutes] 가 빼는 것과 같은 기준이다 — 계획이
 *   병렬 블록을 합으로 더하지 않으므로, 따로 쓴 시간은 그대로 밀린 시간이다.
 * - 일찍 끝낸 블록은 다음 블록의 늦음을 그만큼 메운다. 전체가 계획보다 앞서면 d = 0 (확률을 올리지 않는다).
 *
 * "남은 계획 − 출발까지 남은 시간"(= 화면의 순 여유가 음수가 된 만큼)으로 재지 않는 이유: 그 값은 계획이 둔 여유를
 * 다 쓴 뒤에야 0 을 넘는다. 여유 10분을 8분 써 버린 사람도 0 이라 확률이 그대로 보인다. 표는 이미 그 여유를 포함한
 * 분포로 만든 값이라 여유를 쓴 만큼 칸을 옮겨야 같은 기준이 된다. 또 화면의 순 여유는 지금 블록의 계획 전부를
 * 남은 일로 세서 블록을 하는 동안 계속 줄어든다 — 그대로 쓰면 계획대로 하고 있어도 확률이 내려간다.
 *
 * ## 경고 기준
 *
 * **일어났을 때 확률보다 10%p 이상 내려가면** 알린다([DROP_POINTS]). 70% 같은 고정선을 쓰지 않는다 — "빠듯하게"
 * 를 고른 사용자는 알람이 이미 60% 짜리라 매일 아침 늦지도 않았는데 경고를 받는다. 사용자가 고른 위험을 기준으로
 * 그보다 눈에 띄게 나빠졌을 때만 알린다. 기준을 τ 가 아니라 일어났을 때의 확률로 잡는 것은, 세션에 τ 가 없고
 * 미루기로 이미 낮아진 확률은 사용자가 알람 화면에서 보고 고른 것이기 때문이다.
 *
 * 표가 없으면 확률을 지어내지 않는다. 그때는 **계획한 출발 시각을 넘기게 되는 순간**(순 여유가 0 이 되는 때)에
 * 밀린 분만 알린다. 출발 시각도 모르면 알리지 않고 화면에 밀린 분만 보인다.
 *
 * ## 반복하지 않기
 *
 * 블록마다 알림은 한 번까지다. 다음 블록에서 다시 알리려면 지난 알림보다 [REALERT_STEP_MINUTES] 분 이상 더
 * 밀려야 한다. 알림은 한 장을 같은 id 로 고쳐 쓴다(Android 쪽 `MorningLateWarning`).
 */
object MorningLateRisk {

    /** 일어났을 때 확률보다 이만큼(%p) 내려가면 알린다 */
    const val DROP_POINTS = 10

    /** 다음 블록에서 다시 알리려면 지난 알림보다 이만큼(분) 더 밀려야 한다 */
    const val REALERT_STEP_MINUTES = 5

    private const val MINUTE = 60_000L

    /** 지금 상태. 화면 한 줄과 알림 문구가 같은 값을 쓴다 */
    data class Assessment(
        /** 밀린 분(소수). 음수면 계획보다 앞선다 */
        val rawBehindMinutes: Double,
        /** 밀린 분(내림, 0 이상) */
        val behindMinutes: Int,
        /** 일어난 시각에 일정 시작까지 남았던 분(내림). 시작 시각을 모르면 null */
        val wakeMinutesBefore: Int?,
        /** 일어났을 때의 확률(표에서 읽음). 표나 시작 시각이 없으면 null */
        val originalProbability: Int?,
        /** 지금 확률(표에서 d 분 옮겨 읽음). 표나 시작 시각이 없으면 null */
        val currentProbability: Int?,
        /** 이만큼 밀리면 경고다(분). 경고할 근거가 없으면 null */
        val triggerMinutes: Double?,
    ) {
        val hasProbability: Boolean get() = originalProbability != null && currentProbability != null

        /** 경고선을 넘었는가(알림을 이미 보냈는지와 무관) */
        val pastThreshold: Boolean get() = triggerMinutes != null && rawBehindMinutes >= triggerMinutes
    }

    /** 알림 한 장 */
    data class Notice(val title: String, val text: String)

    /**
     * 지금 할 일. Android 쪽은 이대로 알림을 띄우거나 치우고 점검을 건다.
     *
     * @property session 알림 기록(블록 · 밀린 분)을 고친 사본. 바뀌었으면 저장한다
     * @property nextCheckAtMillis 탭이 없어도 경고선을 넘는 시각. 걸 필요가 없으면 null(지난 점검은 지운다)
     */
    data class Plan(
        val session: MorningSession,
        val notice: Notice?,
        val clearNotice: Boolean,
        val nextCheckAtMillis: Long?,
    )

    /**
     * 표 [table] 에서 시작 [minutesBefore] 분 전에 일어날 때의 확률. 표가 없으면 null.
     * 시작이 됐거나 지났으면 0, 표보다 길면 마지막 칸이다(서버 계약 `probability_table`, [AlarmTimeChoice.shownProbability] 와 같다).
     */
    fun probabilityAt(table: List<Int>?, minutesBefore: Int): Int? {
        if (table.isNullOrEmpty()) return null
        if (minutesBefore <= 0) return 0
        return table[min(minutesBefore, table.lastIndex)].coerceIn(0, 100)
    }

    /** 밀린 분(소수). 기록을 다 마쳤으면 마지막으로 마친 시각에서 멈춘다 — 그 뒤는 준비가 아니다 */
    fun rawBehindMinutes(session: MorningSession, nowMillis: Long): Double {
        val at = if (session.isComplete) session.lastMarkMillis else max(nowMillis, session.lastMarkMillis)
        val donePlanned = session.done.filter { !it.parallelizable }.sumOf { it.plannedMinutes }
        // 밀리초로 먼저 빼고 한 번만 분으로 나눈다. 경과·진행 중을 따로 분으로 나눠 빼면 정확히 10분이어야 할 값이
        // 9.999… 가 되고, 아래 floor 가 9분으로 보였다(12-02 기기 테스트가 가끔 실패해 찾았다, 표본의 약 12%).
        val runningMillis = at - session.lastMarkMillis
        val runningPlanMillis = Math.round(runningPlan(session) * MINUTE)
        val creditedRunning = min(runningMillis, runningPlanMillis)
        return (at - session.startedAtMillis - creditedRunning) / MINUTE.toDouble() - donePlanned
    }

    fun assess(session: MorningSession, nowMillis: Long): Assessment {
        val raw = rawBehindMinutes(session, nowMillis)
        val behind = floor(max(0.0, raw)).toInt()
        val wakeBefore = session.eventStartMillis?.let { Math.floorDiv(it - session.startedAtMillis, MINUTE).toInt() }
        val table = session.probabilityByMinutesBefore
        val original = wakeBefore?.let { probabilityAt(table, it) }
        val current = wakeBefore?.let { probabilityAt(table, it - behind) }
        return Assessment(
            rawBehindMinutes = raw,
            behindMinutes = behind,
            wakeMinutesBefore = wakeBefore,
            originalProbability = original,
            currentProbability = current,
            triggerMinutes = triggerMinutes(session, table, wakeBefore, original),
        )
    }

    /**
     * 지금 할 일을 정한다. 블록을 마치거나 · 되돌리거나 · 점검 시각이 되거나 · 화면을 열 때마다 부른다.
     * 같은 상태로 여러 번 불러도 알림은 한 번이다.
     */
    fun plan(session: MorningSession, nowMillis: Long): Plan {
        // 다 마쳤으면 경고는 쓸모가 없다. 남은 알림도 치운다.
        if (session.isComplete) return Plan(session, notice = null, clearNotice = true, nextCheckAtMillis = null)

        val a = assess(session, nowMillis)
        val trigger = effectiveTrigger(session, a.triggerMinutes)
        val current = session.current
        if (trigger != null && current != null && a.rawBehindMinutes >= trigger) {
            val warned = session.copy(lateWarnedBlockId = current.blockId, lateWarnedBehindMinutes = a.behindMinutes)
            return Plan(warned, notice(a), clearNotice = false, nextCheckAtMillis = null)
        }

        // 블록을 일찍 끝내 경고선 아래로 돌아왔으면 남은 알림을 치운다. 지금 블록에서는 다시 알리지 않는다.
        val recovered = !a.pastThreshold && session.lateWarnedBehindMinutes != null
        val next = if (recovered) session.copy(lateWarnedBehindMinutes = null) else session
        return Plan(
            session = next,
            notice = null,
            clearNotice = recovered,
            nextCheckAtMillis = nextCheckAtMillis(next, nowMillis, effectiveTrigger(next, a.triggerMinutes)),
        )
    }

    /** 화면의 첫 줄. 1분도 안 밀렸으면 null — 줄을 그리지 않는다 */
    fun headline(a: Assessment): String? =
        if (a.behindMinutes < 1) null else "준비가 계획보다 ${a.behindMinutes}분 밀렸어요"

    /** 화면의 둘째 줄(확률). 표가 없으면 null — 숫자를 지어내지 않는다 */
    fun probabilityLine(a: Assessment): String? {
        if (a.behindMinutes < 1) return null
        val original = a.originalProbability ?: return null
        val current = a.currentProbability ?: return null
        return if (current < original) {
            "정시 도착 확률이 ${current}%로 내려갔어요 (일어났을 때 ${original}%)"
        } else {
            "정시 도착 확률은 아직 ${current}%예요"
        }
    }

    fun notice(a: Assessment): Notice = Notice(
        title = "준비가 ${a.behindMinutes}분 밀렸어요",
        text = if (a.hasProbability) {
            "지금 정시 도착 확률 ${a.currentProbability}% · 일어났을 때 ${a.originalProbability}%"
        } else {
            "이대로면 계획한 출발 시각보다 늦어요"
        },
    )

    // --- 내부 -------------------------------------------------------------

    /** 지금 하는 블록에서 계획으로 인정하는 분. 병렬 블록이거나 다 마쳤으면 0 */
    private fun runningPlan(session: MorningSession): Double =
        session.current?.takeIf { !it.parallelizable }?.plannedMinutes ?: 0.0

    /**
     * 이만큼 밀리면 경고다(분).
     * - 표가 있으면: 일어났을 때 확률보다 [DROP_POINTS] 이상 낮아지는 가장 작은 밀림.
     * - 표가 없으면: 계획한 출발 시각을 넘기게 되는 밀림(일어났을 때의 순 여유). 1분은 넘어야 한다.
     * - 둘 다 모르면 null.
     */
    private fun triggerMinutes(session: MorningSession, table: List<Int>?, wakeBefore: Int?, original: Int?): Double? {
        if (wakeBefore != null && original != null) {
            val floorProbability = original - DROP_POINTS
            if (floorProbability < 0) return null
            for (k in 1..max(1, wakeBefore)) {
                val p = probabilityAt(table, wakeBefore - k) ?: return null
                if (p <= floorProbability) return k.toDouble()
            }
            return null
        }
        val departBy = session.departByMillis ?: return null
        val totalPlanned = session.blocks.filter { !it.parallelizable }.sumOf { it.plannedMinutes }
        val slackAtWake = (departBy - session.startedAtMillis) / MINUTE.toDouble() - totalPlanned
        return max(1.0, slackAtWake)
    }

    /** 반복하지 않기를 더한 경고선. 지금 블록에서 이미 알렸으면 null */
    private fun effectiveTrigger(session: MorningSession, trigger: Double?): Double? {
        trigger ?: return null
        val warnedBlock = session.lateWarnedBlockId ?: return trigger
        val current = session.current ?: return null
        if (warnedBlock == current.blockId) return null
        val warnedBehind = session.lateWarnedBehindMinutes ?: return trigger
        return max(trigger, (warnedBehind + REALERT_STEP_MINUTES).toDouble())
    }

    /**
     * 탭이 없어도 밀림이 [trigger] 에 닿는 시각. 지금 블록이 계획 소요를 넘긴 뒤부터 1분에 1분씩 밀린다.
     * 이미 닿았거나 · 경고선이 없거나 · 일정 시작 뒤면 null.
     */
    private fun nextCheckAtMillis(session: MorningSession, nowMillis: Long, trigger: Double?): Long? {
        trigger ?: return null
        if (session.current == null) return null
        if (rawBehindMinutes(session, nowMillis) >= trigger) return null
        val donePlanned = session.done.filter { !it.parallelizable }.sumOf { it.plannedMinutes }
        val base = (session.lastMarkMillis - session.startedAtMillis) / MINUTE.toDouble() - donePlanned
        val minutesAfterMark = runningPlan(session) + trigger - base
        // 1초 늦게 깬다. 딱 그 시각에 깨면 반올림으로 경고선 바로 앞이라 아무것도 안 하고 다시 걸 수 있다.
        val at = session.lastMarkMillis + ceil(minutesAfterMark * MINUTE).toLong() + 1_000L
        if (at <= nowMillis) return null
        if (session.eventStartMillis != null && at > session.eventStartMillis) return null
        if (at - session.startedAtMillis > MorningSession.STALE_AFTER_MILLIS) return null
        return at
    }
}
