package com.swpp.wakeup.integration

import androidx.compose.ui.test.assertIsDisplayed

import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.swpp.wakeup.data.remote.EventDto
import com.swpp.wakeup.data.repository.EventRepository
import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.testing.FakeEventsApi
import com.swpp.wakeup.testing.FakeProfileApi
import com.swpp.wakeup.testing.fromJson
import com.swpp.wakeup.testing.ok
import com.swpp.wakeup.ui.alarm.AlarmDecisionScreen
import com.swpp.wakeup.ui.theme.JitTheme
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 알람 결정 화면(Figma ④) — 서버 응답 JSON → 저장소 매핑 → 화면.
 *
 * 화면 데이터를 생성자로 만들지 않고 **서버 응답을 저장소에 통과시켜** 만든다.
 * 그래야 필드 이름(`@SerializedName`)·매핑·화면이 한 번에 검증되고, 뷰 모델에
 * 필드가 늘어나도 이 테스트가 같이 고쳐질 필요가 없다.
 *
 * ## 이 테스트가 지키는 것
 *
 * - **근거를 함께 보여준다.** "7:00" 만 주면 믿을 이유가 없다. 준비·이동·버퍼와
 *   합계가 화면에 있어야 한다.
 * - 집에서 출발하지 않는 일정은 준비 줄을 그리지 않는다. 0분 줄은 "준비를 순식간에
 *   한다" 로 읽힌다.
 * - 계산되지 않은 알람은 이유를 말하고, 위험 바꾸기 같은 계산된 알람용
 *   버튼을 내놓지 않는다. 삭제는 어느 상태에서나 할 수 있다.
 * - 버튼이 맞는 동작으로 이어진다. "다시 계산" 은 없다(서버가 자동으로 다시 계산한다).
 */
@RunWith(AndroidJUnit4::class)
class AlarmDecisionScreenTest {

    @get:Rule
    val compose = createComposeRule()

    private val zone = ZoneId.systemDefault()

    /** 내일 09:00(기기 시간대). 화면은 기기 시간대로 그린다. */
    private val start: ZonedDateTime =
        ZonedDateTime.now(zone).plusDays(1).withHour(9).withMinute(0).withSecond(0).withNano(0)

    private fun eventJson(plan: String) =
        """{"id":1,"title":"1교시 수업","start_at":"${start.toOffsetDateTime()}","source":"manual",
            "place":{"id":1,"name":"서울대","address":"관악로 1","lat":37.46,"lng":126.95},
            "alarm_enabled":true,"alarm_on":true,"alarm_plan":$plan}"""

    private val computedPlan =
        """{"status":"ok","alarm_at":"${start.minusHours(2).toOffsetDateTime()}",
            "prep_minutes":30,"travel_minutes":40,"buffer_minutes":10,"total_minutes":80,
            "travel_mode":"지하철","route_summary":"2호선","tau_used":0.9,"on_time_probability":92}"""

    /** 서버 응답을 저장소에 통과시켜 화면 데이터를 만든다. */
    private fun planFrom(json: String): AlarmPlanView = runBlocking {
        val api = object : FakeEventsApi() {
            override suspend fun get(id: Long) = ok(fromJson<EventDto>(json))
        }
        val result = EventRepository(api, FakeProfileApi()).loadPlan(1)
        assertTrue("저장소가 화면 데이터를 만들어야 한다: $result", result is EventRepository.Result.Success)
        (result as EventRepository.Result.Success).data
    }

    private val calls = mutableListOf<String>()

    private fun show(plan: AlarmPlanView?, supportsConfirm: Boolean = false) {
        compose.setContent {
            JitTheme {
                AlarmDecisionScreen(
                    plan = plan,
                    onBack = { calls += "back" },
                    onChangeRisk = { calls += "risk" },
                    onEditBlocks = { calls += "blocks" },
                    onDelete = { calls += "delete" },
                    onEdit = { calls += "edit" },
                    serverSupportsConfirm = supportsConfirm,
                )
            }
        }
    }

    // ④ 다시 그림(iter4 H2-3 · H2-6, Figma `545:920`) — Partly AI-generated (Claude)

    @Test
    fun `계산된 알람은 시각과 함께 준비 이동 여유 근거를 보여준다`() {
        show(planFrom(eventJson(computedPlan)))

        compose.onNodeWithTag("plan_alarm_time").assertTextEquals("7:00")
        compose.onNodeWithText("오전").assertExists()
        compose.onNodeWithText("1교시 수업").assertExists()
        compose.onNodeWithText("서울대 · 지하철 40분").assertExists()
        compose.onNodeWithTag("plan_pill").assertTextEquals("추천")
        compose.onNodeWithTag("plan_probability").assertTextEquals("정시 도착 확률 92%")

        compose.onNodeWithText("왜 오전 7:00인가요?").performScrollTo()
        compose.onNodeWithTag("plan_metric_PREP").assertTextContains("30분")
        compose.onNodeWithTag("plan_metric_TRAVEL").assertTextContains("40분")
        compose.onNodeWithTag("plan_metric_BUFFER").assertTextContains("10분")
        // 근거 줄은 상자에서 뺐다(12-09 사용자: 상자가 위아래로 길다)
        compose.onNodeWithText("고정 · 설정한 준비 시간").assertDoesNotExist()
        // 내부 말은 이 화면에서 뺐다
        compose.onNodeWithText("적용 τ", substring = true).assertDoesNotExist()
    }

