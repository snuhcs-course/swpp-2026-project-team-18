// Partly AI-generated (Claude)
package com.swpp.wakeup.ui.events

import com.swpp.wakeup.domain.model.RouteMode
import com.swpp.wakeup.domain.model.RouteOption
import com.swpp.wakeup.domain.model.RouteSegment
import java.time.LocalDateTime

/**
 * 경로 선택 화면(Figma 시안 11-18)의 판단 · 문구. 순수 함수만 둔다(JVM 테스트 대상).
 * 숫자는 모두 경로 후보 응답에서 온다 — 응답에 없는 값(요금 등)은 지어내지 않고 자리를 비운다.
 */
internal object RouteChoiceLogic {

    /** 대중교통 묶음 탭. 탄 수단으로 나눈다 */
    enum class Group(val label: String) {
        ALL("전체"),
        BUS("버스"),
        SUBWAY("지하철"),
        BUS_SUBWAY("버스+지하철"),
    }

    /** 탄 구간(버스 · 지하철)만 */
    fun rides(option: RouteOption): List<RouteSegment> =
        option.segments.items.filter { it.kind == RouteSegment.Kind.BUS || it.kind == RouteSegment.Kind.SUBWAY }

    /** 후보가 어느 묶음인가. 탄 구간이 없으면 null(묶음 탭에서는 "전체" 에만 보인다) */
    fun groupOf(option: RouteOption): Group? {
        val kinds = rides(option).map { it.kind }.toSet()
        return when {
            RouteSegment.Kind.BUS in kinds && RouteSegment.Kind.SUBWAY in kinds -> Group.BUS_SUBWAY
            RouteSegment.Kind.BUS in kinds -> Group.BUS
            RouteSegment.Kind.SUBWAY in kinds -> Group.SUBWAY
            else -> null
        }
    }

    /**
     * 묶음 탭과 개수. "전체" 는 늘 맨 앞, 후보가 없는 묶음은 만들지 않는다.
     *
     * 개수는 "더 보기" 아래에 접힌 카드([RouteOption.extra])까지 센다. 그 탭을 누르면 그 카드가 모두 그 탭에
     * 있다(접힌 것은 "더 보기 (N개)" 가 개수를 말한다). 대표를 빼고 세면 extra 만 있는 묶음이 "0" 이 되거나 사라져
     * 그 경로를 "전체" 에서만 찾을 수 있다. (Partly AI-generated (Claude))
     */
    fun groups(options: List<RouteOption>): List<Pair<Group, Int>> =
        listOf(Group.ALL to options.size) +
            listOf(Group.BUS, Group.SUBWAY, Group.BUS_SUBWAY)
                .map { g -> g to options.count { groupOf(it) == g } }
                .filter { it.second > 0 }

    fun filter(options: List<RouteOption>, group: Group): List<RouteOption> =
        if (group == Group.ALL) options else options.filter { groupOf(it) == group }

    // ---------------------------------------------------------------- 더 보기 (Partly AI-generated (Claude))

    /**
     * 한 탭의 카드를 늘 보이는 대표([main])와 "더 보기" 아래에 접는 카드([extra])로 나눈 것.
     *
     * 서버 0.23.0 은 합친 대중교통 경로를 모두 내리고, 대표 7개 밖과 너무 느린 경로에 `extra` 를 단다
     * (alpha-feedback-server.md §1). 대표만 보면 0.18.0 화면과 같다.
     */
    data class Listing(val main: List<RouteOption>, val extra: List<RouteOption>) {
        /** "더 보기" 를 둘 것인가. 대표가 없으면 접을 것도 없이 extra 를 바로 보인다 */
        val collapsible: Boolean get() = main.isNotEmpty() && extra.isNotEmpty()

        /** 지금 그릴 카드. 대표가 먼저, extra 는 펼쳤을 때만(대표가 없으면 늘) */
        fun visible(expanded: Boolean): List<RouteOption> =
            if (expanded || !collapsible) main + extra else main
    }

    /** 서버 순서를 지키며 나눈다. 서버는 extra 를 대표 뒤에 따로 분 순으로 준다 */
    fun listing(options: List<RouteOption>): Listing =
        Listing(main = options.filterNot { it.extra }, extra = options.filter { it.extra })

    /** 접혀 있을 때 단추 문구. "더 보기 (5개)" */
    fun moreLabel(count: Int): String = "더 보기 (${count}개)"

