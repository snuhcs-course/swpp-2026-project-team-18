# Partly AI-generated (Claude)
"""학습 대 고정 버퍼 기준선 평가(AT-21)와 `eval_learning_baseline` 명령.

세트가 계획(`docs/iter5/learning-baseline-eval.md`)의 구성을 지키는지, 재생이 운영 학습·알람 함수를
실제로 부르는지, 같은 입력에 같은 결과를 내는지, 재생이 DB 에 아무것도 남기지 않는지를 본다.

**지표의 값(기준 통과 여부)은 보지 않는다.** 그건 세트·기준·명령을 커밋한 뒤 한 번 돌린 결과다
(`docs/iter5/evidence/learning-baseline/`). 테스트가 결과를 고정하면 세트를 결과에 맞추는 길이 열린다.
"""

from __future__ import annotations

import copy
import csv
import json
from dataclasses import asdict
from datetime import date
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.events.models import Event
from apps.observations.models import AlarmLog, TripObservation
from apps.planning import buffers, estimators, prep_observations, refresh, services
from apps.planning.models import AlarmPlan, BufferAdjustment, PlanRevision
from apps.prediction import evaluation, learning
from apps.routing.models import RouteCorrection

DOC = evaluation.load_set()
USERS = DOC["users"]
MORNINGS = [m for u in USERS for m in u["mornings"]]
WINDOW = DOC["window"]["min_previous_mornings"]
MORNING_KEYS = {"id", "date", "kakao_minutes", "true_prep_minutes", "true_travel_minutes"}
TABLES = (get_user_model(), Event, AlarmPlan, PlanRevision, AlarmLog, TripObservation,
          RouteCorrection, BufferAdjustment)


def small_doc(users=2, mornings=12) -> dict:
    """앞의 `users` 명 × 처음 `mornings` 아침. 블록 신고·대중교통(u1)과 온보딩·도보(u2)다."""
    doc = copy.deepcopy(DOC)
    doc["users"] = doc["users"][:users]
    for user in doc["users"]:
        user["mornings"] = user["mornings"][:mornings]
    return doc


def run_replay(doc):
    with evaluation.sandbox():
        return evaluation.replay(doc)


def row_counts() -> dict:
    return {model.__name__: model.objects.count() for model in TABLES}


# ---------------------------------------------------------------------------
# 세트
# ---------------------------------------------------------------------------


def test_set_size_and_ids():
    assert len(MORNINGS) >= 30
    assert len(USERS) >= 5
    assert len({m["id"] for m in MORNINGS}) == len(MORNINGS)
    assert len({u["id"] for u in USERS}) == len(USERS)


def test_each_user_replays_weekday_mornings_in_date_order():
    for user in USERS:
        days = [date.fromisoformat(m["date"]) for m in user["mornings"]]
        assert days == sorted(set(days)), user["id"]
        assert all(d.weekday() < 5 for d in days), user["id"]


def test_set_covers_the_planned_habits():
    """계획의 습관: 준비가 신고보다 길다·짧다, 카카오보다 늘 느리다, 들쭉날쭉하다, 표본이 적다, 학습에서
    빠지는 아침이 있다. 신고 방식(블록 범위·온보딩)과 경로 종류(도보·대중교통)가 모두 있다."""

    def mean(values):
        return sum(values) / len(values)

    prep_gap = {
        u["id"]: mean([m["true_prep_minutes"] for m in u["mornings"]])
        - evaluation.declared_prep_minutes(u["declared_prep"])
        for u in USERS
    }
    travel_ratio = {
        u["id"]: mean([m["true_travel_minutes"] / m["kakao_minutes"] for m in u["mornings"]])
        for u in USERS
    }
    assert max(prep_gap.values()) >= 8
    assert min(prep_gap.values()) <= -8
    assert max(travel_ratio.values()) >= 1.2
    assert any(len(u["mornings"]) < WINDOW for u in USERS)
    assert {u["declared_prep"]["input"] for u in USERS} == {"block", "onboarding"}
    assert {u["route"]["key"] == "walk" for u in USERS} == {True, False}
    # 정한 준비의 1.5배를 넘는 아침(다시 잠든 아침). 운영 학습이 GPS 준비 표본에서 뺀다.
    assert any(
        m["true_prep_minutes"]
        > prep_observations.GPS_PREP_MAX_RATIO * evaluation.declared_prep_minutes(u["declared_prep"])
        for u in USERS for m in u["mornings"]
    )


def test_mornings_are_constructed_values_only():
    for user in USERS:
        assert set(user) == {"id", "habit", "construction", "tau", "start_time", "declared_prep",
                             "route", "mornings"}
        assert 0.5 <= user["tau"] <= 0.999
        for morning in user["mornings"]:
            assert set(morning) == MORNING_KEYS, morning["id"]
            assert morning["id"].startswith(user["id"].split("-")[0] + "-")
            assert isinstance(morning["kakao_minutes"], int) and morning["kakao_minutes"] > 0
            assert morning["true_prep_minutes"] > 0 and morning["true_travel_minutes"] > 0


