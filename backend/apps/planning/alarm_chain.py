# Partly AI-generated (Claude)
"""일정 하나를 알람 계획으로 바꾸는 순서 (Chain of Responsibility, P40).

`services.compute_and_store` 가 [COMPUTE_CHAIN] 을 앞에서부터 돌린다. 단계 하나가 클래스
하나이고, 모두 `handle(ctx)` 하나만 가진다. 단계는 둘 중 하나를 한다.

- 맥락(`PlanContext`)에 값을 채우거나 계획 칸(`ctx.defaults`)을 더하고 None 을 돌려 다음
  단계로 넘긴다.
- 계획(`AlarmPlan`)을 돌려 사슬을 멈춘다. 계산 불가 상태로 저장하거나(`ctx.stop`), 직전
  계획을 그대로 돌려준다.

| 순서 | 단계 | 하는 일 | 멈출 때 |
| --- | --- | --- | --- |
| 1 | `ResolveDestination` | 목적지(집이면 지금 프로필에서) | `no_home`(집 목적지) · `no_place` |
| 2 | `ResolveOrigin` | 출발지(일정 → 프로필 집) | `no_home` |
| 3 | `CheckDistance` | 양 끝이 너무 가까운지 | `route_failed` |
| 4 | `LookupRoute` | 카카오 경로 조회 | 직전 계획 유지(다시 계산) · `route_failed` |
| 5 | `ChooseBuffer` | 사용자의 지금 버퍼(`buffers.current`) | — |
| 6 | `EstimateComponents` | 준비·이동 분포(`services.estimate_components`) | — |
| 7 | `AlarmTime` | τ 분위수 · 확률 · 시각(`services.alarm_fields`) | — |
| 8 | `RouteFields` | 경로선 · 요약 · 대안(`routing.alternatives.plan_fields`) | — |
| 9 | `StorePlan` | 저장 · 이력 · 확인/직접 정한 시각/제안(`services._upsert`) | 늘 멈춘다 |

멈추는 단계도 저장은 `services._upsert` 로 한다. 그래서 계산 불가 상태여도 이력이 남고
직접 정한 시각·제안 규칙(`alarm_control.after_compute`)이 똑같이 돈다.

순서를 바꾸지 않는다. 특히 경로 조회(4)는 거리 검사(3) 뒤다 — 낡은 계획을 지우고 외부 호출
전에 멈춘다. 버퍼(5)는 경로 조회가 성공한 뒤에만 읽는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rest_framework.exceptions import ValidationError

from apps.events.geo import validate_route_distance
from apps.events.models import Event
from apps.routing import alternatives, clients

from . import buffers, estimators, services
from .models import AlarmPlan


@dataclass
class PlanContext:
    """사슬이 함께 쓰는 값. 앞 단계가 채우고 뒤 단계가 읽는다."""

    event: Event
    trigger: str = ""
    profile: object = field(init=False)
    # 저장할 계획 칸. 계산 결과가 없는 값(`services._blank_fields`)에서 시작한다.
    defaults: dict = field(init=False)
    destination: tuple | None = None
    origin: tuple | None = None
    route: dict | None = None
    buffer: buffers.Buffer | None = None
    prep: estimators.PrepEstimate | None = None
    travel: estimators.TravelEstimate | None = None

    def __post_init__(self) -> None:
        self.profile = self.event.user.profile
        self.defaults = services._blank_fields(self.event)

    def stop(self, status: str) -> AlarmPlan:
        """계산 결과 없이 `status` 로 저장하고 사슬을 멈춘다."""
        self.defaults["status"] = status
        return services._upsert(self.event, self.defaults, trigger=self.trigger)


class PlanStep:
    """사슬의 한 단계. None 이면 다음 단계로 넘기고, 계획을 돌려주면 거기서 멈춘다."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        raise NotImplementedError


