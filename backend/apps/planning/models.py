"""알람 계획. back-spec.md 4.5 `AlarmPlan` 의 축소판이다.

**지금 단계에서 의도적으로 비워 둔 것**

`prep_p50/p90`, `travel_p90`, `distribution_snapshot` 은 관측이 쌓여야 나오는
값이다. 새 계정에는 관측이 없으므로 **분포를 만들 수 없다.**

그래서 `on_time_probability` 를 **null 허용**으로 뒀다. 값이 없으면 화면이
"학습 중" 으로 표시한다. 임의의 90% 를 넣으면 화면은 그럴싸해지지만 거짓이다.
카카오 경로 API 도 점추정치만 주므로(checklist "BE-P0-06 결론") 확률을 만들
재료가 서버에도 없다.

P3 에서 `TravelObservation` 이 쌓이면 이 표에 분위수 필드를 더한다.
"""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q, Value


class AlarmPlan(models.Model):
    """일정 하나에 대한 알람 계산 결과.

    일정이 만들어지거나 바뀔 때 계산해 저장한다. 목록 조회마다 카카오 경로
    API 를 부르면 무료 쿼터(일 1,000건)가 금방 마른다.
    """

    class Status(models.TextChoices):
        OK = "ok", "계산 완료"
        NO_HOME = "no_home", "집 위치 미설정"
        NO_PLACE = "no_place", "일정 장소 없음"
        ROUTE_FAILED = "route_failed", "경로 조회 실패"

    # 앱이 그대로 보여 주는 상태 문구(`status_label`). 위 choices 이름은 관리자 화면용으로 두고
    # (바꾸면 마이그레이션이 생긴다) API 에는 해요체 문구를 내린다(BE-R1 리뷰 T-7). 앱은 `status`
    # 코드로 분기하고 이 문구는 비교하지 않는다. (Partly AI-generated (Claude))
    STATUS_LABELS = {
        Status.OK: "알람을 계산했어요",
        Status.NO_HOME: "집 위치가 필요해요",
        Status.NO_PLACE: "일정에 장소가 없어요",
        Status.ROUTE_FAILED: "경로를 찾지 못했어요",
    }

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="alarm_plans",
        verbose_name="사용자",
    )
    # 일정 1건당 계획 1건. 재계산하면 갱신한다.
    event = models.OneToOneField(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="alarm_plan",
        verbose_name="일정",
    )

    status = models.CharField(
        "상태", max_length=16, choices=Status.choices, default=Status.OK
    )

    # 계산 결과. status 가 OK 가 아니면 전부 null 이다.
    alarm_at = models.DateTimeField("알람 시각", null=True, blank=True)
    depart_by = models.DateTimeField("출발 시각", null=True, blank=True)
    arrive_at = models.DateTimeField("도착 예정", null=True, blank=True)
    # Partly AI-generated (Claude)
    # 늦지 않으려면 늦어도 이때는 나가야 하는 시각 = 일정 시작 − 이동 예상(평균, 올림한 분). 버퍼도 τ 분위수도
    # 빼지 않는다. 이때까지 나가지 않았으면 지금 나가도 늦는다 — 앱이 이 시각에 다시 울린다(알파 테스트
    # 12-01). `depart_by` 는 버퍼와 τ 분위수까지 뺀, 계획한 출발 시각이라 이보다 이르다. 이 필드가 생기기
    # 전 계획은 다음 재계산까지 null 이다.
    last_depart_at = models.DateTimeField("마지막 출발 시각", null=True, blank=True)

    prep_minutes = models.PositiveIntegerField("준비 시간(분)", null=True, blank=True)
    travel_minutes = models.PositiveIntegerField("이동 시간(분)", null=True, blank=True)
    buffer_minutes = models.PositiveIntegerField("안전 버퍼(분)", null=True, blank=True)
    # Partly AI-generated (Claude)
    # `fixed`(기본값) 또는 `learned`(지각 이력으로 조정, `planning.buffers`). 계산하지
    # 못한 계획은 빈 값이다. DB 기본값이 `fixed` 인 이유: 이 필드가 생기기 전 계획과
    # 배포 중 구버전 서버가 만든 계획은 모두 고정 10분이었다. 빈 값으로 두면 밤 재계산이
    # 출처만 다른 계획을 전부 "바뀜" 으로 저장한다.
    buffer_source = models.CharField(
        "버퍼 출처", max_length=16, blank=True, default="fixed", db_default="fixed"
    )

    tau_used = models.FloatField(
        "적용 τ",
        null=True,
        blank=True,
        validators=[MinValueValidator(0.5), MaxValueValidator(0.999)],
    )

    # 준비·이동 **양쪽** 모두 변동성이 있을 때만 채운다. 한쪽만 있으면
    # 없는 쪽을 0 분산으로 치게 되어 확신도를 과대 보고한다. 근거는
    # `apps/planning/estimators.py` 상단에 있다.
    on_time_probability = models.PositiveSmallIntegerField(
        "정시 도착 확률(%)",
        null=True,
        blank=True,
        validators=[MaxValueValidator(100)],
    )
    # Partly AI-generated (Claude) — BE-P100. 같은 확률의 소수 한 자리 값(0.1~99.9). 위 정수는 이 값을
    # 반올림하되 99 를 넘지 않는다(`on_time`). 이 칸이 생기기 전의 계획은 비어 있다.
    on_time_probability_precise = models.FloatField(
        "정시 도착 확률(%, 소수)", null=True, blank=True
    )

    # 확률을 낼 수 있었는지, 못 냈으면 왜인지. 화면이 "학습 중" 문구를
    # 구체적으로 쓸 수 있게 한다 — "관측이 없다" 와 "이동 변동성만 모른다" 는
    # 사용자가 할 수 있는 행동이 다르다.
    #
    #   observed                  둘 다 관측 기반. 확률이 있다
    #   point_estimate            둘 다 점추정. 알람은 나오지만 확률은 없다
    #   travel_variance_unknown   준비만 변동성 있음
    #   prep_variance_unknown     이동만 변동성 있음
    #
    # **`db_default` 를 반드시 둔다.** Django 의 `default` 는 파이썬 계층에만
    # 있어서 DB 에는 기본값이 남지 않는다. 그러면 마이그레이션이 먼저 적용되고
    # 코드 배포가 늦어지는 순간(무중단 배포, 롤백, 팀원이 migrate 만 먼저 돌린
    # 경우) **구버전 코드의 INSERT 가 NOT NULL 위반으로 500 을 낸다.**
    # 실제로 그렇게 배포 서버가 깨졌다 — 읽기는 정상이고 /api/health 도 200
    # 이어서 겉으로는 멀쩡해 보였다.
    confidence_basis = models.CharField(
        "확신도 근거", max_length=32, blank=True, default="", db_default=""
    )

    # 준비 시간의 출처. 화면이 "실측" / "신고 범위" / "고정값" 을 구분한다.
    # 세 값의 신뢰도가 다른데 나란히 놓으면 전부 학습된 값처럼 읽힌다
    # (front-spec S_alarm 의 지적).
    prep_source = models.CharField(
        "준비시간 출처", max_length=24, blank=True, default="", db_default=""
    )

    # 블록별 내역. 근거 카드와 "무엇을 버릴까" 판단에 쓴다.
    # 리스트라 JSONField 로 둔다. 별도 표로 빼면 계획을 덮어쓸 때마다
    # 행을 지우고 다시 넣어야 하는데, 이력이 필요한 데이터가 아니다.
    prep_breakdown = models.JSONField(
        "준비 내역",
        default=list,
        blank=True,
        # 위 confidence_basis 와 같은 이유. JSON 배열을 DB 기본값으로 둔다.
        #
        # **파이썬 리스트를 넘긴다. 문자열 "[]" 가 아니다.** `Value` 는 받은 값을
        # `json.dumps` 로 인코딩하므로 `"[]"` 를 주면 DEFAULT 가 JSON **문자열**
        # `'"[]"'` 이 된다. 그러면 이 기본값을 받은 행에서 API 가 배열 대신
        # 문자열을 내려주고, 앱의 Gson 이 `Expected BEGIN_ARRAY but was STRING`
        # 으로 터진다 — **필드 하나가 일정 목록 전체의 파싱을 깨뜨린다.**
        db_default=Value([], output_field=models.JSONField()),
    )

    # 분포의 τ 분위수 원값(분). 반올림 전이라 재계산 비교에 쓴다.
    total_quantile_minutes = models.FloatField(
        "합성 분위수(분)", null=True, blank=True
    )

    # 이동 시간의 출처를 남긴다. 나중에 실측과 비교할 때 필요하다.
    travel_mode = models.CharField("이동 수단", max_length=20, blank=True)
    travel_source = models.CharField("이동시간 출처", max_length=30, blank=True)
    travel_sample_count = models.PositiveIntegerField("이동 보정 표본 수", default=0, db_default=0)
    route_summary = models.CharField("경로 요약", max_length=200, blank=True)

    # 실제로 계산에 쓴 경로 key. `Event.route_key` 와 다르면 사용자가 고른
    # 경로가 사라져 대체된 것이다. 화면이 그 사실을 알려야 한다.
    # `db_default` 를 반드시 함께 준다. 이유는 `Event.route_key` 에 적어 두었다 —
    # 없으면 이 컬럼을 모르는 구버전 코드의 INSERT 가 쓰기만 500 을 낸다.
    route_key = models.CharField(
        "사용한 경로", max_length=120, blank=True, default="", db_default=""
    )
    # 탑승 노선 등 사람이 읽는 경로 설명. "2호선 → 5513"
    route_detail = models.CharField(
        "경로 상세", max_length=120, blank=True, default="", db_default=""
    )

    # 경로 폴리라인. `[[lat, lng], ...]` 이고 최대 600점이다.
    #
    # **두 가지에 쓴다.** 지도에 경로선을 그리고, 진행률의 분모가 된다. 카카오
    # 정적 지도에는 선을 그리는 파라미터가 없어서(실측: path·polyline·line·paths·
    # route 전부 무시되고 같은 이미지가 온다) 앱이 이 좌표를 화면에 투영해
    # 직접 그린다.
    #
    # 여기 보관하는 이유는 호출량이다. 알람을 계산할 때 이미 카카오를 부르므로
    # 그때 함께 받아 두면 추가 호출이 없다. 화면을 열 때마다 다시 받으면 경로
    # API 를 그만큼 더 태운다.
    route_path = models.JSONField(
        "경로 좌표",
        default=list,
        blank=True,
        # prep_breakdown 과 같은 이유. 이 컬럼을 모르는 구버전 코드의 INSERT 가
        # 쓰기만 500 을 내는 것을 막는다. 리스트를 넘기는 이유도 거기에 적어 두었다.
        db_default=Value([], output_field=models.JSONField()),
    )

    # `route_path` 를 따라간 누적 길이(m).
    #
    # 카카오의 `totalDistance` 를 그대로 쓰지 않는다. 점을 솎아 냈으면 보관한
    # 좌표의 실제 길이가 그보다 짧고, 진행률은 **보관한 좌표** 기준이어야
    # 목적지에 닿았을 때 100% 가 된다.
    route_distance_m = models.PositiveIntegerField(
        "경로 길이(m)", null=True, blank=True
    )

    # 지금 더 빠른 대안 경로.
    #
    # **고른 경로를 바꾸지 않는다.** 사용자가 일정을 만들 때 수단을 골랐으면
    # 계산은 계속 그 수단으로 한다. 다만 다시 조회할 때 같은 응답에 더 빠른
    # 후보가 보이면 여기 적어 두고, 앱이 지도에 초록 점선으로 겹쳐 보여 준다 —
    # 바꿀지는 사람이 정한다. 배경에서 몰래 갈아치우면 사용자가 고른 이유(환승이
    # 싫다, 그 노선이 앉아서 갈 수 있다)를 서버가 알 수 없으므로 무너뜨린다.
    #
    # **추가 호출이 없다.** `resolve_route` 가 대중교통 후보 목록을 한 번 받아
    # 그 안에서 고른 key 를 찾으므로 최단 후보는 이미 같은 응답에 있다. 도보·
    # 자전거·자동차는 후보 목록이 없어 비교 대상이 없고, 그때는 아래 네 필드가
    # 모두 빈다.
    alt_route_key = models.CharField(
        "더 빠른 경로", max_length=120, blank=True, default="", db_default=""
    )
    # 사람이 읽는 노선 이름. "9호선 → 2호선"
    alt_route_label = models.CharField(
        "더 빠른 경로 이름", max_length=120, blank=True, default="", db_default=""
    )
    # 고른 경로보다 몇 분 빠른가.
    #
    # 절대 소요시간을 담지 않는다. `travel_minutes` 는 학습 보정과 tau 분위수가
    # 들어간 값이고 대안은 카카오 원값이라, 둘을 나란히 놓으면 기준이 다른 두
    # 수를 비교하게 된다. 차이만 **원값끼리** 계산해서 담는다.
    alt_faster_minutes = models.PositiveIntegerField(
        "더 빠른 정도(분)", null=True, blank=True
    )
    # 대안 경로의 폴리라인. `route_path` 와 같은 모양이다.
    alt_route_path = models.JSONField(
        "더 빠른 경로 좌표",
        default=list,
        blank=True,
        db_default=Value([], output_field=models.JSONField()),
    )

    computed_at = models.DateTimeField("계산 시각", auto_now=True)

    # --- 알람 확인 · 직접 정한 시각 · "바꿀까요" 제안 (iter4 H2-3) ------------------
    # Partly AI-generated (Claude)
    #
    # 규칙은 전부 `planning.alarm_control` 에 있다. 위의 계산 결과와 달리 **사용자가 정한
    # 상태**라서 재계산(`compute_and_store` 의 `update_or_create`, `refresh._remix`)이
    # 덮지 않는다 — `services._blank_fields` 에 이 필드들을 넣지 않는 것이 그 장치다.
    # `alarm_at` 은 그대로 **추천 시각**(계산 결과)이고, 실제로 울릴 시각은
    # `alarm_control.Control.current` 가 이 필드들로 정한다(응답 `effective_alarm_at`).
    #
    # 모두 null 허용이거나 `db_default` 가 있다. 구버전 서버가 같은 DB 에 INSERT 해도 깨지지
    # 않는다(`scripts/check_db_defaults.py`).

    # 사용자가 휠로 직접 정한 알람 시각(BE-H3b). 비면 추천 시각을 쓴다.
    user_alarm_at = models.DateTimeField("직접 정한 알람", null=True, blank=True)
    # `picked`(휠로 골랐다) 또는 `kept`("그대로 두기" 로 원래 시각을 지켰다). 동작은 같다.
    user_alarm_reason = models.CharField(
        "직접 정한 이유", max_length=8, blank=True, default="", db_default=""
    )
    # 정할 때의 일정 시작. 일정 시작이 바뀌면 직접 정한 시각은 더는 맞지 않으므로 버린다.
    user_alarm_start_at = models.DateTimeField("정할 때 일정 시작", null=True, blank=True)
    # 직접 정한 시각에 일어날 때의 정시 도착 확률(%). 재계산마다 새로 구한다.
    user_alarm_probability = models.PositiveSmallIntegerField(
        "직접 정한 시각의 확률(%)", null=True, blank=True, validators=[MaxValueValidator(100)]
    )
    user_alarm_probability_precise = models.FloatField(
        "직접 정한 시각의 확률(%, 소수)", null=True, blank=True
    )

    # 사용자가 확인한 알람 시각과 그 순간(BE-H3a). 지금 울릴 시각이 이 값과 다르면 "확인 전" 이다.
    confirmed_alarm_at = models.DateTimeField("확인한 알람", null=True, blank=True)
    confirmed_at = models.DateTimeField("확인한 시각", null=True, blank=True)

    # "바꿀까요" 제안(BE-H3d). 추천 알람이 5분 넘게 움직였을 때 답을 받을 때까지 지키는 시각.
    held_alarm_at = models.DateTimeField("지키는 알람", null=True, blank=True)
    proposed_alarm_at = models.DateTimeField("제안한 알람", null=True, blank=True)
    # `recommended_moved` 또는 `user_low_probability`. 제안이 없으면 빈 값.
    proposal_kind = models.CharField(
        "제안 종류", max_length=24, blank=True, default="", db_default=""
    )
    proposal_reason = models.CharField(
        "제안 이유", max_length=24, blank=True, default="", db_default=""
    )
    proposal_reason_text = models.CharField(
        "제안 이유 문장", max_length=200, blank=True, default="", db_default=""
    )
    proposal_keep_probability = models.PositiveSmallIntegerField(
        "그대로 둘 때 확률(%)", null=True, blank=True, validators=[MaxValueValidator(100)]
    )
    proposal_change_probability = models.PositiveSmallIntegerField(
        "바꿀 때 확률(%)", null=True, blank=True, validators=[MaxValueValidator(100)]
    )
    proposal_keep_probability_precise = models.FloatField(
        "그대로 둘 때 확률(%, 소수)", null=True, blank=True
    )
    proposal_change_probability_precise = models.FloatField(
        "바꿀 때 확률(%, 소수)", null=True, blank=True
    )
    proposed_at = models.DateTimeField("제안한 시각", null=True, blank=True)
    # 사용자가(또는 답이 없어 서버가) 거절한 제안 시각. 같은 제안을 15분마다 다시 묻지 않는다.
    rejected_alarm_at = models.DateTimeField("거절한 제안", null=True, blank=True)

    class Meta:
        db_table = "planning_alarm_plan"
        verbose_name = "알람 계획"
        verbose_name_plural = "알람 계획"
        indexes = [
            models.Index(fields=["user", "alarm_at"], name="plan_user_alarm_idx"),
        ]
        constraints = [
            # status 가 OK 면 계산 결과가 있어야 한다. 반쯤 채워진 행을 막는다.
            models.CheckConstraint(
                condition=~Q(status="ok")
                | (
                    Q(alarm_at__isnull=False)
                    & Q(depart_by__isnull=False)
                    & Q(arrive_at__isnull=False)
                    & Q(prep_minutes__isnull=False)
                    & Q(travel_minutes__isnull=False)
                    & Q(buffer_minutes__isnull=False)
                ),
                name="planning_plan_ok_requires_values",
            ),
        ]

    @property
    def status_label(self) -> str:
        """API 의 `status_label`. 모르는 상태면 choices 이름을 쓴다."""
        return self.STATUS_LABELS.get(self.status, self.get_status_display())

    def __str__(self):
        # 일정 제목을 쓴다. id 만 보여 주면 관리 화면에서 어느 일정의 계획인지
        # 확인하려고 매번 다른 표를 열어야 한다.
        label = self.event.title if self.event_id else "(일정 없음)"
        if self.status != self.Status.OK:
            return f"{label} — {self.get_status_display()}"
        return f"{label} — 알람 {self.alarm_at:%m-%d %H:%M}"

    @property
    def total_minutes(self) -> int | None:
        parts = (self.prep_minutes, self.travel_minutes, self.buffer_minutes)
        if any(p is None for p in parts):
            return None
        return sum(parts)


