package com.swpp.wakeup.data.repository

import com.swpp.wakeup.domain.model.ProbabilityRule
import com.swpp.wakeup.data.remote.AlarmConfirmRequest
import com.swpp.wakeup.data.remote.AlarmTimeRequest
import com.swpp.wakeup.data.remote.isUserAlarm
import com.swpp.wakeup.data.remote.ringProbability
import com.swpp.wakeup.data.remote.ringAt
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.SystemClock
import android.util.Log
import com.swpp.wakeup.BuildConfig
import com.swpp.wakeup.calendar.CalendarEvent
import com.swpp.wakeup.data.local.OfflineCache
import com.swpp.wakeup.data.remote.AlarmPlanDto
import com.swpp.wakeup.data.remote.ApiClient
import com.swpp.wakeup.data.remote.CalendarEventInput
import com.swpp.wakeup.data.remote.CalendarImportRequest
import com.swpp.wakeup.data.remote.CalendarImportResponse
import com.swpp.wakeup.data.remote.EventCreateRequest
import com.swpp.wakeup.data.remote.EventDto
import com.swpp.wakeup.data.remote.EventUpdateRequest
import com.swpp.wakeup.data.remote.EventTagDto
import com.swpp.wakeup.data.remote.TagCreateRequest
import com.swpp.wakeup.data.remote.TagUpdateRequest
import com.swpp.wakeup.data.remote.EventsApi
import com.swpp.wakeup.data.remote.LiveRouteRequest
import com.swpp.wakeup.data.remote.PlaceInput
import com.swpp.wakeup.data.remote.PlaceSearchItem
import com.swpp.wakeup.data.remote.PlaceSearchResponse
import com.swpp.wakeup.data.remote.PrepBlockDto
import com.swpp.wakeup.data.remote.ProfileApi
import com.swpp.wakeup.data.remote.ProfileDto
import com.swpp.wakeup.data.remote.ProfileUpdateRequest
import com.swpp.wakeup.data.remote.RouteArrivalDto
import com.swpp.wakeup.data.remote.RouteCandidateDto
import com.swpp.wakeup.data.remote.RouteCandidateResponse
import com.swpp.wakeup.data.remote.RouteSegmentDto
import com.swpp.wakeup.data.remote.RerouteRequest
import com.swpp.wakeup.data.remote.SwitchSuggestionDto
import com.swpp.wakeup.domain.model.RerouteAlert
import com.swpp.wakeup.domain.model.SwitchSuggestion
import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.domain.model.AlarmTimeChoice
import com.swpp.wakeup.domain.model.AlarmSchedule
import com.swpp.wakeup.domain.model.ConfidenceView
import com.swpp.wakeup.domain.model.FasterRoute
import com.swpp.wakeup.domain.model.HomeList
import com.swpp.wakeup.domain.model.ImportCandidate
import com.swpp.wakeup.domain.model.LiveRoute
import com.swpp.wakeup.domain.model.PlanRow
import com.swpp.wakeup.domain.model.PrepBlockLine
import com.swpp.wakeup.domain.model.RiskOptionsView
import com.swpp.wakeup.domain.model.ScheduledBlock
import com.swpp.wakeup.domain.model.RouteArrival
import com.swpp.wakeup.domain.model.RouteChoice
import com.swpp.wakeup.domain.model.RouteMode
import com.swpp.wakeup.domain.model.RouteOption
import com.swpp.wakeup.domain.model.RouteSegment
import com.swpp.wakeup.domain.model.RouteSegments
import com.swpp.wakeup.domain.model.RouteBasis
import com.swpp.wakeup.domain.model.StaticMapScale
import com.swpp.wakeup.domain.model.UpcomingEvent
import com.swpp.wakeup.sensing.GeoPoint
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import retrofit2.Response
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/**
 * 일정 저장소.
 *
 * 규칙 — **예외를 밖으로 던지지 않는다.** 실패는 [Result.Failure] 로 감싼다.
 * `AuthRepository` 와 같은 방침이고 back-spec 7절의 서버측 규칙과 같은 방향이다.
 *
 * 서버 → 화면 매핑이 전부 여기에 있다. 화면은 표시 문자열만 받는다.
 */
