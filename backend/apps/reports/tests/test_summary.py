# Partly AI-generated (Claude)
"""주간 줄글 요약 테스트. **키·네트워크 없이 돌고 진짜 LLM 을 부르지 않는다.**

성공 경로는 `fake_llm` 의 가짜 opener 로만 본다(conftest 가 진짜 opener 를 막는다).

지키는 것
    - 보내는 집계값에 제목·날짜·시각·id 가 없다          → N19
    - 템플릿은 규칙대로 문장을 만들고 검사를 통과한다     → 지어낸 숫자 없음
    - 검사가 지어낸 숫자·날짜·"학습"·URL 을 거절한다
    - 키가 없거나 실패·시간 초과·검사 실패면 템플릿이다  → 화면이 막히지 않음
    - 같은 수치면 다시 부르지 않고, 수치가 바뀌면 다시 만든다
    - 사용자당 하루 상한을 넘으면 부르지 않는다          → 학교 키 예산
"""

from __future__ import annotations

import io
import json
import re
import statistics
import urllib.error
from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events.models import Event, Place
from apps.observations.models import TripObservation
from apps.planning.models import AlarmPlan
from apps.reports import llm, summary
from apps.reports.management.commands.probe_report_summary import SAMPLE_FACTS
from apps.reports.models import LlmCall, WeeklySummary
from apps.reports.services import half_up, week_bounds

SECRET_TITLE = "비밀 회의"
EVENT_ID = 987654


# ---------------------------------------------------------------------------
# 합성 리포트 — services.weekly 응답과 같은 모양
# ---------------------------------------------------------------------------


def monday_iso(weeks_ago: int = 3) -> str:
    start, _ = week_bounds(timezone.localdate() - timedelta(weeks=weeks_ago))
    return start.date().isoformat()


def no_deviation() -> dict:
    return {"prep_over": None, "depart_late": None, "travel_over": None}


def row(result: str, slack: float | None, *, weekday: int = 0, cause=None, deviation=None,
        alarm_on: bool = True) -> dict:
    return {
        "event": EVENT_ID,
        "title": SECRET_TITLE,
        "start_at": "2026-10-05T00:00:00Z",
        "date": "2026-10-05",
        "weekday": weekday,
        "result": result,
        "slack_minutes": slack,
        "on_time_probability": 90,
        "tau": 0.9,
        "tau_bucket_lower": 0.9,
        "prep_applies": True,
        "alarm_on": alarm_on,
        "planned": {
            "alarm_at": "2026-10-04T22:40:00Z",
            "depart_by": "2026-10-04T23:08:00Z",
            "arrive_at": "2026-10-04T23:50:00Z",
            "prep_minutes": 28,
            "travel_minutes": 42,
            "buffer_minutes": 10,
        },
        "actual": {
            "depart_at": "2026-10-04T23:15:00Z",
            "arrive_at": "2026-10-05T00:10:00Z",
            "prep_minutes": 34.0,
            "travel_minutes": 55.0,
        },
        "deviation": deviation or no_deviation(),
        "cause": cause,
        "unmeasured": [],
    }


def on_time(slack: float, weekday: int = 0, **kw) -> dict:
    return row("on_time", slack, weekday=weekday, **kw)


def late(slack: float, cause: str, weekday: int = 0, deviation=None, **kw) -> dict:
    return row("late", slack, weekday=weekday, cause=cause, deviation=deviation, **kw)


def unseen(weekday: int = 0, **kw) -> dict:
    return row("unobserved", None, weekday=weekday, **kw)


def stat(count: int = 0, mean: float | None = None, sd: float | None = None) -> dict:
    return {"count": count, "mean_minutes": mean, "sd_minutes": sd}


def make_report(rows, *, week_complete=True, target_rate=0.9, previous=None, deviation=None,
                weeks_ago: int = 3) -> dict:
    arrived = [r for r in rows if r["result"] != "unobserved"]
    slacks = [r["slack_minutes"] for r in arrived]
    punctual = [r for r in arrived if r["result"] == "on_time"]
    rate = round(len(punctual) / len(arrived), 4) if arrived else None
    target = target_rate if arrived else None
    met = None
    if rate is not None and target is not None and len(arrived) >= 3:
        met = half_up(rate * 100) >= half_up(target * 100)
    return {
        "week_start": monday_iso(weeks_ago),
        "event_count": len(rows),
        "arrived_count": len(arrived),
        "unobserved_count": len(rows) - len(arrived),
        "on_time_count": len(punctual),
        "late_count": len(arrived) - len(punctual),
        "on_time_rate": rate,
        "median_slack_minutes": round(statistics.median(slacks), 1) if slacks else None,
        "tightest_slack_minutes": min(slacks) if slacks else None,
        "week_complete": week_complete,
        "has_next_week": week_complete,
        "target_rate": target,
        "target_met": met,
        "previous_week": previous,
        "deviation": deviation or {
            "prep_over": stat(), "depart_late": stat(), "travel_over": stat(),
        },
        "learning": {"plan_count": len(rows), "prep_from_records": 0, "travel_from_records": 0},
        "outcomes": rows,
    }


def example_report(**kw) -> dict:
    """설계 문서의 예시 주. 일정 7 · 도착 기록 6 · 정시 5 · 화요일 10분 지각, 지난주 3/5."""
    rows = [
        on_time(12.0, 0),
        on_time(15.0, 0),
        late(-10.0, "travel_over", 1,
             deviation={"prep_over": 6.0, "depart_late": 7.0, "travel_over": 13.0}),
        on_time(3.0, 2),
        on_time(9.0, 3),
        on_time(9.0, 3),
        unseen(4),
    ]
    previous = {
        "week_start": monday_iso(4), "event_count": 5, "arrived_count": 5,
        "on_time_count": 3, "on_time_rate": 0.6, "on_time_rate_change_pp": 23,
    }
    deviation = {
        "prep_over": stat(2, 4.0, 1.0),
        "depart_late": stat(5, 3.0, 2.0),
        "travel_over": stat(5, -1.0, 7.0),
    }
    return make_report(rows, previous=previous, deviation=deviation, **kw)


# 해요체 문장 끝(BE-R1). 템플릿은 "…했어요." 로만 끝낸다 — 문장 끝 뒤에 괄호 메모를 붙이지
# 않는다(T-5, "…걸렸어요(3번 기록)." 는 어색하다). LLM 문장 검사는 괄호를 받아 준다.
HAEYO_END = re.compile(r"요\.$")


EXAMPLE_TEXT = (
    "이 주 일정 7건 중 도착을 기록한 6번에서 5번 정시 도착해 정시율 83%로 목표 90%에 "
    "못 미쳤어요. 지각 1번은 이동이 계획보다 오래 걸린 것 때문이었고 화요일에 10분 늦었어요. "
    "지난주 60%보다 23%p 올랐어요. 이동이 계획보다 길어지는 날이 있었으니 다른 경로를 골라 "
    "보거나 몇 분 일찍 나서 보세요."
)


def text_for(report: dict) -> str:
    return summary.render_template(summary.build_facts(report))


