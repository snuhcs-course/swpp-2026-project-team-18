# Partly AI-generated (Claude)
"""학습 대 고정 버퍼 기준선 평가 세트(AT-21)를 돌리고 지표를 기준과 함께 찍는다.

    python manage.py eval_learning_baseline --settings=config.settings.test
    python manage.py eval_learning_baseline --settings=config.settings.test --out ../docs/iter5/evidence/learning-baseline

**메모리 SQLite 에서만 돈다.** 학습·알람 운영 코드를 그대로 부르므로 모델을 쓴다. 그래서 다른 DB 면
시작하지 않고, 메모리 DB 안에서도 한 트랜잭션으로 돌린 뒤 항상 되돌린다(`apps.prediction.evaluation`).
외부 API 는 부르지 않는다 — 경로 조회는 세트의 카카오 원값을 돌려준다.

세트·기준은 `apps/prediction/eval/learning_baseline_mornings.json` 하나에 있다. 계획은
`docs/iter5/learning-baseline-eval.md` 다.

출력:
- 실행 설정: 커밋, 서버 버전, 세트 버전, 아침·사용자 수, 학습 상수.
- 지표마다 값 · 기준 · 통과 여부, 개인 계획 묶음의 두 팔 비교, 사용자별 표.
- `--out` 폴더에 `results.json`(전부), `mornings.csv`(아침별), `baseline_curve.csv`(버퍼별 기준선).

종료 코드: 기준이 모두 통과하면 0, 하나라도 떨어지거나 재지 못하면 1.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.prediction import evaluation

# 세트가 이보다 작으면 평가하지 않는다(위키 AI Module Testing 의 "30건 이상").
MIN_MORNINGS = 30


def _commit() -> str:
    for key in ("RENDER_GIT_COMMIT", "GIT_COMMIT"):
        if os.getenv(key):
            return os.environ[key][:12]
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, check=True,
            cwd=Path(__file__).resolve().parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def learning_constants() -> dict:
    """결과를 낸 학습 상수. 상수가 바뀌면 같은 세트도 다른 결과를 낸다."""
    from apps.planning import buffers, estimators, prep_observations
    from apps.prediction import learning
    from apps.routing import models as routing

    return {
        "buffer_default_minutes": buffers.DEFAULT_MINUTES,
        "buffer_range_minutes": [buffers.MIN_MINUTES, buffers.MAX_MINUTES],
        "buffer_min_mornings": buffers.MIN_MORNINGS,
        "gps_prep_shrinkage_k": estimators.GPS_PREP_SHRINKAGE_K,
        "gps_prep_ratio": [prep_observations.GPS_PREP_MIN_RATIO, prep_observations.GPS_PREP_MAX_RATIO],
        "gps_prep_max_samples": prep_observations.GPS_PREP_MAX_SAMPLES,
        "block_shrinkage_k": estimators.BLOCK_SHRINKAGE_K,
        "route_shrinkage_k": estimators.ROUTE_SHRINKAGE_K,
        "min_route_samples": learning.MIN_ROUTE_SAMPLES,
        "new_factor_shrinkage_k": routing.NEW_FACTOR_SHRINKAGE_K,
        "monte_carlo_seed": estimators.MONTE_CARLO_SEED,
    }


def _fmt(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


class Command(BaseCommand):
    help = "학습 대 고정 버퍼 기준선 평가 세트를 돌려 지표를 기준과 함께 찍는다(AT-21)."

    def add_arguments(self, parser):
        parser.add_argument("--set", default=str(evaluation.SET_PATH), help="세트 파일")
        parser.add_argument("--out", default="", help="results.json · CSV 를 쓸 폴더")

    def handle(self, *args, **options):
        out = self.stdout
        doc = evaluation.load_set(options["set"])
        mornings = sum(len(u["mornings"]) for u in doc["users"])
        commit = _commit()
        out.write(f"세트        v{doc.get('version')} · 아침 {mornings}개 · 사용자 {len(doc['users'])}명")
        out.write(f"서버        {settings.APP_VERSION} · 커밋 {commit}")
        out.write(
            f"기준선      카카오 원값 + 신고한 준비 + 고정 {doc['baseline']['fixed_buffer_minutes']}분 "
            f"(맞춘 버퍼는 0~{doc['baseline']['match_search_max_minutes']}분에서 찾음)"
        )
        out.write(f"개인 계획   그 사용자의 앞선 아침 {doc['window']['min_previous_mornings']}번 이상")
        out.write("")
        if mornings < MIN_MORNINGS:
            raise CommandError(f"세트가 너무 작다: 아침 {mornings}개 < {MIN_MORNINGS}")

        try:
            with evaluation.sandbox():
                results = evaluation.replay(doc)
        except evaluation.SandboxError as exc:
            raise CommandError(str(exc)) from exc

        values = evaluation.metrics(results, doc)
        from apps.reports.evaluation import verdicts

        judged = verdicts(values, doc["thresholds"])
        self._print(values, judged)

        if options["out"]:
            folder = Path(options["out"])
            folder.mkdir(parents=True, exist_ok=True)
            self._write(folder, doc, commit, results, values, judged)
            out.write("")
            out.write(
                f"결과: {folder / 'results.json'} · {folder / 'mornings.csv'} · "
                f"{folder / 'baseline_curve.csv'}"
            )

        if any(item["passed"] is not True for item in judged.values()):
            raise SystemExit(1)

    def _print(self, values: dict, judged: dict) -> None:
        out = self.stdout
        window = values["personal_plans"]
        learning = window["learning"]
        fixed = window["baseline_fixed"]
        matched = window.get("baseline_matched")
        out.write(f"개인 계획 아침 {values['personal_mornings']}개(전체 {values['mornings']}개)")
        out.write(f"{'':<22} {'정시율':>8} {'여유 합(분)':>12} {'여유 평균':>10} {'지각':>6}")
        rows = [("학습(지금 서버)", learning), (f"기준선 고정 {fixed['buffer_minutes']}분", fixed)]
        if matched is not None:
            rows.append((f"기준선 맞춘 {matched['buffer_minutes']}분", matched))
        for label, arm in rows:
            out.write(
                f"{label:<22} {_fmt(arm['on_time_rate']):>8} {arm['slack_total']:>12} "
                f"{_fmt(arm['slack_mean']):>10} {arm['late_count']:>6}"
            )
        test = values["sign_test"]
        out.write(
            f"부호 검정  기준선이 더 남김 {test['baseline_more_slack']} · 학습이 더 남김 "
            f"{test['personal_more_slack']} · 같음 {test['ties']}"
        )
        out.write(
            f"준비 MAE   학습 {_fmt(window['prep_mae_learning'])} · 신고값 {_fmt(window['prep_mae_declared'])}"
        )
        out.write(
            f"이동 MAE   보정 {_fmt(window['travel_mae_corrected'])} · 카카오 원값 "
            f"{_fmt(window['travel_mae_raw_kakao'])}"
        )
        out.write("")
        for name, item in judged.items():
            rule = item["rule"]
            bound = f">= {rule['min']}" if "min" in rule else f"<= {rule['max']}"
            mark = {True: "통과", False: "실패", None: "재지 못함"}[item["passed"]]
            out.write(f"{name:<34} {_fmt(item['value']):>10}  기준 {bound:<7} {mark}")
        out.write("")
        out.write(f"{'사용자':<22} {'아침':>4} {'준비MAE':>8} {'신고MAE':>8} {'이동MAE':>8} "
                  f"{'원값MAE':>8} {'정시율':>7} {'여유합':>7} {'기준선여유':>9} {'최종버퍼':>8}")
        for user_id, row in values["per_user"].items():
            part = row["personal"] or row["all"]
            base = part.get("baseline_matched") or part["baseline_fixed"]
            out.write(
                f"{user_id:<22} {part['mornings']:>4} {_fmt(part['prep_mae_learning']):>8} "
                f"{_fmt(part['prep_mae_declared']):>8} {_fmt(part['travel_mae_corrected']):>8} "
                f"{_fmt(part['travel_mae_raw_kakao']):>8} {_fmt(part['learning']['on_time_rate']):>7} "
                f"{part['learning']['slack_total']:>7} {base['slack_total']:>9} "
                f"{_fmt(row['final_buffer_minutes']):>8}"
                + ("" if row["personal"] else "  (개인 계획 없음 · 전체 아침)")
            )

    def _write(self, folder: Path, doc, commit, results, values, judged) -> None:
        matched = values["matched_buffer_minutes"]
        rows = evaluation.result_rows(results, doc, matched)
        curve = evaluation.baseline_curve(
            results, doc, max_minutes=max(40, (matched or 0) + 5)
        )
        payload = {
            "set_version": doc.get("version"),
            "server_version": settings.APP_VERSION,
            "commit": commit,
            "constants": learning_constants(),
            "baseline": doc["baseline"],
            "window": doc["window"],
            "metrics": values,
            "verdicts": judged,
            "baseline_curve": curve,
            "mornings": rows,
        }
        (folder / "results.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
        )
        with open(folder / "mornings.csv", "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with open(folder / "baseline_curve.csv", "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(curve[0]))
            writer.writeheader()
            writer.writerows(curve)