# Partly AI-generated (Claude)
class PlanRevision(models.Model):
    """알람 계획의 이력. 계산 결과가 바뀔 때마다 한 줄씩 쌓는다(db-schema.md A2).

    ## 왜 필요한가

    [AlarmPlan] 은 일정당 한 줄이고 재계산이 덮어쓴다. 그래서 이동이 끝난 뒤 일정을
    고치면 **사용자가 따른 계획이 사라지고**, 학습이 다른 값과 실측을 비교한다(G1).
    이 표는 덮어쓰지 않는다. 결정 시점의 계획은 여기서 고른다([decision_revision]).

    ## 이름

    `AlarmPlan` 과 **같은 필드 이름**을 쓰고 값을 그대로 복사한다. 이름을 바꿀 때(P1)
    두 표를 함께 바꾼다. 경로 좌표(`route_path`, `alt_route_path`)는 크기 때문에 넣지
    않는다.

    ## 언제 쌓이나

    `compute_and_store` 가 계획을 저장한 바로 뒤, 같은 트랜잭션이다. 결정값
    ([DECISION_FIELDS])과 경로 입력이 마지막 이력과 같으면 쌓지 않는다.
    실패 상태(`route_failed` 등)도 결정이다.

    **이동 학습은 이 표의 결정 시점 경로 원값을 사용한다.** 리포트는 아직 현재 계획을 읽는다.
    """

    class Trigger(models.TextChoices):
        """`compute_and_store` 를 부른 곳. 왜 다시 계산했는지를 남긴다."""

        CREATE = "create", "일정 생성"
        UPDATE = "update", "일정 수정"
        RECOMPUTE = "recompute", "다시 계산"
        IMPORT = "import", "캘린더 가져오기"
        PROFILE = "profile", "프로필 변경"
        BLOCKS = "blocks", "블록 체크 변경"
        # 아래 둘은 경로를 다시 조회하지 않는다(`planning.refresh`).
        ROUTINE = "routine", "루틴 블록 수정"
        LEARNING = "learning", "학습 반영"

    # 알람 결정값. 이력 중복 검사는 별도로 경로 원값·요청 key도 비교한다.
    DECISION_FIELDS = (
        "status",
        "alarm_at",
        "depart_by",
        "arrive_at",
        "prep_minutes",
        "travel_minutes",
        "buffer_minutes",
        "tau_used",
        "route_key",
        "event_start_at",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="plan_revisions",
        verbose_name="사용자",
    )
    # 계획과 같은 규칙. 일정이 지워지면 어느 계획이었는지 비교할 실측도 함께 사라진다.
    event = models.ForeignKey(
        "events.Event",
        on_delete=models.CASCADE,
        related_name="plan_revisions",
        verbose_name="일정",
    )
    computed_at = models.DateTimeField("계산 시각")

    # --- AlarmPlan 에서 같은 이름으로 복사 ---------------------------------
    status = models.CharField("상태", max_length=16, choices=AlarmPlan.Status.choices)
    alarm_at = models.DateTimeField("알람 시각", null=True, blank=True)
    depart_by = models.DateTimeField("출발 시각", null=True, blank=True)
    arrive_at = models.DateTimeField("도착 예정", null=True, blank=True)
    prep_minutes = models.PositiveIntegerField("준비 시간(분)", null=True, blank=True)
    travel_minutes = models.PositiveIntegerField("이동 시간(분)", null=True, blank=True)
    buffer_minutes = models.PositiveIntegerField("안전 버퍼(분)", null=True, blank=True)
    tau_used = models.FloatField("적용 τ", null=True, blank=True)
    on_time_probability = models.PositiveSmallIntegerField(
        "정시 도착 확률(%)", null=True, blank=True
    )
    confidence_basis = models.CharField(
        "확신도 근거", max_length=32, blank=True, default="", db_default=""
    )
    prep_source = models.CharField(
        "준비시간 출처", max_length=24, blank=True, default="", db_default=""
    )
    # 그때 체크된 블록별 계획. 일정별 블록 선택은 현재 값만 남으므로 여기서 본다.
    # 리스트를 넘긴다 — 문자열 "[]" 는 JSON 문자열이 된다(AlarmPlan.prep_breakdown 주석).
    prep_breakdown = models.JSONField(
        "준비 내역",
        default=list,
        blank=True,
        db_default=Value([], output_field=models.JSONField()),
    )
    total_quantile_minutes = models.FloatField("합성 분위수(분)", null=True, blank=True)
    travel_mode = models.CharField(
        "이동 수단", max_length=20, blank=True, default="", db_default=""
    )
    travel_source = models.CharField(
        "이동시간 출처", max_length=30, blank=True, default="", db_default=""
    )
    travel_sample_count = models.PositiveIntegerField("이동 보정 표본 수", default=0, db_default=0)
    route_key = models.CharField(
        "사용한 경로", max_length=120, blank=True, default="", db_default=""
    )
    route_detail = models.CharField(
        "경로 상세", max_length=120, blank=True, default="", db_default=""
    )
    route_distance_m = models.PositiveIntegerField("경로 길이(m)", null=True, blank=True)

    # --- 이력에만 있는 값 ----------------------------------------------------
    # 계산 때의 일정 시작. 일정을 고치면 `Event.start_at` 은 덮어써진다.
    event_start_at = models.DateTimeField("계산 때 일정 시작")
    # 그때 사용자가 고른 경로(`Event.route_key`). `route_key` 와 다르면 대체된 것이다.
    requested_route_key = models.CharField(
        "고른 경로", max_length=120, blank=True, default="", db_default=""
    )
    # 카카오가 준 분 그대로(G2). `travel_minutes` 는 보정·τ 분위수가 들어간 값이다.
    route_minutes_raw = models.PositiveIntegerField("경로 원값(분)", null=True, blank=True)
    # 원값 중 걷는 분(P2 A-2). 도보 경로는 원값 전체, 대중교통은 도보 구간 합, 자동차·자전거는 0.
    # 경로 조회 없이 다시 계산할 때도 걷는 속도를 같은 구간에만 곱하려고 남긴다. 비면 모른다.
    walk_minutes_raw = models.PositiveIntegerField("도보 원값(분)", null=True, blank=True)
    trigger = models.CharField(
        "계산한 이유",
        max_length=16,
        choices=Trigger.choices,
        blank=True,
        default="",
        db_default="",
    )

    class Meta:
        db_table = "planning_plan_revision"
        verbose_name = "계획 이력"
        verbose_name_plural = "계획 이력"
        ordering = ["-computed_at", "-id"]
        indexes = [
            # "이 일정의 마지막 이력" 과 "결정 시점 이전 마지막 이력" 을 묻는다.
            models.Index(fields=["event", "computed_at"], name="plan_rev_event_time_idx"),
        ]

    def __str__(self):
        label = self.event.title if self.event_id else "(일정 없음)"
        return f"{label} — {self.get_status_display()} {self.computed_at:%m-%d %H:%M}"


