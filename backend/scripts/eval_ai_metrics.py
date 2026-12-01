"""AI 모듈 평가 지표를 운영 DB 의 실제 기록으로 계산한다 (읽기 전용).

    $env:DATABASE_URL="postgresql://..."   # 공용 Neon (direct)
    python scripts/eval_ai_metrics.py --out eval_ai_metrics.json

아무것도 쓰지 않는다(SELECT 만). 출력은 집계 숫자뿐이고 이메일·좌표·일정 제목은 넣지 않는다.

지표
- 준비 MAE: 그 아침의 GPS 준비 실측(`gps_prep_by_event`) vs
    · 학습: 결정 시점 계획(`decision_revision`)의 prep_minutes
    · 기준선: 온보딩 준비 시간(`Profile.onboarding_prep_min`, 없으면 30분)
- 이동 MAE: 그 일정의 첫 GPS 출발 → 첫 GPS 도착 실측 vs
    · 학습: 결정 시점 계획의 travel_minutes
    · 기준선: 결정 시점 카카오 원값(route_minutes_raw)
  학습 재료와 같은 규칙으로 거른다: 오차 150m 초과, "안 감", 출발 뒤 경로 변경, 비율 0.25~4 밖은 뺀다.
- 정시 확률 보정도: 결정 시점 계획의 on_time_probability vs 실제 도착(첫 도착 기록, GPS 우선)이
  일정 시작 이전인지. 확률 구간별 평균 예측과 실제 정시율.
- 정시율: 같은 일정들의 실제 정시율.
- 주차별(일정 시작 ISO 주) 준비·이동 MAE.

테스트 계정(purge_test_accounts.py 의 접두 + qa-ui / qa_ / tmp_)은 뺀다.
Partly AI-generated (Claude)
"""

import argparse
import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone as dj_tz  # noqa: E402

from apps.events.models import Event  # noqa: E402
from apps.observations.models import TripObservation, TripReroute  # noqa: E402
from apps.planning.history import decision_revisions  # noqa: E402
from apps.planning.prep_observations import gps_prep_by_event  # noqa: E402

TEST_PREFIXES = ("depcheck_", "dbprobe_", "tester_", "ev_a_", "ev_b_", "obs_a_", "obs_b_",
                 "rt_", "origin_", "tz_", "qa-ui", "qa_", "tmp_")
FALLBACK_PREP = 30
MAX_ACC = 150.0


