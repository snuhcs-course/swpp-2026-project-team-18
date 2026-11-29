// Partly AI-generated (Claude)
package com.swpp.wakeup.data.repository

import com.google.gson.Gson
import com.swpp.wakeup.data.remote.PlaceSearchItem
import com.swpp.wakeup.data.remote.RouteCandidateDto
import com.swpp.wakeup.data.remote.RouteCandidateResponse
import com.swpp.wakeup.domain.model.RouteMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** 경로 기본 선택(preferred_key)과 버스만 다른 경로 한 카드(minutes_max). */
class RoutePreferenceTest {

    private val gson = Gson()

    private fun response(json: String) = gson.fromJson(json, RouteCandidateResponse::class.java)

    private val destination = gson.fromJson(
        """{"name":"서울대","address":"관악로 1","lat":37.46,"lng":126.95}""",
        PlaceSearchItem::class.java,
    )

    private val candidates = """
        "car":[{"key":"car","mode":"자동차","minutes":14,"distance_m":4300,"fare":null}],
        "transit":[{"key":"transit:2호선>5513","mode":"지하철+버스","minutes":23,"distance_m":5100,"fare":1550},
                   {"key":"transit:5516","mode":"버스","minutes":27,"minutes_max":29,"distance_m":4600,"fare":1500}],
        "fastest_key":"car"
    """

    @Test
    fun `서버가 고른 후보가 있으면 그 카드와 탭으로 연다`() {
        val choice = response(
            """{"origin":null,$candidates,"preferred_key":"transit:5516","preferred_mode":"transit",
                "preferred_basis":"same_destination"}"""
        ).toChoice(destination, origin = null)

        assertEquals("transit:5516", choice.selectedKey)
        assertEquals(RouteMode.TRANSIT, choice.defaultMode())
        assertEquals("지난번에 고른 경로", choice.preferredCaption)
    }

    @Test
    fun `자주 쓰는 수단이면 그 문구를 단다`() {
        val choice = response(
            """{"origin":null,$candidates,"preferred_key":"transit:2호선>5513","preferred_basis":"recent_mode"}"""
        ).toChoice(destination, origin = null)

        assertEquals("transit:2호선>5513", choice.selectedKey)
        assertEquals("자주 쓰는 수단", choice.preferredCaption)
    }

    @Test
    fun `고를 근거가 없거나 후보에 없으면 가장 빠른 후보로 연다`() {
        val none = response("""{"origin":null,$candidates}""").toChoice(destination, origin = null)
        val missing = response(
            """{"origin":null,$candidates,"preferred_key":"transit:9999","preferred_basis":"recent_mode"}"""
        ).toChoice(destination, origin = null)

        assertEquals("car", none.selectedKey)
        assertNull(none.preferredCaption)
        assertEquals("car", missing.selectedKey)
        assertNull(missing.preferredKey)
    }

    @Test
    fun `버스만 다른 후보를 합친 카드는 시간을 범위로 쓴다`() {
        val merged = gson.fromJson(
            """{"key":"transit:5516","mode":"버스","minutes":27,"minutes_max":29,"distance_m":4600,"fare":1500}""",
            RouteCandidateDto::class.java,
        ).toOption()
        val same = gson.fromJson(
            """{"key":"walk","mode":"도보","minutes":40,"minutes_max":40,"distance_m":3000,"fare":null}""",
            RouteCandidateDto::class.java,
        ).toOption()
        val old = gson.fromJson(
            """{"key":"car","mode":"자동차","minutes":14,"distance_m":4300,"fare":null}""",
            RouteCandidateDto::class.java,
        ).toOption()

        assertEquals("27~29분", merged.minutesLabel)
        assertEquals(27, merged.minutes)
        assertEquals("40분", same.minutesLabel)
        assertEquals("14분", old.minutesLabel)
    }

