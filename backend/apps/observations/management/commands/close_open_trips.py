# Partly AI-generated (Claude)
"""열린 채 남은 이동을 "도착 미확인" 으로 닫는다(iter5 P26 · US-32 · AT-48 · N51).

    python manage.py close_open_trips              닫고, 사실과 어긋난 표시를 뗀다
    python manage.py close_open_trips --dry-run    건수만 출력한다

GitHub Actions 의 밤 학습(`.github/workflows/train-models.yml`)이 `train_models` 바로 앞에서
매일 한 번 부른다. 여러 번 돌려도 결과가 같다. 규칙은 `apps/observations/closing.py` 와
`docs/iter5/event-completion.md` 에 있다. 도착을 만들지 않고 정시·지각으로 세지 않는다.

공개 배치 로그에 남으므로 건수만 출력한다. 일정 제목·사용자는 내지 않는다.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.observations import closing


class Command(BaseCommand):
    help = "도착 없이 기록 창이 끝난 이동을 도착 미확인으로 닫는다(도착을 만들지 않는다)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="저장하지 않고 건수만 출력한다"
        )

    def handle(self, *args, **options):
        dry = options["dry_run"]
        counts = closing.close_open_trips(dry_run=dry)
        self.stdout.write("[0] 열린 이동 닫기(도착 미확인)")
        self.stdout.write(
            f"  닫음 {counts[closing.CLOSED]}건 "
            f"(출발 기록 {counts[closing.CLOSED_WITH_DEPARTURE]}건 · "
            f"추적 시작만 {counts[closing.CLOSED_TRACKING_ONLY]}건)"
        )
        self.stdout.write(f"  표시 뗌 {counts[closing.REOPENED]}건(늦은 도착·안 감·시작 시각 변경)")
        if dry:
            self.stdout.write("  (dry-run 이라 저장하지 않았다)")
