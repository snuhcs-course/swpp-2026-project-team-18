"""Read-only risk previews from a stored raw route and the current planning model."""

from datetime import timedelta
import math

from . import buffers, estimators, history, on_time, services
from .models import AlarmPlan

OPTIONS = (("safe", "안전", .97), ("normal", "보통", .90), ("gamble", "도박", .65))

# Partly AI-generated (Claude) — P14(iter5 UAT, "세 칸의 확률이 거의 같다. 확률이 달라질 만큼 시각을
# 벌려 달라"). 세 칸의 알람은 서로 이만큼(분) 떨어져야 한다. 앱이 이보다 가까운 칸을 하나로 묶는다
# (`AlarmTimeChoice.QUICK_PICK_MIN_GAP`).
PRESET_MIN_GAP_MINUTES = 5
# 칸을 벌릴 때 옮겨 가는 τ. 저장할 수 있는 범위(`Event.tau_override` 0.5 ~ 0.999) 안이다. 기준 τ
# (.97 · .90 · .65)가 이미 5분 넘게 떨어져 있으면 그대로다 — 표준 칸이 늘 먼저다.
TAU_LADDER = (
    .5, .55, .6, .65, .7, .75, .8, .85, .9, .92, .94, .96, .97, .98, .99, .995, .999,
)
TAU_MIN, TAU_MAX = TAU_LADDER[0], TAU_LADDER[-1]


def spread_taus(minutes_of, anchor_key: str | None, current_tau: float | None = None) -> dict:
    """세 칸의 τ. 알람이 서로 [PRESET_MIN_GAP_MINUTES] 분 넘게 떨어지게 벌린다.

    `minutes_of(τ)` 는 그 τ 의 "일정 시작 몇 분 전에 울리나"(`compute_alarm_math` 의 `total_minutes`)다.

    - **기준 칸**(`anchor_key`, 추천 칸 · 없으면 보통)은 τ 를 바꾸지 않는다. 추천 알람 그대로다.
    - 기준 칸에서 바깥쪽으로 한 칸씩 본다(안전은 더 이르게, 도박은 더 늦게). 안쪽 이웃과 5분이 안
      떨어지면 τ 를 [TAU_LADDER] 를 따라 바깥으로 옮겨 처음 5분이 되는 τ 를 쓴다. 옮겨도 바깥 칸의
      기준 τ 를 넘지 않는다(순서가 뒤집히지 않는다). 맨 바깥 칸은 0.5 · 0.999 까지 간다.
    - 지금 일정의 τ(`current_tau`, 전에 벌린 칸을 고른 사용자)가 그 범위 안이고 5분을 만족하면 사다리보다
      먼저 쓴다 — 분포가 조금 바뀌어도 고른 칸이 그대로 "고른 칸" 이다.
    - 어디까지 옮겨도 5분이 안 되면(분포가 좁다) 기준 τ 그대로 둔다. 앱이 묶고 그렇다고 알린다.

    확률은 이 τ 로 낸 실제 알람 시각에서 같은 식(`on_time`)으로 낸다 — 시각만 벌리고 숫자를 꾸미지
    않는다. 돌려주는 값은 {key: τ}.
    """
    standard = {key: tau for key, _, tau in OPTIONS}
    order = sorted(standard, key=standard.__getitem__)  # τ 오름차순: 도박 · 보통 · 안전
    anchor = anchor_key if anchor_key in standard else "normal"
    taus = {anchor: standard[anchor]}
    at = order.index(anchor)
    for side in (1, -1):  # 1: 위(더 이른 알람), -1: 아래(더 늦은 알람)
        inner = anchor
        index = at + side
        while 0 <= index < len(order):
            key = order[index]
            outer = order[index + side] if 0 <= index + side < len(order) else None
            bound = standard[outer] if outer else (TAU_MAX if side > 0 else TAU_MIN)

            def inside(tau: float) -> bool:
                # 기준 τ 부터 바깥쪽으로, 바깥 칸의 기준 τ 앞까지(맨 바깥이면 저장 한계까지).
                if side > 0:
                    return standard[key] <= tau and (tau < bound if outer else tau <= bound)
                return standard[key] >= tau and (tau > bound if outer else tau >= bound)

            ladder = [t for t in TAU_LADDER if inside(t) and t != standard[key]]
            ladder.sort(key=lambda t: t * side)
            tries = [standard[key]]
            if current_tau is not None and inside(current_tau):
                tries.append(current_tau)
            tries += ladder
            far = next(
                (t for t in tries
                 if abs(minutes_of(t) - minutes_of(taus[inner])) >= PRESET_MIN_GAP_MINUTES),
                None,
            )
            taus[key] = far if far is not None else standard[key]
            inner = key
            index += side
    return taus


