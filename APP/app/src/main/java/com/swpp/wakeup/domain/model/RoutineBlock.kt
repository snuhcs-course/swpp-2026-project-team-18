package com.swpp.wakeup.domain.model

/**
 * 아침 루틴 블록의 화면용 표현. back-spec 4.3 `RoutineBlock` 과 대응한다.
 *
 * ## 왜 블록으로 쪼개는가
 *
 * 준비 시간을 "30분" 한 덩어리로 받으면 두 가지를 못 한다. 왜 30분인지
 * 설명할 수 없고, 늦었을 때 무엇을 줄일지 고를 수 없다. 블록으로 쪼개면
 * 관측도 블록 단위로 쌓여서 "샤워는 원래 14분" 같은 개인 분포가 생긴다.
 *
 * ## null 이 정상인 값
 *
 * [observedMeanLabel] 은 관측이 없으면 null 이다. **0 분으로 채우지 않는다** —
 * "아직 모른다" 와 "0분으로 측정됐다" 는 다르다.
 */
data class RoutineBlockView(
    val id: Long,
    val name: String,
    val minMinutes: Int,
    val maxMinutes: Int,

    /** "12~18분" / 범위가 한 점이면 "5분" */
    val rangeLabel: String,

    val dropCost: DropCost,
    val parallelizable: Boolean,
    val includedByDefault: Boolean,
    val order: Int,

    val observationCount: Int,
    /** "실측 평균 14.2분". 관측이 없으면 null */
    val observedMeanLabel: String?,
    /**
     * 학습 상태 한 줄. 사용자가 범위를 스스로 교정하게 만드는 장치다.
     *
     * 관측이 쌓였는데 신고 범위를 벗어났으면 그 사실을 적는다 — front-spec S4
     * 가 정한 동작이다.
     */
    val learningNote: String,
    /**
     * 실측 평균이 신고 범위를 벗어났는가.
     *
     * [learningNote] 문구를 검사해서 알아내면 문구를 고칠 때마다 조건이 깨진다.
     * 판정은 매핑에서 한 번 하고 결과만 들고 다닌다.
     */
    val rangeMismatch: Boolean = false,

    /**
     * 이 일정에서 포함되는가.
     *
     * 일정 문맥 없이 정의만 볼 때는 [includedByDefault] 와 같은 값이 온다.
     */
    val checked: Boolean = includedByDefault,
    /**
     * 이 일정에서 사용자가 기본값을 덮어썼는가.
     *
     * "기본 포함인데 이번엔 뺐다" 를 화면이 구분해 보여주기 위한 값이다.
     */
    val explicit: Boolean = false,
    /**
     * 기본으로 넣는 요일(0 = 월 … 6 = 일, 서버 `weekdays`, 0.23.0). 기본은 매일이고 구버전 서버도 매일로 본다.
     * [includedByDefault] 가 꺼져 있으면 쓰이지 않는다([includedOn]).
     */
    val weekdays: Set<Int> = RoutineWeekdays.ALL,
) {
    /** 범위가 한 점이면 변동성이 없다고 신고한 것이다. 확률 계산이 시작되지 않는다 */
    val isPointRange: Boolean get() = minMinutes == maxMinutes

    val hasObservations: Boolean get() = observationCount > 0

    /**
     * 일정별 체크가 없을 때 [weekday] 요일 일정에 기본으로 들어가는가. 서버 `RoutineBlock.included_on` 과 같은 규칙이다 —
     * 기본 포함이고 그 요일이 [weekdays] 에 있을 때. (Partly AI-generated (Claude))
     */
    fun includedOn(weekday: Int): Boolean = includedByDefault && weekday in weekdays
}

// Partly AI-generated (Claude)
/**
 * 루틴 블록의 요일(알파 피드백 "무슨 요일에 할지를 체크하면 자동으로 계산", alpha-feedback-server.md §4).
 *
 * 번호는 반복 일정 `repeat_weekdays` 와 같다(0 = 월 … 6 = 일). `[]` 은 "어느 요일에도 기본으로 넣지 않음" 이다.
 */
