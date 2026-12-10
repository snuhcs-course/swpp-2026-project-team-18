// AI-generated (Claude)
package com.swpp.wakeup.ui.events

import com.swpp.wakeup.domain.model.RouteOption
import com.swpp.wakeup.domain.model.RouteSegment
import com.swpp.wakeup.domain.model.RouteSegments
import com.swpp.wakeup.ui.events.RouteChoiceLogic.StopKind
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 경로 카드의 승차 · 환승 정류장(베타 피드백 12-10, 안 C) */
class RouteStopTimelineTest {

    private fun ride(kind: RouteSegment.Kind, sec: Int, label: String, vararg stops: String) =
        RouteSegment(kind, sec, label, lineName = if (kind == RouteSegment.Kind.SUBWAY) label else "", stops = stops.toList())

    private fun walk(sec: Int) = RouteSegment(RouteSegment.Kind.WALK, sec, "도보")

    private fun option(vararg items: RouteSegment) =
        RouteOption("transit:x", "대중교통", 38, "38분", "", null, RouteSegments(items.toList()))

    /** 집 → 관악구청(5513, 6정거장) → 서울대입구역 환승(도보 3분) → 2호선 서울대입구 → 강남 */
    private val busThenSubway = option(
        walk(240),
        ride(RouteSegment.Kind.BUS, 720, "5513", "관악구청", "a", "b", "c", "d", "e", "서울대입구역"),
        walk(180),
        RouteSegment(RouteSegment.Kind.WAIT, 180, "대기"),
        ride(RouteSegment.Kind.SUBWAY, 840, "2호선", "서울대입구", "낙성대", "사당", "방배", "서초", "교대", "강남"),
        walk(120),
    )

    @Test
    fun `타임라인은 출발 · 승차 · 하차 · 환승 · 도착 순서이고 걷는 시간이 붙는다`() {
        val rows = RouteChoiceLogic.stopTimeline(busThenSubway, "집", "강남역")
        assertEquals(
            listOf(StopKind.START, StopKind.BOARD, StopKind.ALIGHT, StopKind.TRANSFER, StopKind.BOARD, StopKind.ALIGHT, StopKind.END),
            rows.map { it.kind },
        )
        assertEquals(
            listOf("집 출발", "관악구청", "서울대입구역", "서울대입구역", "서울대입구역", "강남역", "강남역 도착"),
            rows.map { it.name },
        )
        assertEquals("도보 4분", rows[0].sub)
        assertEquals("도보 3분", rows[3].sub)
        assertEquals("도보 2분 포함", rows[6].sub)
        assertEquals(listOf("6정거장 · 12분", "6정거장 · 14분"), rows.filter { it.kind == StopKind.BOARD }.map { it.rideSub })
    }

    @Test
    fun `안 고른 카드는 타는 곳과 갈아타는 곳 한 줄`() {
        assertEquals(
            listOf("관악구청" to "에서 승차", "서울대입구역" to " 환승"),
            RouteChoiceLogic.boardingSummary(busThenSubway),
        )
    }

    @Test
    fun `버스는 승하차 두 곳만 오면 정거장 수를 쓰지 않고 지하철은 쓴다`() {
        assertNull(RouteChoiceLogic.stopCount(ride(RouteSegment.Kind.BUS, 600, "643", "신림사거리", "강남역")))
        assertEquals(1, RouteChoiceLogic.stopCount(ride(RouteSegment.Kind.SUBWAY, 120, "2호선", "신림", "봉천")))
        val rows = RouteChoiceLogic.stopTimeline(option(ride(RouteSegment.Kind.BUS, 600, "643", "신림사거리", "강남역")), "집", "강남역")
        assertEquals("10분", rows.first { it.kind == StopKind.BOARD }.rideSub)
    }

    @Test
    fun `정류장 이름이 없는 구간이 있으면 예전 목록으로 돌아간다`() {
        val bare = option(walk(60), ride(RouteSegment.Kind.BUS, 600, "643"))
        assertTrue(RouteChoiceLogic.stopTimeline(bare, "집", "강남역").isEmpty())
        assertNull(RouteChoiceLogic.boardingSummary(bare))
    }

    @Test
    fun `걷지 않으면 도보 글자를 붙이지 않는다`() {
        val rows = RouteChoiceLogic.stopTimeline(
            option(ride(RouteSegment.Kind.SUBWAY, 360, "2호선", "신림", "봉천", "서울대입구")),
            "집",
            "302동",
        )
        assertNull(rows.first().sub)
        assertNull(rows.last().sub)
    }
}
