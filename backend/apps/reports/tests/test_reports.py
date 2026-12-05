"""리포트·캘리브레이션 테스트.

## 이 테스트가 지키는 것

리포트의 목적은 **앱이 틀렸는지 사용자에게 보여주는 것**이다. 그래서 여기서
가장 중요한 실패는 "숫자가 좋게 나오는 것" 이다.

    - 결과를 모르는 아침을 정시로 세지 않는다        → 정시율 부풀리기
    - 표본 1건으로 판정하지 않는다                  → 우연을 계통 오차로 보고
    - 빈 버킷을 0 으로 그리지 않는다                → 모델이 틀린 것처럼 보임
    - 측정 못 한 원인을 0 으로 두지 않는다          → 엉뚱한 곳을 고치게 함
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event, Place
from apps.observations.models import TripObservation
from apps.planning.estimators import PREP_SOURCE_NOT_FROM_HOME
from apps.planning.models import AlarmPlan
from apps.reports import services
from apps.routines.models import BlockObservation, RoutineBlock

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(
        email="rep@example.com", password="Zx8-velvet-harbor-40", nickname="리포트"
    )
    p = u.profile
    p.home_lat, p.home_lng, p.home_label = 37.4842, 126.9297, "신림역"
    p.onboarding_prep_min = 30
    p.save()
    return u


@pytest.fixture
def other(django_user_model):
    return django_user_model.objects.create_user(
        email="rep2@example.com", password="Nb3-quartz-lagoon-77", nickname="남"
    )


@pytest.fixture
def client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def place():
    return Place.objects.create(
        name="서울대", lat=37.459786, lng=126.951124, address="관악로 1"
    )


def make_past_event(
    user,
    place,
    *,
    days_ago: int = 3,
    hour: int = 9,
    tau: float | None = 0.90,
    prep: int | None = 30,
    travel: int | None = 20,
    buffer_minutes: int | None = 10,
) -> Event:
    """지난 일정 + 계획. 도착 관측은 호출부가 붙인다."""
    start = (timezone.now() - timedelta(days=days_ago)).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    event = Event.objects.create(
        user=user, title=f"일정 -{days_ago}d", start_at=start, place=place
    )
    if tau is None:
        return event

    total = (prep or 0) + (travel or 0) + (buffer_minutes or 0)
    AlarmPlan.objects.create(
        # AlarmPlan 은 user 를 따로 들고 있다. 일정에서 유도하지 않는다 —
        # 사용자별 조회가 일정 조인 없이 가능해야 한다.
        user=user,
        event=event,
        status=AlarmPlan.Status.OK,
        alarm_at=start - timedelta(minutes=total),
        depart_by=start - timedelta(minutes=(travel or 0)),
        arrive_at=start,
        prep_minutes=prep,
        travel_minutes=travel,
        buffer_minutes=buffer_minutes,
        # total_minutes 는 프로퍼티다. 세 값에서 파생되므로 따로 저장하지 않는다.
        tau_used=tau,
    )
    return event


def observe(event, kind: str, at, *, accuracy: float = 20.0, distance: float = 30.0):
    return TripObservation.objects.create(
        user=event.user,
        event=event,
        kind=kind,
        detector=TripObservation.Detector.GPS,
        observed_at=at,
        lat=37.46,
        lng=126.95,
        accuracy_m=accuracy,
        distance_m=distance,
        client_uuid=f"{kind}-{event.pk}",
    )


def arrive_early(event, minutes: int = 5):
    """일정 시작 `minutes` 분 전 도착 = 정시."""
    observe(event, TripObservation.Kind.ARRIVE, event.start_at - timedelta(minutes=minutes))


def arrive_late(event, minutes: int = 8):
    observe(event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(minutes=minutes))


class TestOutcomes:

    def test_future_events_are_excluded(self, user, place):
        """아직 오지 않은 일정을 세면 정시율이 부풀려진다."""
        # days_ago 를 음수로 주면 미래 일정이 된다. 계획 값은 모델
        # CheckConstraint 가 status=ok 에 전부 요구하므로 헬퍼를 그대로 쓴다.
        make_past_event(user, place, days_ago=-2)
        make_past_event(user, place, days_ago=3)

        outcomes = services.collect_outcomes(user)
        assert [o.event.title for o in outcomes] == ["일정 -3d"]

    def test_slack_is_positive_when_early(self, user, place):
        event = make_past_event(user, place)
        arrive_early(event, minutes=7)
        outcome = services.collect_outcomes(user)[0]
        assert outcome.slack_minutes == pytest.approx(7.0)
        assert outcome.on_time is True

    def test_slack_is_negative_when_late(self, user, place):
        event = make_past_event(user, place)
        arrive_late(event, minutes=12)
        outcome = services.collect_outcomes(user)[0]
        assert outcome.slack_minutes == pytest.approx(-12.0)
        assert outcome.on_time is False

    def test_no_arrival_means_unknown_not_on_time(self, user, place):
        """**도착 관측이 없으면 모른다.** 정시로 세면 정시율이 거짓이 된다."""
        make_past_event(user, place)
        outcome = services.collect_outcomes(user)[0]
        assert outcome.slack_minutes is None
        assert outcome.on_time is None

    def test_earliest_arrival_wins(self, user, place):
        """같은 종류가 여러 건이면 가장 이른 것. 잠깐 돌아온 경우에 부풀지 않게."""
        event = make_past_event(user, place)
        first = event.start_at - timedelta(minutes=5)
        observe(event, TripObservation.Kind.ARRIVE, first)
        TripObservation.objects.create(
            user=user,
            event=event,
            kind=TripObservation.Kind.ARRIVE,
            detector=TripObservation.Detector.GPS,
            observed_at=event.start_at + timedelta(minutes=30),
            lat=37.46,
            lng=126.95,
            accuracy_m=20,
            distance_m=30,
            client_uuid="arrive-second",
        )
        outcome = services.collect_outcomes(user)[0]
        assert outcome.arrive_at == first


class TestBuckets:

    def test_bucket_edges(self):
        assert services.bucket_for(0.90) == (0.90, 0.95)
        assert services.bucket_for(0.94999) == (0.90, 0.95)
        assert services.bucket_for(0.95) == (0.95, 1.0)

    def test_bucket_clamps_out_of_range(self):
        # 서버가 이상값을 저장한 과거 데이터가 있을 수 있다. 버킷 계산이
        # 터지면 리포트 화면 전체가 막힌다.
        assert services.bucket_for(0.1) == (0.50, 0.55)
        assert services.bucket_for(1.5) == (0.95, 1.0)


class TestCalibration:

    def test_empty_history_gives_no_verdict(self, user):
        """표본 없이 '잘 맞음' 을 말하면 사용자가 여유를 줄인다."""
        result = services.calibration(user)
        assert result["buckets"] == []
        assert result["on_time_rate"] is None
        assert result["mean_gap"] is None
        assert result["verdict"] == "insufficient"

    def test_counts_only_scored_events(self, user, place):
        scored = make_past_event(user, place, days_ago=3)
        arrive_early(scored)
        make_past_event(user, place, days_ago=4)  # 도착 관측 없음

        result = services.calibration(user)
        assert result["scored_count"] == 1
        assert result["unscored_count"] == 1

    def test_empty_buckets_are_not_reported(self, user, place):
        """빈 버킷을 0 으로 그리면 그래프가 바닥에 붙어 완전히 틀린 것처럼 보인다."""
        event = make_past_event(user, place, tau=0.90)
        arrive_early(event)

        result = services.calibration(user)
        assert len(result["buckets"]) == 1
        assert result["buckets"][0]["center"] == pytest.approx(0.925)

    def test_single_sample_bucket_is_not_reliable(self, user, place):
        event = make_past_event(user, place, tau=0.90)
        arrive_late(event)

        result = services.calibration(user)
        bucket = result["buckets"][0]
        assert bucket["actual_rate"] == 0.0
        assert bucket["reliable"] is False
        # 신뢰 가능한 버킷이 없으므로 판정을 내리지 않는다.
        assert result["verdict"] == "insufficient"
        assert result["mean_gap"] is None

    def test_overconfident_is_detected(self, user, place):
        """0.90 이라고 말했는데 절반만 정시면 과신이다."""
        for i in range(4):
            event = make_past_event(user, place, days_ago=3 + i, tau=0.90)
            if i < 2:
                arrive_early(event)
            else:
                arrive_late(event)

        result = services.calibration(user)
        bucket = result["buckets"][0]
        assert bucket["total"] == 4
        assert bucket["actual_rate"] == 0.5
        assert bucket["reliable"] is True
        assert bucket["gap"] == pytest.approx(0.5 - 0.925)
        assert result["verdict"] == "overconfident"

    def test_calibrated_is_detected(self, user, place):
        # 0.90~0.95 버킷의 중앙값은 0.925 다. 10건 중 9건 정시면 거의 맞는다.
        for i in range(10):
            event = make_past_event(user, place, days_ago=3 + i, tau=0.92)
            if i == 0:
                arrive_late(event)
            else:
                arrive_early(event)

        result = services.calibration(user)
        assert result["verdict"] == "calibrated"

    def test_conservative_is_detected(self, user, place):
        """τ 를 낮게 잡았는데 늘 정시면 알람이 필요 이상으로 이르다."""
        for i in range(6):
            event = make_past_event(user, place, days_ago=3 + i, tau=0.55)
            arrive_early(event)

        result = services.calibration(user)
        assert result["verdict"] == "conservative"
        assert result["mean_gap"] > 0

    # Partly AI-generated (Claude) — BE-LLM1. 판정은 구간별이 아니라 전체 기록 수(3건)로 한다.
    def test_verdict_counts_all_records_not_per_bucket(self, user, place):
        """도착 4건이 두 구간에 2건씩 나뉘어도 판정한다. 요약이 비율로 말하는 기준과 같다."""
        for i, tau in enumerate((0.90, 0.90, 0.65, 0.65)):
            event = make_past_event(user, place, days_ago=3 + i, tau=tau)
            if i == 0:
                arrive_early(event)
            else:
                arrive_late(event)

        result = services.calibration(user)
        assert [b["total"] for b in result["buckets"]] == [2, 2]
        assert result["reliable_bucket_count"] == 0  # 점을 진하게 그리는 기준은 그대로 구간별이다
        assert result["samples_needed"] == 0
        assert result["mean_gap"] == pytest.approx(0.25 - 0.775)
        assert result["verdict"] == "overconfident"

    def test_weekly_judged_count_matches_the_verdict(self, user, place):
        """계획(τ) 없는 도착은 목표 판정 · 확률 판정 어디에도 세지 않는다(같은 수, 리뷰)."""
        start, _ = services.week_bounds(timezone.localdate() - timedelta(days=14))
        # make_past_event 는 UTC 날짜에서 days_ago 를 뺀다. 한국 0~9시(UTC 는 전날)에 localdate 로 세면
        # 하루 밀려 월요일 일정이 지난주 일요일로 간다(12-06 CI). 같은 UTC 날짜로 센다.
        monday_ago = (timezone.now().date() - timezone.localtime(start).date()).days
        for offset, tau in enumerate((0.90, 0.90, None)):
            arrive_early(make_past_event(user, place, days_ago=monday_ago - offset, tau=tau))

        report = services.weekly(user, anchor=timezone.localtime(start).date())

        assert report["arrived_count"] == 3
        assert report["judged_count"] == report["calibration"]["scored_count"] == 2
        assert report["target_met"] is None
        assert report["calibration"]["verdict"] == "insufficient"
        assert report["calibration"]["samples_needed"] == 1

    def test_samples_needed_counts_down_to_the_verdict(self, user, place):
        for i in range(2):
            arrive_early(make_past_event(user, place, days_ago=3 + i, tau=0.90))
        result = services.calibration(user)
        assert result["verdict"] == "insufficient"
        assert result["samples_needed"] == 1
        assert result["min_samples_for_reliable"] == 3

    def test_plans_without_tau_are_skipped(self, user, place):
        event = make_past_event(user, place, tau=None)
        arrive_early(event)
        result = services.calibration(user)
        assert result["scored_count"] == 0
        assert result["unscored_count"] == 1


class TestLatenessCauses:

    def test_no_late_events_gives_empty(self, user, place):
        event = make_past_event(user, place)
        arrive_early(event)
        assert services.lateness_causes(user) == []

    def test_travel_over_is_measured_from_the_pair(self, user, place):
        event = make_past_event(user, place, travel=20)
        # 계획 출발마감에 나갔지만 이동이 32분 걸렸다 → 12분 초과
        observe(event, TripObservation.Kind.DEPART, event.start_at - timedelta(minutes=20))
        observe(event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(minutes=12))

        cause = services.lateness_causes(user)[0]
        assert cause.late_minutes == 12
        assert cause.travel_over == pytest.approx(12.0)
        assert cause.depart_late == pytest.approx(0.0)
        assert cause.primary == "travel_over"

    def test_depart_late_is_measured(self, user, place):
        event = make_past_event(user, place, travel=20)
        # 10분 늦게 나갔고 이동은 예측대로 20분
        observe(event, TripObservation.Kind.DEPART, event.start_at - timedelta(minutes=10))
        observe(event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(minutes=10))

        cause = services.lateness_causes(user)[0]
        assert cause.depart_late == pytest.approx(10.0)
        assert cause.travel_over == pytest.approx(0.0)
        assert cause.primary == "depart_late"

    def test_unmeasured_causes_are_none_not_zero(self, user, place):
        """**0 으로 채우면 '그 요인은 괜찮았다' 로 읽혀 엉뚱한 곳을 고친다.**"""
        event = make_past_event(user, place)
        arrive_late(event)  # 출발 관측 없음, 블록 관측 없음

        cause = services.lateness_causes(user)[0]
        assert cause.travel_over is None
        assert cause.depart_late is None
        assert cause.prep_over is None
        assert set(cause.unmeasured) == {"prep_over", "travel_over", "depart_late"}
        # 측정된 것이 없으면 주원인을 고를 수 없다.
        assert cause.primary is None

    def test_prep_over_uses_block_observations(self, user, place):
        event = make_past_event(user, place, prep=30)
        block = RoutineBlock.objects.create(
            user=user, name="샤워", default_min_minutes=12, default_max_minutes=18
        )
        BlockObservation.objects.create(
            user=user,
            block=block,
            event=event,
            observed_on=timezone.localdate(),
            duration_minutes=42.0,
            client_uuid="blk-1",
            client_recorded_at=timezone.now(),
        )
        observe(event, TripObservation.Kind.DEPART, event.start_at - timedelta(minutes=20))
        arrive_late(event, minutes=12)

        cause = services.lateness_causes(user)[0]
        assert cause.prep_over == pytest.approx(12.0)
        assert cause.primary == "prep_over"

    def test_parallel_blocks_are_excluded_from_prep(self, user, place):
        """계획이 병렬을 합으로 더하지 않으므로 실제에서도 빼야 같은 기준이다."""
        event = make_past_event(user, place, prep=30)
        serial = RoutineBlock.objects.create(
            user=user, name="샤워", default_min_minutes=12, default_max_minutes=18
        )
        parallel = RoutineBlock.objects.create(
            user=user,
            name="세탁기",
            default_min_minutes=5,
            default_max_minutes=5,
            parallelizable=True,
        )
        BlockObservation.objects.create(
            user=user, block=serial, event=event,
            observed_on=timezone.localdate(), duration_minutes=30.0,
            client_uuid="blk-s", client_recorded_at=timezone.now(),
        )
        BlockObservation.objects.create(
            user=user, block=parallel, event=event,
            observed_on=timezone.localdate(), duration_minutes=40.0,
            was_parallel=True,
            client_uuid="blk-p", client_recorded_at=timezone.now(),
        )
        arrive_late(event)

        cause = services.lateness_causes(user)[0]
        # 병렬 40분을 더하지 않았으므로 초과가 0 이다.
        assert cause.prep_over == pytest.approx(0.0)

    def test_nothing_measured_is_labelled_unknown(self, user, place):
        """**측정 실패를 '계획이 짧았다' 로 부르면 거짓말이다.**

        출발 관측이 없으면 아무것도 재지 못한다. 그걸 계획 탓으로 돌리면
        사용자는 앱의 계산을 의심하는데, 실제로는 추적이 동작하지 않은 것이다.
        """
        event = make_past_event(user, place)
        arrive_late(event)

        cause = services.lateness_causes(user)[0]
        assert cause.primary is None
        assert cause.label == "unknown"

    def test_all_measured_without_overshoot_is_plan_too_tight(self, user, place):
        """전부 측정했는데 초과가 없으면 계획에 여유가 없었다는 뜻이다."""
        event = make_past_event(user, place, prep=30, travel=20)
        block = RoutineBlock.objects.create(
            user=user, name="샤워", default_min_minutes=12, default_max_minutes=18
        )
        BlockObservation.objects.create(
            user=user, block=block, event=event,
            observed_on=timezone.localdate(), duration_minutes=28.0,
            client_uuid="blk-tight", client_recorded_at=timezone.now(),
        )
        # 계획보다 1분 일찍 나갔고 이동도 계획보다 짧았는데 늦었다.
        # (계획 자체가 도착 여유를 남기지 않은 경우다)
        observe(
            event, TripObservation.Kind.DEPART, event.start_at - timedelta(minutes=21)
        )
        observe(
            event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(minutes=2)
        )
        # 실제 이동 23분 > 계획 20분이라 travel_over 가 양수가 된다.
        # 그 경우는 위 테스트가 덮으므로 여기서는 이동을 계획보다 짧게 만든다.
        TripObservation.objects.filter(
            event=event, kind=TripObservation.Kind.ARRIVE
        ).update(observed_at=event.start_at - timedelta(minutes=2))
        # 이제 정시가 되므로 일정 시작을 당겨 지각으로 만든다.
        event.start_at = event.start_at - timedelta(minutes=5)
        event.save()

        cause = services.lateness_causes(user)[0]
        assert cause.unmeasured == []
        assert cause.primary is None
        assert cause.label == "plan_too_tight"


class TestWeekly:

    def test_defaults_to_last_week(self, user, place):
        """이번 주는 진행 중이라 값이 매 시간 달라진다. 사용자가 최종인지 모른다."""
        report = services.weekly(user)
        start, end = services.week_bounds()
        assert report["week_start"] == start.date().isoformat()
        # 지난 주 월요일이어야 한다.
        assert start.weekday() == 0
        assert start < timezone.now()

    def test_unobserved_mornings_are_reported(self, user, place):
        """숨기면 정시율이 실제보다 좋아 보인다."""
        start, _ = services.week_bounds()
        anchor = start.date()

        seen = make_past_event(user, place, days_ago=0)
        seen.start_at = start + timedelta(days=1, hours=9)
        seen.save()
        arrive_early(seen)

        unseen = make_past_event(user, place, days_ago=0)
        unseen.start_at = start + timedelta(days=2, hours=9)
        unseen.save()

        report = services.weekly(user, anchor=anchor)
        assert report["event_count"] == 2
        assert report["arrived_count"] == 1
        assert report["unobserved_count"] == 1
        assert report["on_time_rate"] == 1.0

    def test_weekday_pattern_has_seven_slots(self, user, place):
        report = services.weekly(user)
        assert [row["weekday"] for row in report["by_weekday"]] == [0, 1, 2, 3, 4, 5, 6]

    def test_tightest_slack_is_reported(self, user, place):
        """정시였어도 여유가 1분이면 운이 좋았던 것이다."""
        start, _ = services.week_bounds()
        anchor = start.date()

        for index, minutes in enumerate((20, 1, 15)):
            event = make_past_event(user, place, days_ago=0)
            event.start_at = start + timedelta(days=index, hours=9)
            event.save()
            observe(
                event,
                TripObservation.Kind.ARRIVE,
                event.start_at - timedelta(minutes=minutes),
            )

        report = services.weekly(user, anchor=anchor)
        assert report["tightest_slack_minutes"] == pytest.approx(1.0)
        assert report["median_slack_minutes"] == pytest.approx(15.0)

    def test_unmeasurable_lateness_counts_as_unknown(self, user, place):
        """측정 실패를 계획 탓으로 합치지 않는다."""
        start, _ = services.week_bounds()
        anchor = start.date()

        event = make_past_event(user, place, days_ago=0)
        event.start_at = start + timedelta(days=1, hours=9)
        event.save()
        arrive_late(event)

        report = services.weekly(user, anchor=anchor)
        assert report["late_count"] == 1
        assert report["primary_counts"] == {"unknown": 1}

    def test_measured_cause_is_counted_by_name(self, user, place):
        start, _ = services.week_bounds()
        anchor = start.date()

        event = make_past_event(user, place, days_ago=0, travel=20)
        event.start_at = start + timedelta(days=2, hours=9)
        event.save()
        # 계획 출발마감에 나갔지만 이동이 오래 걸렸다.
        observe(
            event, TripObservation.Kind.DEPART, event.start_at - timedelta(minutes=20)
        )
        observe(
            event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(minutes=9)
        )

        report = services.weekly(user, anchor=anchor)
        assert report["primary_counts"] == {"travel_over": 1}


@pytest.mark.integration
class TestApi:

    def test_weekly_requires_authentication(self):
        assert APIClient().get("/api/reports/weekly").status_code == 401

    def test_calibration_requires_authentication(self):
        assert APIClient().get("/api/reports/calibration").status_code == 401

    def test_weekly_returns_shape(self, client, user, place):
        event = make_past_event(user, place)
        arrive_early(event)
        res = client.get("/api/reports/weekly")
        assert res.status_code == 200
        for key in (
            "week_start",
            "week_end",
            "event_count",
            "arrived_count",
            "unobserved_count",
            "on_time_count",
            "late_count",
            "on_time_rate",
            "by_weekday",
            "late_causes",
            "primary_counts",
            "calibration",
        ):
            assert key in res.data, key

    def test_calibration_returns_shape(self, client):
        res = client.get("/api/reports/calibration")
        assert res.status_code == 200
        for key in (
            "buckets",
            "scored_count",
            "unscored_count",
            "reliable_bucket_count",
            "mean_gap",
            "on_time_rate",
            "verdict",
        ):
            assert key in res.data, key

    def test_bad_week_falls_back_instead_of_400(self, client):
        """읽기 전용 화면을 쿼리 하나로 막을 이유가 없다."""
        res = client.get("/api/reports/weekly?week=notadate")
        assert res.status_code == 200
        assert res.data["week_start"] == services.week_bounds()[0].date().isoformat()

    def test_explicit_week_is_honored(self, client, user, place):
        target = timezone.localdate() - timedelta(days=21)
        res = client.get(f"/api/reports/weekly?week={target.isoformat()}")
        assert res.status_code == 200
        monday = target - timedelta(days=target.weekday())
        assert res.data["week_start"] == monday.isoformat()

    def test_never_shows_another_users_data(self, client, other, place):
        """리포트는 개인의 지각 이력이다."""
        event = make_past_event(other, place)
        arrive_late(event)

        res = client.get("/api/reports/calibration")
        assert res.data["scored_count"] == 0
        assert res.data["unscored_count"] == 0

        weekly = client.get("/api/reports/weekly")
        assert weekly.data["event_count"] == 0


# ---------------------------------------------------------------------------
# Phase B — 일정별 결과(outcomes)·주간 집계 확장 (report-design.md §3)
# Partly AI-generated (Claude)
# ---------------------------------------------------------------------------


def monday_weeks_ago(weeks: int):
    """`weeks` 주 전 월요일 00:00(서버 시간대). 끝난 주라 진행 중 판정과 무관하다."""
    start, _ = services.week_bounds(timezone.localdate() - timedelta(weeks=weeks))
    return start


def plan_event(
    user,
    place,
    monday,
    *,
    day: int = 0,
    hour: int = 9,
    title: str = "자료구조",
    tau: float = 0.90,
    prep: int = 28,
    travel: int = 42,
    buffer_minutes: int = 10,
    probability: int | None = None,
    prep_source: str = "",
    travel_source: str = "kakao_transit",
    alarm_enabled: bool | None = None,
) -> Event:
    """그 주 `day` 요일 `hour` 시에 시작하는 일정 + OK 계획.

    계획은 실제 계산과 같은 모양이다 — 도착 예정 = 시작 − 버퍼, 출발 = 도착 예정 −
    이동, 알람 = 출발 − 준비. 기본값: 09:00 시작 → 알람 7:40 · 출발 8:08 · 도착 8:50.
    """
    start = monday + timedelta(days=day, hours=hour)
    event = Event.objects.create(
        user=user, title=title, start_at=start, place=place, alarm_enabled=alarm_enabled
    )
    arrive_at = start - timedelta(minutes=buffer_minutes)
    depart_by = arrive_at - timedelta(minutes=travel)
    AlarmPlan.objects.create(
        user=user,
        event=event,
        status=AlarmPlan.Status.OK,
        alarm_at=depart_by - timedelta(minutes=prep),
        depart_by=depart_by,
        arrive_at=arrive_at,
        prep_minutes=prep,
        travel_minutes=travel,
        buffer_minutes=buffer_minutes,
        tau_used=tau,
        on_time_probability=probability,
        prep_source=prep_source,
        travel_source=travel_source,
    )
    return event


def at(event, minutes: float):
    """일정 시작 기준 분(음수 = 시작 전)."""
    return event.start_at + timedelta(minutes=minutes)


def trip(event, *, depart: float | None = None, arrive: float | None = None):
    if depart is not None:
        observe(event, TripObservation.Kind.DEPART, at(event, depart))
    if arrive is not None:
        observe(event, TripObservation.Kind.ARRIVE, at(event, arrive))


def record_blocks(user, event, *minutes: float, parallel: bool = False):
    block, _ = RoutineBlock.objects.get_or_create(
        user=user,
        name="세탁기" if parallel else "샤워",
        defaults={
            "default_min_minutes": 5,
            "default_max_minutes": 20,
            "parallelizable": parallel,
        },
    )
    for index, value in enumerate(minutes):
        BlockObservation.objects.create(
            user=user,
            block=block,
            event=event,
            observed_on=timezone.localdate(),
            duration_minutes=value,
            was_parallel=parallel,
            client_uuid=f"blk-{event.pk}-{int(parallel)}-{index}",
            client_recorded_at=timezone.now(),
        )


def parse_utc(text: str) -> datetime:
    assert text.endswith("Z"), text
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def all_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from all_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_keys(item)


class TestRounding:

    @pytest.mark.parametrize(
        "value,expected",
        [
            (62.5, 63),
            (92.5, 93),
            (-22.5, -23),
            (8.4, 8),
            (-0.4, 0),
            (0.925 * 100, 93),
            # 이진 표현으로 22.499999999999996 이 된다. 경계를 넘기면 안 된다.
            ((0.6 - 0.375) * 100, 23),
        ],
    )
    def test_half_up_matches_the_app(self, value, expected):
        """파이썬 round() 는 은행가 반올림이다(62.5 → 62). 앱과 1 씩 어긋난다."""
        assert services.half_up(value) == expected

    @pytest.mark.parametrize("slack,expected", [(-0.4, 1), (-0.5, 1), (-1.5, 2), (-10.0, 10)])
    def test_late_minutes_are_at_least_one(self, slack, expected):
        assert services.late_minutes(slack) == expected


class TestOutcomeRows:

    def test_late_morning_row_matches_plan_and_observations(self, user, place):
        """설계 예시(화요일 09:00 자료구조, 10분 지각)를 그대로 재현한다."""
        monday = monday_weeks_ago(3)
        event = plan_event(user, place, monday, day=1, probability=90)
        trip(event, depart=-45, arrive=10)  # 8:15 출발 · 9:10 도착
        record_blocks(user, event, 20.0, 14.0)
        record_blocks(user, event, 30.0, parallel=True)  # 병렬은 빼서 34분

        row = services.weekly(user, anchor=monday.date())["outcomes"][0]

        assert row["event"] == event.pk
        assert row["title"] == "자료구조"
        assert parse_utc(row["start_at"]) == event.start_at
        assert row["date"] == (monday + timedelta(days=1)).date().isoformat()
        assert row["weekday"] == 1
        assert row["result"] == services.RESULT_LATE
        assert row["slack_minutes"] == pytest.approx(-10.0)
        assert row["on_time_probability"] == 90
        assert row["tau"] == pytest.approx(0.9)
        assert row["tau_bucket_lower"] == pytest.approx(0.9)
        assert row["prep_applies"] is True
        assert row["alarm_on"] is True

        planned = row["planned"]
        assert parse_utc(planned["alarm_at"]) == at(event, -80)
        assert parse_utc(planned["depart_by"]) == at(event, -52)
        assert parse_utc(planned["arrive_at"]) == at(event, -10)
        assert planned["prep_minutes"] == 28
        assert planned["travel_minutes"] == 42
        assert planned["buffer_minutes"] == 10

        actual = row["actual"]
        assert parse_utc(actual["depart_at"]) == at(event, -45)
        assert parse_utc(actual["arrive_at"]) == at(event, 10)
        assert actual["prep_minutes"] == pytest.approx(34.0)
        assert actual["travel_minutes"] == pytest.approx(55.0)

        assert row["deviation"] == {
            "prep_over": pytest.approx(6.0),
            "depart_late": pytest.approx(7.0),
            "travel_over": pytest.approx(13.0),
            # 알람 기록이 없으면 늦은 기상은 재지 않았다(None). 0 이 아니다.
            "wake_late": None,
        }
        assert row["cause"] == "travel_over"
        assert row["unmeasured"] == []

    def test_on_time_and_unobserved_rows(self, user, place):
        monday = monday_weeks_ago(3)
        seen = plan_event(user, place, monday, day=0)
        trip(seen, arrive=-12)
        unseen = plan_event(user, place, monday, day=2)

        rows = {
            r["event"]: r for r in services.weekly(user, anchor=monday.date())["outcomes"]
        }
        assert rows[seen.pk]["result"] == services.RESULT_ON_TIME
        assert rows[seen.pk]["slack_minutes"] == pytest.approx(12.0)
        assert rows[seen.pk]["cause"] is None
        assert rows[seen.pk]["unmeasured"] == []
        # 출발 관측이 없으면 이동 시간을 재지 않는다. 0 이 아니다.
        assert rows[seen.pk]["actual"]["travel_minutes"] is None
        assert rows[seen.pk]["actual"]["depart_at"] is None

        assert rows[unseen.pk]["result"] == services.RESULT_UNOBSERVED
        assert rows[unseen.pk]["slack_minutes"] is None
        assert set(rows[unseen.pk]["deviation"].values()) == {None}

    def test_rows_follow_start_order_and_hold_nulls_without_a_plan(self, user, place):
        monday = monday_weeks_ago(3)
        later = plan_event(user, place, monday, day=0, hour=15)
        earlier = Event.objects.create(
            user=user, title="계획 없음", start_at=monday + timedelta(hours=9), place=place
        )

        rows = services.weekly(user, anchor=monday.date())["outcomes"]
        assert [r["event"] for r in rows] == [earlier.pk, later.pk]
        assert set(rows[0]["planned"]) == {
            "alarm_at", "depart_by", "arrive_at", "prep_minutes", "travel_minutes",
            "buffer_minutes",
        }
        assert set(rows[0]["planned"].values()) == {None}
        assert rows[0]["prep_applies"] is None
        assert rows[0]["tau"] is None
        assert rows[0]["tau_bucket_lower"] is None
        assert rows[0]["on_time_probability"] is None
        assert rows[0]["alarm_on"] is False

    def test_not_from_home_prep_is_not_counted_as_unmeasured(self, user, place):
        """준비가 해당 없는 일정은 준비를 "측정 못 함" 으로 세지 않는다.

        전부 측정했고 초과가 없으면 `plan_too_tight` 여야 한다. 준비를 측정 못 함으로
        세면 `unknown` 이 되고, 화면이 숨긴 준비를 "측정 안 됨" 으로 적는다.
        """
        monday = monday_weeks_ago(3)
        event = plan_event(
            user, place, monday, day=1, prep=0, travel=20, buffer_minutes=0,
            prep_source=PREP_SOURCE_NOT_FROM_HOME,
        )
        record_blocks(user, event, 25.0)  # 기록이 있어도 준비를 재지 않는다
        trip(event, depart=-21, arrive=-2)  # 1분 일찍 나서 1분 빨리 도착
        # 계획을 세운 뒤 일정이 5분 당겨졌다 → 계획대로 움직였는데 3분 늦음.
        event.start_at -= timedelta(minutes=5)
        event.save()

        report = services.weekly(user, anchor=monday.date())
        row = report["outcomes"][0]
        assert row["prep_applies"] is False
        assert row["deviation"]["prep_over"] is None
        assert row["actual"]["prep_minutes"] == pytest.approx(25.0)
        assert row["result"] == services.RESULT_LATE
        assert row["cause"] == "plan_too_tight"
        assert row["unmeasured"] == []
        assert report["primary_counts"] == {"plan_too_tight": 1}

    def test_lateness_under_a_minute_is_one_minute(self, user, place):
        """여유 −0.4분을 반올림하면 "0분 늦음" 이 된다. 지각은 최소 1분이다."""
        monday = monday_weeks_ago(3)
        event = plan_event(user, place, monday, day=0)
        observe(event, TripObservation.Kind.ARRIVE, event.start_at + timedelta(seconds=24))

        report = services.weekly(user, anchor=monday.date())
        assert report["outcomes"][0]["slack_minutes"] == pytest.approx(-0.4)
        assert report["outcomes"][0]["result"] == services.RESULT_LATE
        assert report["late_causes"][0]["late_minutes"] == 1

    def test_alarm_on_follows_the_first_alarm_rule(self, user, place):
        """출발·도착은 알람을 해제할 때만 기록된다. 그래서 알람 여부를 함께 내린다."""
        monday = monday_weeks_ago(3)
        first = plan_event(user, place, monday, day=0, hour=9)
        second = plan_event(user, place, monday, day=0, hour=14)
        forced = plan_event(user, place, monday, day=0, hour=18, alarm_enabled=True)
        off = plan_event(user, place, monday, day=1, alarm_enabled=False)

        rows = {
            r["event"]: r["alarm_on"]
            for r in services.weekly(user, anchor=monday.date())["outcomes"]
        }
        assert rows == {first.pk: True, second.pk: False, forced.pk: True, off.pk: False}

    def test_alarm_on_is_unknown_when_rules_cannot_be_read(self, user, place):
        """프로필이 없는 오래된 계정. 리포트는 막히지 않고 알람 여부만 모른다(null)."""
        monday = monday_weeks_ago(3)
        plan_event(user, place, monday, day=0)
        user.profile.delete()
        fresh = type(user).objects.get(pk=user.pk)

        row = services.weekly(fresh, anchor=monday.date())["outcomes"][0]
        assert row["alarm_on"] is None


class TestWeeklyAggregates:

    def test_deviation_mean_sd_and_count(self, user, place):
        monday = monday_weeks_ago(3)
        a = plan_event(user, place, monday, day=0, travel=20)
        trip(a, depart=-30, arrive=-7)  # 제때 나섬, 이동 23분 → +3
        record_blocks(user, a, 31.0)  # 준비 +3 (1건뿐)
        b = plan_event(user, place, monday, day=1, travel=20)
        trip(b, depart=-28, arrive=-1)  # 2분 늦게 나섬, 이동 27분 → +7
        c = plan_event(user, place, monday, day=2, travel=20)
        trip(c, arrive=-5)  # 출발 기록 없음 → 출발·이동 못 잼

        deviation = services.weekly(user, anchor=monday.date())["deviation"]
        assert deviation["travel_over"] == {"count": 2, "mean_minutes": 5.0, "sd_minutes": 2.0}
        assert deviation["depart_late"] == {"count": 2, "mean_minutes": 1.0, "sd_minutes": 1.0}
        # 1건이면 표준편차를 내지 않는다 — 편차 0 은 "모른다" 가 아니다.
        assert deviation["prep_over"] == {"count": 1, "mean_minutes": 3.0, "sd_minutes": None}

    def test_empty_week_has_no_deviation_values(self, user):
        deviation = services.weekly(user, anchor=monday_weeks_ago(3).date())["deviation"]
        for key in ("prep_over", "depart_late", "travel_over"):
            assert deviation[key] == {"count": 0, "mean_minutes": None, "sd_minutes": None}

    def test_target_rate_and_met(self, user, place):
        monday = monday_weeks_ago(3)
        for day, tau in enumerate((0.90, 0.90, 0.95)):
            trip(plan_event(user, place, monday, day=day, tau=tau), arrive=-5)

        report = services.weekly(user, anchor=monday.date())
        assert report["target_rate"] == pytest.approx(0.9167)
        assert report["target_met"] is True  # 100% >= 92%

    def test_target_missed(self, user, place):
        monday = monday_weeks_ago(3)
        for day in range(4):
            trip(plan_event(user, place, monday, day=day), arrive=-5 if day else 5)

        report = services.weekly(user, anchor=monday.date())
        assert report["on_time_rate"] == pytest.approx(0.75)
        assert report["target_met"] is False

    def test_target_is_not_judged_on_two_arrivals(self, user, place):
        monday = monday_weeks_ago(3)
        for day in range(2):
            trip(plan_event(user, place, monday, day=day), arrive=-5)

        report = services.weekly(user, anchor=monday.date())
        assert report["target_rate"] == pytest.approx(0.9)
        assert report["target_met"] is None

    def test_previous_week_counts_and_change(self, user, place):
        monday = monday_weeks_ago(3)
        prev = monday - timedelta(days=7)
        for day in range(3):
            trip(plan_event(user, place, monday, day=day), arrive=-5)
        for day in range(4):
            trip(plan_event(user, place, prev, day=day), arrive=-5 if day < 2 else 5)
        plan_event(user, place, prev, day=5)  # 도착 기록 없음

        assert services.weekly(user, anchor=monday.date())["previous_week"] == {
            "week_start": prev.date().isoformat(),
            "event_count": 5,
            "arrived_count": 4,
            "on_time_count": 2,
            "on_time_rate": 0.5,
            "on_time_rate_change_pp": 50,
        }

    def test_change_needs_three_arrivals_in_both_weeks(self, user, place):
        monday = monday_weeks_ago(3)
        prev = monday - timedelta(days=7)
        for day in range(3):
            trip(plan_event(user, place, monday, day=day), arrive=-5)
        for day in range(2):
            trip(plan_event(user, place, prev, day=day), arrive=-5)

        previous = services.weekly(user, anchor=monday.date())["previous_week"]
        assert previous["on_time_rate"] == 1.0
        assert previous["on_time_rate_change_pp"] is None

    def test_previous_week_is_null_without_events(self, user):
        assert services.weekly(user, anchor=monday_weeks_ago(3).date())["previous_week"] is None

    def test_week_complete_and_has_next_week(self, user):
        last = services.weekly(user)
        current = services.weekly(user, anchor=timezone.localdate())
        assert last["week_complete"] is True
        assert last["has_next_week"] is True
        assert current["week_complete"] is False
        assert current["has_next_week"] is False
        # 정의상 같은 값이다. 화면이 쓰는 곳이 달라 이름만 나눴다.
        for report in (last, current):
            assert report["week_complete"] == report["has_next_week"]

    def test_learning_counts_the_sources_plans_used(self, user, place):
        monday = monday_weeks_ago(3)
        plan_event(
            user, place, monday, day=0, prep_source="observed",
            travel_source="kakao_transit+observed_route",
        )
        plan_event(
            user, place, monday, day=1, prep_source="declared_range",
            travel_source="kakao_walk+observed_global",
        )
        plan_event(user, place, monday, day=2, prep_source="onboarding")
        failed = Event.objects.create(
            user=user, title="장소 없음", start_at=monday + timedelta(days=3, hours=9)
        )
        AlarmPlan.objects.create(user=user, event=failed, status=AlarmPlan.Status.NO_PLACE)

        assert services.weekly(user, anchor=monday.date())["learning"] == {
            "plan_count": 3,
            "prep_from_records": 1,
            "travel_from_records": 2,
        }

    def test_weekly_calibration_counts_only_that_week(self, user, place):
        """과거 주의 캘리브레이션에 그 뒤 주의 일정이 섞이면 안 된다(결함 회귀).

        예전에는 끝이 "지금" 이라 그 뒤의 모든 일정이 이 주 캘리브레이션에 들어갔다.
        """
        monday = monday_weeks_ago(3)
        trip(plan_event(user, place, monday, day=0), arrive=-5)
        trip(plan_event(user, place, monday + timedelta(days=7), day=0), arrive=5)

        calibration = services.weekly(user, anchor=monday.date())["calibration"]
        assert calibration["scored_count"] == 1
        assert calibration["buckets"][0]["on_time"] == 1

    def test_next_monday_midnight_belongs_to_the_next_week_only(self, user, place):
        monday = monday_weeks_ago(3)
        plan_event(user, place, monday, day=7, hour=0)

        assert services.weekly(user, anchor=monday.date())["event_count"] == 0
        next_week = services.weekly(user, anchor=(monday + timedelta(days=7)).date())
        assert next_week["event_count"] == 1


@pytest.mark.integration
class TestWeeklyApiPhaseB:

    def test_summary_is_a_template_without_a_key(self, client, user, place):
        res = client.get("/api/reports/weekly")
        assert res.status_code == 200
        assert res.data["summary_source"] == "template"
        assert res.data["summary"].strip()
        for key in (
            "week_complete",
            "has_next_week",
            "target_rate",
            "target_met",
            "previous_week",
            "deviation",
            "learning",
            "outcomes",
        ):
            assert key in res.data, key

    def test_response_carries_no_coordinates_or_addresses(self, client, user, place):
        """N19. 좌표·장소·주소는 리포트 응답 어디에도 없다."""
        monday = monday_weeks_ago(1)
        event = plan_event(user, place, monday, day=1)
        trip(event, depart=-50, arrive=5)

        res = client.get(f"/api/reports/weekly?week={monday.date().isoformat()}")
        assert res.status_code == 200
        assert res.data["outcomes"], "일정이 응답에 있어야 검사가 의미 있다"
        keys = set(all_keys(res.data))
        assert not keys & {
            "lat", "lng", "address", "place", "origin_lat", "origin_lng",
            "home_lat", "home_lng", "accuracy_m", "distance_m",
        }
        body = json.dumps(res.data, ensure_ascii=False)
        assert "관악로 1" not in body
        assert "서울대" not in body


# ---------------------------------------------------------------------------
# 깨는 모습(R3-6) — Partly AI-generated (Claude)
# ---------------------------------------------------------------------------


class TestWakeStats:
    def log(self, user, kind, at, *, alarm_at, event=None, n=[0]):
        from apps.observations.models import AlarmLog

        n[0] += 1
        return AlarmLog.objects.create(
            user=user, event=event, kind=kind, occurred_at=at, alarm_at=alarm_at,
            client_uuid=f"w-{n[0]}",
        )

    def test_null_without_alarms(self, user):
        start, end = services.week_bounds()
        assert services.wake_stats(user, start, end) is None

    def test_counts_snoozes_and_wake_time(self, user, other):
        from apps.observations.models import AlarmLog

        start, end = services.week_bounds()
        monday = start + timedelta(hours=7)  # 월 07:00
        tuesday = monday + timedelta(days=1)

        # 월: 울림 → 미루기 → 다시 울림 → 끄기(10분 뒤). 같은 알람이다.
        self.log(user, AlarmLog.Kind.FIRED, monday, alarm_at=monday)
        self.log(user, AlarmLog.Kind.SNOOZED, monday + timedelta(minutes=1), alarm_at=monday)
        self.log(user, AlarmLog.Kind.FIRED, monday + timedelta(minutes=6), alarm_at=monday)
        self.log(user, AlarmLog.Kind.DISMISSED, monday + timedelta(minutes=10), alarm_at=monday)
        # 화: 울림 → 2분 뒤 끄기.
        self.log(user, AlarmLog.Kind.FIRED, tuesday, alarm_at=tuesday)
        self.log(user, AlarmLog.Kind.DISMISSED, tuesday + timedelta(minutes=2), alarm_at=tuesday)
        # 울림 없는 끄기, 지난주 울림, 남의 기록은 세지 않는다.
        self.log(user, AlarmLog.Kind.DISMISSED, tuesday + timedelta(hours=3), alarm_at=None)
        self.log(user, AlarmLog.Kind.FIRED, start - timedelta(days=1), alarm_at=start - timedelta(days=1))
        self.log(other, AlarmLog.Kind.FIRED, monday, alarm_at=monday)

        wake = services.wake_stats(user, start, end)

        assert wake["alarms_fired"] == 2
        assert wake["snooze_count"] == 1
        assert wake["snoozed_alarms"] == 1
        assert wake["wake_seconds_median"] == 360  # (600 + 120) / 2
        assert len(wake["by_weekday"]) == 7
        assert wake["by_weekday"][0] == {
            "weekday": 0, "fired": 1, "snooze_count": 1, "wake_seconds_median": 600,
        }
        assert wake["by_weekday"][1]["wake_seconds_median"] == 120
        assert wake["by_weekday"][2] == {
            "weekday": 2, "fired": 0, "snooze_count": 0, "wake_seconds_median": None,
        }

    def test_weekly_carries_the_block(self, user):
        report = services.weekly(user)
        assert "wake" in report and report["wake"] is None
