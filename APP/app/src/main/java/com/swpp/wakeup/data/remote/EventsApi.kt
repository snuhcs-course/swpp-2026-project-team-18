package com.swpp.wakeup.data.remote

import retrofit2.http.PUT
import com.google.gson.JsonElement
import com.google.gson.annotations.SerializedName
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query

/**
 * 일정·장소 API. back-spec.md 5.3.
 *
 * 인증 헤더는 [AuthInterceptor] 가 자동으로 붙인다. 여기서 토큰을 받지 않는다.
 */
interface EventsApi {

    /**
     * `from`/`to` 는 ISO 8601. 생략하면 전체.
     *
     * **응답은 배열이 아니라 페이지 객체다.** 서버가 `LimitOffsetPagination`
     * 을 전역 설정으로 켜 두었다(settings REST_FRAMEWORK). `List<EventDto>` 로
     * 받으면 Gson 이 객체를 배열로 읽으려다 터진다.
     *
     * @param limit 서버 기본값은 20 이다. 홈은 다가오는 일정을 다 보여줘야
     *   하므로 넉넉히 올려 잡는다.
     */
    @GET("api/events")
    suspend fun list(
        @Query("from") from: String? = null,
        @Query("to") to: String? = null,
        @Query("limit") limit: Int = DEFAULT_LIMIT,
    ): Response<Paged<EventDto>>

    @GET("api/events/{id}")
    suspend fun get(@Path("id") id: Long): Response<EventDto>

    @GET("api/events/{id}/risk-options")
    suspend fun riskOptions(@Path("id") id: Long): Response<RiskOptionsDto>

    // Partly AI-generated (Claude)
    /** 직접 정한 알람 시각 저장(BE-H3b, 서버 0.21.0). 응답은 일정 객체. 400 은 범위 밖 시각 */
    @PUT("api/events/{id}/alarm/time")
    suspend fun setAlarmTime(@Path("id") id: Long, @Body body: AlarmTimeRequest): Response<EventDto>

    /** 이 시각으로 알람 맞추기(BE-H3a). 보낸 시각이 지금 울릴 시각과 다르면 409 `alarm_changed` */
    @POST("api/events/{id}/alarm/confirm")
    suspend fun confirmAlarm(@Path("id") id: Long, @Body body: AlarmConfirmRequest): Response<EventDto>

    /**
     * 추천 시각으로 되돌리기(BE-H3b). 직접 정한 시각이 없어도 200. 반복 회차에 [scope] `following` 이면 이 회차와
     * 이후 회차 모두를 되돌린다(서버 0.23.0, docs/iter5/alpha-feedback-server.md §3). null 이면 보내지 않는다(그 회차만)
     */
    @DELETE("api/events/{id}/alarm/time")
    suspend fun clearAlarmTime(@Path("id") id: Long, @Query("scope") scope: String? = null): Response<EventDto>

    // Partly AI-generated (Claude)
    /**
     * "바꿀까요" 제안 받아들이기(BE-H3d). 받은 `proposed_alarm_at` 을 보내면 그새 제안이 바뀌었을 때 409
     * `alarm_proposal_changed`. 마감이 지났으면 409 `alarm_proposal_expired`, 제안이 없으면 409 `no_alarm_proposal`
     */
    @POST("api/events/{id}/alarm/proposal/accept")
    suspend fun acceptAlarmProposal(@Path("id") id: Long, @Body body: AlarmProposalAnswer): Response<EventDto>

    /** "바꿀까요" 제안에 [그대로 두기] */
    @POST("api/events/{id}/alarm/proposal/reject")
    suspend fun rejectAlarmProposal(@Path("id") id: Long, @Body body: AlarmProposalAnswer): Response<EventDto>

    @POST("api/events")
    suspend fun create(@Body body: EventCreateRequest): Response<EventDto>

    @PATCH("api/events/{id}")
    suspend fun update(
        @Path("id") id: Long,
        @Body body: EventUpdateRequest,
    ): Response<EventDto>

    /**
     * 일정 수정(docs/iter3/event-edit-api.md). 본문은 이미 직렬화한 JSON 이다.
     *
     * [EventUpdateRequest] 를 쓰지 않는 이유: 기본 Gson 은 null 필드를 빼고 보내서 출발지·장소·
     * 준비 시간 포함 여부를 **지울 수 없다.** `JsonObject` 도 Retrofit 의 Gson 을 거치면 null 이
     * 빠진다. 그래서 [com.swpp.wakeup.data.repository.EventEditPatch] 가 만든 문자열을 그대로 싣는다.
     */
    @PATCH("api/events/{id}")
    suspend fun patch(
        @Path("id") id: Long,
        @Body body: okhttp3.RequestBody,
    ): Response<EventDto>

    @DELETE("api/events/{id}")
    suspend fun delete(@Path("id") id: Long): Response<Unit>

    // Partly AI-generated (Claude)
    /**
     * 반복 일정을 범위로 지운다(docs/iter4/recurrence-scope-api.md). `scope=following` 이면 이 회차부터
     * 반복을 끝낸다. 그 회차만 지울 때는 [delete] 를 쓴다(지금 서버 동작과 같다).
     */
    @DELETE("api/events/{id}")
    suspend fun deleteScoped(@Path("id") id: Long, @Query("scope") scope: String): Response<Unit>

    @POST("api/events/{id}/recompute")
    suspend fun recompute(@Path("id") id: Long): Response<EventDto>

    /**
     * "안 감" 표시(docs/iter3/skip-event-api.md). 멱등이고 응답은 일정 객체다.
     * 없는 일정·남의 일정은 본문 없는 404.
     */
    @POST("api/events/{id}/skip")
    suspend fun skip(@Path("id") id: Long): Response<EventDto>

    /** "안 감" 표시를 되돌린다. 멱등이고 응답은 일정 객체다. */
    @DELETE("api/events/{id}/skip")
    suspend fun unskip(@Path("id") id: Long): Response<EventDto>

    /**
     * 기기 캘린더 일정을 가져온다.
     *
     * **멱등하다.** `external_id` 로 upsert 하므로 같은 요청을 다시 보내도 행이
     * 늘지 않는다. 서버는 제목·시각·장소가 그대로인 일정을 재계산하지 않는다 —
     * 그게 없으면 동기화마다 카카오 쿼터를 일정 수만큼 먹는다.
     *
     * **전부 통과하거나 전부 실패한다.** 한 건이 잘못되면 400 이고 아무것도
     * 들어가지 않는다. 절반만 반영되면 사용자가 무엇이 들어갔는지 알 수 없다.
     */
    @POST("api/events/import")
    suspend fun importCalendar(
        @Body body: CalendarImportRequest,
    ): Response<CalendarImportResponse>

    @GET("api/events/tags")
    suspend fun tags(): Response<List<EventTagDto>>

    // Partly AI-generated (Claude)
    /**
     * 내 종류 만들기(docs/iter3/event-tags-api.md §5). 201 새로 만듦, 200 같은 이름이 이미 있어
     * 그것을 돌려줌. 400 `invalid`(`details.label`), 409 `tag_limit`(계정당 20개).
     */
    @POST("api/events/tags")
    suspend fun createTag(@Body body: TagCreateRequest): Response<EventTagDto>

    // Partly AI-generated (Claude)
    /**
     * 내 종류 이름 바꾸기(docs/iter3/event-tags-api.md §3). 200 고친 종류. 404 전역·남의 종류·없는 키,
     * 409 `tag_duplicate`(보이는 다른 종류와 이름이 같다), 400 `invalid`(`details.label`).
     */
    @PATCH("api/events/tags/{key}")
    suspend fun updateTag(@Path("key") key: String, @Body body: TagUpdateRequest): Response<EventTagDto>

    // Partly AI-generated (Claude)
    /**
     * 내 종류 지우기. 204. 그 종류를 단 일정·반복 규칙은 종류 없음이 되고 알람은 프로필 기본 여유로
     * 다시 맞춰진다(event-tags-api.md §4). 404 는 이미 없는 종류다(서버 "없는 종류예요.").
     */
    @DELETE("api/events/tags/{key}")
    suspend fun deleteTag(@Path("key") key: String): Response<Unit>