# ---------------------------------------------------------------------------
# 집계값
# ---------------------------------------------------------------------------


class TestFacts:

    def test_keys_are_fixed(self):
        assert tuple(summary.build_facts(example_report())) == summary.FACT_KEYS

    def test_example_week(self):
        """설계 예시 그대로. 확인 명령의 표본(SAMPLE_FACTS)과도 같다."""
        assert summary.build_facts(example_report()) == SAMPLE_FACTS

    def test_no_titles_dates_times_or_ids(self):
        """N19. 보내는 값에 제목·날짜·시각·일정 id 가 없다."""
        dumped = json.dumps(summary.build_facts(example_report()), ensure_ascii=False)
        for secret in (SECRET_TITLE, "2026-10", "T00:", "22:40", "23:15", '"event"',
                       str(EVENT_ID), "start_at", "title"):
            assert secret not in dumped, secret

    def test_rounding_matches_the_app(self):
        """반올림은 절댓값 0.5 올림이다. 5/8 → 63%, 목표 0.925 → 93%, −22.5 → −23."""
        rows = [on_time(5.0, d) for d in range(5)] + [late(-3.0, "unknown", d) for d in range(3)]
        report = make_report(rows, target_rate=0.925, previous={
            "on_time_rate": 0.85, "on_time_rate_change_pp": -23,
        })
        facts = summary.build_facts(report)
        assert facts["on_time_pct"] == 63
        assert facts["target_pct"] == 93
        assert facts["prev_on_time_pct"] == 85
        assert facts["on_time_change_pp"] == -23

    def test_lateness_under_a_minute_counts_as_one(self):
        facts = summary.build_facts(make_report([late(-0.4, "unknown"), on_time(3.0, 1)]))
        assert facts["late_max_min"] == 1
        assert facts["tightest_slack_min"] == -1

    def test_top_cause_ties_prefer_travel(self):
        rows = [
            late(-5.0, "depart_late", 0, deviation={**no_deviation(), "depart_late": 4.0}),
            late(-6.0, "travel_over", 1, deviation={**no_deviation(), "travel_over": 9.0}),
        ]
        facts = summary.build_facts(make_report(rows))
        assert facts["late_causes"] == {"늦은 출발": 1, "이동 초과": 1}
        assert facts["top_cause"] == "이동 초과"
        assert facts["top_cause_count"] == 1
        assert facts["top_cause_mean_min"] == 9

    def test_unmeasured_causes_do_not_win(self):
        rows = [late(-5.0, "unknown", 0), late(-6.0, "unknown", 1),
                late(-2.0, "prep_over", 2, deviation={**no_deviation(), "prep_over": 3.0})]
        facts = summary.build_facts(make_report(rows))
        assert facts["top_cause"] == "준비 초과"
        assert facts["late_causes"] == {"원인 측정 못 함": 2, "준비 초과": 1}

    def test_alarm_counts(self):
        rows = [on_time(5.0), unseen(1), unseen(2, alarm_on=False)]
        facts = summary.build_facts(make_report(rows))
        assert facts["alarm_events"] == 2
        assert facts["unobserved_with_alarm"] == 1


# ---------------------------------------------------------------------------
# 템플릿
# ---------------------------------------------------------------------------


def three_arrivals_with_late(cause: str, deviation: dict) -> dict:
    return make_report([
        on_time(6.0, 0),
        on_time(9.0, 1),
        late(-5.0, cause, 2, deviation={**no_deviation(), **deviation}),
    ])


