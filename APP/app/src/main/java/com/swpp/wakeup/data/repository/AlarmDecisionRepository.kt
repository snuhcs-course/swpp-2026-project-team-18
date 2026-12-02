package com.swpp.wakeup.data.repository

import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.domain.model.RiskOptionsView

/**
 * 알람 시각 시트가 필요한 읽기·쓰기 계약. 저장 성공 후 홈·기기 동기화는 호스트가 연결한다.
 * 쓰기의 `scope` 는 반복 회차의 "이 일정만 / 이후 일정 모두"다. null · [EventScope.THIS] 는 그 회차만이다.
 */
interface AlarmDecisionRepository {
    suspend fun plan(eventId: Long): EventRepository.Result<AlarmPlanView>
    suspend fun options(eventId: Long): EventRepository.Result<RiskOptionsView>
    suspend fun choose(eventId: Long, tau: Double, scope: EventScope? = null): EventRepository.Result<AlarmPlanView>
    suspend fun custom(eventId: Long, alarmAt: String, scope: EventScope? = null): EventRepository.Result<AlarmPlanView>
    suspend fun revert(eventId: Long, scope: EventScope? = null): EventRepository.Result<AlarmPlanView>
}

class EventAlarmDecisionRepository(private val events: EventRepository) : AlarmDecisionRepository {
    override suspend fun plan(eventId: Long) = events.loadPlan(eventId, allowCached = false)
    override suspend fun options(eventId: Long) = events.loadRiskOptions(eventId)
    override suspend fun choose(eventId: Long, tau: Double, scope: EventScope?) = events.saveRiskOption(eventId, tau, scope)
    override suspend fun custom(eventId: Long, alarmAt: String, scope: EventScope?) = events.setUserAlarm(eventId, alarmAt, scope)
    override suspend fun revert(eventId: Long, scope: EventScope?) = events.clearUserAlarm(eventId, scope)
}