    /** 펼쳤을 때 단추 문구 */
    const val LESS_LABEL = "접기"

    /** 펼친 extra 위에 다는 한 줄. extra 에는 실시간 도착을 붙이지 않는다(서버 조회량을 대표 7개분으로 묶었다) */
    const val EXTRA_NOTE = "실시간 도착 정보가 없는 경로예요"

    /**
     * 탭을 처음 열 때 "더 보기" 를 펼쳐 둘지. 고른 카드가 접힌 쪽에 있으면 펼친다 — 지난번에 고른 경로(`preferred_key`)나
     * 전에 골라 둔 경로가 extra 일 때 고른 카드가 보이지 않으면 무엇으로 정하는지 화면에서 알 수 없다.
     */
    fun startsExpanded(options: List<RouteOption>, selectedKey: String?): Boolean =
        selectedKey != null && listing(options).let { l -> l.collapsible && l.extra.any { it.key == selectedKey } }

    /**
     * 접은 뒤 고른 카드가 가려지면 대신 고를 카드(대표 첫 카드, 서버 순서로 가장 빠른 대표). 가려지지 않으면 null.
     * 탭을 바꿀 때와 같은 규칙이다 — 보이지 않는 카드가 고른 채로 남으면 무엇으로 계산했는지 알 수 없다.
     */
    fun selectionAfterCollapse(options: List<RouteOption>, selectedKey: String?): String? {
        val l = listing(options)
        if (!l.collapsible || l.extra.none { it.key == selectedKey }) return null
        return l.main.first().key
    }

    /** 탭 · 묶음을 바꿀 때 고를 첫 카드. extra 는 기본 선택이 되지 않으므로 대표가 먼저다 */
    fun firstPick(options: List<RouteOption>): RouteOption? =
        options.firstOrNull { !it.extra } ?: options.firstOrNull()

    /** 큰 소요 시간 오른쪽 설명. 환승이 있으면 "환승 1회", 없으면 탄 수단("버스" · "지하철"). 대중교통이 아니면 null */
    fun subtitle(option: RouteOption): String? {
        val r = rides(option)
        if (r.isEmpty()) return null
        if (r.size > 1) return "환승 ${r.size - 1}회"
        return if (r[0].kind == RouteSegment.Kind.BUS) "버스" else "지하철"
    }

    private val FARE = Regex("""([0-9][0-9,]*)\s*원""")

    /** 요금 "1,550원". 서버 요약 줄에 있을 때만(없으면 null — 지어내지 않는다) */
    fun fare(option: RouteOption): String? =
        FARE.find(option.detailLine)?.let { "${it.groupValues[1]}원" }

    /** "오전 8:08 - 8:50 · 1,550원". 도착 목표를 모르면 시각을 빼고, 요금이 없으면 요금을 뺀다 */
    fun timeLine(option: RouteOption, arriveBy: LocalDateTime?): String? {
        val time = routeTimes(option.departAt, option.arriveAt, arriveBy, option.minutes)?.let { (d, a) ->
            timeRangeLabel(d.toLocalTime(), a.toLocalTime())
        }
        return listOfNotNull(time, fare(option)).joinToString(" · ").takeIf { it.isNotEmpty() }
    }

    /** 부제 "집 → 302동 105호 · 오전 9:00까지" */
    fun header(origin: String, destination: String, arriveBy: LocalDateTime?): String =
        listOfNotNull(
            "$origin → $destination",
            arriveBy?.let { "${com.swpp.wakeup.domain.model.AlarmTimeChoice.clockLabel(it.hour * 60 + it.minute)}까지" },
        ).joinToString(" · ")

    // ---------------------------------------------------------------- 구간 막대

    /** 막대 한 칸. [ride] 가 null 이면 도보 합계(앞) 또는 대기 합계(뒤) */
    data class BarCell(val kind: RouteSegment.Kind, val minutes: Int, val ride: RouteSegment? = null)

    private fun minutes(seconds: Int): Int = maxOf(1, Math.round(seconds / 60.0).toInt())