class ResolveDestination(PlanStep):
    """집 목적지는 계산할 때마다 현재 프로필에서 해석한다."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        ctx.destination = ctx.event.resolve_destination(ctx.profile)
        if ctx.destination is None:
            return ctx.stop(
                AlarmPlan.Status.NO_HOME
                if ctx.event.destination_is_home
                else AlarmPlan.Status.NO_PLACE
            )
        return None


class ResolveOrigin(PlanStep):
    """출발지를 모르면 이동 시간을 구할 수 없다.

    일정에 지정된 출발지가 우선이고 없으면 프로필의 집이다. 둘 다 없을 때만
    NO_HOME 이다 — 집을 설정하지 않았어도 일정마다 출발지를 골랐으면 알람을
    계산할 수 있다.
    """

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        ctx.origin = ctx.event.resolve_origin(ctx.profile)
        if ctx.origin is None:
            return ctx.stop(AlarmPlan.Status.NO_HOME)
        return None


class CheckDistance(PlanStep):
    """집 변경으로 기존 일정의 양 끝이 가까워질 수 있다. 낡은 계획을 지우고 외부 경로 호출 전에
    중단한다. API 저장 검증과 같은 거리 규칙을 쓴다.
    """

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        origin_lat, origin_lng, _origin_label = ctx.origin
        dest_lat, dest_lng, _dest_label = ctx.destination
        try:
            validate_route_distance(origin_lat, origin_lng, dest_lat, dest_lng)
        except ValidationError:
            return ctx.stop(AlarmPlan.Status.ROUTE_FAILED)
        return None


class LookupRoute(PlanStep):
    """경로 조회.

    사용자가 경로를 골랐으면 그 수단만 다시 조회한다(호출 1회). 저장해 둔
    소요시간을 재사용하지 않는다 — 배차가 바뀌면 낡은 값이고, 클라이언트가
    보낸 값은 조작할 수 있다.

    고르지 않았으면 서버가 도보·대중교통 중 빠른 쪽을 택한다.
    출발지는 `ResolveOrigin` 이 정한 값을 쓴다. 여기서 프로필 집을 다시 읽으면, 사용자가
    경로 선택 화면에서 고른 출발지와 달라져 엉뚱한 소요시간이 나온다.

    조회가 실패하면 다시 계산(`recompute`)은 직전 계획을 그대로 돌려주고
    (`services._keep_previous_plan`), 그 밖에는 `route_failed` 로 저장한다.
    """

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        origin_lat, origin_lng, _origin_label = ctx.origin
        dest_lat, dest_lng, _dest_label = ctx.destination
        if ctx.event.route_key:
            route, degraded = clients.resolve_route(
                ctx.event.route_key,
                start_lat=origin_lat,
                start_lng=origin_lng,
                end_lat=dest_lat,
                end_lng=dest_lng,
            )
        else:
            route, degraded = clients.best_route(
                start_lat=origin_lat,
                start_lng=origin_lng,
                end_lat=dest_lat,
                end_lng=dest_lng,
            )
        if degraded or not route:
            kept = services._keep_previous_plan(ctx.event, ctx.trigger)
            if kept is not None:
                return kept
            return ctx.stop(AlarmPlan.Status.ROUTE_FAILED)
        ctx.route = route
        return None


class ChooseBuffer(PlanStep):
    """문 앞 여유. 사용자의 지금 버퍼다(`buffers.current`, 지각 이력으로 사용자마다 바뀐다)."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        ctx.buffer = buffers.current(ctx.event.user_id)
        return None


class EstimateComponents(PlanStep):
    """분포 추정.

    준비: 루틴 블록이 있으면 블록 조합에서, 없으면 온보딩 값 하나에서.
    이동: 카카오 점추정치에 관측된 경로 보정을 적용.
    """

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        ctx.prep, ctx.travel = services.estimate_components(
            ctx.event, ctx.route, buffer_minutes=ctx.buffer.minutes
        )
        return None


class AlarmTime(PlanStep):
    """시각으로 환산(τ 분위수 · 정시 도착 확률). 경로를 다시 조회하지 않는 재계산(`refresh`)과 같은 규칙이다."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        ctx.defaults.update(
            services.alarm_fields(
                ctx.event, ctx.prep, ctx.travel,
                route_source=ctx.route.get("source") or "", buffer=ctx.buffer,
            )
        )
        return None


class RouteFields(PlanStep):
    """경로 칸(수단 · 요약 · 경로선 · 대안)."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        route = ctx.route
        ctx.defaults.update(
            {
                "travel_mode": (route.get("mode") or "")[:20],
                # 요약 문자열은 clients 가 만든다. 같은 규칙을 두 곳에 두지 않는다.
                "route_summary": (
                    route.get("summary") or f"{ctx.defaults['travel_minutes']}분"
                )[:200],
                "route_key": (route.get("key") or "")[:120],
                "route_detail": (route.get("detail") or "")[:120],
                # 지도에 그릴 경로선과 진행률의 분모. 좌표를 못 받았으면 빈 배열이고
                # 앱은 지도 자리에 안내만 띄운다 — 알람 계산은 그대로 성립한다.
                "route_path": route.get("path") or [],
                "route_distance_m": route.get("path_distance_m"),
                # 지금 더 빠른 대안. 고른 경로는 위에서 그대로 저장했고, 이건 지도에
                # 겹쳐 보여 주기만 한다. `resolve_route` 가 대중교통을 고른 경우에만
                # 채워 주고, 같은 경로거나 더 느리면 아예 붙이지 않는다.
                **alternatives.plan_fields(route),
            }
        )
        return None


class StorePlan(PlanStep):
    """저장한다. 이력과 확인 · 직접 정한 시각 · 제안 갱신은 `services._upsert` 가 한다. 늘 멈춘다."""

    def handle(self, ctx: PlanContext) -> AlarmPlan | None:
        return services._upsert(
            ctx.event,
            ctx.defaults,
            trigger=ctx.trigger,
            # 카카오가 준 분 그대로(G2). 계획의 `travel_minutes` 는 보정·τ 분위수가 들어간 값이다.
            route_minutes_raw=services._raw_minutes(ctx.route),
            walk_minutes_raw=services.walk_raw_minutes(ctx.route),
            components=(ctx.prep, ctx.travel),
        )


COMPUTE_CHAIN: tuple[PlanStep, ...] = (
    ResolveDestination(),
    ResolveOrigin(),
    CheckDistance(),
    LookupRoute(),
    ChooseBuffer(),
    EstimateComponents(),
    AlarmTime(),
    RouteFields(),
    StorePlan(),
)


def run(chain: tuple[PlanStep, ...], ctx: PlanContext) -> AlarmPlan:
    """단계를 순서대로 돌려 처음 멈춘 단계의 계획을 돌려준다. 마지막 단계(`StorePlan`)가 늘 멈춘다."""
    for step in chain:
        plan = step.handle(ctx)
        if plan is not None:
            return plan
    raise AssertionError("알람 계획 사슬이 계획을 돌려주지 않았다")
