"""일정 API. back-spec.md 5.3.

**모든 조회는 `request.user` 로 좁힌다.** 목록만 필터하고 상세를 빼먹으면
남의 일정을 id 로 읽을 수 있다. `get_queryset()` 한 곳에서 걸러 상속받게 한다.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache, caches
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView

from apps.common import request_log

from apps.observations import alarm_logs
from apps.observations.models import TripReroute, current_route_key
from apps.planning import alarm_control, live_switch
from apps.planning import services as planning_services
from apps.planning.models import PlanRevision
from apps.routing import clients, timing

from . import edits, recurrence, route_history, route_preference
from .alarms import reset_alarm_overrides
from .geo import validate_route_distance
from .models import Event, EventTag
from .serializers import (
    CalendarImportSerializer,
    EventSerializer,
    EventWriteSerializer,
    PlaceInputSerializer,
)


logger = logging.getLogger(__name__)
_KST = ZoneInfo("Asia/Seoul")
_STATIC_MAP_BUDGET_CACHE_ALIAS = "static_map_budget"
_STATIC_MAP_BUDGET_KEY_PREFIX = "staticmap:upstream-calls"


class _UserScopedMixin:
    """사용자 소유 일정만 다룬다. 목록과 상세가 같은 규칙을 쓰게 한다."""

    def get_queryset(self):
        return (
            Event.objects.filter(user=self.request.user)
            .select_related("place", "tag", "alarm_plan", "user__profile", "recurrence")
        )


class EventListCreateView(_UserScopedMixin, ListCreateAPIView):
    """GET /api/events   — 목록. `?from=&to=` ISO8601 로 기간 제한
    POST /api/events   — 생성. 생성 직후 알람을 계산해 함께 내린다
    """

    def get_serializer_class(self):
        return EventWriteSerializer if self.request.method == "POST" else EventSerializer

    def get_queryset(self):
        qs = super().get_queryset().filter(recurrence.expand_for_user(self.request.user))
        raw_from = self.request.query_params.get("from")
        raw_to = self.request.query_params.get("to")
        if raw_from and (dt := parse_datetime(raw_from)):
            qs = qs.filter(start_at__gte=dt)
        if raw_to and (dt := parse_datetime(raw_to)):
            qs = qs.filter(start_at__lte=dt)
        return qs

    def create(self, request, *args, **kwargs):
        # 같은 추가 요청을 다시 보냈으면(응답을 못 받은 앱의 재시도) 처음 만든 일정을 돌려준다.
        # 검증·경로 조회를 다시 하지 않는다. (Partly AI-generated (Claude), 11-04)
        if (repeated := self._already_created(request)) is not None:
            return self._created(repeated, status.HTTP_200_OK)

        write = self.get_serializer(data=request.data)
        write.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                event = write.save()
                self._plan_new(event)
        except IntegrityError:
            # 같은 요청 둘이 동시에 왔다. 먼저 저장된 쪽을 돌려준다.
            if (repeated := self._already_created(request)) is not None:
                return self._created(repeated, status.HTTP_200_OK)
            raise

        event.refresh_from_db()
        return self._created(event, status.HTTP_201_CREATED)

    def _created(self, event, code):
        return Response(EventSerializer(event, context=self.get_serializer_context()).data, status=code)

    def _already_created(self, request):
        request_id = request.data.get("client_request_id") if hasattr(request.data, "get") else None
        if not isinstance(request_id, str) or not request_id.strip():
            return None
        return (
            Event.objects.filter(user=request.user, client_request_id=request_id.strip())
            .select_related("place", "tag", "alarm_plan", "user__profile", "recurrence")
            .first()
        )

    def _plan_new(self, event):
        """새 일정의 알람을 계산한다. 기존 일정은 선택값만 자동으로 돌린다.

        **한 번 일정은 계산이 예상하지 못한 오류로 터져도 남긴다**(11-04 피드백 "일정 추가 안될 때
        서버에서 처리"). 계산만 되돌리고 계획을 `route_failed` 로 둔다. 사용자는 입력을 다시 하지
        않고 "다시 계산" 을 누르면 된다. 오류는 로그에 스택과 함께 남긴다.

        반복 일정은 전처럼 통째로 되돌린다(500 `server_error`). 회차를 펼치다 터진 규칙을 남기면
        목록 조회(`expand_for_user`)가 같은 규칙을 다시 펼치다 매번 터진다.
        """
        if event.recurrence_id is not None:
            recurrence.expand(event.recurrence_id, reset_choices=True)
            if not recurrence.in_window(event):
                reset_alarm_overrides(event)
            return
        try:
            with transaction.atomic():
                planning_services.compute_and_store(event, trigger=PlanRevision.Trigger.CREATE)
                reset_alarm_overrides(event)
        except Exception:
            logger.exception("일정 %s 알람 계산 실패. 일정은 저장하고 계획을 실패로 둔다", event.pk)
            with transaction.atomic():
                planning_services.mark_failed(event, trigger=PlanRevision.Trigger.CREATE)
            # 계산이 경로 조회 실패로 끝났을 때(`route_failed`)와 같이 그날의 수동 켬/끔을 돌린다.
            # 이것까지 실패하면 선택값은 그대로 두고 일정만 남긴다.
            try:
                with transaction.atomic():
                    reset_alarm_overrides(event)
            except Exception:
                logger.exception("일정 %s 그날 알람 선택 초기화 실패", event.pk)


class EventDetailView(_UserScopedMixin, RetrieveUpdateDestroyAPIView):
    """GET / PATCH / DELETE /api/events/{id}"""

    def get_serializer_class(self):
        if self.request.method in ("PATCH", "PUT"):
            return EventWriteSerializer
        return EventSerializer

    def update(self, request, *args, **kwargs):
        """일정을 고치고 알람 계획을 다시 만든다. 규칙은 `edits` 와 docs/iter3/event-edit-api.md.

        본문의 `scope`(iter4 A2, docs/iter4/server-recurrence-scope.md): 없음·`"this"` 는 그 회차만,
        `"following"` 은 반복 회차면 이 회차부터 규칙을 바꾼다. 반복이 아니면 `"this"` 와 같다.
        """
        scope = _scope(request.data.get("scope") if hasattr(request.data, "get") else None)
        instance = self.get_object()
        if scope == recurrence.FOLLOWING and instance.recurrence_id is not None:
            event, write = self._update_following(request, instance)
        else:
            event, write = self._update_one(request, instance, scope)
        event.refresh_from_db()
        return Response(EventSerializer(event, context=self.get_serializer_context()).data)

    def _write(self, request, instance, scope):
        context = {**self.get_serializer_context(), "scope": scope}
        write = EventWriteSerializer(instance, data=request.data, partial=True, context=context)
        write.is_valid(raise_exception=True)
        return write

    def _update_one(self, request, instance, scope):
        """한 일정(또는 한 회차)을 고친다.

        반복 회차는 규칙과 회차를 잠근 한 트랜잭션에서 한다(리뷰 A2-2). 잠그지 않으면 동시에 온
        "이후 일정 모두" 가 이 회차를 새 규칙으로 옮긴 뒤 이 요청이 예전 규칙으로 되돌려 저장해,
        새 규칙이 같은 날 회차를 하나 더 만든다(같은 날 일정 둘 → 알람 둘). 저장도 바뀐 필드만 쓴다
        (`EventWriteSerializer.update`). (Partly AI-generated (Claude))
        """
        if instance.recurrence_id is None:
            event, write, alarm_before = self._save_one(request, instance, scope)
        else:
            try:
                with transaction.atomic():
                    _, locked = recurrence.lock_occurrence(instance)
                    event, write, alarm_before = self._save_one(request, locked, scope)
            except recurrence.ScopeError as exc:
                raise ValidationError({exc.field: exc.message}) from exc
            except Event.DoesNotExist as exc:
                raise Http404 from exc
        self._log_switch(write, event, alarm_before)
        return event, write

    def _save_one(self, request, instance, scope):
        # Partly AI-generated (Claude) — 저장 전 값. 스위치가 바뀌었는지 기록할 때 쓴다.
        alarm_before = instance.alarm_enabled
        start_before = instance.start_at
        # 계획 입력. 무엇이 실제로 바뀌었는지 보고 카카오를 부를지 정한다.
        inputs_before = edits.plan_inputs(instance)
        write = self._write(request, instance, scope)
        event = write.save()

        # 창 밖이면 지난 계획을 남기고, 다른 날로 옮기면 옮겨 간 날의 수동 켬/끔을 돌린다(BE-25).
        recurrence.replan_after_edit(event, inputs_before, start_before=start_before)
        self._preset_chosen(write, event)
        return event, write, alarm_before

    def _update_following(self, request, instance):
        """반복 회차를 "이후 일정 모두" 로 고친다. 묶음의 규칙 잠금 안에서 한 트랜잭션으로 한다.

        **이 회차의 지금 값(따로 고친 값 포함) + 바뀐 필드** 를 저장하고, 그 값으로 반복을 나눈다
        (`recurrence.split_following`, 리뷰 A2-4: 사용자가 본 값이 새 반복의 값이다).
        (Partly AI-generated (Claude))
        """
        try:
            with transaction.atomic():
                rule, event, family = recurrence.lock_series(instance)
                alarm_before = event.alarm_enabled
                start_before = event.start_at
                inputs_before = edits.plan_inputs(event)
                write = self._write(request, event, recurrence.FOLLOWING)
                event = write.save()
                weekdays = write.validated_data.get("repeat_weekdays") or rule.weekdays
                recurrence.split_following(
                    event, family=family, weekdays=weekdays, before=inputs_before,
                    start_before=start_before, sent=frozenset(write.validated_data),
                )
                self._preset_chosen(write, event)
        except recurrence.ScopeError as exc:
            raise ValidationError({exc.field: exc.message}) from exc
        except Event.DoesNotExist as exc:
            raise Http404 from exc
        self._log_switch(write, event, alarm_before)
        return event, write

    @staticmethod
    def _preset_chosen(write, event):
        # 빠르게 고르기 세 칸(τ)을 골랐으면 직접 정한 시각과 제안을 지운다(H2-3). 확인으로 치지는 않는다 —
        # 지금 앱은 확인을 보내지 않으므로, 확인은 새 시트의 `POST …/alarm/confirm` 으로만 한다(리뷰 H3-4).
        # "이후 일정 모두" 로 골랐을 때도 이 회차에 같은 규칙을 쓴다. 덮어쓴 이후 회차는
        # `split_following` 이 직접 정한 시각·확인을 모두 지운다(리뷰 A2-7). (Partly AI-generated (Claude))
        if "tau_override" in write.validated_data and recurrence.in_window(event):
            alarm_control.preset_chosen(event)

    @staticmethod
    def _log_switch(write, event, alarm_before):
        # Partly AI-generated (Claude)
        # 알람 스위치를 바꿨으면 알람 기록에 남긴다(db-schema.md A3, source=server).
        # 실패해도 수정은 그대로 성공한다(`record_switch` 가 오류를 삼킨다).
        if "alarm_enabled" in write.validated_data:
            event.refresh_from_db()
            alarm_logs.record_switch(event, alarm_before, event.alarm_enabled)

    def destroy(self, request, *args, **kwargs):
        """`?scope=following` 이면 이 회차부터 반복을 끝낸다(iter4 A2). 반복이 아니면 그냥 지운다."""
        scope = _scope(request.query_params.get("scope"))
        instance = self.get_object()
        try:
            if scope == recurrence.FOLLOWING:
                recurrence.delete_following(instance)
            else:
                recurrence.delete_occurrence(instance)
        except recurrence.ScopeError as exc:
            # 잠그는 동안 다른 수정과 계속 겹쳤다. PATCH 와 같은 400 이다(리뷰 A2-9).
            raise ValidationError({exc.field: exc.message}) from exc
        except Event.DoesNotExist as exc:
            raise Http404 from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class EventRecomputeView(_UserScopedMixin, APIView):
    """POST /api/events/{id}/recompute — 알람 계획만 다시 계산한다.

    **카카오 경로 API 를 부른다.** `compute_and_store` 가 `best_route`(최대 2회)
    또는 `resolve_route`(1회)를 호출하므로 이 엔드포인트는 곧 하루 쿼터다.

    사람이 "다시 계산" 을 누를 때만 불리던 동안에는 throttle 이 없어도 드러나지
    않았다. 앱이 임박한 일정의 경로를 주기적으로 갱신하기 시작하면 자동 호출이
    되므로, 버그 하나가 쿼터를 태울 수 있는 구멍이 된다. 장소 검색·경로 후보와
    같은 `route` scope 를 쓴다.
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "route"

    def post(self, request, pk: int):
        event = self.get_queryset().filter(pk=pk).first()
        if event is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if recurrence.in_window(event):
            planning_services.compute_and_store(event, trigger=PlanRevision.Trigger.RECOMPUTE)
        event.refresh_from_db()
        return Response(EventSerializer(event, context={"request": request}).data)


class EventSkipView(_UserScopedMixin, APIView):
    """POST /api/events/{id}/skip — "안 감" 표시. DELETE — 표시 되돌리기.

    표시한 일정은 리포트·학습에서 빠지고 알람이 울리지 않는다(`Event.skipped_at`).
    계획과 관측은 지우지 않는다. 되돌리면 그대로 다시 쓰인다. 두 번 불러도 같다(처음
    표시한 시각을 유지한다). 응답은 일정 객체다 — 같은 날 다음 일정이 첫 알람이 될 수
    있어서 앱은 목록을 다시 받아 알람을 다시 건다. 계약은 docs/iter3/skip-event-api.md.
    (Partly AI-generated (Claude))
    """

    def post(self, request, pk: int):
        return self._mark(request, pk, timezone.now())

    def delete(self, request, pk: int):
        return self._mark(request, pk, None)

    def _mark(self, request, pk: int, skipped_at):
        qs = self.get_queryset().filter(pk=pk)
        if not qs.exists():
            return Response(status=status.HTTP_404_NOT_FOUND)
        # 조건부 update 라 동시에 두 번 와도 먼저 표시한 시각이 남는다.
        if skipped_at is None:
            qs.filter(skipped_at__isnull=False).update(skipped_at=None, updated_at=timezone.now())
        else:
            qs.filter(skipped_at__isnull=True).update(skipped_at=skipped_at, updated_at=skipped_at)
        event = qs.get()
        return Response(EventSerializer(event, context={"request": request}).data)


# 바꾸기를 받는 시간 범위. 일정 시작 6시간 전부터 6시간 뒤까지가 그 일정의 이동이다.
# 엉뚱한 일정 id 로 온 바꾸기가 멀쩡한 이동을 학습에서 빼지 않게 한다.
REROUTE_WINDOW = timedelta(hours=6)


class EventRerouteView(_UserScopedMixin, APIView):
    """POST /api/events/{id}/reroute — 이동 중 [이 경로로 바꾸기]. (Partly AI-generated (Claude))

    body: `{"route_key": "transit:2호선", "reason": "late_now"}`. `reason` 은 앱이 바꾸자는
    알림(`/api/routes/live` 의 `switch_suggestion.reason`)을 보고 눌렀을 때 그 값, 아니면 생략.

    **이번 이동만 바꾼다.** `Event.route_key` 와 알람 계획은 그대로다. 이후 `routes/live` 는 바꾼
    경로를 기준으로 비교한다. 이동 중에 바꾼 이동은 이동 학습에서 빠지고, 출발 전에 바꾼 이동은
    새 경로 기준으로 학습한다(`TripReroute`). 계약은 docs/iter3/reroute-api.md.
    """

    def post(self, request, pk: int):
        event = self.get_queryset().select_related("alarm_plan").filter(pk=pk).first()
        if event is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        route_key = request.data.get("route_key")
        reason = request.data.get("reason") or ""
        route_key = route_key.strip() if isinstance(route_key, str) else ""
        if not _is_route_key(route_key):
            return _error(
                "invalid_route_key",
                "route_key 는 walk·bicycle·car 이거나 transit: 로 시작해야 한다(120자 이하).",
                status.HTTP_400_BAD_REQUEST,
            )
        if reason not in ("", live_switch.REASON_LATE_NOW):
            return _error(
                "invalid_reason",
                f"reason 은 비우거나 {live_switch.REASON_LATE_NOW} 이어야 해요.",
                status.HTTP_400_BAD_REQUEST,
            )
        now = timezone.now()
        if not (event.start_at - REROUTE_WINDOW <= now <= event.start_at + REROUTE_WINDOW):
            return _error(
                "outside_trip",
                "일정 시작 6시간 전부터 6시간 뒤까지만 경로를 바꿀 수 있어요.",
                status.HTTP_409_CONFLICT,
            )
        current = current_route_key(event)
        if route_key == current:
            return _error(
                "same_route", "지금 경로와 같아요.", status.HTTP_409_CONFLICT,
            )

        # 직전 `routes/live` 가 이 경로의 원값을 알았으면 남긴다. 출발 전에 바꾼 이동은 그 값으로
        # 학습한다(R3-11, `prediction.learning`).
        raw = live_switch.remembered(event.pk, route_key) or {}
        reroute = TripReroute.objects.create(
            user=request.user,
            event=event,
            from_route_key=current[:120],
            to_route_key=route_key,
            reason=reason,
            route_minutes_raw=raw.get("minutes"),
            walk_minutes_raw=raw.get("walk_minutes"),
            travel_mode=(raw.get("mode") or "")[:20],
        )
        return Response(
            {
                "event_id": event.pk,
                "from_route_key": reroute.from_route_key,
                "to_route_key": reroute.to_route_key,
                "reason": reroute.reason,
                "rerouted_at": timezone.localtime(reroute.rerouted_at).isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )


def _is_route_key(key: str) -> bool:
    if not key or len(key) > 120:
        return False
    return key in ("walk", "bicycle") or key in clients.CAR_KEYS or (
        key.startswith("transit:") and len(key) > len("transit:")
    )


class EventRiskOptionsView(_UserScopedMixin, APIView):
    """GET /api/events/{id}/risk-options. No upstream calls or plan mutations."""

    def get(self, request, pk: int):
        from apps.planning.risk_options import build_risk_options

        event = self.get_queryset().filter(pk=pk).first()
        if event is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(build_risk_options(event))


class EventCalendarImportView(_UserScopedMixin, APIView):
    """POST /api/events/import — 기기 캘린더 일정을 가져온다.

    ## 멱등하다

    `(user, external_id)` 로 upsert 한다. 같은 요청을 다시 보내면 행이 늘지
    않는다. 동기화는 반복 실행되는 것이 정상이므로 이게 없으면 목록이 사본으로
    찬다.

    ## 변경이 없으면 재계산하지 않는다

    이게 쿼터를 지키는 핵심이다. 앱이 열릴 때마다 동기화하면, 재계산을 무조건
    돌 경우 일정 20건짜리 계정이 **한 번 열 때마다 카카오 20콜**을 쓴다. 무료
    쿼터는 하루 1,000건이다. 제목·시각·장소가 그대로면 계획도 그대로다.

    ## 사용자가 앱에서 고친 것을 덮어쓰지 않는다

    `route_key`·`origin_*`·`tau_override` 는 건드리지 않는다. 캘린더에는 그런
    정보가 없으므로 매번 빈 값으로 밀면 사용자가 고른 경로와 출발지가 동기화
    한 번에 사라진다.

    ## 지운 일정이 되살아나는 문제

    앱에서 지운 일정이 캘린더에 남아 있으면 다시 가져올 수 있다. 삭제 이력을
    두지 않는 대신 **가져오기를 자동으로 돌리지 않는다** — 사용자가 목록에서
    고른 것만 보낸다. 그러면 되살리는 것도 사용자의 선택이다.
    """

    # 새 일정마다 카카오 경로를 부른다. 연속 호출로 쿼터를 태우지 못하게 막는다.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "route"

    def post(self, request):
        serializer = CalendarImportSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        rows = serializer.validated_data["events"]

        created: list[Event] = []
        updated: list[Event] = []
        unchanged: list[Event] = []

        with transaction.atomic():
            existing = {
                event.external_id: event
                for event in Event.objects.filter(
                    user=request.user,
                    external_id__in=[r["external_id"] for r in rows],
                ).select_related("place")
            }

            for row in rows:
                event = existing.get(row["external_id"])
                # 앱에서 고른 집 목적지는 캘린더 재가져오기로 덮어쓰지 않는다.
                place = (
                    None if event is not None and event.destination_is_home
                    else self._resolve_place(row.get("place"))
                )
                tag = (
                    EventTag.objects.visible_to(request.user).filter(key=row["tag_key"]).first()
                    if row.get("tag_key")
                    else None
                )

                if event is None:
                    event = Event.objects.create(
                        user=request.user,
                        source=Event.Source.CALENDAR,
                        creation_app_version=request_log.app_version(request),
                        external_id=row["external_id"],
                        title=row["title"],
                        start_at=row["start_at"],
                        place=place,
                        tag=tag,
                    )
                    created.append(event)
                    continue

                # 계획에 영향을 주는 값만 비교한다. 제목은 계획을 바꾸지 않지만
                # 화면에 보이므로 갱신은 한다 — 재계산 여부와는 따로 판단한다.
                #
                # **시각은 분 단위로 비교한다.** 계획은 분 단위로 계산되므로
                # 초 이하의 차이는 알람을 바꾸지 못한다. 초까지 비교하면 시각을
                # 미세하게 다르게 보내는 클라이언트가 동기화마다 전건 재계산을
                # 유발해 카카오 쿼터를 태운다.
                plan_changed = (
                    _minute(event.start_at) != _minute(row["start_at"])
                    or event.place_id != (place.pk if place else None)
                )
                display_changed = event.title != row["title"] or event.tag_id != (
                    tag.pk if tag else None
                )

                if not plan_changed and not display_changed:
                    unchanged.append(event)
                    continue

                event.title = row["title"]
                # 분이 같으면 저장된 시각을 그대로 둔다. 초만 다른 값을 계속
                # 덮어쓰면 위의 분 단위 비교가 무의미해진다(매번 새 초가 저장됨).
                if plan_changed:
                    event.start_at = row["start_at"]
                event.place = place
                event.tag = tag
                # source 를 calendar 로 승격한다. 직접 만든 일정에 같은
                # external_id 가 붙는 경로는 없지만, 있었다면 출처가 바뀐 것이
                # 사실이다.
                event.source = Event.Source.CALENDAR
                event.save()

                if plan_changed:
                    updated.append(event)
                else:
                    # 제목만 바뀌었다. 계획은 그대로이므로 카카오를 부르지 않는다.
                    unchanged.append(event)

            # 계획 계산은 트랜잭션 안에서 한다. 일정은 들어갔는데 계획이 없는
            # 중간 상태를 남기지 않는다.
            for event in created + updated:
                planning_services.compute_and_store(
                    event, trigger=PlanRevision.Trigger.IMPORT
                )

        touched = created + updated + unchanged
        for event in touched:
            event.refresh_from_db()
            event.user = request.user  # 같은 사용자의 프로필 캐시를 응답 전체가 공유한다.

        return Response(
            {
                "created": len(created),
                "updated": len(updated),
                "unchanged": len(unchanged),
                # 계산을 실제로 돌린 건수. 쿼터 소모량이 눈에 보여야 한다.
                "recomputed": len(created) + len(updated),
                "results": EventSerializer(
                    touched, many=True, context={"request": request}
                ).data,
            },
            status=status.HTTP_200_OK,
        )

    def _resolve_place(self, place_data):
        if not place_data:
            return None
        inner = PlaceInputSerializer(data=place_data)
        inner.is_valid(raise_exception=True)
        return inner.resolve()


# 서비스 범위 판정은 `geo.py` 로 옮겼다. 시리얼라이저도 같은 규칙을 써야 하는데
# 시리얼라이저가 뷰를 import 하면 순환이 되기 때문이다. 실제로 그 때문에
# 일정 생성에는 검사가 빠져 국외 출발지가 통과했다.
#
# 기존 import 경로를 쓰는 코드가 있을 수 있어 이름을 여기서도 노출한다.
from .geo import (  # noqa: E402,F401
    KOREA_LAT_RANGE,
    KOREA_LNG_RANGE,
    in_service_area,
)


def _minute(value):
    """초 이하를 버린다. 캘린더 가져오기의 변경 판정에 쓴다.

    알람 계획은 분 단위로 계산된다. 초까지 비교하면 시각을 미세하게 다르게
    보내는 클라이언트 때문에 동기화마다 전건이 "변경" 으로 잡혀 카카오 쿼터를
    태운다. 그 비용은 사용자에게 보이지 않으면서 하루 한도를 말린다.
    """
    return None if value is None else value.replace(second=0, microsecond=0)


def _scope(raw) -> str:
    """수정·삭제 범위(iter4 A2). 없으면 `this`. 모르는 값은 400 이다 — 조용히 `this` 로 받으면
    사용자는 이후 일정을 모두 바꿨다고 믿는다. (Partly AI-generated (Claude))"""
    if raw is None or raw == "":
        return recurrence.THIS
    if not isinstance(raw, str) or raw not in recurrence.SCOPES:
        raise ValidationError({"scope": "scope 는 this 또는 following 이어야 해요."})
    return raw


def _error(code: str, message: str, http_status: int) -> Response:
    return Response(
        {"error": {"code": code, "message": message, "details": {}}},
        status=http_status,
    )


def _resolve_origin(request, profile) -> tuple[dict | None, Response | None]:
    """요청의 출발지를 정한다. `(origin, error_response)` 중 하나만 채워진다.

    `origin_lat`/`origin_lng` 가 오면 그것을 쓰고, 없으면 프로필의 집으로
    돌아간다. 둘 다 없으면 출발지를 모르므로 409 `no_home` 이다 — 집을
    설정하지 않은 사용자도 출발지를 직접 골라 경로를 볼 수 있다는 뜻이다.

    좌표 하나만 오는 요청(`origin_lat` 만)은 조용히 집으로 폴백하지 않고
    400 으로 막는다. 사용자가 출발지를 지정했다고 믿는데 다른 곳에서
    계산되는 상황을 만들지 않는다.
    """
    raw_lat = request.query_params.get("origin_lat")
    raw_lng = request.query_params.get("origin_lng")

    if raw_lat is None and raw_lng is None:
        if profile.home_lat is None or profile.home_lng is None:
            return None, _error(
                "no_home",
                "집 위치를 설정하거나 출발지를 직접 골라야 경로를 계산할 수 있어요.",
                status.HTTP_409_CONFLICT,
            )
        return (
            {
                "label": profile.home_label or "집",
                "lat": profile.home_lat,
                "lng": profile.home_lng,
            },
            None,
        )

    if raw_lat is None or raw_lng is None:
        return None, _error(
            "invalid_origin",
            "origin_lat 과 origin_lng 는 함께 보내야 해요.",
            status.HTTP_400_BAD_REQUEST,
        )

    try:
        lat = float(raw_lat)
        lng = float(raw_lng)
    except (TypeError, ValueError):
        return None, _error(
            "invalid_origin", "출발지 좌표를 읽을 수 없어요.", status.HTTP_400_BAD_REQUEST
        )

    if not in_service_area(lat, lng):
        return None, _error(
            "invalid_origin",
            "국내 좌표만 경로를 계산할 수 있어요.",
            status.HTTP_400_BAD_REQUEST,
        )

    label = (request.query_params.get("origin_label") or "").strip()[:80]
    return {"label": label or "출발지", "lat": lat, "lng": lng}, None


class PlaceSearchView(APIView):
    """GET /api/places/search — 카카오 주소·장소 검색 프록시.

    번지까지 확인된 주소가 있으면 우선 반환하고, 없으면 장소 키워드로 검색한다.
    주소 결과는 정확도순이며 카카오 장소 ID가 없다. 앱 응답 형식은 동일하다.

    클라이언트가 카카오를 직접 부르지 않는다. API 키를 앱에 넣으면 APK 를
    뜯어 꺼낼 수 있다. back-spec.md 5.3 의 프록시 규정이다.

    파라미터
      `q`         검색어 (필수)
      `lat`,`lng` 기준 좌표. **주면 결과에 거리가 붙는다.** 카카오는 기준
                  좌표를 함께 받았을 때만 `distance` 를 채운다
      `page`      1부터. 한 페이지 15건, 검색별 `is_end`까지
      `sort`      `accuracy`(기본) / `distance`. 거리순은 좌표가 있어야 한다
      `rect`      지도 영역 재검색. `minLng,minLat,maxLng,maxLat`
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "route"

    def get(self, request):
        query = (request.query_params.get("q") or "").strip()
        if not query:
            return Response(
                {
                    "results": [],
                    "page": 1,
                    "total_count": 0,
                    "reachable_count": 0,
                    "is_end": True,
                    "sort": clients.SORT_ACCURACY,
                    "degraded": False,
                }
            )

        lat, lng = _optional_coordinate(request, "lat", "lng")
        page = _positive_int(request.query_params.get("page"), default=1)
        sort = request.query_params.get("sort") or clients.SORT_ACCURACY
        rect = (request.query_params.get("rect") or "").strip() or None

        payload, degraded = clients.search_places(
            query,
            page=page,
            lat=lat,
            lng=lng,
            sort=sort,
            rect=rect,
        )
        return Response({**payload, "degraded": degraded})


class PlaceStaticMapView(APIView):
    """GET /api/places/staticmap — 정적 지도 이미지 프록시.

    **앱이 지도 SDK 없이 실제 지도를 그리는 방법이다.** 카카오지도 안드로이드
    SDK 를 쓰면 네이티브 앱 키를 APK 에 넣고 서명 키 해시를 등록해야 하는데,
    이 경로는 서버가 가진 REST 키로 같은 지도를 만들어 준다.

    파라미터
      `lat`,`lng` 지도 중심 (필수)
      `lv`        줌 레벨 1~15. 3이 요청 단위당 1m 이고 한 레벨마다 두 배(2026-10-18 재측정)
      `w`,`h`     이미지 크기. 마커가 없으면 지리적 범위는 이 값과 `lv` 로만 정해진다
      `markers`   `lat,lng` 를 세미콜론으로 이은 목록. 최대 5개. 주면 카카오가 마커가 다
                  보이게 중심·줌을 바꾼다 — 그 그림 위에는 좌표로 선을 겹쳐 그릴 수 없다
      `scale`     1 또는 2(기본). 해상도만 바뀌고 범위는 그대로다

    **이미지를 캐시한다.** 지도를 움직일 때마다 새로 부르면 하루 한도를
    금방 태운다. 같은 중심·줌·크기·마커 조합은 한 번만 카카오에 묻는다.
    """

    throttle_classes = [ScopedRateThrottle]
    # 지도 pan/pinch가 경로 후보·알람 재계산의 한도를 먹지 않게 통을 분리한다.
    throttle_scope = "static_map"

    # 지도 타일은 자주 바뀌지 않는다. 한 시간이면 같은 화면을 여러 번 그려도
    # 카카오 호출은 한 번이다.
    CACHE_SECONDS = 60 * 60

    def get(self, request):
        lat, lng = _optional_coordinate(request, "lat", "lng")
        if lat is None or lng is None:
            return _error_response(
                "invalid_coordinate", "lat 과 lng 가 필요해요."
            )

        # **범위를 벗어난 값은 조용히 줄이지 않고 거절한다.**
        #
        # `clients.static_map` 은 범위로 잘라서 카카오에 보낸다. 그러면 lv=20 을
        # 요청한 앱은 lv=15 그림을 받아 놓고 자기는 20 기준으로 좌표를 계산한다 —
        # 경로선이 32배 어긋난 자리에 그려지고, 그림은 정상이라 원인을 찾기 어렵다.
        # 400 으로 돌려주면 앱이 잘못 물었다는 것을 바로 안다.
        #
        # 값이 아예 없거나 숫자가 아니면 기본값을 쓴다. "정하지 않았다" 와
        # "불가능한 값을 요구했다" 는 다르다.
        level = _bounded_int(
            request.query_params.get("lv"), 5,
            clients.STATIC_MAP_MIN_LEVEL, clients.STATIC_MAP_MAX_LEVEL,
        )
        width = _bounded_int(request.query_params.get("w"), 360, 1, clients.STATIC_MAP_MAX_W)
        height = _bounded_int(request.query_params.get("h"), 500, 1, clients.STATIC_MAP_MAX_H)
        if level is None or width is None or height is None:
            return _error_response(
                "invalid_viewport",
                f"lv 는 {clients.STATIC_MAP_MIN_LEVEL}~{clients.STATIC_MAP_MAX_LEVEL}, "
                f"w 는 1~{clients.STATIC_MAP_MAX_W}, h 는 1~{clients.STATIC_MAP_MAX_H} 여야 해요.",
            )

        # 카카오는 1만 원본 크기이고 나머지는 모두 2배로 정규화한다. cache key도
        # 먼저 같은 값으로 맞춰 scale=2/3/99가 같은 그림을 따로 저장하지 않게 한다.
        requested_scale = _positive_int(request.query_params.get("scale"), default=2)
        scale = 1 if requested_scale == 1 else 2
        markers = _parse_markers(request.query_params.get("markers"))

        cache_key = "staticmap:" + hashlib.sha1(
            f"{lat:.6f},{lng:.6f},{level},{width},{height},{scale},"
            f"{';'.join(f'{a:.6f},{b:.6f}' for a, b in markers)}".encode()
        ).hexdigest()

        cached = cache.get(cache_key)
        if cached is not None:
            body, content_type = cached
            return _image_response(body, content_type, hit=True)

        budget_available, retry_after = _reserve_static_map_upstream_call()
        if not budget_available:
            response = _error_response(
                "map_daily_budget_exhausted",
                "오늘 쓸 수 있는 새 지도를 모두 불러왔어요. "
                "지도 없이 장소 목록에서 계속 선택할 수 있고, "
                "한국 시간 자정이 지나면 다시 시도할 수 있어요.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
            response["Retry-After"] = str(retry_after)
            return response

        body, content_type, degraded = clients.static_map(
            lat=lat, lng=lng, level=level,
            width=width, height=height,
            markers=markers, scale=scale,
        )
        if degraded or not body:
            # 지도를 못 그렸다고 화면을 막지 않는다. 앱은 목록으로 계속 쓴다.
            return _error_response(
                "map_unavailable",
                "지도를 불러오지 못했어요. 목록에서 계속 고를 수 있어요.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        cache.set(cache_key, (body, content_type), self.CACHE_SECONDS)
        return _image_response(body, content_type, hit=False)


def _static_map_budget_window(now: datetime | None = None) -> tuple[str, int]:
    """현재 KST 날짜의 카운터 키와 다음 자정까지 남은 초를 돌려준다."""

    now_kst = (now or timezone.now()).astimezone(_KST)
    next_midnight = datetime.combine(
        now_kst.date() + timedelta(days=1),
        time.min,
        tzinfo=_KST,
    )
    retry_after = max(1, math.ceil((next_midnight - now_kst).total_seconds()))
    key = f"{_STATIC_MAP_BUDGET_KEY_PREFIX}:{now_kst.date().isoformat()}"
    return key, retry_after


def _reserve_static_map_upstream_call() -> tuple[bool, int]:
    """카카오 정적 지도 호출 한 건을 앱 전체 일일 예산에서 예약한다.

    ``add``로 그날 첫 건을 만들고 이후에는 ``incr``를 쓴다. Redis/LocMem처럼
    원자적 incr를 제공하는 백엔드에서는 동시 요청도 한도 이내로 정확히
    제한된다. 배포의 공유 파일 캐시에서도 가능한 한 좁은 read-modify-write
    경로를 쓰며, 1,000건보다 100건 낮은 기본값이 작은 경쟁 여유를 흡수한다.

    한도에 닿은 뒤에는 더 올리지 않는다. 두 워커가 경계에서 동시에 경쟁해
    한도를 넘긴 값은 되돌리지 않고 그대로 포화시킨다. FileBasedCache의
    ``decr``도 비원자적 read-modify-write라 되돌리기가 오히려 허용된 호출을
    지울 수 있기 때문이다. 캐시가 고장 나도 쿼터 보호를 위해 새 upstream
    호출을 막는 fail-closed 동작을 한다.
    """

    key, retry_after = _static_map_budget_window()
    limit = settings.STATIC_MAP_DAILY_UPSTREAM_LIMIT
    if limit <= 0:
        return False, retry_after

    try:
        budget_cache = caches[_STATIC_MAP_BUDGET_CACHE_ALIAS]
        current = budget_cache.get(key)
        if current is not None and current >= limit:
            return False, retry_after

        # add 실패 뒤 key가 만료/퇴출되는 아주 짧은 경합을 한 번 재시도한다.
        used = None
        added = False
        for _ in range(2):
            if budget_cache.add(key, 1, timeout=retry_after):
                used = 1
                added = True
                break
            try:
                used = budget_cache.incr(key)
                break
            except ValueError:
                continue

        if used is None:
            logger.error("static map budget counter disappeared during reservation")
            return False, retry_after

        # FileBasedCache.incr()는 원래 TTL 대신 backend 기본 TTL로 다시 쓴다.
        # 설정의 25시간 TTL이 안전망이고, touch는 실제 KST 자정에 맞춰 정리한다.
        if not added and not budget_cache.touch(key, timeout=retry_after):
            logger.warning("could not refresh static map budget counter expiry")

        # 경계에서 경쟁한 claim은 초과 값을 그대로 남겨 이후 요청을 막는다.
        return used <= limit, retry_after
    except Exception:
        logger.exception("static map budget cache is unavailable")
        return False, retry_after


def _image_response(body: bytes, content_type: str, hit: bool) -> HttpResponse:
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = f"private, max-age={PlaceStaticMapView.CACHE_SECONDS}"
    # 캐시가 듣고 있는지 확인할 창구. 쿼터를 태우는 원인을 찾을 때 필요하다.
    response["X-Jit-Map-Cache"] = "hit" if hit else "miss"
    return response


def _error_response(code: str, message: str, http_status: int = status.HTTP_400_BAD_REQUEST):
    return Response(
        {"error": {"code": code, "message": message, "details": {}}},
        status=http_status,
    )


def _optional_coordinate(request, lat_key: str, lng_key: str):
    """좌표 두 개를 읽는다. 하나라도 없거나 범위를 벗어나면 (None, None).

    한쪽만 살려 두지 않는다 — 위도만 있는 좌표로는 아무것도 할 수 없고,
    그대로 카카오에 보내면 엉뚱한 결과가 온다.
    """
    try:
        lat = float(request.query_params[lat_key])
        lng = float(request.query_params[lng_key])
    except (KeyError, TypeError, ValueError):
        return None, None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None, None
    return lat, lng


def _positive_int(raw, default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _bounded_int(raw, default: int, low: int, high: int) -> int | None:
    """범위 안의 정수. 값이 없거나 숫자가 아니면 [default], 범위를 벗어나면 ``None``.

    셋을 구분하는 것이 요점이다. 없으면 서버가 정하고, 숫자가 아니면 오타로 보고
    기본값으로 가고, **범위를 벗어나면 거절한다.** 잘라서 쓰면 요청한 값과 다른
    그림이 200 으로 돌아가고 클라이언트는 그것을 모른다.
    """
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else None


def _parse_markers(raw: str | None) -> list[tuple[float, float]]:
    """`lat,lng;lat,lng` 를 좌표 목록으로. 잘못된 항목은 버린다."""
    if not raw:
        return []
    out: list[tuple[float, float]] = []
    for chunk in raw.split(";"):
        parts = chunk.split(",")
        if len(parts) != 2:
            continue
        try:
            lat, lng = float(parts[0]), float(parts[1])
        except ValueError:
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            out.append((lat, lng))
    return out[: clients.STATIC_MAP_MAX_MARKERS]


class PlaceReverseView(APIView):
    """GET /api/places/reverse?lat=&lng= — 좌표 → 주소 프록시.

    경로 선택 화면이 출발지 기본값으로 "현재 위치" 를 넣을 때 쓴다. GPS 는
    좌표만 주므로 사람이 읽는 주소로 바꿔야 한다. [PlaceSearchView] 와 같은
    이유로 서버가 대신 부른다 — 앱에 카카오 키를 넣지 않는다.

    응답은 `{"result": {...}|null, "degraded": bool}`. `result` 가 null 인
    경우는 두 가지다: 카카오 호출 실패(`degraded=true`) 또는 주소가 없는
    좌표(바다·국외, `degraded=false`). 화면이 둘을 구분해야 하므로 분리한다.
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "route"

    def get(self, request):
        try:
            lat = float(request.query_params["lat"])
            lng = float(request.query_params["lng"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {
                    "error": {
                        "code": "invalid_coordinate",
                        "message": "lat 과 lng 가 필요해요.",
                        "details": {},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return Response(
                {
                    "error": {
                        "code": "invalid_coordinate",
                        "message": "좌표 범위를 벗어났어요.",
                        "details": {},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        result, degraded = clients.coord_to_address(lat, lng)
        return Response({"result": result, "degraded": degraded})


class RouteHistoryView(APIView):
    """GET /api/routes/history?sort=recent|frequent&limit=5 — 다녀온 경로 목록(iter4).

    "최근 이동 경로"(`recent`, 기본) · "가장 자주 이용한 경로"(`frequent`) 버튼에 쓴다. 외부 API 를
    부르지 않는다(DB 만 읽는다). 규칙은 `route_history`, 계약은 `docs/iter4/server-route-history.md`.
    (Partly AI-generated (Claude))
    """

    def get(self, request):
        sort = request.query_params.get("sort") or route_history.RECENT
        if sort not in route_history.SORTS:
            raise ValidationError({"sort": "sort 는 recent 또는 frequent 여야 해요."})
        raw_limit = request.query_params.get("limit")
        limit = route_history.DEFAULT_LIMIT
        if raw_limit not in (None, ""):
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                limit = 0
            if not 1 <= limit <= route_history.MAX_LIMIT:
                raise ValidationError(
                    {"limit": f"limit 는 1~{route_history.MAX_LIMIT} 사이 숫자여야 해요."}
                )
        results = route_history.history(request.user, sort=sort, limit=limit)
        return Response({"sort": sort, "days": route_history.HISTORY_DAYS, "results": results})


# `routes/candidates` 의 `arrive_by` 로 받는 범위(지금 ± 1년, BE-11).
ARRIVE_BY_WINDOW = timedelta(days=366)


class RouteCandidateView(APIView):
    """GET /api/routes/candidates?dest_lat=&dest_lng=[&dest_label=&origin_lat=&origin_lng=&origin_label=]

    출발지는 **기본이 프로필의 집 위치**이고, 사용자가 다른 곳에서 출발할 때만
    `origin_*` 으로 덮어쓴다. 집에서만 출발한다는 가정이 틀렸기 때문이다 —
    학교에서 바로 다음 수업으로 가거나 외출 중에 일정을 넣는 경우가 있다.

    **임의 좌표를 받는 위험을 어떻게 막는가.** 원래 이 엔드포인트는 출발지를
    아예 받지 않았다(back-spec.md 5.3.1). 아무 두 지점의 카카오 경로를 뽑아
    주는 무료 프록시가 되는 것을 막으려던 것이다. 출발지를 열면서 그 자리를
    세 가지로 대체한다:

    1. 인증 필수 — 익명 호출이 불가능하다.
    2. `route` 스로틀 — 한 번에 외부 API 를 최대 5번 부르므로 호출량을 묶는다.
    3. **국내 좌표만 허용** — 카카오 경로 API 자체가 국내만 다루므로 정상
       사용을 제한하지 않으면서, 전 세계 경로 프록시로 쓰이는 길을 막는다.

    카카오는 대중교통 후보를 항상 15개 주는데 대부분 같은 버스의 다른 환승
    조합이다. `clients.route_candidates()` 가 대중교통 대표를 최대 7개로 추린다.
    응답은 수단별 목록과 구버전 앱용 `results`를 함께 제공한다.

    **호출 비용** — 한 번에 외부 API 를 최대 5번 부른다(자동차는 추천 · 최단 거리
    두 기준, BE-8). 사용자가 일정 추가 화면에서 명시적으로 요청할 때만 부르고, 알람
    재계산에서는 선택된 경로 하나만 조회한다.

    고른 출발지는 화면에서 끝나지 않고 `Event.origin_*` 에 저장된다. 저장하지
    않으면 알람 재계산이 집 좌표로 `route_key` 를 다시 풀어 **다른 경로의
    소요시간으로 알람을 잡는다**(planning/services.py 3번 주석).

    **기본 선택** — `fastest_key` 는 전체 최단이다. `preferred_key`·`preferred_mode`
    는 사용자의 기록에서 정한 기본 선택이고, 근거는 `preferred_basis`
    (`same_destination` 같은 출발지 → 같은 목적지로 90일 안에 다녀온 이동에서 실제로 탄 경로 ·
    `recent_mode` 최근에 자주 고른 수단)다. `preferred_match` 는 같은 목적지일 때 그 경로가
    후보에 그대로 있었는지(`same_route`) 같은 수단의 가장 빠른 후보로 대신했는지
    (`same_mode_fallback`)다. 기록이 없거나 그 수단의 후보가 없으면 모두 null 이다(`route_preference`).
    (Partly AI-generated (Claude))

    **요금(P16)** — `recommended_key` 는 기록이 없을 때의 기본 선택이다. 보통 `fastest_key` 와 같고,
    가장 빠른 것이 대중교통인데 그보다 5분 안으로 느리고 500원 이상 싼 대중교통이 있으면 그 경로다
    (`clients.recommended_candidate`). 그 후보는 대중교통 목록 맨 앞에 오고 `fare_saving` 을 단다.
    앱은 `preferred_key` → `recommended_key` → `fastest_key` 순으로 고르면 된다
    (docs/iter5/route-fare-and-car.md).

    **시각(BE-11)** — `arrive_by`(ISO 8601, 선택)를 주면 후보마다 `depart_at` · `arrive_at`, 구간마다
    `start_at` · `end_at` 을 붙인다. 그 시각에 다니는 경로만 고르지는 않는다(카카오가 시각을 받지
    않는다, `routing.timing`).
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "route"

    def get(self, request):
        profile = request.user.profile

        origin, error = _resolve_origin(request, profile)
        if error is not None:
            return error

        try:
            dest_lat = float(request.query_params["dest_lat"])
            dest_lng = float(request.query_params["dest_lng"])
        except (KeyError, TypeError, ValueError):
            return Response(
                {
                    "error": {
                        "code": "invalid_destination",
                        "message": "dest_lat 과 dest_lng 가 필요해요.",
                        "details": {},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not (-90 <= dest_lat <= 90 and -180 <= dest_lng <= 180):
            return Response(
                {
                    "error": {
                        "code": "invalid_destination",
                        "message": "좌표 범위를 벗어났어요.",
                        "details": {},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Partly AI-generated (Claude) — BE-11. 도착 목표 시각(선택). 주면 후보마다 출발 · 도착 · 구간
        # 시각을 붙인다(`routing.timing`). 시간대가 없으면 서버 시간(KST)으로 읽는다.
        arrive_by = None
        raw_arrive_by = request.query_params.get("arrive_by")
        if raw_arrive_by:
            # 쿼리스트링의 "+09:00" 은 인코딩하지 않으면 공백으로 온다. 끝의 시간대 자리만 되돌린다.
            try:
                arrive_by = parse_datetime(
                    re.sub(r" (\d{2}:?\d{2})$", r"+\1", raw_arrive_by.strip())
                )
                if arrive_by is not None and timezone.is_naive(arrive_by):
                    arrive_by = timezone.make_aware(arrive_by)
            except (ValueError, OverflowError):
                # 모양은 맞지만 없는 날짜·시각(2월 30일, 25시, +25:00)
                arrive_by = None
            # 일정은 1년 안팎이다. 먼 시각은 계산 중 넘침(OverflowError)도 막는다.
            now = timezone.now()
            if arrive_by is None or not (
                now - ARRIVE_BY_WINDOW <= arrive_by <= now + ARRIVE_BY_WINDOW
            ):
                return _error(
                    "invalid_arrive_by", "arrive_by 는 1년 안의 ISO 8601 시각이어야 해요.",
                    status.HTTP_400_BAD_REQUEST,
                )
            arrive_by = arrive_by.replace(microsecond=0)

        validate_route_distance(origin["lat"], origin["lng"], dest_lat, dest_lng)
        candidates, degraded = clients.route_candidates(
            start_lat=origin["lat"],
            start_lng=origin["lng"],
            end_lat=dest_lat,
            end_lng=dest_lng,
        )
        destination_label = (request.query_params.get("dest_label") or "").strip()[:80] or "도착지"
        groups = {mode: [] for mode in clients.CANDIDATE_LIMITS}
        results = []
        for candidate in candidates:
            mode = candidate["kind"]
            if mode not in groups or len(groups[mode]) >= clients.CANDIDATE_LIMITS[mode]:
                continue
            item = {
                **candidate,
                "guide": clients.candidate_guide(candidate, origin["label"], destination_label),
            }
            if arrive_by is not None:
                item = timing.with_times(item, arrive_by)
            groups[mode].append(item)
            results.append(item)
        # 기존 results와 같은 분·환승 순위와 안정적인 동률 순서를 쓴다.
        fastest = min(results, key=lambda item: (item["minutes"], item["transfers"]), default=None)
        recommended = clients.recommended_candidate(results)
        return Response(
            {
                "origin": origin,
                "results": results,
                "degraded": degraded,
                **groups,
                "fastest_key": fastest["key"] if fastest else None,
                "recommended_key": recommended["key"] if recommended else None,
                **route_preference.preferred_route(
                    request.user, dest_lat, dest_lng, results,
                    origin_lat=origin["lat"], origin_lng=origin["lng"],
                ),
            }
        )


# `routes/live` 본문의 선택 항목 `context`. 이 값이면 출발 전 확인이다(R3-11).
CONTEXT_PRE_DEPARTURE = "pre_departure"


class RouteLiveThrottle(ScopedRateThrottle):
    """`routes/live` 스로틀. 출발 전 확인(`context: pre_departure`)은 따로 센다.

    출발 전 확인은 일정 하나에 많아야 두 번이다. 이동 중 1분 갱신과 같은 통을 쓰면 두 쪽이 서로의
    한도를 먹는다. (Partly AI-generated (Claude))
    """

    def allow_request(self, request, view):
        data = getattr(request, "data", None)
        context = data.get("context") if hasattr(data, "get") else None
        if context == CONTEXT_PRE_DEPARTURE:
            self.scope = "route_live_pre_departure"
            self.rate = self.get_rate()
            self.num_requests, self.duration = self.parse_rate(self.rate)
            return SimpleRateThrottle.allow_request(self, request, view)
        return super().allow_request(request, view)


class RouteLiveView(_UserScopedMixin, APIView):
    """POST /api/routes/live — **지금 있는 곳**부터 목적지까지 가장 빠른 길.

    body: `{"event_id": 1, "lat": 37.49, "lng": 126.98}`

    ## 왜 필요한가

    `AlarmPlan.route_path` 와 `alt_route_*` 는 **출발지**부터 계산한 경로다. 이미
    집을 나선 사람에게 집에서부터의 선은 의미가 없다 — 지금 있는 곳에서 목적지로
    이어지는 선이 필요하다. 이동 중에는 앱이 이 엔드포인트를 1분마다 부르고,
    응답의 `route.path` 를 지도에 그린다.

    ## 저장하지 않는다

    `AlarmPlan` 에 쓰지 않는다. 세 가지 이유다.

    1. **수명이 1분이다.** 다음 위치가 오면 낡는다. 낡은 값을 DB 에 남기면 화면을
       다시 열었을 때 "여기서부터" 가 몇 시간 전 좌표 기준이 된다.
    2. `AlarmPlan.computed_at` 이 `auto_now` 다. 1분마다 쓰면 "N분 전 계산" 이
       항상 "방금" 이 되어, 알람 숫자가 낡았는지 알려 주는 장치가 거짓말을 한다.
    3. 이동 경로가 디스크에 쌓인다. `TripLiveState` 가 좌표를 저장하지 않기로 한
       것과 같은 이유다.

    ## 호출 1회를 유지한다

    계획이 실제로 쓴 경로(`AlarmPlan.route_key`)를 **출발지만 현재 위치로 바꿔**
    `resolve_route` 에 넘긴다. 그러면 대중교통 후보 목록을 한 번 받고 그 안에서
    최단 후보를 함께 얻는다([clients._with_alternative]). `alternative` 가 있으면
    그것을, 없으면 다시 푼 선택 경로 자체를 `route` 로 내린다. 별도로
    `best_route` 를 부르면 1분마다 2~3회가 되어 하루 쿼터가 마른다.

    그래서 대중교통은 같은 응답 안의 후보 중 가장 빠른 경로가 내려오고, 도보·
    자전거·자동차는 해당 수단의 다시 계산한 경로가 내려온다. 수단이 달라지는
    전역 최단을 구하는 계약은 아니다 — 그것은 서로 다른 API 를 더 불러야 한다.

    ## 같은 경로여도 현재 위치 기준 선을 준다

    지금 타고 있는 것이 최단이면 `resolve_route` 의 `alternative` 는 null 이다.
    그렇다고 응답을 비우면 앱은 출발지부터 저장된 낡은 선을 계속 그린다. 따라서
    이때도 다시 계산한 선택 경로의 `path` 를 `route` 로 내려 준다. `is_alternative`
    와 `faster_minutes` 는 각각 false, 0 이다.

    ## 늦으면 바꾸자고 한다 (P2, 10-31)

    응답의 `arrival` 은 기준 경로로 지금 가면 언제 닿는지(학습 보정 적용), `switch_suggestion`
    은 **그 경로로는 일정 시작에 늦고** 같은 응답의 대안이 더 일찍 닿을 때만 채워진다
    (`planning.live_switch`). 안 늦으면 null 이다. 바꾸는 것은 사용자가
    `POST /api/events/{id}/reroute` 로 한다. 계약은 docs/iter3/reroute-api.md.

    ## 왜 GET 이 아닌가

    좌표가 쿼리스트링에 들어가면 배포 서버의 접근 로그에 사용자의 이동 기록이
    그대로 남는다. 읽기 요청이지만 본문으로 받는다.
    """

    throttle_classes = [RouteLiveThrottle]
    throttle_scope = "route_live"

    def post(self, request):
        context = request.data.get("context")
        if context == CONTEXT_PRE_DEPARTURE:
            # 출발 전 확인(알람을 끌 때·계획 출발 10분 전, R3-11). 응답은 같다. 로그만 남긴다.
            logger.info("routes/live context=%s event=%s", context, request.data.get("event_id"))
        event_id = request.data.get("event_id")
        try:
            event_id = int(event_id)
            lat = float(request.data["lat"])
            lng = float(request.data["lng"])
        except (KeyError, TypeError, ValueError):
            return _error(
                "invalid_request",
                "event_id 와 lat, lng 가 필요해요.",
                status.HTTP_400_BAD_REQUEST,
            )

        if not in_service_area(lat, lng):
            return _error(
                "invalid_coordinate",
                "국내 좌표만 경로를 계산할 수 있어요.",
                status.HTTP_400_BAD_REQUEST,
            )

        event = (
            self.get_queryset()
            .select_related("place", "alarm_plan")
            .filter(pk=event_id)
            .first()
        )
        if event is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        destination = event.resolve_destination(event.user.profile)
        if destination is None:
            if event.destination_is_home:
                return _error(
                    "no_home", "도착지로 쓸 집 주소를 먼저 설정해 주세요.",
                    status.HTTP_400_BAD_REQUEST,
                )
            return Response(status=status.HTTP_404_NOT_FOUND)

        plan = getattr(event, "alarm_plan", None)
        # 계획이 실제로 쓴 경로가 기준이다. 사용자가 고르지 않았으면 서버가 고른
        # 것이 여기 남아 있으므로, `Event.route_key` 가 비어도 비교할 대상이 있다.
        # 이동 중에 바꿨으면(`events/{id}/reroute`) 바꾼 경로가 기준이다.
        chosen = current_route_key(event, plan)
        if not chosen:
            return Response({"route": None, "degraded": False, **_NO_SWITCH})

        route, degraded = clients.resolve_route(
            chosen,
            start_lat=lat,
            start_lng=lng,
            end_lat=destination[0],
            end_lng=destination[1],
        )
        if degraded or not route:
            return Response({"route": None, "degraded": True, **_NO_SWITCH})

        alt = route.get("alternative")
        if alt:
            faster_minutes = int(alt.get("faster_minutes") or 0)
            live_route = {
                "route_key": alt["key"],
                "label": alt.get("label") or "",
                "minutes": max(1, int(route["minutes"]) - faster_minutes),
                "path": alt.get("path") or [],
                "is_alternative": True,
                "faster_minutes": faster_minutes,
            }
        else:
            live_route = {
                "route_key": route["key"],
                "label": route.get("detail") or route.get("mode") or "",
                "minutes": int(route["minutes"]),
                "path": route.get("path") or [],
                "is_alternative": False,
                "faster_minutes": 0,
            }

        live_switch.remember_routes(event.pk, route)
        return Response(
            {
                "route": live_route,
                "degraded": False,
                **_switch_fields(event, route),
            }
        )


# 판정을 못 할 때의 모양. 키는 늘 있다.
_NO_SWITCH = {"arrival": None, "switch_suggestion": None}


def _switch_fields(event, route: dict) -> dict:
    """도착 예상과 "늦으니 바꾸자" 제안(`planning.live_switch`). 실패해도 경로는 내려간다."""
    try:
        return live_switch.assess(event, route)
    except Exception as exc:  # 방어선. 경로 선은 이동 중 화면의 본체다.
        logger.warning("이동 중 바꾸기 판정 실패: %s", type(exc).__name__)
        return dict(_NO_SWITCH)