class EventRepository(
    private val api: EventsApi = ApiClient.events,
    private val profileApi: ProfileApi = ApiClient.profile,
    /**
     * 오프라인 캐시. null 이면 캐시 없이 동작한다(테스트·초기화 전).
     *
     * **정본이 아니다.** 서버 조회가 성공하면 그 결과로 덮어쓰고, 실패했을
     * 때만 읽는다. 캐시를 먼저 보여주고 나중에 갱신하는 방식(stale-while-revalidate)
     * 은 쓰지 않는다 — 알람 시각이 화면에서 한 번 바뀌면 사용자가 어느 쪽을
     * 믿어야 할지 알 수 없다.
     */
    private val cache: OfflineCache? = null,
    /** 지금 시각(epoch ms). 테스트가 시계를 고정할 때만 바꾼다 */
    private val nowMillis: () -> Long = System::currentTimeMillis,
    /** Owner-scoped plan fallback. Separate from API reads so strict reads never consult it. */
    private val cachedPlanEvent: suspend (Long) -> EventDto? = { cache?.event(it) },
) {

    sealed interface Result<out T> {
        data class Success<T>(val data: T) : Result<T>

        /**
         * [fields] 는 서버 `error.details` 의 필드별 문구다(첫 항목). 없으면 빈 맵.
         * 화면이 오류를 그 입력 줄 아래에 붙일 때 쓴다(예: 가까운 출발·도착 400 의
         * `destination`). 기본값이 있어 기존 호출부는 그대로다.
         *
         * [status] 는 HTTP 상태(응답이 없었으면 null), [errorCode] 는 서버 `error.code`,
         * [network] 는 통신 자체가 실패했는가(연결·시간 초과). 저장 실패 안내가 종류를 가른다.
         * (Partly AI-generated (Claude))
         */
        data class Failure(
            val message: String,
            val fields: Map<String, String> = emptyMap(),
            val status: Int? = null,
            val errorCode: String? = null,
            val network: Boolean = false,
        ) : Result<Nothing>
    }

    /**
     * 홈 화면이 한 번에 필요한 것.
     *
     * [events] 는 **시각으로 거르지 않은** 목록이다. 무엇이 보이는지는 지금 시각에
     * 달려 있어서 화면이 [viewAt] 으로 그때그때 정한다([HomeList]). 불러올 때 한 번만
     * 거르면 화면을 켜 둔 동안 지난 일정이 남는다.
     */
    data class HomeData(
        /** 응답의 일정 전부(시작 순). 화면 목록은 [viewAt] 으로 만든다 */
        val events: List<UpcomingEvent>,
        val hasHome: Boolean,
        val homeLabel: String?,
        /**
         * 집 좌표. 둘 다 있거나 둘 다 없다(서버 제약 `accounts_profile_home_pair`).
         *
         * 화면에 숫자로 보여 줄 값이 아니다. 출발지·도착지의 "집" 버튼이
         * [PlaceSearchItem] 을 만들려면 좌표가 필요해서 올린다 — 예전에는
         * 좌표가 저장소 안쪽(`toSchedule`)에만 있어서 UI 가 집을 고를 수 없었다.
         */
        val homeLat: Double?,
        val homeLng: Double?,
        /**
         * 사용자가 답한 평소 준비 시간(분). **null 이면 아직 답하지 않은 것이다.**
         *
         * 서버 기본값을 두지 않고 null 로 남긴다. 30 을 넣어 두면 "답한 30분" 과
         * "안 물어봐서 30분" 이 구분되지 않아, 온보딩을 보여 줄지 판단할 근거가
         * 사라진다. 추정기는 null 일 때만 30 으로 떨어진다.
         */
        val onboardingPrepMin: Int?,
        /**
         * 이 계정이 첫 실행 안내 · 홈 코치마크를 봤는가(서버 `intro_seen_at` · `coachmark_seen_at`, iter4 H2-4).
         * 서버가 이 필드를 모르면 false 다. 기기 기록과 합치는 규칙은 `GuideSeenRules`. (Partly AI-generated (Claude))
         */
        val introSeen: Boolean = false,
        val coachmarkSeen: Boolean = false,
        /**
         * 실제로 `AlarmManager` 에 등록할 목록.
         *
         * 화면용 [events] 와 따로 만든다. 등록에는 epoch 밀리초와 좌표가
         * 필요한데 표시 문자열("7:40")에서는 되돌릴 수 없다.
         */
        val schedules: List<AlarmSchedule>,

        /**
         * 이 데이터가 캐시에서 왔는가.
         *
         * **호출부는 이때 알람을 다시 등록해서는 안 된다.** `AlarmScheduler.sync`
         * 는 받은 목록으로 등록 상태를 갈아 끼우므로, 오래된 사본으로 부르면
         * 이미 맞게 걸린 알람을 취소하거나 미뤄 둔 알람을 되돌린다. 오프라인일
         * 때 등록된 알람은 이미 온라인에서 맞춰 둔 것이라 손댈 이유가 없다.
         */
        val fromCache: Boolean = false,
        /** "12분 전 정보". 캐시에서 왔을 때만 채운다 */
        val ageLabel: String? = null,
        /** 일정의 도착지들. 알람 추가의 최근 도착지 칩을 고른다([com.swpp.wakeup.domain.model.RecentDestinations]) */
        val destinations: List<com.swpp.wakeup.domain.model.DestinationCandidate> = emptyList(),
    ) {
        // Partly AI-generated (Claude)
        /** [nowMillis] 시각의 홈 목록. 규칙은 [HomeList.view] 에 있다. */
        fun viewAt(
            nowMillis: Long,
            arrived: Set<Long> = emptySet(),
            device: Map<Long, AlarmSchedule> = emptyMap(),
            zone: ZoneId = ZoneId.systemDefault(),
        ): HomeList.View = HomeList.view(events, nowMillis, arrived, device, zone)

        // Partly AI-generated (Claude)
        /** 한 일정의 "안 감" 표시만 바꾼 사본. 서버는 저장했는데 목록을 다시 못 받았을 때 쓴다. */
        fun withSkipped(eventId: Long, skipped: Boolean): HomeData =
            copy(events = events.map { if (it.id == eventId) it.copy(skipped = skipped) else it })
    }

    /** "안 감" 표시·되돌리기의 결과. 서버가 지금 가진 일정과 알람 결정 화면용 계획(없으면 null). */
    data class SkipResult(val event: EventDto, val plan: AlarmPlanView?)

    /**
     * 홈 화면 데이터. **네트워크 우선, 실패하면 캐시.**
     *
     * 캐시를 먼저 그리고 나중에 갱신하지 않는다. 알람 시각이 화면에서 한 번
     * 바뀌면 사용자는 어느 쪽을 믿어야 할지 알 수 없고, 이 앱에서 그 혼란의
     * 대가는 지각이다.
     */
    suspend fun loadHome(): Result<HomeData> {
        val online = guard { loadHomeOnline() }
        if (online is Result.Success) return online

        // 네트워크가 실패했다. 사본으로라도 화면을 채운다 — 아침에 집을 나서야
        // 하는 사용자에게 "불러오지 못했어요" 만 보여주는 것은 도움이 안 된다.
        return loadHomeFromCache() ?: online
    }

    // Partly AI-generated (Claude)
    /**
     * 프로필과 일정을 **동시에** 받는다. 예전에는 차례로 불러 왕복이 두 번이었다(todo §1 후보 2).
     *
     * 일정은 지금 − 5시간부터만 받는다(`from`, 팀 결정 10-26). 지난 일정이 200건을 넘으면
     * 앞으로의 일정이 응답에서 잘리던 문제도 함께 없어진다. 보이는지는 여전히
     * [HomeList] 가 정한다 — 서버가 `from` 을 무시해도 화면은 맞다.
     */
    private suspend fun loadHomeOnline(): Result<HomeData> = coroutineScope {
        val profileCall = async { profileApi.get() }
        val pageCall = async { api.list(from = HomeList.serverFrom(nowMillis())) }
        val profileResponse = profileCall.await()
        val pageResponse = pageCall.await()
        // 둘 다 실패하면 예전처럼 프로필 쪽 문구를 쓴다.
        val profile = unwrap(profileResponse)
            ?: return@coroutineScope Result.Failure(errorMessage(profileResponse))
        val page = unwrap(pageResponse)
            ?: return@coroutineScope Result.Failure(errorMessage(pageResponse))
        val events = page.results

        // 성공한 응답만 캐시에 남긴다. 실패 응답을 쓰면 다음 오프라인에서
        // 빈 목록이 "일정 없음" 으로 보인다.
        cache?.saveProfile(profile)
        cache?.saveEvents(events)

        Result.Success(buildHome(events, profile, fromCache = false, ageLabel = null))
    }

    /**
     * 캐시로 홈을 만든다. 캐시가 없으면 null.
     *
     * 프로필이 없으면 포기한다. 집 좌표가 없으면 이동 추적 기준점을 만들 수
     * 없고, `hasHome` 을 추측하면 "집을 설정하라" 는 안내가 잘못 뜬다.
     */
    private suspend fun loadHomeFromCache(): Result<HomeData>? {
        val store = cache ?: return null
        if (!store.isUsable) return null

        val profile = store.profile() ?: return null
        val cached = store.events()
        if (!cached.hit) return null

        return Result.Success(
            buildHome(
                events = cached.items,
                profile = profile,
                fromCache = true,
                ageLabel = cached.ageLabel,
            )
        )
    }

    // Partly AI-generated (Claude)
    /** 온라인·오프라인이 **같은 매핑**을 타게 한 곳으로 모은다. */
    private fun buildHome(
        events: List<EventDto>,
        profile: ProfileDto,
        fromCache: Boolean,
        ageLabel: String?,
    ): HomeData {
        val zone = ZoneId.systemDefault()
        // 시각으로 거르지 않는다. 무엇이 보이는지는 화면이 지금 시각으로 정한다
        // ([HomeList]). 서버에서 지우지도 않는다 — 주간 리포트·관측 학습이 지난
        // 일정을 쓴다. 알람 등록([schedules])은 원래 미래 알람만 건다.
        val sorted = events.mapNotNull { it.toUpcoming(zone) }
            .sortedBy { it.startAtEpochSecond }

        return HomeData(
            events = sorted,
            hasHome = profile.hasHome,
            homeLabel = profile.homeLabel?.takeIf { it.isNotBlank() },
            homeLat = profile.homeLat,
            homeLng = profile.homeLng,
            onboardingPrepMin = profile.onboardingPrepMin?.takeIf { it > 0 },
            introSeen = profile.introSeenAt != null,
            coachmarkSeen = profile.coachmarkSeenAt != null,
            schedules = events.mapNotNull { it.toSchedule(zone, profile) },
            fromCache = fromCache,
            ageLabel = ageLabel,
            destinations = events.mapNotNull { dto ->
                val place = dto.place ?: return@mapNotNull null
                com.swpp.wakeup.domain.model.DestinationCandidate(
                    id = dto.id,
                    place = PlaceSearchItem(
                        kakaoPlaceId = place.kakaoPlaceId,
                        name = place.name,
                        address = place.address,
                        lat = place.lat,
                        lng = place.lng,
                        category = null,
                    ),
                    destinationIsHome = dto.destinationIsHome,
                )
            },
        )
    }

    suspend fun setAlarmEnabled(id: Long, enabled: Boolean): Result<HomeData> = guard {
        val response = api.update(id, EventUpdateRequest(alarmEnabled = enabled))
        if (!response.isSuccessful) Result.Failure(errorMessage(response))
        else loadHomeOnline() // 같은 날 다른 일정도 자동 ON/OFF가 바뀔 수 있다.
    }

    // Partly AI-generated (Claude)
    /**
     * "안 감" 표시([skipped] = true) 또는 되돌리기. skip-event-api.md §6.
     *
     * 큐에 넣지 않는다 — 되돌릴 수 있고 급하지 않다(계약 §6.4). 실패하면 화면이 알린다.
     */
    suspend fun setSkipped(id: Long, skipped: Boolean): Result<SkipResult> = guard {
        val response = if (skipped) api.skip(id) else api.unskip(id)
        val dto = unwrap(response)
        if (dto == null) {
            Log.w(TAG, "안 감 표시 실패(${response.code()}): 일정 $id")
            return@guard Result.Failure(errorMessage(response))
        }
        cache?.saveEvent(dto)
        Result.Success(SkipResult(dto, dto.toPlanView(ZoneId.systemDefault())))
    }


    suspend fun createEvent(
        title: String,
        startAt: OffsetDateTime,
        place: PlaceSearchItem?,
        tagKey: String?,
        routeKey: String? = null,
        origin: PlaceSearchItem? = null,
        destinationIsHome: Boolean = false,
        repeatWeekdays: Set<Int> = emptySet(),
        /** 집이 아닌 출발지에서 준비 시간을 넣는가. 출발지가 집이면 무시한다 */
        includePrep: Boolean = false,
        /** 같은 요청을 다시 보내도 일정이 하나만 생기게 하는 값(A5). null 이면 보내지 않는다 */
        clientRequestId: String? = null,
        /** 출발지가 저장한 집이면 서버의 그 집 id(B2). 아니면 null */
        originPlaceId: Long? = null,
    ): Result<EventDto> = guard {
        val body = EventCreateRequest(
            title = title.trim(),
            startAt = startAt.toString(),
            place = place?.takeUnless { destinationIsHome }?.let {
                PlaceInput(
                    name = it.name,
                    lat = it.lat,
                    lng = it.lng,
                    address = it.address,
                    kakaoPlaceId = it.kakaoPlaceId,
                )
            },
            tagKey = tagKey,
            routeKey = routeKey?.takeIf { it.isNotBlank() },
            // 경로 선택 때 쓴 출발지를 그대로 보낸다. 빠뜨리면 서버가 집 기준으로
            // 계산해 사용자가 본 소요시간과 달라진다.
            originLat = origin?.lat,
            originLng = origin?.lng,
            originLabel = origin?.name,
            destinationIsHome = destinationIsHome,
            repeatWeekdays = repeatWeekdays.sorted(),
            includePrep = createIncludePrep(includePrep, origin != null, originPlaceId),
            originPlaceId = originPlaceId.takeIf { origin != null },
            // 200(같은 값으로 먼저 만든 일정)도 성공이다: unwrap 이 isSuccessful 로 본다.
            // 시간 초과 뒤 서버가 이미 만들었는데 고친 내용으로 다시 보내면, 계약상 먼저 만든 일정이
            // 그대로 돌아온다(고친 내용은 일정 수정으로 반영).
            clientRequestId = clientRequestId,
        )
        val response = api.create(body)
        // 필드별 오류를 살린다. 가까운 출발·도착(710545a)은 `details.destination` 으로 온다.
        unwrap(response)?.let { Result.Success(it) }
            ?: failureFrom(response.code(), response.errorBody()?.string())
    }

    /**
     * 경로 후보 조회.
     *
     * 서버가 외부 API 를 최대 4번 부르므로 사용자가 "경로 고르기" 를 눌렀을
     * 때만 호출한다.
     *
     * [origin] 이 null 이면 출발지를 보내지 않고 서버가 프로필 집을 쓴다.
     * 사용자가 출발지를 바꿨으면 그 좌표를 보낸다.
     */
    suspend fun routeCandidates(
        destination: PlaceSearchItem,
        origin: PlaceSearchItem? = null,
        /** 도착 목표(일정 시작, 기기 시간대). 주면 서버가 후보별 출발 · 도착 시각을 준다(BE-11) */
        arriveBy: java.time.LocalDateTime? = null,
    ): Result<RouteChoice> = guard {
        val response = api.routeCandidates(
            destLat = destination.lat,
            destLng = destination.lng,
            originLat = origin?.lat,
            originLng = origin?.lng,
            originLabel = origin?.name,
            destLabel = destination.name,
            arriveBy = arriveBy?.atZone(ZoneId.systemDefault())?.toOffsetDateTime()?.toString(),
        )
        val body = unwrap(response)
            ?: return@guard failureFrom(response.code(), response.errorBody()?.string())

        // 도착정보가 화면에서 줄어들려면 '언제 받은 값인지' 가 필요하다.
        // 응답을 푼 직후에 한 번만 읽어 모든 후보가 같은 기준을 갖게 한다.
        val fetchedAt = SystemClock.elapsedRealtime()
        val choice = body.toChoice(destination, origin, fetchedAt)
        if (choice.options.isEmpty()) {
            return@guard Result.Failure("경로를 찾지 못했어요. 장소를 다시 확인해 주세요.")
        }
        Result.Success(choice)
    }

    /** Device GPS stays on the device; legacy callers receive no remote live route. */
    @Suppress("UNUSED_PARAMETER")
    suspend fun liveRoute(
        eventId: Long,
        here: GeoPoint,
        preDeparture: Boolean = false,
    ): Result<LiveRoute?> = Result.Success(null)

    // Partly AI-generated (Claude)
    /**
     * 이동 중 "경로 정류장" 카드용 구간. 일정의 출발지→도착지 후보를 한 번 받아 [routeKey] 와 같은
     * 후보의 구간을 돌려준다. 계획·실시간 응답에는 정류장이 없어서 이것이 유일한 출처다.
     *
     * 위의 "명시적으로 요청할 때만" 원칙에서 **일부러 벗어난다.** 이동 중 화면이 열려 있는 동안 일정·
     * 기준 경로당 한 번만 부르므로(호출하는 쪽이 보장) 15분마다 도는 경로 갱신보다 호출이 적다.
     * 같은 key 가 없거나 정류장이 있는 대중교통 구간이 없으면 `Success(null)`.
     */
    suspend fun baseRouteSegments(eventId: Long, routeKey: String): Result<RouteSegments?> {
        val dto = cache?.event(eventId)
            ?: when (val loaded = loadEvent(eventId)) {
                is Result.Success -> loaded.data
                is Result.Failure -> return loaded
            }
        val place = dto.place ?: return Result.Success(null)
        val destination = PlaceSearchItem(
            kakaoPlaceId = place.kakaoPlaceId,
            name = place.name,
            address = place.address,
            lat = place.lat,
            lng = place.lng,
            category = null,
        )
        val origin = if (dto.originLat != null && dto.originLng != null) {
            PlaceSearchItem(
                kakaoPlaceId = null,
                name = dto.originLabel.orEmpty().ifBlank { "출발지" },
                address = null,
                lat = dto.originLat,
                lng = dto.originLng,
                category = null,
            )
        } else {
            null
        }
        return when (val result = routeCandidates(destination, origin)) {
            is Result.Success -> {
                val segments = result.data.options.firstOrNull { it.key == routeKey }?.segments
                Result.Success(
                    segments?.takeIf { s ->
                        s.items.any { it.stops.isNotEmpty() && it.kind != RouteSegment.Kind.WALK }
                    }
                )
            }
            is Result.Failure -> result
        }
    }
    // Partly AI-generated (Claude)
    /**
     * 이번 이동의 경로를 바꾼다(`POST /api/events/{id}/reroute`, reroute-api.md). 일정의 경로와
     * 알람은 그대로다. 이미 그 경로면(409 `same_route`) 바뀐 것으로 본다 — 두 번 누른 경우다.
     *
     * @param fromSuggestion 바꾸자는 알림·카드를 보고 눌렀는가. 그러면 `reason=late_now`
     */
    suspend fun reroute(eventId: Long, routeKey: String, fromSuggestion: Boolean): Result<Unit> = guard {
        val response = api.reroute(
            eventId,
            RerouteRequest(
                routeKey = routeKey,
                reason = RerouteAlert.REASON_LATE_NOW.takeIf { fromSuggestion },
            ),
        )
        if (response.isSuccessful) return@guard Result.Success(Unit)
        val raw = response.errorBody()?.string()
        when (ApiClient.parseErrorCode(raw)) {
            "same_route" -> Result.Success(Unit)
            "outside_trip" -> Result.Failure("일정 시작 6시간 전후에만 경로를 바꿀 수 있어요")
            else -> failureFrom(response.code(), raw)
        }
    }

    /**
     * 현재 위치의 주소. 경로 선택 화면의 출발지 기본값에 쓴다.
     *
     * 주소가 없는 좌표(바다·국외)는 실패가 아니다. 그 경우 [Result.Success] 에
     * null 이 담긴다 — 화면은 "현재 위치를 쓸 수 없음" 으로 안내하고 사용자가
     * 직접 검색하게 둔다.
     */
    /**
     * 정적 지도 이미지.
     *
     * **최근 몇 장을 메모리에 들고 있는다.** 지도를 옮겼다 되돌리는 동작이
     * 잦은데 그때마다 네트워크를 타면 화면이 끊긴다. 서버도 한 시간 캐시하므로
     * 여기서 놓쳐도 카카오 호출로 이어지지는 않지만, 왕복은 여전히 느리다.
     *
     * 넉넉히 담지 않는다. 720x1000 ARGB 한 장이 약 2.9MB 라서 열 장이면
     * 30MB 다 — 알람 앱이 그만큼 들고 있을 이유가 없다.
     */
    suspend fun staticMap(
        center: GeoPoint,
        level: Int,
        widthDp: Int,
        heightDp: Int,
        markers: List<GeoPoint>,
    ): Result<Bitmap> {
        val markerParam = markers
            .take(StaticMapScale.MARKER_LIMIT)
            .joinToString(";") {
                "%.6f,%.6f".format(Locale.ROOT, it.lat, it.lng)
            }
            .takeIf { it.isNotBlank() }

        val key = "%.6f,%.6f,%d,%d,%d,%s".format(
            Locale.ROOT,
            center.lat,
            center.lng,
            level,
            widthDp,
            heightDp,
            markerParam.orEmpty(),
        )
        mapCache[key]?.let { return Result.Success(it) }

        return guard {
            val response = api.staticMap(
                lat = center.lat,
                lng = center.lng,
                level = level,
                width = widthDp,
                height = heightDp,
                markers = markerParam,
            )
            val body = response.body()
            if (!response.isSuccessful || body == null) {
                // 503 map_daily_budget_exhausted / map_unavailable 도 여기로 온다.
                // failureFrom 이 상태 코드를 남기고 서버 문구를 그대로 돌려준다.
                return@guard failureFrom(response.code(), response.errorBody()?.string())
            }

            // overscan 지도는 수 MB다. bytes()/decode를 Main에서 하면 손가락을
            // 뗀 직후 화면이 멈추므로 읽기와 디코딩을 모두 IO에서 한다.
            val bitmap = withContext(Dispatchers.IO) {
                val bytes = body.use { it.bytes() }
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            }
                ?: return@guard Result.Failure("지도 이미지를 불러오지 못했어요.")

            synchronized(mapCache) {
                if (mapCache.size >= MAP_CACHE_MAX) {
                    mapCache.remove(mapCache.keys.first())
                }
                mapCache[key] = bitmap
            }
            Result.Success(bitmap)
        }
    }

    suspend fun reversePlace(lat: Double, lng: Double): Result<PlaceSearchItem?> = guard {
        val response = api.reversePlace(lat, lng)
        val body = unwrap(response) ?: return@guard Result.Failure(errorMessage(response))
        if (body.degraded) {
            return@guard Result.Failure("현재 위치의 주소를 불러오지 못했어요.")
        }
        Result.Success(body.result)
    }

    /**
     * 일정을 지운다. 반복 일정에 [EventScope.FOLLOWING] 이면 이 회차부터 반복을 끝낸다(iter4 A2).
     * null·[EventScope.THIS] 는 지금처럼 그 회차(날짜)만 지운다.
     */
    suspend fun deleteEvent(id: Long, scope: EventScope? = null): Result<Unit> = guard {
        val response = if (scope == EventScope.FOLLOWING) {
            api.deleteScoped(id, EventScope.FOLLOWING.wire)
        } else {
            api.delete(id)
        }
        if (response.isSuccessful) {
            // 캐시에서도 지운다. 남겨 두면 다음 오프라인 조회에서 지운 일정이
            // 되살아나고, 사용자는 삭제가 안 된 것으로 읽는다.
            cache?.deleteEvent(id)
            Result.Success(Unit)
        } else {
            Result.Failure(errorMessage(response))
        }
    }

    /**
     * 장소 검색 한 페이지.
     *
     * [near] 를 주면 결과에 거리가 붙는다. 현재 위치를 알면 항상 보낸다 —
     * 같은 이름의 지점이 여러 개일 때 거리가 유일한 구분 근거다.
     *
     * [rect] 는 지도 영역 재검색이다(`minLng,minLat,maxLng,maxLat`).
     */
    suspend fun searchPlaces(
        query: String,
        near: GeoPoint? = null,
        page: Int = 1,
        sort: String = PlaceSearchResponse.SORT_ACCURACY,
        rect: String? = null,
    ): Result<PlaceSearchResponse> = guard {
        val response = api.searchPlaces(
            query = query,
            lat = near?.lat,
            lng = near?.lng,
            page = page,
            sort = sort,
            rect = rect,
        )
        val body = unwrap(response) ?: return@guard Result.Failure(errorMessage(response))
        if (body.degraded) {
            return@guard Result.Failure("장소 검색 결과를 불러오지 못했어요.")
        }
        Result.Success(body)
    }

    suspend fun tags(): Result<List<EventTagDto>> = guard {
        unwrap(api.tags())?.let { Result.Success(it) } ?: Result.Failure(MESSAGE_UNKNOWN)
    }

    // Partly AI-generated (Claude)
    /**
     * 내 종류를 만든다(B1, docs/iter3/event-tags-api.md §5). 201(새로 만듦)과 200(같은 이름이 이미
     * 있어 그것을 돌려줌) 모두 성공이다. 이름은 다듬어서 보낸다(서버가 공백을 하나로 줄인다).
     * 400 은 `fields["label"]`, 409 `tag_limit` 은 `errorCode` 로 구분한다.
     */
    suspend fun createTag(label: String): Result<EventTagDto> = guard {
        val response = api.createTag(TagCreateRequest(label.trim()))
        unwrap(response)?.let { Result.Success(it) }
            ?: failureFrom(response.code(), response.errorBody()?.string())
    }

    // Partly AI-generated (Claude)
    /**
     * 내 종류 이름을 바꾼다(event-tags-api.md §3). 이름은 다듬어서 보낸다. 404 는 전역·남의 종류이거나
     * 다른 기기에서 지운 종류, 409 `tag_duplicate` 는 같은 이름이 이미 보이는 경우다.
     */
    suspend fun renameTag(key: String, label: String): Result<EventTagDto> = guard {
        val response = api.updateTag(key, TagUpdateRequest(label.trim()))
        unwrap(response)?.let { Result.Success(it) }
            ?: failureFrom(response.code(), response.errorBody()?.string())
    }

    // Partly AI-generated (Claude)
    /**
     * 내 종류를 지운다. 204 가 성공이다. 404(이미 없는 종류)도 화면에서는 지운 것과 같으니 성공으로 본다 —
     * 다른 기기에서 먼저 지웠으면 목록에서 빼기만 하면 된다.
     */
    suspend fun deleteTag(key: String): Result<Unit> = guard {
        val response = api.deleteTag(key)
        if (response.isSuccessful || response.code() == 404) Result.Success(Unit)
        else failureFrom(response.code(), response.errorBody()?.string())
    }

    /**
     * 집 위치를 저장한다.
     *
     * [prepMinutes] 는 기본이 null 이고, null 이면 **보내지 않는다**(Gson 이
     * null 필드를 뺀다). 준비 시간은 [setOnboardingPrep] 과 온보딩 화면이
     * 따로 담당하므로 이 경로는 좌표만 건드린다.
     *
     * 함께 보내면 곤란한 이유가 있다. 가입 직후 집을 먼저 받는데 그때 준비
     * 시간을 같이 보내면 `onboarding_prep_min` 이 채워지고, 그러면 준비 시간
     * 온보딩이 "이미 답한 것" 으로 판단해 뜨지 않는다.
     */
    suspend fun setHome(
        label: String,
        lat: Double,
        lng: Double,
        prepMinutes: Int? = null,
    ): Result<ProfileDto> = guard {
        val body = ProfileUpdateRequest(
            homeLat = lat,
            homeLng = lng,
            homeLabel = label,
            onboardingPrepMin = prepMinutes,
        )
        unwrap(profileApi.update(body))?.let { Result.Success(it) }
            ?: Result.Failure(MESSAGE_UNKNOWN)
    }

    /**
     * 준비 시간만 저장한다. 집 좌표는 건드리지 않는다.
     *
     * [setHome] 을 재사용할 수 없다. 그쪽은 좌표를 **항상** 함께 보내므로,
     * 가입 직후(집을 아직 모르는 상태)에 쓰면 좌표를 덮어쓰거나 보낼 값이
     * 없어진다. 서버는 부분 수정을 허용하고 좌표 짝 검증도 인스턴스 현재 값을
     * 합쳐서 하므로 이 필드 하나만 보내도 통과한다(실측 확인).
     *
     * 서버는 이 값이 바뀌면 알람을 다시 계산한다. 준비 시간이 알람 시각의
     * 시작점이라 그래야 화면과 실제가 어긋나지 않는다.
     */
    suspend fun setOnboardingPrep(minutes: Int): Result<ProfileDto> = guard {
        val body = ProfileUpdateRequest(onboardingPrepMin = minutes)
        unwrap(profileApi.update(body))?.let { Result.Success(it) }
            ?: Result.Failure(MESSAGE_UNKNOWN)
    }

    // Partly AI-generated (Claude)
    /**
     * 첫 실행 안내 · 홈 코치마크를 이 계정이 봤다고 남긴다(iter4 H2-4, docs/iter4/first-run-guide-api.md).
     * 고른 것만 [now] 로 보낸다. 서버가 필드를 모르는 구버전이면 무시하고 200 이다 — 그래도 기기 기록이 있어
     * 같은 기기에서는 다시 뜨지 않는다. 알람은 다시 계산되지 않는다.
     */
    suspend fun markGuideSeen(
        intro: Boolean,
        coachmark: Boolean,
        now: Instant = Instant.now(),
    ): Result<ProfileDto> = guard {
        val stamp = now.toString()
        val body = ProfileUpdateRequest(
            introSeenAt = stamp.takeIf { intro },
            coachmarkSeenAt = stamp.takeIf { coachmark },
        )
        unwrap(profileApi.update(body))?.let { Result.Success(it) }
            ?: Result.Failure(MESSAGE_UNKNOWN)
    }

    /**
     * 알람 결정 화면(Figma ④)이 필요한 상세.
     *
     * 목록을 훑어 찾지 않고 상세 엔드포인트를 부른다. 목록은 페이지 경계가
     * 있어 21번째 일정부터는 찾지 못한다.
     */
    // Partly AI-generated (Claude)
    /** 수정 화면에 채울 일정. 서버 우선, 닿지 않으면 캐시. */
    suspend fun loadEvent(eventId: Long): Result<EventDto> {
        val online = guard {
            val response = api.get(eventId)
            unwrap(response)?.let { Result.Success(it) } ?: Result.Failure(errorMessage(response))
        }
        if (online is Result.Success) return online
        return cache?.event(eventId)?.let { Result.Success(it) } ?: online
    }

    /** 일정 수정 결과. 서버가 지금 가진 일정과 알람 결정 화면용 계획(없으면 null). */
    data class EditResult(val event: EventDto, val plan: AlarmPlanView?)

    // Partly AI-generated (Claude)
    /**
     * 일정을 고친다(`PATCH /api/events/{id}`, event-edit-api.md). [patch] 는 [EventEditPatch] 가 만든
     * 바뀐 필드뿐이다. 필드 오류(가까운 출발·도착 등)는 [Result.Failure.fields] 로 돌려준다.
     *
     * 반복 일정이면 [scope]·[weekdays] 를 함께 싣는다([RecurrenceScope.withScope], iter4 A2).
     * 둘 다 null 이면 지금 본문 그대로다.
     */
    suspend fun updateEvent(
        eventId: Long,
        patch: com.google.gson.JsonObject,
        scope: EventScope? = null,
        weekdays: Set<Int>? = null,
    ): Result<EditResult> = guard {
        val body = RecurrenceScope.withScope(patch, scope, weekdays).toString().toRequestBody(JSON_MEDIA)
        val response = api.patch(eventId, body)
        val dto = unwrap(response)
            ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        Result.Success(EditResult(dto, dto.toPlanView(ZoneId.systemDefault())))
    }

    /** Detail pages may read offline copies; an editable alarm sheet must require a fresh response. */
    suspend fun loadPlan(eventId: Long, allowCached: Boolean = true): Result<AlarmPlanView> {
        val online = guard {
            val response = api.get(eventId)
            val dto = unwrap(response)
                ?: return@guard Result.Failure(errorMessage(response))
            cache?.saveEvent(dto)
            dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
                ?: Result.Failure("알람을 아직 계산하지 못했어요.")
        }
        if (online is Result.Success || !allowCached) return online

        // 근거 화면은 오프라인에서도 열려야 한다. 알람이 울린 아침에 "왜 지금
        // 일어나야 하는가" 를 확인하려는 순간이 대개 지하철·엘리베이터 안이다.
        val cached = cachedPlanEvent(eventId)?.toPlanView(ZoneId.systemDefault())
        return if (cached != null) Result.Success(cached) else online
    }

    // Partly AI-generated (Claude)
    /**
     * 일정에 저장한 경로를 바꾼다(`PATCH /api/events/{id}` `route_key`). 서버가 카카오를 한 번 부르고
     * 알람을 다시 계산한다. **알람이 울리기 전에만** 부른다 — 호출하는 쪽이 확인한다.
     */
    suspend fun switchRoute(eventId: Long, routeKey: String): Result<AlarmPlanView> = guard {
        val response = api.update(eventId, EventUpdateRequest(routeKey = routeKey))
        val dto = unwrap(response)
            ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("경로는 바꿨지만 알람 계획을 계산하지 못했어요")
    }
    suspend fun loadRiskOptions(eventId: Long): Result<RiskOptionsView> = guard {
        val response = api.riskOptions(eventId)
        val dto = unwrap(response) ?: return@guard Result.Failure(errorMessage(response))
        Result.Success(dto.toView(ZoneId.systemDefault()))
    }

    // Partly AI-generated (Claude)
    /**
     * 직접 정한 알람 시각 저장(BE-H3b). [alarmAt] 은 오프셋이 붙은 시각([com.swpp.wakeup.domain.model.UserAlarmRule.wire]).
     * 400(지난 시각 · 시작 5분 전 이후 · 24시간 이전)은 서버 문구를 그대로 돌려준다.
     *
     * 반복 회차에 [scope] 가 [EventScope.FOLLOWING] 이면 이후 회차도 같은 간격(시작 몇 분 전)으로 맞춘다(서버 0.23.0,
     * alpha-feedback-server.md §3). 409 `alarm_unavailable`(이 회차를 계산하지 못함) · 400 `scope`(다른 수정과 겹침) ·
     * 400 `alarm_at`(그사이 일정 시각이 바뀜)은 [Result.Failure.errorCode] · [Result.Failure.fields] 로 돌려준다.
     */
    suspend fun setUserAlarm(eventId: Long, alarmAt: String, scope: EventScope? = null): Result<AlarmPlanView> = guard {
        val response = api.setAlarmTime(eventId, AlarmTimeRequest(alarmAt, RecurrenceScope.alarmWire(scope)))
        val dto = unwrap(response) ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("시각은 저장했지만 알람 계획을 읽을 수 없어요.")
    }

    /**
     * "이 시각으로 알람 맞추기"(BE-H3a). [alarmAt] 은 화면에 보인 울릴 시각(오프셋 포함) — 그새 바뀌었으면
     * 서버가 409 `alarm_changed` 로 알려 준다([Result.Failure.errorCode]).
     */
    suspend fun confirmAlarm(eventId: Long, alarmAt: String?): Result<AlarmPlanView> = guard {
        val response = api.confirmAlarm(eventId, AlarmConfirmRequest(alarmAt))
        val dto = unwrap(response) ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("확인했지만 알람 계획을 읽을 수 없어요.")
    }

    // Partly AI-generated (Claude)
    /**
     * "바꿀까요" 제안에 답한다(BE-H3d). [accept] 면 바꾸고, 아니면 지금 시각을 지킨다. 409(제안이 바뀜 · 마감 지남 ·
     * 제안 없음)는 [Result.Failure.errorCode] 로 돌려준다 — 부르는 쪽이 일정을 다시 받는다.
     */
    suspend fun answerAlarmProposal(eventId: Long, accept: Boolean, proposedAlarmAt: String?): Result<AlarmPlanView> = guard {
        val body = com.swpp.wakeup.data.remote.AlarmProposalAnswer(proposedAlarmAt)
        val response = if (accept) api.acceptAlarmProposal(eventId, body) else api.rejectAlarmProposal(eventId, body)
        val dto = unwrap(response) ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("답했지만 알람 계획을 읽을 수 없어요.")
    }

    /** 추천 시각으로 되돌리기(BE-H3b). [scope] 가 [EventScope.FOLLOWING] 이면 이후 회차도 되돌린다(서버 0.23.0) */
    suspend fun clearUserAlarm(eventId: Long, scope: EventScope? = null): Result<AlarmPlanView> = guard {
        val response = api.clearAlarmTime(eventId, RecurrenceScope.alarmWire(scope))
        val dto = unwrap(response) ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("되돌렸지만 알람 계획을 읽을 수 없어요.")
    }

    /**
     * 빠르게 고르기 칸(τ)을 저장한다(`PATCH tau_override`). 반복 회차에 [scope] 가 [EventScope.FOLLOWING] 이면 일정 수정과
     * 같은 `scope: following` 을 실어 이후 회차에도 같은 칸을 쓴다(iter4 A2). 그 밖에는 지금 본문 그대로다.
     */
    suspend fun saveRiskOption(eventId: Long, tau: Double, scope: EventScope? = null): Result<AlarmPlanView> = guard {
        val response = if (scope == EventScope.FOLLOWING) {
            val patch = com.google.gson.JsonObject().apply { addProperty("tau_override", tau) }
            api.patch(eventId, RecurrenceScope.withScope(patch, scope).toString().toRequestBody(JSON_MEDIA))
        } else {
            api.update(eventId, EventUpdateRequest(tauOverride = tau))
        }
        val dto = unwrap(response) ?: return@guard failureFrom(response.code(), response.errorBody()?.string())
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("선택은 저장했지만 알람을 계산하지 못했어요.")
    }

    /**
     * 이 일정만 다시 계산한다.
     *
     * **사용자가 명시적으로 요청할 때만 부른다.** 서버가 카카오 경로 API 를
     * 호출하므로 무료 쿼터(일 1,000건)를 먹는다. 루틴 블록 **정의**를 고친
     * 뒤가 대표적인 경우다 — 서버는 정의 변경에 자동 재계산을 걸지 않는다.
     */
    suspend fun recomputePlan(eventId: Long): Result<AlarmPlanView> = guard {
        val response = api.recompute(eventId)
        val dto = unwrap(response)
            ?: return@guard Result.Failure(errorMessage(response))
        cache?.saveEvent(dto)
        dto.toPlanView(ZoneId.systemDefault())?.let { Result.Success(it) }
            ?: Result.Failure("다시 계산했지만 알람을 만들지 못했어요.")
    }

    /** 서버가 돌려준 일정을 캐시에 반영한다. 블록 체크 저장 응답이 이 경로다. */
    suspend fun cacheEvent(dto: EventDto) {
        cache?.saveEvent(dto)
    }

    /**
     * 기기 캘린더에서 읽은 후보를 만든다.
     *
     * 이미 가져온 것(`external_id` 가 서버에 있는 것)은 기본 선택에서 뺀다 —
     * 앱에서 지운 일정이 다시 살아나는 것이 가장 짜증나는 경우다. 다시 보내도
     * 서버가 갱신만 하므로 위험하지는 않고, 사용자가 켜면 들어간다.
     *
     * 이미 가져온 목록은 **서버 조회가 실패하면 비운다.** 그때는 전부 "새 것"
     * 으로 보이는데, 잘못 보내도 서버가 upsert 하므로 중복이 생기지 않는다.
     */
    suspend fun buildImportCandidates(
        events: List<CalendarEvent>,
    ): Result<List<ImportCandidate>> = guard {
        val known = unwrap(api.list())
            ?.results
            ?.mapNotNull { it.externalId?.takeIf(String::isNotBlank) }
            ?.toSet()
            ?: emptySet()

        val zone = ZoneId.systemDefault()
        Result.Success(
            events.map { event ->
                val imported = event.externalId in known
                ImportCandidate(
                    source = event,
                    selected = !imported,
                    alreadyImported = imported,
                    whenLabel = importWhenLabel(event.startAtMillis, zone),
                )
            }
        )
    }

    /**
     * 고른 후보를 서버로 보낸다.
     *
     * 응답의 일정을 캐시에 넣는다 — 가져온 직후 오프라인이 되어도 목록이 보인다.
     */
    suspend fun importCalendar(
        candidates: List<ImportCandidate>,
    ): Result<CalendarImportResponse> = guard {
        if (candidates.isEmpty()) return@guard Result.Failure("가져올 일정을 골라 주세요.")

        val body = CalendarImportRequest(
            events = candidates.map { candidate ->
                CalendarEventInput(
                    externalId = candidate.externalId,
                    title = candidate.source.title,
                    startAt = candidate.source.startAtIso,
                    place = candidate.resolvedPlace?.let {
                        PlaceInput(
                            name = it.name,
                            lat = it.lat,
                            lng = it.lng,
                            address = it.address,
                            kakaoPlaceId = it.kakaoPlaceId,
                        )
                    },
                    // 태그는 캘린더에서 알 수 없다. 서버가 프로필 기본 τ 를 쓴다.
                    tagKey = null,
                )
            }
        )

        val response = api.importCalendar(body)
        val result = unwrap(response) ?: return@guard Result.Failure(errorMessage(response))

        result.results.forEach { cache?.saveEvent(it) }
        Log.i(
            TAG,
            "캘린더 가져오기: 추가 ${result.created} 갱신 ${result.updated} " +
                "그대로 ${result.unchanged} (재계산 ${result.recomputed})",
        )
        Result.Success(result)
    }

    /**
     * 캐시를 통째로 지운다. **로그아웃·계정 전환에서 반드시 부른다.**
     *
     * 캐시에는 집 위치와 다니는 장소가 들어 있다. 기기를 공유하거나 계정을
     * 바꿨을 때 앞 사용자의 동선이 그대로 보이면 안 된다.
     */
    suspend fun clearCache() {
        cache?.wipe()
    }

    /**
     * 서버가 준 일정을 계획 화면용으로 바꾼다.
     *
     * 블록 체크를 저장하면 서버가 갱신된 일정을 그대로 돌려준다. 그걸 쓰면
     * 재조회 왕복이 없다. 매핑 규칙이 이 파일 안에만 있어야 하므로 여기에 둔다.
     */
    fun planFrom(dto: EventDto): AlarmPlanView? = dto.toPlanView(ZoneId.systemDefault())

    // --- 내부 -------------------------------------------------------------

    /**
     * 예외를 [Result.Failure] 로 바꾼다.
     *
     * 개발 빌드에서는 예외 종류를 문구에 붙인다. 그냥 "알 수 없는 오류" 만
     * 띄우면 파싱 실패와 통신 실패를 화면에서 구분할 수 없다. 실제로 응답
     * 스키마가 어긋났을 때 이 때문에 원인 찾기가 늦어졌다.
     */
    private inline fun <T> guard(block: () -> Result<T>): Result<T> = try {
        block()
    } catch (e: IOException) {
        Log.w(TAG, "network failure", e)
        Result.Failure(MESSAGE_NETWORK, network = true)
    } catch (e: Exception) {
        Log.e(TAG, "unexpected failure", e)
        Result.Failure(
            if (BuildConfig.DEV_TOOLS) {
                "${MESSAGE_UNKNOWN} (${e.javaClass.simpleName})"
            } else {
                MESSAGE_UNKNOWN
            }
        )
    }

    private fun <T> unwrap(response: Response<T>): T? =
        if (response.isSuccessful) response.body() else null

    private fun errorMessage(response: Response<*>): String =
        ApiClient.parseErrorMessage(response.errorBody()?.string())
            ?: fallbackErrorMessage(response.code())

    private companion object {
        /** 일정 수정 본문. [updateEvent] 가 이미 만든 JSON 문자열을 싣는다 */
        val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()

        const val MESSAGE_NETWORK = "연결할 수 없어요. 인터넷 연결을 확인해 주세요."

        /**
         * 메모리에 들고 있을 지도 장수.
         *
         * 720x1000 ARGB 한 장이 약 2.9MB 다. 네 장이면 12MB 로, 옮겼다 되돌리는
         * 동작을 덮으면서도 알람 앱이 들고 있을 만한 크기다.
         */
        const val MAP_CACHE_MAX = 2

        /**
         * 삽입 순서를 지키는 맵. 가장 오래된 것을 먼저 버린다.
         *
         * 인스턴스가 아니라 동반 객체에 둔다 — 저장소는 화면마다 새로 만들어질
         * 수 있고, 그때마다 지도를 다시 받으면 캐시가 없는 것과 같다.
         */
        val mapCache = linkedMapOf<String, Bitmap>()
    }
}