    /**
     * 장소 검색.
     *
     * [lat]·[lng] 를 주면 결과에 **거리가 붙는다.** 카카오는 기준 좌표를 함께
     * 받았을 때만 거리를 채운다. "레드포스PC" 가 셋이나 나올 때 어느 것을
     * 고를지는 거리로 갈린다.
     *
     * 한 페이지는 15건이고 [page] 3에서 끝난다(총 45건). 그 이상은 카카오가
     * 내려 주지 않는다.
     *
     * [rect] 는 지도 영역 재검색이다. `minLng,minLat,maxLng,maxLat` 순서이고
     * 순서를 틀리면 서버가 무시한다.
     */
    @GET("api/places/search")
    suspend fun searchPlaces(
        @Query("q") query: String,
        @Query("lat") lat: Double? = null,
        @Query("lng") lng: Double? = null,
        @Query("page") page: Int = 1,
        @Query("sort") sort: String? = null,
        @Query("rect") rect: String? = null,
    ): Response<PlaceSearchResponse>

    /**
     * 좌표 → 주소. 경로 선택 화면이 출발지 기본값으로 현재 위치를 넣을 때 쓴다.
     *
     * GPS 는 좌표만 주는데 화면에 `37.4808, 126.9526` 을 띄우면 사용자는 그게
     * 어디인지 모른다. 카카오 호출은 서버가 대신한다 — 앱에 카카오 키를 넣지
     * 않는다([searchPlaces] 와 같은 이유).
     */
    /**
     * 정적 지도 이미지.
     *
     * **지도 SDK 를 쓰지 않는 이유.** 카카오지도 안드로이드 SDK 는 네이티브 앱
     * 키를 APK 에 넣고 서명 키 해시를 등록해야 한다. 이 경로는 서버가 가진
     * 키로 같은 지도를 만들어 주므로 그 절차가 전부 사라진다.
     *
     * [markers] 는 `lat,lng` 를 세미콜론으로 이은 목록이다. 카카오가 한 번에
     * 다섯 개까지만 그린다.
     *
     * 응답은 PNG 바이트다. 서버가 한 시간 캐시하므로 같은 화면을 다시 그려도
     * 카카오 호출은 늘지 않는다.
     */
    @GET("api/places/staticmap")
    suspend fun staticMap(
        @Query("lat") lat: Double,
        @Query("lng") lng: Double,
        @Query("lv") level: Int,
        @Query("w") width: Int,
        @Query("h") height: Int,
        @Query("markers") markers: String? = null,
    ): Response<ResponseBody>

    @GET("api/places/reverse")
    suspend fun reversePlace(
        @Query("lat") lat: Double,
        @Query("lng") lng: Double,
    ): Response<PlaceReverseResponse>

    /**
     * 경로 후보.
     *
     * 출발지를 보내지 않으면 서버가 프로필 집 위치를 쓴다. 집이 아닌 곳에서
     * 출발할 때만 `originLat`/`originLng` 를 채운다. 집도 없고 출발지도 안
     * 보내면 409 다.
     *
     * **좌표는 둘 다 보내거나 둘 다 비워야 한다.** 하나만 보내면 400 이다 —
     * 절반만 지정된 출발지를 조용히 집으로 바꾸면 사용자가 고른 곳과 다르게
     * 계산된다.
     *
     * 외부 API 를 최대 4번 부르므로 사용자가 명시적으로 요청할 때만 호출한다.
     */
    @GET("api/routes/candidates")
    suspend fun routeCandidates(
        @Query("dest_lat") destLat: Double,
        @Query("dest_lng") destLng: Double,
        @Query("origin_lat") originLat: Double? = null,
        @Query("origin_lng") originLng: Double? = null,
        @Query("origin_label") originLabel: String? = null,
        @Query("dest_label") destLabel: String? = null,
        /** 도착 목표(ISO 8601, 보통 일정 시작). 주면 후보마다 `depart_at` · `arrive_at` 이 온다(BE-11, 서버 0.22.0) */
        @Query("arrive_by") arriveBy: String? = null,
    ): Response<RouteCandidateResponse>

    /**
     * **지금 있는 곳**부터 더 빠른 길이 있는지. 이동 중에 1분마다 부른다.
     *
     * 계획에 저장된 대안(`alt_route_*`)은 **출발지** 기준이라 이미 집을 나선
     * 사람에게는 의미가 없다. 이쪽은 보낸 좌표를 출발지로 삼아 다시 조회한다.
     *
     * 서버는 계획이 실제로 쓴 수단·노선을 기준으로 한 번만 조회하고, 그 응답에서
     * 가장 빠른 경로를 [LiveRouteResponse.route] 로 준다. 같은 경로가 최단이어도
     * 현재 위치부터의 새 폴리라인을 돌려준다.
     *
     * **GET 이 아닌 이유는 좌표다.** 쿼리스트링에 넣으면 배포 서버 접근 로그에
     * 사용자의 이동 기록이 그대로 남는다.
     *
     * 호출 간격은 [com.swpp.wakeup.domain.model.LiveRouteDecision] 이 정한다 —
     * 이동 중 첫 위치는 즉시, 이후에는 위치 콜백을 시계 삼아 1분마다 부른다.
     */
    @POST("api/routes/live")
    suspend fun liveRoute(@Body body: LiveRouteRequest): Response<LiveRouteResponse>

    /**
     * 이동 중 경로 바꾸기(docs/iter3/reroute-api.md, todo §2 "이동 중 늦으면 경로 바꾸기").
     * **이번 이동만 바꾼다.** 일정의 `route_key` 와 알람 계획은 그대로다. 201 이 성공이다.
     * 400 `invalid_route_key`·`invalid_reason`, 404 남의 일정, 409 `same_route`·`outside_trip`(시작 ±6시간 밖).
     */
    @POST("api/events/{id}/reroute")
    suspend fun reroute(@Path("id") id: Long, @Body body: RerouteRequest): Response<RerouteResponse>

    companion object {
        /** 한 번에 받아올 일정 수. 서버 PAGE_SIZE(20)를 덮어쓴다. */
        const val DEFAULT_LIMIT = 200
    }
}

data class LiveRouteRequest(
    @SerializedName("event_id") val eventId: Long,
    val lat: Double,
    val lng: Double,
    /** 출발 전 확인이면 `"pre_departure"`. null 이면 Gson 이 빼서 이동 중 호출과 같은 본문이 된다. */
    val context: String? = null,
)

/**
 * [route] 는 항상 **요청 좌표부터 목적지까지** 다시 계산한 경로다.
 *
 * 선택한 대중교통 노선보다 빠른 후보가 있으면 그 후보가 오고, 아니면
 * 선택한 수단의 현재 위치 기준 경로가 온다. `null` 은 비교할 경로 key 가
 * 없는 경우뿐이다. 외부 조회 실패는 [degraded] 로 구분한다.
 */
data class LiveRouteResponse(
    val route: LiveRouteDto? = null,
    val degraded: Boolean = false,
    /** 기준 경로(고른 경로, 바꿨으면 바꾼 경로)로 지금 가면 언제 닿는지. 구버전 서버면 null */
    val arrival: LiveArrivalDto? = null,
    /**
     * 지금 경로로는 일정 시작에 늦고 같은 응답의 대안이 더 일찍 닿을 때만 온다(`planning/live_switch.py`).
     * 안 늦으면 null 이다. 바꾸기는 `POST /api/events/{id}/reroute`.
     */
    @SerializedName("switch_suggestion") val switchSuggestion: SwitchSuggestionDto? = null,
)

// Partly AI-generated (Claude)
data class LiveArrivalDto(
    @SerializedName("route_key") val routeKey: String? = null,
    @SerializedName("arrive_at") val arriveAt: String? = null,
    /** 일정 시작보다 늦는 분(반올림). 안 늦으면 0 */
    @SerializedName("late_minutes") val lateMinutes: Int? = null,
    /** 첫 승차 대기를 실시간 도착으로 바꿨는지 */
    val realtime: Boolean = false,
)

// Partly AI-generated (Claude)
data class SwitchSuggestionDto(
    /** 지금은 `late_now` 하나다 */
    val reason: String? = null,
    @SerializedName("route_key") val routeKey: String? = null,
    /** "9호선 → 2호선" */
    val label: String? = null,
    @SerializedName("arrive_at") val arriveAt: String? = null,
    /** 대안으로도 늦는 분. 0 이면 대안으로는 안 늦는다 */
    @SerializedName("late_minutes") val lateMinutes: Int? = null,
    /** 대안이 몇 분 일찍 닿는가(1 이상) */
    @SerializedName("saves_minutes") val savesMinutes: Int? = null,
    val realtime: Boolean = false,
)

