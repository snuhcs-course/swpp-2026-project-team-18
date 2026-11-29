package com.swpp.wakeup.ui.home

import com.swpp.wakeup.domain.model.UpcomingEvent

/**
 * 알람을 확인한 직후 홈이 들고 있는 "다음 알람" 을 고친다(P21).
 *
 * 서버가 `alarm_confirmed=true` 를 돌려줘도 홈은 목록을 다시 받기 전까지 예전 값을 들고 있어서
 * [이 알람 확인] 버튼이 그대로 남았다(11-29 에뮬레이터에서 확인). 버튼은 [UpcomingEvent.alarmConfirmed]
 * 가 `false` 일 때만 보이므로, 같은 일정이면 바로 `true` 로 바꾼다. 목록 전체는 조용한 새로고침이 맞춘다.
 */
// Partly AI-generated (Claude)
internal object ConfirmedAlarm {
    fun mark(next: UpcomingEvent?, eventId: Long): UpcomingEvent? =
        if (next != null && next.id == eventId) next.copy(alarmConfirmed = true) else next
}