// ---------------------------------------------------------------------------
// 실패 응답
// ---------------------------------------------------------------------------

private const val TAG = "EventRepository"
private const val MESSAGE_UNKNOWN = "알 수 없는 문제가 생겼어요."

/** `POST /api/routes/live` 본문의 `context`. 출발 전 확인(reroute-api.md §4-1) */
internal const val LIVE_CONTEXT_PRE_DEPARTURE = "pre_departure"

// AI-generated (Claude)
/** 서버가 메시지를 주지 않았을 때(HTML 본문·빈 본문 등) 상태 코드별 문구. */
private fun fallbackErrorMessage(code: Int): String = when (code) {
    400 -> "입력한 값을 확인해 주세요."
    401 -> "다시 로그인해 주세요."
    404 -> "찾을 수 없어요."
    429 -> "요청이 너무 잦아요. 잠시 뒤 다시 시도해 주세요"
    in 500..599 -> "잠시 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요."
    else -> MESSAGE_UNKNOWN
}

// AI-generated (Claude)
/**
 * 실패 응답을 [EventRepository.Result.Failure] 로. 메시지와 필드별 오류를 함께 담는다.
 *
 * - 본문(`errorBody()`)은 **한 번만** 읽히므로 호출부가 읽은 문자열을 넘긴다
 *   (`RoutineRepository.failure` 와 같은 이유).
 * - 5xx·429 는 상태 코드만 로그로 남긴다. 본문에는 장소·좌표가 들어 있어 남기지 않는다.
 *   네트워크 예외는 `guard` 가 따로 남긴다.
 * - 규칙(예: 출발·도착 50m)은 서버가 소유한다. 앱은 서버 문구를 그대로 쓴다.
 *
 * 파일 수준 함수인 이유는 테스트다. 저장소 인스턴스를 만들면 `ApiClient` 의 초기화
 * (토큰 저장소)가 필요해 JVM 단위 테스트에서 만들 수 없다.
 */