def test_thresholds_match_the_declared_plan():
    t = DOC["thresholds"]
    assert t["prep_mae_global"]["max"] == 12.0
    assert t["prep_mae_personal"]["max"] == 7.0
    assert t["travel_mae_reduction"]["min"] == 0.20
    assert t["slack_reduction_at_matched_rate"]["min"] == 0.20
    assert t["slack_sign_test_p"]["max"] == 0.05
    assert DOC["baseline"]["fixed_buffer_minutes"] == 10
    assert DOC["baseline"]["match_search_max_minutes"] == 120
    assert WINDOW == 10


# ---------------------------------------------------------------------------
# 기준선 · 통계
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("user", USERS, ids=[u["id"] for u in USERS])
def test_baseline_is_the_stage_one_alarm(user):
    """기준선 = 일정 시작 − 버퍼 − 카카오 원값 − 신고한 준비. 운영 `compute_alarm_math` 로 구한다."""
    declared = evaluation.declared_prep_minutes(user["declared_prep"])
    for morning in user["mornings"]:
        total = evaluation.baseline_total_zero(declared, morning["kakao_minutes"], user["tau"])
        assert total == round(declared + morning["kakao_minutes"])


def _result(slack, base_zero, prep=0.0, travel=0.0, previous=WINDOW):
    return evaluation.MorningResult(
        id="x", user="u", previous=previous, date="2026-09-07", start_at="", tau=0.9,
        kakao_minutes=20, declared_prep_minutes=30.0, true_prep_minutes=prep,
        true_travel_minutes=travel, alarm_at="", buffer_minutes=5, planned_prep_minutes=30,
        planned_travel_minutes=20, on_time_probability=None, prep_estimate=30.0,
        travel_estimate=20.0, prep_source="", travel_source="", travel_sample_count=0,
        gps_prep_samples=0, gps_prep_samples_used=0, decided_by="", slack=slack,
        baseline_total_zero=base_zero,
    )


def test_baseline_slack_adds_the_buffer():
    r = _result(slack=0.0, base_zero=50, prep=31.5, travel=20.2)
    assert evaluation.baseline_slack(r, 0) == -1.7
    assert evaluation.baseline_slack(r, 10) == 8.3


def test_matched_buffer_is_the_smallest_that_reaches_the_rate():
    # 버퍼 0분 여유: −3, −1, +2, +4 분
    results = [_result(None, 50, prep=53), _result(None, 50, prep=51),
               _result(None, 50, prep=48), _result(None, 50, prep=46)]
    assert evaluation.matched_buffer(results, 0.5, 120) == 0
    assert evaluation.matched_buffer(results, 0.75, 120) == 1
    assert evaluation.matched_buffer(results, 1.0, 120) == 3
    assert evaluation.matched_buffer(results, 1.0, 2) is None
    assert evaluation.matched_buffer(results, None, 120) is None


def test_sign_test_p():
    assert evaluation.sign_test_p(5, 0) == pytest.approx(1 / 32)
    assert evaluation.sign_test_p(3, 3) == pytest.approx(42 / 64)
    assert evaluation.sign_test_p(0, 4) == 1.0
    assert evaluation.sign_test_p(0, 0) is None


def test_slack_left_and_on_time_follow_the_report():
    assert evaluation.slack_left(-2.0) == 0.0
    assert evaluation.slack_left(3.5) == 3.5
    # 리포트와 같다: 여유 0 은 정시, 음수는 지각(`reports.services.Outcome.on_time`).
    assert evaluation.on_time_rate([0.0, -0.1, 4.0, 2.0]) == 0.75


def test_metrics_keys_cover_every_threshold():
    results = [_result(slack=1.0, base_zero=52, prep=30.0, travel=20.0, previous=k)
               for k in range(12)]
    doc = {**DOC, "users": [{"id": "u", "mornings": []}]}
    values = evaluation.metrics(results, doc)
    assert set(DOC["thresholds"]) <= set(values)
    assert values["personal_mornings"] == 2


# ---------------------------------------------------------------------------
# 격리
# ---------------------------------------------------------------------------


class _Postgres:
    vendor = "postgresql"

    @staticmethod
    def is_in_memory_db():  # pragma: no cover - vendor 에서 이미 멈춘다
        return False


class _FileSqlite:
    vendor = "sqlite"

    @staticmethod
    def is_in_memory_db():
        return False


@pytest.mark.parametrize("fake", [_Postgres, _FileSqlite], ids=["postgres", "sqlite-file"])
def test_refuses_any_database_but_in_memory_sqlite(monkeypatch, fake):
    monkeypatch.setattr(evaluation, "connection", fake)
    with pytest.raises(evaluation.SandboxError):
        evaluation.ensure_sandbox_database()
    with pytest.raises(evaluation.SandboxError):
        with evaluation.sandbox():
            pass  # pragma: no cover - 들어오지 않는다
    with pytest.raises(CommandError):
        call_command("eval_learning_baseline")


def test_replay_clock_is_restored_after_use():
    original = timezone.now
    with evaluation.replay_clock() as clock:
        clock.set(evaluation._at(date(2026, 9, 7), evaluation.PLAN_AT))
        assert timezone.now().isoformat() == "2026-09-07T11:00:00+00:00"
    assert timezone.now is original


