"""일정 API 시리얼라이저. back-spec.md 5.3."""

from __future__ import annotations

import json
from functools import cached_property

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.common import request_log
from apps.routing.clients import CAR_KEYS

from .alarms import alarm_states

# 서비스 범위 판정. `views.py` 가 아니라 `geo.py` 에서 가져온다 — 시리얼라이저가
# 뷰를 import 하면 순환이 된다.
from .geo import in_service_area, validate_route_distance
from .models import Event, EventTag, Place


def _as_list(value) -> list:
    """JSON 필드를 **반드시 배열로** 내려준다.

    DB 에 문자열이 들어가 있어도 배열로 고쳐 내보낸다. 앱은 Gson 으로 파싱하는데
    배열을 기다리는 자리에 문자열이 오면 그 필드만 비는 것이 아니라 **응답 전체가
    파싱 실패**한다. 일정 목록이 통째로 날아가고 화면은 "오프라인" 으로 떨어진다.
    실기기에서 그 증상을 만났다 — 원인은 `db_default` 가 JSON 배열이 아니라 JSON
    문자열이었던 것(`planning/migrations/0007`).

    기본값은 고쳤지만 이 방어를 남긴다. 한 필드가 전 응답을 깨뜨릴 수 있는 구조
    자체를 막는 값이 크고, 비용은 함수 호출 하나다.
    """
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        return parsed if isinstance(parsed, list) else []
    return []


class PlaceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Place
        fields = ("id", "name", "address", "lat", "lng", "kakao_place_id")
        read_only_fields = ("id",)


class EventTagSerializer(serializers.ModelSerializer):
    """종류 응답. 일정 응답의 `tag` 에도 쓴다. 주인(`user`)은 내보내지 않는다.

    `custom` 은 사용자가 만든 종류인지다(BE-21). 사용자 종류의 `default_tau` 는 null 일 수
    있고, 그러면 프로필 기본 τ 를 쓴다.
    """

    custom = serializers.BooleanField(read_only=True)

    class Meta:
        model = EventTag
        fields = ("id", "key", "label", "default_tau", "penalty_shape", "custom")
        read_only_fields = fields