TEMPLATE_CASES = {
    "example": (example_report(), EXAMPLE_TEXT),
    "empty": (
        make_report([]),
        "이 주에는 지난 일정이 없어요. 일정을 추가해 두면 다음 주부터 알람과 함께 기록이 쌓여요.",
    ),
    "no_arrivals": (
        make_report([unseen(0), unseen(2), unseen(4)]),
        "이 주 일정 3건 모두 도착 기록이 없어 제때 도착했는지 알 수 없어요. "
        "위치 권한을 켜 두고 알람을 해제한 뒤 이동하면 출발·도착이 자동으로 기록돼요.",
    ),
    "no_arrivals_without_alarms": (
        make_report([unseen(0, alarm_on=False), unseen(1, alarm_on=False)]),
        "이 주 일정 2건 모두 도착 기록이 없어 제때 도착했는지 알 수 없어요. "
        "출발·도착은 알람을 해제한 뒤에만 기록되니 기록할 일정은 알람을 켜 두세요.",
    ),
    "thin": (
        make_report([on_time(8.0, 0), late(-4.0, "unknown", 1)]),
        "이 주 도착을 기록한 2번 중 1번 정시 도착했지만 기록이 적어 비율로 판단하기는 일러요. "
        "지각 1번은 기록이 부족해 원인을 나누지 못했어요. "
        "원인을 나누려면 출발 시각이 필요하니 집을 나서기 전에 알람을 해제해 두세요.",
    ),
    "no_late_tight": (
        make_report([on_time(3.2, 0), on_time(8.0, 1), on_time(12.0, 2)]),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었지만 가장 아슬아슬한 날은 3분 전에 도착했어요. "
        "아슬아슬한 날이 있었으니 지금처럼 출발 시각을 지키면 좋아요.",
    ),
    "no_late_exact": (
        make_report([on_time(0.2, 0), on_time(8.0, 1), on_time(12.0, 2)]),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었지만 가장 아슬아슬한 날은 일정 시작에 딱 맞춰 도착했어요. "
        "아슬아슬한 날이 있었으니 지금처럼 출발 시각을 지키면 좋아요.",
    ),
    "no_late_comfortable": (
        make_report([on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)]),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었어요. 지금 설정을 그대로 유지해도 좋아요.",
    ),
    "no_target": (
        make_report([on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)], target_rate=None),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%였어요. "
        "지각은 없었어요. 지금 설정을 그대로 유지해도 좋아요.",
    ),
    "cause_travel": (
        three_arrivals_with_late("travel_over", {"travel_over": 8.0, "depart_late": 0.0}),
        "이 주 도착을 기록한 3번 중 2번 정시 도착해 정시율 67%로 목표 90%에 못 미쳤어요. "
        "지각 1번은 이동이 계획보다 오래 걸린 것 때문이었고 수요일에 5분 늦었어요. "
        "이동이 계획보다 길어지는 날이 있었으니 다른 경로를 골라 보거나 몇 분 일찍 나서 보세요.",
    ),
    "cause_depart": (
        three_arrivals_with_late("depart_late", {"depart_late": 6.0}),
        "이 주 도착을 기록한 3번 중 2번 정시 도착해 정시율 67%로 목표 90%에 못 미쳤어요. "
        "지각 1번은 집에서 늦게 나선 것 때문이었고 수요일에 5분 늦었어요. "
        "다음 주에는 지금보다 6분 먼저 문을 나서 보세요.",
    ),
    "cause_depart_small": (
        three_arrivals_with_late("depart_late", {"depart_late": 0.4}),
        "이 주 도착을 기록한 3번 중 2번 정시 도착해 정시율 67%로 목표 90%에 못 미쳤어요. "
        "지각 1번은 집에서 늦게 나선 것 때문이었고 수요일에 5분 늦었어요. "
        "다음 주에는 알람이 정한 출발 시각을 지켜 주세요.",
    ),
    "cause_prep": (
        three_arrivals_with_late("prep_over", {"prep_over": 7.0}),
        "이 주 도착을 기록한 3번 중 2번 정시 도착해 정시율 67%로 목표 90%에 못 미쳤어요. "
        "지각 1번은 준비가 길어진 것 때문이었고 수요일에 5분 늦었어요. "
        "오래 걸린 준비 항목의 시간 범위를 루틴에서 늘려 두면 알람이 그만큼 앞당겨져요.",
    ),
    "cause_tight": (
        three_arrivals_with_late("plan_too_tight", {"prep_over": -1.0, "depart_late": 0.0,
                                                    "travel_over": -2.0}),
        "이 주 도착을 기록한 3번 중 2번 정시 도착해 정시율 67%로 목표 90%에 못 미쳤어요. "
        "지각 1번은 계획의 여유가 부족했던 것 때문이었고 수요일에 5분 늦었어요. "
        "계획대로 움직여도 늦은 날이 있었으니 평소 준비 시간을 넉넉히 잡아 알람을 앞당겨 보세요.",
    ),
    "several_lates_mixed": (
        make_report([
            late(-5.0, "travel_over", 0, deviation={**no_deviation(), "travel_over": 6.0}),
            late(-12.0, "travel_over", 1, deviation={**no_deviation(), "travel_over": 14.0}),
            late(-3.0, "depart_late", 2, deviation={**no_deviation(), "depart_late": 3.0}),
            on_time(4.0, 3),
        ]),
        "이 주 도착을 기록한 4번 중 1번 정시 도착해 정시율 25%로 목표 90%에 못 미쳤어요. "
        "지각 3번 중 2번은 이동이 계획보다 오래 걸린 것 때문이었고 가장 많이 늦은 날은 "
        "화요일 12분이었어요. "
        "이동이 계획보다 길어지는 날이 있었으니 다른 경로를 골라 보거나 몇 분 일찍 나서 보세요.",
    ),
    "several_lates_same": (
        make_report([
            late(-5.0, "travel_over", 0, deviation={**no_deviation(), "travel_over": 6.0}),
            late(-12.0, "travel_over", 1, deviation={**no_deviation(), "travel_over": 14.0}),
            on_time(4.0, 3),
        ]),
        "이 주 도착을 기록한 3번 중 1번 정시 도착해 정시율 33%로 목표 90%에 못 미쳤어요. "
        "지각 2번은 모두 이동이 계획보다 오래 걸린 것 때문이었고 가장 많이 늦은 날은 "
        "화요일 12분이었어요. "
        "이동이 계획보다 길어지는 날이 있었으니 다른 경로를 골라 보거나 몇 분 일찍 나서 보세요.",
    ),
    "in_progress": (
        make_report([on_time(5.0, 0)], week_complete=False),
        "진행 중인 주라 지금까지 기록만 요약했어요. "
        "이 주 도착 기록은 1번이고 정시에 도착했어요. 기록이 더 쌓이면 정시율로 알려 드릴게요. "
        "지각은 없었어요. 지금 설정을 그대로 유지해도 좋아요.",
    ),
    "trend_down": (
        make_report(
            [on_time(5.0, 0), on_time(6.0, 1), late(-3.0, "unknown", 2), late(-4.0, "unknown", 3)],
            previous={"on_time_rate": 0.725, "on_time_rate_change_pp": -23},
        ),
        "이 주 도착을 기록한 4번 중 2번 정시 도착해 정시율 50%로 목표 90%에 못 미쳤어요. "
        "지각 2번은 기록이 부족해 원인을 나누지 못했어요. 지난주 73%보다 23%p 떨어졌어요. "
        "원인을 나누려면 출발 시각이 필요하니 집을 나서기 전에 알람을 해제해 두세요.",
    ),
    "trend_flat": (
        make_report(
            [on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)],
            previous={"on_time_rate": 1.0, "on_time_rate_change_pp": 0},
        ),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었어요. 지난주와 정시율이 같았어요. 지금 설정을 그대로 유지해도 좋아요.",
    ),
    # PROMPT_VERSION 6 (인간 평가 12-02): 모두 늦은 주, 기록이 절반 빠진 주.
    "all_late_travel": (
        make_report(
            [late(-5.0, "travel_over", 0, {"travel_over": 8.0}), late(-9.0, "travel_over", 1, {"travel_over": 10.0}),
             late(-15.0, "travel_over", 4, {"travel_over": 12.0})],
            deviation={"prep_over": stat(), "depart_late": stat(),
                       "travel_over": stat(3, 10.0, 2.0)},
        ),
        "이 주 도착을 기록한 3번 모두 늦어 정시율 0%로 목표 90%에 못 미쳤어요. "
        "지각 3번은 모두 이동이 계획보다 오래 걸린 것 때문이었고 가장 많이 늦은 날은 금요일 15분이었어요. "
        "이동 기록 3번을 보면 계획보다 평균 10분 더 걸렸어요. "
        "다음 주에는 10분 먼저 나서거나 다른 경로를 골라 보세요.",
    ),
    "half_unobserved": (
        make_report([on_time(8.0, 0), on_time(7.0, 1), on_time(9.0, 2),
                     unseen(3), unseen(4), unseen(5)]),
        "이 주 일정 6건 중 기록된 3번은 모두 정시였어요. "
        "3건은 도착 기록이 없어 정시율을 확신하기는 어려워요. 지각은 없었어요. "
        "위치 권한을 켜 두고 알람을 해제한 뒤 이동하면 출발·도착이 자동으로 기록돼요.",
    ),
    "travel_mean_wins_ties": (
        make_report(
            [on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)],
            deviation={"prep_over": stat(), "depart_late": stat(3, 4.0, 1.0),
                       "travel_over": stat(3, 4.0, 2.0)},
        ),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었어요. 이동 기록 3번을 보면 계획보다 평균 4분 더 걸렸어요. "
        "지금 설정을 그대로 유지해도 좋아요.",
    ),
    "depart_mean": (
        make_report(
            [on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)],
            deviation={"prep_over": stat(2, 3.0, 0.0), "depart_late": stat(3, 5.0, 1.0),
                       "travel_over": stat(3, 3.0, 2.0)},
        ),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었어요. 출발 기록 3번을 보면 계획보다 평균 5분 늦게 나섰어요. "
        "지금 설정을 그대로 유지해도 좋아요.",
    ),
    "travel_spread": (
        make_report(
            [on_time(7.0, 0), on_time(8.0, 1), on_time(12.0, 2)],
            deviation={"prep_over": stat(), "depart_late": stat(),
                       "travel_over": stat(3, 1.0, 6.0)},
        ),
        "이 주 도착을 기록한 3번 모두 정시 도착해 정시율 100%로 목표 90%를 달성했어요. "
        "지각은 없었어요. 이동 시간 편차가 6분으로 큰 편이었어요. "
        "지금 설정을 그대로 유지해도 좋아요.",
    ),
}


