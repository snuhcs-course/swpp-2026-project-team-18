"""앱 DTO 필드 이름이 서버 응답과 실제로 맞는지 확인한다.

## 왜 별도 검사가 필요한가

앱은 **Gson** 으로 역직렬화한다. Gson 은 JSON 에 없는 필드를 조용히 null 로
두고, 이름이 어긋난 필드도 조용히 버린다. **예외가 나지 않는다.** 그래서
`@SerializedName("prep_breakdown")` 을 `prepBreakdown` 으로 잘못 적어도 앱은
정상 동작하는 것처럼 보이고, 화면에만 값이 비어 보인다. 그 증상은 "서버가 아직
안 주는 것" 과 구별되지 않는다.

실제로 이 프로젝트에서 `confidence_basis` 와 `prep_breakdown` 이 서버에는
있는데 앱 DTO 에는 없어서 몇 주 동안 버려지고 있었다. 근거 카드가 비어 있는
이유를 "학습이 덜 됐다" 로 오해했다.

## 무엇을 하는가

1. 앱의 Kotlin 파일에서 DTO 의 **와이어 이름**을 뽑는다
   (`@SerializedName("x")` 가 있으면 그 값, 없으면 프로퍼티 이름).
2. 실제 서버 응답에 그 이름이 **모두** 있는지 본다.
3. 반대로 서버가 주는데 앱이 안 읽는 필드도 알려준다(경고).
4. 앱이 **보내는** 필드 이름이 서버에 실제로 먹히는지 확인한다.
5. 0.21.0 · 0.22.0 API(iter4 · 11-19 요청, P28 · N34)도 같은 방식으로 본다. 카카오 없이 도는 것은
   여기서, 계산된 알람(카카오)이 있어야 하는 것은 `apps/common/tests/test_app_contract.py` 가 카카오를
   가짜로 바꿔 pytest 에서 본다. 두 곳이 같은 DTO 파서(`_kotlin_dto.py`)를 쓴다.

## 쓰는 법

    python scripts/check_app_contract.py
    python scripts/check_app_contract.py --base https://justintime-api.onrender.com
"""

from __future__ import annotations

# --- 공용 DB 보호 -----------------------------------------------------------
# 이 스크립트는 검증용 계정·블록·일정을 만든다. 공용 DB 에서 돌리면 팀 전체가
# 보는 목록이 테스트 데이터로 채워진다. 근거는 scripts/_local_guard.py 상단.
import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _local_guard import require_local_database  # noqa: E402

require_local_database()
# ---------------------------------------------------------------------------

import argparse  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import uuid  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

import requests  # noqa: E402

KST = timezone(timedelta(hours=9))

HOME = {"lat": 37.484267, "lng": 126.929745, "label": "신림역"}
DEST = {"name": "서울대학교 관악캠퍼스", "lat": 37.459786, "lng": 126.951124}

passed = failed = skipped = 0
_notes: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> bool:
    global passed, failed
    if ok:
        passed += 1
        print(f"[ OK ] {label}")
    else:
        failed += 1
        _notes.append(label)
        print(f"[FAIL] {label}")
    if detail:
        print(f"       {detail}")
    return ok


def skip(label: str, why: str):
    global skipped
    skipped += 1
    print(f"[SKIP] {label}  ({why})")


def warn(label: str, detail: str = ""):
    print(f"[WARN] {label}")
    if detail:
        print(f"       {detail}")


# ---------------------------------------------------------------------------
# Kotlin DTO 파서 — pytest 계약 검사(apps/common/tests/test_app_contract.py)와 같이 쓴다
# ---------------------------------------------------------------------------
from _kotlin_dto import APP_SRC, dto_wire_names, literals  # noqa: E402


