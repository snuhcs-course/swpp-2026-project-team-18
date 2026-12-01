"""알람 계산 전체 배선 테스트.

카카오 경로 호출은 모킹한다. 테스트 설정에서 키가 비어 있어 실제로 부르면
`degraded` 로 떨어지고, 부를 수 있더라도 무료 쿼터를 테스트가 먹으면 안 된다.

**가장 중요한 확인은 회귀가 없다는 것이다.** 블록도 경로 보정도 없는 계정은
분포 엔진을 붙인 뒤에도 **전과 똑같은 알람**을 받아야 한다. 변동성을 모르는데
τ 를 반영하면 없는 근거로 사용자의 잠을 빼앗는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from apps.events.models import Event, EventTag, Place
from apps.planning import services
from apps.planning.models import AlarmPlan
from apps.routines.models import RoutineBlock

KST = timezone(timedelta(hours=9))
pytestmark = pytest.mark.django_db


ROUTE = {
    "minutes": 20,
    "mode": "transit",
    "source": "kakao",
    "summary": "2호선 → 5513 · 20분",
    "key": "transit:2호선>5513",
    "detail": "2호선 → 5513",
}


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(
        email="plan@example.com", password="test12345", nickname="계획"
    )
    p = u.profile
    p.home_lat, p.home_lng, p.home_label = 37.4842, 126.9297, "신림역"
    p.onboarding_prep_min = 30
    p.save()
    return u


@pytest.fixture
def place():
    return Place.objects.create(name="관악캠퍼스", lat=37.4601, lng=126.9520)


@pytest.fixture
def stub_route(monkeypatch):
    """카카오 경로 조회를 고정값으로 바꾼다."""

    def _best(**kwargs):
        return dict(ROUTE), False

    def _resolve(key, **kwargs):
        return dict(ROUTE, key=key), False

    monkeypatch.setattr(services.clients, "best_route", _best)
    monkeypatch.setattr(services.clients, "resolve_route", _resolve)
    return ROUTE


def make_event(user, place, **kw):
    kw.setdefault("title", "수업")
    kw.setdefault("start_at", datetime(2026, 9, 21, 9, 0, tzinfo=KST))
    return Event.objects.create(user=user, place=place, **kw)


def make_block(user, name, lo, hi, *, order=0, parallel=False):
    return RoutineBlock.objects.create(
        user=user, name=name, default_min_minutes=lo, default_max_minutes=hi,
        order=order, parallelizable=parallel,
    )


class TestNoDataRegression:
    """블록도 보정도 없으면 1단계와 동일하게 동작해야 한다."""

    def test_matches_the_old_fixed_rule(self, user, place, stub_route):
        event = make_event(user, place)
        plan = services.compute_and_store(event)

        assert plan.status == AlarmPlan.Status.OK
        assert plan.prep_minutes == 30      # 온보딩 값
        assert plan.travel_minutes == 20    # 카카오 실측
        assert plan.buffer_minutes == 5     # 고정
        # 09:00 − 5 − 20 − 30 = 08:05
        assert plan.alarm_at == datetime(2026, 9, 21, 8, 5, tzinfo=KST)
        assert plan.depart_by == datetime(2026, 9, 21, 8, 35, tzinfo=KST)
        assert plan.arrive_at == datetime(2026, 9, 21, 8, 55, tzinfo=KST)

    def test_probability_stays_null(self, user, place, stub_route):
        plan = services.compute_and_store(make_event(user, place))
        assert plan.on_time_probability is None
        assert plan.confidence_basis == "point_estimate"

    def test_tau_does_not_move_the_alarm(self, user, place, stub_route):
        """변동성을 모르면 τ 를 올려도 알람이 안 변한다."""
        low = make_event(user, place, tau_override=0.55)
        high = make_event(user, place, tau_override=0.99,
                          start_at=datetime(2026, 9, 22, 9, 0, tzinfo=KST))
        p_low = services.compute_and_store(low)
        p_high = services.compute_and_store(high)
        assert p_low.prep_minutes == p_high.prep_minutes
        assert p_low.travel_minutes == p_high.travel_minutes

    def test_breakdown_is_empty_without_blocks(self, user, place, stub_route):
        plan = services.compute_and_store(make_event(user, place))
        assert plan.prep_breakdown == []
        assert plan.prep_source == "onboarding"


class TestWithBlocks:
    def test_blocks_replace_the_onboarding_value(self, user, place, stub_route):
        make_block(user, "세수", 8, 12, order=1)   # 평균 10
        make_block(user, "옷", 13, 17, order=2)    # 평균 15
        plan = services.compute_and_store(make_event(user, place))
        # 합성 τ 분위수라 평균 25 보다 크다. 온보딩 30 과는 무관하다.
        assert plan.prep_source == "declared_range"
        assert 25 <= plan.prep_minutes <= 32

    def test_tau_now_moves_the_alarm(self, user, place, stub_route):
        """블록 범위가 변동성을 주므로 τ 가 의미를 갖는다."""
        make_block(user, "샤워", 10, 30, order=1)  # 넓은 범위 → sd 5
        low = make_event(user, place, tau_override=0.55)
        high = make_event(user, place, tau_override=0.99,
                          start_at=datetime(2026, 9, 22, 9, 0, tzinfo=KST))
        p_low = services.compute_and_store(low)
        p_high = services.compute_and_store(high)
        assert p_high.prep_minutes > p_low.prep_minutes

    def test_probability_when_only_prep_variance_is_known(
        self, user, place, stub_route
    ):
        """11-20 결정(BE-H3c): 준비만 변동성이 있어도 확률을 낸다. 이동은 예상값에 고정되고,
        그 사실은 `confidence_basis` 에 남는다. 소수 값도 함께 저장한다(BE-P100).
        """
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place))
        assert plan.on_time_probability is not None
        assert plan.on_time_probability_precise is not None
        assert plan.on_time_probability == round(plan.on_time_probability_precise) or (
            plan.on_time_probability == 99
        )
        assert plan.confidence_basis == "travel_variance_unknown"

    def test_breakdown_is_saved(self, user, place, stub_route):
        make_block(user, "샤워", 12, 18, order=1)
        make_block(user, "옷", 4, 6, order=2)
        plan = services.compute_and_store(make_event(user, place))
        names = [row["name"] for row in plan.prep_breakdown]
        assert names == ["샤워", "옷"]
        assert plan.prep_breakdown[0]["declared_min"] == 12

    def test_excluded_block_does_not_count(self, user, place, stub_route):
        from apps.routines.models import EventBlockSelection

        keep = make_block(user, "유지", 9, 11, order=1)
        drop = make_block(user, "제외", 29, 31, order=2)
        event = make_event(user, place)
        EventBlockSelection.objects.create(event=event, block=drop, checked=False)
        assert keep.pk

        plan = services.compute_and_store(event)
        assert len(plan.prep_breakdown) == 1
        assert plan.prep_breakdown[0]["name"] == "유지"


class TestWithFullVariance:
    """준비·이동 모두 변동성이 있을 때 확률이 나온다."""

    @pytest.fixture
    def correction(self):
        from apps.routing.models import GLOBAL_SIGNATURE, RouteCorrection

        return RouteCorrection.objects.create(
            route_signature=GLOBAL_SIGNATURE, mode="", hour_bucket=-1,
            weekday_type=RouteCorrection.WeekdayType.ANY,
            factor=1.05, sd_minutes=5.0, sample_count=60,
        )

    def test_probability_appears(self, user, place, stub_route, correction):
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place))
        assert plan.on_time_probability is not None
        assert plan.confidence_basis == "observed"
        # 버퍼가 τ 위로 확신도를 더 사주므로 τ 보다 크다.
        assert plan.on_time_probability > 90

    def test_travel_source_records_the_correction(
        self, user, place, stub_route, correction
    ):
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place))
        assert "observed_global" in plan.travel_source

    def test_correction_factor_is_applied_to_travel(
        self, user, place, stub_route, correction
    ):
        """factor 1.05 → 20분이 21분 근처가 된다."""
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place))
        assert plan.travel_minutes >= 21

    def test_breakdown_sums_to_the_alarm_gap(
        self, user, place, stub_route, correction
    ):
        """화면에 셋을 나란히 보여주므로 합이 알람~시작 간격과 맞아야 한다."""
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place))
        gap = (plan.event.start_at - plan.alarm_at).total_seconds() / 60
        assert (
            plan.prep_minutes + plan.travel_minutes + plan.buffer_minutes
            == pytest.approx(gap)
        )


class TestTravelSampleCount:
    @pytest.mark.integration
    @pytest.mark.parametrize("specific,global_,expected", [(0, 0, 0), (7, 0, 7), (0, 40, 40), (7, 40, 47)])
    def test_api_exposes_the_count_actually_used(self, user, place, stub_route, specific, global_, expected):
        from rest_framework.test import APIClient
        from apps.routing.models import GLOBAL_SIGNATURE, RouteCorrection

        for signature, count in [(ROUTE["key"], specific), (GLOBAL_SIGNATURE, global_)]:
            if count:
                RouteCorrection.objects.create(route_signature=signature, sample_count=count)
        event = make_event(user, place)
        services.compute_and_store(event)
        client = APIClient()
        client.force_authenticate(user)
        response = client.get(f"/api/events/{event.pk}")
        assert response.status_code == 200
        assert response.json()["alarm_plan"]["travel_sample_count"] == expected

    @pytest.mark.parametrize("failed", [False, True])
    def test_recompute_clears_stale_counts(self, user, place, stub_route, monkeypatch, failed):
        from apps.routing.models import RouteCorrection

        correction = RouteCorrection.objects.create(route_signature=ROUTE["key"], sample_count=7)
        event = make_event(user, place)
        assert services.compute_and_store(event).travel_sample_count == 7
        correction.delete()
        if failed:
            monkeypatch.setattr(services.clients, "best_route", lambda **kw: (None, True))
        plan = services.compute_and_store(event)
        plan.refresh_from_db()
        assert plan.travel_sample_count == 0
        assert plan.status == (AlarmPlan.Status.ROUTE_FAILED if failed else AlarmPlan.Status.OK)

    def test_history_keeps_count_changes_without_duplicating_identical_recomputes(self, user, place, stub_route):
        from apps.routing.models import RouteCorrection

        correction = RouteCorrection.objects.create(route_signature=ROUTE["key"], sample_count=7)
        event = make_event(user, place)
        old_alarm = services.compute_and_store(event).alarm_at
        correction.sample_count = 8
        correction.save()
        assert services.compute_and_store(event).alarm_at == old_alarm
        services.compute_and_store(event)
        assert list(event.plan_revisions.order_by("id").values_list("travel_sample_count", flat=True)) == [7, 8]


class TestFailureStates:
    # Partly AI-generated (Claude)
    def test_status_labels_are_friendly_and_cover_every_status(self):
        """BE-R1 T-7. 앱이 `status_label` 을 그대로 보인다. 메모체("집 위치 미설정")가 아니라
        해요체이고, 모든 상태에 문구가 있다. 상태 코드는 그대로다."""
        assert set(AlarmPlan.STATUS_LABELS) == set(AlarmPlan.Status)
        assert [s.value for s in AlarmPlan.Status] == ["ok", "no_home", "no_place", "route_failed"]
        for status, label in AlarmPlan.STATUS_LABELS.items():
            assert label.endswith("요"), label
            assert AlarmPlan(status=status).status_label == label
        assert AlarmPlan(status="unknown").status_label == "unknown"

    def test_no_place(self, user, stub_route):
        event = Event.objects.create(
            user=user, title="장소 없음",
            start_at=datetime(2026, 9, 21, 9, 0, tzinfo=KST),
        )
        plan = services.compute_and_store(event)
        assert plan.status == AlarmPlan.Status.NO_PLACE
        assert plan.alarm_at is None
        assert plan.on_time_probability is None

    def test_no_origin(self, django_user_model, place, stub_route):
        u = django_user_model.objects.create_user(
            email="nohome@example.com", password="test12345", nickname="집없음"
        )
        event = make_event(u, place)
        plan = services.compute_and_store(event)
        assert plan.status == AlarmPlan.Status.NO_HOME

    def test_event_origin_works_without_a_home(
        self, django_user_model, place, stub_route
    ):
        """일정에 출발지가 있으면 집이 없어도 계산된다."""
        u = django_user_model.objects.create_user(
            email="origin@example.com", password="test12345", nickname="출발지"
        )
        event = make_event(u, place, origin_lat=37.5, origin_lng=127.0,
                          origin_label="회사")
        plan = services.compute_and_store(event)
        assert plan.status == AlarmPlan.Status.OK

    def test_route_failure(self, user, place, monkeypatch):
        monkeypatch.setattr(
            services.clients, "best_route", lambda **kw: (None, True)
        )
        plan = services.compute_and_store(make_event(user, place))
        assert plan.status == AlarmPlan.Status.ROUTE_FAILED
        assert plan.alarm_at is None

    def test_failed_recompute_keeps_the_previous_alarm(self, user, place, stub_route, monkeypatch):
        """다시 계산의 경로 조회가 실패해도 맞던 알람은 그대로 남는다."""
        from apps.planning.models import PlanRevision

        event = make_event(user, place)
        ok = services.compute_and_store(event, trigger=PlanRevision.Trigger.CREATE)
        revisions = event.plan_revisions.count()

        monkeypatch.setattr(services.clients, "best_route", lambda **kw: (None, True))
        kept = services.compute_and_store(event, trigger=PlanRevision.Trigger.RECOMPUTE)
        kept.refresh_from_db()

        assert kept.status == AlarmPlan.Status.OK
        assert kept.alarm_at == ok.alarm_at
        assert kept.route_key == ok.route_key
        # 계산하지 않았으므로 계산 시각과 이력이 그대로다.
        assert kept.computed_at == ok.computed_at
        assert event.plan_revisions.count() == revisions

    def test_failed_recompute_without_a_good_plan_still_fails(self, user, place, monkeypatch):
        """지킬 직전 알람이 없으면 실패를 그대로 알린다."""
        from apps.planning.models import PlanRevision

        monkeypatch.setattr(services.clients, "best_route", lambda **kw: (None, True))
        plan = services.compute_and_store(
            make_event(user, place), trigger=PlanRevision.Trigger.RECOMPUTE
        )
        assert plan.status == AlarmPlan.Status.ROUTE_FAILED
        assert plan.alarm_at is None

    def test_failed_update_still_clears_the_alarm(self, user, place, stub_route, monkeypatch):
        """수정은 입력이 바뀌었으므로 직전 알람이 더는 맞지 않는다."""
        from apps.planning.models import PlanRevision

        event = make_event(user, place)
        services.compute_and_store(event)
        monkeypatch.setattr(services.clients, "best_route", lambda **kw: (None, True))
        plan = services.compute_and_store(event, trigger=PlanRevision.Trigger.UPDATE)
        assert plan.status == AlarmPlan.Status.ROUTE_FAILED
        assert plan.alarm_at is None

    def test_recompute_clears_stale_values(self, user, place, stub_route):
        """성공했다가 실패하면 낡은 시각이 남지 않아야 한다."""
        event = make_event(user, place)
        ok = services.compute_and_store(event)
        assert ok.alarm_at is not None

        event.place = None
        event.save()
        again = services.compute_and_store(event)
        assert again.status == AlarmPlan.Status.NO_PLACE
        assert again.alarm_at is None
        assert again.prep_minutes is None
        assert again.on_time_probability is None
        assert again.prep_breakdown == []


class TestTauFromTag:
    """태그는 `events/0002_seed_event_tags` 마이그레이션이 시드한다.

    새로 만들지 않고 시드된 값을 쓴다 — 실제로 쓰이는 τ 를 검증해야 의미가 있다.
    시드값: class 0.90 / exam 0.99 / meetup 0.85.
    """

    def test_tag_default_tau_is_used(self, user, place, stub_route):
        tag = EventTag.objects.get(key="exam")
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(make_event(user, place, tag=tag))
        assert plan.tau_used == pytest.approx(tag.default_tau)
        assert tag.default_tau == pytest.approx(0.99)

    def test_exam_wakes_you_earlier_than_a_meetup(self, user, place, stub_route):
        """시험(τ 0.99)이 약속(τ 0.85)보다 알람을 앞당긴다. τ 의 목적이다."""
        exam = EventTag.objects.get(key="exam")
        meetup = EventTag.objects.get(key="meetup")
        make_block(user, "샤워", 10, 30, order=1)

        p_exam = services.compute_and_store(make_event(user, place, tag=exam))
        p_meet = services.compute_and_store(
            make_event(user, place, tag=meetup,
                       start_at=datetime(2026, 9, 22, 9, 0, tzinfo=KST))
        )
        assert p_exam.prep_minutes > p_meet.prep_minutes

    def test_tau_override_beats_the_tag(self, user, place, stub_route):
        meetup = EventTag.objects.get(key="meetup")  # 0.85
        make_block(user, "샤워", 10, 30, order=1)
        plan = services.compute_and_store(
            make_event(user, place, tag=meetup, tau_override=0.99)
        )
        assert plan.tau_used == pytest.approx(0.99)


class TestRecomputeForUser:
    def test_recomputes_future_events_only(self, user, place, stub_route):
        from django.utils import timezone as dj_tz

        past = make_event(user, place,
                          start_at=dj_tz.now() - timedelta(days=2))
        future = make_event(user, place,
                            start_at=dj_tz.now() + timedelta(days=2))
        count = services.recompute_for_user(user)
        assert count == 1
        assert AlarmPlan.objects.filter(event=future).exists()
        assert not AlarmPlan.objects.filter(event=past).exists()


# Partly AI-generated (Claude)
class TestLastDepartAt:
    """버퍼 없이 이동 예상만 뺀 마지막 출발 시각(알파 테스트 12-01). 앱이 이 시각에 다시 울린다."""

    def test_is_start_minus_expected_travel_without_buffer(self, user, place, stub_route):
        plan = services.compute_and_store(make_event(user, place))
        # 09:00 − 이동 20분. 버퍼 5분과 준비 30분은 빼지 않는다.
        assert plan.last_depart_at == datetime(2026, 9, 21, 8, 40, tzinfo=KST)
        assert plan.depart_by == plan.last_depart_at - timedelta(minutes=5)

    def test_uses_the_corrected_mean_not_the_tau_quantile(self, user, place, stub_route):
        from apps.routing.models import GLOBAL_SIGNATURE, RouteCorrection

        RouteCorrection.objects.create(
            route_signature=GLOBAL_SIGNATURE, mode="", hour_bucket=-1,
            weekday_type=RouteCorrection.WeekdayType.ANY,
            factor=1.05, sd_minutes=5.0, sample_count=60,
        )
        make_block(user, "샤워", 10, 30, order=1)
        event = make_event(user, place, tau_override=0.95)
        plan = services.compute_and_store(event)
        # 평균 20 × 1.05 = 21분(부동소수 오차로 22분이 되지 않는다). τ 0.95 의 이동 몫보다 짧다.
        assert plan.last_depart_at == event.start_at - timedelta(minutes=21)
        assert plan.travel_minutes > 21
        assert plan.depart_by < plan.last_depart_at

    def test_rounds_partial_minutes_up(self, user, place, stub_route, monkeypatch):
        monkeypatch.setitem(stub_route, "minutes", 20.2)
        plan = services.compute_and_store(make_event(user, place))
        assert plan.last_depart_at == datetime(2026, 9, 21, 8, 39, tzinfo=KST)

    def test_event_without_a_prep_step_still_has_it(self, user, place, stub_route):
        event = make_event(user, place, origin_lat=37.5, origin_lng=127.0)
        plan = services.compute_and_store(event)
        assert plan.prep_source == "not_from_home"
        assert plan.last_depart_at == event.start_at - timedelta(minutes=20)

    @pytest.mark.integration
    def test_moving_the_start_moves_it(self, user, place, stub_route):
        from django.utils import timezone as dj_tz
        from rest_framework.test import APIClient

        start = (dj_tz.now() + timedelta(days=2)).replace(second=0, microsecond=0)
        event = make_event(user, place, start_at=start)
        services.compute_and_store(event, trigger="create")
        client = APIClient()
        client.force_authenticate(user)
        later = start + timedelta(hours=1)

        res = client.patch(f"/api/events/{event.pk}", {"start_at": later.isoformat()}, format="json")

        assert res.status_code == 200, res.content
        moved = datetime.fromisoformat(res.json()["alarm_plan"]["last_depart_at"])
        assert moved == later - timedelta(minutes=20)

    def test_is_null_when_the_plan_cannot_be_computed(self, user, stub_route):
        event = Event.objects.create(
            user=user, title="장소 없음", start_at=datetime(2026, 9, 21, 9, 0, tzinfo=KST),
        )
        assert services.compute_and_store(event).last_depart_at is None

    def test_event_response_carries_it(self, user, place, stub_route):
        from apps.events.serializers import AlarmPlanSerializer

        plan = services.compute_and_store(make_event(user, place))
        data = AlarmPlanSerializer(plan).data
        assert datetime.fromisoformat(data["last_depart_at"]) == plan.last_depart_at

    def test_learning_refresh_fills_plans_made_before_the_field(self, user, place, stub_route):
        from django.utils import timezone as dj_tz

        from apps.planning import refresh
        from apps.planning.models import PlanRevision

        start = (dj_tz.now() + timedelta(days=2)).replace(second=0, microsecond=0)
        event = make_event(user, place, start_at=start)
        services.compute_and_store(event, trigger="create")
        AlarmPlan.objects.filter(event=event).update(last_depart_at=None)
        revisions = PlanRevision.objects.filter(event=event).count()

        refresh.refresh_upcoming(user, trigger=PlanRevision.Trigger.LEARNING)

        assert AlarmPlan.objects.get(event=event).last_depart_at == start - timedelta(minutes=20)
        # 결정값은 그대로라 이력은 늘지 않는다.
        assert PlanRevision.objects.filter(event=event).count() == revisions