class TestTemplate:

    @pytest.mark.parametrize("name", sorted(TEMPLATE_CASES))
    def test_sentences(self, name):
        report, expected = TEMPLATE_CASES[name]
        assert text_for(report) == expected

    @pytest.mark.parametrize("name", sorted(TEMPLATE_CASES))
    def test_every_template_passes_the_check(self, name):
        """템플릿도 LLM 문장과 같은 검사를 통과해야 한다 — 지어낸 숫자가 없다."""
        report, _ = TEMPLATE_CASES[name]
        facts = summary.build_facts(report)
        text = summary.render_template(facts)
        assert summary.check_text(text, facts) is None, text
        assert "학습" not in text
        assert 2 <= text.count(".") <= 5, text

    def test_sample_facts_template_passes(self):
        assert summary.check_text(summary.render_template(SAMPLE_FACTS), SAMPLE_FACTS) is None

    # Partly AI-generated (Claude)
    @pytest.mark.parametrize("name", sorted(TEMPLATE_CASES))
    def test_every_sentence_is_haeyo(self, name):
        """BE-R1. 모든 문장이 해요체 "~요." 로 끝난다. "~음·~함·~것" 이 남지 않는다."""
        report, _ = TEMPLATE_CASES[name]
        for sentence in re.split(r"(?<=\.)\s+", text_for(report)):
            assert HAEYO_END.search(sentence), sentence

    def test_fallback_is_haeyo(self):
        for sentence in re.split(r"(?<=\.)\s+", summary.FALLBACK):
            assert HAEYO_END.search(sentence), sentence

    def test_prompt_asks_for_haeyo_and_is_versioned(self):
        assert "해요체" in summary.SYSTEM_PROMPT
        assert "'~함', '~음', '~임' 으로 끝낸다" not in summary.SYSTEM_PROMPT
        assert "'~습니다'" in summary.SYSTEM_PROMPT
        assert "'한번 ~해 보세요'" in summary.SYSTEM_PROMPT
        assert summary.PROMPT_VERSION == 6
        # 6: 인간 평가(12-02)에서 나온 것 — '~답니다' 어미, 한 번뿐인 지각, 원인 평균, 빠진 기록.
        assert "'~답니다'" in summary.SYSTEM_PROMPT
        assert "late 가 1 이면" in summary.SYSTEM_PROMPT
        assert "top_cause_mean_min 은 그 원인으로 늦은 날에" in summary.SYSTEM_PROMPT
        assert "unobserved 가 events 의 절반 이상이면" in summary.SYSTEM_PROMPT
        assert "thin_data" in summary.SYSTEM_PROMPT and "week_complete" in summary.SYSTEM_PROMPT

    # Partly AI-generated (Claude)
    @pytest.mark.parametrize("name", sorted(TEMPLATE_CASES))
    def test_templates_avoid_awkward_wording(self, name):
        """T-5. 리뷰에서 어색하다고 한 말이 템플릿에 남지 않는다."""
        text = text_for(TEMPLATE_CASES[name][0])
        for awkward in ("지켜 보세요", "%p 내렸어요", "채점", "요("):
            assert awkward not in text, (awkward, text)

    def test_longest_template_fits_the_length_check(self):
        """해요체는 문장마다 1~2자 길다. 가장 긴 조합(진행 중 머리말 + 5문장, 큰 수)도
        [summary.MAX_CHARS] 안이라 상한을 올리지 않는다."""
        facts = {key: None for key in summary.FACT_KEYS}
        facts.update(
            week_complete=False, events=99, arrived=98, unobserved=1, on_time=90, late=8,
            on_time_pct=92, target_pct=90, target_met=False, thin_data=False,
            median_slack_min=10, tightest_slack_min=-120, late_max_min=120,
            late_max_weekday="수", late_causes={"이동 초과": 5, "준비 초과": 3},
            top_cause="이동 초과", top_cause_count=5, top_cause_mean_min=120,
            prep_over_n=2, prep_over_mean_min=3, depart_late_n=2, depart_late_mean_min=3,
            travel_over_n=20, travel_over_mean_min=120, travel_over_sd_min=30,
            prev_on_time_pct=None, on_time_change_pp=None, alarm_events=99,
            unobserved_with_alarm=1,
        )
        facts["suggestion"] = summary._suggestion(facts)
        text = summary.render_template(facts)
        assert text.count(".") == 5, text
        assert len(text) <= summary.MAX_CHARS - 150, len(text)
        assert summary.check_text(text, facts) is None


# ---------------------------------------------------------------------------
# 검사
# ---------------------------------------------------------------------------


