package com.swpp.wakeup.alarm

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import com.swpp.wakeup.data.remote.AlarmLogInput
import com.swpp.wakeup.domain.model.AlarmSchedule
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * 정확 알람 등록·해제.
 *
 * **`setAlarmClock` 을 쓴다.** `setExact` 는 Doze 에서 밀릴 수 있고
 * `setExactAndAllowWhileIdle` 는 9분 간격 제한이 있다. `setAlarmClock` 은
 * 시스템이 "사용자가 기다리는 알람" 으로 취급해 Doze 를 뚫고, 상태바에
 * 다음 알람 아이콘을 띄워 준다 — 사용자가 등록됐는지 눈으로 확인할 수 있다.
 * 이 앱은 알람이 한 번 안 울리면 존재 이유가 없으므로 가장 강한 API 를 쓴다.
 *
 * `USE_EXACT_ALARM` 을 매니페스트에 선언했고 설치 시 부여되므로 런타임 요청이
 * 필요 없다. 알람이 주 기능인 앱만 이 권한을 쓸 수 있다.
 */
class AlarmScheduler(private val context: Context) {

    private val manager = context.getSystemService(AlarmManager::class.java)
    private val store = ScheduledAlarmStore(context)

    /**
     * 서버에서 받은 계획으로 등록 상태를 맞춘다.
     *
     * 목록을 그대로 반영한다 — 사라진 일정의 알람은 해제하고, 시각이 바뀐
     * 알람은 새 시각으로 다시 등록한다. 서버가 진실의 근원이므로 로컬에서
     * 병합하지 않고 갈아 끼운다.
     *
     * **이미 지난 알람은 등록하지 않는다.** 등록하면 즉시 울린다.
     */
    fun sync(schedules: List<AlarmSchedule>) {
        val now = System.currentTimeMillis()

        // 이전에 등록한 것을 먼저 해제한다. eventId 가 PendingIntent 의
        // requestCode 라서 정확히 같은 알람만 지워진다.
        val before = store.all()
        before.forEach { cancelPendingIntent(it.eventId) }

        // 미룬 알람은 서버 시각이 지났어도 지킨다([AlarmSyncPlan]).
        val upcoming = AlarmSyncPlan.upcoming(before, schedules, now, HORIZON_MILLIS, MAX_REGISTERED)
        upcoming.filter { u -> schedules.none { it.eventId == u.eventId && it.alarmAtMillis == u.alarmAtMillis } }
            .forEach { Log.i(TAG, "미룬 알람 유지: 일정 ${it.eventId} → ${it.alarmLabel}") }

        // 갈아 끼우면 지난 알람이 사본에서 사라진다. 울리지 않은 것은 먼저 옮겨 둔다.
        rememberMissed(dropped = before, upcoming = upcoming, nowMillis = now)
        store.replaceAll(upcoming)
        upcoming.forEach { register(it) }
        syncProposalDeadlines(before, upcoming, now)
        syncLate(schedules, upcoming, now)

        // Partly AI-generated (Claude) — 등록 시각이 새로 생기거나 바뀐 일정만 기록한다
        // (db-schema.md A3 `scheduled`). 같은 시각으로 다시 등록한 것은 남기지 않는다.
        AlarmLogQueue(context).recordAll(
            changedRegistrations(before, upcoming).map {
                alarmLogOf(AlarmLogInput.KIND_SCHEDULED, it, nowMillis = now)
            }
        )

        Log.i(
            TAG,
            "알람 동기화: 후보 ${schedules.size}건 → 등록 ${upcoming.size}건" +
                (upcoming.firstOrNull()?.let { " (가장 이른 것 ${it.alarmLabel})" } ?: ""),
        )
    }

