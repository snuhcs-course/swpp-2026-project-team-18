// Partly AI-generated (Claude)
package com.swpp.wakeup.data.repository

import com.google.gson.Gson
import com.swpp.wakeup.data.remote.PlaceSearchItem
import com.swpp.wakeup.data.remote.RouteCandidateResponse
import com.swpp.wakeup.domain.model.RouteMode
import com.swpp.wakeup.ui.events.RouteChoiceLogic
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 자동차 경로 여러 개(P29): key `car` · `car:<주요 도로>`, 카드마다 구별되는 요약 줄. */
class RouteCarAlternativesTest {

    private val gson = Gson()

    private val destination = gson.fromJson(
        """{"name":"강남역","address":"강남대로 396","lat":37.49,"lng":127.02}""",
        PlaceSearchItem::class.java,
    )

    private fun choice(json: String) =
        gson.fromJson(json, RouteCandidateResponse::class.java).toChoice(destination, origin = null)

    // 서버 `_car_candidates` 가 둘 이상일 때 detail 앞에 주요 도로를 붙인 모양 그대로
    private val threeCars = """
        {"origin":null,
         "car":[
           {"key":"car","kind":"car","mode":"자동차","minutes":24,"distance_m":11800,"fare":15200,
            "member_keys":["car","car:남부순환로>강남대로>서초대로"],
            "detail":"남부순환로, 강남대로 경유 · 택시 예상액","summary":"24분 · 11.8km · 15,200원"},
           {"key":"car:신림로>사당로>서초대로","kind":"car","mode":"자동차","minutes":27,"distance_m":12400,"fare":16100,
            "member_keys":["car:신림로>사당로>서초대로"],
            "detail":"신림로, 사당로 경유 · 택시 예상액","summary":"27분 · 12.4km · 16,100원"},
           {"key":"car:관악로>동작대로>반포대로","kind":"car","mode":"자동차","minutes":29,"distance_m":13900,"fare":17400,
            "member_keys":["car:관악로>동작대로>반포대로"],
            "detail":"관악로, 동작대로 경유 · 택시 예상액","summary":"29분 · 13.9km · 17,400원"}],
         "transit":[{"key":"transit:2호선","mode":"지하철","minutes":35,"distance_m":12000,"fare":1500}],
         "fastest_key":"car","recommended_key":"car"}
    """

    @Test
    fun `자동차 세 경로는 각자 카드이고 요약 줄이 서로 다르다`() {
        val c = choice(threeCars)
        val cars = c.optionsOf(RouteMode.CAR)

        assertEquals(
            listOf("car", "car:신림로>사당로>서초대로", "car:관악로>동작대로>반포대로"),
            cars.map { it.key },
        )
        assertTrue(cars.all { it.isCar && it.travelMode == RouteMode.CAR })
        assertEquals(
            listOf(
                "남부순환로, 강남대로 경유 · 택시 예상액 · 11.8km · 15,200원",
                "신림로, 사당로 경유 · 택시 예상액 · 12.4km · 16,100원",
                "관악로, 동작대로 경유 · 택시 예상액 · 13.9km · 17,400원",
            ),
            cars.map { it.detailLine },
        )
        // 추천 경로의 주요 도로는 member_keys 에서 읽는다
        assertEquals(listOf("남부순환로", "강남대로", "서초대로"), cars[0].carRoads)
        assertEquals(listOf("신림로", "사당로", "서초대로"), cars[1].carRoads)
        // 서버 줄이 이미 구별되므로 앱이 덧붙이지 않는다
        assertTrue(cars.all { RouteChoiceLogic.carDetail(it, cars) == null })
        assertEquals("car", c.selectedKey)
        assertNull("추천이 최단이면 이유를 달지 않는다", c.recommendedNote)
        assertEquals("15,200원", RouteChoiceLogic.fare(cars[0]))
    }

    @Test
    fun `서버 줄이 똑같으면 key 의 주요 도로를 앞에 붙여 구별한다`() {
        val twins = choice(
            """
            {"origin":null,
             "car":[
               {"key":"car","mode":"자동차","minutes":24,"distance_m":11800,"fare":15200,
                "member_keys":["car","car:남부순환로>강남대로"],"detail":"택시 예상액","summary":"24분 · 11.8km · 15,200원"},
               {"key":"car:신림로>사당로","mode":"자동차","minutes":24,"distance_m":11800,"fare":15200,
                "detail":"택시 예상액","summary":"24분 · 11.8km · 15,200원"},
               {"key":"car:관악로","mode":"자동차","minutes":31,"distance_m":14000,"fare":18000,
                "detail":"택시 예상액","summary":"31분 · 14km · 18,000원"}],
             "fastest_key":"car"}
            """
        ).optionsOf(RouteMode.CAR)

        assertEquals("남부순환로, 강남대로 경유 · 택시 예상액 · 11.8km · 15,200원", RouteChoiceLogic.carDetail(twins[0], twins))
        assertEquals("신림로, 사당로 경유 · 택시 예상액 · 11.8km · 15,200원", RouteChoiceLogic.carDetail(twins[1], twins))
        // 시간이 다른 카드는 이미 구별된다
        assertNull(RouteChoiceLogic.carDetail(twins[2], twins))
    }

    @Test
    fun `자동차가 하나면 예전과 같다`() {
        val one = choice(
            """{"origin":null,"car":[{"key":"car","mode":"자동차","minutes":14,"distance_m":4300,"fare":7600,
                "detail":"택시 예상액","summary":"14분 · 4.3km · 7,600원"}],"fastest_key":"car"}"""
        ).optionsOf(RouteMode.CAR)

        assertEquals("택시 예상액 · 4.3km · 7,600원", one.single().detailLine)
        assertTrue(one.single().carRoads.isEmpty())
        assertNull(RouteChoiceLogic.carDetail(one.single(), one))
    }
}
