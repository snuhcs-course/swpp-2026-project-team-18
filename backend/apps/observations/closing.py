# Partly AI-generated (Claude)
"""열린 채 남은 이동을 "도착 미확인" 으로 닫는다(iter5 P26 · US-32 · AT-48 · N51).

정의는 `docs/iter5/event-completion.md` 에 있다. 밤 작업 `manage.py close_open_trips` 가 부른다.

## 열린 이동

    안 감이 아니다
    + 이동이 시작됐다      GPS 출발 관측, 알람 끄기 기록(앱이 이때 추적을 시작한다), 경로 변경 중 하나
    + 대표 도착이 없다     `selection.representative` — GPS, 없으면 믿을 만한 수동
    + 기록 창이 끝났다     시작 + 1시간. 앱이 추적을 끝내고 도착 미확인으로 만료하는 경계와 같다

이동이 시작되지 않은 지난 일정(알람을 끄지 않았고 출발도 없다)은 열린 이동이 아니다. 그
일정은 리포트에서 그대로 "도착 기록 없음" 이다.

## 닫는다는 것

`Event.trip_closed_at` 에 시각을 남길 뿐이다. **도착 관측을 만들지 않고, 정시로도 지각으로도
세지 않는다.** 리포트·캘리브레이션·버퍼는 도착이 없으면 원래 채점하지 않고(`result=unobserved`),
이동 학습은 출발·도착 쌍이 없으면 표본을 만들지 않는다. GPS 출발은 사실이라 준비 시간 학습에는
그대로 쓴다.

## 멱등

다시 돌려도 이미 닫은 일정은 건드리지 않는다. 대신 표시가 사실과 어긋난 일정은 표시를 뗀다.

- 오프라인 큐가 늦게 올린 GPS 도착(또는 믿을 만한 수동 도착)이 생겼다 → 도착이 먼저다
- 일정을 "안 감" 으로 바꿨다 → 간 이동이 아니다
- 시작 시각을 옮겨 기록 창이 다시 열렸다

QA 계정도 똑같이 닫는다. 집계·학습이 아니라 그 일정의 상태이기 때문이다. 출력은 건수만 낸다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.utils import timezone

from apps.events.models import Event

from . import selection
from .models import AlarmLog, TripObservation, TripReroute

CLOSED = "closed"
REOPENED = "reopened"
CLOSED_WITH_DEPARTURE = "closed_with_departure"
CLOSED_TRACKING_ONLY = "closed_tracking_only"

# 한 번에 읽는 일정 수. 관측을 함께 읽으므로 너무 크게 잡지 않는다.
CHUNK = 500


def _started():
    """이동이 시작됐다는 서버 쪽 근거. 앱은 알람을 끌 때 추적을 시작한다(`AlarmActivity.dismiss`)."""
    departed = TripObservation.objects.filter(event=OuterRef("pk"), kind=TripObservation.Kind.DEPART)
    dismissed = AlarmLog.objects.filter(event=OuterRef("pk"), kind=AlarmLog.Kind.DISMISSED)
    rerouted = TripReroute.objects.filter(event=OuterRef("pk"))
    return Q(Exists(departed)) | Q(Exists(dismissed)) | Q(Exists(rerouted))


def _with_observations(queryset):
    return queryset.prefetch_related(
        Prefetch("trip_observations", queryset=TripObservation.objects.order_by("observed_at", "id"))
    )


def _arrival(event):
    return selection.representative(
        list(event.trip_observations.all()), TripObservation.Kind.ARRIVE, event
    )


def _chunks(queryset) -> Iterable[list[Event]]:
    ids = list(queryset.order_by("start_at", "id").values_list("pk", flat=True))
    for offset in range(0, len(ids), CHUNK):
        yield list(_with_observations(Event.objects.filter(pk__in=ids[offset:offset + CHUNK])))


def close_open_trips(*, now=None, dry_run: bool = False) -> Counter:
    """열린 이동을 닫고 어긋난 표시를 뗀다. 건수를 돌려준다. `dry_run` 이면 저장하지 않는다."""
    now = now or timezone.now()
    cutoff = now - selection.RECORD_WINDOW_AFTER_START
    counts: Counter = Counter({CLOSED: 0, REOPENED: 0})

    # --- 닫기 ---------------------------------------------------------------
    candidates = Event.objects.filter(
        trip_closed_at__isnull=True, skipped_at__isnull=True, start_at__lte=cutoff
    ).filter(_started())
    to_close: list[int] = []
    for chunk in _chunks(candidates):
        for event in chunk:
            if _arrival(event) is not None:
                continue
            to_close.append(event.pk)
            departed = any(
                o.kind == TripObservation.Kind.DEPART for o in event.trip_observations.all()
            )
            counts[CLOSED_WITH_DEPARTURE if departed else CLOSED_TRACKING_ONLY] += 1
    counts[CLOSED] = len(to_close)

    # --- 어긋난 표시 떼기 -----------------------------------------------------
    to_reopen: list[int] = []
    for chunk in _chunks(Event.objects.filter(trip_closed_at__isnull=False)):
        for event in chunk:
            if (
                event.skipped_at is not None
                or not selection.window_closed(event, now)
                or _arrival(event) is not None
            ):
                to_reopen.append(event.pk)
    counts[REOPENED] = len(to_reopen)

    if not dry_run and (to_close or to_reopen):
        with transaction.atomic():
            # 사이에 다른 요청이 닫았거나 뗐을 수 있다. 조건을 다시 걸어 덮어쓰지 않는다.
            Event.objects.filter(pk__in=to_close, trip_closed_at__isnull=True).update(trip_closed_at=now)
            Event.objects.filter(pk__in=to_reopen, trip_closed_at__isnull=False).update(trip_closed_at=None)
    return counts