object RoutineWeekdays {
    /** 블록 `weekdays` 를 받는 첫 서버. 그보다 낮거나 모르면 요일 칸을 그리지 않는다 */
    const val SINCE_SERVER = "0.23.0"

    val NAMES: List<String> = listOf("월", "화", "수", "목", "금", "토", "일")
    val ALL: Set<Int> = (0..6).toSet()
    val WEEKDAYS: Set<Int> = (0..4).toSet()
    val WEEKEND: Set<Int> = setOf(5, 6)

    /** 요일 바로 고르기. 지금 고른 요일이 이것과 같으면 그 칩이 켜진다 */
    enum class Preset(val label: String, val days: Set<Int>) {
        EVERYDAY("매일", ALL),
        WEEKDAYS("평일", RoutineWeekdays.WEEKDAYS),
        WEEKEND("주말", RoutineWeekdays.WEEKEND),
    }

    /** 서버가 요일을 받는가. 모르면 false — 0.22.0 서버는 `weekdays` 를 버리고 200 을 준다 */
    fun supported(serverVersion: String?): Boolean =
        com.swpp.wakeup.data.remote.ServerVersion.isAtLeast(serverVersion, SINCE_SERVER)

    /** 날짜의 요일 번호 */
    fun of(date: java.time.LocalDate): Int = date.dayOfWeek.value - 1

    /** 서버 값 → 요일 집합. 키가 없으면(구버전 서버 · 예전 캐시) 매일. 0~6 밖은 버린다 */
    fun fromWire(raw: List<Int>?): Set<Int> = raw?.filter { it in 0..6 }?.toSet() ?: ALL

    /** 요일 집합 → 서버 값. 서버도 겹친 값을 줄이고 요일 순으로 저장한다 */
    fun toWire(days: Set<Int>): List<Int> = days.filter { it in 0..6 }.sorted()

    /** 한 요일을 켜고 끈다 */
    fun toggle(days: Set<Int>, day: Int): Set<Int> = if (day in days) days - day else days + day

    /** 블록 카드 · 폼에 쓰는 이름. "매일" / "평일" / "주말" / "요일 없음" / "월·수·금" */
    fun label(days: Set<Int>): String = when (days) {
        ALL -> "매일"
        WEEKDAYS -> "평일"
        WEEKEND -> "주말"
        emptySet<Int>() -> "요일 없음"
        else -> days.sorted().joinToString("·") { NAMES[it] }
    }

    /** 합계 기준 요일. 오늘이면 "오늘(화) 기준", 아니면 "목요일 기준" */
    fun basisLabel(day: Int, today: Int): String =
        if (day == today) "오늘(${NAMES[day]}) 기준" else "${NAMES[day]}요일 기준"

    /** 폼의 요일 칩 아래 한 줄. 기본 포함이 꺼져 있으면 요일이 쓰이지 않는다는 것을 말한다 */
    fun hint(days: Set<Int>, includedByDefault: Boolean): String = when {
        !includedByDefault -> "기본 포함이 꺼져 있어 요일과 관계없이 일정마다 직접 체크해야 포함돼요"
        days.isEmpty() -> "어느 요일에도 기본으로 넣지 않아요"
        days == ALL -> "요일과 관계없이 모든 일정에 기본으로 넣어요"
        else -> "${label(days)} 일정에만 기본으로 넣어요"
    }
}

/**
 * 포기했을 때의 손실.
 *
 * 늦었을 때 무엇을 버릴지 고르는 근거다. [IMPOSSIBLE] 은 절대 못 버리는 것이라
 * 제안 목록에서 아예 빼야 한다.
 */
enum class DropCost(val wire: String, val label: String, val hint: String) {
    NONE("none", "없음", "건너뛰어도 괜찮아요"),
    SMALL("small", "조금", "아쉽지만 건너뛸 수 있어요"),
    MEDIUM("medium", "보통", "가능하면 지키고 싶어요"),
    LARGE("large", "많이", "건너뛰면 하루가 틀어져요"),
    IMPOSSIBLE("impossible", "불가", "반드시 해야 해요");