/** `POST /api/events/{id}/reroute` 본문. [reason] 은 바꾸자는 알림을 보고 눌렀을 때만 */
data class RerouteRequest(
    @SerializedName("route_key") val routeKey: String,
    val reason: String? = null,
)

data class RerouteResponse(
    @SerializedName("from_route_key") val fromRouteKey: String? = null,
    @SerializedName("to_route_key") val toRouteKey: String? = null,
    val reason: String? = null,
    @SerializedName("rerouted_at") val reroutedAt: String? = null,
)

data class LiveRouteDto(
    @SerializedName("route_key") val routeKey: String? = null,
    /** 사람이 읽는 수단·노선 이름. "9호선 → 2호선", "도보" */
    val label: String? = null,
    /** 현재 위치부터의 카카오 원 소요시간. */
    val minutes: Int? = null,
    /** 선택 경로 대신 더 빠른 후보를 돌려준 것인가. */
    @SerializedName("is_alternative") val isAlternative: Boolean = false,
    /** 대안일 때 선택 경로보다 몇 분 빠른가. 같은 카카오 응답끼리의 차이다. */
    @SerializedName("faster_minutes") val fasterMinutes: Int? = null,
    /** `[[lat, lng], ...]`. [routePath] 와 같은 이유로 느슨하게 받는다. */
    val path: JsonElement? = null,
) {
    val points: List<List<Double>> get() = path.toLatLngPairs()
}

/**
 * DRF `LimitOffsetPagination` 응답 껍데기.
 *
 * 목록 엔드포인트는 전부 이 모양으로 내려온다. 단, `APIView` 로 직접 쓴
 * `/api/events/tags` 와 `/api/places/search` 는 페이지네이션을 타지 않는다.
 */
data class Paged<T>(
    val count: Int = 0,
    val next: String? = null,
    val previous: String? = null,
    val results: List<T> = emptyList(),
)

/** 프로필. 집 위치가 알람 계산의 출발지다. */
interface ProfileApi {

    @GET("api/profile")
    suspend fun get(): Response<ProfileDto>

    @PATCH("api/profile")
    suspend fun update(@Body body: ProfileUpdateRequest): Response<ProfileDto>
}

// --- 응답 -------------------------------------------------------------------

// Partly AI-generated (Claude)
data class EventDto(
    val id: Long,
    val title: String,
    @SerializedName("start_at") val startAt: String,
    /** `manual` / `calendar` / `nlp` */
    val source: String,
    /**
     * 캘린더에서 가져온 일정의 원본 식별자. 직접 입력이면 null.
     *
     * 가져오기 화면이 **이미 가져온 일정**을 알아야 기본 선택에서 뺄 수 있다.
     * 그러지 않으면 앱에서 지운 일정이 다음 가져오기에서 되살아난다.
     */
    @SerializedName("external_id") val externalId: String? = null,
    val place: PlaceDto?,
    val tag: EventTagDto?,
    @SerializedName("tau_override") val tauOverride: Double?,
    /** 사용자가 고른 경로. 비어 있으면 서버가 최단 경로를 자동으로 쓴다 */
    @SerializedName("route_key") val routeKey: String?,

    /**
     * 이 일정에 저장된 출발지. **null 이면 프로필 집에서 출발한다.**
     *
     * 화면이 이걸 읽어야 하는 이유: 집이 아닌 곳에서 출발하도록 만든 일정은
     * 이동 시간이 그 좌표 기준으로 계산된다. 화면이 출발지를 감추면 사용자는
     * 집 기준이라고 믿고, 알람 시각이 왜 이런지 설명되지 않는다.
     */
    @SerializedName("origin_lat") val originLat: Double? = null,
    @SerializedName("origin_lng") val originLng: Double? = null,
    @SerializedName("origin_label") val originLabel: String? = null,
    /**
     * 출발지가 저장한 집(계정에 저장)이면 그 id, 아니면 null. 구버전 서버면 null.
     * 저장한 집은 집으로 치므로 ④ 의 "직접 켬" 설명이 붙지 않는다.
     */
    @SerializedName("origin_place_id") val originPlaceId: Long? = null,

    @SerializedName("alarm_plan") val alarmPlan: AlarmPlanDto?,
    @SerializedName("created_at") val createdAt: String?,
    @SerializedName("alarm_enabled") val alarmEnabled: Boolean? = null,
    @SerializedName("alarm_on") val alarmOn: Boolean? = null,

    /**
     * 그날 켜진 알람 중 가장 이른 일정인지. 서버가 판정한다(task.md B-3).
     * 서버가 아직 보내지 않으면 null 이다.
     */
    @SerializedName("is_first_alarm") val isFirstAlarm: Boolean? = null,
    /**
     * 지각 민감도 `high` / `normal` / `low`. 서버가 판정한다(task.md B-4).
     * 서버가 아직 보내지 않으면 null 이다.
     */
    @SerializedName("lateness_sensitivity") val latenessSensitivity: String? = null,
    /** 집 목적지의 place 는 서버가 현재 프로필 좌표로 펼쳐 준다. */
    @SerializedName("destination_is_home") val destinationIsHome: Boolean = false,
    @SerializedName("repeat_weekdays") val repeatWeekdays: List<Int>? = null,
    @SerializedName("recurrence_id") val recurrenceId: Long? = null,
    /**
     * "안 감" 으로 표시했는가. 서버만 바꾼다(읽기 전용).
     * 구버전 서버가 키를 보내지 않으면 false 다.
     */
    val skipped: Boolean = false,
    @SerializedName("skipped_at") val skippedAt: String? = null,
    /** 고른 준비 시간 포함 여부. null 이면 출발지로 정함(include-prep-api.md) */
    @SerializedName("include_prep") val includePrep: Boolean? = null,
    /** 지금 알람에 준비 시간이 들어갔는가. 구버전 서버면 null */
    @SerializedName("prep_applies") val prepApplies: Boolean? = null,
)

/**
 * 경로 후보 목록.
 *
 * 수단별 목록이 정본이며 `results`는 구버전 서버와의 호환용이다.
 * 누락된 새 필드는 null로 받아 기존 results로 전환한다.
 */
data class RouteCandidateResponse(
    val origin: RouteOriginDto?,
    val results: List<RouteCandidateDto>? = null,
    val degraded: Boolean = false,
    val car: List<RouteCandidateDto>? = null,
    val transit: List<RouteCandidateDto>? = null,
    val walk: List<RouteCandidateDto>? = null,
    val bicycle: List<RouteCandidateDto>? = null,
    @SerializedName("fastest_key") val fastestKey: String? = null,
    /**
     * 기록과 상관없는 기본 추천(P16, iter5). 보통 [fastestKey] 와 같고, 최단보다 조금(최단의 20%, 2~5분)만
     * 느리면서 500원 이상 싼 경로가 있으면 그쪽이다(서버 `clients.fare_aware_pick`). 기본 선택 순서는
     * [preferredKey] → 이것 → [fastestKey] 다. 후보가 없거나 구버전 서버면 null. (Partly AI-generated (Claude))
     */
    @SerializedName("recommended_key") val recommendedKey: String? = null,
    /**
     * 기본으로 고를 후보(todo §1 "경로 선택 기본값을 이전 선택 이동수단으로"). 같은 목적지(100m 안)의
     * 최근 선택, 없으면 최근 선택 10개에서 가장 많이 고른 수단의 후보. 고를 근거가 없거나 그 수단의
     * 후보가 없으면 셋 다 null 이고 그때는 [fastestKey] 를 쓴다. 구버전 서버도 null 이다.
     */
    @SerializedName("preferred_key") val preferredKey: String? = null,
    @SerializedName("preferred_mode") val preferredMode: String? = null,
    /** `same_destination` / `recent_mode` */
    @SerializedName("preferred_basis") val preferredBasis: String? = null,
    /**
     * `same_route`(지난번에 탄 그 경로) / `same_mode_fallback`(그 경로가 없어 같은 수단의 가장 빠른 후보) / null.
     * BE-PREF, 서버 0.22.0. 구버전 서버는 주지 않는다. (Partly AI-generated (Claude))
     */
    @SerializedName("preferred_match") val preferredMatch: String? = null,
) {
    companion object {
        const val BASIS_SAME_DESTINATION = "same_destination"
        const val BASIS_RECENT_MODE = "recent_mode"
        const val MATCH_SAME_ROUTE = "same_route"
        const val MATCH_SAME_MODE = "same_mode_fallback"
    }
}