def build_risk_options(event) -> dict:
    tau = event.effective_tau
    profile = event.user.profile
    # τ 를 비운 사용자 종류(BE-21)는 프로필 기본값을 그대로 쓰므로 "자동 조정" 이 아니다.
    auto_adjusted = (
        event.tau_override is None and event.tag_id is not None
        and event.tag.default_tau is not None
        and event.tag.default_tau != profile.default_tau
    )
    # Partly AI-generated (Claude) — BE-H3e. 사용자가 τ 를 직접 고르기 전의 값(종류 기본값, 없으면
    # 프로필 기본값). 앱은 이 칸에 "추천" 을 붙인다. 세 칸 중 같은 τ 가 없으면 null 이다.
    default_tau = (
        event.tag.default_tau
        if event.tag_id is not None and event.tag.default_tau is not None
        else profile.default_tau
    )
    recommended_key = next((key for key, _, value in OPTIONS if value == default_tau), None)
    result = {
        "options": [],
        "selected_key": next((key for key, _, value in OPTIONS if value == tau), None),
        "recommended_key": recommended_key,
        "default_tau": default_tau,
        "auto_adjusted": auto_adjusted,
        "auto_reason": (
            f"{event.tag.label} 일정 기본값 τ {tau:g} 적용 (프로필 기본값 τ {profile.default_tau:g})"
            if auto_adjusted else None
        ),
        "distribution": None,
        "probability_table": None,
        "unavailable_reason": None,
    }
    # Partly AI-generated (Claude) — BE-R1 T-4. 앱 시트가 그대로 보이는 문장이다. 시트에는 [다시 시도]
    # 만 있으므로 "다시 계산해 주세요" 처럼 할 수 없는 일을 시키지 않고, 위험 단계를 화면의
    # "여유 시간" 과 헷갈리게 "여유별" 이라 부르지 않는다.
    plan = getattr(event, "alarm_plan", None)
    if plan is None or plan.status != AlarmPlan.Status.OK:
        result["unavailable_reason"] = "알람이 아직 계산되지 않아 고를 수 있는 알람 시각을 보여 드릴 수 없어요."
        return result

    # Never fall back to older raw values when the latest revision no longer matches the plan.
    revision = history.reusable_revision(event, plan)
    if revision is None:
        result["unavailable_reason"] = "저장된 경로 정보가 없어 고를 수 있는 알람 시각을 아직 계산할 수 없어요."
        return result

    # 실제 알람과 같은 버퍼여야 선택지의 알람 시각이 "이걸 고르면 이렇게 울린다" 가 된다.
    buffer = buffers.current(event.user_id)
    prep, travel = services.estimate_components(event, {
        "minutes": revision.route_minutes_raw,
        "walk_minutes": revision.walk_minutes_raw,
        "key": plan.route_key,
        "mode": plan.travel_mode,
    }, buffer_minutes=buffer.minutes)
    total = estimators.total_distribution(prep, travel)
    # Partly AI-generated (Claude) — BE-P100/H3c. 확률은 계획 · 휠 표 · 직접 정한 시각과 같은 식이다
    # (`on_time`). 한쪽 변동성만 알아도 낸다. 둘 다 모르면(점추정) 시각을 골라도 확률이 같아 보여
    # 고를 근거가 없으므로 세 칸을 내지 않는다.
    if not on_time.can_tell(prep, travel):
        result["unavailable_reason"] = "걸리는 시간이 얼마나 달라지는지 아직 몰라 고를 수 있는 알람 시각을 계산할 수 없어요."
        return result

    # P14. 세 칸이 5분 넘게 떨어지도록 τ 를 벌린다(`spread_taus`). τ 를 고를 때는 이미 합성한 분포
    # `total` 의 분위수로 잰다 — `compute_alarm_math` 의 `total_minutes` 와 같은 식(반올림한 τ 분위수 +
    # 버퍼)이고, 합성(몬테카를로일 수 있다)을 τ 마다 다시 하지 않는다.
    taus = spread_taus(
        lambda t: int(round(total.quantile(t))) + buffer.minutes, recommended_key, tau,
    )
    # 벌린 칸을 골라 저장한 사용자도 그 칸이 "고른 칸" 이다. 기준 τ 로만 비교하면 놓친다.
    result["selected_key"] = next((key for key, _, _ in OPTIONS if taus[key] == tau), None)
    for key, label, _ in OPTIONS:
        option_tau = taus[key]
        calculation = estimators.compute_alarm_math(
            prep, travel, buffer.minutes, option_tau,
        )
        precise = on_time.precise_of(total, calculation.total_minutes)
        result["options"].append({
            "key": key, "label": label, "tau": option_tau,
            "alarm_at": (event.start_at - timedelta(minutes=calculation.total_minutes)).isoformat(),
            "probability": on_time.whole(precise),
            "probability_precise": precise,
        })

    # 휠 표(BE-H3c). `precise[i]` 는 일정 시작 i 분 전에 일어날 때의 확률이다.
    result["probability_table"] = on_time.table(total)

    # CDF mass is a modeled proportion, not a count of observed trips. Include
    # clipped lower-tail mass in the first bin and upper-tail mass in the last.
    upper = max(1, math.ceil(total.quantile(1 - 1e-9)))
    width = max(1, math.ceil(upper / 10))
    edges = list(range(0, upper, width)) + [upper]
    previous = 0.0
    bins = []
    for index, (lo, hi) in enumerate(zip(edges, edges[1:])):
        cumulative = 1.0 if index == len(edges) - 2 else total.cdf(hi)
        bins.append({"min": lo, "max": hi, "mass": round(max(0, cumulative - previous), 6)})
        previous = cumulative
    result["distribution"] = {
        "bins": bins, "p50": round(total.quantile(.5)), "p90": round(total.quantile(.9)),
        "source": "model", "window_days": None,
    }
    return result