def compare(label: str, expected: list[str], payload: dict, *, ignore: set[str] = frozenset()):
    """앱이 기대하는 필드가 응답에 모두 있는지. 남는 필드는 경고만."""
    want = [n for n in expected if n not in ignore]
    missing = [n for n in want if n not in payload]
    check(
        f"{label}: 앱이 읽는 {len(want)}개 필드가 응답에 모두 있음",
        not missing,
        f"빠진 필드={missing}" if missing else f"필드={want}",
    )

    extra = [k for k in payload if k not in expected]
    if extra:
        warn(
            f"{label}: 서버가 주지만 앱이 읽지 않는 필드 {len(extra)}개",
            f"{extra} — Gson 이 조용히 버린다. 필요하면 DTO 에 추가할 것",
        )


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token: str | None = None

    def __call__(self, path: str, method: str = "GET", body=None, auth: bool = True):
        headers = {"Content-Type": "application/json"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        res = requests.request(
            method,
            f"{self.base}{path}",
            headers=headers,
            data=json.dumps(body) if body is not None else None,
            timeout=120,
        )
        try:
            return res.status_code, res.json()
        except ValueError:
            return res.status_code, {"_raw": res.text[:300]}


def register(api: Api) -> str:
    email = f"ctrchk_{uuid.uuid4().hex[:8]}@example.com"
    st, body = api(
        "/api/auth/register",
        "POST",
        {
            "email": email,
            "nickname": "계약확인",
            "password": "Jq4-amber-lantern-77",
            "password_confirm": "Jq4-amber-lantern-77",
            "terms_agreed": True,
        },
        auth=False,
    )
    if st != 201:
        raise SystemExit(f"계정 생성 실패 {st}: {body}")
    api.token = body["access"]
    return email


# ---------------------------------------------------------------------------
# 0.21.0 · 0.22.0 API (P28 · N34) — Partly AI-generated (Claude)
# ---------------------------------------------------------------------------
REMOTE = APP_SRC / "data" / "remote"
REPOSITORY = APP_SRC / "data" / "repository"
# 해요체가 아닌 끝맺음. 앱은 `message` 를 그대로 보여 준다(N56).
_NOT_POLITE = re.compile(r"(습니다|입니다|합니다|십시오|하세요)")


def raw(base: str, path: str, method: str = "GET", body=None, token: str | None = None):
    """헤더까지 봐야 하는 요청(`Retry-After`). `(status, json, headers)`."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    res = requests.request(
        method, f"{base.rstrip('/')}{path}", headers=headers,
        data=json.dumps(body) if body is not None else None, timeout=120,
    )
    try:
        payload = res.json()
    except ValueError:
        payload = {"_raw": res.text[:300]}
    return res.status_code, payload, res.headers


def error_of(body) -> dict:
    return (body or {}).get("error") or {}


def polite(message) -> bool:
    return bool(message) and not _NOT_POLITE.search(message)


def check_iter4_apis(api: Api, base: str, event_id: int, plan_ok: bool) -> None:
    """앱 0.21.0 · 0.22.0 이 읽고 보내는 이름을 서버 응답과 맞춘다. 카카오를 부르지 않는다."""
    events_api = REMOTE / "EventsApi.kt"
    check_profile_guide(api, events_api)
    check_saved_place_labels(api)
    check_recurrence_scope(api, events_api)
    check_alarm_control(api, events_api, event_id, plan_ok)
    check_risk_options(api, event_id, plan_ok)
    check_learning_reset(api)
    check_inquiry(api)
    check_route_history(api, events_api)
    check_login_lock(base)


def check_profile_guide(api: Api, events_api) -> None:
    print("\n[8] 프로필 — ProfileDto · 첫 실행 안내 본 시각 (BE-H4)")
    profile_fields = dto_wire_names(events_api, "ProfileDto")
    profile_write = dto_wire_names(events_api, "ProfileUpdateRequest")
    check(
        "ProfileDto 가 intro_seen_at · coachmark_seen_at 을 읽는다",
        {"intro_seen_at", "coachmark_seen_at"} <= set(profile_fields),
        f"{profile_fields}",
    )
    st, prof = api("/api/profile")
    if check("프로필 200", st == 200, f"status={st}"):
        # 집을 바꿀 때만 다시 계산한 계획 수를 준다. GET 에는 없는 것이 정상이다.
        compare("프로필", profile_fields, prof, ignore={"recomputed_plans"})
    seen = datetime.now(KST).replace(microsecond=0).isoformat()
    body = {"intro_seen_at": seen, "coachmark_seen_at": seen}
    check(
        "앱 프로필 쓰기 DTO 이름과 본문이 일치",
        set(body) <= set(profile_write),
        f"앱={sorted(profile_write)} 요청={sorted(body)}",
    )
    st, prof = api("/api/profile", "PATCH", body)
    prof = prof or {}
    check("본 시각 PATCH 200", st == 200, f"status={st} body={str(prof)[:160]}")
    check(
        "본 시각이 저장돼 돌아온다",
        bool(prof.get("intro_seen_at")) and bool(prof.get("coachmark_seen_at")),
        f"intro={prof.get('intro_seen_at')!r} coachmark={prof.get('coachmark_seen_at')!r}",
    )
    check(
        "보내지 않은 칸은 그대로다 (BE-H4 리뷰)",
        prof.get("home_label") == HOME["label"],
        f"home_label={prof.get('home_label')!r}",
    )


def check_saved_place_labels(api: Api) -> None:
    print("\n[9] 저장한 집 — SavedPlacesListDto · renamed (BE-H9)")
    saved_api = REMOTE / "SavedPlacesApi.kt"
    place_fields = dto_wire_names(saved_api, "SavedPlaceDto")
    list_fields = dto_wire_names(saved_api, "SavedPlacesListDto")
    renamed_fields = dto_wire_names(saved_api, "SavedPlaceRenamedDto")
    input_fields = dto_wire_names(saved_api, "SavedPlaceInput")
    duplicate_code = literals(
        REPOSITORY / "SavedPlacesRepository.kt", r'CODE_LABEL_DUPLICATE\s*=\s*"([^"]+)"'
    )
    check("SavedPlacesListDto 가 renamed 를 읽는다", "renamed" in list_fields, f"{list_fields}")
    first = {
        "label": "본가", "lat": 37.5000, "lng": 126.9300, "name": "본가 아파트",
        "client_uuid": f"ctr-home-{uuid.uuid4().hex[:8]}",
    }
    check(
        "앱 저장한 집 쓰기 DTO 이름과 본문이 일치",
        set(first) <= set(input_fields),
        f"앱={sorted(input_fields)} 요청={sorted(first)}",
    )
    st, place = api("/api/saved-places/", "POST", first)
    if check("저장한 집 추가 201", st == 201, f"status={st} body={str(place)[:160]}"):
        compare("저장한 집", place_fields, place)
    second = dict(first, lat=37.5100, lng=126.9400, client_uuid=f"ctr-home-{uuid.uuid4().hex[:8]}")
    st, err = api("/api/saved-places/", "POST", second)
    check(
        "같은 이름은 409, 코드는 앱이 아는 값",
        st == 409 and bool(duplicate_code) and error_of(err).get("code") == duplicate_code[0],
        f"status={st} code={error_of(err).get('code')!r} 앱={duplicate_code}",
    )
    check(
        "이름 겹침 문구가 label 칸에 붙는다",
        "label" in (error_of(err).get("details") or {}),
        f"details={error_of(err).get('details')}",
    )
    st, listed = api("/api/saved-places/bulk/", "POST", {"items": [second]})
    if check("기기 목록 올리기 200", st == 200, f"status={st} body={str(listed)[:160]}"):
        compare("저장한 집 목록", list_fields, listed)
        renamed = (listed or {}).get("renamed") or []
        check("겹친 이름은 번호를 붙여 알린다", len(renamed) == 1, f"renamed={renamed}")
        if renamed:
            compare("이름 바꾼 항목", renamed_fields, renamed[0])
            check(
                "번호 붙인 이름과 보낸 이름",
                renamed[0].get("label") == "본가 2" and renamed[0].get("requested_label") == "본가",
                f"{renamed[0]}",
            )


def check_recurrence_scope(api: Api, events_api) -> None:
    print("\n[10] 반복 일정 — scope=following 수정·삭제 (BE-A2)")
    scope_source = REPOSITORY / "RecurrenceScope.kt"
    following = literals(scope_source, r'FOLLOWING\("([^"]+)"\)')
    body_key = literals(scope_source, r'addProperty\("([^"]+)",\s*EventScope\.FOLLOWING')
    query_key = literals(events_api, r'@Query\("([^"]+)"\)\s*scope:')
    if not check(
        "앱이 보내는 범위 이름을 읽었다",
        # 0.23.0: `clearAlarmTime` 도 같은 `@Query("scope")` 를 쓴다. 이름이 하나로 같은지만 본다.
        following == ["following"] and body_key == ["scope"] and set(query_key) == {"scope"},
        f"값={following} 본문 키={body_key} 쿼리 키={query_key}",
    ):
        return
    first_day = (datetime.now(KST) + timedelta(days=1)).replace(
        hour=7, minute=30, second=0, microsecond=0
    )
    st, series = api(
        "/api/events", "POST",
        {"title": "반복 확인", "start_at": first_day.isoformat(), "place": DEST,
         "repeat_weekdays": list(range(7))},
    )
    if not check("반복 일정 생성 201", st == 201, f"status={st} body={str(series)[:160]}"):
        return
    recurrence = series.get("recurrence_id")
    check(
        "recurrence_id · repeat_weekdays 가 있다",
        recurrence is not None and series.get("repeat_weekdays") == list(range(7)),
        f"recurrence_id={recurrence} repeat_weekdays={series.get('repeat_weekdays')}",
    )

    def all_events() -> list[dict]:
        _, page = api("/api/events?limit=100")
        return (page or {}).get("results", [])

    rows = sorted(
        (e for e in all_events() if e.get("recurrence_id") == recurrence), key=lambda e: e["start_at"]
    )
    if not check("회차가 여러 개 펼쳐졌다", len(rows) >= 4, f"n={len(rows)}"):
        return
    # 제목만 바꾼다. 경로를 다시 풀지 않아 카카오 키가 있어도 쿼터를 쓰지 않는다. 가운데 회차에서 나누면
    # 뒤 회차는 새 규칙(`recurrence_id`)으로 옮겨 간다(id 는 그대로). 그래서 아래는 id 로 찾는다.
    body = {"title": "반복 확인 (이후)", body_key[0]: following[0]}
    st, edited = api(f"/api/events/{rows[1]['id']}", "PATCH", body)
    check("scope=following PATCH 200", st == 200, f"status={st} body={str(edited)[:160]}")
    check(
        "응답은 이 회차의 일정 객체 · 새 반복 id",
        (edited or {}).get("id") == rows[1]["id"] and (edited or {}).get("recurrence_id") is not None,
        f"id={(edited or {}).get('id')} recurrence_id={(edited or {}).get('recurrence_id')}",
    )
    titles = {e["id"]: e["title"] for e in all_events()}
    check(
        "앞 회차는 그대로, 이 회차부터 바뀐다",
        titles.get(rows[0]["id"]) == "반복 확인"
        and all(titles.get(r["id"]) == "반복 확인 (이후)" for r in rows[1:]),
        f"{[titles.get(r['id']) for r in rows]}",
    )
    st, _ = api(f"/api/events/{rows[2]['id']}?{query_key[0]}={following[0]}", "DELETE")
    check("scope=following DELETE 204", st == 204, f"status={st}")
    left = {e["id"] for e in all_events()}
    check(
        "이 회차부터 뒤는 지워지고 앞은 남는다",
        {rows[0]["id"], rows[1]["id"]} <= left and not any(r["id"] in left for r in rows[2:]),
        f"남은={[r['id'] in left for r in rows]}",
    )
    st, err = api(f"/api/events/{rows[0]['id']}", "PATCH", {"title": "x", body_key[0]: "all"})
    check(
        "모르는 scope 는 400 · details.scope",
        st == 400 and "scope" in (error_of(err).get("details") or {}),
        f"status={st} details={error_of(err).get('details')}",
    )


def check_alarm_control(api: Api, events_api, event_id: int, plan_ok: bool) -> None:
    print("\n[11] 알람 직접 제어 — alarm/time · confirm · proposal (BE-H3)")
    time_req = dto_wire_names(events_api, "AlarmTimeRequest")
    confirm_req = dto_wire_names(events_api, "AlarmConfirmRequest")
    answer_req = dto_wire_names(events_api, "AlarmProposalAnswer")
    proposal_codes = set(literals(
        APP_SRC / "ui" / "home" / "HomeViewModel.kt",
        r'"(no_alarm_proposal|alarm_proposal_changed|alarm_proposal_expired)"',
    ))
    if not check(
        "앱 요청 이름을 읽었다",
        time_req in (["alarm_at"], ["alarm_at", "scope"]) and confirm_req == ["alarm_at"] and answer_req == ["proposed_alarm_at"],
        f"time={time_req} confirm={confirm_req} answer={answer_req}",
    ):
        return
    _, event = api(f"/api/events/{event_id}")
    plan = (event or {}).get("alarm_plan") or {}
    if not (plan_ok and plan.get("alarm_at")):
        # 카카오가 없으면 계획이 `route_failed` 다. 경로와 오류 모양만 본다. 계산된 계획으로 하는 검사는
        # pytest(`apps/common/tests/test_app_contract.py`)가 카카오를 가짜로 바꿔 한다. 시각 범위 검사가
        # 계획 검사보다 먼저라 일정 시작 한 시간 전을 보낸다.
        start = datetime.fromisoformat((event or {}).get("start_at"))
        st, err = api(
            f"/api/events/{event_id}/alarm/time", "PUT",
            {time_req[0]: (start - timedelta(hours=1)).isoformat()},
        )
        check(
            "계획이 없으면 409 alarm_unavailable (경로가 연결돼 있다)",
            st == 409 and error_of(err).get("code") == "alarm_unavailable"
            and polite(error_of(err).get("message")),
            f"status={st} body={str(err)[:160]}",
        )
        skip("알람 직접 제어 응답 필드", "계산된 계획이 없다 — pytest test_app_contract 가 본다")
        return
    alarm_fields = dto_wire_names(events_api, "AlarmPlanDto")
    picked = (datetime.fromisoformat(plan["alarm_at"]) + timedelta(minutes=10)).isoformat()
    st, body = api(f"/api/events/{event_id}/alarm/time", "PUT", {time_req[0]: picked})
    new_plan = (body or {}).get("alarm_plan") or {}
    check("직접 정한 시각 저장 200", st == 200, f"status={st} body={str(body)[:160]}")
    compare("직접 정한 뒤 알람 계획", alarm_fields, new_plan)
    check("alarm_source=user", new_plan.get("alarm_source") == "user", f"{new_plan.get('alarm_source')}")
    st, body = api(f"/api/events/{event_id}/alarm/confirm", "POST", {confirm_req[0]: None})
    check(
        "확인 200 · alarm_confirmed",
        st == 200 and ((body or {}).get("alarm_plan") or {}).get("alarm_confirmed") is True,
        f"status={st}",
    )
    st, body = api(f"/api/events/{event_id}/alarm/time", "DELETE")
    check(
        "추천으로 되돌리기 200",
        st == 200 and ((body or {}).get("alarm_plan") or {}).get("alarm_source") == "recommended",
        f"status={st}",
    )
    st, err = api(f"/api/events/{event_id}/alarm/proposal/reject", "POST", {answer_req[0]: None})
    check(
        "제안이 없으면 409, 코드는 앱이 아는 값",
        st == 409 and error_of(err).get("code") in proposal_codes,
        f"status={st} code={error_of(err).get('code')!r} 앱={sorted(proposal_codes)}",
    )


def check_risk_options(api: Api, event_id: int, plan_ok: bool) -> None:
    print("\n[12] 위험 옵션 — RiskOptionsDto (BE-H3c · H3e)")
    risk_fields = dto_wire_names(REMOTE / "RiskOptionsDto.kt", "RiskOptionsDto")
    check(
        "RiskOptionsDto 가 recommended_key · probability_table 을 읽는다",
        {"recommended_key", "probability_table"} <= set(risk_fields),
        f"{risk_fields}",
    )
    st, risk = api(f"/api/events/{event_id}/risk-options")
    if not check("위험 옵션 200", st == 200, f"status={st} body={str(risk)[:160]}"):
        return
    compare("위험 옵션", risk_fields, risk)
    if not plan_ok:
        check(
            "계획이 없으면 이유를 말한다",
            polite(risk.get("unavailable_reason")) and risk.get("probability_table") is None,
            f"reason={risk.get('unavailable_reason')!r}",
        )


def check_learning_reset(api: Api) -> None:
    print("\n[13] 쌓인 기록 초기화 — LearningResetResponse (BE-RESET)")
    reset_fields = dto_wire_names(REMOTE / "AuthApi.kt", "LearningResetResponse")
    st, reset = api("/api/auth/me/learning/reset", "POST")
    if not check("초기화 200", st == 200, f"status={st} body={str(reset)[:160]}"):
        return
    compare("초기화 응답", reset_fields, reset)
    deleted = (reset or {}).get("deleted") or {}
    check(
        "deleted 는 이름 → 정수 (앱 Map<String, Int>)",
        bool(deleted) and all(isinstance(v, int) for v in deleted.values()),
        f"deleted={deleted}",
    )


def check_inquiry(api: Api) -> None:
    print("\n[14] 문의하기 — InquiryRequest / InquiryResponse (BE-H4b)")
    support_api = REMOTE / "SupportApi.kt"
    inquiry_req = dto_wire_names(support_api, "InquiryRequest")
    inquiry_res = dto_wire_names(support_api, "InquiryResponse")
    body = {
        "message": "계약 확인용 문의예요. 답하지 않아도 돼요.",
        "reply_email": "contract-check@example.com",
        "app_version": "0.22.0",
        "device": "contract check",
    }
    check(
        "앱 문의 DTO 이름과 본문이 일치",
        set(body) == set(inquiry_req),
        f"앱={sorted(inquiry_req)} 요청={sorted(body)}",
    )
    st, sent = api("/api/support/inquiries", "POST", body)
    if check("문의 201", st == 201, f"status={st} body={str(sent)[:160]}"):
        compare("문의 응답", inquiry_res, sent)
    st, err = api("/api/support/inquiries", "POST", dict(body, message="짧아요"))
    check(
        "짧은 문의는 400 · details.message 문구",
        st == 400 and "message" in (error_of(err).get("details") or {}),
        f"status={st} details={error_of(err).get('details')}",
    )


def check_route_history(api: Api, events_api) -> None:
    print("\n[15] 다녀온 경로 — RouteHistoryResponse")
    history_fields = dto_wire_names(events_api, "RouteHistoryResponse")
    st, history = api("/api/routes/history?sort=recent&limit=10")
    if check("다녀온 경로 200", st == 200, f"status={st} body={str(history)[:160]}"):
        compare("다녀온 경로", history_fields, history)
        # 새 계정은 지난 일정이 없어 비어 있다. 항목 필드는 pytest(test_app_contract)가 본다.
        check("results 가 목록", isinstance((history or {}).get("results"), list), f"{history}")
    st, err = api("/api/routes/history?sort=oldest")
    check(
        "모르는 sort 는 400 · details.sort",
        st == 400 and "sort" in (error_of(err).get("details") or {}),
        f"status={st}",
    )


def check_login_lock(base: str) -> None:
    print("\n[16] 로그인 잠금 — details.remaining_attempts · locked_until (BE-A3)")
    detail_keys = set(literals(REPOSITORY / "AuthRepository.kt", r'details\?\.get\("([^"]+)"\)'))
    check(
        "앱이 읽는 오류 details 키",
        {"remaining_attempts", "locked_until", "retry_after_seconds"} <= detail_keys,
        f"{sorted(detail_keys)}",
    )
    email = register(Api(base))
    wrong = {"email": email, "password": "Wrong-password-0"}
    st, err, _ = raw(base, "/api/auth/token", "POST", wrong)
    remaining = (error_of(err).get("details") or {}).get("remaining_attempts")
    check(
        "틀리면 401 · remaining_attempts 정수",
        st == 401 and isinstance(remaining, int),
        f"status={st} details={error_of(err).get('details')}",
    )
    headers = {}
    for _ in range(10):
        st, err, headers = raw(base, "/api/auth/token", "POST", wrong)
        if st != 401:
            break
    details = error_of(err).get("details") or {}
    check(
        "여러 번 틀리면 423 account_locked",
        st == 423 and error_of(err).get("code") == "account_locked",
        f"status={st} code={error_of(err).get('code')!r}",
    )
    check(
        "423 details 에 locked_until(문자열) · retry_after_seconds(정수)",
        isinstance(details.get("locked_until"), str)
        and isinstance(details.get("retry_after_seconds"), int),
        f"details={details}",
    )
    check("423 에 Retry-After 헤더", bool(headers.get("Retry-After")), f"{headers.get('Retry-After')!r}")

    # 토큰이 없을 때의 공통 문구(N56 · AT-75). 전에는 "자격 인증 데이터가 제공되지 않았습니다." 였다.
    st, err, _ = raw(base, "/api/events")
    check(
        "토큰 없이 401 문구가 해요체다 (N56)",
        st == 401 and polite(error_of(err).get("message")),
        f"status={st} message={error_of(err).get('message')!r}",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    base = parser.parse_args().base

    print("=" * 74)
    print(f"앱 ↔ 서버 필드 계약 확인: {base}")
    print("=" * 74)

    events_api = APP_SRC / "data" / "remote" / "EventsApi.kt"
    routines_api = APP_SRC / "data" / "remote" / "RoutinesApi.kt"
    for path in (events_api, routines_api):
        if not path.exists():
            raise SystemExit(f"앱 소스를 찾지 못했다: {path}")

    # --- 0. DTO 선언 읽기 -------------------------------------------------
    print("\n[0] 앱 DTO 선언")
    alarm_fields = dto_wire_names(events_api, "AlarmPlanDto")
    prep_fields = dto_wire_names(events_api, "PrepBlockDto")
    event_fields = dto_wire_names(events_api, "EventDto")
    block_fields = dto_wire_names(routines_api, "RoutineBlockDto")
    block_write = dto_wire_names(routines_api, "RoutineBlockWriteRequest")
    event_blocks = dto_wire_names(routines_api, "EventBlocksResponse")

    check("AlarmPlanDto 파싱", len(alarm_fields) >= 20, f"{len(alarm_fields)}개 {alarm_fields}")
    check("PrepBlockDto 파싱", len(prep_fields) >= 8, f"{len(prep_fields)}개 {prep_fields}")
    check("RoutineBlockDto 파싱", len(block_fields) >= 12, f"{len(block_fields)}개 {block_fields}")
    check("RoutineBlockWriteRequest 파싱", len(block_write) >= 6, f"{block_write}")

    # 근거 카드가 이 두 필드로 동작한다. 이름이 빠지면 화면이 조용히 빈다.
    check(
        "AlarmPlanDto 가 confidence_basis 를 읽는다",
        "confidence_basis" in alarm_fields,
        f"{alarm_fields}",
    )
    check(
        "AlarmPlanDto 가 prep_breakdown 을 읽는다",
        "prep_breakdown" in alarm_fields,
        f"{alarm_fields}",
    )

    api = Api(base)
    st, _ = api("/api/health", auth=False)
    if not check("health 200", st == 200, f"status={st}"):
        return 1

    register(api)
    api(
        "/api/profile",
        "PATCH",
        {
            "home_lat": HOME["lat"],
            "home_lng": HOME["lng"],
            "home_label": HOME["label"],
            "onboarding_prep_min": 30,
        },
    )

    # --- 1. 블록 쓰기 필드가 먹히는가 -------------------------------------
    print("\n[1] 블록 생성 — 앱이 보내는 이름이 서버에 먹히는가")
    payload = {
        "name": "샤워",
        "default_min_minutes": 12,
        "default_max_minutes": 18,
        "drop_cost": "large",
        "parallelizable": False,
        "included_by_default": True,
    }
    check(
        "앱 쓰기 DTO 의 이름이 요청 본문과 일치",
        set(payload) <= set(block_write),
        f"앱={sorted(block_write)} 요청={sorted(payload)}",
    )
    st, shower = api("/api/routines/blocks", "POST", payload)
    if not check("블록 생성 201", st == 201, f"status={st} body={str(shower)[:200]}"):
        return 1
    shower_id = shower["id"]

    # 서버가 값을 **그대로** 받았는지. 이름만 맞고 값이 무시되면 더 나쁘다.
    check(
        "drop_cost 가 저장됨",
        shower.get("drop_cost") == "large",
        f"drop_cost={shower.get('drop_cost')}",
    )
    check(
        "included_by_default 가 저장됨",
        shower.get("included_by_default") is True,
        f"{shower.get('included_by_default')}",
    )

    st, _ = api(
        "/api/routines/blocks",
        "POST",
        {
            "name": "아침 식사",
            "default_min_minutes": 8,
            "default_max_minutes": 15,
            "drop_cost": "none",
        },
    )
    check("두 번째 블록 생성 201", st == 201, f"status={st}")

    # 병렬 블록. 앱이 "병렬" 칩을 그리는 경로다.
    st, laundry = api(
        "/api/routines/blocks",
        "POST",
        {
            "name": "세탁기",
            "default_min_minutes": 5,
            "default_max_minutes": 5,
            "parallelizable": True,
            "drop_cost": "small",
        },
    )
    check("병렬 블록 생성 201", st == 201, f"status={st}")
    check(
        "parallelizable 가 저장됨",
        (laundry or {}).get("parallelizable") is True,
        f"{(laundry or {}).get('parallelizable')}",
    )

    # --- 2. 블록 목록 응답 모양 -------------------------------------------
    print("\n[2] 블록 목록 — RoutineBlockDto")
    st, blocks = api("/api/routines/blocks")
    check("목록 200", st == 200, f"status={st}")
    check(
        "생 배열이다 (Paged 아님)",
        isinstance(blocks, list),
        f"type={type(blocks).__name__} — 앱은 Response<List<RoutineBlockDto>> 로 받는다",
    )
    if isinstance(blocks, list) and blocks:
        # checked/explicit 는 일정 문맥에서만 온다. 목록에서는 없는 것이 정상이라
        # 앱 DTO 도 기본값 null 로 두었다.
        compare(
            "블록 목록",
            block_fields,
            blocks[0],
            ignore={"checked", "explicit"},
        )
    else:
        skip("블록 목록 필드 비교", "목록이 비었다")

    # --- 3. 일정 생성 + 알람 계획 -----------------------------------------
    print("\n[3] 알람 계획 — AlarmPlanDto / PrepBlockDto")
    start_at = (datetime.now(KST) + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    st, event = api(
        "/api/events",
        "POST",
        {
            "title": "계약 확인 일정",
            "start_at": start_at.isoformat(),
            "place": DEST,
            "tag_key": "class",
        },
    )
    if not check("일정 생성 201", st == 201, f"status={st} body={str(event)[:200]}"):
        return 1
    event_id = event["id"]

    # BE-15는 추후 구현이다. 앱은 이 선택적 배지가 없으면 표시하지 않는다.
    compare("일정", event_fields, event, ignore={"lateness_sensitivity"})

    plan = event.get("alarm_plan") or {}
    check("alarm_plan 이 있다", bool(plan), f"{str(plan)[:120]}")
    compare("알람 계획", alarm_fields, plan)

    # 좌표 자리에 배열이 아닌 값이 오면 Gson 이 **응답 전체**의 파싱을 깨뜨린다.
    # 일정 목록이 통째로 날아가고 화면은 "오프라인" 으로 떨어지는데, 서버는 200 을
    # 주고 있어서 서버 로그에 흔적이 없다. 실기기에서 그렇게 만났다(`route_path`
    # 의 JSON 기본값이 배열이 아니라 문자열이었다). 두 좌표 필드를 함께 본다.
    for name in ("route_path", "alt_route_path"):
        check(
            f"{name} 이 배열이다",
            isinstance(plan.get(name), list),
            f"{name}={type(plan.get(name)).__name__} {str(plan.get(name))[:80]}",
        )
    check(
        "alt_faster_minutes 는 정수이거나 null",
        plan.get("alt_faster_minutes") is None
        or isinstance(plan.get("alt_faster_minutes"), int),
        f"alt_faster_minutes={plan.get('alt_faster_minutes')!r}",
    )
    # 대안을 알릴 때는 "무엇이" 빠른지도 함께 와야 한다. 좌표만 오면 앱이 초록
    # 선을 뜻 없이 그리게 되고, 바로 위 진행 바의 초록(정시 도착)으로 읽힌다.
    if plan.get("alt_route_path"):
        check(
            "대안 좌표가 있으면 이름과 분도 함께 온다",
            bool(plan.get("alt_route_label")) and plan.get("alt_faster_minutes"),
            f"label={plan.get('alt_route_label')!r} "
            f"faster={plan.get('alt_faster_minutes')!r}",
        )

    # 앱이 문구를 분기하는 값이다. 서버가 모르는 값을 주면 앱이 기본 문구로
    # 떨어지면서 "이유를 알려준다" 는 약속이 조용히 깨진다.
    app_bases = {
        "observed",
        "point_estimate",
        "travel_variance_unknown",
        "prep_variance_unknown",
    }
    app_prep_sources = {
        "observed",
        "declared_range",
        "declared_point",
        "onboarding",
        "fixed",
    }

    if plan.get("status") == "ok":
        check(
            "confidence_basis 가 앱이 아는 4종 중 하나",
            plan.get("confidence_basis") in app_bases,
            f"basis={plan.get('confidence_basis')} 앱이 아는 값={sorted(app_bases)}",
        )
        check(
            "prep_source 가 앱이 아는 5종 중 하나",
            plan.get("prep_source") in app_prep_sources,
            f"prep_source={plan.get('prep_source')} 앱이 아는 값={sorted(app_prep_sources)}",
        )
        check(
            "확률이 null 이면 basis 가 이유를 말한다",
            plan.get("on_time_probability") is not None
            or plan.get("confidence_basis") != "observed",
            f"prob={plan.get('on_time_probability')} basis={plan.get('confidence_basis')}",
        )

        rows = plan.get("prep_breakdown") or []
        check(
            "prep_breakdown 이 블록 수만큼 있다",
            len(rows) == 3,
            f"n={len(rows)} rows={str(rows)[:200]}",
        )
        if rows:
            compare("준비 블록 내역", prep_fields, rows[0])
            check(
                "minutes 가 수치다",
                isinstance(rows[0].get("minutes"), (int, float)),
                f"minutes={rows[0].get('minutes')!r} — 앱은 Double 로 받는다",
            )
            check(
                "source 가 observed/declared 중 하나",
                all(r.get("source") in {"observed", "declared"} for r in rows),
                f"sources={[r.get('source') for r in rows]}",
            )
    else:
        skip("알람 계획 값 검증", f"status={plan.get('status')} — 카카오 키 확인 필요")

    # --- 4. 일정별 블록 응답 ----------------------------------------------
    print("\n[4] 일정별 블록 — EventBlocksResponse")
    st, body = api(f"/api/events/{event_id}/blocks")
    check("일정별 블록 200", st == 200, f"status={st}")
    compare("일정별 블록 껍데기", event_blocks, body if isinstance(body, dict) else {})

    rows = (body or {}).get("blocks") or []
    if rows:
        # 여기서는 checked/explicit 가 **있어야** 한다. 없으면 앱이 모든 블록을
        # 기본 포함값으로 그려서 사용자가 이 일정에서 끈 항목이 켜져 보인다.
        compare("일정별 블록 행", block_fields, rows[0])
        check(
            "checked 가 있다",
            all("checked" in r for r in rows),
            f"{[sorted(r.keys()) for r in rows][:1]}",
        )
        check(
            "explicit 가 있다",
            all("explicit" in r for r in rows),
            f"{[sorted(r.keys()) for r in rows][:1]}",
        )
    else:
        skip("일정별 블록 행 비교", "행이 없다")

    # --- 5. 체크 저장 → 재계산된 일정이 돌아오는가 -------------------------
    print("\n[5] 체크 저장 — 앱은 응답의 alarm_plan 을 그대로 쓴다")
    before = plan.get("prep_minutes")
    st, updated = api(
        f"/api/events/{event_id}/blocks",
        "PUT",
        {"selections": [{"block": shower_id, "checked": False}]},
    )
    check("체크 저장 200", st == 200, f"status={st} body={str(updated)[:160]}")
    check(
        "응답이 일정 객체다 (앱이 EventDto 로 받는다)",
        isinstance(updated, dict) and "alarm_plan" in updated,
        f"keys={sorted((updated or {}).keys())}",
    )
    new_plan = (updated or {}).get("alarm_plan") or {}
    compare("저장 응답의 알람 계획", alarm_fields, new_plan)

    if before and new_plan.get("prep_minutes"):
        check(
            "체크를 끄면 준비 시간이 줄어든다",
            new_plan["prep_minutes"] < before,
            f"{before}분 -> {new_plan['prep_minutes']}분",
        )
        check(
            "재계산된 alarm_at 이 응답에 있다",
            bool(new_plan.get("alarm_at")),
            f"alarm_at={new_plan.get('alarm_at')} — 없으면 앱이 화면을 갱신할 수 없다",
        )
        check(
            "내역에서도 그 블록이 빠졌다",
            all(r.get("block_id") != shower_id for r in (new_plan.get("prep_breakdown") or [])),
            f"breakdown={[r.get('name') for r in (new_plan.get('prep_breakdown') or [])]}",
        )
    else:
        skip("재계산 비교", "계획 값이 없다")

    # --- 6. 부분 수정이 다른 필드를 지우지 않는가 -------------------------
    print("\n[6] 부분 수정 — Gson 이 null 을 빼는 성질에 기댄다")
    st, patched = api(
        f"/api/routines/blocks/{shower_id}",
        "PATCH",
        {"included_by_default": False},
    )
    check("한 필드만 PATCH 200", st == 200, f"status={st}")
    check(
        "이름이 보존됨",
        (patched or {}).get("name") == "샤워",
        f"name={(patched or {}).get('name')}",
    )
    check(
        "범위가 보존됨",
        (patched or {}).get("default_min_minutes") == 12
        and (patched or {}).get("default_max_minutes") == 18,
        f"{(patched or {}).get('default_min_minutes')}~"
        f"{(patched or {}).get('default_max_minutes')}",
    )
    check(
        "drop_cost 가 보존됨",
        (patched or {}).get("drop_cost") == "large",
        f"drop_cost={(patched or {}).get('drop_cost')}",
    )
    check(
        "바꾼 필드만 반영됨",
        (patched or {}).get("included_by_default") is False,
        f"{(patched or {}).get('included_by_default')}",
    )

    # --- 6.4 블록 관측 = 준비 시간 학습의 유일한 입구 ----------------------
    print("\n[6.4] 블록 관측 — BlockObservationInput")
    obs_fields = dto_wire_names(routines_api, "BlockObservationInput")
    obs_res = dto_wire_names(routines_api, "BlockObservationBatchResponse")

    check("BlockObservationInput 파싱", len(obs_fields) >= 7, f"{obs_fields}")
    check(
        "앱이 slack_minutes 를 보낸다",
        "slack_minutes" in obs_fields,
        f"{obs_fields} — 없으면 slack_coef 를 학습할 수 없다",
    )
    check(
        "앱이 client_uuid 를 보낸다",
        "client_uuid" in obs_fields,
        f"{obs_fields} — 없으면 재전송이 같은 아침을 두 번 학습시킨다",
    )

    obs_uuid = f"ctr-blk-{uuid.uuid4().hex[:10]}"
    obs_payload = {
        "observations": [
            {
                "block": shower_id,
                "event": event_id,
                "observed_on": start_at.date().isoformat(),
                "duration_minutes": 21.5,
                "slack_minutes": 6.0,
                "was_parallel": False,
                "client_uuid": obs_uuid,
                "client_recorded_at": start_at.isoformat(),
            }
        ]
    }
    sent = set(obs_payload["observations"][0])
    check(
        "앱 관측 DTO 이름이 본문과 일치",
        sent <= set(obs_fields),
        f"앱={sorted(obs_fields)} 요청={sorted(sent)}",
    )

    st, body = api("/api/routines/observations/batch", "POST", obs_payload)
    if check("블록 관측 업로드 201", st == 201, f"status={st} body={str(body)[:200]}"):
        compare("관측 업로드 응답", obs_res, body)
        check("1건 적재", body.get("accepted") == 1, f"{body}")

        st2, again = api("/api/routines/observations/batch", "POST", obs_payload)
        check(
            "재전송은 무시된다 (멱등)",
            (again or {}).get("duplicated") == 1,
            f"status={st2} {again} — 아니면 같은 아침이 두 번 학습된다",
        )

        # 학습 루프가 실제로 닫혔는지. 관측이 블록 목록에 반영돼야 앱이
        # "실측 평균" 을 보여줄 수 있다.
        st3, blocks_after = api("/api/routines/blocks")
        row = next(
            (b for b in (blocks_after or []) if b.get("id") == shower_id), {}
        )
        check(
            "관측 수가 블록 응답에 보인다",
            (row.get("observation_count") or 0) >= 1,
            f"observation_count={row.get('observation_count')}",
        )
        check(
            "실측 평균이 블록 응답에 보인다",
            row.get("observed_mean_minutes") is not None,
            f"observed_mean_minutes={row.get('observed_mean_minutes')} "
            "— 없으면 앱이 학습 여부를 보여줄 수 없다",
        )

    st, _ = api(
        "/api/routines/observations/batch",
        "POST",
        {"observations": []},
    )
    check("빈 배치는 400", st == 400, f"status={st}")

    st, _ = api("/api/routines/observations/batch", "POST", obs_payload, auth=False)
    check("관측도 토큰 없이 401", st == 401, f"status={st}")

    # --- 6.5 캘린더 가져오기 ----------------------------------------------
    print("\n[6.5] 캘린더 가져오기 — CalendarEventInput / CalendarImportResponse")
    import_req = dto_wire_names(events_api, "CalendarEventInput")
    import_res = dto_wire_names(events_api, "CalendarImportResponse")

    check(
        "앱이 external_id 를 보낸다",
        "external_id" in import_req,
        f"{import_req} — 없으면 동기화마다 사본이 쌓인다",
    )
    check(
        "앱이 external_id 를 읽는다",
        "external_id" in event_fields,
        f"{event_fields} — 없으면 '이미 가져온 일정' 을 구분할 수 없다",
    )

    cal_start = (datetime.now(KST) + timedelta(days=5)).replace(
        hour=10, minute=30, second=0, microsecond=0
    )
    payload = {
        "events": [
            {
                "external_id": "ctr-cal-1:1",
                "title": "가져온 수업",
                "start_at": cal_start.isoformat(),
                "place": DEST,
            }
        ]
    }
    # 앱이 실제로 보내는 필드 이름만 담았는지.
    sent = set(payload["events"][0])
    check(
        "앱 요청 DTO 이름이 본문과 일치",
        sent <= set(import_req),
        f"앱={sorted(import_req)} 요청={sorted(sent)}",
    )

    st, body = api("/api/events/import", "POST", payload)
    if check("가져오기 200", st == 200, f"status={st} body={str(body)[:200]}"):
        compare("가져오기 응답", import_res, body)
        check(
            "created=1",
            body.get("created") == 1,
            f"created={body.get('created')} updated={body.get('updated')}",
        )
        check(
            "results 가 일정 객체 목록",
            isinstance(body.get("results"), list)
            and body["results"]
            and "alarm_plan" in body["results"][0],
            f"results={str(body.get('results'))[:160]}",
        )
        check(
            "external_id 가 응답에 실려 온다",
            (body.get("results") or [{}])[0].get("external_id") == "ctr-cal-1:1",
            f"{(body.get('results') or [{}])[0].get('external_id')}",
        )
        check(
            "source=calendar",
            (body.get("results") or [{}])[0].get("source") == "calendar",
            f"{(body.get('results') or [{}])[0].get('source')}",
        )

        # 멱등성과 쿼터. 같은 요청을 다시 보내면 행이 늘지 않고 재계산도 없다.
        st2, again = api("/api/events/import", "POST", payload)
        check("재전송 200", st2 == 200, f"status={st2}")
        check(
            "재전송은 행을 늘리지 않는다",
            again.get("created") == 0 and again.get("unchanged") == 1,
            f"created={again.get('created')} unchanged={again.get('unchanged')}",
        )
        check(
            "변경이 없으면 재계산하지 않는다 (카카오 쿼터)",
            again.get("recomputed") == 0,
            f"recomputed={again.get('recomputed')} — 0 이어야 한다",
        )

    st, _ = api(
        "/api/events/import",
        "POST",
        {
            "events": [
                {
                    "external_id": "ctr-cal-past",
                    "title": "지난 일정",
                    "start_at": (datetime.now(KST) - timedelta(days=1)).isoformat(),
                }
            ]
        },
    )
    check("지난 일정은 400", st == 400, f"status={st}")

    st, _ = api("/api/events/import", "POST", {"events": []}, auth=True)
    check("빈 배치는 400", st == 400, f"status={st}")

    st, _ = api("/api/events/import", "POST", payload, auth=False)
    check("토큰 없이 401", st == 401, f"status={st}")

    # --- 6.7 주간 리포트 --------------------------------------------------
    print("\n[6.7] 주간 리포트 — WeeklyReportDto / CalibrationDto")
    reports_api = APP_SRC / "data" / "remote" / "ReportsApi.kt"
    if not reports_api.exists():
        raise SystemExit(f"앱 소스를 찾지 못했다: {reports_api}")

    weekly_fields = dto_wire_names(reports_api, "WeeklyReportDto")
    calib_fields = dto_wire_names(reports_api, "CalibrationDto")
    bucket_fields = dto_wire_names(reports_api, "CalibrationBucketDto")
    cause_fields = dto_wire_names(reports_api, "LateCauseDto")
    weekday_fields = dto_wire_names(reports_api, "WeekdayRowDto")
    # Partly AI-generated (Claude) — 0.11.0 상세 리포트·줄글 요약
    outcome_fields = dto_wire_names(reports_api, "OutcomeDto")
    planned_fields = dto_wire_names(reports_api, "PlannedDto")
    actual_fields = dto_wire_names(reports_api, "ActualDto")
    outcome_dev_fields = dto_wire_names(reports_api, "OutcomeDeviationDto")
    previous_fields = dto_wire_names(reports_api, "PreviousWeekDto")
    deviation_fields = dto_wire_names(reports_api, "WeeklyDeviationDto")
    stat_fields = dto_wire_names(reports_api, "DeviationStatDto")
    learning_fields = dto_wire_names(reports_api, "LearningDto")

    check("WeeklyReportDto 파싱", len(weekly_fields) >= 12, f"{weekly_fields}")
    check("CalibrationDto 파싱", len(calib_fields) >= 7, f"{calib_fields}")
    check(
        "앱이 summary_source 를 읽는다",
        "summary_source" in weekly_fields,
        f"{weekly_fields} — 없으면 AI 요약인지 고정 문장인지 화면이 밝힐 수 없다",
    )

    # 이 화면의 값어치는 "앱이 과신하는지" 를 보여주는 데 있다. 판정과 표본
    # 부족 표시가 빠지면 화면이 앱을 변호하는 쪽으로 기운다.
    check(
        "앱이 verdict 를 읽는다",
        "verdict" in calib_fields,
        f"{calib_fields} — 없으면 과신 판정을 보여줄 수 없다",
    )
    check(
        "앱이 버킷의 reliable 을 읽는다",
        "reliable" in bucket_fields,
        f"{bucket_fields} — 없으면 표본 1건을 계통 오차로 보고한다",
    )
    check(
        "앱이 unobserved_count 를 읽는다",
        "unobserved_count" in weekly_fields,
        f"{weekly_fields} — 없으면 정시율이 실제보다 좋아 보인다",
    )
    check(
        "앱이 원인 label 을 읽는다",
        "label" in cause_fields,
        f"{cause_fields} — primary 만 읽으면 '측정 못 함' 과 '계획이 짧음' 이 섞인다",
    )

    st, weekly_body = api("/api/reports/weekly")
    if check("주간 리포트 200", st == 200, f"status={st} body={str(weekly_body)[:200]}"):
        compare("주간 리포트", weekly_fields, weekly_body)
        calib = weekly_body.get("calibration") or {}
        check("calibration 이 중첩돼 있다", bool(calib), f"{str(calib)[:160]}")
        if calib:
            compare("주간 캘리브레이션", calib_fields, calib)
        rows = weekly_body.get("by_weekday") or []
        check("요일 7칸", len(rows) == 7, f"n={len(rows)}")
        if rows:
            compare("요일 행", weekday_fields, rows[0])

        # Partly AI-generated (Claude) — 0.11.0
        check(
            "summary_source 가 llm/template 중 하나",
            weekly_body.get("summary_source") in ("llm", "template"),
            f"summary_source={weekly_body.get('summary_source')!r}",
        )
        check(
            "summary 가 비어 있지 않은 문장",
            isinstance(weekly_body.get("summary"), str) and bool(weekly_body["summary"].strip()),
            f"summary={str(weekly_body.get('summary'))[:80]!r}",
        )
        deviation = weekly_body.get("deviation") or {}
        compare("계획 대비 실제 평균", deviation_fields, deviation)
        if deviation.get("travel_over") is not None:
            compare("편차 통계", stat_fields, deviation["travel_over"])
        compare("기록 반영", learning_fields, weekly_body.get("learning") or {})

        # 새 계정이라 지난 일정이 없을 수 있다. 그때는 실패가 아니라 건너뜀이다.
        outcomes = weekly_body.get("outcomes") or []
        if outcomes:
            compare("일정별 결과", outcome_fields, outcomes[0])
            compare("일정별 계획", planned_fields, outcomes[0].get("planned") or {})
            compare("일정별 실제", actual_fields, outcomes[0].get("actual") or {})
            compare("일정별 편차", outcome_dev_fields, outcomes[0].get("deviation") or {})
        else:
            skip("일정별 결과 필드", "이 계정의 그 주에 지난 일정이 없음")
        previous = weekly_body.get("previous_week")
        if previous:
            compare("앞 주", previous_fields, previous)
        else:
            skip("앞 주 필드", "앞 주에 지난 일정이 없어 previous_week 가 null")

    st, calib_body = api("/api/reports/calibration")
    if check("캘리브레이션 200", st == 200, f"status={st}"):
        compare("전체 캘리브레이션", calib_fields, calib_body)
        app_verdicts = {"calibrated", "overconfident", "conservative", "insufficient"}
        check(
            "verdict 가 앱이 아는 4종 중 하나",
            calib_body.get("verdict") in app_verdicts,
            f"verdict={calib_body.get('verdict')} 앱이 아는 값={sorted(app_verdicts)}",
        )
        check(
            "표본이 없으면 판정하지 않는다",
            calib_body.get("scored_count") != 0
            or calib_body.get("verdict") == "insufficient",
            f"scored={calib_body.get('scored_count')} verdict={calib_body.get('verdict')}",
        )
        check(
            "빈 버킷을 0 으로 내리지 않는다",
            all(
                b.get("actual_rate") is not None or b.get("total") == 0
                for b in (calib_body.get("buckets") or [])
            ),
            f"buckets={str(calib_body.get('buckets'))[:160]}",
        )

    st, _ = api("/api/reports/weekly", auth=False)
    check("리포트도 토큰 없이 401", st == 401, f"status={st}")

    st, body = api("/api/reports/weekly?week=notadate")
    check(
        "잘못된 week 는 400 이 아니라 기본 주로 떨어진다",
        st == 200 and bool(body.get("week_start")),
        f"status={st} week_start={body.get('week_start')}",
    )

    # --- 7. 오류 상세가 앱 칸으로 갈 수 있는가 ----------------------------
    print("\n[7] 오류 상세 — 입력칸 아래에 붙일 수 있어야 한다")
    st, err = api(
        "/api/routines/blocks",
        "POST",
        {"name": "샤워", "default_min_minutes": 1, "default_max_minutes": 2},
    )
    check("이름 중복은 400 (500 아님)", st == 400, f"status={st} body={str(err)[:200]}")
    details = ((err or {}).get("error") or {}).get("details") or {}
    check(
        "details 에 필드 이름이 있다",
        "name" in details,
        f"details={details} — 앱이 ApiClient.parseErrorFields 로 읽는다",
    )
    if "name" in details:
        value = details["name"]
        check(
            "필드 값이 문자열이거나 문자열 배열",
            isinstance(value, str)
            or (isinstance(value, list) and all(isinstance(v, str) for v in value)),
            f"type={type(value).__name__} value={value!r}",
        )

    st, err = api(
        "/api/routines/blocks",
        "POST",
        {"name": "뒤집힘", "default_min_minutes": 20, "default_max_minutes": 10},
    )
    check("뒤집힌 범위 400", st == 400, f"status={st}")
    details = ((err or {}).get("error") or {}).get("details") or {}
    check(
        "범위 오류가 default_max_minutes 로 온다",
        "default_max_minutes" in details,
        f"details={details} — 앱이 '최대' 칸 아래에 붙인다",
    )

    # --- 8~16. 0.21.0 · 0.22.0 API (P28 · N34) ----------------------------
    check_iter4_apis(api, base, event_id, plan.get("status") == "ok")

    # --- 정리 -------------------------------------------------------------
    print("\n" + "=" * 74)
    print(f"통과 {passed} · 실패 {failed} · 건너뜀 {skipped}")
    if _notes:
        print("\n실패 항목:")
        for note in _notes:
            print(f"  - {note}")
    print("=" * 74)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