data class RouteOriginDto(
    val label: String?,
    val lat: Double?,
    val lng: Double?,
)

// Partly AI-generated (Claude)
data class RouteCandidateDto(
    /** `walk` / `bicycle` / `car` / `transit:<노선 체인>` */
    val key: String,
    val kind: String?,
    /** "지하철+도보+버스" */
    val mode: String,
    val minutes: Int,
    /**
     * 버스 번호만 다른 후보를 한 카드로 합쳤을 때 가장 오래 걸리는 쪽의 분(transit-candidates.md §6).
     * [minutes] 보다 크면 "34~36분" 처럼 범위로 쓴다. 합치지 않았거나 구버전 서버면 null.
     */
    @SerializedName("minutes_max") val minutesMax: Int? = null,
    /** [arriveBy] 를 보냈을 때의 출발 · 도착 시각(ISO 8601, BE-11). 구버전 서버 · 안 보냈으면 null (Partly AI-generated (Claude)) */
    @SerializedName("depart_at") val departAt: String? = null,
    @SerializedName("arrive_at") val arriveAt: String? = null,
    @SerializedName("distance_m") val distanceM: Int?,
    val transfers: Int = 0,
    /**
     * 요금. **null 이 정상이다** — 카카오가 환승 요금을 계산하지 못한 후보가
     * 섞여 온다. 0 으로 바꾸면 "무료" 로 잘못 보인다.
     */
    val fare: Int?,
    /** "2호선 → 5513" */
    val detail: String?,
    /** "23분 · 5.1km · 환승 1회 · 1,550원" */
    val summary: String?,
    /** "가장 빠름" / "환승 없음" / "가장 저렴". 없으면 빈 문자열 */
    val reason: String?,
    /**
     * 카드 배지 여러 개. 예 ["최단 시간", "최소 비용"]. 한 후보가 여러 기준을
     * 동시에 만족할 수 있어 목록이다. 서버가 아직 보내지 않으면 null 이고
     * 그때는 [reason] 하나를 쓴다(task.md B-4).
     */
    val badges: List<String>? = null,
    /**
     * 자전거만: 전체 거리 중 자전거도로 비율(0~100). 카카오 안내 문장으로 서버가
     * 추정한다(task.md 13-0, B-4). 서버가 아직 보내지 않으면 null 이고 칸을 그리지 않는다.
     */
    @SerializedName("bike_road_percent") val bikeRoadPercent: Int? = null,
    val source: String?,
    /**
     * 구간 목록. 앱이 가로 막대로 그린다.
     *
     * **타입이 nullable 인 것이 의도다.** Gson 은 Kotlin 기본값을 모른다 —
     * `= emptyList()` 를 써도 JSON 에 `segments` 키가 없으면 이 필드는 null 로
     * 남고, 컴파일러는 non-null 이라 믿고 널 검사를 지운다. 그러면 첫 접근에서
     * `NullPointerException` 이 난다.
     *
     * 실제로 그렇게 터졌다. 배포 서버가 아직 이 필드를 내리지 않는 상태에서
     * 경로 선택 화면이 "알 수 없는 오류(NullPointerException)" 로 죽었다.
     * 같은 함정을 디스크 쪽에서는 [com.swpp.wakeup.data.local.DiskCompat] 이
     * 다루는데, 네트워크 DTO 는 그 보호 밖에 있었다.
     *
     * 그래서 기본값 대신 **null 을 타입으로 인정한다.** 그러면 컴파일러가
     * 쓰는 자리마다 처리를 강제한다. 구버전 서버 응답과 `steps` 가 없는
     * 후보가 모두 이 경로로 들어온다.
     */
    val segments: List<RouteSegmentDto>? = null,
    /** 도보·자전거 미리보기. 구버전 응답의 누락/null 도 같은 파서로 받는다. */
    val path: JsonElement? = null,
    /** 서버가 출발지·도착지와 실제 경로 정보로 만든 안내. 구버전은 null. */
    val guide: String? = null,
    /**
     * 이 카드로 합친 후보들의 key. 자동차 추천 경로는 `["car", "car:<주요 도로>"]` 다(P29). 구버전 서버면 null.
     * (Partly AI-generated (Claude))
     */
    @SerializedName("member_keys") val memberKeys: List<String>? = null,
    /**
     * 대표 대중교통 7개 밖이거나 너무 느린 경로(서버 0.23.0, alpha-feedback-server.md §1). 대표 뒤에 따로 분 순으로
     * 온다. 실시간 도착(`arrivals`)이 없고 비교 배지가 없을 수 있다. 구버전 서버는 주지 않아 null 이고 그때는 대표로 본다.
     * (Partly AI-generated (Claude))
     */
    val extra: Boolean? = null,
) {
    val routePoints: List<List<Double>> get() = path.toLatLngPairs()
}

// Partly AI-generated (Claude)
/**
 * 이동 구간 하나.
 *
 * 색을 서버가 정하지 않는다. [kind] 와 [vehicleType] 만 받아서 앱이 고른다 —
 * 다크 모드 색을 손볼 때마다 서버를 배포해야 하면 못 고친다.
 */
data class RouteSegmentDto(
    /**
     * `walk` / `wait` / `bus` / `subway` / `car` / `bicycle`
     *
     * nullable 인 이유는 [RouteCandidateDto.segments] 와 같다 — Gson 은 키가
     * 없으면 non-null 선언을 무시하고 null 을 넣는다.
     */
    val kind: String?,
    val seconds: Int,
    /** "도보" / "대기" / "5511" / "2호선" */
    val label: String?,
    /** 노선명. "5511", "2호선". 도보·대기면 없다 */
    val vehicle: String?,
    /**
     * 버스 종류. "지선" / "간선" / "광역" / "순환" / "마을".
     *
     * 이것이 버스 색을 가른다. 지하철은 [vehicle] 의 노선명이 색을 정하므로
     * 비어 있다.
     */
    @SerializedName("vehicle_type") val vehicleType: String?,
    /**
     * 도시철도 권역. `metro_seoul` / `metro_busan` / `metro_daegu` …
     *
     * 카카오는 서울 1호선과 부산 1호선을 둘 다 "1호선" 으로만 준다. 이 값이
     * 없으면 부산 1호선(주황)을 서울 1호선(파랑)으로 칠하게 된다.
     */
    val region: String?,
    /** 승차역부터 하차역까지 순서대로. 첫 항목이 승차, 마지막이 하차다. */
    val stops: List<String>?,
    /** "2호선 (신림 > 강남)" */
    val guidance: String?,
    /** 다음 차량, 그다음 차량. 실시간 API가 실패하면 null/빈 목록이다. */
    val arrivals: List<RouteArrivalDto>?,
    /** 버스의 평상시 배차간격. 지하철·미제공이면 null. */
    @SerializedName("headway_minutes") val headwayMinutes: Int?,
    /**
     * 같은 구간을 갈 수 있는 **다른 노선**(대체 버스). 카카오 `step.vehicles` 의
     * 두 번째부터다. 서버가 아직 보내지 않으면 null(task.md B-4).
     */
    @SerializedName("alt_vehicles") val altVehicles: List<AltVehicleDto>? = null,
)

// Partly AI-generated (Claude)
/** 대체 노선 하나. 버스 번호와 종류(색을 고른다). */
data class AltVehicleDto(
    val name: String?,
    @SerializedName("vehicle_type") val vehicleType: String?,
)