    // Partly AI-generated (Claude) — P16
    private val priced = """
        "transit":[{"key":"transit:9707","mode":"버스","minutes":30,"distance_m":9000,"fare":3000},
                   {"key":"transit:2호선>5513","mode":"지하철+버스","minutes":33,"distance_m":9100,"fare":1500},
                   {"key":"transit:5516","mode":"버스","minutes":40,"distance_m":9300,"fare":1500}],
        "walk":[{"key":"walk","mode":"도보","minutes":120,"distance_m":9000,"fare":null}],
        "fastest_key":"transit:9707","recommended_key":"transit:2호선>5513"
    """

    @Test
    fun `기록이 없으면 서버의 요금 추천을 고르고 이유를 단다`() {
        val choice = response("""{"origin":null,$priced}""").toChoice(destination, origin = null)

        assertEquals("transit:2호선>5513", choice.selectedKey)
        assertEquals("transit:2호선>5513", choice.recommendedKey)
        assertEquals("3분 더 걸리지만 1,500원 싸요", choice.recommendedNote)
        assertEquals("3분 더 걸리지만 1,500원 싸요", choice.recommendedNoteFor("transit:2호선>5513"))
        assertNull(choice.recommendedNoteFor("transit:9707"))
    }

    @Test
    fun `지난번에 고른 경로가 요금 추천보다 먼저다`() {
        val choice = response(
            """{"origin":null,$priced,"preferred_key":"transit:5516","preferred_basis":"same_destination"}"""
        ).toChoice(destination, origin = null)

        assertEquals("transit:5516", choice.selectedKey)
        // 추천 카드의 이유는 그대로 보인다(고른 카드가 아니어도 왜 추천인지 말한다)
        assertEquals("3분 더 걸리지만 1,500원 싸요", choice.recommendedNoteFor("transit:2호선>5513"))
        // 기록 문구가 붙는 카드에는 겹쳐 달지 않는다
        val same = response(
            """{"origin":null,$priced,"preferred_key":"transit:2호선>5513","preferred_basis":"recent_mode"}"""
        ).toChoice(destination, origin = null)
        assertNull(same.recommendedNoteFor("transit:2호선>5513"))
    }

    @Test
    fun `추천이 최단이거나 구버전 서버거나 후보에 없으면 최단으로 열고 이유를 달지 않는다`() {
        val sameAsFastest = response("""{"origin":null,$candidates,"recommended_key":"car"}""")
            .toChoice(destination, origin = null)
        val old = response("""{"origin":null,$candidates}""").toChoice(destination, origin = null)
        val missing = response("""{"origin":null,$candidates,"recommended_key":"transit:9999"}""")
            .toChoice(destination, origin = null)

        assertEquals("car", sameAsFastest.selectedKey)
        assertNull(sameAsFastest.recommendedNote)
        assertEquals("car", old.selectedKey)
        assertNull(old.recommendedKey)
        assertEquals("car", missing.selectedKey)
        assertNull(missing.recommendedKey)
    }

    @Test
    fun `요금 이유는 응답 숫자로만 만든다`() {
        fun dto(key: String, minutes: Int, fare: Int?) = gson.fromJson(
            """{"key":"$key","mode":"버스","minutes":$minutes,"distance_m":1000,"fare":${fare ?: "null"}}""",
            RouteCandidateDto::class.java,
        )
        assertEquals("시간은 같고 2,000원 싸요", fareTradeNote(dto("b", 20, 1500), dto("a", 20, 3500)))
        assertEquals("5분 더 걸리지만 12,300원 싸요", fareTradeNote(dto("b", 25, 1500), dto("car", 20, 13800)))
        assertNull("요금을 모르면 이유를 지어내지 않는다", fareTradeNote(dto("b", 22, null), dto("a", 20, 3000)))
        assertNull(fareTradeNote(dto("b", 22, 3000), dto("a", 20, 3000)))
        assertNull(fareTradeNote(dto("a", 20, 1500), dto("a", 20, 1500)))
        assertNull(fareTradeNote(null, dto("a", 20, 1500)))
    }
}