class AlarmPlanSerializer(serializers.Serializer):
    """일정에 딸린 알람 계획.

    `on_time_probability` 는 **null 일 수 있다.** 준비·이동 **둘 다** 변동성을 모를 때(점추정)
    비운다. 한쪽만 알면 채운다(11-20, BE-H3c) — 모르는 쪽을 예상값에 고정하므로 조금 높게 나올
    수 있고, 그 사실은 `confidence_basis` 가 알려 준다. 정수는 1~99 이고 100 은 내지 않는다.
    같은 값의 소수 한 자리는 `on_time_probability_precise`(0.1~99.9)다. 식: `planning/on_time.py`.

    왜 null 인지는 `confidence_basis` 가 알려준다. 앱은 계산할 수 없다는
    문구와 구체적인 이유를 표시한다 — 사용자가 할 수 있는 행동이 다르다.

    | confidence_basis | 뜻 | 사용자가 할 일 |
    | --- | --- | --- |
    | `observed` | 양쪽 모두 변동성 근거가 있어 확률을 계산함 | — |
    | `point_estimate` | 둘 다 점추정. 확률 없음 | 준비 범위·이동 보정 근거가 필요함 |
    | `travel_variance_unknown` | 준비만 변동성 있음. 확률은 이동을 예상값으로 두고 냄 | 이동 기록 학습·재계산이 필요함 |
    | `prep_variance_unknown` | 이동만 변동성 있음. 확률은 준비를 예상값으로 두고 냄 | 루틴 블록에 범위를 넣으면 된다 |
    """

    status = serializers.CharField()
    # 앱이 그대로 보이는 해요체 문구(`AlarmPlan.STATUS_LABELS`). 분기는 `status` 로 한다.
    status_label = serializers.CharField()
    alarm_at = serializers.DateTimeField(allow_null=True)
    depart_by = serializers.DateTimeField(allow_null=True)
    arrive_at = serializers.DateTimeField(allow_null=True)
    # 버퍼 없이 이동 예상만 뺀 마지막 출발 시각(알파 테스트 12-01). 이때까지 출발하지 않았으면 지금 나가도
    # 늦는다 — 앱이 다시 울린다. 계산하지 못했거나 이 필드 전 계획이면 null. (Partly AI-generated (Claude))
    last_depart_at = serializers.DateTimeField(allow_null=True)
    prep_minutes = serializers.IntegerField(allow_null=True)
    travel_minutes = serializers.IntegerField(allow_null=True)
    travel_sample_count = serializers.IntegerField()
    buffer_minutes = serializers.IntegerField(allow_null=True)
    total_minutes = serializers.IntegerField(allow_null=True)
    tau_used = serializers.FloatField(allow_null=True)
    on_time_probability = serializers.SerializerMethodField()
    on_time_probability_precise = serializers.SerializerMethodField()
    # 확률이 없을 때 그 이유. 위 표 참고.
    confidence_basis = serializers.CharField()
    travel_mode = serializers.CharField()
    route_summary = serializers.CharField()
    route_key = serializers.CharField()
    route_detail = serializers.CharField()
    # 경로 폴리라인 `[[lat, lng], ...]`. 앱이 지도에 경로선을 그리고, 이동한
    # 거리 비율로 진행률을 계산한다. 좌표를 못 받았으면 빈 배열이다.
    route_path = serializers.SerializerMethodField()
    # `route_path` 를 따라간 길이(m). 진행률의 분모다. 좌표가 없으면 null.
    route_distance_m = serializers.IntegerField(allow_null=True)

    # 지금 더 빠른 대안 경로. **고른 경로는 그대로 두고** 지도에 초록 점선으로
    # 겹쳐 보여 주기만 한다. 대안이 없으면 key·label 이 빈 문자열이고
    # `alt_faster_minutes` 가 null, `alt_route_path` 가 빈 배열이다.
    #
    # `alt_faster_minutes` 는 **차이**다. 대안의 절대 소요시간을 내리지 않는
    # 이유는 `travel_minutes` 가 학습 보정과 tau 분위수를 거친 값이어서, 두
    # 숫자를 나란히 놓으면 기준이 다른 비교가 되기 때문이다.
    alt_route_key = serializers.CharField()
    alt_route_label = serializers.CharField()
    alt_faster_minutes = serializers.IntegerField(allow_null=True)
    alt_route_path = serializers.SerializerMethodField()
    # 블록별 내역. 근거 카드가 "샤워 14분 · 옷 5분" 을 그린다.
    # 블록이 없으면 빈 배열이다.
    prep_breakdown = serializers.SerializerMethodField()
    # 사용자가 고른 경로가 그대로 쓰였는지. 배차가 바뀌어 사라지면 서버가
    # 대체 경로로 계산하는데, 화면이 그 사실을 알려야 한다.
    route_choice_honored = serializers.SerializerMethodField()

    # 이 계획을 언제 계산했는지.
    #
    # **표시해야 하는 값이다.** 앱이 임박한 일정의 경로를 15분마다 다시 계산하고
    # (`RouteRefreshWorker`) 그때 알람 시각과 이동 시간이 바뀐다. 이 값이 없으면
    # 사용자는 화면의 숫자가 방금 받은 것인지 어제 계산한 것인지 알 수 없고,
    # 배차가 바뀌었는데도 낡은 값을 믿고 움직인다.
    computed_at = serializers.DateTimeField()

    # 계산에 쓴 값의 출처. 세 값의 신뢰도가 다른데 나란히 놓으면 전부
    # 학습된 값처럼 읽힌다(front-spec S_alarm 의 지적). 서버가 명시한다.
    prep_source = serializers.SerializerMethodField()
    buffer_source = serializers.SerializerMethodField()
    travel_time_source = serializers.SerializerMethodField()

    # Partly AI-generated (Claude) — BE-P100. 정수는 소수에서 만든다. 0.21.0 에 저장된 100 도 99 다.
    def get_on_time_probability_precise(self, obj) -> float | None:
        from apps.planning import on_time

        return on_time.stored(obj.on_time_probability_precise, obj.on_time_probability)

    def get_on_time_probability(self, obj) -> int | None:
        from apps.planning import on_time

        return on_time.whole(self.get_on_time_probability_precise(obj))

    def get_route_path(self, obj) -> list:
        return _as_list(obj.route_path)

    def get_alt_route_path(self, obj) -> list:
        return _as_list(obj.alt_route_path)

    def get_prep_breakdown(self, obj) -> list:
        return _as_list(obj.prep_breakdown)

    def get_route_choice_honored(self, obj) -> bool | None:
        chosen = (obj.event.route_key or "").strip()
        if not chosen:
            return None  # 고른 적이 없다
        return chosen == (obj.route_key or "")

    def get_prep_source(self, obj) -> str:
        """준비 시간의 출처.

        이제 계산기가 직접 기록한다. 추측하지 않는다.

          observed        블록 관측 기반
          declared_range  블록에 범위를 신고했다 (변동성 있음)
          declared_point  블록을 신고했지만 범위가 한 점이다
          onboarding      블록이 없어 온보딩 응답을 썼다
          fixed           온보딩도 없어 기본값을 썼다
          not_from_home   준비 단계가 없다(출발지를 따로 골랐거나 `include_prep` false)

        `not_from_home` 은 0분과 다르다. 0분은 "준비를 순식간에 한다" 로 읽히고
        이 값은 "해당되지 않는다" 다. 화면이 준비 항목을 그리지 않는 근거다.
        """
        if obj.prep_minutes is None:
            return ""
        return obj.prep_source or "fixed"

    def get_buffer_source(self, obj) -> str:
        """`fixed`(기본값) 또는 `learned`(지각 이력으로 조정, `planning.buffers`).

        출처 필드가 생기기 전 계획은 빈 값이다. 그때는 모두 기본값이었다.
        """
        if obj.buffer_minutes is None:
            return ""
        return obj.buffer_source or "fixed"

    def get_travel_time_source(self, obj) -> str:
        return obj.travel_source or ""

    def to_representation(self, obj):
        # Partly AI-generated (Claude)
        # 알람 확인 · 직접 정한 시각 · "바꿀까요" 제안(iter4 H2-3). 위 필드는 그대로 두고 덧붙인다.
        # `alarm_at` 은 계속 추천 시각이고, 울릴 시각은 `effective_alarm_at` 이다.
        # 계약: docs/iter4/server-alarm-control.md
        from apps.planning.alarm_control import present

        data = super().to_representation(obj)
        data.update(present(obj))
        return data


