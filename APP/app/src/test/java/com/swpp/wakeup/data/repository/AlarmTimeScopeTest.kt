// Partly AI-generated (Claude)
package com.swpp.wakeup.data.repository

import com.swpp.wakeup.data.remote.AlarmTimeRequest
import com.swpp.wakeup.data.remote.EventDto
import com.swpp.wakeup.data.remote.EventUpdateRequest
import com.swpp.wakeup.data.repository.EventRepository.Result
import com.swpp.wakeup.testing.FakeEventsApi
import com.swpp.wakeup.testing.FakeProfileApi
import com.swpp.wakeup.testing.fromJson
import com.swpp.wakeup.testing.httpError
import com.swpp.wakeup.testing.ok
import com.google.gson.Gson
import com.google.gson.JsonParser
import kotlinx.coroutines.test.runTest
import okio.Buffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 반복 일정의 알람 시각 범위(알파 피드백 12-01, docs/iter5/alpha-feedback-server.md §3).
 *
 * **0.22.0 서버에는 "이후 일정 모두" 를 내놓지 않는다.** 그 서버는 알람 시각의 `scope` 를 버리고 그 회차만 바꾸면서
 * 200 을 준다. 일정 수정 범위의 기준(0.21.0)과 따로 0.23.0 을 본다.
 */
class AlarmTimeScopeTest {

    private val event: EventDto = fromJson(
        """{"id":7,"title":"수업","start_at":"2030-11-29T09:00:00+09:00","source":"manual","recurrence_id":3,
            "place":{"id":1,"name":"학교","address":"","lat":37.46,"lng":126.95},
            "alarm_enabled":true,"alarm_on":true,"alarm_plan":{"status":"ok","alarm_at":"2030-11-29T07:30:00+09:00",
            "effective_alarm_at":"2030-11-29T07:30:00+09:00","prep_minutes":30,"travel_minutes":40,"tau_used":0.9}}"""
    )

    // --- 서버 버전과 선택지 -------------------------------------------------------------------------------

    @Test fun `alarm scope needs 0_23 even though edit scope started at 0_21`() {
        assertTrue(RecurrenceScope.supported("0.22.0"))
        assertFalse(RecurrenceScope.alarmSupported("0.22.0"))
        assertFalse(RecurrenceScope.alarmSupported("0.22.9"))
        assertFalse(RecurrenceScope.alarmSupported(null))
        assertFalse(RecurrenceScope.alarmSupported("dev"))
        assertTrue(RecurrenceScope.alarmSupported(RecurrenceScope.ALARM_SINCE_SERVER))
        assertTrue(RecurrenceScope.alarmSupported("0.23.0-rc1"))
        assertTrue(RecurrenceScope.alarmSupported("0.24.0"))
    }

    @Test fun `only a recurring occurrence on a supporting server is asked`() {
        assertEquals(listOf(EventScope.THIS, EventScope.FOLLOWING), RecurrenceScope.alarmChoices(true, true))
        assertEquals(emptyList<EventScope>(), RecurrenceScope.alarmChoices(recurring = false, supported = true))
        assertEquals(emptyList<EventScope>(), RecurrenceScope.alarmChoices(recurring = true, supported = false))
    }

    @Test fun `only following is put on the wire`() {
        assertEquals("following", RecurrenceScope.alarmWire(EventScope.FOLLOWING))
        assertNull(RecurrenceScope.alarmWire(EventScope.THIS))
        assertNull(RecurrenceScope.alarmWire(null))
        // "이 일정만" 은 구버전과 같은 본문이다(Gson 은 null 을 뺀다)
        assertEquals("""{"alarm_at":"2030-11-29T07:30:00+09:00"}""", Gson().toJson(AlarmTimeRequest("2030-11-29T07:30:00+09:00")))
        assertEquals(
            """{"alarm_at":"2030-11-29T07:30:00+09:00","scope":"following"}""",
            Gson().toJson(AlarmTimeRequest("2030-11-29T07:30:00+09:00", "following")),
        )
    }

    // --- 저장소가 보내는 요청 --------------------------------------------------------------------------