    /**
     * 미루기. 지금부터 [minutes] 분 뒤로 다시 등록한다.
     *
     * **표시 라벨도 함께 고친다.** `alarmLabel` 은 계획을 받을 때 만들어 둔
     * 문자열이라 시각만 바꾸면 화면과 로그가 원래 시각을 그대로 보여준다 —
     * 11:10 으로 미뤘는데 화면에 11:04 가 뜨는 것을 에뮬레이터에서 확인했다.
     */
    fun snooze(schedule: AlarmSchedule, minutes: Int) {
        val at = snoozeAtMillis(System.currentTimeMillis(), minutes)
        val (label, meridiem) = alarmClockLabel(at)

        // Partly AI-generated (Claude) — 계획의 알람 시각은 기록용으로 남긴다(AlarmSchedule.snoozedTo).
        val next = schedule.snoozedTo(
            atMillis = at,
            label = label,
            meridiem = meridiem,
        )
        store.upsert(next)
        register(next)
        Log.i(TAG, "알람 미루기: 일정 ${next.eventId} → ${minutes}분 뒤 (${next.alarmLabel})")

        // Partly AI-generated (Claude) — 미룬 알람이 늦음 알람과 같은 분이거나 뒤면 늦음 알람을 거둔다. 미룬 알람이
        // "지금 나가도 늦을 수 있어요" 를 달고 울린다([LateAlarmPlan] 규칙 4). 같은 분에 둘이 울리지 않는다.
        store.findLate(next.eventId)?.takeUnless { LateAlarmPlan.keepAfterSnooze(it, next) }?.let {
            cancelLatePendingIntent(it.eventId)
            store.removeLate(it.eventId)
            Log.i(TAG, "미룬 알람이 늦음 알람(${it.alarmLabel})을 넘어서 합친다: 일정 ${it.eventId}")
        }
    }

    /**
     * 재부팅·앱 교체·시간대 변경 후 다시 등록한다.
     *
     * 저장소만 읽고 네트워크를 쓰지 않는다. 부팅 직후에는 네트워크가 없고
     * 토큰이 만료됐을 수도 있다.
     */
    fun restoreAll(): Int {
        val now = System.currentTimeMillis()
        val (alive, expired) = store.all().partition { it.alarmAtMillis > now }

        // 지난 알람은 버린다. 남겨 두면 다음 복원에서 또 검사 대상이 된다.
        // 꺼진 동안 지나가 울리지 않은 알람은 먼저 놓친 알람으로 옮겨 둔다.
        if (expired.isNotEmpty()) {
            rememberMissed(dropped = expired, upcoming = alive, nowMillis = now)
            store.replaceAll(alive)
        }

        alive.forEach { register(it) }
        syncProposalDeadlines(emptyList(), alive, now)

        // Partly AI-generated (Claude) — 늦음 알람도 다시 건다. 꺼진 동안 지난 것은 버린다(지난 "늦어요" 는 쓸모가 없다).
        val (lateAlive, lateExpired) = store.lateAll().partition { it.alarmAtMillis > now }
        if (lateExpired.isNotEmpty()) store.replaceLate(lateAlive)
        lateAlive.forEach { registerLate(it) }

        Log.i(TAG, "알람 복원: ${alive.size}건 (만료 ${expired.size}건 버림), 늦음 알람 ${lateAlive.size}건")
        return alive.size
    }

    // Partly AI-generated (Claude)
    /**
     * 사본에 있는 앞으로의 알람을 다시 건다. **사본은 고치지 않는다.**
     *
     * 앱 프로세스가 뜰 때마다 부른다([com.swpp.wakeup.JitApplication]). 강제 중지는
     * 시스템에 걸린 알람을 지우지만 디스크 사본은 남기고, 강제 중지 뒤에는
     * [BootReceiver] 도 오지 않는다. 사용자가 앱을 여는 순간이 다시 걸 첫 기회인데,
     * 서버 동기화를 기다리면 오프라인일 때 끝내 안 걸린다.
     *
     * [restoreAll] 을 쓰지 않는 이유 — 그쪽은 지난 알람을 사본에서 지운다. 프로세스가
     * **알람 발화로** 뜬 경우 [AlarmReceiver] 보다 이것이 먼저 돌고, 그 순간 막
     * 울리려는 알람은 이미 "지난 알람" 이다. 지우면 수신기가 사본을 못 찾아 알람을
     * 버린다.
     *
     * 같은 일정은 같은 PendingIntent 라서 이미 걸린 알람을 다시 걸어도 덮어쓸 뿐이다.
     */
    fun rearm(): Int {
        val now = System.currentTimeMillis()
        val alive = store.all().filter { it.alarmAtMillis > now }
        alive.forEach { register(it) }
        syncProposalDeadlines(emptyList(), alive, now)
        // 늦음 알람도 같은 이유로 사본을 고치지 않고 다시 건다. (Partly AI-generated (Claude))
        store.lateAll().filter { it.alarmAtMillis > now }.forEach { registerLate(it) }
        Log.i(TAG, "앱 시작 재등록: ${alive.size}건")
        return alive.size
    }