internal fun failureFrom(code: Int, raw: String?): EventRepository.Result.Failure {
    if (code >= 500 || code == 429) Log.w(TAG, "HTTP $code")
    val message = ApiClient.parseErrorMessage(raw) ?: fallbackErrorMessage(code)
    return EventRepository.Result.Failure(
        message = message,
        fields = ApiClient.parseErrorFields(raw),
        status = code,
        errorCode = ApiClient.parseErrorCode(raw),
    )
}

// ---------------------------------------------------------------------------
// 매핑
// ---------------------------------------------------------------------------

/** 알람 시각 숫자(12시간제). "AM"/"PM" 코드와 짝으로 들고 다니고, 화면에서는 [ClockText] 로 낸다 */
private val ALARM_FORMAT = DateTimeFormatter.ofPattern("h:mm")
private val DATE_FORMAT = DateTimeFormatter.ofPattern("M월 d일")
private val DAY_NAMES = listOf("월", "화", "수", "목", "금", "토", "일")

private fun dayLabel(date: LocalDate): String = DAY_NAMES[date.dayOfWeek.value - 1]

/**
 * 오늘로부터 며칠인지를 사람 말로. 알람 결정 화면 머리글에 쓴다.
 *
 * **음수를 따로 다룬다.** 빼먹으면 이틀 전 일정이 "-2일 뒤" 로 나온다. 지난
 * 일정을 열어 보는 일이 드물지 않으므로(기록 확인) 실제로 보이는 문구다.
 */