    /**
     * 시안의 막대: 도보 합계 · 탄 구간들(순서대로) · 대기 합계. 도보와 대기는 여러 번 나뉘어도 한 칸으로 모으고, 그 사실을
     * 막대 아래 한 줄([totalsNote])이 밝힌다.
     */
    fun barCells(option: RouteOption): List<BarCell> {
        val items = option.segments.items
        val walk = items.filter { it.kind == RouteSegment.Kind.WALK }.sumOf { it.seconds }
        val wait = items.filter { it.kind == RouteSegment.Kind.WAIT }.sumOf { it.seconds }
        return buildList {
            if (walk > 0) add(BarCell(RouteSegment.Kind.WALK, minutes(walk)))
            rides(option).forEach { add(BarCell(it.kind, minutes(it.seconds), it)) }
            if (wait > 0) add(BarCell(RouteSegment.Kind.WAIT, minutes(wait)))
        }
    }

    /** "도보 14분 · 대기 4분은 전체 합계". 둘 다 없으면 null */
    fun totalsNote(option: RouteOption): String? {
        val cells = barCells(option)
        val parts = listOfNotNull(
            cells.firstOrNull { it.kind == RouteSegment.Kind.WALK }?.let { "도보 ${it.minutes}분" },
            cells.firstOrNull { it.kind == RouteSegment.Kind.WAIT }?.let { "대기 ${it.minutes}분" },
        )
        return if (parts.isEmpty()) null else parts.joinToString(" · ") + "은 전체 합계"
    }

    // ---------------------------------------------------------------- 구간 목록

    /** 구간 목록 한 줄 */
    data class Step(val ride: RouteSegment, val name: String, val sub: String)

    /** 노선 이름. 버스는 종류를 앞에 붙인다("지선 5513"), 지하철은 노선명("2호선") */
    fun lineName(s: RouteSegment): String = when (s.kind) {
        RouteSegment.Kind.BUS -> listOf(s.busType, s.label).filter { it.isNotBlank() }.joinToString(" ")
        else -> s.lineName.ifBlank { s.label }
    }

    /** 탄 구간마다 한 줄. "지하철 · 7분 탑승" / 두 번째부터는 "버스로 환승 · 17분 탑승" */
    fun steps(option: RouteOption): List<Step> = rides(option).mapIndexed { i, s ->
        val word = if (s.kind == RouteSegment.Kind.BUS) "버스" else "지하철"
        val how = if (i == 0) word else "${word}로 환승"
        Step(s, lineName(s), "$how · ${minutes(s.seconds)}분 탑승")
    }

    // ---------------------------------------------------------------- 승차 · 환승 정류장 (베타 피드백 12-10)
    // AI-generated (Claude)
    //
    // 베타 테스터: "무엇을 타야 하는지만 나오고 어디서 타서 어디서 갈아타는지는 안 나온다." 정류장 이름은 이미
    // 구간마다 `stops` 로 내려온다(첫 항목 승차, 마지막 하차). 고른 카드는 세로 타임라인으로, 나머지 카드는 한 줄로 보인다.
    // 실시간 도착은 이 화면에 넣지 않는다(사용자 12-10).

    /** 타임라인 한 행의 종류 */
    enum class StopKind { START, BOARD, ALIGHT, TRANSFER, END }

    /**
     * 고른 카드의 타임라인 한 행.
     * [sub] 는 이름 아래 회색 글자("도보 4분"), [ride] 와 [rideSub] 는 승차 행에만 있다(노선 칩 + "6정거장 · 12분").
     */
    data class StopRow(
        val kind: StopKind,
        val name: String,
        val sub: String? = null,
        val ride: RouteSegment? = null,
        val rideSub: String? = null,
    )

    /** 지하철역은 "신림" 처럼 오기도 한다. "신림역" 으로 맞춘다. 버스 정류장은 그대로 */
    fun stopName(raw: String, ride: RouteSegment): String {
        val name = raw.trim()
        return if (ride.kind == RouteSegment.Kind.SUBWAY && name.isNotEmpty() && !name.endsWith("역")) "${name}역" else name
    }

    /**
     * 지나는 정거장 수. 지하철은 승·하차역만 와도 2개라 1정거장으로 센다. 버스는 승·하차 두 곳만 오는 응답과 구별할 수
     * 없어서 중간 정류장이 하나라도 있을 때만 센다(틀린 "1정거장" 을 쓰지 않는다). 모르면 null.
     */
    fun stopCount(ride: RouteSegment): Int? {
        val n = ride.stops.size
        return when {
            ride.kind == RouteSegment.Kind.SUBWAY && n >= 2 -> n - 1
            n >= 3 -> n - 1
            else -> null
        }
    }

    /** 정류장 이름이 있는 탄 구간들. 하나라도 이름이 없으면 null — 그때는 예전 구간 목록으로 그린다 */
    private fun ridesWithStops(option: RouteOption): List<RouteSegment>? =
        rides(option).takeIf { r -> r.isNotEmpty() && r.all { s -> s.stops.any { it.isNotBlank() } } }