/** 실시간 차량 도착 하나. */
data class RouteArrivalDto(
    /** 정류장·역 도착까지 남은 초. */
    val seconds: Int?,
    /** "3분 20초 뒤 도착" */
    val message: String?,
    /** `seoul_subway` / `seoul_bus` */
    val source: String?,
    /** 버스만 "여유" / "보통" / "혼잡". 미제공이면 null. */
    val crowding: String?,
    /**
     * 지하철만 "급행" / "특급". 일반이거나 알 수 없으면 null.
     *
     * 급행이 사용자의 하차역을 지나치는지는 **서버도 모른다** — 서울 열린데이터
     * 응답에 정차 패턴이 없다. 그래서 이 값은 판단 재료일 뿐이고, 이것으로
     * 목록에서 열차를 지우면 안 된다.
     */
    @SerializedName("train_kind") val trainKind: String?,
    /** 막차인가. 지하철만. */
    @SerializedName("last_train") val lastTrain: Boolean?,
)

data class PlaceDto(
    val id: Long?,
    val name: String,
    val address: String?,
    val lat: Double,
    val lng: Double,
    @SerializedName("kakao_place_id") val kakaoPlaceId: String?,
)

data class EventTagDto(
    val id: Long?,
    val key: String,
    val label: String,
    @SerializedName("default_tau") val defaultTau: Double?,
    @SerializedName("penalty_shape") val penaltyShape: String?,
    /** 사용자가 만든 종류인가. 구버전 서버면 null */
    val custom: Boolean? = null,
)

// Partly AI-generated (Claude)
/** `POST /api/events/tags` 본문. `default_tau` 는 보내지 않아 서버가 프로필 기본을 쓴다. */
data class TagCreateRequest(val label: String)

// Partly AI-generated (Claude)
/** `PATCH /api/events/tags/{key}` 본문. 이름만 바꾼다(τ 는 보내지 않아 그대로 둔다). */
data class TagUpdateRequest(val label: String)

/**
 * 알람 계획.
 *
 * **[onTimeProbability] 는 null 일 수 있다.** 서버는 준비·이동 둘 다 변동 폭이 있을
 * 때만 확률을 만든다. 카카오 경로 응답에는 변동성 정보가 없다. null 이면 화면이
 * 확률 자리를 숨기거나 "아직 계산할 수 없음" 과 그 이유를 쓴다. 절대 0 이나
 * 임의값으로 바꿔 채우지 않는다.
 *
 * [status] 는 `ok` / `no_home` / `no_place` / `route_failed` 중 하나다.
 * `ok` 가 아니면 시각·분 필드가 전부 null 이다.
 */