    /**
     * 울리지 않고 지나갔고 아직 출발 전인 알람. 홈이 "알람이 안 울렸어요" 를 띄운다.
     *
     * 판단은 [MissedAlarms] 에 있다. 아직 사본에 남은 것과 동기화가 옮겨 둔 것을
     * 함께 본다. 마감이 지난 것은 이참에 정리한다.
     */
    fun missed(): List<AlarmSchedule> {
        val now = System.currentTimeMillis()
        val current = store.all()
        val kept = store.missedCopies()
        val result = MissedAlarms.select(
            candidates = current + kept,
            handled = store.handledKeys(),
            upcomingEventIds = current.filter { it.alarmAtMillis > now }.map { it.eventId }.toSet(),
            nowMillis = now,
        )
        val stillKept = kept.filter { k -> result.any { MissedAlarms.key(it) == MissedAlarms.key(k) } }
        if (stillKept.size != kept.size) store.replaceMissed(stillKept)
        return result
    }

    /** 놓친 알람 안내를 처리했다. 추적을 시작했든 닫았든 다시 띄우지 않는다. */
    fun acknowledgeMissed(schedule: AlarmSchedule) {
        store.markHandled(schedule)
        store.replaceMissed(store.missedCopies().filterNot { it.eventId == schedule.eventId })
    }

    /**
     * 사본에서 빠질 알람 중 울리지 않은 것을 놓친 알람으로 옮긴다.
     *
     * 이전에 옮겨 둔 것도 다시 걸러 함께 쓴다 — 마감이 지났거나 새로 등록된
     * 일정의 것은 여기서 빠진다.
     */
    private fun rememberMissed(
        dropped: List<AlarmSchedule>,
        upcoming: List<AlarmSchedule>,
        nowMillis: Long,
    ) {
        val kept = store.missedCopies()
        val next = MissedAlarms.select(
            candidates = kept + dropped,
            handled = store.handledKeys(),
            upcomingEventIds = upcoming.map { it.eventId }.toSet(),
            nowMillis = nowMillis,
        )
        if (next != kept) store.replaceMissed(next)
        (next - kept.toSet()).forEach {
            Log.w(TAG, "울리지 않은 알람: 일정 ${it.eventId} ${it.alarmLabel}")
        }
    }

    fun cancel(eventId: Long) {
        cancelPendingIntent(eventId)
        store.remove(eventId)
        // 그 일정의 늦음 알람도 푼다. "안 감" 이면 지금 나가도 늦다고 울릴 일이 없다. (Partly AI-generated (Claude))
        cancelLatePendingIntent(eventId)
        store.removeLate(eventId)
    }

    // Partly AI-generated (Claude)
    /**
     * 그 일정의 늦음 알람을 끝낸다. 출발 · 도착을 봤을 때([LateAlarms.settle])와 늦음 알람이 울렸을 때 부른다.
     * 동기화가 마지막 출발 시각을 다시 보내도 걸지 않는다(일정마다 한 번).
     */
    fun settleLate(eventId: Long) {
        cancelLatePendingIntent(eventId)
        store.removeLate(eventId)
        store.settleLate(eventId)
    }

    /** 걸어 둔 늦음 알람. 울릴 시각 오름차순 */
    fun registeredLate(): List<AlarmSchedule> {
        val now = System.currentTimeMillis()
        return store.lateAll().filter { it.alarmAtMillis > now }
    }

    // Partly AI-generated (Claude)
    /**
     * 한 일정의 알람을 끝낸다. "안 감" 표시에서 부른다.
     *
     * 등록을 풀고, 놓친 알람 사본도 처리한 것으로 둔다 — 안 가는 일정을 두고 "알람이
     * 울리지 않았어요" 를 띄우면 안 된다. 서버 목록을 다시 받지 못해도 울리지 않는다.
     */
    fun cancelEvent(eventId: Long) {
        cancel(eventId)
        val missed = store.missedCopies()
        missed.filter { it.eventId == eventId }.forEach { store.markHandled(it) }
        store.replaceMissed(missed.filterNot { it.eventId == eventId })
    }