    /** 도보 합계(분, 반올림). [0] 은 첫 승차 전, [i] 는 i 번째 하차 뒤. 대기는 넣지 않는다 */
    private fun walkBuckets(option: RouteOption, rideCount: Int): IntArray {
        val seconds = IntArray(rideCount + 1)
        var seen = 0
        option.segments.items.forEach { s ->
            when (s.kind) {
                RouteSegment.Kind.BUS, RouteSegment.Kind.SUBWAY -> seen++
                RouteSegment.Kind.WALK -> seconds[minOf(seen, rideCount)] += s.seconds
                else -> Unit
            }
        }
        return IntArray(seconds.size) { if (seconds[it] > 0) minutes(seconds[it]) else 0 }
    }

    private fun walkLabel(min: Int): String? = if (min > 0) "도보 ${min}분" else null

    /**
     * 고른 카드의 타임라인: 출발 → (승차 → 하차) → 환승 → (승차 → 하차) … → 도착.
     * 정류장 이름이 없는 구간이 있으면 빈 목록이다(구버전 서버).
     */
    fun stopTimeline(option: RouteOption, origin: String, destination: String): List<StopRow> {
        val rides = ridesWithStops(option) ?: return emptyList()
        val walks = walkBuckets(option, rides.size)
        return buildList {
            add(StopRow(StopKind.START, "$origin 출발", walkLabel(walks[0])))
            rides.forEachIndexed { i, ride ->
                val board = stopName(ride.stops.first { it.isNotBlank() }, ride)
                if (i > 0) add(StopRow(StopKind.TRANSFER, board, walkLabel(walks[i])))
                val rideSub = listOfNotNull(stopCount(ride)?.let { "${it}정거장" }, "${minutes(ride.seconds)}분").joinToString(" · ")
                add(StopRow(StopKind.BOARD, board, ride = ride, rideSub = rideSub))
                val alight = ride.stops.last { it.isNotBlank() }
                if (ride.stops.count { it.isNotBlank() } >= 2) add(StopRow(StopKind.ALIGHT, stopName(alight, ride)))
            }
            add(StopRow(StopKind.END, "$destination 도착", walks[rides.size].takeIf { it > 0 }?.let { "도보 ${it}분 포함" }))
        }
    }

    /**
     * 고르지 않은 카드의 한 줄: 타는 곳과 갈아타는 곳. 굵게 그릴 정류장 이름과 그 뒤 글자를 짝으로 준다.
     * 예 `[("관악구청", "에서 승차"), ("서울대입구역", " 환승")]` → "관악구청에서 승차 · 서울대입구역 환승".
     * 정류장 이름이 없는 구간이 있으면 null.
     */
    fun boardingSummary(option: RouteOption): List<Pair<String, String>>? {
        val rides = ridesWithStops(option) ?: return null
        val names = rides.map { stopName(it.stops.first { s -> s.isNotBlank() }, it) }
        return listOf(names.first() to "에서 승차") + names.drop(1).map { it to " 환승" }
    }

    // Partly AI-generated (Claude) — P29
    /**
     * 자동차 카드의 요약 줄. 자동차 후보가 여럿이면 서버가 `detail` 앞에 주요 도로를 붙여 주므로("신림로, 강남대로 경유 ·
     * 택시 예상액") 보통은 null(서버 줄 그대로)이다. 다른 자동차 카드와 시간 · 요약 줄이 똑같아 구별되지 않을 때만
     * key 의 주요 도로를 앞에 붙인다. 자동차가 아니거나 하나뿐이면 null.
     */
    fun carDetail(option: RouteOption, siblings: List<RouteOption>): String? {
        if (!option.isCar) return null
        val twin = siblings.any {
            it.isCar && it.key != option.key && it.minutesLabel == option.minutesLabel && it.detailLine == option.detailLine
        }
        if (!twin || option.carRoads.isEmpty()) return null
        val via = "${option.carRoads.take(2).joinToString(", ")} 경유"
        if (option.detailLine.startsWith(via)) return null
        return listOf(via, option.detailLine).filter { it.isNotBlank() }.joinToString(" · ")
    }

    /** 대중교통 탭인가 */
    fun isTransit(option: RouteOption): Boolean = option.travelMode == RouteMode.TRANSIT
}
