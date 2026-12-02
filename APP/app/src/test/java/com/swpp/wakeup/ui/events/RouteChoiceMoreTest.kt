// Partly AI-generated (Claude)
package com.swpp.wakeup.ui.events

import com.swpp.wakeup.domain.model.RouteChoice
import com.swpp.wakeup.domain.model.RouteMode
import com.swpp.wakeup.domain.model.RouteOption
import com.swpp.wakeup.domain.model.RouteSegment
import com.swpp.wakeup.domain.model.RouteSegments
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 경로 선택 화면의 "더 보기"(알파 피드백 "대중교통 항목 최대한 많이 보여주기", 서버 0.23.0 `extra`).
 *
 * 대표 7개는 전처럼 늘 보이고, 그 밖과 너무 느린 경로는 접어 둔다. 고른 카드는 늘 보여야 한다.
 */
class RouteChoiceMoreTest {

    private fun ride(kind: RouteSegment.Kind) = RouteSegments(listOf(RouteSegment(kind, 600, "탈것")))

    private fun bus(key: String, minutes: Int, extra: Boolean = false) =
        RouteOption("transit:$key", "버스", minutes, "${minutes}분", "", null, ride(RouteSegment.Kind.BUS), badges = emptyList(), extra = extra)

    private fun subway(key: String, minutes: Int, extra: Boolean = false) =
        RouteOption("transit:$key", "지하철", minutes, "${minutes}분", "", null, ride(RouteSegment.Kind.SUBWAY), badges = emptyList(), extra = extra)

    private val main = (1..7).map { bus("m$it", 20 + it) }
    private val extras = listOf(bus("x1", 25, extra = true), subway("x2", 40, extra = true), bus("x3", 70, extra = true))
    private val all = main + extras

    @Test
    fun `대표와 extra 를 서버 순서대로 나누고 접힌 동안에는 대표만 보인다`() {
        val listing = RouteChoiceLogic.listing(all)
        assertEquals(main, listing.main)
        assertEquals(extras, listing.extra)
        assertTrue(listing.collapsible)
        assertEquals(main, listing.visible(expanded = false))
        assertEquals(all, listing.visible(expanded = true))
        assertEquals("더 보기 (3개)", RouteChoiceLogic.moreLabel(listing.extra.size))
    }

    @Test
    fun `extra 가 없으면 접을 것이 없고 대표가 없으면 extra 를 바로 보인다`() {
        val plain = RouteChoiceLogic.listing(main)
        assertFalse(plain.collapsible)
        assertEquals(main, plain.visible(expanded = false))

        // 지하철 묶음에 extra 만 있으면 단추 하나만 남는 대신 그 카드를 바로 보인다
        val onlyExtra = RouteChoiceLogic.listing(RouteChoiceLogic.filter(all, RouteChoiceLogic.Group.SUBWAY))
        assertFalse(onlyExtra.collapsible)
        assertEquals(listOf(extras[1]), onlyExtra.visible(expanded = false))
    }

    @Test
    fun `묶음 탭 개수는 접힌 extra 까지 센다`() {
        assertEquals(
            listOf(RouteChoiceLogic.Group.ALL to 10, RouteChoiceLogic.Group.BUS to 9, RouteChoiceLogic.Group.SUBWAY to 1),
            RouteChoiceLogic.groups(all),
        )
    }

    @Test
    fun `고른 카드가 extra 면 펼친 채로 연다`() {
        assertTrue(RouteChoiceLogic.startsExpanded(all, "transit:x2"))
        assertFalse(RouteChoiceLogic.startsExpanded(all, "transit:m3"))
        assertFalse(RouteChoiceLogic.startsExpanded(all, null))
        // 대표가 없어 이미 다 보이면 펼칠 것이 없다
        assertFalse(RouteChoiceLogic.startsExpanded(listOf(extras[1]), "transit:x2"))
    }

    @Test
    fun `접어서 고른 카드가 가려지면 대표 첫 카드를 고른다`() {
        assertEquals("transit:m1", RouteChoiceLogic.selectionAfterCollapse(all, "transit:x1"))
        assertNull("대표를 골랐으면 그대로", RouteChoiceLogic.selectionAfterCollapse(all, "transit:m5"))
        assertNull(RouteChoiceLogic.selectionAfterCollapse(main, "transit:m1"))
    }

    @Test
    fun `탭 · 묶음을 바꿀 때 고를 첫 카드는 대표다`() {
        // 서버는 extra 를 대표 뒤에 두지만, 순서가 섞여 와도 extra 를 기본으로 고르지 않는다
        assertEquals("transit:m1", RouteChoiceLogic.firstPick(listOf(extras[0]) + main)?.key)
        assertEquals("transit:x2", RouteChoiceLogic.firstPick(listOf(extras[1]))?.key)
        assertNull(RouteChoiceLogic.firstPick(emptyList()))
    }

    @Test
    fun `처음 열 탭도 extra 를 빼고 가장 빠른 수단이다`() {
        val fastExtra = bus("x0", 5, extra = true)
        val walk = RouteOption("walk", "도보", 15, "15분", "1.2km", null)
        val choice = RouteChoice("집", "학교", listOf(walk, fastExtra) + main, selectedKey = null)
        assertEquals(RouteMode.WALK, choice.defaultMode())
        assertEquals("대표 7개 + extra 1개, 상한 없음", 8, choice.optionsOf(RouteMode.TRANSIT).size)
    }

    @Test
    fun `배지도 구간도 없는 extra 카드의 문구가 비어도 깨지지 않는다`() {
        val bare = RouteOption("transit:느린", "버스", 64, "64분", "", null, extra = true)
        assertNull(RouteChoiceLogic.subtitle(bare))
        assertNull(RouteChoiceLogic.timeLine(bare, arriveBy = null))
        assertTrue(RouteChoiceLogic.barCells(bare).isEmpty())
        assertTrue(RouteChoiceLogic.steps(bare).isEmpty())
        assertTrue(bare.badges.isEmpty())
    }
}