class TestCheckText:

    def facts(self):
        return dict(SAMPLE_FACTS)

    def test_accepts_the_example(self):
        assert summary.check_text(EXAMPLE_TEXT, self.facts()) is None

    def test_rejects_an_invented_number(self):
        text = EXAMPLE_TEXT.replace("83%", "84%")
        assert summary.check_text(text, self.facts()) == "invented_number:84"

    def test_rejects_decimals_not_in_facts(self):
        text = EXAMPLE_TEXT.replace("83%", "83.3%")
        assert summary.check_text(text, self.facts()) == "invented_number:83.3"

    @pytest.mark.parametrize("extra", ["아직 학습 중임.", "학습하는 중임.", "학습이 진행 중임."])
    def test_rejects_learning_words(self, extra):
        assert summary.check_text(f"{EXAMPLE_TEXT} {extra}", self.facts()) == "learning_word"

    def test_rejects_urls(self):
        text = f"{EXAMPLE_TEXT} 자세한 내용은 https://example.com 참고."
        assert summary.check_text(text, self.facts()) == "url"

    @pytest.mark.parametrize("swap", [("지각 1번은", "지각 한 번은"), ("지각 1번은", "지각 두번은")])
    def test_rejects_number_words(self, swap):
        text = EXAMPLE_TEXT.replace(*swap)
        assert summary.check_text(text, self.facts()) == "number_word"

    def test_number_words_inside_a_word_are_fine(self):
        """"충분한 시간" 의 "한 시간" 은 수가 아니다."""
        text = f"{EXAMPLE_TEXT} 충분한 시간을 두고 나서면 돼요."
        assert summary.check_text(text, self.facts()) is None

    @pytest.mark.parametrize("extra", ["원인을 세분화해 보면 돼요.", "기록을 세분해 보면 돼요."])
    def test_subdivide_is_not_a_number_word(self, extra):
        """"세분화" 의 "세분" 은 "세 분" 이 아니다(R3-8)."""
        assert summary.check_text(f"{EXAMPLE_TEXT} {extra}", self.facts()) is None

    def test_number_word_after_subdivide_is_still_caught(self):
        text = f"{EXAMPLE_TEXT} 세분화하면 세 번임."
        assert summary.check_text(text, self.facts()) == "number_word"

    # Partly AI-generated (Claude)
    def test_prompt_names_the_no_late_phrase_the_check_accepts(self):
        """"한 번도 늦지 않았음" 은 number_word 로 떨어진다(지각이 있던 주에 쓰면 거짓이라
        풀어 주지 않는다). 그래서 프롬프트가 지각 0 표현을 정해 준다 — 그 말은 통과한다."""
        facts = summary.build_facts(TEMPLATE_CASES["no_late_comfortable"][0])
        text = summary.render_template(facts)
        assert "지각은 없었어요" in text
        assert "'지각은 없었어요'" in summary.SYSTEM_PROMPT
        assert "'한 번도'" in summary.SYSTEM_PROMPT
        assert summary.check_text(text, facts) is None
        idiom = text.replace("지각은 없었어요", "한 번도 늦지 않았음")
        assert summary.check_text(idiom, facts) == "number_word"

    @pytest.mark.parametrize("extra", ["10월 7일 기록임.", "9시 수업이었음.", "8:15 에 나섰음."])
    def test_rejects_dates_and_times(self, extra):
        """facts 에 10·7·9 가 있어도 날짜·시각을 만들면 안 된다."""
        assert summary.check_text(f"{EXAMPLE_TEXT} {extra}", self.facts()) == "date_or_time"

    def test_rejects_length(self):
        assert summary.check_text("짧은 문장임.", self.facts()) == "length"
        assert summary.check_text("가" * (summary.MAX_CHARS + 1), self.facts()) == "length"

    # Partly AI-generated (Claude)
    @pytest.mark.parametrize(
        "paragraph",
        [
            # 예전 메모체(~함·~음·~임·~것·~다). 숫자는 모두 집계값에 있다.
            "이 주 도착을 기록한 6번 중 5번 정시 도착해 정시율 83%로 목표 90%에 못 미쳤음. "
            "지각 1번은 이동 초과 때문이었음. 지난주보다 23%p 오름. "
            "다른 경로를 골라 보거나 몇 분 일찍 나서 볼 것.",
            "이 주 정시율은 83%로 목표 90%에 못 미쳤다. 지각 1번은 이동이 길어진 탓이다. "
            "지난주보다 23%p 올랐다. 다음 주에는 몇 분 일찍 나서 보자.",
            # 합쇼체.
            "이 주 정시율은 83%로 목표 90%에 못 미쳤습니다. 지각 1번은 이동이 계획보다 오래 "
            "걸렸기 때문입니다. 지난주보다 23%p 올랐습니다. 몇 분 일찍 나서 보세요.",
            # 한 문장만 섞여도 버린다.
            EXAMPLE_TEXT.replace("못 미쳤어요.", "못 미쳤음."),
            EXAMPLE_TEXT.replace("올랐어요.", "올랐습니다."),
            EXAMPLE_TEXT + " 화이팅!",
        ],
    )
    def test_rejects_paragraphs_not_in_haeyo(self, paragraph):
        """T-1. 해요체가 아닌 문단은 템플릿으로 돌아간다(숫자 검사는 통과하는 문단들이다)."""
        assert summary.check_text(paragraph, self.facts()) == "not_haeyo"

    @pytest.mark.parametrize(
        "paragraph",
        [
            EXAMPLE_TEXT,
            EXAMPLE_TEXT.rstrip("."),                                  # 마지막 마침표 없음
            EXAMPLE_TEXT + " 다음 주도 지금처럼 하면 좋겠죠?",            # ~죠 · 물음표
            EXAMPLE_TEXT + " 지금처럼만 하면 돼요!",                      # 느낌표
            EXAMPLE_TEXT.replace("올랐어요.", "올랐어요(5번 기록)."),      # 요 뒤 괄호
        ],
    )
    def test_accepts_haeyo_endings(self, paragraph):
        assert summary.check_text(paragraph, self.facts()) is None

    @pytest.mark.parametrize(
        "extra",
        ["다른 경로도 한번 골라 보세요.", "출발 시각을 한번 확인해 보세요.", "경로를 한번 살펴보세요.",
         "한번 바꿔 보면 좋아요."],
    )
    def test_try_once_idiom_is_not_a_number_word(self, extra):
        """T-2. 권하는 "한번 ~해 보세요" 는 횟수가 아니다. 섞여 나와도 LLM 호출을 버리지 않는다."""
        assert summary.check_text(f"{EXAMPLE_TEXT} {extra}", self.facts()) is None

    @pytest.mark.parametrize(
        "extra",
        ["지각이 한번 있었으니 조심해 보세요.", "한번 더 나서 보세요.", "한 번 골라 보세요.",
         "지각은 한번이었어요."],
    )
    def test_counting_once_is_still_a_number_word(self, extra):
        assert summary.check_text(f"{EXAMPLE_TEXT} {extra}", self.facts()) == "number_word"

    def test_rejects_text_without_hangul(self):
        assert summary.check_text("a" * 60, self.facts()) == "no_hangul"

    def test_normalize_strips_markdown_quotes_and_lines(self):
        raw = '  "**이 주** 요약\n\n# 둘째 줄 `코드`"  '
        assert summary.normalize(raw) == "이 주 요약 둘째 줄 코드"


# ---------------------------------------------------------------------------
# 요약 고르기 — DB 가 필요하다(WeeklySummary)
# ---------------------------------------------------------------------------


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(
        email="sum@example.com", password="Qm4-silver-meadow-21", nickname="요약"
    )


def with_suffix(request) -> str:
    """보낸 집계값으로 만든 템플릿 + 숫자 없는 꼬리. 검사를 늘 통과한다."""
    facts = json.loads(json.loads(request.data.decode("utf-8"))["messages"][1]["content"])
    return summary.render_template(facts) + " 다음 주도 지금처럼 하면 돼요."