internal fun relativeDayLabel(days: Long): String = when {
    days == 0L -> "오늘"
    days == 1L -> "내일" // 저녁 일정에 "아침" 이 붙었다(fix/iter4-he-bugs 이식, 11-19)
    days == -1L -> "어제"
    days < 0L -> "${-days}일 전"
    else -> "${days}일 뒤"
}

/**
 * 가져오기 후보의 시각 표시. "10월 5일 월 09:00"
 *
 * 홈 목록과 달리 **날짜를 반드시 보여준다.** 후보는 2주치가 섞여 있어서 시각만
 * 보면 언제 것인지 알 수 없다.
 */
private fun importWhenLabel(startAtMillis: Long, zone: ZoneId): String {
    val local = java.time.Instant.ofEpochMilli(startAtMillis).atZone(zone)
    return "${local.format(DATE_FORMAT)} ${dayLabel(local.toLocalDate())} " +
        com.swpp.wakeup.domain.model.ClockText.label(local)
}

/** 새 수단별 응답과 구버전 results를 같은 선택 상태로 바꾼다. */
internal fun RouteCandidateResponse.toChoice(
    destination: PlaceSearchItem,
    origin: PlaceSearchItem? = null,
    fetchedAtElapsedMs: Long = 0L,
): RouteChoice {
    val groups = listOf(car, transit, walk, bicycle)
    val candidates = if (groups.any { it != null }) groups.flatMap { it.orEmpty() } else results.orEmpty()
    val all = candidates.distinctBy { it.key }.map { it.toOption(fetchedAtElapsedMs) }
    // 수단별로 자른다. 전체 6개 상한은 자동차·도보·자전거 후보를 없앨 수 있다. 대중교통은 상한이 없다(서버 0.23.0).
    val options = RouteMode.entries.flatMap { mode ->
        mode.limit(all.filter { it.travelMode == mode })
    }
    // 서버가 고르지 않았을 때의 기본값. "더 보기" 아래의 extra 후보는 고르지 않는다(서버 recommended · fastest 와 같은 규칙).
    val shown = candidates.filter { candidate -> options.any { it.key == candidate.key } }
    val fallback = (shown.filterNot { it.extra == true }.ifEmpty { shown })
        .minWithOrNull(compareBy<RouteCandidateDto> { it.minutes }.thenBy { it.transfers })
    // 기본 선택은 지난번에 고른 경로·자주 쓰는 수단이 먼저다(todo §2 "경로 기본 선택"). 차가 없는
    // 사람에게 자동차가 가장 빠르다고 자동차 탭을 열지 않는다. 근거가 없으면 가장 빠른 후보.
    // 지난번 경로는 extra 여도 그대로 둔다(서버는 주지 않지만, 오면 화면이 "더 보기" 를 펼쳐 보인다).
    val preferred = preferredKey?.takeIf { key -> options.any { it.key == key } }
    // P16. 기록이 없으면 서버의 요금을 따진 추천(최단과 거의 같은 시간에 확실히 싼 경로), 그다음 최단.
    // 둘 다 서버가 extra 를 빼고 고른다. 앱도 extra 를 가리키면 쓰지 않는다.
    val recommended = recommendedKey?.takeIf { key -> options.any { it.key == key && !it.extra } }
    val fastest = fastestKey?.takeIf { key -> options.any { it.key == key && !it.extra } }
    return RouteChoice(
        originLabel = this.origin?.label?.takeIf { it.isNotBlank() } ?: origin?.name ?: "집",
        destination = destination.name,
        options = options,
        selectedKey = preferred
            ?: recommended
            ?: fastest
            ?: fallback?.key,
        recommendedKey = recommended,
        recommendedNote = recommended?.let { key ->
            fareTradeNote(
                recommended = candidates.firstOrNull { it.key == key },
                fastest = candidates.firstOrNull { it.key == (fastest ?: fallback?.key) },
            )
        },
        // 프로필 집은 null로 남겨 일정 생성 때 서버 기본 출발지를 사용한다.
        originLat = origin?.lat,
        originLng = origin?.lng,
        preferredKey = preferred,
        preferredBasis = preferred?.let { preferredBasis },
        preferredCaption = preferred?.let { preferredCaptionOf(preferredBasis, preferredMatch) },
    )
}

// Partly AI-generated (Claude)
/**
 * 경로 후보를 화면용으로 바꾼다.
 *
 * 서버가 이미 `summary`("23분 · 5.1km · 환승 1회 · 1,550원")를 만들어 준다.
 * 여기서 다시 조립하면 같은 규칙이 두 곳에 생긴다. 소요시간은 카드 상단에
 * 크게 따로 쓰므로 요약에서 앞의 "N분 · " 만 떼어 쓴다.
 */
// internal 인 이유는 테스트다. Gson 이 역직렬화한 DTO 를 이 함수에 그대로
// 넣어 봐야 "키가 없을 때 터지는" 종류의 버그가 잡힌다. private 이면 테스트가
// DTO 를 손으로 만들게 되고, 그때는 Gson 을 통과하지 않아 아무것도 검증하지
// 못한다 — 실제로 그렇게 놓쳤다(NetworkDtoNullSafetyTest 상단 참고).
internal fun RouteCandidateDto.toOption(fetchedAtElapsedMs: Long = 0L): RouteOption {
    val summaryTail = (summary ?: "")
        .removePrefix("${minutes}분")
        .removePrefix(" · ")
        .trim()

    val detailLine = listOf(detail?.trim().orEmpty(), summaryTail)
        .filter { it.isNotBlank() }
        .joinToString(" · ")

    return RouteOption(
        key = key,
        mode = mode,
        minutes = minutes,
        // 버스만 다른 후보를 합친 카드는 시간이 범위다. 정렬·출발 시각은 빠른 쪽(minutes)으로 한다.
        minutesLabel = minutesMax?.takeIf { it > minutes }?.let { "${minutes}~${it}분" } ?: "${minutes}분",
        detailLine = detailLine.ifBlank { summary.orEmpty() },
        badge = reason?.takeIf { it.isNotBlank() },
        // 서버가 배지 목록을 주면 그걸, 아니면 reason 하나를 쓴다. 문구는 서버 값 그대로.
        badges = badges.orEmpty().map(String::trim).filter(String::isNotEmpty).distinct()
            .ifEmpty { listOfNotNull(reason?.trim()?.takeIf { it.isNotEmpty() }) },
        distanceM = distanceM?.takeIf { it > 0 },
        bikeRoadPercent = bikeRoadPercent?.takeIf { it in 0..100 },
        routePath = routePoints.toGeoPoints(),
        guide = guide?.trim()?.takeIf { it.isNotEmpty() },
        departAt = localTimeOf(departAt),
        arriveAt = localTimeOf(arriveAt),
        // 추천 경로의 key 는 "car" 라 주요 도로가 member_keys 에만 있다(P29).
        carRoads = (listOf(key) + memberKeys.orEmpty())
            .firstOrNull { it.startsWith("car:") }
            ?.removePrefix("car:")?.split(">")?.map(String::trim)?.filter(String::isNotEmpty)
            .orEmpty(),
        // segments 가 null 인 경우가 정상이다 — 구버전 서버 응답과 Gson 의
        // 기본값 무시가 겹치는 자리다. 근거는 RouteCandidateDto.segments 주석.
        segments = RouteSegments(
            segments.orEmpty().mapNotNull { it.toSegment(fetchedAtElapsedMs) }
        ),
        extra = extra == true,
    )
}

