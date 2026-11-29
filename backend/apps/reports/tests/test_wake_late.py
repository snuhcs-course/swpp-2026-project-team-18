# Partly AI-generated (Claude)
"""늦은 기상(`wake_late`) 지각 원인 — US-16, P29.

순서 규칙(docs/iter5/late-causes.md)을 순수 계산으로 먼저 고정하고, 알람 기록에서 값을 재는
길(`_wake_delays`)과 주간 리포트·요약 입력까지 이어지는지 DB 로 본다.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.observations.models import AlarmLog
from apps.reports import services, summary
from apps.reports.services import LatenessCause

from .test_reports import (  # noqa: F401 - 픽스처(user, place, other)를 그대로 쓴다
    monday_weeks_ago,
    other,
    place,
    plan_event,
    record_blocks,
    trip,
    user,
)


def cause(late, **values) -> LatenessCause:
    return LatenessCause(event_id=1, late_minutes=late, **values)


class TestOrder:
    """주원인 순서. 값은 모두 분이다."""

    def test_wake_explains_lateness(self):
        # 12분 늦게 끄고, 출발은 12분 늦고, 이동은 계획대로, 8분 지각 → 기상
        c = cause(8, wake_late=12.0, depart_late=12.0, travel_over=0.0)
        assert c.wake_explains
        assert c.primary == "wake_late"
        assert c.label == "wake_late"

    def test_bigger_travel_overrun_wins(self):
        c = cause(8, wake_late=10.0, depart_late=10.0, travel_over=15.0)
        assert c.primary == "travel_over"

    def test_bigger_prep_overrun_wins(self):
        c = cause(8, wake_late=10.0, depart_late=22.0, prep_over=12.0)
        assert not c.wake_explains
        # 예전 규칙 그대로: 양수 중 가장 큰 것
        assert c.primary == "depart_late"

    def test_tie_with_prep_goes_to_wake(self):
        c = cause(8, wake_late=10.0, depart_late=20.0, prep_over=10.0)
        assert c.primary == "wake_late"

    def test_caught_up_after_waking_late_is_not_wake(self):
        """늦게 일어났어도 3분 늦게만 나섰다면 기상이 낼 수 있는 지각은 3분이다."""
        c = cause(8, wake_late=15.0, depart_late=3.0, travel_over=5.0)
        assert c.wake_share == 3.0
        assert c.primary == "travel_over"

    def test_left_on_time_is_not_wake(self):
        c = cause(4, wake_late=15.0, depart_late=-1.0, travel_over=0.0)
        assert c.wake_share == -1.0
        assert c.primary is None
        # 준비를 재지 못했으므로 "계획 여유 부족" 이 아니라 "모름" 이다.
        assert c.label == "unknown"

    def test_wake_alone_must_cover_the_lateness(self):
        c = cause(12, wake_late=6.0, depart_late=12.0, travel_over=0.0)
        assert not c.wake_explains
        assert c.primary == "depart_late"

    def test_short_dismiss_delay_is_ordinary_waking(self):
        c = cause(1, wake_late=1.5, depart_late=1.5, travel_over=0.0)
        assert services.WAKE_LATE_MIN_MINUTES == 2.0
        assert not c.wake_explains
        assert c.primary == "depart_late"

    def test_without_departure_wake_is_used_as_is(self):
        c = cause(6, wake_late=9.0)
        assert c.wake_share == 9.0
        assert c.label == "wake_late"
        # 기상으로 설명했어도 재지 못한 단계는 그대로 내린다(앱 안내가 쓴다).
        assert set(c.unmeasured) == {"prep_over", "travel_over", "depart_late"}

    def test_missing_alarm_log_is_not_unmeasured(self):
        """알람 기록이 없다고 전부 잰 지각을 unknown 으로 바꾸지 않는다."""
        c = cause(3, prep_over=0.0, travel_over=0.0, depart_late=0.0)
        assert c.unmeasured == []
        assert c.label == "plan_too_tight"
        assert c.as_dict()["wake_late"] is None


def log(user, event, kind, at, *, alarm_at=None, n=[0]):
    n[0] += 1
    return AlarmLog.objects.create(
        user=user, event=event, kind=kind, occurred_at=at, alarm_at=alarm_at,
        client_uuid=f"wl-{n[0]}",
    )


@pytest.mark.django_db
class TestWakeDelays:

    def test_snoozes_end_at_first_dismissal(self, user, place):
        event = plan_event(user, place, monday_weeks_ago(3))
        alarm = event.alarm_plan.alarm_at
        log(user, event, AlarmLog.Kind.FIRED, alarm, alarm_at=alarm)
        log(user, event, AlarmLog.Kind.SNOOZED, alarm + timedelta(minutes=1), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.FIRED, alarm + timedelta(minutes=6), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.DISMISSED, alarm + timedelta(minutes=9), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.DISMISSED, alarm + timedelta(minutes=30), alarm_at=alarm)

        assert services._wake_delays(user, [event.pk]) == {event.pk: 9.0}

    def test_uses_the_alarm_that_rang(self, user, place):
        """직접 정한 알람(계획보다 10분 늦음)이 울렸으면 그 시각이 기준이다."""
        event = plan_event(user, place, monday_weeks_ago(3))
        rang = event.alarm_plan.alarm_at + timedelta(minutes=10)
        log(user, event, AlarmLog.Kind.FIRED, rang, alarm_at=rang)
        log(user, event, AlarmLog.Kind.DISMISSED, rang + timedelta(minutes=3), alarm_at=rang)

        assert services._wake_delays(user, [event.pk]) == {event.pk: 3.0}

    def test_falls_back_to_fired_time(self, user, place):
        event = plan_event(user, place, monday_weeks_ago(3))
        fired = event.alarm_plan.alarm_at + timedelta(seconds=30)
        log(user, event, AlarmLog.Kind.FIRED, fired)
        log(user, event, AlarmLog.Kind.DISMISSED, fired + timedelta(minutes=4))

        assert services._wake_delays(user, [event.pk]) == {event.pk: 4.0}

    def test_no_fire_or_no_dismissal_means_unmeasured(self, user, other, place):
        monday = monday_weeks_ago(3)
        early_off = plan_event(user, place, monday, day=0)
        silenced = plan_event(user, place, monday, day=1)
        theirs = plan_event(other, place, monday, day=2)
        a = early_off.alarm_plan.alarm_at
        log(user, early_off, AlarmLog.Kind.DISMISSED, a - timedelta(hours=8))
        b = silenced.alarm_plan.alarm_at
        log(user, silenced, AlarmLog.Kind.FIRED, b, alarm_at=b)
        log(user, silenced, AlarmLog.Kind.SILENCED, b + timedelta(minutes=10), alarm_at=b)
        c = theirs.alarm_plan.alarm_at
        log(other, theirs, AlarmLog.Kind.FIRED, c, alarm_at=c)
        log(other, theirs, AlarmLog.Kind.DISMISSED, c + timedelta(minutes=20), alarm_at=c)

        assert services._wake_delays(user, [early_off.pk, silenced.pk, theirs.pk]) == {}


@pytest.mark.django_db
class TestWeeklyAndSummary:

    def late_wake_week(self, user, place):
        """09:00 시작 · 알람 7:40 · 출발마감 8:08 · 이동 42분 계획.

        알람을 12분 늦게 끄고(미루기 2번), 12분 늦게 나섰고, 이동은 3분 더 걸려 5분 지각.
        """
        monday = monday_weeks_ago(3)
        event = plan_event(user, place, monday)
        alarm = event.alarm_plan.alarm_at
        log(user, event, AlarmLog.Kind.FIRED, alarm, alarm_at=alarm)
        log(user, event, AlarmLog.Kind.SNOOZED, alarm + timedelta(minutes=1), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.FIRED, alarm + timedelta(minutes=6), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.SNOOZED, alarm + timedelta(minutes=7), alarm_at=alarm)
        log(user, event, AlarmLog.Kind.DISMISSED, alarm + timedelta(minutes=12), alarm_at=alarm)
        trip(event, depart=-40, arrive=5)
        for day, slack in ((1, -12), (2, -9)):
            trip(plan_event(user, place, monday, day=day), depart=-52, arrive=slack)
        return monday, event

    def test_weekly_row_and_cause(self, user, place):
        monday, event = self.late_wake_week(user, place)
        report = services.weekly(user, anchor=monday.date())

        row = next(r for r in report["outcomes"] if r["event"] == event.pk)
        assert row["result"] == services.RESULT_LATE
        assert row["deviation"]["wake_late"] == pytest.approx(12.0)
        assert row["deviation"]["depart_late"] == pytest.approx(12.0)
        assert row["deviation"]["travel_over"] == pytest.approx(3.0)
        assert row["cause"] == "wake_late"
        assert report["primary_counts"] == {"wake_late": 1}
        assert report["late_causes"][0]["wake_late"] == pytest.approx(12.0)
        assert report["late_causes"][0]["label"] == "wake_late"

    def test_lateness_causes_use_alarm_logs(self, user, place):
        _, event = self.late_wake_week(user, place)
        found = {c.event_id: c for c in services.lateness_causes(user)}
        assert found[event.pk].primary == "wake_late"

    def test_bigger_prep_overrun_stays_prep(self, user, place):
        """블록 기록상 준비가 20분 더 걸렸으면 기상(12분)이 아니라 준비다."""
        monday, event = self.late_wake_week(user, place)
        record_blocks(user, event, 48.0)  # 계획 준비 28분
        report = services.weekly(user, anchor=monday.date())
        row = next(r for r in report["outcomes"] if r["event"] == event.pk)
        assert row["deviation"]["prep_over"] == pytest.approx(20.0)
        assert row["cause"] == "prep_over"

    def test_summary_facts_name_the_cause(self, user, place):
        monday, _ = self.late_wake_week(user, place)
        facts = summary.build_facts(services.weekly(user, anchor=monday.date()))

        assert set(facts) == set(summary.FACT_KEYS)  # 새 키를 만들지 않는다
        assert facts["late_causes"] == {"늦은 기상": 1}
        assert facts["top_cause"] == "늦은 기상"
        assert facts["top_cause_count"] == 1
        assert facts["top_cause_mean_min"] == 12
        assert facts["suggestion"] == "알람을 미루는 횟수를 줄이거나 알람 시각을 앞당겨 보세요."

        text = summary.render_template(facts)
        assert "알람을 늦게 끄고 일어난 것 때문이었고" in text
        assert summary.check_text(text, facts) is None

    def test_tie_order_puts_wake_after_travel(self):
        assert summary.CAUSE_ORDER.index("travel_over") < summary.CAUSE_ORDER.index("wake_late")
        assert summary.CAUSE_ORDER.index("wake_late") < summary.CAUSE_ORDER.index("depart_late")