class EventSerializer(serializers.ModelSerializer):
    """일정 조회용. 장소·태그·알람 계획을 펼쳐서 내린다.

    클라이언트가 목록 한 번으로 화면을 그릴 수 있게 중첩해서 준다. 홈 화면이
    일정마다 알람을 또 조회하면 N+1 왕복이 된다.
    """

    place = serializers.SerializerMethodField()
    tag = EventTagSerializer(read_only=True)
    lateness_sensitivity = serializers.SerializerMethodField()
    alarm_plan = serializers.SerializerMethodField()
    alarm_on = serializers.SerializerMethodField()
    is_first_alarm = serializers.SerializerMethodField()
    repeat_weekdays = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = (
            "id",
            "title",
            "start_at",
            "source",
            # 캘린더에서 가져온 일정의 원본 식별자. 직접 입력이면 null 이다.
            # 클라이언트가 "이미 가져온 일정" 을 알아야 목록에서 중복 선택을
            # 막을 수 있다.
            "external_id",
            "recurrence_id",
            "recurrence_date",
            "repeat_weekdays",
            "place",
            "destination_is_home",
            "tag",
            "tau_override",
            "lateness_sensitivity",
            "route_key",
            "origin_lat",
            "origin_lng",
            "origin_label",
            # 출발지가 저장한 집이면 그 id(R3-2). 좌표는 위 `origin_*` 에도 있다.
            "origin_place_id",
            # 사용자가 고른 값(null 은 출발지로 정함)과 그 결과.
            "include_prep",
            "prep_applies",
            # "안 감" 표시. 바꾸는 곳은 `POST/DELETE /api/events/{id}/skip` 뿐이다.
            "skipped",
            "skipped_at",
            "alarm_enabled",
            "alarm_on",
            "is_first_alarm",
            "alarm_plan",
            "created_at",
        )
        read_only_fields = (
            "id", "source", "external_id", "origin_place_id", "prep_applies", "skipped",
            "skipped_at", "created_at",
        )

    def get_place(self, obj):
        if not obj.destination_is_home:
            return PlaceSerializer(obj.place).data if obj.place is not None else None
        destination = obj.resolve_destination(obj.user.profile)
        if destination is None:
            return None
        lat, lng, label = destination
        return {
            "id": None, "name": label, "address": "", "lat": lat, "lng": lng,
            "kakao_place_id": None,
        }

    def get_repeat_weekdays(self, obj):
        return obj.recurrence.weekdays if obj.recurrence_id is not None else []

    def get_lateness_sensitivity(self, obj) -> str:
        tau = obj.effective_tau
        if tau >= 0.95:
            return "high"
        if tau >= 0.85:
            return "normal"
        return "low"

    @cached_property
    def _alarm_states(self):
        # 한 응답에서 한 번만 조회한다. 목록 필터·페이지 밖 일정도 판정에 포함한다.
        return alarm_states(self.context["request"].user)

    def get_alarm_on(self, obj):
        return self._alarm_states.get(obj.pk, (False, False))[0]

    def get_is_first_alarm(self, obj):
        return self._alarm_states.get(obj.pk, (False, False))[1]

    def get_alarm_plan(self, obj):
        plan = getattr(obj, "alarm_plan", None)
        if plan is None:
            return None
        return AlarmPlanSerializer(plan).data