    @Test fun `custom time carries the chosen scope in the PUT body`() = runTest {
        val bodies = mutableListOf<AlarmTimeRequest>()
        val api = object : FakeEventsApi() {
            override suspend fun setAlarmTime(id: Long, body: AlarmTimeRequest) = ok(event).also { bodies += body }
        }
        val repository = EventRepository(api, FakeProfileApi())
        assertTrue(repository.setUserAlarm(7, "2030-11-29T07:30:00+09:00", EventScope.FOLLOWING) is Result.Success)
        assertTrue(repository.setUserAlarm(7, "2030-11-29T07:30:00+09:00", EventScope.THIS) is Result.Success)
        assertTrue(repository.setUserAlarm(7, "2030-11-29T07:30:00+09:00") is Result.Success)
        assertEquals(listOf("following", null, null), bodies.map { it.scope })
    }

    @Test fun `revert carries the chosen scope as a query`() = runTest {
        val scopes = mutableListOf<String?>()
        val api = object : FakeEventsApi() {
            override suspend fun clearAlarmTime(id: Long, scope: String?) = ok(event).also { scopes += scope }
        }
        val repository = EventRepository(api, FakeProfileApi())
        repository.clearUserAlarm(7, EventScope.FOLLOWING)
        repository.clearUserAlarm(7, EventScope.THIS)
        repository.clearUserAlarm(7)
        assertEquals(listOf("following", null, null), scopes)
    }

    @Test fun `a quick pick for following occurrences uses the edit PATCH with scope`() = runTest {
        val calls = mutableListOf<String>()
        val api = object : FakeEventsApi() {
            override suspend fun patch(id: Long, body: okhttp3.RequestBody): retrofit2.Response<EventDto> {
                calls += Buffer().also { body.writeTo(it) }.readUtf8()
                return ok(event)
            }
            override suspend fun update(id: Long, body: EventUpdateRequest): retrofit2.Response<EventDto> {
                calls += Gson().toJson(body)
                return ok(event)
            }
        }
        val repository = EventRepository(api, FakeProfileApi())
        assertTrue(repository.saveRiskOption(7, .97, EventScope.FOLLOWING) is Result.Success)
        assertTrue(repository.saveRiskOption(7, .97, EventScope.THIS) is Result.Success)
        val following = JsonParser.parseString(calls[0]).asJsonObject
        assertEquals(.97, following["tau_override"].asDouble, 1e-9)
        assertEquals("following", following["scope"].asString)
        // "이 일정만" 은 예전과 같은 본문이다
        assertEquals("""{"tau_override":0.97}""", calls[1])
    }

    @Test fun `server reasons keep their code and field for the sheet`() = runTest {
        var answer: retrofit2.Response<EventDto> = httpError(
            409,
            """{"error":{"code":"alarm_unavailable","message":"알람을 아직 계산하지 못했어요. 알람이 정해진 뒤에 다시 해 주세요.","details":{}}}""",
        )
        val api = object : FakeEventsApi() {
            override suspend fun setAlarmTime(id: Long, body: AlarmTimeRequest) = answer
            override suspend fun clearAlarmTime(id: Long, scope: String?) = answer
        }
        val repository = EventRepository(api, FakeProfileApi())
        val unavailable = repository.setUserAlarm(7, "2030-11-29T07:30:00+09:00", EventScope.FOLLOWING) as Result.Failure
        assertEquals("alarm_unavailable", unavailable.errorCode)
        assertEquals(409, unavailable.status)
        assertEquals("알람을 아직 계산하지 못했어요. 알람이 정해진 뒤에 다시 해 주세요.", unavailable.message)

        answer = httpError(
            400,
            """{"error":{"code":"invalid","message":"일정 시각이 바뀌었어요. 알람 시각을 다시 골라 주세요.","details":{"alarm_at":["일정 시각이 바뀌었어요. 알람 시각을 다시 골라 주세요."]}}}""",
        )
        val moved = repository.setUserAlarm(7, "2030-11-29T07:30:00+09:00", EventScope.FOLLOWING) as Result.Failure
        assertEquals("일정 시각이 바뀌었어요. 알람 시각을 다시 골라 주세요.", moved.fields["alarm_at"])

        answer = httpError(
            400,
            """{"error":{"code":"invalid","message":"다른 수정과 겹쳤어요. 잠시 뒤 다시 시도해 주세요.","details":{"scope":["다른 수정과 겹쳤어요. 잠시 뒤 다시 시도해 주세요."]}}}""",
        )
        val overlapped = repository.clearUserAlarm(7, EventScope.FOLLOWING) as Result.Failure
        assertEquals("다른 수정과 겹쳤어요. 잠시 뒤 다시 시도해 주세요.", overlapped.message)
        assertEquals(400, overlapped.status)
    }
}