data class AlarmPlanDto(
    val status: String,
    @SerializedName("status_label") val statusLabel: String?,
    @SerializedName("alarm_at") val alarmAt: String?,
    @SerializedName("depart_by") val departBy: String?,
    @SerializedName("arrive_at") val arriveAt: String?,
    @SerializedName("prep_minutes") val prepMinutes: Int?,
    @SerializedName("travel_minutes") val travelMinutes: Int?,
    @SerializedName("buffer_minutes") val bufferMinutes: Int?,
    @SerializedName("total_minutes") val totalMinutes: Int?,
    @SerializedName("tau_used") val tauUsed: Double?,
    @SerializedName("on_time_probability") val onTimeProbability: Int?,
    // --- 알람 직접 제어(iter4 BE-H3, 서버 0.21.0). 구버전 서버는 보내지 않아 null 이다 — Partly AI-generated (Claude)
    /**
     * **실제로 울릴 시각.** 직접 정한 시각 → (제안에 답을 기다리는 동안) 원래 시각 → 추천 시각 순으로 서버가 고른다.
     * 기기 알람과 화면의 알람 시각은 이것을 쓴다([ringAt]). [alarmAt] 은 추천 시각이다.
     */
    @SerializedName("effective_alarm_at") val effectiveAlarmAt: String? = null,
    /** 추천 시각(= [alarmAt]) */
    @SerializedName("recommended_alarm_at") val recommendedAlarmAt: String? = null,
    /** `"recommended"` | `"user"`. `user` 면 "직접 정한 시각" */
    @SerializedName("alarm_source") val alarmSource: String? = null,
    @SerializedName("user_alarm_at") val userAlarmAt: String? = null,
    @SerializedName("user_alarm_probability") val userAlarmProbability: Int? = null,
    /**
     * 울릴 시각에 일어나면 출발(`depart_by`)까지 준비할 수 있는 분(BE-H3f, 서버 0.22.0). 추천 시각이면 [prepMinutes] 와 같다.
     * 준비 단계가 없는 일정 · 구버전 서버면 null. (Partly AI-generated (Claude))
     */
    @SerializedName("effective_prep_minutes") val effectivePrepMinutes: Int? = null,
    /** (출발 − 울릴 시각) − 계획한 준비 시간(분). 음수면 그만큼 모자라고 양수면 남는다. 없으면 null */
    @SerializedName("prep_margin_minutes") val prepMarginMinutes: Int? = null,
    /** 울릴 시각에 일어날 때의 정시 도착 확률 */
    @SerializedName("effective_on_time_probability") val effectiveOnTimeProbability: Int? = null,
    /** 울릴 시각을 사용자가 확인했는가(BE-H3a). 이번에는 받기만 한다 */
    @SerializedName("alarm_confirmed") val alarmConfirmed: Boolean? = null,
    @SerializedName("alarm_confirmed_at") val alarmConfirmedAt: String? = null,
    /** 답을 기다리는 "바꿀까요" 제안(BE-H3d). 없거나 구버전 서버면 null */
    @SerializedName("alarm_proposal") val alarmProposal: AlarmProposalDto? = null,
    // Partly AI-generated (Claude)
    /**
     * 마지막 출발 시각(서버 0.23.0, alpha-feedback-server.md §2). 일정 시작 − 이동 예상(평균, 올림)이다. 버퍼도 τ 도
     * 빼지 않아 [departBy] 보다 늦다. 이때까지 나가지 않았으면 지금 나가도 늦는다. 이 시각에 "지금 나가도 늦어요"
     * 알람을 건다([com.swpp.wakeup.alarm.LateAlarmPlan]). 계산하지 못한 계획 · 구버전 서버면 null.
     */
    @SerializedName("last_depart_at") val lastDepartAt: String? = null,
    /**
     * [onTimeProbability] 가 null 인 **이유**. 화면이 구체적으로 안내해야
     * 사용자가 할 행동이 정해진다. 값마다 사용자가 할 일이 다르다.
     *
     * | 값 | 뜻 | 사용자가 할 일 |
     * | --- | --- | --- |
     * | `observed` | 준비·이동 둘 다 관측 기반. 확률이 있다 | — |
     * | `point_estimate` | 둘 다 점추정 | 루틴 블록을 등록한다 |
     * | `travel_variance_unknown` | 준비만 변동성 있음 | 이동 기록이 쌓이길 기다린다(전체 사용자 보정, R-3) |
     * | `prep_variance_unknown` | 이동만 변동성 있음 | 블록에 범위를 넣는다 |
     *
     * `status != ok` 면 빈 문자열이다.
     */
    @SerializedName("confidence_basis") val confidenceBasis: String?,
    @SerializedName("travel_mode") val travelMode: String?,
    @SerializedName("route_summary") val routeSummary: String?,
    /** 실제 계산에 쓴 경로 key */
    @SerializedName("route_key") val routeKey: String?,
    /** "2호선 → 5513" */
    @SerializedName("route_detail") val routeDetail: String?,
    /**
     * 경로 폴리라인. `[[lat, lng], ...]` 이고 최대 600점이다.
     *
     * 지도에 경로선을 그리고, 이동한 거리 비율로 진행률을 계산한다. 카카오
     * 정적 지도에는 선을 그리는 파라미터가 없어서(실측) 앱이 이 좌표를 화면에
     * 투영해 직접 그린다.
     *
     * 좌표를 못 받았으면 `null` 이거나 빈 배열이다. 그때는 지도와 진행률을
     * 그리지 않고 안내만 띄운다 — 알람 계산 자체는 그대로 성립한다.
     *
     * **`List<List<Double>>` 로 선언하지 않는다.** 그렇게 두면 서버가 이 자리에
     * 배열이 아닌 값을 주는 순간 Gson 이 `Expected BEGIN_ARRAY but was STRING`
     * 으로 터지고, 그 예외가 **응답 전체의 파싱을 깨뜨린다** — 일정 목록이 통째로
     * 날아가고 화면은 "오프라인" 으로 떨어진다. 실기기에서 그렇게 만났다(서버의
     * JSON 기본값이 배열이 아닌 문자열이었다).
     *
     * 원인은 서버에서 고쳤지만 선언을 느슨하게 남긴다. 경로선 하나가 앱 전체를
     * 못 쓰게 만드는 구조를 두지 않는다. [routePoints] 가 모양을 확인해 꺼낸다.
     */
    @SerializedName("route_path") val routePath: JsonElement? = null,
    /** `routePath` 를 따라간 길이(m). 좌표가 없으면 null */
    @SerializedName("route_distance_m") val routeDistanceM: Int?,

    /**
     * 지금 더 빠른 대안 경로의 key. 대안이 없으면 `null` 이거나 빈 문자열이다.
     *
     * **고른 경로를 바꾸는 값이 아니다.** 계산은 계속 [routeKey] 로 하고, 이건
     * 지도에 보라 실선으로 겹쳐 보여 주기만 한다 — 바꿀지는 사람이 정한다.
     *
     * **출발지 기준이다.** 이미 출발했으면 이 값을 쓰지 않고 `routes/live` 로
     * 현재 위치부터 다시 조회한다.
     */
    @SerializedName("alt_route_key") val altRouteKey: String? = null,
    /** 사람이 읽는 노선 이름. "9호선 → 2호선" */
    @SerializedName("alt_route_label") val altRouteLabel: String? = null,
    /**
     * 고른 경로보다 몇 분 빠른가.
     *
     * 대안의 **절대 소요시간이 아니다.** [travelMinutes] 는 서버에서 학습 보정과
     * τ 분위수를 거친 값이고 대안은 카카오 원값이어서, 두 수를 나란히 놓으면
     * 기준이 다른 비교가 된다. 그래서 서버가 원값끼리 뺀 차이만 내려 준다.
     * 앱에서 [travelMinutes] 로 다시 빼지 않는다.
     */
    @SerializedName("alt_faster_minutes") val altFasterMinutes: Int? = null,
    /**
     * 대안 경로의 폴리라인. [routePath] 와 같은 이유로 [JsonElement] 다.
     *
     * 이 자리에 배열이 아닌 값이 오면 Gson 이 응답 전체 파싱을 깨뜨린다.
     * [altRoutePoints] 가 모양을 확인해 꺼낸다.
     */
    @SerializedName("alt_route_path") val altRoutePath: JsonElement? = null,
    /**
     * 고른 경로가 그대로 쓰였는지.
     * - `null` — 고른 적이 없다(서버가 최단 경로를 씀)
     * - `true` — 고른 경로로 계산했다
     * - `false` — 그 경로가 사라져 대체했다. 화면이 알려야 한다
     */
    @SerializedName("route_choice_honored") val routeChoiceHonored: Boolean?,

    /**
     * 각 값의 출처. 무엇이 추정·보정값이고 무엇이 아직 고정값인지 구분한다.
     *
     * `travel_time_source` 는 `kakao_transit` 등 카카오 경로 추정이고, 이동 기록으로
     * 보정되면 `+observed_route`/`+observed_global` 이 붙는다(④ 이동 줄의 첫 마디),
     * `prep_source` 는 `onboarding`/`default`, `buffer_source` 는 `fixed`(기본값) 또는
     * `learned`(지각 이력으로 조정, [BUFFER_LEARNED]) 다.
     * 화면에서 "이건 학습된 값" 처럼 오해하지 않게 서버가 명시해 준다.
     */
    @SerializedName("prep_source") val prepSource: String?,
    @SerializedName("buffer_source") val bufferSource: String?,
    @SerializedName("travel_time_source") val travelTimeSource: String?,
    /** 실제 이동 보정에 쓴 표본 수. 구버전 응답에서는 null. */
    @SerializedName("travel_sample_count") val travelSampleCount: Int? = null,

    /**
     * 준비 시간을 블록별로 쪼갠 내역. 루틴 블록이 없으면 **빈 배열**이다.
     *
     * 합이 [prepMinutes] 와 다를 수 있다. 병렬 블록은 합이 아니라 max 로
     * 들어가고, 각 행은 반올림된 값이다. 화면에서 합을 다시 계산하지 않는다.
     */
    @SerializedName("prep_breakdown") val prepBreakdown: List<PrepBlockDto>? = null,

    /**
     * 이 계획을 계산한 시각(ISO 8601). 계산 전이면 null.
     *
     * **표시해야 하는 값이다.** 앱이 임박한 일정의 경로를 15분마다 다시 계산하고
     * (`RouteRefreshWorker`) 그때 알람 시각과 이동 시간이 바뀐다. 이 값이 없으면
     * 사용자는 화면의 숫자가 방금 받은 것인지 어제 계산한 것인지 알 수 없다.
     */
    @SerializedName("computed_at") val computedAt: String? = null,
) {
    /**
     * [routePath] 를 좌표 쌍 목록으로. 모양이 아니면 빈 목록이다.
     *
     * 배열 안의 항목도 하나씩 확인한다. `[[37.5, 127.0], "쓰레기"]` 처럼 섞여
     * 와도 읽을 수 있는 점만 가져온다 — 좌표 하나가 지도를 통째로 없애지 않는다.
     */
    val routePoints: List<List<Double>> get() = routePath.toLatLngPairs()

    /** [altRoutePath] 를 좌표 쌍 목록으로. [routePoints] 와 같은 규칙이다. */
    val altRoutePoints: List<List<Double>> get() = altRoutePath.toLatLngPairs()

    companion object {
        const val STATUS_OK = "ok"
        const val STATUS_NO_HOME = "no_home"
        const val STATUS_NO_PLACE = "no_place"
        const val STATUS_ROUTE_FAILED = "route_failed"

        /** [confidenceBasis] 의 값. 서버 `apps/planning/estimators.py` 와 짝이다. */
        const val BASIS_OBSERVED = "observed"
        const val BASIS_POINT_ESTIMATE = "point_estimate"
        const val BASIS_TRAVEL_UNKNOWN = "travel_variance_unknown"
        const val BASIS_PREP_UNKNOWN = "prep_variance_unknown"

        /**
         * 준비 단계가 없는 일정이고 이동에도 변동성이 없다.
         *
         * [BASIS_TRAVEL_UNKNOWN] 과 다르다. 그쪽은 "준비는 분포가 있는데 이동이
         * 없다" 는 뜻이라 문구가 어긋난다.
         */
        const val BASIS_TRAVEL_ONLY = "travel_only"

        /** [AlarmPlanDto.prepSource] 의 값. */
        /** 안전 버퍼를 지각 이력으로 조정했다. 아니면 `fixed` */
        const val BUFFER_LEARNED = "learned"
        const val BUFFER_FIXED = "fixed"

        const val PREP_OBSERVED = "observed"
        const val PREP_DECLARED_RANGE = "declared_range"
        const val PREP_DECLARED_POINT = "declared_point"
        const val PREP_ONBOARDING = "onboarding"
        const val PREP_FIXED = "fixed"

        /**
         * 집에서 출발하는 일정이 아니라 준비 단계가 **해당되지 않는다.**
         *
         * 0분과 다르다. 0분은 "준비를 순식간에 한다" 로 읽힌다. 이 값이면 계산
         * 방법에서 준비 항목을 빼고, 진행 단계에서도 "준비 중" 을 건너뛴다.
         */
        const val PREP_NOT_FROM_HOME = "not_from_home"
    }
}

/**
 * 숫자로 읽을 수 있으면 숫자, 아니면 null.
 *
 * `asDouble` 은 문자열·객체에 대고 예외를 던진다. 좌표 하나 때문에 경로 전체를
 * 잃지 않으려면 던지지 말고 걸러야 한다.
 */
private fun JsonElement.asDoubleOrNull(): Double? =
    runCatching { if (isJsonPrimitive) asDouble else null }.getOrNull()

/**
 * 느슨하게 받은 JSON 을 `[[lat, lng], ...]` 로. 모양이 아니면 빈 목록이다.
 *
 * 배열 안의 항목도 하나씩 확인한다. `[[37.5, 127.0], "쓰레기"]` 처럼 섞여 와도
 * 읽을 수 있는 점만 가져온다 — 좌표 하나가 지도를 통째로 없애지 않는다.
 *
 * 고른 경로와 대안 경로가 **같은 규칙**을 쓰게 한 곳에 둔다. 한쪽만 방어하면
 * 나중에 추가한 쪽이 응답 전체를 깨뜨리는 자리가 된다.
 */