class PlaceInputSerializer(serializers.Serializer):
    """일정 생성 시 함께 넘어오는 장소.

    카카오 검색 결과를 그대로 받는다. `kakao_place_id` 가 같으면 기존 행을
    재사용해 중복을 막는다.
    """

    name = serializers.CharField(max_length=120)
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)
    address = serializers.CharField(max_length=200, required=False, allow_blank=True)
    kakao_place_id = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )

    def validate(self, attrs):
        """목적지도 국내여야 한다.

        **출발지만 막고 있었다.** 파리를 목적지로 넣으면 일정이 201 로
        생성되고, 알람 계산이 카카오에 국외 목적지를 물어 쿼터를 쓰고 실패한다.
        경로의 양 끝이 모두 국내여야 카카오가 답한다.

        `Place` 는 전역 공유 표라서 더 중요하다 — 국외 행이 쌓이면 다른
        사용자의 검색 결과에도 섞인다.
        """
        lat, lng = attrs.get("lat"), attrs.get("lng")
        if lat is not None and lng is not None and not in_service_area(lat, lng):
            raise serializers.ValidationError(
                {"lat": "국내 좌표만 목적지로 쓸 수 있어요."}
            )
        return attrs

    def resolve(self) -> Place:
        data = self.validated_data
        kakao_id = (data.get("kakao_place_id") or "").strip() or None

        if kakao_id:
            place, _ = Place.objects.update_or_create(
                kakao_place_id=kakao_id,
                defaults={
                    "name": data["name"],
                    "lat": data["lat"],
                    "lng": data["lng"],
                    "address": data.get("address", ""),
                },
            )
            return place

        # 수동 입력. 같은 이름·좌표가 이미 있으면 재사용한다.
        place, _ = Place.objects.get_or_create(
            name=data["name"],
            lat=data["lat"],
            lng=data["lng"],
            kakao_place_id=None,
            defaults={"address": data.get("address", "")},
        )
        return place