// Partly AI-generated (Claude)
/**
 * 구간 DTO 를 화면용으로.
 *
 * 시간이 0 이하인 구간은 버린다. 폭이 0 인 칸을 그리면 색만 한 줄 끼어
 * 들어가 경계선처럼 보인다. 모르는 `kind` 는 버리지 않고 중립색으로 그린다 —
 * 서버가 수단을 추가했을 때 막대의 합이 소요시간과 어긋나는 것이 더 나쁘다.
 */
private fun RouteSegmentDto.toSegment(fetchedAtElapsedMs: Long = 0L): RouteSegment? {
    if (seconds <= 0) return null
    val kind = RouteSegment.Kind.from(kind)
    return RouteSegment(
        kind = kind,
        seconds = seconds,
        label = label?.takeIf { it.isNotBlank() }
            ?: vehicle?.takeIf { it.isNotBlank() }
            ?: defaultLabel(kind),
        lineName = vehicle?.trim().orEmpty(),
        busType = vehicleType?.trim().orEmpty(),
        region = region?.trim().orEmpty(),
        // Gson 은 `= emptyList()` 기본값을 무시한다. 네트워크 DTO 의 목록은
        // null 을 정상으로 받고 여기서만 빈 목록으로 바꾼다.
        stops = stops.orEmpty().map(String::trim).filter(String::isNotEmpty),
        guidance = guidance?.trim().orEmpty(),
        arrivals = arrivals.orEmpty().mapNotNull { it.toArrival(fetchedAtElapsedMs) }.take(2),
        headwayMinutes = headwayMinutes?.takeIf { it > 0 },
        // 대체 노선은 이 구간을 복제하고 번호·종류만 바꾼다. 같은 번호는 뺀다.
        alternatives = altVehicles.orEmpty()
            .mapNotNull { alt -> alt.name?.trim()?.takeIf { it.isNotEmpty() }?.let { it to alt } }
            .filter { (name, _) -> name != vehicle?.trim() }
            .distinctBy { (name, _) -> name }
            .map { (name, alt) ->
                RouteSegment(
                    kind = kind,
                    seconds = seconds,
                    label = name,
                    lineName = name,
                    busType = alt.vehicleType?.trim().orEmpty(),
                    region = region?.trim().orEmpty(),
                )
            },
    )
}

/**
 * 실시간 도착 DTO. 초와 문구 중 하나라도 쓸 수 있어야 남긴다.
 *
 * [fetchedAtElapsedMs] 는 화면에서 남은 시간을 줄이는 기준이다. 여기서
 * `SystemClock` 을 직접 읽지 않는다 — 읽으면 단위 테스트가 Android 프레임워크
 * 없이 이 매핑을 검증할 수 없게 되고, 같은 응답의 도착정보들이 서로 다른
 * 기준을 갖게 된다.
 */
private fun RouteArrivalDto.toArrival(fetchedAtElapsedMs: Long = 0L): RouteArrival? {
    val safeSeconds = seconds?.takeIf { it >= 0 }
    val safeMessage = message?.trim().orEmpty()
    if (safeSeconds == null && safeMessage.isEmpty()) return null

    return RouteArrival(
        seconds = safeSeconds ?: 0,
        message = safeMessage,
        source = source?.trim().orEmpty(),
        crowding = crowding?.trim().orEmpty(),
        trainKind = trainKind?.trim().orEmpty(),
        lastTrain = lastTrain == true,
        fetchedAtElapsedMs = fetchedAtElapsedMs,
    )
}

private fun defaultLabel(kind: RouteSegment.Kind): String = when (kind) {
    RouteSegment.Kind.WALK -> "도보"
    RouteSegment.Kind.WAIT -> "대기"
    RouteSegment.Kind.BUS -> "버스"
    RouteSegment.Kind.SUBWAY -> "지하철"
    RouteSegment.Kind.CAR -> "자동차"
    RouteSegment.Kind.BICYCLE -> "자전거"
    RouteSegment.Kind.UNKNOWN -> "이동"
}

// Partly AI-generated (Claude)
/** 서버는 ISO 8601 로 준다. 파싱 실패한 항목은 목록에서 뺀다. */
internal fun EventDto.toUpcoming(zone: ZoneId): UpcomingEvent? {
    val start = runCatching { OffsetDateTime.parse(startAt) }.getOrNull() ?: return null
    val local = start.atZoneSameInstant(zone)
    val plan = alarmPlan

    // 울릴 시각(직접 정한 시각이면 그것). 추천 시각(`alarm_at`)이 아니다(iter4 BE-H3).
    val alarmLocal = plan?.ringAt
        ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
        ?.atZoneSameInstant(zone)

    val routeText = when {
        plan == null -> place?.address?.takeIf { it.isNotBlank() }
        plan.status == AlarmPlanDto.STATUS_OK -> buildString {
            append(place?.name ?: "장소 없음")
            plan.routeSummary?.takeIf { it.isNotBlank() }?.let {
                append(" · ")
                append(plan.travelMode?.takeIf(String::isNotBlank) ?: "이동")
                append(" ")
                append(it)
            }
        }
        else -> buildString {
            place?.name?.let { append(it); append(" · ") }
            append(plan.statusLabel ?: "알람 계산 불가")
        }
    }

    return UpcomingEvent(
        id = id,
        startTime = com.swpp.wakeup.domain.model.ClockText.label(local),
        dayLabel = dayLabel(local.toLocalDate()),
        title = title,
        placeAndRoute = routeText ?: "장소 없음",
        alarmAt = alarmLocal?.format(ALARM_FORMAT),
        onTimeProbability = plan?.ringProbability,
        userAlarm = plan?.isUserAlarm == true,
        tag = tag?.label,
        planStatus = plan?.status ?: AlarmPlanDto.STATUS_NO_PLACE,
        planStatusLabel = plan?.statusLabel,
        startAtEpochSecond = start.toEpochSecond(),
        startDate = local.toLocalDate(),
        alarmClock = alarmLocal?.format(CLOCK_12_FORMAT),
        alarmMeridiem = alarmLocal?.let(::meridiem),
        placeName = place?.name?.takeIf(String::isNotBlank),
        startClock = local.format(CLOCK_12_FORMAT) + meridiem(local),
        alarmOn = alarmOn == true,
        alarmAtEpochSecond = alarmLocal?.toEpochSecond(),
        skipped = skipped,
        fasterRoute = plan?.let {
            FasterRoute.offer(
                isComputed = it.status == AlarmPlanDto.STATUS_OK && alarmLocal != null,
                skipped = skipped,
                alarmOn = alarmOn == true,
                alarmAtMillis = alarmLocal?.toInstant()?.toEpochMilli(),
                nowMillis = System.currentTimeMillis(),
                routeKey = it.routeKey,
                altRouteKey = it.altRouteKey,
                altLabel = it.altRouteLabel,
                altFasterMinutes = it.altFasterMinutes,
            )
        },
        proposal = plan?.alarmProposal?.toProposal(),
        alarmConfirmed = plan?.alarmConfirmed,
    )
}

// Partly AI-generated (Claude)
/** 서버 제안 → 화면 · 기기용. 시각을 읽지 못하면 null(제안이 없는 것으로 본다) */
internal fun com.swpp.wakeup.data.remote.AlarmProposalDto.toProposal(): com.swpp.wakeup.domain.model.AlarmProposal? {
    fun millis(raw: String?) = raw?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }
    val current = millis(currentAlarmAt) ?: return null
    val proposedRaw = proposedAlarmAt ?: return null
    val proposed = millis(proposedRaw) ?: return null
    return com.swpp.wakeup.domain.model.AlarmProposal(
        kind = kind.orEmpty(),
        currentAtMillis = current,
        proposedAtMillis = proposed,
        proposedAt = proposedRaw,
        moveMinutes = moveMinutes ?: ((proposed - current) / 60_000L).toInt(),
        reasonText = reasonText?.trim()?.takeIf { it.isNotEmpty() },
        keepProbability = keepProbability,
        changeProbability = changeProbability,
        answerByMillis = millis(answerBy),
        createdAt = createdAt,
    )
}

// AI-generated (Claude)
/** 홈 행의 12시간제 시각. 예 "7:40" (AM/PM 은 따로 붙인다) */
private val CLOCK_12_FORMAT = DateTimeFormatter.ofPattern("h:mm")

// AI-generated (Claude)
private fun meridiem(time: java.time.ZonedDateTime): String = if (time.hour < 12) "AM" else "PM"

/**
 * 준비 시간 한 줄의 근거 문구.
 *
 * **5 가지를 구분해야 한다.** 예전에는 `onboarding` 과 나머지 둘로만 갈라서
 * 블록 관측으로 학습된 값까지 "고정값 · 기본 30분" 으로 적었다. 학습이 되고
 * 있는데 화면이 아니라고 말하면 사용자가 블록을 등록할 이유를 못 느낀다.
 */
private fun prepNote(plan: AlarmPlanDto, blockCount: Int, userEnabled: Boolean = false): String =
    (if (userEnabled) PREP_USER_ENABLED_REASON else "") + prepSourceNote(plan, blockCount)

/** 준비 시간 줄 맨 앞의 이유. 집이 아닌 출발지에서 사용자가 스위치를 켠 일정에만 붙는다 */
internal const val PREP_USER_ENABLED_REASON = "준비 시간 포함(직접 켬) · "

// Partly AI-generated (Claude)
/**
 * 일정 만들기에 보낼 `include_prep`. 서버는 저장한 집 출발을 집으로 쳐서 준비 시간을 넣으므로(`false` 가
 * 이긴다), 저장한 집에서는 스위치를 끈 것을 `false` 로 **보내야** 끌 수 있다. 그 밖의 출발지는 켰을 때만
 * `true`, 끄면 보내지 않는다(include-prep-api.md §5).
 */
internal fun createIncludePrep(includePrep: Boolean, hasOrigin: Boolean, originPlaceId: Long?): Boolean? = when {
    !hasOrigin -> null
    originPlaceId != null -> includePrep
    includePrep -> true
    else -> null
}

// Partly AI-generated (Claude)
/**
 * 준비 시간을 사용자가 직접 켰는가(`include_prep == true`, 집이 아닌 출발지). 출발지가 없으면
 * 집이고, 저장한 집(`origin_place_id`)도 집으로 쳐서 서버가 알아서 준비 시간을 넣으므로 켠 것이 아니다.
 */
internal fun prepEnabledByUser(includePrep: Boolean?, originLat: Double?, originPlaceId: Long?): Boolean =
    includePrep == true && originLat != null && originPlaceId == null

private fun prepSourceNote(plan: AlarmPlanDto, blockCount: Int): String {
    val blocks = if (blockCount > 0) "블록 ${blockCount}개" else "블록"
    return when (plan.prepSource) {
        AlarmPlanDto.PREP_OBSERVED ->
            "측정 · 기록으로 맞춤 · $blocks 의 실제 걸린 시간으로 맞췄어요"

        AlarmPlanDto.PREP_DECLARED_RANGE ->
            "적어 둔 범위 기준(고정) · $blocks. 실제 기록이 쌓이면 그 값으로 바뀌어요"

        // 준비 범위만으로는 확률이 나오지 않는다(이동 분산도 필요).
        AlarmPlanDto.PREP_DECLARED_POINT ->
            "적어 둔 고정값 · $blocks 의 범위가 한 점이에요. 범위를 주면 달라지는 폭도 계산해요"

        // 준비 시간은 ⑮ 준비 시간 화면에서 받는다(집 설정이 아님).
        AlarmPlanDto.PREP_ONBOARDING ->
            "고정값 · 평소 준비 시간으로 답한 값이에요. 루틴 항목을 등록하면 항목별로 나눠 보여요"

        else ->
            "고정값 · 기본값을 써요. 루틴 항목을 등록하면 항목별로 나눠 보여요"
    }
}