def mean(xs):
    return round(st.mean(xs), 2) if xs else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="eval_ai_metrics.json")
    ap.add_argument("--exclude-late-on", action="append", default=[],
                    help="이 날짜(YYYY-MM-DD, KST)에 시작해 지각한 일정을 모든 지표에서 뺀다. 여러 번 줄 수 있다")
    args = ap.parse_args()

    User = get_user_model()
    users = [u for u in User.objects.all() if not (u.email or "").lower().startswith(TEST_PREFIXES)]
    user_ids = [u.id for u in users]

    # ---- 준비
    prep_rows = []  # (event_id, actual, learned, baseline)
    for u in users:
        pairs = gps_prep_by_event(u.id)
        if not pairs:
            continue
        prof = getattr(u, "profile", None)
        base = (getattr(prof, "onboarding_prep_min", None) or FALLBACK_PREP)
        revs = decision_revisions([e for e, _ in pairs])
        for eid, actual in pairs:
            rev = revs.get(eid)
            if rev is None or rev.prep_minutes is None:
                continue
            prep_rows.append((eid, u.id, float(actual), float(rev.prep_minutes), float(base)))

    # ---- 이동 / 정시
    obs = (TripObservation.objects.filter(user_id__in=user_ids)
           .exclude(event__skipped_at__isnull=False)
           .order_by("event_id", "observed_at")
           .values_list("event_id", "kind", "detector", "observed_at", "accuracy_m"))
    first_dep_gps, first_arr_gps, first_arr_any = {}, {}, {}
    for eid, kind, det, at, acc in obs:
        if kind == TripObservation.Kind.ARRIVE:
            first_arr_any.setdefault(eid, at)
        if det != TripObservation.Detector.GPS or acc is None or acc > MAX_ACC:
            continue
        if kind == TripObservation.Kind.DEPART:
            first_dep_gps.setdefault(eid, at)
        elif kind == TripObservation.Kind.ARRIVE:
            first_arr_gps.setdefault(eid, at)

    rerouted = defaultdict(list)
    for eid, at in TripReroute.objects.filter(event_id__in=list(first_dep_gps)).values_list("event_id", "rerouted_at"):
        rerouted[eid].append(at)

    events = {e.id: e for e in Event.objects.filter(id__in=set(first_dep_gps) | set(first_arr_any))}
    revs = decision_revisions(list(events))

    # 지정한 날짜에 지각한 일정은 모든 지표에서 뺀다.
    prep_eids = [r[0] for r in prep_rows]
    for ev in Event.objects.filter(id__in=set(prep_eids) - set(events)):
        events[ev.id] = ev
    excluded = set()
    for eid, ev in events.items():
        if dj_tz.localtime(ev.start_at).date().isoformat() in args.exclude_late_on:
            arr = first_arr_any.get(eid)
            if arr is not None and arr > ev.start_at:
                excluded.add(eid)
    prep_rows = [r for r in prep_rows if r[0] not in excluded]

    travel_rows = []  # (eid, uid, actual, learned, raw)
    for eid, dep in first_dep_gps.items():
        arr = first_arr_gps.get(eid)
        rev = revs.get(eid)
        if eid in excluded or arr is None or rev is None or arr <= dep:
            continue
        if any(at >= dep for at in rerouted.get(eid, [])):
            continue
        actual = (arr - dep).total_seconds() / 60
        if actual < 1 or not rev.route_minutes_raw or rev.travel_minutes is None:
            continue
        if not (0.25 <= actual / rev.route_minutes_raw <= 4):
            continue
        travel_rows.append((eid, events[eid].user_id, actual, float(rev.travel_minutes), float(rev.route_minutes_raw)))

    cal_rows = []  # (eid, prob%, on_time)
    ontime_all = []
    for eid, arr in first_arr_any.items():
        ev = events.get(eid)
        rev = revs.get(eid)
        if ev is None or eid in excluded:
            continue
        on_time = arr <= ev.start_at
        ontime_all.append(on_time)
        if rev is not None and rev.on_time_probability is not None:
            cal_rows.append((eid, rev.on_time_probability, on_time))

    def week_of(eid):
        ev = events.get(eid) or Event.objects.only("start_at").get(id=eid)
        y, w, _ = dj_tz.localtime(ev.start_at).isocalendar()
        return f"{y}-W{w:02d}"

    weekly = defaultdict(lambda: {"prep_learned": [], "prep_base": [], "travel_learned": [], "travel_raw": []})
    for eid, _, a, l, b in prep_rows:
        k = week_of(eid)
        weekly[k]["prep_learned"].append(abs(l - a))
        weekly[k]["prep_base"].append(abs(b - a))
    for eid, _, a, l, r in travel_rows:
        k = week_of(eid)
        weekly[k]["travel_learned"].append(abs(l - a))
        weekly[k]["travel_raw"].append(abs(r - a))

    buckets = [(0, 50), (50, 70), (70, 80), (80, 90), (90, 95), (95, 101)]
    cal = []
    for lo, hi in buckets:
        rs = [(p, o) for _, p, o in cal_rows if lo <= p < hi]
        if rs:
            cal.append({"bucket": f"{lo}-{min(hi, 100)}%", "n": len(rs),
                        "predicted": round(st.mean(p for p, _ in rs) / 100, 3),
                        "actual": round(st.mean(1.0 if o else 0.0 for _, o in rs), 3)})

    out = {
        "generated_at": dj_tz.localtime().isoformat(),
        "users_counted": len(users),
        "excluded_late_on": args.exclude_late_on,
        "excluded_events": len(excluded),
        "users_with_prep_samples": len({r[1] for r in prep_rows}),
        "users_with_travel_samples": len({r[1] for r in travel_rows}),
        "prep": {"n": len(prep_rows),
                 "mae_learned": mean([abs(l - a) for _, _, a, l, _ in prep_rows]),
                 "mae_baseline_onboarding": mean([abs(b - a) for _, _, a, _, b in prep_rows])},
        "travel": {"n": len(travel_rows),
                   "mae_learned": mean([abs(l - a) for _, _, a, l, _ in travel_rows]),
                   "mae_baseline_kakao": mean([abs(r - a) for _, _, a, _, r in travel_rows])},
        "on_time": {"n": len(ontime_all), "rate": mean([1.0 if o else 0.0 for o in ontime_all])},
        "calibration": {"n": len(cal_rows), "buckets": cal,
                        "max_gap": (round(max(abs(b["predicted"] - b["actual"]) for b in cal), 3) if cal else None)},
        "weekly": {k: {m: {"n": len(v), "mae": mean(v)} for m, v in d.items()} for k, d in sorted(weekly.items())},
    }
    text = json.dumps(out, ensure_ascii=False, indent=1)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