class EventWriteSerializer(serializers.ModelSerializer):
    """일정 생성·수정.

    `user` 는 요청에서 받지 않는다. **뷰가 `request.user` 를 넣는다.**
    받으면 남의 계정에 일정을 만들 수 있다.
    """

    place = PlaceInputSerializer(required=False, allow_null=True)
    tag_key = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    repeat_weekdays = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6), required=False,
        max_length=7, default=list,
    )
    # 저장한 집에서 출발(R3-2). 주면 서버가 `origin_*` 를 그 집 좌표로 채운다. null 이면 뗀다.
    # 좌표만 바꾸고 이 값을 보내지 않으면 뗀다(다른 곳에서 출발). (Partly AI-generated (Claude))
    origin_place_id = serializers.IntegerField(required=False, allow_null=True)
    # 일정 추가 화면이 연 순간 만든 id(UUID 권장). 생성에만 쓰고 수정에서는 무시한다.
    # 같은 값으로 다시 보내면 뷰가 처음 만든 일정을 200 으로 돌려준다. (Partly AI-generated (Claude))
    client_request_id = serializers.RegexField(
        r"^[A-Za-z0-9_-]{8,64}$",
        required=False,
        allow_blank=True,
        error_messages={"invalid": "client_request_id 는 영문·숫자·-·_ 8~64자여야 해요."},
    )

    class Meta:
        model = Event
        fields = (
            "id",
            "client_request_id",
            "title",
            "start_at",
            "place",
            "destination_is_home",
            "tag_key",
            "tau_override",
            "alarm_enabled",
            "repeat_weekdays",
            "route_key",
            "origin_lat",
            "origin_lng",
            "origin_label",
            "origin_place_id",
            "include_prep",
        )
        read_only_fields = ("id",)

    def validate_origin_place_id(self, value):
        """내 저장한 집만 받는다. 남의 id 는 없는 것과 같은 답이다."""
        if value is None:
            return None
        from apps.accounts.models import SavedPlace

        place = SavedPlace.objects.filter(user=self.context["request"].user, pk=value).first()
        if place is None:
            raise serializers.ValidationError("저장한 집이 없어요.")
        return place

    def validate_place(self, value):
        # PATCH의 partial=True가 중첩 serializer에도 적용되지만 장소는 좌표를
        # 포함한 완전한 객체로 교체한다. 빠진 필드를 거리 검사 전에 400으로 돌린다.
        if value is None:
            return None
        place = PlaceInputSerializer(data=value)
        place.is_valid(raise_exception=True)
        return place.validated_data

    def validate(self, attrs):
        """출발지 좌표는 둘 다 있거나 둘 다 없어야 한다.

        하나만 받아 조용히 집으로 폴백하면, 사용자는 자기가 고른 곳에서
        출발한다고 믿는데 알람은 집 기준으로 계산된다. 모델 CheckConstraint 와
        같은 규칙을 API 층에서 먼저 막아 읽을 수 있는 오류를 준다.

        부분 수정(PATCH)에서는 저장된 값과 합쳐서 판단한다.
        """
        if self.instance is not None and "repeat_weekdays" in attrs:
            # 요일은 반복 회차를 "이후 일정 모두"(`scope: following`)로 고칠 때만 바꾼다(iter4 A2).
            # 하루치만 고치는 "이 일정만" 에는 뜻이 없고, 단일 일정을 반복으로 바꾸는 길은 아직 없다.
            # 뷰가 `context["scope"]` 를 넣는다. (Partly AI-generated (Claude))
            following = (
                self.context.get("scope") == "following" and self.instance.recurrence_id is not None
            )
            if not following:
                raise serializers.ValidationError(
                    {"repeat_weekdays": "반복 요일은 반복 일정을 '이후 일정 모두'로 고칠 때만 바꿀 수 있어요."}
                )
            if not attrs["repeat_weekdays"]:
                raise serializers.ValidationError(
                    {"repeat_weekdays": "요일을 하나 이상 골라 주세요. 반복을 끝내려면 '이후 일정 모두 삭제'를 쓰면 돼요."}
                )
            attrs["repeat_weekdays"] = sorted(set(attrs["repeat_weekdays"]))
        days = attrs.get("repeat_weekdays")
        if days and self.instance is None:
            if attrs["start_at"] < timezone.now():
                raise serializers.ValidationError({"start_at": "반복 시작은 지금 이후로 정해 주세요."})
            attrs["repeat_weekdays"] = sorted(set(days))
        # 저장한 집을 고르면 좌표를 그 집으로 맞춘다. 좌표만 바꾸면 저장한 집을 뗀다.
        if "origin_place_id" in attrs:
            saved = attrs.pop("origin_place_id")
            attrs["origin_place"] = saved
            if saved is not None:
                attrs["origin_lat"], attrs["origin_lng"] = saved.lat, saved.lng
                attrs["origin_label"] = saved.label[:80]
        elif {"origin_lat", "origin_lng"} & self.initial_data.keys():
            attrs["origin_place"] = None
        lat = attrs.get("origin_lat", getattr(self.instance, "origin_lat", None))
        lng = attrs.get("origin_lng", getattr(self.instance, "origin_lng", None))
        if (lat is None) != (lng is None):
            raise serializers.ValidationError(
                {"origin_lat": "origin_lat 과 origin_lng 는 함께 보내야 해요."}
            )

        # 국내 좌표만 받는다. `GET /api/routes/candidates` 는 이미 막고 있었는데
        # **여기에는 검사가 없어서 국외 출발지가 일정에 저장됐다.** 그러면
        # 알람 계산이 국외 좌표로 카카오를 불러 쿼터를 쓰고 실패한다.
        # 규칙은 `geo.in_service_area` 한 곳에 둔다.
        if lat is not None and lng is not None and not in_service_area(lat, lng):
            raise serializers.ValidationError(
                {"origin_lat": "국내 좌표만 출발지로 쓸 수 있어요."}
            )

        if attrs.get("destination_is_home") and attrs.get("place") is not None:
            raise serializers.ValidationError(
                {"destination_is_home": "집을 도착지로 고르면 place 를 함께 보낼 수 없어요."}
            )
        # 검색한 장소로 바꾸면 집 선택을 해제한다. 집으로 바꾸면 이전 장소를 비운다.
        if attrs.get("place") is not None and "destination_is_home" not in attrs:
            attrs["destination_is_home"] = False
        home = attrs.get(
            "destination_is_home", getattr(self.instance, "destination_is_home", False)
        )
        if attrs.get("destination_is_home") is True:
            attrs["place"] = None

        # 장소 수정은 저장된 출발지와 합쳐 검증한다. 켬/끔이나 제목만 바꾸는
        # 요청은 기존 가까운 일정도 계속 관리할 수 있게 허용한다.
        endpoint_fields = {"place", "destination_is_home", "origin_lat", "origin_lng"}
        if self.instance is None or endpoint_fields & self.initial_data.keys():
            profile = self.context["request"].user.profile
            candidate = Event(origin_lat=lat, origin_lng=lng, destination_is_home=home)
            if "place" in attrs:
                place = attrs["place"]
                candidate.place = Place(**place) if place else None
            else:
                candidate.place = getattr(self.instance, "place", None)
            destination = candidate.resolve_destination(profile)
            if home and destination is None:
                raise serializers.ValidationError(
                    {"destination_is_home": "도착지로 쓸 집 주소를 먼저 설정해 주세요."}
                )
            origin = candidate.resolve_origin(profile)
            if origin is not None and destination is not None:
                validate_route_distance(*origin[:2], *destination[:2])
        return attrs

    def validate_route_key(self, value):
        """`GET /api/routes/candidates` 가 준 key 형식만 받는다.

        임의 문자열을 받으면 알람 계산 때 `resolve_route` 가 매번 실패해
        `ROUTE_FAILED` 가 된다. 형식을 여기서 막는다.
        """
        key = (value or "").strip()
        if not key:
            return ""
        # 자동차는 기준마다 key 가 있다("car" 추천 · "car:distance" 최단 거리, BE-8).
        if key in ("walk", "bicycle") or key in CAR_KEYS or key.startswith("transit:"):
            return key[:120]
        raise serializers.ValidationError(
            "경로 형식이 올바르지 않아요. walk/bicycle/car(:distance) 또는 transit:... 이어야 해요."
        )

    def validate_title(self, value: str) -> str:
        title = value.strip()
        if not title:
            raise serializers.ValidationError("제목을 입력해 주세요.")
        return title

    def validate_tag_key(self, value):
        key = (value or "").strip()
        if not key:
            return None
        # 남이 만든 종류는 없는 것과 같다(BE-21). 키를 알아도 붙일 수 없다.
        user = self.context["request"].user
        if not EventTag.objects.visible_to(user).filter(key=key).exists():
            raise serializers.ValidationError(f"없는 종류예요: {key}")
        return key

    @transaction.atomic
    def create(self, validated_data):
        from . import recurrence

        weekdays = validated_data.pop("repeat_weekdays", [])
        if weekdays:
            validated_data["start_at"] = recurrence.first_start(
                validated_data["start_at"], weekdays, self.context["request"].user,
            )
        place_data = validated_data.pop("place", None)
        tag_key = validated_data.pop("tag_key", None)

        event = Event(
            user=self.context["request"].user,
            source=Event.Source.MANUAL,
            creation_app_version=request_log.app_version(self.context["request"]),
            **validated_data,
        )
        event.place = self._resolve_place(place_data)
        event.tag = (
            EventTag.objects.visible_to(event.user).filter(key=tag_key).first()
            if tag_key else None
        )
        event.save()
        if weekdays:
            recurrence.attach(event, weekdays)
        return event

    @transaction.atomic
    def update(self, instance, validated_data):
        # 요청 id 는 만들 때 한 번만 정한다. 수정 요청에 실려 와도 바꾸지 않는다.
        validated_data.pop("client_request_id", None)
        # 새 요일은 뷰가 규칙에 쓴다(`recurrence.split_following`). 회차의 필드가 아니다.
        validated_data.pop("repeat_weekdays", None)
        # 바뀐 필드만 쓴다(iter4 리뷰 A2-2). 모든 열을 쓰면 읽은 뒤 다른 요청이 바꾼 값
        # (반복 규칙 `recurrence`·`recurrence_date`, "안 감" 등)을 읽어 둔 옛 값으로 되돌린다.
        # (Partly AI-generated (Claude))
        changed = {"updated_at"}
        if "place" in validated_data:
            instance.place = self._resolve_place(validated_data.pop("place"))
            changed.add("place")
        if "tag_key" in validated_data:
            key = validated_data.pop("tag_key")
            instance.tag = (
                EventTag.objects.visible_to(instance.user).filter(key=key).first()
                if key else None
            )
            changed.add("tag")

        for field, value in validated_data.items():
            setattr(instance, field, value)
            changed.add(field)
        instance.save(update_fields=sorted(changed))
        return instance

    def _resolve_place(self, place_data) -> Place | None:
        if not place_data:
            return None
        inner = PlaceInputSerializer(data=place_data)
        inner.is_valid(raise_exception=True)
        return inner.resolve()