    companion object {
        /**
         * 서버 문자열을 열거형으로. 모르는 값은 [MEDIUM] 으로 떨어뜨린다.
         *
         * 서버가 선택지를 늘렸을 때 앱이 죽지 않게 한다. 열거형 파싱 실패로
         * 화면 전체가 비는 것보다 하나가 기본값으로 보이는 편이 낫다.
         */
        fun from(wire: String?): DropCost =
            entries.firstOrNull { it.wire == wire } ?: MEDIUM
    }
}

/**
 * 블록 편집 화면이 필요한 것 전부.
 *
 * [simpleSumLabel] 은 **단순 합**이다. 실제 준비 시간은 병렬 블록을 max 로
 * 넣고 선행 관계를 따지므로 이 값과 다르다. 화면이 그 차이를 반드시 밝혀야
 * 한다 — 여기 숫자와 알람 근거 카드의 숫자가 달라 보이면 사용자가 둘 중
 * 하나를 고장으로 여긴다.
 */
data class RoutineEditorState(
    val blocks: List<RoutineBlockView> = emptyList(),
    val loading: Boolean = false,
    val saving: Boolean = false,
    val error: String? = null,
    /** 실패가 아닌 안내. "다음 계산에 반영됨" 같은 것 */
    val notice: String? = null,

    /**
     * 일정별 체크를 편집하는 중이면 그 일정 id.
     *
     * null 이면 블록 **정의**를 편집하는 중이다. 두 모드가 같은 목록을 쓰지만
     * 저장 대상이 다르다.
     */
    val eventId: Long? = null,
    /** 일정별 모드에서 헤더에 쓸 일정 이름 */
    val eventTitle: String? = null,

    /**
     * 불러온 시점의 체크 상태. 저장할 때 **바뀐 것만** 보내기 위한 기준이다.
     *
     * 전부 보내면 손대지 않은 블록까지 `explicit` 로 표시되고, 그러면 나중에
     * 기본 포함값을 고쳐도 이 일정에는 반영되지 않는다.
     */
    val original: Map<Long, Boolean> = emptyMap(),

    /** 편집 중인 블록. null 이면 시트가 닫혀 있다 */
    val editing: BlockDraft? = null,

    /**
     * 서버가 블록 요일(`weekdays`)을 받는가([RoutineWeekdays.supported], 0.23.0). 아니거나 모르면 요일 칸과 요일별 합계를
     * 그리지 않는다. (Partly AI-generated (Claude))
     */
    val weekdaysSupported: Boolean = false,
) {
    val includedCount: Int get() = blocks.count { it.checked }

    // Partly AI-generated (Claude)
    /**
     * 합계에 넣는 블록. 일정별 모드는 서버가 준 체크(그 일정의 요일까지 따진 값)를 그대로 쓴다. 정의 모드에서 [weekday] 를
     * 주면 서버와 같은 규칙(기본 포함 + 그 요일, [RoutineBlockView.includedOn])으로 고른다. null 이면 요일을 보지 않는다.
     */
    fun includedOn(weekday: Int?): List<RoutineBlockView> =
        if (isEventMode || weekday == null) blocks.filter { it.checked } else blocks.filter { it.includedOn(weekday) }

    /**
     * 요일별 합계를 보일 것인가. 정의 모드이고 서버가 요일을 받으며, 기본 포함인 블록 중 매일이 아닌 것이 있을 때만이다.
     * 모두 매일이면 어느 요일이든 합이 같아 기준 요일이 소음이다.
     */
    val showsWeekdaySum: Boolean
        get() = !isEventMode && weekdaysSupported &&
            blocks.any { it.includedByDefault && it.weekdays != RoutineWeekdays.ALL }

    /** "더하면 42~68분"([simpleSumLabel])을 [weekday] 요일 기준으로. null 이면 요일을 보지 않는다 */
    fun sumLabelOn(weekday: Int?): String? {
        val included = includedOn(weekday)
        if (included.isEmpty()) return null
        val lo = included.sumOf { it.minMinutes }
        val hi = included.sumOf { it.maxMinutes }
        return if (lo == hi) "더하면 ${lo}분" else "더하면 ${lo}~${hi}분"
    }

    // AI-generated (Claude) — fix/iter4-he-bugs 이식(11-19)
    /**
     * [requested] 일정(null 이면 블록 정의)으로 받은 블록 목록을 이 화면에 써도 되는가.
     *
     * 받는 동안 다른 화면(블록 정의 ↔ 다른 일정의 블록)을 열었으면 버린다. 쓰면 다른 일정의 체크가 이 화면의
     * 일정 이름 아래 보이고, 저장할 때 그 체크를 기준선으로 삼아 이 일정에 보낸다.
     */
    fun acceptsBlocksFor(requested: Long?): Boolean = eventId == requested

    /** "더하면 42~68분". 포함된 블록만 단순히 더한다(11-17: 내부 용어 "단순 합" 대신 해요체 화면 말). 요일을 보지 않는다 */
    val simpleSumLabel: String? get() = sumLabelOn(null)

    val isEventMode: Boolean get() = eventId != null

    /** 불러온 뒤 바뀐 체크만. 저장 요청 본문이 된다 */
    val changes: Map<Long, Boolean>
        get() = blocks
            .filter { original[it.id] != it.checked }
            .associate { it.id to it.checked }

    val dirty: Boolean get() = changes.isNotEmpty()

    /** 관측이 쌓였는데 신고 범위를 벗어난 블록 수. 안내 배너에 쓴다 */
    val outOfRangeCount: Int get() = blocks.count { it.rangeMismatch }
}