# Partly AI-generated (Claude)
class BufferAdjustment(models.Model):
    """안전 버퍼 조정 이력(`planning.buffers`). 사용자의 마지막 행 `minutes` 가 지금 버퍼다.

    바뀐 때만 행을 남긴다. 행이 없으면 기본값(10분)이다. 주간 리포트가 "버퍼 n분 → m분
    으로 조정한 이유" 를 이 행으로 쓴다. 근거 수치도 함께 남긴다 — 나중에 규칙을 바꿔도
    그때 무엇을 보고 바꿨는지 남아 있어야 한다.
    """

    class Reason(models.TextChoices):
        LATE_MORE_THAN_PROMISED = "late_more", "약속보다 잦은 지각"
        BUFFER_UNUSED = "unused", "쓰지 않은 버퍼"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="buffer_adjustments",
        verbose_name="사용자",
    )
    previous_minutes = models.PositiveSmallIntegerField("이전 버퍼(분)")
    minutes = models.PositiveSmallIntegerField("새 버퍼(분)")
    reason = models.CharField("이유", max_length=16, choices=Reason.choices)

    # 판단에 쓴 아침들. 모두 직전 조정 뒤에 결정된 계획이다.
    sample_count = models.PositiveSmallIntegerField("본 아침 수")
    late_count = models.PositiveSmallIntegerField("지각 수")
    # 계획들이 약속한 정시 확률로 셈한 지각 기대 수. Σ(1 − 정시 확률).
    expected_late = models.FloatField("약속한 지각 수")
    mean_slack_minutes = models.FloatField("평균 여유(분)")
    # 가장 빠듯했던 아침의 여유. 음수면 그만큼 늦었다.
    tightest_slack_minutes = models.FloatField("가장 적은 여유(분)")
    median_late_minutes = models.FloatField("지각 분 중앙값", null=True, blank=True)

    # 조정 시각. 다음 조정은 이 뒤에 결정된 아침만 센다.
    created_at = models.DateTimeField("조정 시각", auto_now_add=True)

    class Meta:
        db_table = "planning_buffer_adjustment"
        verbose_name = "버퍼 조정"
        verbose_name_plural = "버퍼 조정"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="buffer_adj_user_time_idx"),
        ]

    def __str__(self):
        return f"{self.previous_minutes}분 → {self.minutes}분 ({self.get_reason_display()})"