class CalendarEventInputSerializer(serializers.Serializer):
    """기기 캘린더에서 가져온 일정 한 건.

    `EventWriteSerializer` 와 따로 두는 이유가 셋이다.

    1. **`external_id` 가 필수다.** 이 값이 중복 방지의 축이다. 없으면 같은
       캘린더 일정이 동기화마다 새로 쌓인다.
    2. `route_key`·`origin_*`·`tau_override` 를 받지 않는다. 그건 사용자가 앱에서
       고른 값이고, 가져오기가 덮어써서는 안 된다 — 캘린더에는 그런 정보가
       없으므로 매번 빈 값으로 밀어 사용자 설정을 지우게 된다.
    3. **지난 일정을 거부한다.** 과거 시각으로 계획을 만들면 알람이 즉시 울릴
       시각으로 계산되거나 등록에서 조용히 버려진다. 클라이언트가 시간 창을
       좁혀 보내야 한다.
    """

    external_id = serializers.CharField(max_length=120)
    title = serializers.CharField(max_length=120)
    start_at = serializers.DateTimeField()
    place = PlaceInputSerializer(required=False, allow_null=True)
    tag_key = serializers.CharField(required=False, allow_null=True, allow_blank=True)

    def validate_external_id(self, value: str) -> str:
        key = (value or "").strip()
        if not key:
            raise serializers.ValidationError("external_id 를 비울 수 없어요.")
        return key

    def validate_title(self, value: str) -> str:
        title = (value or "").strip()
        if not title:
            raise serializers.ValidationError("제목을 입력해 주세요.")
        return title

    def validate_tag_key(self, value):
        key = (value or "").strip()
        if not key:
            return None
        # 남이 만든 종류는 없는 것과 같다(BE-21). 키를 알아도 붙일 수 없다.
        user = self.context["request"].user
        if not EventTag.objects.visible_to(user).filter(key=key).exists():
            raise serializers.ValidationError(f"없는 종류예요: {key}")
        return key

    def validate_start_at(self, value):
        from django.utils import timezone

        if value <= timezone.now():
            raise serializers.ValidationError(
                "지난 일정은 가져올 수 없어요. 앞으로의 일정만 보내 주세요."
            )
        return value