/**
 * 블록 추가·수정 입력값.
 *
 * 문자열로 들고 있는다. 사용자가 지우는 중간 상태("1" → "" → "12")를 Int 로는
 * 표현할 수 없다. 저장 직전에 한 번 검증한다.
 */
data class BlockDraft(
    /** null 이면 새로 만드는 중이다 */
    val id: Long? = null,
    val name: String = "",
    val minText: String = "",
    val maxText: String = "",
    val dropCost: DropCost = DropCost.MEDIUM,
    val parallelizable: Boolean = false,
    val includedByDefault: Boolean = true,
    /** 기본으로 넣는 요일(0 = 월 … 6 = 일). 새 항목은 매일. 비어 있어도 된다(어느 요일에도 기본으로 넣지 않음) */
    val weekdays: Set<Int> = RoutineWeekdays.ALL,
    /** 필드별 오류. 키는 `name` / `min` / `max` / `weekdays` */
    val errors: Map<String, String> = emptyMap(),
) {
    val isNew: Boolean get() = id == null

    val title: String get() = if (isNew) "항목 추가" else "항목 수정"

    /**
     * 저장 가능한지. 화면이 버튼을 잠그는 데 쓴다.
     *
     * 여기서 통과해도 서버가 거절할 수 있다(이름 중복). 그 오류는 응답으로
     * 받아서 [errors] 에 채운다 — 클라이언트가 중복 검사를 하려면 전체 목록이
     * 최신이어야 하고, 그 가정은 깨지기 쉽다.
     */
    fun validate(): BlockDraft {
        val found = mutableMapOf<String, String>()

        val trimmed = name.trim()
        if (trimmed.isEmpty()) found["name"] = "이름을 입력해 주세요."
        else if (trimmed.length > MAX_NAME) found["name"] = "${MAX_NAME}자 이내로 입력해 주세요."

        val lo = minText.trim().toIntOrNull()
        val hi = maxText.trim().toIntOrNull()

        if (lo == null) found["min"] = "숫자를 입력해 주세요."
        else if (lo < 0) found["min"] = "0분 이상이어야 해요."
        else if (lo > MAX_MINUTES) found["min"] = "${MAX_MINUTES}분을 넘을 수 없어요."

        if (hi == null) found["max"] = "숫자를 입력해 주세요."
        else if (hi > MAX_MINUTES) found["max"] = "${MAX_MINUTES}분을 넘을 수 없어요."

        // 뒤집힌 범위는 표준편차를 음수로 만들어 서버의 분포 생성이 터진다.
        // 서버에도 DB 제약이 있지만 여기서 막아야 왕복 없이 알려줄 수 있다.
        if (lo != null && hi != null && lo > hi) {
            found["max"] = "최대가 최소보다 작을 수 없어요."
        }

        return copy(name = trimmed, errors = found)
    }

    companion object {
        const val MAX_NAME = 40
        const val MAX_MINUTES = 480
    }
}