@pytest.mark.django_db
def test_replay_leaves_no_rows_behind():
    before = row_counts()
    results = run_replay(small_doc(mornings=4))
    assert len(results) == 8
    assert row_counts() == before


# ---------------------------------------------------------------------------
# 재생이 운영 코드를 지나는가
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_replay_runs_the_production_training_and_alarm_code():
    doc = small_doc()
    spies = {
        "compute_and_store": mock.patch.object(
            services, "compute_and_store", wraps=services.compute_and_store),
        "estimate_components": mock.patch.object(
            services, "estimate_components", wraps=services.estimate_components),
        "compute_alarm_math": mock.patch.object(
            estimators, "compute_alarm_math", wraps=estimators.compute_alarm_math),
        "gps_prep_samples": mock.patch.object(
            prep_observations, "gps_prep_samples", wraps=prep_observations.gps_prep_samples),
        "update_route_corrections": mock.patch.object(
            learning, "update_route_corrections", wraps=learning.update_route_corrections),
        "adjust_all": mock.patch.object(buffers, "adjust_all", wraps=buffers.adjust_all),
        "refresh_after_learning": mock.patch.object(
            refresh, "refresh_after_learning", wraps=refresh.refresh_after_learning),
    }
    started = {name: patcher.start() for name, patcher in spies.items()}
    try:
        results = run_replay(doc)
    finally:
        for patcher in spies.values():
            patcher.stop()

    mornings = [m for u in doc["users"] for m in u["mornings"]]
    days = [date.fromisoformat(m["date"]) for m in mornings]
    nights = (max(days) - min(days)).days + 1
    assert len(results) == len(mornings)
    assert started["compute_and_store"].call_count == len(mornings)
    assert started["update_route_corrections"].call_count == nights
    assert started["adjust_all"].call_count == nights
    assert started["refresh_after_learning"].call_count == nights
    assert started["estimate_components"].call_count >= 2 * len(mornings)
    assert started["compute_alarm_math"].call_count >= len(mornings)
    assert started["gps_prep_samples"].call_count >= len(mornings)
    assert all(r.slack is not None for r in results)


@pytest.mark.django_db
def test_each_morning_is_planned_only_from_earlier_mornings():
    """앞선 아침마다 GPS 준비 표본이 하나씩 생긴다. 계획 때 표본 수 = 앞선 아침 수면 앞날을 보지 않았다."""
    results = run_replay(small_doc())
    for r in results:
        assert r.gps_prep_samples == r.previous, r.id


@pytest.mark.django_db
def test_learning_takes_over_from_the_declared_values():
    """첫 아침은 신고값 · 카카오 원값이고, 기록이 쌓이면 GPS 준비와 이동 보정이 계획에 들어간다."""
    by_id = {r.id: r for r in run_replay(small_doc())}
    first, later = by_id["u1-01"], by_id["u1-12"]
    assert first.prep_source == "declared_range"
    assert first.travel_source == "kakao_transit"
    assert first.travel_sample_count == 0
    assert first.buffer_minutes == buffers.DEFAULT_MINUTES
    assert later.prep_source == "observed"
    assert "+observed" in later.travel_source
    assert later.travel_sample_count > 0
    assert by_id["u2-01"].prep_source == "onboarding"
    assert by_id["u2-01"].travel_source == "kakao_walk"
    assert "+observed" in by_id["u2-12"].travel_source


@pytest.mark.django_db
def test_replay_is_deterministic():
    doc = small_doc(mornings=11)
    first = [asdict(r) for r in run_replay(doc)]
    second = [asdict(r) for r in run_replay(doc)]
    assert first == second


# ---------------------------------------------------------------------------
# 명령
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_command_runs_the_full_set_and_writes_results(tmp_path):
    before = row_counts()
    try:
        call_command("eval_learning_baseline", "--out", str(tmp_path))
    except SystemExit as exc:  # 기준 미달이면 1 로 끝난다. 여기서는 값을 판정하지 않는다
        assert exc.code == 1
    assert row_counts() == before

    payload = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert payload["set_version"] == DOC["version"]
    assert set(payload["verdicts"]) == set(DOC["thresholds"])
    assert len(payload["mornings"]) == len(MORNINGS)
    assert payload["metrics"]["mornings"] == len(MORNINGS)
    assert payload["metrics"]["personal_mornings"] == sum(
        max(0, len(u["mornings"]) - WINDOW) for u in USERS)
    assert payload["constants"]["buffer_default_minutes"] == buffers.DEFAULT_MINUTES
    with open(tmp_path / "mornings.csv", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["id"] for row in rows] == [m["id"] for m in MORNINGS]
    with open(tmp_path / "baseline_curve.csv", encoding="utf-8", newline="") as handle:
        curve = list(csv.DictReader(handle))
    assert curve[0]["buffer_minutes"] == "0" and len(curve) >= 41


def test_command_refuses_a_set_smaller_than_thirty_mornings(tmp_path):
    doc = small_doc(users=1, mornings=5)
    path = tmp_path / "tiny.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("eval_learning_baseline", "--set", str(path))