class CalendarImportSerializer(serializers.Serializer):
    """캘린더 가져오기 배치.

    **전부 검증한 뒤 전부 적용한다.** 중간에 실패해 절반만 들어가면 사용자가
    무엇이 반영됐는지 알 수 없고, 다시 시도했을 때 어디서부터인지도 모른다.

    상한이 있는 이유는 쿼터다. 새로 만들어진 일정마다 카카오 경로를 한 번
    부르므로, 한 요청이 무료 쿼터(일 1,000건)의 상당 부분을 먹을 수 있다.
    """

    events = CalendarEventInputSerializer(many=True)

    MAX_ITEMS = 50

    def validate_events(self, value):
        if not value:
            raise serializers.ValidationError("가져올 일정이 없어요.")
        if len(value) > self.MAX_ITEMS:
            raise serializers.ValidationError(
                f"한 번에 {self.MAX_ITEMS}건까지 가져올 수 있어요."
            )

        # 같은 요청 안의 중복. 그대로 두면 update_or_create 가 두 번 돌아
        # 뒤의 것이 앞의 것을 덮어쓰는데, 어느 쪽이 남는지가 순서에 달린다.
        seen: set[str] = set()
        for row in value:
            key = row["external_id"]
            if key in seen:
                raise serializers.ValidationError(f"같은 캘린더 일정이 두 번 들어 있어요: {key}")
            seen.add(key)
        return value
