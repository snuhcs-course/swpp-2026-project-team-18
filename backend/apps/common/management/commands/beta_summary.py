# Partly AI-generated (Claude)
"""Export the end-of-beta summary per tester number and ISO week (S-6, AT-31)."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.common.beta_summary import FIELDS, summary_rows

_MAX_ID = 9223372036854775807


class Command(BaseCommand):
    help = "S-6: 베타 기간의 O1–O4·AT-31 지표를 테스터 번호·ISO 주별로 개인정보 없이 집계해요."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="from_date", required=True, help="시작일 YYYY-MM-DD (KST, 포함)")
        parser.add_argument("--to", dest="to_date", required=True, help="종료일 YYYY-MM-DD (KST, 포함)")
        parser.add_argument(
            "--users", required=True,
            help="측정 코호트의 숫자 ID, 쉼표로 구분. 적은 순서가 T1, T2… 예요 (QA 계정은 계속 제외)",
        )
        parser.add_argument("--csv", dest="csv_path", help="화면과 같은 표를 저장할 CSV 경로 (UTF-8)")

    def handle(self, *args, **options):
        try:
            start = date.fromisoformat(options["from_date"])
            end = date.fromisoformat(options["to_date"])
            # fromisoformat 은 압축·주 단위 날짜도 받는다. S-4 와 같은 엄격한 형식만 받는다.
            if start.isoformat() != options["from_date"] or end.isoformat() != options["to_date"]:
                raise ValueError
            if start > end or end == date.max:
                raise ValueError
        except (TypeError, ValueError):
            raise CommandError("--from/--to에는 시작일 ≤ 종료일인 YYYY-MM-DD 날짜를 넣어 주세요.") from None

        try:
            parts = [part.strip() for part in options["users"].split(",")]
            if any(not part.isascii() or not part.isdecimal() for part in parts):
                raise ValueError
            user_ids = [int(part) for part in parts]
            if any(pk <= 0 or pk > _MAX_ID for pk in user_ids):
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise CommandError("--users에는 양의 정수 ID를 쉼표로 구분해 넣어 주세요.") from None
        # 순서가 테스터 번호다. 같은 ID가 두 번이면 번호가 둘로 갈려 비공개 대응표와 어긋난다.
        if len(set(user_ids)) != len(user_ids):
            raise CommandError("--users에 같은 ID를 두 번 넣지 마세요. 적은 순서가 테스터 번호예요.")

        rows = summary_rows(start, end, user_ids)

        def write(stream):
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

        if options["csv_path"]:
            try:
                with Path(options["csv_path"]).open("w", encoding="utf-8", newline="") as stream:
                    write(stream)
            except OSError:
                # 호출한 사람의 파일 경로를 오류 문구에 싣지 않는다.
                raise CommandError("CSV 파일을 저장하지 못했어요. 경로와 쓰기 권한을 확인해 주세요.") from None
        write(self.stdout)