class RecordingCache:
    """진짜 캐시에 넘기면서 `set` 의 TTL 을 적어 둔다. (Partly AI-generated (Claude))"""

    def __init__(self, real):
        self._real = real
        self.timeouts: dict[str, float | None] = {}

    def set(self, key, value, timeout=None):
        self.timeouts[key] = timeout
        return self._real.set(key, value, timeout)

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.mark.django_db
class TestSummaryFor:

    def test_without_a_key_uses_the_template_and_never_calls(self, user):
        text, source = summary.summary_for(user, example_report())
        assert (text, source) == (EXAMPLE_TEXT, summary.SOURCE_TEMPLATE)
        assert not WeeklySummary.objects.exists()

    def test_llm_text_is_stored_and_reused(self, user, fake_llm):
        fake_llm.reply = with_suffix
        report = example_report()

        text, source = summary.summary_for(user, report)
        assert source == summary.SOURCE_LLM
        assert text == EXAMPLE_TEXT + " 다음 주도 지금처럼 하면 돼요."
        row = WeeklySummary.objects.get(user=user)
        assert row.week_start.isoformat() == report["week_start"]
        assert row.text == text
        assert row.model == "gpt-test-mini"
        assert row.facts == summary.build_facts(report)
        assert row.facts_hash == summary.facts_digest(summary.build_facts(report))

        # 두 번째는 DB 에서 읽는다. 캐시를 비워도(재시작·배포) 다시 부르지 않는다.
        cache.clear()
        assert summary.summary_for(user, report) == (text, summary.SOURCE_LLM)
        assert fake_llm.calls == 1

    def test_changed_numbers_make_a_new_summary(self, user, fake_llm):
        fake_llm.reply = with_suffix
        summary.summary_for(user, example_report())

        changed = example_report()
        changed["outcomes"][6] = on_time(4.0, 4)  # 늦게 올라온 도착 기록
        changed.update(arrived_count=7, unobserved_count=0, on_time_count=6,
                       on_time_rate=0.8571)
        text, source = summary.summary_for(user, changed)

        assert source == summary.SOURCE_LLM
        assert fake_llm.calls == 2
        assert "86%" in text
        assert WeeklySummary.objects.get(user=user).text == text

    def test_request_shape_and_payload(self, user, fake_llm):
        fake_llm.reply = with_suffix
        report = example_report()
        summary.summary_for(user, report)

        request, timeout = fake_llm.requests[0]
        assert request.full_url == "https://api.openai.com/v1/chat/completions"
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == "Bearer sk-test-not-a-real-key"
        assert timeout == min(llm.TIMEOUT_SECONDS, llm.DEADLINE_SECONDS)

        body = fake_llm.sent()
        assert set(body) == {"model", "messages"}  # temperature·max_tokens 없음
        assert body["model"] == "gpt-test-mini"
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        assert body["messages"][0]["content"] == summary.SYSTEM_PROMPT
        assert json.loads(body["messages"][1]["content"]) == summary.build_facts(report)

        raw = request.data.decode("utf-8")
        for secret in (SECRET_TITLE, "2026-10", '\\"event\\"', str(EVENT_ID), "22:40"):
            assert secret not in raw, secret

    @pytest.mark.parametrize(
        "change",
        [
            {"arrived_count": 0},              # 도착 기록 없음
            {"week_start": monday_iso(13)},    # 12주보다 오래됨
        ],
    )
    def test_weeks_that_stay_on_the_template(self, user, fake_llm, change):
        report = {**example_report(), **change}
        _, source = summary.summary_for(user, report)
        assert source == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 0

    # Partly AI-generated (Claude) — BE-LLM1.
    def test_thin_week_calls_llm_without_rates(self, user, fake_llm):
        """도착 1~2건인 주도 AI 요약을 부른다. 비율 · 목표는 보내지 않는다."""
        report = make_report([on_time(8.0, 0), late(-4.0, "unknown", 1)])
        fake_llm.reply = (
            "이 주 도착을 기록한 2번 중 1번 정시 도착했고 지각은 1번이었어요. 기록이 아직 적어 "
            "비율로 판단하기는 일러요. 집을 나서기 전에 알람을 해제해 두면 원인을 나눌 수 있어요."
        )
        text, source = summary.summary_for(user, report)
        assert source == summary.SOURCE_LLM and fake_llm.calls == 1
        sent = json.loads(fake_llm.sent()["messages"][1]["content"])
        assert sent["thin_data"] is True
        for key in ("on_time_pct", "target_pct", "target_met", "prev_on_time_pct", "on_time_change_pp"):
            assert sent[key] is None, key

    @pytest.mark.parametrize("reply", [
        "이 주 도착을 기록한 2번 중 1번 정시 도착해 정시율 50%였어요. 지각은 1번이었어요. 알람을 해제해 두세요.",
        "이 주 도착을 기록한 2번 중 1번 정시 도착해 목표에 못 미쳤어요. 지각은 1번이었어요. 알람을 해제해 두세요.",
    ])
    def test_thin_week_rejects_rate_judgements(self, user, fake_llm, reply):
        report = make_report([on_time(8.0, 0), late(-4.0, "unknown", 1)])
        fake_llm.reply = reply
        text, source = summary.summary_for(user, report)
        assert source == summary.SOURCE_TEMPLATE
        assert "%" not in text and "목표" not in text

    def test_thin_week_accepts_saying_it_is_too_early(self, user, fake_llm):
        """프롬프트 8번이 시키는 말("정시율로 판단하기는 일러요")은 통과한다(리뷰)."""
        report = make_report([on_time(8.0, 0), late(-4.0, "unknown", 1)])
        fake_llm.reply = (
            "이 주 도착을 기록한 2번 중 1번 정시 도착했어요. 기록이 아직 적어 정시율로 판단하기는 "
            "일러요. 집을 나서기 전에 알람을 해제해 두면 원인을 나눌 수 있어요."
        )
        assert summary.summary_for(user, report)[1] == summary.SOURCE_LLM

    def test_thin_counts_arrivals_with_a_plan_like_the_verdict(self):
        """도착 3건 중 1건이 계획(τ) 없이 "도착했어요" 면 판정은 보류다. 요약도 비율로 말하지 않는다."""
        report = {
            **make_report([on_time(8.0, 0), on_time(6.0, 1), late(-4.0, "unknown", 2)]),
            "judged_count": 2,
        }
        facts = summary.build_facts(report)
        assert facts["thin_data"] is True
        assert facts["on_time_pct"] is None and facts["target_met"] is None
        assert "%" not in summary.render_template(facts)

    def test_thin_template_passes_its_own_check(self):
        report = make_report([on_time(8.0, 0), late(-4.0, "unknown", 1)])
        facts = summary.build_facts(report)
        assert summary.check_text(summary.render_template(facts), facts) is None

    # BE-R2. 진행 중인 주는 그 주 일요일 12:00(서버 시간) 뒤부터 부른다.
    @pytest.mark.parametrize("day,hour,allowed", [
        (0, 9, False), (5, 23, False), (6, 11, False), (6, 12, True), (6, 23, True),
    ])
    def test_in_progress_week_opens_on_sunday_noon(self, day, hour, allowed):
        from datetime import datetime as dt

        start = date.fromisoformat(monday_iso(0))
        now = timezone.make_aware(dt(start.year, start.month, start.day, hour)) + timedelta(days=day)
        report = {**example_report(weeks_ago=0), "week_complete": False}
        assert summary.llm_allowed(report, now=now) is allowed

    def test_in_progress_week_before_sunday_stays_on_template(self, user, fake_llm, monkeypatch):
        from datetime import datetime as dt

        start = date.fromisoformat(monday_iso(0))
        monday = timezone.make_aware(dt(start.year, start.month, start.day, 9))
        monkeypatch.setattr(summary.timezone, "now", lambda: monday)
        report = {**example_report(weeks_ago=0), "week_complete": False}
        assert summary.summary_for(user, report)[1] == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 0

    def test_stored_text_is_kept_for_older_weeks(self, user, fake_llm):
        """수치가 같으면 오래된 주라도 저장된 문장을 그대로 쓴다(열 때마다 바뀌지 않게)."""
        report = example_report(weeks_ago=20)
        facts = summary.build_facts(report)
        WeeklySummary.objects.create(
            user=user, week_start=report["week_start"], facts=facts,
            facts_hash=summary.facts_digest(facts), text="저장된 문장", model="gpt-test-mini",
        )
        assert summary.summary_for(user, report) == ("저장된 문장", summary.SOURCE_LLM)
        assert fake_llm.calls == 0

    def test_timeout_falls_back_and_backs_off(self, user, fake_llm):
        fake_llm.error = TimeoutError("timed out")
        report = example_report()

        assert summary.summary_for(user, report) == (EXAMPLE_TEXT, summary.SOURCE_TEMPLATE)
        assert cache.get(summary.DOWN_KEY) == llm.TIMEOUT
        # 장애 동안 요청마다 8초씩 기다리지 않는다.
        assert summary.summary_for(user, report)[1] == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 1

    def test_unauthorized_falls_back(self, user, fake_llm):
        fake_llm.error = urllib.error.HTTPError(
            llm.DEFAULT_BASE_URL, 401, "Unauthorized", {},
            io.BytesIO(b'{"error":{"code":"invalid_api_key","message":"Incorrect key sk-tes***"}}'),
        )
        assert summary.summary_for(user, example_report())[1] == summary.SOURCE_TEMPLATE
        assert cache.get(summary.DOWN_KEY) == llm.HTTP_4XX
        assert not WeeklySummary.objects.exists()

    # Partly AI-generated (Claude)
    def test_old_style_output_falls_back_for_that_digest(self, user, fake_llm):
        """T-1. 숫자는 맞지만 "~음·~습니다" 로 쓴 문단은 저장하지 않고 템플릿을 쓴다."""
        fake_llm.reply = EXAMPLE_TEXT.replace("못 미쳤어요.", "못 미쳤습니다.")
        report = example_report()

        assert summary.summary_for(user, report) == (EXAMPLE_TEXT, summary.SOURCE_TEMPLATE)
        assert summary.summary_for(user, report)[1] == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 1
        assert not WeeklySummary.objects.exists()
        assert LlmCall.objects.get().outcome == LlmCall.Outcome.INVALID

    def test_invalid_output_falls_back_for_that_digest(self, user, fake_llm):
        fake_llm.reply = EXAMPLE_TEXT.replace("83%", "84%")
        report = example_report()

        assert summary.summary_for(user, report) == (EXAMPLE_TEXT, summary.SOURCE_TEMPLATE)
        assert summary.summary_for(user, report)[1] == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 1  # 같은 수치로 다시 부르지 않는다
        assert cache.get(summary.DOWN_KEY) is None  # 다른 주는 막지 않는다
        assert not WeeklySummary.objects.exists()

    # Partly AI-generated (Claude)
    def test_rejected_numbers_rest_until_they_change(self, user, fake_llm, monkeypatch):
        """검사에 떨어진 해시는 한 시간 뒤가 아니라 수치가 바뀔 때까지 쉰다.

        끝난 주의 수치는 잘 바뀌지 않는다. 짧게 쉬면 그 주를 열 때마다 같은 입력을 다시
        보내고, 그 요청은 LLM 을 기다린 뒤 결국 템플릿을 받는다.
        """
        recording = RecordingCache(cache)
        monkeypatch.setattr(summary, "cache", recording)
        fake_llm.reply = EXAMPLE_TEXT.replace("83%", "84%")
        report = example_report()

        summary.summary_for(user, report)
        digest = summary.facts_digest(summary.build_facts(report))
        rest = recording.timeouts[summary.INVALID_KEY.format(digest=digest)]
        assert rest >= summary.LLM_MAX_WEEKS_BACK * 7 * 24 * 60 * 60

        # 수치가 바뀌면 해시가 달라져 다시 부른다.
        fake_llm.reply = with_suffix
        changed = example_report()
        changed["outcomes"][6] = on_time(4.0, 4)
        changed.update(arrived_count=7, unobserved_count=0, on_time_count=6,
                       on_time_rate=0.8571)
        assert summary.summary_for(user, changed)[1] == summary.SOURCE_LLM
        assert fake_llm.calls == 2

    # Partly AI-generated (Claude)
    def test_daily_budget_per_user(self, user, fake_llm, monkeypatch, django_user_model):
        """수치를 A→B→A 로 바꿔(지난 일정의 알람 켬/끔) 저장된 해시를 매번 빗나가게 해도
        사용자당 하루 상한을 넘겨 부르지 않는다. 다른 사용자는 막지 않는다."""
        monkeypatch.setattr(summary, "LLM_USER_DAILY_LIMIT", 2)
        fake_llm.reply = with_suffix
        alarm_on = example_report()
        alarm_off = example_report()
        alarm_off["outcomes"][6] = unseen(4, alarm_on=False)
        assert summary.facts_digest(summary.build_facts(alarm_on)) != summary.facts_digest(
            summary.build_facts(alarm_off)
        )

        assert summary.summary_for(user, alarm_on)[1] == summary.SOURCE_LLM
        assert summary.summary_for(user, alarm_off)[1] == summary.SOURCE_LLM
        assert summary.summary_for(user, alarm_on) == (EXAMPLE_TEXT, summary.SOURCE_TEMPLATE)
        assert fake_llm.calls == 2

        # 상한은 실제로 부를 때만 센다. 지금 수치와 같은 저장된 문장은 그대로 쓴다.
        assert summary.summary_for(user, alarm_off)[1] == summary.SOURCE_LLM
        assert fake_llm.calls == 2

        other = django_user_model.objects.create_user(
            email="sum-other@example.com", password="Qm4-silver-meadow-21", nickname="다른"
        )
        assert summary.summary_for(other, alarm_on)[1] == summary.SOURCE_LLM
        assert fake_llm.calls == 3

    # Partly AI-generated (Claude)
    def test_count_failure_uses_the_template(self, user, fake_llm, monkeypatch):
        """호출 수를 셀 수 없으면(DB 오류) 부르지 않는다(상한이 없는 상태로 열지 않는다)."""

        def broken(*args, **kwargs):
            raise DatabaseError("db unavailable")

        monkeypatch.setattr(LlmCall.objects, "filter", broken)
        assert summary.summary_for(user, example_report()) == (
            EXAMPLE_TEXT, summary.SOURCE_TEMPLATE,
        )
        assert fake_llm.calls == 0

    # Partly AI-generated (Claude) — 호출 기록(db-schema.md A5)
    def test_each_call_is_recorded_with_its_outcome(self, user, fake_llm):
        fake_llm.reply = with_suffix
        report = example_report()
        assert summary.summary_for(user, report)[1] == summary.SOURCE_LLM

        call = LlmCall.objects.get()
        assert call.user_id == user.pk
        assert call.outcome == LlmCall.Outcome.OK
        assert call.model == "gpt-test-mini"
        assert call.day == timezone.localdate()
        assert call.week_start.isoformat() == report["week_start"]
        assert call.facts_hash == summary.facts_digest(summary.build_facts(report))
        assert call.duration_ms is not None

    # Partly AI-generated (Claude)
    @pytest.mark.parametrize(
        "setup, outcome",
        [
            (lambda f: setattr(f, "error", TimeoutError("timed out")), LlmCall.Outcome.TIMEOUT),
            (lambda f: setattr(f, "reply", EXAMPLE_TEXT.replace("83%", "84%")), LlmCall.Outcome.INVALID),
        ],
    )
    def test_failed_calls_are_recorded(self, user, fake_llm, setup, outcome):
        """실패한 호출도 상한에 든다. 학교 키 예산은 실패한 호출로도 줄어든다."""
        setup(fake_llm)
        assert summary.summary_for(user, example_report())[1] == summary.SOURCE_TEMPLATE
        assert list(LlmCall.objects.values_list("outcome", flat=True)) == [outcome]

    # Partly AI-generated (Claude)
    def test_global_daily_cap_across_users(self, fake_llm, settings, django_user_model):
        """계정을 여러 개 만들어도 서버 전체 하루 상한을 넘겨 부르지 않는다."""
        settings.LLM_GLOBAL_DAILY_LIMIT = 2
        fake_llm.reply = with_suffix
        users = [
            django_user_model.objects.create_user(
                email=f"cap{i}@example.com", password="Qm4-silver-meadow-21", nickname=f"상한{i}"
            )
            for i in range(3)
        ]
        sources = [summary.summary_for(u, example_report())[1] for u in users]

        assert sources == [summary.SOURCE_LLM, summary.SOURCE_LLM, summary.SOURCE_TEMPLATE]
        assert fake_llm.calls == 2
        # 상한에 걸린 시도는 부르지 않았으므로 행도 없다.
        assert LlmCall.objects.count() == 2

    # Partly AI-generated (Claude)
    def test_cap_survives_a_cache_reset(self, user, fake_llm, monkeypatch):
        """서버가 잠들거나 재배포해 캐시가 비어도 그날 센 수가 남는다(phaseB-review 1·2)."""
        monkeypatch.setattr(summary, "LLM_USER_DAILY_LIMIT", 1)
        fake_llm.reply = with_suffix
        alarm_off = example_report()
        alarm_off["outcomes"][6] = unseen(4, alarm_on=False)

        assert summary.summary_for(user, example_report())[1] == summary.SOURCE_LLM
        cache.clear()
        assert summary.summary_for(user, alarm_off)[1] == summary.SOURCE_TEMPLATE
        assert fake_llm.calls == 1

    # Partly AI-generated (Claude)
    def test_cap_counts_only_today(self, user, fake_llm, monkeypatch):
        """어제 쓴 호출은 오늘 상한에 들지 않는다(서버 시간대의 날짜로 센다)."""
        monkeypatch.setattr(summary, "LLM_USER_DAILY_LIMIT", 1)
        fake_llm.reply = with_suffix
        today = timezone.localdate()
        LlmCall.objects.create(
            user=user, day=today - timedelta(days=1), week_start=today, outcome="ok"
        )
        alarm_off = example_report()
        alarm_off["outcomes"][6] = unseen(4, alarm_on=False)

        assert summary.summary_for(user, example_report())[1] == summary.SOURCE_LLM
        assert summary.summary_for(user, alarm_off)[1] == summary.SOURCE_TEMPLATE
        assert LlmCall.objects.filter(day=today).count() == 1

    def test_template_failure_uses_the_fallback(self, user, monkeypatch):
        def broken(facts):
            raise RuntimeError("boom")

        monkeypatch.setattr(summary, "render_template", broken)
        assert summary.summary_for(user, example_report()) == (
            summary.FALLBACK, summary.SOURCE_TEMPLATE,
        )

    def test_unexpected_failure_never_escapes(self, user, monkeypatch):
        def broken(report):
            raise KeyError("week_start")

        monkeypatch.setattr(summary, "build_facts", broken)
        assert summary.summary_for(user, example_report()) == (
            summary.FALLBACK, summary.SOURCE_TEMPLATE,
        )

    def test_fallback_passes_no_numbers(self):
        assert not any(ch.isdigit() for ch in summary.FALLBACK)