    /**
     * 등록된 알람 전부 해제. **로그아웃에서 부른다.**
     *
     * 사본만 지우고 `PendingIntent` 를 남기면 **로그아웃한 계정의 알람이 그대로
     * 울린다.** 그때는 사본이 없으니 앱이 그 알람이 무엇인지 설명할 수도 없다.
     *
     * @return 해제한 건수
     */
    fun cancelAll(): Int {
        val scheduled = store.all()
        scheduled.forEach { cancelPendingIntent(it.eventId) }
        store.replaceAll(emptyList())
        store.lateAll().forEach { cancelLatePendingIntent(it.eventId) }
        store.replaceLate(emptyList())
        Log.i(TAG, "알람 전체 해제: ${scheduled.size}건")
        return scheduled.size
    }

    /**
     * 지금 등록된 알람. 알람 시각 오름차순.
     *
     * 홈 화면이 "몇 개 등록됐고 다음이 언제인지" 를 보여줄 때 쓴다. 실기기에서
     * 알람이 실제로 걸렸는지 확인할 창구가 이것과 상태바 아이콘뿐이다.
     */
    fun registered(): List<AlarmSchedule> {
        val now = System.currentTimeMillis()
        return store.all().filter { it.alarmAtMillis > now }
    }

    // Partly AI-generated (Claude)
    /**
     * "바꿀까요" 제안의 마감([AlarmSchedule.proposalAnswerByMillis])이 됐다(BE-H3d, 서버 계약 6절). 답이 없었으니
     * 기기가 정한다 — **더 이른 쪽**으로 다시 걸되, 이미 지났거나 1분도 안 남았으면 지금 시각을 지킨다
     * ([AlarmProposalRule.settledAlarm]). 서버에 알리지 않는다 — 서버도 다음에 읽을 때 같은 결론이다.
     * 바꿨으면 그 사본을, 아니면 null 을 돌려준다. 제안은 사본에서 지운다(다시 정하지 않는다).
     */
    fun settleProposal(eventId: Long, nowMillis: Long = System.currentTimeMillis()): AlarmSchedule? {
        val current = store.find(eventId) ?: return null
        val proposed = current.proposedAlarmAtMillis ?: return null
        val cleared = current.copy(proposedAlarmAtMillis = null, proposalAnswerByMillis = null)
        val at = com.swpp.wakeup.domain.model.AlarmProposalRule.settledAlarm(current.alarmAtMillis, proposed, nowMillis)
        if (at == current.alarmAtMillis) {
            store.upsert(cleared)
            Log.i(TAG, "제안 마감: 일정 $eventId 는 지금 시각을 지킨다 (${current.alarmLabel})")
            return null
        }
        val (label, meridiem) = alarmClockLabel(at)
        val next = cleared.copy(
            alarmAtMillis = at,
            alarmLabel = label,
            meridiem = meridiem,
        )
        cancelPendingIntent(eventId)
        store.upsert(next)
        register(next)
        Log.i(TAG, "제안 마감: 일정 $eventId 알람을 ${next.alarmLabel} 로 다시 걸었다")
        return next
    }

    // --- 내부 -------------------------------------------------------------

    // Partly AI-generated (Claude)
    /**
     * 늦음 알람을 서버 계획으로 다시 맞춘다([LateAlarmPlan.toArm]). 기상 알람처럼 전부 풀고 다시 건다.
     * 서버 목록에는 기상 알람이 이미 울린 일정도 들어 있다 — 늦음 알람은 대개 그 뒤에 울린다.
     */
    private fun syncLate(schedules: List<AlarmSchedule>, upcoming: List<AlarmSchedule>, nowMillis: Long) {
        store.lateAll().forEach { cancelLatePendingIntent(it.eventId) }
        val late = LateAlarmPlan.toArm(
            schedules = schedules,
            upcomingWake = upcoming,
            settledEventIds = store.lateSettledIds(nowMillis),
            nowMillis = nowMillis,
            horizonMillis = HORIZON_MILLIS,
            max = MAX_REGISTERED,
        )
        store.replaceLate(late)
        late.forEach { registerLate(it) }
        late.firstOrNull()?.let { Log.i(TAG, "늦음 알람 ${late.size}건 (가장 이른 것 일정 ${it.eventId} ${it.alarmLabel})") }
    }

