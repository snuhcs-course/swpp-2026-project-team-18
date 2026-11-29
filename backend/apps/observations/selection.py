# Partly AI-generated (Claude)
"""일정 하나의 대표 출발·도착 관측을 고른다. **GPS 가 먼저다.**

도착은 GPS 판정(`detector=gps`)이 기본이고, 직접 누른 판정(`manual`)은 GPS 가
도착을 못 잡았을 때를 위한 보조다. 같은 일정에 둘 다 있으면 GPS 를 쓴다. 수동을
먼저 누르고 GPS 가 나중에 올라와도, 읽을 때마다 고르므로 자동으로 GPS 로 바뀐다.

## 수동 판정을 거르는 곳

업로드에서 거절하지 않고 **읽을 때** 거른다. 앱 큐는 400 을 받으면 배치를 통째로
버려서, 수동 한 건 때문에 같은 배치의 GPS 관측까지 사라진다.

| 버리는 수동 판정 | 이유 |
| --- | --- |
| 일정 시작 + 1시간 뒤에 누름 | 추적이 끝난 뒤다. 도착한 순간이 아니라 나중에 생각나서 누른 것 |
| 서버가 받은 시각보다 5분 넘게 미래 | 기기 시계가 틀렸다 |

## 완료의 뜻(iter5 P17, `docs/iter5/event-completion.md`)

일정은 대표 도착(GPS 도착, 없으면 믿을 만한 수동 도착)이 있을 때 **완료**다. 시작 시각이
지났다는 것은 도착 증거가 아니다. 도착 없이 기록 창(시작 + 1시간)이 끝나면 **도착 미확인**
이고, 정시도 지각도 아니다([completion]). 직접 누른 도착이 목적지에서 떨어져 있었는지는
앱이 보낸 거리·정확도로 앱과 같은 규칙으로 가른다([arrival_position]).

## 쓰는 곳

- 리포트의 정시/지각 채점(`reports.services`): 이 모듈로 고른다. 수동도 보조로 쓴다.
- 이동 시간 학습(`prediction.learning`): **GPS 만 쓴다.** 누른 시각은 실제 도착보다
  늦기 쉬워서, 넣으면 이동 시간이 길게 학습된다.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from .models import TripObservation

# 일정 시작 뒤 이만큼까지 누른 수동 판정만 믿는다. 앱 추적이 끝나는 시점과 같다.
MANUAL_GRACE_AFTER_START = timedelta(hours=1)

# 기기 시계 오차로 보고 넘겨 주는 미래 폭.
MANUAL_CLOCK_SKEW = timedelta(minutes=5)

# 이동 기록 창. 앱은 시작 + 1시간에 추적을 끝내고 도착 미확인으로 만료한다
# (앱 `AlarmSchedule.TRACKING_GRACE_MILLIS`, `EventCompletion`). 수동 판정을 믿는 끝과 같다.
RECORD_WINDOW_AFTER_START = MANUAL_GRACE_AFTER_START

# 도착 반경과 판정에 쓸 수 있는 fix 의 최대 오차. 앱 `TripGeofence.DEFAULT_ARRIVAL_RADIUS_M`,
# `TripGeofence.MAX_ACCURACY_M` 과 같은 값이어야 한다. 직접 도착 확인 화면이 같은 값으로 경고한다.
ARRIVAL_RADIUS_M = 100.0
MAX_FIX_ACCURACY_M = 50.0

# 일정의 완료 상태. 앱 `EventCompletion.State` 와 같은 뜻이다(안 감은 리포트에 들지 않는다).
COMPLETION_ARRIVED = "arrived"
COMPLETION_UNCONFIRMED = "arrival_unconfirmed"
COMPLETION_OPEN = "open"

# 도착한 자리. 앱 `ManualArrivalReview.Position` 과 같은 규칙이다.
POSITION_NEAR = "near"
POSITION_FAR = "far"
POSITION_UNKNOWN = "unknown"


def usable_manual(obs: TripObservation, event) -> bool:
    """직접 누른 판정을 믿어도 되는가."""
    if obs.observed_at > event.start_at + MANUAL_GRACE_AFTER_START:
        return False
    if obs.created_at is not None and obs.observed_at > obs.created_at + MANUAL_CLOCK_SKEW:
        return False
    return True


def representative(observations: Iterable[TripObservation], kind: str, event):
    """그 종류의 대표 관측. GPS 중 가장 이른 것, 없으면 믿을 만한 수동 중 가장 이른 것.

    가장 이른 것을 쓰는 이유는 기존 규칙과 같다. 출발은 처음 집을 나선 순간이고
    도착은 처음 목적지에 닿은 순간이다.
    """
    same_kind = sorted(
        (o for o in observations if o.kind == kind), key=lambda o: (o.observed_at, o.pk or 0)
    )
    for obs in same_kind:
        if obs.detector == TripObservation.Detector.GPS:
            return obs
    for obs in same_kind:
        if obs.detector == TripObservation.Detector.MANUAL and usable_manual(obs, event):
            return obs
    return None


def window_closed(event, now) -> bool:
    """기록 창(시작 + 1시간)이 끝났는가. 앱의 도착 미확인 만료와 같은 경계다."""
    return now >= event.start_at + RECORD_WINDOW_AFTER_START


def completion(event, arrival, now) -> str:
    """일정 하나의 완료 상태. `arrival` 은 [representative] 가 고른 도착이다.

    도착이 있으면 시작 전이어도 완료다. 도착이 없으면 창이 끝났을 때 도착 미확인이고,
    그 전에는 열려 있다. 밤 작업(`close_open_trips`)이 남긴 표시(`Event.trip_closed_at`)는
    같은 규칙을 저장한 것이라 따로 보지 않는다 — 늦게 올라온 GPS 도착이 표시보다 먼저다.
    """
    if arrival is not None:
        return COMPLETION_ARRIVED
    if window_closed(event, now):
        return COMPLETION_UNCONFIRMED
    return COMPLETION_OPEN


def arrival_position(obs) -> str | None:
    """도착한 자리. GPS 도착은 반경 안에서 판정했으므로 `near` 다. 도착이 없으면 None.

    직접 누른 도착은 앱이 기기에서 계산해 보낸 거리·정확도로 가른다. 좌표는 받지 않는다.

        far      오차가 50m 이하이고 거리 − 오차 > 100m   목적지 밖이 확실하다
        near     오차가 50m 이하이고 거리 + 오차 ≤ 100m   목적지 안이 확실하다
        unknown  그 밖(거리·정확도 없음, 오차 큼, 경계에 걸침)

    앱의 직접 도착 확인 화면이 같은 규칙으로 "목적지와 떨어져 있어요" 를 띄운다. 확인을 받고
    기록했으므로 리포트에서는 도착으로 센다. 학습은 판별기와 상관없이 수동을 쓰지 않는다.
    """
    if obs is None:
        return None
    if obs.detector == TripObservation.Detector.GPS:
        return POSITION_NEAR
    distance, accuracy = obs.distance_m, obs.accuracy_m
    if distance is None or accuracy is None or not 0 <= accuracy <= MAX_FIX_ACCURACY_M:
        return POSITION_UNKNOWN
    if distance - accuracy > ARRIVAL_RADIUS_M:
        return POSITION_FAR
    if distance + accuracy <= ARRIVAL_RADIUS_M:
        return POSITION_NEAR
    return POSITION_UNKNOWN