@pytest.mark.integration
@pytest.mark.django_db
class TestApiWithFakeLlm:
    """뷰 → 서비스 → 요약까지 실제 데이터로 한 번. LLM 자리만 가짜다."""

    def test_completed_week_with_three_arrivals_gets_an_llm_summary(self, user, fake_llm):
        fake_llm.reply = with_suffix
        place = Place.objects.create(name="강의동", lat=37.46, lng=126.95, address="관악로 1")
        start, _ = week_bounds(timezone.localdate() - timedelta(weeks=2))
        for day in range(3):
            begin = start + timedelta(days=day, hours=9)
            event = Event.objects.create(user=user, title=SECRET_TITLE, start_at=begin, place=place)
            AlarmPlan.objects.create(
                user=user, event=event, status=AlarmPlan.Status.OK,
                alarm_at=begin - timedelta(minutes=80), depart_by=begin - timedelta(minutes=52),
                arrive_at=begin - timedelta(minutes=10), prep_minutes=28, travel_minutes=42,
                buffer_minutes=10, tau_used=0.9,
            )
            TripObservation.objects.create(
                user=user, event=event, kind=TripObservation.Kind.ARRIVE,
                detector=TripObservation.Detector.GPS, observed_at=begin - timedelta(minutes=6),
                lat=37.46, lng=126.95, accuracy_m=15.0, distance_m=20.0,
                client_uuid=f"sum-arrive-{day}",
            )

        client = APIClient()
        client.force_authenticate(user=user)
        res = client.get(f"/api/reports/weekly?week={start.date().isoformat()}")

        assert res.status_code == 200
        assert res.data["summary_source"] == summary.SOURCE_LLM
        assert res.data["summary"].endswith("다음 주도 지금처럼 하면 돼요.")
        sent = fake_llm.sent()["messages"][1]["content"]
        assert SECRET_TITLE not in sent and "관악로" not in sent and "37.46" not in sent

    def test_in_progress_week_never_calls(self, user, fake_llm):
        client = APIClient()
        client.force_authenticate(user=user)
        res = client.get(f"/api/reports/weekly?week={timezone.localdate().isoformat()}")
        assert res.data["summary_source"] == summary.SOURCE_TEMPLATE
        assert res.data["summary"].startswith("진행 중인 주라")
        assert fake_llm.calls == 0