/** 소수 첫째 자리까지. 정수면 소수점을 뗀다 — "14분" 이 "14.0분" 보다 읽기 쉽다. */
private fun minutesLabel(value: Double): String {
    val rounded = Math.round(value * 10) / 10.0
    return if (rounded == Math.floor(rounded)) "${rounded.toInt()}분"
    else "${rounded}분"
}

private fun PrepBlockDto.toLine(): PrepBlockLine {
    val learned = source == "observed" || observationCount > 0

    val bits = buildList {
        // 신고 범위를 먼저 적는다. 학습값이 이 범위를 벗어났을 때 그 차이가
        // 바로 보여야 한다 — 그게 학습이 일어났다는 증거다.
        if (declaredMin != null && declaredMax != null) {
            if (declaredMin == declaredMax) add("신고 ${declaredMin}분")
            else add("신고 ${declaredMin}~${declaredMax}분")
        }
        if (learned) add("${observationCount}번 기록으로 맞췄어요")
        else add("관측 없음")
        if (parallelizable) add("병렬 진행")
    }

    return PrepBlockLine(
        blockId = blockId,
        name = name,
        minutesLabel = minutesLabel(minutes),
        minutes = minutes,
        detail = bits.joinToString(" · "),
        learned = learned,
        parallelizable = parallelizable,
    )
}

// Partly AI-generated (Claude)
/**
 * 확률과 그 근거.
 *
 * 확률이 null 이면 **숫자를 만들지 않는다.** 대신 왜 없는지를 `confidence_basis`
 * 와 `travel_time_source` 로 나눠 적는다. 문구는 서버 동작과 맞춘다.
 *
 * - 확률은 준비·이동 **둘 다** 분산이 있을 때만 나온다(`compute_alarm_math`).
 * - 이동 분산은 이동 기록으로 만든 보정(`RouteCorrection`)에서만 온다. 보정은 모든
 *   사용자의 기록을 경로별·전체로 섞고, 학습 배치가 돌아야 갱신된다(R-3). 그래서
 *   "같은 경로를 여러 번 다니면" 이 아니라 "이동 기록이 쌓이면" 이 맞는 말이다.
 * - 출처에 `+observed_*` 가 있으면 소요시간은 보정됐지만 변동 폭은 아직 없는 상태다.
 *
 * internal 인 이유는 테스트다(Gson 을 거친 DTO 로 문구를 고정한다, [toOption] 과 같다).
 */
internal fun AlarmPlanDto.toConfidence(): ConfidenceView {
    // 실제로 울릴 시각([ringAt])의 확률. 예전에는 서버가 처음 추천한 알람의 확률(on_time_probability)을 써서, 시각을
    // 바꾼 일정은 홈(97%)과 이 화면(100%)이 달랐다(11-19). 홈 · 시트와 같은 [ringProbability] 하나를 쓴다.
    val percent = ringProbability
    if (percent != null) {
        return ConfidenceView(
            percent = percent.coerceIn(0, 100),
            headline = "정시 도착 확률 ${ProbabilityRule.displayLabel(percent)}",
        )
    }
    // 확률을 아직 못 내면 이유 문구 없이 자리만 비운다(11-17 사용자).
    return ConfidenceView(percent = null, headline = "정시 도착 확률 · 아직 계산할 수 없어요")
}

// AI-generated (Claude)
/**
 * ④ 이동 줄의 첫 마디. 이동 시간의 출처(`travel_time_source`)를 사람 말로.
 *
 * 예전에는 "실측" 이라고 적었는데, 카카오 경로 추정치를 측정값처럼 읽게 한다.
 * 출처는 `kakao_*` 에 보정 꼬리(`+observed_route`/`+observed_global`)가 붙는 모양이다.
 */
internal fun travelSourceNote(source: String?, sampleCount: Int? = null): String = when {
    sampleCount != null && sampleCount > 0 -> "고정 예상 · 카카오 추정 · 이동 기록 ${sampleCount}회로 보정"
    source?.contains("+observed_route") == true -> "고정 예상 · 카카오 추정 · 이 경로 이동 기록으로 보정 · 횟수는 아직 알 수 없어요"
    source?.contains("+observed_global") == true -> "고정 예상 · 카카오 추정 · 전체 이동 기록으로 보정 · 횟수는 아직 알 수 없어요"
    else -> "고정 예상 · 카카오 경로 추정"
}

// AI-generated (Claude)
/**
 * τ 가 어디서 왔는지. 서버 `Event.effective_tau` 의 순서(직접 고른 값 → 일정 종류 →
 * 프로필 기본값)를 따른다. 종류가 없는 일정(캘린더 가져오기·"기타")에 "일정 종류에서
 * 결정됨" 이라고 쓰면 틀린다.
 */
internal fun tauSourceLabel(tauOverride: Double?, tagLabel: String?): String = when {
    tauOverride != null -> AlarmTimeChoice.MANUAL_TAU_SOURCE
    !tagLabel.isNullOrBlank() -> "$tagLabel 일정 기본값"
    else -> "기본값"
}

// Partly AI-generated (Claude)
internal fun EventDto.toPlanView(zone: ZoneId): AlarmPlanView? {
    val plan = alarmPlan ?: return null
    val start = runCatching { OffsetDateTime.parse(startAt) }.getOrNull() ?: return null
    val startLocal = start.atZoneSameInstant(zone)

    // 울릴 시각(직접 정한 시각이면 그것, iter4 BE-H3)
    val alarmLocal = plan.ringAt
        ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
        ?.atZoneSameInstant(zone)
    val arriveAt = plan.arriveAt?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
    val arriveLocal = arriveAt?.atZoneSameInstant(zone)
    val departBy = plan.departBy?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }

    // 근거 한 줄에 **출처**를 함께 적는다. 세 값의 신뢰도가 다르다 —
    // 이동 시간은 카카오 추정(이동 기록으로 보정될 수 있음)이고 준비·버퍼는 출처가
    // 따로 있다. 구분해 주지 않으면 셋 다 측정·학습된 값처럼 읽힌다.
    val prepBlocks = (plan.prepBreakdown ?: emptyList()).map { it.toLine() }

    // 집에서 출발하지 않는 일정은 준비 단계가 **해당되지 않는다.** 서버가
    // prep_source 로 알려 준다. 0분 줄을 그리면 "준비를 순식간에 한다" 로 읽힌다.
    val prepApplies = plan.prepSource != AlarmPlanDto.PREP_NOT_FROM_HOME

    // 경로 기준은 "계산 방법" 맨 위 한 줄로 따로 보인다(todo §2 "적용 알람 정보 줄이기").
    // 그 줄이 있으면 이동 줄에서 같은 노선을 되풀이하지 않는다.
    val routeBasis = RouteBasis.label(plan.routeKey, plan.routeDetail, plan.routeSummary, plan.routeDistanceM)

    val rows = buildList {
        // 직접 정한 시각이면 그 시각에 일어나 출발까지 준비할 수 있는 분(서버 effective_prep_minutes, BE-H3f)으로 그린다.
        // 구버전 서버(필드 없음)는 예전처럼 계획한 준비 시간이다.
        preparedMinutes(plan.prepMinutes, plan.effectivePrepMinutes, plan.isUserAlarm)?.takeIf { prepApplies }?.let {
            add(
                PlanRow(
                    "준비 시간",
                    it,
                    prepNote(plan, prepBlocks.size, prepEnabledByUser(includePrep, originLat, originPlaceId)),
                    PlanRow.Kind.PREP,
                    if (plan.prepSource == AlarmPlanDto.PREP_OBSERVED) "측정 · 준비 기록" else "고정 · 설정한 준비 시간",
                ),
            )
        }
        plan.travelMinutes?.let {
            val label = plan.travelMode?.takeIf(String::isNotBlank)?.let { m -> "$m 이동" }
                ?: "이동 시간"
            val bits = buildList {
                // "실측" 이라고 쓰지 않는다. 카카오 추정치를 측정값처럼 읽게 한다.
                add(travelSourceNote(plan.travelTimeSource, plan.travelSampleCount))
                // 집이 아닌 출발지면 **먼저** 밝힌다. 이동 시간이 그 좌표
                // 기준으로 계산됐는데 화면이 감추면 알람 시각이 설명되지 않는다.
                originLabel?.takeIf { l -> l.isNotBlank() }?.let { l -> add("${l}에서 출발") }
                if (routeBasis == null) {
                    plan.routeDetail?.takeIf(String::isNotBlank)?.let(::add)
                    plan.routeSummary?.takeIf(String::isNotBlank)?.let(::add)
                }
            }
            val source = when {
                (plan.travelSampleCount ?: 0) > 0 -> "고정 예상 · 기록 ${plan.travelSampleCount}회로 보정"
                plan.travelTimeSource?.contains("+observed_") == true -> "고정 예상 · 기록으로 보정(횟수 미확인)"
                plan.travelSampleCount == null && plan.travelTimeSource.isNullOrBlank() -> "고정 예상 · 보정 횟수 미확인"
                else -> "고정 예상 · 보정 0회"
            }
            add(PlanRow(label, it, bits.joinToString(" · "), PlanRow.Kind.TRAVEL, source))
        }
        plan.bufferMinutes?.let {
            add(PlanRow("안전 버퍼", it, bufferNote(plan.bufferSource), PlanRow.Kind.BUFFER,
                if (plan.bufferSource == "learned") "측정 · 늦은 기록으로 조정" else "고정 · 기본 여유"))
        }
    }

    val today = LocalDate.now(zone)
    val whenLabel = relativeDayLabel(ChronoUnit.DAYS.between(today, startLocal.toLocalDate()))

    // 알람까지 남은 분. 음수면 이미 지났다. 표시 문구와 단계 판정이 **같은
    // 값**에서 나와야 둘이 어긋나지 않는다.
    val minutesToAlarm = alarmLocal?.let {
        Duration.between(OffsetDateTime.now(zone), it).toMinutes()
    }
    val remaining = minutesToAlarm?.let { minutes ->
        if (minutes <= 0) "지난 알람" else "${minutes / 60}시간 ${minutes % 60}분 남았어요"
    }

    return AlarmPlanView(
        eventId = id,
        whenLabel = whenLabel,
        dateLabel = "${startLocal.format(DATE_FORMAT)} ${dayLabel(startLocal.toLocalDate())}",
        eventTitle = "${com.swpp.wakeup.domain.model.ClockText.label(startLocal)} $title",
        eventPlace = place?.let { p ->
            listOfNotNull(p.name, p.address?.takeIf(String::isNotBlank)).joinToString(" · ")
        } ?: "장소 없음",
        sensitivityTag = tag?.label,
        isFirstAlarm = isFirstAlarm,
        title = title,
        placeName = place?.name?.takeIf { it.isNotBlank() },
        travelMode = plan.travelMode?.takeIf { it.isNotBlank() },
        bufferSource = plan.bufferSource,
        alarmConfirmed = plan.alarmConfirmed,
        recommendedAlarmAtMillis = plan.alarmAt
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.toInstant()?.toEpochMilli(),
        latenessSensitive = latenessSensitivity == "high",
        alarmAt = alarmLocal?.format(ALARM_FORMAT),
        meridiem = alarmLocal?.let { if (it.hour < 12) "AM" else "PM" } ?: "",
        remaining = remaining,
        onTimeProbability = plan.ringProbability,
        tauUsed = plan.tauUsed,
        tauSourceLabel = tauSourceLabel(tauOverride, tag?.label),
        confidence = plan.toConfidence(),
        breakdown = rows,
        prepBlocks = prepBlocks,
        totalMinutes = plan.totalMinutes,
        arrivalLine = arriveLocal?.let { "${com.swpp.wakeup.domain.model.ClockText.label(it)} 도착 예정" },
        arrivalAt = arriveLocal?.let { com.swpp.wakeup.domain.model.ClockText.label(it) },
        startAtMillis = start.toInstant().toEpochMilli(),
        travelMinutes = plan.travelMinutes,
        prepApplies = prepApplies,
        computedAtMillis = plan.computedAt
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.toInstant()?.toEpochMilli(),
        status = plan.status,
        statusLabel = plan.statusLabel,
        routeKey = plan.routeKey?.takeIf { it.isNotBlank() },
        // false 일 때만 알린다. null(고른 적 없음)과 true(그대로 쓰임)는
        // 사용자가 알 필요가 없다.
        alarmAtMillis = alarmLocal?.toInstant()?.toEpochMilli(),
        userAlarm = plan.isUserAlarm,
        prepMarginLabel = prepMarginLabel(plan.prepMarginMinutes, plan.isUserAlarm),
        departByMillis = departBy?.toInstant()?.toEpochMilli(),
        arriveAtMillis = arriveAt?.toInstant()?.toEpochMilli(),
        altRouteKey = plan.altRouteKey?.takeIf { it.isNotBlank() },
        routeFellBack = plan.routeChoiceHonored == false,
        // 알람 시각을 아는 곳은 여기뿐이다(화면에는 표시 문자열만 간다).
        // 시각이 없으면 아직 계산되지 않은 것이므로 "지나지 않았다" 로 둔다.
        alarmPassed = (minutesToAlarm ?: 1L) <= 0L,
        // 일정 시각이 지났는가. 알람과 따로 본다 — 알람은 지났지만 일정은
        // 아직 안 온 구간(준비·이동 중)이 이 화면의 본래 자리다.
        eventPassed = start.isBefore(OffsetDateTime.now()),
        // Partly AI-generated (Claude) — 추적 근거가 없을 때 "준비 중" 을 말할 수 있는 끝.
        departPassed = departBy?.isAfter(OffsetDateTime.now()) == false,
        // 알람 등록(toSchedule)과 같은 기준이다. 값이 없으면 알람이 울리지 않는다.
        alarmOn = alarmOn == true,
        routeDetail = plan.routeDetail?.takeIf { it.isNotBlank() },
        routePath = plan.routePoints.toGeoPoints(),
        originPoint = originLat?.let { lat -> originLng?.let { lng -> GeoPoint(lat, lng) } },
        destinationPoint = place?.let { GeoPoint(it.lat, it.lng) },
        routeDistanceM = plan.routeDistanceM,
        // 지금 더 빠른 대안. 고른 경로는 위에서 그대로 넘겼고, 이건 지도에
        // 겹쳐 보여 주기만 한다.
        altRoutePath = plan.altRoutePoints.toGeoPoints(),
        altRouteLabel = plan.altRouteLabel?.takeIf { it.isNotBlank() },
        altFasterMinutes = plan.altFasterMinutes?.takeIf { it > 0 },
        skipped = skipped,
        routeBasis = routeBasis,
        recurring = recurrenceId != null,
        proposal = plan.alarmProposal?.toProposal(),
    )
}