private fun JsonElement?.toLatLngPairs(): List<List<Double>> {
    val array = this?.takeIf { it.isJsonArray }?.asJsonArray ?: return emptyList()
    return array.mapNotNull { item ->
        val pair = item?.takeIf { it.isJsonArray }?.asJsonArray ?: return@mapNotNull null
        if (pair.size() != 2) return@mapNotNull null
        val lat = pair[0].asDoubleOrNull() ?: return@mapNotNull null
        val lng = pair[1].asDoubleOrNull() ?: return@mapNotNull null
        listOf(lat, lng)
    }
}

/**
 * 준비 시간 블록 한 줄. 서버 `estimators.py` 의 breakdown 항목과 짝이다.
 *
 * [minutes] 는 **분포의 평균**이라 소수다. 신고한 범위([declaredMin]~[declaredMax])
 * 와 다를 수 있다 — 관측이 쌓이면 베이지안 갱신으로 평균이 이동한다.
 * 그 차이가 "학습이 되고 있다" 는 증거라서 화면이 둘을 나란히 보여준다.
 */
data class PrepBlockDto(
    @SerializedName("block_id") val blockId: Long?,
    val name: String,
    val minutes: Double,
    @SerializedName("declared_min") val declaredMin: Int?,
    @SerializedName("declared_max") val declaredMax: Int?,
    val parallelizable: Boolean = false,
    @SerializedName("drop_cost") val dropCost: String? = null,
    /** 이 블록에 쌓인 관측 수. 0 이면 신고값만 쓰고 있다 */
    @SerializedName("observation_count") val observationCount: Int = 0,
    /** `observed` 또는 `declared` */
    val source: String? = null,
)

/** 캘린더 가져오기 요청. 서버 `CalendarImportSerializer` 와 짝이다. */
data class CalendarImportRequest(
    val events: List<CalendarEventInput>,
) {
    companion object {
        /** 서버 배치 상한. 넘기면 400 이다 */
        const val MAX_ITEMS = 50
    }
}

data class CalendarEventInput(
    /**
     * 중복 방지의 축. 같은 값을 다시 보내면 서버가 갱신만 한다.
     *
     * 앱은 `"<캘린더 이벤트 id>:<시작 밀리초>"` 를 쓴다. 반복 일정은 발생분마다
     * 같은 이벤트 id 를 공유하므로 id 만으로는 매주 수업이 한 건으로 합쳐진다.
     */
    @SerializedName("external_id") val externalId: String,
    val title: String,
    /** ISO 8601 (오프셋 포함) */
    @SerializedName("start_at") val startAt: String,
    /** 좌표로 해석된 장소. 없으면 서버 계획이 `no_place` 가 된다 */
    val place: PlaceInput? = null,
    @SerializedName("tag_key") val tagKey: String? = null,
)

data class CalendarImportResponse(
    val created: Int = 0,
    val updated: Int = 0,
    val unchanged: Int = 0,
    /**
     * 실제로 알람을 다시 계산한 건수.
     *
     * 이 값이 곧 소모한 카카오 경로 쿼터다. 화면에 보여 줄 필요는 없지만
     * 로그로 남겨야 "왜 쿼터가 말랐는지" 를 나중에 설명할 수 있다.
     */
    val recomputed: Int = 0,
    val results: List<EventDto> = emptyList(),
)

/**
 * 장소 검색 한 페이지.
 *
 * 전부 기본값을 둔다. Gson 은 응답에 없는 필드를 그냥 두므로, 서버가 옛
 * 버전이면(키가 없으면) 기본값으로 떨어져야 한다 — non-null 로 선언하고
 * 기본값을 안 주면 null 이 박혀 다음 접근에서 죽는다.
 */
data class PlaceSearchResponse(
    val results: List<PlaceSearchItem> = emptyList(),
    val page: Int = 1,
    /**
     * 카카오가 말하는 전체 건수.
     *
     * **화면에 이 숫자를 그대로 쓰면 안 된다.** "카페" 는 14만이 오는데 실제로
     * 받아 볼 수 있는 것은 [reachableCount] 까지다. 목록이 45건에서 끝나는데
     * 옆에 14만이 적히면 사용자는 앱이 고장난 것으로 읽는다.
     */
    @SerializedName("total_count") val totalCount: Int = 0,
    /** 실제로 받아 볼 수 있는 건수. 카카오는 45건까지만 페이지로 준다 */
    @SerializedName("reachable_count") val reachableCount: Int = 0,
    /** 다음 페이지가 없다. "더 보기" 를 그릴지 판단하는 값 */
    @SerializedName("is_end") val isEnd: Boolean = true,
    /**
     * 실제로 적용된 정렬.
     *
     * 거리순을 요청해도 기준 좌표가 없으면 서버가 정확도순으로 내린다. 화면이
     * 고른 것과 다를 수 있으므로 응답을 따른다.
     */
    val sort: String = SORT_ACCURACY,
    val degraded: Boolean = false,
) {
    companion object {
        const val SORT_ACCURACY = "accuracy"
        const val SORT_DISTANCE = "distance"
    }
}

/**
 * 좌표 → 주소 결과.
 *
 * [result] 가 null 인 경우가 두 가지다. [degraded] 가 true 면 카카오 호출이
 * 실패한 것이고, false 면 그 좌표에 주소가 없는 것이다(바다·국외). 화면이
 * "잠시 후 다시" 와 "여기는 주소가 없음" 을 구분해야 하므로 서버가 나눠 준다.
 */
data class PlaceReverseResponse(
    val result: PlaceSearchItem? = null,
    val degraded: Boolean = false,
)

// Partly AI-generated (Claude)
/** `GET /api/routes/history` 응답. 앱이 지금 쓰는 필드만 받는다 */
data class RouteHistoryResponse(val results: List<RouteHistoryItemDto> = emptyList())

data class RouteHistoryItemDto(
    val destination: RouteHistoryEndpointDto? = null,
    @SerializedName("route_key") val routeKey: String? = null,
    @SerializedName("last_trip_at") val lastTripAt: String? = null,
)

/** `kind` 는 도착지면 `home` · `place` */
data class RouteHistoryEndpointDto(
    val kind: String? = null,
    val name: String? = null,
    val label: String? = null,
    val address: String? = null,
    val lat: Double? = null,
    val lng: Double? = null,
    @SerializedName("kakao_place_id") val kakaoPlaceId: String? = null,
)

data class PlaceSearchItem(
    @SerializedName("kakao_place_id") val kakaoPlaceId: String?,
    val name: String,
    val address: String?,
    val lat: Double,
    val lng: Double,
    /** 업종 전체 경로. 예 "가정,생활 > 여가시설 > 게임방,PC방" */
    val category: String?,
    /**
     * 업종 한 마디. 목록의 칩에 쓴다. 예 "게임방,PC방"
     *
     * 전체 경로는 이름과 한 줄에 들어가지 못한다. 서버가 짧은 쪽을 만들어
     * 준다 — 카카오의 `category_group_name` 이 자주 비어서 전체 경로의
     * 마지막 조각으로 보완한 값이다.
     */
    @SerializedName("category_group") val categoryGroup: String? = null,
    /**
     * 기준 좌표에서의 거리(m). 좌표를 보내지 않았으면 null.
     *
     * 같은 이름의 지점이 여러 개일 때 이것으로 고른다. "레드포스PC" 가 셋이면
     * 이름만으로는 구분할 수 없다.
     */
    @SerializedName("distance_m") val distanceM: Int? = null,
    /** 지번 주소. 도로명으로 못 찾는 곳이 있어 함께 받는다 */
    @SerializedName("jibun_address") val jibunAddress: String? = null,
    val phone: String? = null,
    /**
     * 카카오맵 장소 페이지.
     *
     * **평점·사진·영업시간이 있는 유일한 곳이다.** 카카오 로컬 API 응답에는
     * 그 값들이 아예 없다(응답 필드 12개를 확인했다). 별을 지어내는 대신
     * 이 링크로 보낸다.
     */
    @SerializedName("place_url") val placeUrl: String? = null,
) {
    /** 목록에 쓸 거리 문구. 거리를 모르면 null */
    val distanceLabel: String?
        get() {
            val m = distanceM ?: return null
            return if (m < 1000) "${m}m" else "%.1fkm".format(m / 1000.0)
        }
}