    /**
     * 늦음 알람 등록. 기상 알람처럼 `setAlarmClock` 이다 — Doze 를 뚫고, 수신기가 알람 서비스를 띄울 수 있다(정확 알람의
     * 포그라운드 서비스 시작 예외). 상태바의 다음 알람에도 보인다.
     */
    private fun registerLate(schedule: AlarmSchedule) {
        val am = manager ?: return
        val show = PendingIntent.getActivity(
            context,
            AlarmRequestCodes.lateShow(schedule.eventId),
            Intent(context, com.swpp.wakeup.MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        runCatching {
            am.setAlarmClock(AlarmManager.AlarmClockInfo(schedule.alarmAtMillis, show), lateFirePendingIntent(schedule.eventId))
        }.onFailure { Log.w(TAG, "늦음 알람을 걸지 못했다: 일정 ${schedule.eventId}", it) }
    }

    private fun cancelLatePendingIntent(eventId: Long) {
        manager?.cancel(lateFirePendingIntent(eventId))
    }

    /** 늦음 알람 발화용. 기상 알람과 requestCode 구간 · data URI 가 달라 서로 덮거나 지우지 않는다 */
    private fun lateFirePendingIntent(eventId: Long): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            AlarmRequestCodes.late(eventId),
            Intent(context, AlarmReceiver::class.java).apply {
                action = AlarmReceiver.ACTION_FIRE
                putExtra(AlarmReceiver.EXTRA_EVENT_ID, eventId)
                putExtra(AlarmReceiver.EXTRA_LATE, true)
                data = android.net.Uri.parse(AlarmRequestCodes.lateUri(eventId))
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    /** 답을 기다리는 제안마다 마감에 깨어나는 작업을 건다. 이전 것은 지운다(제안이 사라졌거나 답했으면 다시 걸지 않음) */
    private fun syncProposalDeadlines(before: List<AlarmSchedule>, upcoming: List<AlarmSchedule>, nowMillis: Long) {
        val am = manager ?: return
        (before + upcoming).map { it.eventId }.distinct().forEach { am.cancel(deadlinePendingIntent(it)) }
        proposalDeadlinesToArm(upcoming, nowMillis).forEach { (s, at) ->
            runCatching { am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, deadlinePendingIntent(s.eventId)) }
                .onFailure { Log.w(TAG, "제안 마감 작업을 걸지 못했다: 일정 ${s.eventId}", it) }
        }
    }

    private fun deadlinePendingIntent(eventId: Long): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            AlarmRequestCodes.deadline(eventId),
            Intent(context, ProposalDeadlineReceiver::class.java).apply {
                putExtra(AlarmReceiver.EXTRA_EVENT_ID, eventId)
                data = android.net.Uri.parse(AlarmRequestCodes.deadlineUri(eventId))
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    private fun register(schedule: AlarmSchedule) {
        val am = manager ?: run {
            Log.e(TAG, "AlarmManager 를 얻을 수 없다")
            return
        }

        val operation = firePendingIntent(schedule.eventId)

        // showIntent 는 사용자가 상태바의 알람 아이콘을 눌렀을 때 열리는 화면이다.
        val show = PendingIntent.getActivity(
            context,
            AlarmRequestCodes.show(schedule.eventId),
            Intent(context, com.swpp.wakeup.MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        am.setAlarmClock(
            AlarmManager.AlarmClockInfo(schedule.alarmAtMillis, show),
            operation,
        )
    }

    private fun cancelPendingIntent(eventId: Long) {
        manager?.cancel(firePendingIntent(eventId))
    }

    /**
     * 발화용 PendingIntent.
     *
     * `requestCode` 를 `eventId` 로 쓴다. 같은 일정은 항상 같은 PendingIntent 로
     * 해석되어야 재등록이 덮어쓰기가 되고 해제가 정확히 그 알람만 지운다.
     */
    private fun firePendingIntent(eventId: Long): PendingIntent =
        PendingIntent.getBroadcast(
            context,
            AlarmRequestCodes.fire(eventId),
            Intent(context, AlarmReceiver::class.java).apply {
                action = AlarmReceiver.ACTION_FIRE
                putExtra(AlarmReceiver.EXTRA_EVENT_ID, eventId)
                // Intent 동등성은 extras 를 보지 않는다. data 를 달리 둬야
                // 일정별로 다른 PendingIntent 가 된다.
                data = android.net.Uri.parse(AlarmRequestCodes.fireUri(eventId))
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

    private companion object {
        const val TAG = "AlarmScheduler"

        /**
         * 등록 상한. 알람은 시스템 자원이고 한 사용자가 수백 개를 잡을 이유가
         * 없다. 다가오는 것부터 채우고 나머지는 다음 동기화에서 들어온다.
         */
        const val MAX_REGISTERED = 20

        /** 7일. 그보다 먼 알람은 어차피 그전에 다시 동기화된다. */
        const val HORIZON_MILLIS = 7L * 24 * 60 * 60 * 1000
    }
}

// Partly AI-generated (Claude) — 아래는 AlarmScheduler 에서 Android 없이 판단하는 부분을 떼어 낸 것이다.
// 값만 다루므로 JVM 테스트(AlarmSchedulerLogicTest)로 고정한다. 동작은 그대로다.

/**
 * PendingIntent 의 requestCode 와 data URI.
 *
 * 같은 일정은 항상 같은 값이어야 재등록이 덮어쓰기가 되고 해제가 정확히 그 알람만 지운다.
 * 세 용도(발화 · 상태바 표시 · 제안 마감)의 구간이 겹치면 한쪽을 해제할 때 다른 쪽이 지워진다.
 */
internal object AlarmRequestCodes {
    /** showIntent 의 requestCode 가 발화용과 겹치지 않게 띄운다. */
    const val SHOW_OFFSET = 1_000_000

    /** 제안 마감 작업의 requestCode 구간. 알람 · 표시와 겹치지 않게 */
    const val DEADLINE_OFFSET = 4_000_000

    /** 늦음 알람 발화 · 표시의 requestCode 구간(Partly AI-generated (Claude)) */
    const val LATE_OFFSET = 2_000_000
    const val LATE_SHOW_OFFSET = 3_000_000

    fun fire(eventId: Long): Int = eventId.toInt()
    fun show(eventId: Long): Int = SHOW_OFFSET + eventId.toInt()
    fun deadline(eventId: Long): Int = DEADLINE_OFFSET + eventId.toInt()
    fun late(eventId: Long): Int = LATE_OFFSET + eventId.toInt()
    fun lateShow(eventId: Long): Int = LATE_SHOW_OFFSET + eventId.toInt()

    /** Intent 동등성은 extras 를 보지 않는다. data 를 달리 둬야 일정별로 다른 PendingIntent 가 된다. */
    fun fireUri(eventId: Long): String = "jit://alarm/$eventId"
    fun deadlineUri(eventId: Long): String = "jit://proposal/$eventId"
    fun lateUri(eventId: Long): String = "jit://late/$eventId"
}

/** 알람 숫자(12시간제). "AM"/"PM" 코드와 짝이고, 화면에서는 ClockText 로 낸다. `EventRepository` 의 형식과 같아야 한다. */
private val ALARM_LABEL_FORMAT: DateTimeFormatter = DateTimeFormatter.ofPattern("h:mm")

/**
 * 다시 건 알람의 표시 라벨과 오전/오후 코드. 미루기·제안 마감이 시각을 바꿀 때 함께 고친다 —
 * 라벨은 계획을 받을 때 만든 문자열이라 시각만 바꾸면 화면이 원래 시각을 보여준다.
 */
internal fun alarmClockLabel(atMillis: Long, zone: ZoneId = ZoneId.systemDefault()): Pair<String, String> {
    val local = Instant.ofEpochMilli(atMillis).atZone(zone)
    return local.format(ALARM_LABEL_FORMAT) to (if (local.hour < 12) "AM" else "PM")
}

/** 미루기로 다시 울릴 시각. 지금부터 [minutes] 분 뒤. */
internal fun snoozeAtMillis(nowMillis: Long, minutes: Int): Long = nowMillis + minutes * 60_000L

/**
 * 마감 작업을 걸 제안과 그 시각. 답을 기다리는 제안(제안 시각이 있고 마감이 아직 안 지남)만 고른다 —
 * 제안이 사라졌거나 이미 지난 마감은 다시 걸지 않는다.
 */
internal fun proposalDeadlinesToArm(
    upcoming: List<AlarmSchedule>,
    nowMillis: Long,
): List<Pair<AlarmSchedule, Long>> = upcoming.mapNotNull { s ->
    val at = s.proposalAnswerByMillis ?: return@mapNotNull null
    if (s.proposedAlarmAtMillis == null || at <= nowMillis) null else s to at
}