// Partly AI-generated (Claude)
/** 바꾸자는 제안. 경로 key 가 없으면 바꿀 수 없으니 버린다. 도착 시각은 기기 시간대 "H:mm". */
internal fun SwitchSuggestionDto.toSuggestion(zone: ZoneId = ZoneId.systemDefault()): SwitchSuggestion? {
    val key = routeKey?.trim()?.takeIf { it.isNotEmpty() } ?: return null
    return SwitchSuggestion(
        routeKey = key,
        label = label?.trim()?.takeIf { it.isNotEmpty() },
        arriveAtLabel = arriveAt
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.atZoneSameInstant(zone)
            ?.let { com.swpp.wakeup.domain.model.ClockText.label(it) },
        lateMinutes = (lateMinutes ?: 0).coerceAtLeast(0),
        savesMinutes = (savesMinutes ?: 1).coerceAtLeast(1),
    )
}

// Partly AI-generated (Claude)
/**
 * 안전 버퍼 줄의 근거. 서버 `buffer_source` 는 `fixed`(기본 5분, 서버 0.20.0 부터. 그 전에는 10분) 또는
 * `learned`(지각 이력으로 조정, todo §1 안전 버퍼 조정)다. 모르는 값은 고정값으로 본다.
 */
internal fun bufferNote(source: String?): String = when (source) {
    AlarmPlanDto.BUFFER_LEARNED -> "지각 기록으로 조정했어요 · 문 앞에서 실제 출발까지의 여유"
    else -> "고정값 · 문 앞에서 실제 출발까지의 여유"
}

/**
 * `[[lat, lng], ...]` 를 좌표 목록으로.
 *
 * 서버가 보낸 배열의 모양을 믿지 않는다. 길이가 2 미만인 항목이나 숫자가
 * 아닌 값이 섞이면 **그 점만 버리고** 나머지로 경로를 그린다 — 한 점 때문에
 * 지도와 진행률이 통째로 사라지는 것보다 낫다.
 */
private fun List<List<Double>>.toGeoPoints(): List<GeoPoint> =
    mapNotNull { pair ->
        if (pair.size >= 2) GeoPoint(lat = pair[0], lng = pair[1]) else null
    }

/**
 * 알람 등록·이동 추적에 쓸 형태로 바꾼다.
 *
 * **계산되지 않은 계획은 건너뛴다.** 알람 시각이 없으면 등록할 것이 없다.
 * 집 위치가 없거나 장소가 없어 `status != ok` 인 일정이 그렇다. 이때 임의의
 * 시각을 만들어 등록하면 엉뚱한 시간에 울린다.
 *
 * 좌표는 판별 기준점이다 — 집은 출발, 일정 장소는 도착. 둘 다 없으면 알람은
 * 울리지만 추적은 하지 않는다([AlarmSchedule.canTrack]).
 */
internal fun EventDto.toSchedule(zone: ZoneId, profile: ProfileDto): AlarmSchedule? {
    if (alarmOn != true) return null
    val plan = alarmPlan ?: return null
    if (plan.status != AlarmPlanDto.STATUS_OK) return null

    // **기기 알람은 울릴 시각으로 건다**(iter4 BE-H3). `alarm_at`(추천)으로 걸면 직접 정한 시각이 무시된다.
    val alarm = plan.ringAt
        ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
        ?: return null
    val start = runCatching { OffsetDateTime.parse(startAt) }.getOrNull() ?: return null

    val alarmLocal = alarm.atZoneSameInstant(zone)
    val startLocal = start.atZoneSameInstant(zone)
    val arriveLocal = plan.arriveAt
        ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
        ?.atZoneSameInstant(zone)

    return AlarmSchedule(
        eventId = id,
        alarmAtMillis = alarm.toInstant().toEpochMilli(),
        departByMillis = plan.departBy
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.toInstant()?.toEpochMilli(),
        arriveAtMillis = plan.arriveAt
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.toInstant()?.toEpochMilli(),
        startAtMillis = start.toInstant().toEpochMilli(),
        lastDepartAtMillis = plan.lastDepartAt
            ?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
            ?.toInstant()?.toEpochMilli(),
        alarmLabel = alarmLocal.format(ALARM_FORMAT),
        meridiem = if (alarmLocal.hour < 12) "AM" else "PM",
        eventLine = "${com.swpp.wakeup.domain.model.ClockText.label(startLocal)} $title",
        placeName = place?.let { p ->
            listOfNotNull(p.name, p.address?.takeIf(String::isNotBlank)).joinToString(" · ")
        },
        arrivalLine = arriveLocal?.let { "${com.swpp.wakeup.domain.model.ClockText.label(it)} 도착 예정" },
        homeLat = originLat ?: profile.homeLat,
        homeLng = originLng ?: profile.homeLng,
        destLat = place?.lat,
        destLng = place?.lng,
        prepMinutes = plan.prepMinutes,
        // 블록 목록을 알람과 함께 저장한다. 알람이 울리는 순간 네트워크가
        // 없을 수 있고, 그때 목록을 조회하지 못하면 아침 기록을 시작할 수 없다.
        prepBlocks = (plan.prepBreakdown ?: emptyList()).mapNotNull { row ->
            val id = row.blockId ?: return@mapNotNull null
            ScheduledBlock(
                blockId = id,
                name = row.name,
                plannedMinutes = row.minutes,
                parallelizable = row.parallelizable,
            )
        },
    ).let { s ->
        // 답을 기다리는 제안이면 마감에 기기가 스스로 정할 수 있게 함께 둔다(BE-H3d, 6절)
        val p = plan.alarmProposal?.toProposal() ?: return@let s
        s.copy(proposedAlarmAtMillis = p.proposedAtMillis, proposalAnswerByMillis = p.answerByMillis, proposalReason = p.reasonText)
    }
}

// Partly AI-generated (Claude) — BE-PREF(서버 0.22.0)
/**
 * 기본으로 고른 경로에 다는 말. 같은 도착지 근거여도 서버가 그 경로를 못 찾아 같은 수단의 다른 후보를 골랐으면
 * (`preferred_match == same_mode_fallback`) "지난번에 고른 경로" 라고 하지 않는다. 구버전 서버(필드 없음)는 예전처럼
 * "지난번에 고른 경로" 다.
 */
internal fun preferredCaptionOf(basis: String?, match: String?): String? = when (basis) {
    RouteCandidateResponse.BASIS_SAME_DESTINATION ->
        if (match == RouteCandidateResponse.MATCH_SAME_MODE) "지난번과 같은 수단" else "지난번에 고른 경로"
    RouteCandidateResponse.BASIS_RECENT_MODE -> "자주 쓰는 수단"
    else -> null
}

// Partly AI-generated (Claude) — P16
/**
 * 추천 경로가 최단이 아닐 때 그 카드에 다는 이유. "3분 더 걸리지만 1,500원 싸요".
 *
 * 숫자는 두 후보의 `minutes` · `fare` 그대로다. 추천이 최단과 같거나, 어느 쪽 요금이라도 모르거나,
 * 추천이 더 싸지 않으면 null — 이유를 지어내지 않는다. 시간이 같으면(환승 수로 갈린 최단) "시간은 같고".
 */
internal fun fareTradeNote(recommended: RouteCandidateDto?, fastest: RouteCandidateDto?): String? {
    if (recommended == null || fastest == null || recommended.key == fastest.key) return null
    val saving = (fastest.fare ?: return null) - (recommended.fare ?: return null)
    if (saving <= 0) return null
    val slower = recommended.minutes - fastest.minutes
    if (slower < 0) return null
    val won = "%,d원".format(java.util.Locale.KOREA, saving)
    return if (slower == 0) "시간은 같고 $won 싸요" else "${slower}분 더 걸리지만 $won 싸요"
}

/** 서버 ISO 시각 → 기기 시간대의 날짜 · 시각. 없거나 읽을 수 없으면 null (Partly AI-generated (Claude)) */
internal fun localTimeOf(iso: String?, zone: ZoneId = ZoneId.systemDefault()): java.time.LocalDateTime? =
    iso?.let { runCatching { OffsetDateTime.parse(it).atZoneSameInstant(zone).toLocalDateTime() }.getOrNull() }

// Partly AI-generated (Claude) — BE-H3f(서버 0.22.0)
/** "왜 이 시각인가요" 막대의 준비 구간 분. 직접 정한 시각이고 서버가 값을 주면 그 값, 아니면 계획한 준비 시간 */
internal fun preparedMinutes(planned: Int?, effective: Int?, userAlarm: Boolean): Int? =
    if (userAlarm && effective != null) effective else planned

/** 서버 `prep_margin_minutes` → 화면 말. 직접 정한 시각일 때만, 0 이면 쓰지 않는다 */
internal fun prepMarginLabel(margin: Int?, userAlarm: Boolean): String? = when {
    !userAlarm || margin == null || margin == 0 -> null
    margin < 0 -> "준비 시간이 ${-margin}분 모자라요"
    else -> "준비 시간이 ${margin}분 남아요"
}