data class ProfileDto(
    @SerializedName("home_lat") val homeLat: Double?,
    @SerializedName("home_lng") val homeLng: Double?,
    @SerializedName("home_label") val homeLabel: String?,
    @SerializedName("has_home") val hasHome: Boolean,
    @SerializedName("default_tau") val defaultTau: Double?,
    @SerializedName("onboarding_prep_min") val onboardingPrepMin: Int?,
    val timezone: String?,
    @SerializedName("recomputed_plans") val recomputedPlans: Int? = null,
    /**
     * 이 계정이 첫 실행 안내 · 홈 코치마크를 본 시각(iter4 H2-4, docs/iter4/first-run-guide-api.md). 안 봤거나
     * 서버가 이 필드를 모르면 null. (Partly AI-generated (Claude))
     */
    @SerializedName("intro_seen_at") val introSeenAt: String? = null,
    @SerializedName("coachmark_seen_at") val coachmarkSeenAt: String? = null,
)

// --- 요청 -------------------------------------------------------------------

data class EventCreateRequest(
    val title: String,
    @SerializedName("start_at") val startAt: String,
    val place: PlaceInput? = null,
    @SerializedName("tag_key") val tagKey: String? = null,
    /**
     * 고른 경로의 key 만 보낸다. **소요시간은 보내지 않는다** — 서버가 그 값을
     * 신뢰하면 조작할 수 있고, 배차가 바뀌면 낡은 값이 된다. 서버가 key 로
     * 해당 수단을 다시 조회한다.
     */
    @SerializedName("route_key") val routeKey: String? = null,
    /**
     * 집이 아닌 곳에서 출발할 때의 출발지. null 이면 서버가 프로필 집을 쓴다.
     *
     * **경로 선택 때 쓴 출발지와 반드시 같아야 한다.** 보내지 않으면 서버가
     * 집 좌표로 [routeKey] 를 다시 풀어 다른 경로의 소요시간으로 알람을 잡는다.
     */
    @SerializedName("origin_lat") val originLat: Double? = null,
    @SerializedName("origin_lng") val originLng: Double? = null,
    @SerializedName("origin_label") val originLabel: String? = null,
    @SerializedName("destination_is_home") val destinationIsHome: Boolean = false,
    /** 0 = 월요일 / 6 = 일요일. 비어 있으면 한 번짜리 일정이다. */
    @SerializedName("repeat_weekdays") val repeatWeekdays: List<Int> = emptyList(),
    /**
     * 집이 아닌 출발지에서도 준비 시간을 넣는가(docs/iter3/include-prep-api.md). 켜면 true,
     * 끄면 null(보내지 않음 = 출발지로 정함: 집이면 넣고 따로 골랐으면 뺌). 구버전 서버는 무시한다.
     */
    @SerializedName("include_prep") val includePrep: Boolean? = null,
    /**
     * 같은 요청을 다시 보내도 일정이 둘이 되지 않게 하는 값(docs/iter3/event-create-errors.md §3).
     * 추가 화면이 새로 열릴 때 UUID 를 만들고, 다시 시도는 같은 값을 쓴다. 수정(PATCH)에는 보내지 않는다.
     * 구버전 서버는 모르는 필드로 무시한다. (Partly AI-generated (Claude))
     */
    @SerializedName("client_request_id") val clientRequestId: String? = null,
    /**
     * 출발지가 저장한 집이면 그 id(docs/iter3/saved-places-api.md). 서버가 좌표·이름을 그 집에서 채우고
     * 보낸 좌표보다 앞선다. 좌표도 함께 보낸다(구버전 서버는 이 필드를 무시하고 좌표를 쓴다). null 이면 보내지 않는다.
     * (Partly AI-generated (Claude))
     */
    @SerializedName("origin_place_id") val originPlaceId: Long? = null,
)

data class EventUpdateRequest(
    val title: String? = null,
    @SerializedName("start_at") val startAt: String? = null,
    val place: PlaceInput? = null,
    @SerializedName("tag_key") val tagKey: String? = null,
    @SerializedName("route_key") val routeKey: String? = null,
    @SerializedName("alarm_enabled") val alarmEnabled: Boolean? = null,
    @SerializedName("tau_override") val tauOverride: Double? = null,
    @SerializedName("destination_is_home") val destinationIsHome: Boolean? = null,
)

data class PlaceInput(
    val name: String,
    val lat: Double,
    val lng: Double,
    val address: String? = null,
    @SerializedName("kakao_place_id") val kakaoPlaceId: String? = null,
)

data class ProfileUpdateRequest(
    @SerializedName("home_lat") val homeLat: Double? = null,
    @SerializedName("home_lng") val homeLng: Double? = null,
    @SerializedName("home_label") val homeLabel: String? = null,
    @SerializedName("onboarding_prep_min") val onboardingPrepMin: Int? = null,
    /** 안내 · 코치마크를 본 시각(ISO). null 이면 보내지 않는다(Gson 이 null 을 뺀다). (Partly AI-generated (Claude)) */
    @SerializedName("intro_seen_at") val introSeenAt: String? = null,
    @SerializedName("coachmark_seen_at") val coachmarkSeenAt: String? = null,
)

// Partly AI-generated (Claude)
/**
 * `PUT /api/events/{id}/alarm/time` 본문. 시각에는 오프셋을 붙인다(`2026-11-17T08:10:00+09:00`).
 * [scope] 가 `following` 이면 이 회차와 이후 회차 모두(같은 간격, 서버 0.23.0). null 이면 보내지 않는다(그 회차만)
 */
data class AlarmTimeRequest(
    @SerializedName("alarm_at") val alarmAt: String,
    @SerializedName("scope") val scope: String? = null,
)

/** `POST …/alarm/confirm` 본문. 화면에 보인 울릴 시각. null 이면 지금 울릴 시각을 그대로 확인한다 */
data class AlarmConfirmRequest(@SerializedName("alarm_at") val alarmAt: String?)

// Partly AI-generated (Claude)
/** `POST …/alarm/proposal/accept|reject` 본문. 받은 제안 시각을 그대로 보낸다 */
data class AlarmProposalAnswer(@SerializedName("proposed_alarm_at") val proposedAlarmAt: String?)

/**
 * "바꿀까요" 제안(서버 계약 `docs/iter4/server-alarm-control.md` 2절). 시각은 모두 오프셋이 붙은 ISO.
 *
 * @property kind `recommended_moved`(추천 알람이 5분 넘게 움직임) · `user_low_probability`(직접 정한 시각의 확률이 70% 미만)
 * @property moveMinutes `proposed − current`(분). 음수 = 앞당기기, 양수 = 늦추기
 * @property answerBy 답할 마감. 그때까지 답이 없으면 기기가 더 이른 쪽으로 다시 건다(6절)
 */
data class AlarmProposalDto(
    val kind: String? = null,
    @SerializedName("current_alarm_at") val currentAlarmAt: String? = null,
    @SerializedName("proposed_alarm_at") val proposedAlarmAt: String? = null,
    @SerializedName("move_minutes") val moveMinutes: Int? = null,
    val reason: String? = null,
    @SerializedName("reason_text") val reasonText: String? = null,
    @SerializedName("keep_probability") val keepProbability: Int? = null,
    @SerializedName("change_probability") val changeProbability: Int? = null,
    @SerializedName("created_at") val createdAt: String? = null,
    @SerializedName("answer_by") val answerBy: String? = null,
)

/**
 * 실제로 울릴 시각. 서버가 [AlarmPlanDto.effectiveAlarmAt] 을 주면 그것, 구버전 서버면 [AlarmPlanDto.alarmAt].
 * 기기 알람 · 홈 · ④ 의 알람 시각은 모두 이것을 쓴다(iter4 BE-H3, 서버 계약 8절).
 */
val AlarmPlanDto.ringAt: String? get() = effectiveAlarmAt ?: alarmAt

/** [ringAt] 에 일어날 때의 정시 도착 확률 */
val AlarmPlanDto.ringProbability: Int?
    get() = if (effectiveAlarmAt != null) effectiveOnTimeProbability else onTimeProbability

/** 사용자가 직접 정한 시각으로 울리는가 */
val AlarmPlanDto.isUserAlarm: Boolean get() = alarmSource == "user"
