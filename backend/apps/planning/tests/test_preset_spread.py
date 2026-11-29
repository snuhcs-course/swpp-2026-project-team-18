# Partly AI-generated (Claude)
"""P14(iter5 UAT): 빠르게 고르기 세 칸이 서로 5분 넘게 떨어진다.

"세 칸이 거의 같은 확률이다" — 분포가 좁으면 τ .97 · .90 · .65 의 알람이 1~3분 차이라 앱이 칸을 묶었다.
서버가 분포가 허락하는 만큼 τ 를 벌린다. 추천 칸은 그대로고, 확률은 같은 식으로 낸다.
"""

from __future__ import annotations

from datetime import datetime
from statistics import NormalDist

import pytest

from apps.events.tests.test_risk_options import add_variance, context, get_options  # noqa: F401
from apps.planning import services
from apps.planning.risk_options import PRESET_MIN_GAP_MINUTES, spread_taus


def normal_minutes(mean, sd):
    """τ → 알람이 일정 시작 몇 분 전인가. 정규분포 τ 분위수를 분 단위로 반올림(`compute_alarm_math` 와 같은 꼴)."""
    dist = NormalDist(mean, sd)
    return lambda tau: int(round(dist.inv_cdf(tau)))


def gaps(minutes_of, taus):
    m = {key: minutes_of(tau) for key, tau in taus.items()}
    return m["safe"] - m["normal"], m["normal"] - m["gamble"]


class TestSpreadTaus:
    def test_wide_distribution_keeps_the_standard_levels(self):
        minutes_of = normal_minutes(40, 15)
        assert spread_taus(minutes_of, "normal") == {"safe": .97, "normal": .90, "gamble": .65}

    def test_narrow_distribution_widens_until_five_minutes(self):
        minutes_of = normal_minutes(40, 4)
        taus = spread_taus(minutes_of, "normal")
        assert taus["normal"] == .90  # 추천 칸은 그대로다
        assert taus["safe"] > .97 and taus["gamble"] < .65
        assert all(g >= PRESET_MIN_GAP_MINUTES for g in gaps(minutes_of, taus))
        # 처음 5분이 되는 τ 다 — 필요 이상으로 벌리지 않는다.
        assert taus == {"safe": .995, "normal": .90, "gamble": .5}

    def test_too_narrow_keeps_the_standard_level_and_never_leaves_the_storable_range(self):
        minutes_of = normal_minutes(40, 2)
        taus = spread_taus(minutes_of, "normal")
        # 0.999 · 0.5 까지 가도 5분이 안 되는 쪽은 기준 τ 그대로다(앱이 묶고 알린다).
        assert taus == {"safe": .97, "normal": .90, "gamble": .65}
        assert all(.5 <= t <= .999 for t in taus.values())

    def test_recommended_safe_moves_the_others_down_in_order(self):
        minutes_of = normal_minutes(40, 6)
        taus = spread_taus(minutes_of, "safe")
        # 보통은 도박의 기준 τ(.65) 위에서만 내려가고, 도박은 그 아래로 간다.
        assert taus == {"safe": .97, "normal": .85, "gamble": .55}
        assert all(g >= PRESET_MIN_GAP_MINUTES for g in gaps(minutes_of, taus))

    def test_recommended_gamble_moves_the_others_up_in_order(self):
        minutes_of = normal_minutes(40, 4)
        taus = spread_taus(minutes_of, "gamble")
        assert taus == {"safe": .999, "normal": .96, "gamble": .65}
        assert all(g >= PRESET_MIN_GAP_MINUTES for g in gaps(minutes_of, taus))

    def test_unknown_anchor_is_normal(self):
        minutes_of = normal_minutes(40, 4)
        assert spread_taus(minutes_of, None) == spread_taus(minutes_of, "normal")

    def test_a_previously_widened_choice_stays_the_choice(self):
        # .995 로 벌린 안전 칸을 고른 사용자. 분포가 조금 넓어져 .99 로도 되지만 고른 τ 가 먼저다.
        minutes_of = normal_minutes(40, 6)
        assert spread_taus(minutes_of, "normal")["safe"] == .99
        assert spread_taus(minutes_of, "normal", current_tau=.995)["safe"] == .995
        # 기준 τ 로 충분하면 기준 τ 다.
        assert spread_taus(normal_minutes(40, 15), "normal", current_tau=.995)["safe"] == .97


@pytest.mark.django_db
@pytest.mark.integration
def test_narrow_preparation_only_presets_are_apart_and_honest(context):  # noqa: F811
    client, event = context
    add_variance(event, travel=False)  # 준비만 흔들린다 — 분포가 좁다
    plan = services.compute_and_store(event)
    data = get_options(client, event)
    options = {o["key"]: o for o in data["options"]}
    at = {k: datetime.fromisoformat(o["alarm_at"]) for k, o in options.items()}

    assert (at["normal"] - at["safe"]).total_seconds() >= PRESET_MIN_GAP_MINUTES * 60
    assert (at["gamble"] - at["normal"]).total_seconds() >= PRESET_MIN_GAP_MINUTES * 60
    # 추천(보통)은 실제 알람 그대로다.
    assert data["recommended_key"] == data["selected_key"] == "normal"
    assert options["normal"]["tau"] == .90 and at["normal"] == plan.alarm_at
    # 확률은 같은 식(휠 표)이고 100 을 내지 않는다.
    whole = data["probability_table"]["whole"]
    for option in options.values():
        before = int((event.start_at - datetime.fromisoformat(option["alarm_at"])).total_seconds() // 60)
        assert option["probability"] == whole[min(before, len(whole) - 1)]
        assert option["probability"] <= 99 and option["probability_precise"] <= 99.9
    assert options["safe"]["probability"] >= options["normal"]["probability"] > options["gamble"]["probability"]

    # 벌린 칸을 고르면(앱은 τ 를 저장한다) 그 칸의 시각으로 울리고, 다시 열어도 그 칸이 "고른 칸" 이다.
    safe = options["safe"]
    saved = client.patch(f"/api/events/{event.pk}", {"tau_override": safe["tau"]}, format="json")
    assert saved.status_code == 200
    assert datetime.fromisoformat(saved.json()["alarm_plan"]["alarm_at"]) == at["safe"]
    assert get_options(client, event)["selected_key"] == "safe"