    @Test
    fun `집에서 출발하지 않는 일정은 준비 줄을 그리지 않는다`() {
        val plan = computedPlan.replace("\"status\":\"ok\"", "\"status\":\"ok\",\"prep_source\":\"not_from_home\"")

        show(planFrom(eventJson(plan)))

        compose.onNodeWithTag("plan_metric_PREP").assertDoesNotExist()
        compose.onNodeWithTag("plan_metric_TRAVEL").performScrollTo().assertTextContains("40분")
    }

    @Test
    fun `버튼은 각자의 동작으로 이어진다`() {
        show(planFrom(eventJson(computedPlan)))

        compose.onNodeWithText("다시 계산").assertDoesNotExist()
        // 시각 바꾸기는 큰 시각 옆 하나뿐이다. 바닥에 붙은 버튼 줄은 없다(알파 피드백 12-01)
        compose.onNodeWithTag("plan_actions").assertDoesNotExist()
        compose.onNodeWithTag("risk_entry").assertIsDisplayed().performClick()
        compose.onNodeWithTag("event_edit").performScrollTo().performClick()
        compose.onNodeWithTag("plan_blocks").performScrollTo().performClick()
        compose.onNodeWithTag("event_delete").performScrollTo().performClick()

        assertEquals(listOf("risk", "edit", "blocks", "delete"), calls)
    }

    @Test
    fun `확인 전 알람에도 상세 화면에 확인 버튼이 없다`() {
        val unconfirmed = computedPlan.replace("\"status\":\"ok\"", "\"status\":\"ok\",\"alarm_confirmed\":false")
        show(planFrom(eventJson(unconfirmed)), supportsConfirm = true)

        // "…에 알람이 울려요" 는 큰 시각과 같은 말이라 두지 않는다(11-17 사용자)
        compose.onNodeWithTag("plan_alarm_status").assertDoesNotExist()
        compose.onNodeWithText("오전 7:00에 알람이 울려요").assertDoesNotExist()
        compose.onNodeWithText("이 시각으로 알람 맞추기").assertDoesNotExist()
        // [이 알람 확인] 은 뺐다(12-09 사용자)
        compose.onNodeWithTag("plan_confirm_alarm").assertDoesNotExist()
        compose.onNodeWithText("이 알람 확인").assertDoesNotExist()
        compose.onNodeWithText("아직 알람을 확인하지 않았어요").assertDoesNotExist()
        assertTrue(calls.isEmpty())
    }

    @Test
    fun `확인한 알람에도 맞춰져 있다는 줄은 없다`() {
        val confirmed = computedPlan.replace("\"status\":\"ok\"", "\"status\":\"ok\",\"alarm_confirmed\":true")
        show(planFrom(eventJson(confirmed)), supportsConfirm = true)

        // 11-18 사용자: "알람이 맞춰져 있어요" 는 필요 없다
        compose.onNodeWithText("알람이 맞춰져 있어요").assertDoesNotExist()
        compose.onNodeWithTag("plan_alarm_status").assertDoesNotExist()
    }

    @Test
    fun `계산되지 않은 알람은 이유를 말하고 계산된 알람용 버튼을 숨긴다`() {
        val plan = """{"status":"no_home","status_label":"집 위치 필요","alarm_at":null}"""

        show(planFrom(eventJson(plan)), supportsConfirm = true)

        compose.onNodeWithText("집 위치 필요").assertExists()
        compose.onNodeWithText(
            "이동 시간을 구하려면 출발지가 필요해요. 홈 화면 안내에서 집 위치를 정하면 바로 계산해요"
        ).assertExists()
        compose.onNodeWithText("다시 계산").assertDoesNotExist()
        compose.onNodeWithTag("risk_entry").assertDoesNotExist()
        // 장소가 없는 일정은 고쳐야 계산된다. 일정 수정 타일은 계산 전에도 있다
        compose.onNodeWithTag("event_edit").performScrollTo().assertIsDisplayed()
        
        compose.onNodeWithTag("event_delete").performScrollTo().performClick()
        assertEquals(listOf("delete"), calls)
    }

    @Test
    fun `불러오는 중에는 제목만 두고 동작 버튼을 내놓지 않는다`() {
        show(plan = null)

        compose.onNodeWithText("알람").assertExists()
        compose.onNodeWithTag("event_delete").assertDoesNotExist()
            }
}