# ---------------------------------------------------------------------------
# 확인 명령
# ---------------------------------------------------------------------------


class TestProbeCommand:

    def test_sample_facts_have_the_fixed_keys(self):
        assert tuple(SAMPLE_FACTS) == summary.FACT_KEYS

    def test_without_settings_it_says_so_and_never_calls(self):
        out = io.StringIO()
        with pytest.raises(SystemExit) as exit_info:
            call_command("probe_report_summary", stdout=out)
        assert exit_info.value.code == 1
        assert "설정 없음" in out.getvalue()

    def test_with_settings_it_checks_one_reply(self, fake_llm):
        fake_llm.reply = summary.render_template(SAMPLE_FACTS)
        out = io.StringIO()
        call_command("probe_report_summary", stdout=out)
        printed = out.getvalue()
        assert "통과" in printed
        assert "api.openai.com" in printed
        assert "sk-test-not-a-real-key" not in printed
        assert fake_llm.calls == 1

    def test_failed_check_exits_with_one(self, fake_llm):
        fake_llm.reply = summary.render_template(SAMPLE_FACTS).replace("83%", "84%")
        out = io.StringIO()
        with pytest.raises(SystemExit) as exit_info:
            call_command("probe_report_summary", stdout=out)
        assert exit_info.value.code == 1
        assert "invented_number:84" in out.getvalue()
