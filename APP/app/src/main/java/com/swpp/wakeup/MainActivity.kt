package com.swpp.wakeup

import com.swpp.wakeup.ui.me.MeTabLogic
import com.swpp.wakeup.diagnostics.CrashReport
import com.swpp.wakeup.data.remote.ServerWarmup
import com.swpp.wakeup.domain.model.UserAlarmRule
import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.ExperimentalAnimationApi
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.core.content.ContextCompat
import androidx.core.net.toUri
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.swpp.wakeup.calendar.DeviceCalendar
import com.swpp.wakeup.data.remote.ApiClient
import com.swpp.wakeup.data.repository.RecurrenceScope
import com.swpp.wakeup.domain.model.AlarmTimeChoice
import com.swpp.wakeup.domain.model.ArrivalOutlook
import com.swpp.wakeup.domain.model.CheckpointBasis
import com.swpp.wakeup.domain.model.FasterRoute
import com.swpp.wakeup.domain.model.LateCause
import com.swpp.wakeup.domain.model.PreDepartureCheck
import com.swpp.wakeup.domain.model.RerouteAlert
import com.swpp.wakeup.ui.alarm.checkpointRows
import com.swpp.wakeup.ui.auth.SocialSignIn
import com.swpp.wakeup.domain.model.RouteProgress
import com.swpp.wakeup.domain.model.TripEta
import com.swpp.wakeup.domain.model.TripStage
import com.swpp.wakeup.ui.alarm.ManualArrivalReviewDialog
import com.swpp.wakeup.ui.alarm.AlarmDecisionScreen
import com.swpp.wakeup.ui.alarm.arrivalClockLabel
import com.swpp.wakeup.ui.alarm.liveNote
import com.swpp.wakeup.ui.calendar.CalendarHelpActions
import com.swpp.wakeup.ui.calendar.CalendarImportScreen
import com.swpp.wakeup.ui.calendar.CalendarLinkScreen
import com.swpp.wakeup.ui.common.durationLabel
import com.swpp.wakeup.ui.alarm.AlarmTimeSheet
import com.swpp.wakeup.ui.auth.LoginActivity
import com.swpp.wakeup.ui.events.AddEventScreen
import com.swpp.wakeup.ui.events.AddEventSheet
import com.swpp.wakeup.ui.events.AlarmConfirmSheet
import com.swpp.wakeup.ui.events.AddResumeDialog
import com.swpp.wakeup.ui.events.HomeSetupScreen
import com.swpp.wakeup.ui.events.PrepOnboardingScreen
import com.swpp.wakeup.ui.events.RouteChoiceScreen
import com.swpp.wakeup.ui.help.HelpScreen
import com.swpp.wakeup.ui.help.HelpTopic
import com.swpp.wakeup.ui.home.HomeScreen
import com.swpp.wakeup.ui.home.HomeViewModel
import com.swpp.wakeup.ui.home.forEvent
import com.swpp.wakeup.ui.home.messageFor
import com.swpp.wakeup.ui.me.LearningResetDialog
import com.swpp.wakeup.ui.me.MeTabScreen
import com.swpp.wakeup.reminder.WeeklyReportReminder
import com.swpp.wakeup.ui.morning.MorningProgressScreen
import com.swpp.wakeup.sensing.LocationPermissions
import com.swpp.wakeup.sensing.TripGeofence
import com.swpp.wakeup.ui.nav.AppRoute
import com.swpp.wakeup.ui.nav.AppTab
import com.swpp.wakeup.ui.nav.AppTabBar
import com.swpp.wakeup.ui.onboarding.CoachmarkLogic
import com.swpp.wakeup.ui.onboarding.CoachmarkTargets
import com.swpp.wakeup.ui.onboarding.HomeCoachmark
import com.swpp.wakeup.ui.onboarding.IntroScreen
import com.swpp.wakeup.ui.onboarding.LocalCoachmarkTargets
import com.swpp.wakeup.ui.trip.TripTabLogic
import com.swpp.wakeup.ui.trip.TripTabScreen
import com.swpp.wakeup.ui.places.MapPickScreen
import com.swpp.wakeup.ui.report.ReportDayScreen
import com.swpp.wakeup.ui.report.WeeklyReportScreen
import com.swpp.wakeup.ui.settings.ChangePasswordScreen
import com.swpp.wakeup.ui.settings.EmailVerifyScreen
import com.swpp.wakeup.ui.settings.HomesScreen
import com.swpp.wakeup.ui.settings.PermissionsScreen
import com.swpp.wakeup.ui.settings.SettingsScreen
import com.swpp.wakeup.ui.settings.openPermissionSettings
import com.swpp.wakeup.ui.settings.readDevicePermissions
import com.swpp.wakeup.ui.settings.rememberDevicePermissions
import com.swpp.wakeup.ui.routines.BlockDraftSheet
import com.swpp.wakeup.data.local.FirstRunGuideStore
import com.swpp.wakeup.data.local.SessionState
import com.swpp.wakeup.ui.routines.RoutineEditorScreen
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/**
 * 로그인 후 본 화면. Figma ③ 홈을 시작점으로 ④⑤⑫ 를 호스팅한다.
 *
 * 화면 이동은 [HomeViewModel] 의 스택으로 관리하고 [AnimatedContent] 로
 * 전환한다. 파고들 때는 오른쪽에서 밀려 들어오고 돌아올 때는 반대다.
 */
class MainActivity : ComponentActivity() {

    private var openMorning by mutableStateOf(false)
    private var openEventId by mutableStateOf<Long?>(null)
    private var reviewArrivalEventId by mutableStateOf<Long?>(null)
    private var openReportWeek by mutableStateOf<LocalDate?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        // 액티비티 전환을 부드럽게. minSdk 34 이므로 바로 쓸 수 있다.
        overrideActivityTransition(OVERRIDE_TRANSITION_OPEN, R.anim.activity_enter, R.anim.activity_exit)
        overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, R.anim.activity_enter, R.anim.activity_exit)

        WindowInsetsControllerCompat(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
        }

        // Partly AI-generated (Claude) — fix/iter4-he-bugs 이식(11-19). 시스템이 화면을 다시 만들 때 넘기는 인텐트는 처음 띄운
        // 그대로라, 이미 열고 나간 아침 기록 · 알람 결정 · 리포트와 환영 문구가 다시 나왔다(removeExtra 는 이 프로세스 안의 사본만
        // 지운다). 다시 만들 때는 onSaveInstanceState 가 남긴 "아직 열지 못한 화면" 만 쓴다.
        // 로그인 직후에만 환영 문구를 띄운다. 앱을 다시 열 때는 띄우지 않는다.
        val welcomeNickname = if (savedInstanceState == null) intent.getStringExtra(EXTRA_WELCOME_NICKNAME) else null
        if (savedInstanceState == null) {
            // 알람을 해제하고 넘어온 경우. 아침 기록 화면으로 바로 들어간다.
            openMorning = intent.getBooleanExtra(EXTRA_OPEN_MORNING, false)
            // 경로 바꾸기 제안 알림을 눌러 온 경우. 그 일정의 알람 결정 화면으로 간다.
            openEventId = intent.openEventExtra()
            reviewArrivalEventId = intent.reviewArrivalExtra()
            // 일요일 주간 리포트 알림을 눌러 온 경우. 리포트 탭의 그 주로 간다.
            openReportWeek = intent.reportWeekExtra()
        } else {
            openMorning = savedInstanceState.getBoolean(STATE_OPEN_MORNING, false)
            openEventId = savedInstanceState.getLong(STATE_OPEN_EVENT, -1L).takeIf { it > 0L }
            reviewArrivalEventId = savedInstanceState.getLong(STATE_REVIEW_ARRIVAL, -1L).takeIf { it > 0L }
            // A process restart loses the ViewModel stack while the review is still unopened.
            if (openEventId == null) openEventId = reviewArrivalEventId
            openReportWeek = savedInstanceState.getString(STATE_OPEN_REPORT_WEEK)
                ?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
        }

        setContent {
            JitTheme {
                MainHost(
                    welcomeNickname = welcomeNickname,
                    openMorning = openMorning,
                    onMorningOpened = {
                        openMorning = false
                        intent.removeExtra(EXTRA_OPEN_MORNING)
                    },
                    openEventId = openEventId,
                    onEventOpened = {
                        openEventId = null
                        intent.removeExtra(EXTRA_OPEN_EVENT)
                    },
                    reviewArrivalEventId = reviewArrivalEventId,
                    onArrivalReviewOpened = {
                        reviewArrivalEventId = null
                        intent.removeExtra(EXTRA_REVIEW_ARRIVAL)
                    },
                    openReportWeek = openReportWeek,
                    onReportOpened = {
                        openReportWeek = null
                        intent.removeExtra(EXTRA_OPEN_REPORT_WEEK)
                    },
                    onLoggedOut = ::backToLogin,
                )
            }
        }
    }

    /** 아직 열지 못한 화면만 남긴다. 연 화면은 false · null 이라 다시 만들어져도 다시 열지 않는다 */
    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean(STATE_OPEN_MORNING, openMorning)
        openEventId?.let { outState.putLong(STATE_OPEN_EVENT, it) }
        reviewArrivalEventId?.let { outState.putLong(STATE_REVIEW_ARRIVAL, it) }
        openReportWeek?.let { outState.putString(STATE_OPEN_REPORT_WEEK, it.toString()) }
    }

    override fun onResume() {
        super.onResume()
        // 알람이 소리를 내는 중이면 알람 화면을 띄운다(잠금 화면 권한 · 알림이 모두 꺼진 기기). (Partly AI-generated (Claude))
        com.swpp.wakeup.alarm.AlarmRingSession.showScreenIfRinging(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        // 알람 해제는 CLEAR_TOP + SINGLE_TOP으로 이미 열린 홈을 재사용한다.
        openMorning = intent.getBooleanExtra(EXTRA_OPEN_MORNING, false)
        openEventId = intent.openEventExtra()
        reviewArrivalEventId = intent.reviewArrivalExtra()
        openReportWeek = intent.reportWeekExtra()
    }

    private fun Intent.openEventExtra(): Long? = getLongExtra(EXTRA_OPEN_EVENT, -1L).takeIf { it > 0L }

    private fun Intent.reviewArrivalExtra(): Long? = getLongExtra(EXTRA_REVIEW_ARRIVAL, -1L).takeIf { it > 0L }

    private fun Intent.reportWeekExtra(): LocalDate? =
        getStringExtra(EXTRA_OPEN_REPORT_WEEK)?.let { runCatching { LocalDate.parse(it) }.getOrNull() }

    private fun backToLogin() {
        startActivity(
            Intent(this, LoginActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
        )
        finish()
    }

    companion object {
        /** 로그인 직후 환영 문구에 쓸 닉네임. 없으면 문구를 띄우지 않는다. */
        const val EXTRA_WELCOME_NICKNAME = "welcome_nickname"

        /** 알람 해제 후 아침 기록 화면으로 바로 들어갈지. */
        const val EXTRA_OPEN_MORNING = "open_morning"

        // 다시 만들 때 남기는 "아직 열지 못한 화면"(onSaveInstanceState)
        private const val STATE_OPEN_MORNING = "state_open_morning"
        private const val STATE_OPEN_EVENT = "state_open_event"
        private const val STATE_REVIEW_ARRIVAL = "state_review_arrival"
        private const val EXTRA_REVIEW_ARRIVAL = "review_arrival_event_id"
        private const val STATE_OPEN_REPORT_WEEK = "state_open_report_week"

        /**
         * 알람 해제 직후 아침 기록으로 들어가는 인텐트.
         *
         * `CLEAR_TOP` 과 `SINGLE_TOP` 을 함께 준다. 앱이 이미 떠 있으면 새
         * 인스턴스를 만들지 않고 기존 태스크를 앞으로 가져온다 — 알람 화면은
         * 별도 태스크라서 여기서 스택을 쌓으면 뒤로 가기가 이상해진다.
         */
        fun morningIntent(context: android.content.Context, eventId: Long): Intent =
            Intent(context, MainActivity::class.java)
                .putExtra(EXTRA_OPEN_MORNING, true)
                // eventId 는 지금 쓰지 않는다. 세션이 디스크에 하나뿐이라
                // 화면이 그것을 읽으면 된다. 로그에서 짝을 맞추려고 남긴다.
                .putExtra("morning_event_id", eventId)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

        /** 알림에서 한 일정의 알람 결정 화면으로 바로 들어갈 때의 일정 id */
        const val EXTRA_OPEN_EVENT = "open_event_id"

        // Partly AI-generated (Claude)
        /** 이동 중 알림(경로 바꾸기 제안)에서 그 일정 화면으로. [morningIntent] 와 같은 이유로 홈을 재사용한다 */
        fun eventIntent(context: android.content.Context, eventId: Long): Intent =
            Intent(context, MainActivity::class.java)
                .putExtra(EXTRA_OPEN_EVENT, eventId)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

        /** Notification arrival actions open the same review as the in-app button. */
        fun manualArrivalIntent(context: android.content.Context, eventId: Long): Intent =
            eventIntent(context, eventId).putExtra(EXTRA_REVIEW_ARRIVAL, eventId)

        /** 리포트 탭에서 열 주(아무 날짜, "YYYY-MM-DD"). 서버가 그 날짜가 든 주로 답한다 */
        const val EXTRA_OPEN_REPORT_WEEK = "open_report_week"

        // Partly AI-generated (Claude)
        /** 일요일 주간 리포트 알림에서 리포트 탭의 [week] 로. [morningIntent] 와 같은 이유로 홈을 재사용한다 */
        fun reportIntent(context: android.content.Context, week: LocalDate): Intent =
            Intent(context, MainActivity::class.java)
                .putExtra(EXTRA_OPEN_REPORT_WEEK, week.toString())
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
}

// Partly AI-generated (Claude)
@OptIn(ExperimentalAnimationApi::class)
@Composable
private fun MainHost(
    welcomeNickname: String?,
    openMorning: Boolean,
    onMorningOpened: () -> Unit,
    openEventId: Long?,
    onEventOpened: () -> Unit,
    reviewArrivalEventId: Long?,
    onArrivalReviewOpened: () -> Unit,
    openReportWeek: LocalDate?,
    onReportOpened: () -> Unit,
    onLoggedOut: () -> Unit,
) {
    val viewModel: HomeViewModel = viewModel()
    val state by viewModel.state.collectAsStateWithLifecycle()
    val nav by viewModel.nav.collectAsStateWithLifecycle()
    // 크래시 보고에 지금 화면 이름만 붙인다(일정 id 등 값은 넣지 않는다, A-6).
    LaunchedEffect(nav.current) { CrashReport.setKey(CrashReport.KEY_SCREEN, nav.current::class.simpleName) }
    val plan by viewModel.plan.collectAsStateWithLifecycle()
    val planError by viewModel.planError.collectAsStateWithLifecycle()
    val editLoadingId by viewModel.editLoadingId.collectAsStateWithLifecycle()
    val deletingEventId by viewModel.deletingEventId.collectAsStateWithLifecycle()
    val alarmTimeSheet by viewModel.alarmTimeSheet.collectAsStateWithLifecycle()
    val routeMap by viewModel.routeMap.collectAsStateWithLifecycle()
    // 홈 진행 중 카드의 단계(11-17)
    val trackingSnapshot by com.swpp.wakeup.sensing.TripLiveState.snapshot.collectAsStateWithLifecycle()
    val proposalBusyId by viewModel.proposalBusyId.collectAsStateWithLifecycle()
    // 추적 서비스가 내보내는 실시간 위치. 추적 중이 아니면 null 이다.
    val tripLive by viewModel.tripLive.collectAsStateWithLifecycle()
    val tripArrivals by viewModel.tripArrivals.collectAsStateWithLifecycle()
    val pendingManualArrival by viewModel.pendingManualArrival.collectAsStateWithLifecycle()
    val liveRouteSnapshot by viewModel.liveRoute.collectAsStateWithLifecycle()
    val checkpointState by viewModel.checkpoints.collectAsStateWithLifecycle()
    val tripTab by viewModel.tripTab.collectAsStateWithLifecycle()
    val preDepartureState by viewModel.preDeparture.collectAsStateWithLifecycle()
    val addState by viewModel.add.collectAsStateWithLifecycle()
    val addResumePrompt by viewModel.addResumePrompt.collectAsStateWithLifecycle()
    val addSheetOpen by viewModel.addSheetOpen.collectAsStateWithLifecycle()
    val alarmConfirm by viewModel.alarmConfirm.collectAsStateWithLifecycle()
    val confirmBusyId by viewModel.confirmBusyId.collectAsStateWithLifecycle()
    val passwordChange by viewModel.passwordChange.collectAsStateWithLifecycle()
    val emailVerify by viewModel.emailVerify.collectAsStateWithLifecycle()
    val eventTags by viewModel.eventTags.collectAsStateWithLifecycle()
    val tagAdd by viewModel.tagAdd.collectAsStateWithLifecycle()
    val tagEdit by viewModel.tagEdit.collectAsStateWithLifecycle()
    val recurrenceScopeSupported by viewModel.recurrenceScopeSupported.collectAsStateWithLifecycle()
    val homeSetupState by viewModel.homeSetup.collectAsStateWithLifecycle()
    val prepOnboardingState by viewModel.prepOnboarding.collectAsStateWithLifecycle()
    val routeState by viewModel.routeChoice.collectAsStateWithLifecycle()
    val mapPickState by viewModel.mapPick.collectAsStateWithLifecycle()
    val routineState by viewModel.routine.collectAsStateWithLifecycle()
    val importState by viewModel.calendarImport.collectAsStateWithLifecycle()
    val calendarLinkState by viewModel.calendarLink.collectAsStateWithLifecycle()
    val calendarOnboardingState by viewModel.calendarOnboarding.collectAsStateWithLifecycle()
    // 이번 가입 온보딩의 화면 순서. 뒤로 가기가 앞 단계로 돌아갈 때 쓴다(systemBack 아래).
    val onboardingSteps by viewModel.onboardingSteps.collectAsStateWithLifecycle()
    val reportState by viewModel.report.collectAsStateWithLifecycle()
    val morningSession by viewModel.morning.collectAsStateWithLifecycle()
    val trackingEventId by viewModel.trackingEventId.collectAsStateWithLifecycle()
    val routineNames by viewModel.routineNames.collectAsStateWithLifecycle()
    val homeCoachmarkPending by viewModel.homeCoachmark.collectAsStateWithLifecycle()

    // Partly AI-generated (Claude)
    // ⑧ 의 스크롤 위치. 화면 전환(AnimatedContent)이 ⑧ 을 컴포지션에서 빼므로 화면 안에
    // 두면 ⑨ 에서 돌아올 때마다 맨 위로 튄다. 여기 두고 넘긴다. 주가 바뀌거나 홈에서
    // 새로 열면 맨 위로 보낸다.
    val reportScroll = rememberScrollState()
    // 내 정보 탭도 같은 이유로 여기 둔다. 집 주소 · 설정에서 돌아올 때 보던 자리가 남는다.
    val meScroll = rememberScrollState()
    LaunchedEffect(reportState.weekly?.weekStart, reportState.openCount) {
        reportScroll.scrollTo(0)
    }

    val snackbarHostState = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()

    /** 개발 빌드의 서버 확인 결과. 설정 화면이 읽는다 */
    var serverStatus by remember { mutableStateOf<String?>(null) }

    /**
     * 카카오맵 장소 페이지를 연다.
     *
     * **평점·사진·영업시간이 있는 유일한 곳이다.** 카카오 로컬 API 응답에는 그
     * 값들이 없어서 우리 화면에 별을 그릴 수 없다. 지어내는 대신 원본으로 보낸다.
     */
    val activityContext = LocalContext.current
    // 알림·권한 › "주간 리포트 알림" 스위치. 기기에 저장한다(기본 켬). (Partly AI-generated (Claude))
    var weeklyReminderOn by remember { mutableStateOf(WeeklyReportReminder.isEnabled(activityContext)) }
    val openPlaceUrl: (String) -> Unit = remember(activityContext) {
        { url ->
            // 브라우저가 없는 기기도 있다. 열지 못해도 앱이 죽어서는 안 된다.
            runCatching {
                activityContext.startActivity(Intent(Intent.ACTION_VIEW, url.toUri()))
            }
        }
    }

    // 세션이 끝나면 로그인 화면으로 되돌린다.
    //
    // **이것이 없으면 로그인 유지가 함정이 된다.** refresh 가 만료되면
    // authenticator 가 토큰을 지우는데, 화면은 그것을 모르고 홈에 남아 "다시
    // 로그인해야 한다" 만 반복해서 보여준다. 앱을 다시 열어도 자동으로 들어오므로
    // 사용자는 로그인 화면을 볼 방법을 스스로 찾아야 한다.
    //
    // 네트워크 실패로는 켜지지 않는다 — 그 판정은 RefreshOutcome 이 한다.
    val sessionExpired by SessionState.expired.collectAsStateWithLifecycle()
    LaunchedEffect(sessionExpired) {
        if (sessionExpired) onLoggedOut()
    }

    // 알림·위치 권한을 한 번 요청한다.
    //
    // 알림 권한은 알람의 전제다 — 전체화면 인텐트가 알림을 타고 뜨기 때문에
    // 거부되면 잠금화면에서 알람 화면이 올라오지 못한다.
    // 위치 권한은 출발·도착 판별의 전제다. 없으면 알람은 울리지만 기록이 없다.
    // 배경 위치는 요청하지 않는다 — 추적은 알람 화면에서 시작하므로 필요 없다.
    val context = LocalContext.current
    // 소셜 연결(설정)의 SDK 창을 띄울 화면
    val activity = LocalActivity.current
    // Partly AI-generated (Claude) — 잠금 화면 알람(Android 14 전체 화면 알림)은 대화상자로 줄 수 없다. 알림 · 위치를 물은
    // 다음 같은 단계에서 한 번 설명하고 기기 설정을 열어 준다(알파 테스트 12-01). 그 뒤로는 홈 안내와 알림·권한 줄이 맡는다.
    var askFullScreen by remember { mutableStateOf(false) }
    val checkFullScreen: () -> Unit = {
        val device = readDevicePermissions(context)
        askFullScreen = MeTabLogic.shouldAskFullScreen(
            notifications = device.notifications,
            fullScreen = device.fullScreen,
            askedBefore = FirstRunGuideStore(context).fullScreenAsked(),
        )
    }
    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        // 결과는 화면에서 다시 확인한다. 거부해도 앱은 동작한다
        checkFullScreen()
    }

    LaunchedEffect(Unit) {
        val missing = buildList {
            if (ContextCompat.checkSelfPermission(
                    context, Manifest.permission.POST_NOTIFICATIONS
                ) != PackageManager.PERMISSION_GRANTED
            ) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
            if (!LocationPermissions.granted(context)) {
                addAll(LocationPermissions.REQUESTED)
            }
        }
        if (missing.isNotEmpty()) permissionLauncher.launch(missing.toTypedArray()) else checkFullScreen()
    }

    if (askFullScreen) {
        val answer: (Boolean) -> Unit = { open ->
            askFullScreen = false
            FirstRunGuideStore(context).markFullScreenAsked()
            if (open) openPermissionSettings(context, MeTabLogic.PermissionKind.FULL_SCREEN)
        }
        com.swpp.wakeup.ui.settings.FullScreenAlarmDialog(
            onOpenSettings = { answer(true) },
            onLater = { answer(false) },
        )
    }

    // 환영 문구. 로그인에서 넘어온 경우에만 한 번 띄운다.
    val welcomeText = welcomeNickname?.let { stringResource(R.string.auth_welcome, it) }
    var welcomeShown by remember { mutableStateOf(false) }
    LaunchedEffect(welcomeText) {
        if (welcomeText != null && !welcomeShown) {
            welcomeShown = true
            snackbarHostState.showSnackbar(welcomeText)
        }
    }

    // 안드로이드 뒤로 버튼을 화면 스택에 연결한다. 스택이 하나면 기본 동작
    // (앱 종료)에 맡긴다.
    //
    // 블록 편집 폼은 같은 경로 안에서 겹쳐 뜨므로 스택에 없다. 폼이 열려
    // 있으면 먼저 닫는다 — 그러지 않으면 뒤로가 폼과 목록을 한꺼번에 건너뛴다.
    //
    // 경로 지도 미리보기도 같은 방식이다(⑬ 안에서 겹쳐 그림). 열려 있으면 미리보기만
    // 닫고 경로 목록으로 돌아간다.
    val draftOpen = routineState.editing != null
    val routePreviewOpen = nav.current == AppRoute.RouteChoice && routeState?.previewKey != null
    // 홈이 아닌 탭의 첫 화면에서 뒤로 가면 홈 탭으로 간다(iter4 H2-2, NavState.back).
    // 시스템 뒤로는 화면의 ‹ 와 같은 일을 한다(fix/iter4-he-bugs 이식, 11-19). 저장을 기다리는 동안에는 받되 움직이지
    // 않고, 캘린더 연동 · 준비 시간은 "나중에" 와 같게, 지도는 정리하고 닫는다. 판단은 ui/home/SystemBack.kt.
    // 가입 온보딩에서 되돌아갈 앞 단계가 있는가(UAT 2차 "온보딩 뒤로가기"). 답한 화면은 스택에서 닫히므로
    // 스택이 아니라 ViewModel 이 들고 있는 온보딩 순서에서 찾는다.
    val onboardingBack = com.swpp.wakeup.ui.home.OnboardingQueue.previousStep(onboardingSteps, nav.current) != null
    val systemBack = com.swpp.wakeup.ui.home.systemBackOf(
        nav = nav,
        waiting = com.swpp.wakeup.ui.home.waitingOn(
            top = nav.current,
            editSubmitting = addState.submitting,
            homeSetupSubmitting = homeSetupState.submitting,
            prepSubmitting = prepOnboardingState.submitting,
            calendarImporting = importState.importing,
            routineSaving = routineState.saving,
        ),
        blockDraftOpen = draftOpen,
        routePreviewOpen = routePreviewOpen,
        onboardingBack = onboardingBack,
    )
    BackHandler(enabled = systemBack != com.swpp.wakeup.ui.home.SystemBack.SYSTEM) {
        when (systemBack) {
            com.swpp.wakeup.ui.home.SystemBack.STAY -> Unit
            com.swpp.wakeup.ui.home.SystemBack.CLOSE_BLOCK_DRAFT -> viewModel.dismissBlockDraft()
            com.swpp.wakeup.ui.home.SystemBack.CLOSE_ROUTE_PREVIEW -> viewModel.closeRoutePreview()
            // 앞 단계가 있을 때만 온다. 없으면 아래 "나중에" 가 그대로 쓰인다(systemBackOf).
            com.swpp.wakeup.ui.home.SystemBack.ONBOARDING_BACK -> viewModel.onboardingBack()
            com.swpp.wakeup.ui.home.SystemBack.SKIP_CALENDAR_LINK -> viewModel.skipCalendarOnboarding()
            com.swpp.wakeup.ui.home.SystemBack.SKIP_PREP -> viewModel.skipPrepOnboarding()
            com.swpp.wakeup.ui.home.SystemBack.CLOSE_MAP -> {
                viewModel.closeMapPick()
                viewModel.goBack()
            }
            com.swpp.wakeup.ui.home.SystemBack.POP -> viewModel.goBack()
            com.swpp.wakeup.ui.home.SystemBack.SYSTEM -> Unit
        }
    }

    // 일정 추가·집 설정이 끝나면 홈으로 되돌린다.
    LaunchedEffect(addState.done) {
        if (addState.done) {
            // 수정이면 알람 결정 화면으로 돌아간다(같은 goBack). 안내 문구만 다르다.
            val message = addState.doneMessage ?: "일정을 추가했어요"
            // 알람을 계산하지 못한 채 저장했으면 결정 화면의 "다시 계산" 으로 잇는다(A6).
            val recomputeId = addState.routeFailedEventId
            // 수정(전체 화면)만 화면을 뺀다. 새 일정은 시트라 resetAdd 가 시트를 닫는다.
            if (addState.isEditing) viewModel.closeScreen { it is AppRoute.EditEvent }
            viewModel.resetAdd()
            // resetAdd 가 done 을 false 로 돌려 이 효과를 취소하므로, 스낵바는 화면 범위(scope)에서 띄운다.
            // Partly AI-generated (Claude)
            scope.launch {
                if (recomputeId == null && viewModel.alarmConfirm.value != null) {
                    // 알람 확인 시트(H2-8 `547:2095`)가 같은 말을 더 자세히 한다. 스낵바를 겹치지 않는다.
                } else if (recomputeId != null) {
                    val result = snackbarHostState.showSnackbar(
                        message = message,
                        actionLabel = "다시 계산",
                        duration = SnackbarDuration.Long,
                    )
                    if (result == SnackbarResult.ActionPerformed) viewModel.openAlarmDecision(recomputeId)
                } else {
                    snackbarHostState.showSnackbar(message)
                }
            }
        }
    }

    // Partly AI-generated (Claude)
    // 저장 실패(A1·A3): 입력은 그대로이고, 다시 시도할 수 있는 오류에는 [다시 시도] 를 둔다.
    // 다 띄운 뒤에 지운다(먼저 지우면 키가 바뀌어 스낵바가 바로 취소된다).
    LaunchedEffect(addState.failureNotice?.id) {
        val notice = addState.failureNotice ?: return@LaunchedEffect
        val result = snackbarHostState.showSnackbar(
            message = notice.message,
            actionLabel = "다시 시도".takeIf { notice.retry },
            duration = if (notice.retry) SnackbarDuration.Long else SnackbarDuration.Short,
        )
        if (result == SnackbarResult.ActionPerformed && notice.retry) viewModel.submitAdd()
        viewModel.consumeAddFailureNotice(notice.id)
    }

    // 내 정보 › "기록 초기화" 확인 창. 지우는 동안에는 닫히지 않는다.
    if (state.learningResetPrompt) {
        LearningResetDialog(
            busy = state.learningResetBusy,
            onConfirm = viewModel::confirmLearningReset,
            onDismiss = viewModel::dismissLearningReset,
        )
    }

    // 알람 시각 바꾸기 바텀시트(iter4 H2-3, Figma `546:1595`). ⑤ 지각 위험 화면을 대신한다.
    alarmTimeSheet.eventId?.let { sheetEventId ->
        val sheetPlan = alarmTimeSheet.plan?.takeIf { it.eventId == sheetEventId }
        AlarmTimeSheet(
            subtitle = sheetPlan?.let { p ->
                com.swpp.wakeup.ui.home.HomeLabels.alarmSheetSubtitle(p.eventTitle, p.eventPlace)
            },
            options = alarmTimeSheet.options,
            selectionKey = sheetEventId,
            onConfirm = { key, scope -> viewModel.saveAlarmTimeOption(sheetEventId, key, scope) },
            // 직접 정한 시각(BE-H3b). 서버 버전은 홈을 받을 때 이미 확인했다(ServerWarmup).
            customSupported = UserAlarmRule.supported(ServerWarmup.serverVersion),
            onConfirmCustom = { minutes, scope -> viewModel.saveAlarmTimeCustom(sheetEventId, minutes, scope) },
            userAlarm = sheetPlan?.userAlarm == true,
            onRevert = { scope -> viewModel.revertAlarmTime(sheetEventId, scope) },
            // 반복 회차면 "이 일정만 / 이후 일정 모두" 를 묻는다(알파 피드백 12-01). 서버가 0.23.0 미만이면 묻지 않는다.
            scopeChoices = RecurrenceScope.alarmChoices(
                recurring = sheetPlan?.recurring == true,
                supported = RecurrenceScope.alarmSupported(ServerWarmup.serverVersion),
            ),
            onDismiss = viewModel::dismissAlarmTimeSheet,
            // 서버가 정한 추천 칸(BE-H3e). 없으면 "추천" 을 붙이지 않는다
            recommendedKey = alarmTimeSheet.options?.recommendedKey,
            goalTau = sheetPlan?.tauUsed,
            initialMinutesOfDay = sheetPlan?.let { p ->
                p.alarmAt?.let { AlarmTimeChoice.minutesOfDay(it, p.meridiem) }
            },
            startMinutesOfDay = sheetPlan?.startAtMillis?.let { minutesOfDay(it) },
            currentProbability = sheetPlan?.onTimeProbability,
            canRestoreDefault = sheetPlan?.tauSourceLabel == AlarmTimeChoice.MANUAL_TAU_SOURCE,
            loading = alarmTimeSheet.loading,
            saving = alarmTimeSheet.saving,
            canWrite = alarmTimeSheet.canWrite,
            error = alarmTimeSheet.error,
            onRetry = { viewModel.loadRiskOptions(sheetEventId) },
            onHelp = { viewModel.openHelp(HelpTopic.RISK_LEVELS) },
        )
    }

    // 쓰다 만 일정이 있을 때 "일정 추가" 를 누르면 이어 쓸지 묻는다(A4).
    if (addResumePrompt) {
        AddResumeDialog(
            onResume = viewModel::resumeAddDraft,
            onDiscard = viewModel::discardAddDraft,
            onDismiss = viewModel::dismissAddResumePrompt,
        )
    }
    LaunchedEffect(homeSetupState.done) {
        if (homeSetupState.done) {
            // 건너뛴 경우에는 저장한 것이 없다. 준비 시간 온보딩과 같은 이유로
            // 확인 문구를 띄우지 않는다 — 저장되지 않은 것을 저장했다고 말한다.
            val saved = homeSetupState.saved
            val extra = homeSetupState.target == HomeViewModel.HomeTarget.EXTRA
            // 저장을 마친 그 화면만 닫는다(fix/iter4-he-bugs 이식). 위에 다른 화면이 열렸으면 그 화면은 그대로다.
            viewModel.closeScreen { it == AppRoute.HomeSetup }
            viewModel.resetHomeSetup()
            if (saved) snackbarHostState.showSnackbar(if (extra) "다른 집을 저장했어요" else "집 주소를 저장했어요")
        }
    }
    LaunchedEffect(prepOnboardingState.done) {
        if (prepOnboardingState.done) {
            // 건너뛴 경우에는 저장한 값이 없으므로 확인 문구를 띄우지 않는다.
            // "저장했습니다" 를 띄우면 저장되지 않은 것을 저장했다고 말한다.
            val saved = prepOnboardingState.parsed
            viewModel.closeScreen { it == AppRoute.PrepOnboarding }
            viewModel.resetPrepOnboarding()
            if (saved != null) {
                // "1시간 5분" 처럼 화면 · 휠과 같은 표기. "분"·"간" 모두 받침이 있어 "으로" 고정.
                snackbarHostState.showSnackbar("평소 준비 시간을 ${durationLabel(saved)}으로 저장했어요")
            }
        }
    }
    LaunchedEffect(importState.done) {
        if (importState.done) {
            val label = importState.resultLabel
            viewModel.closeScreen { it == AppRoute.CalendarImport }
            viewModel.resetCalendarImport()
            snackbarHostState.showSnackbar(label ?: "캘린더에서 가져왔어요")
        }
    }
    // Partly AI-generated (Claude) — ⑱ 캘린더 연동. 건너뛰었으면 저장한 것이 없으므로 말하지 않는다.
    LaunchedEffect(calendarOnboardingState.done) {
        if (calendarOnboardingState.done) {
            val saved = calendarOnboardingState.savedCount
            viewModel.closeScreen { it == AppRoute.CalendarLink }
            viewModel.resetCalendarOnboarding()
            if (saved != null) snackbarHostState.showSnackbar("캘린더 ${saved}개를 연동했어요")
        }
    }
    // 기기 설정에서 캘린더 권한을 켜고 돌아왔을 수 있다. 바뀐 경우에만 다시 읽는다.
    LifecycleResumeEffect(Unit) {
        viewModel.onCalendarScreenResumed()
        onPauseOrDispose { }
    }
    // 홈 목록을 지금 시각으로 다시 거르고, 1분이 지났으면 서버에서도 다시 받는다.
    // 이것이 없으면 지난 일정이 앱을 다시 켤 때까지 남는다(todo P0). 캘린더 쪽과
    // 이유가 달라 따로 둔다.
    LifecycleResumeEffect(Unit) {
        viewModel.onForeground()
        onPauseOrDispose { viewModel.onBackground() }
    }

    // ViewModel 의 한 번짜리 안내("안 감" 표시, 아침 기록 자동 종료). 다 띄운 뒤에 지운다 —
    // 먼저 지우면 키가 바뀌어 스낵바가 바로 취소된다.
    LaunchedEffect(state.notice) {
        val notice = state.notice ?: return@LaunchedEffect
        val undoId = notice.undoSkipEventId
        val undoRoute = notice.undoRoute
        val undoAlarm = notice.undoAlarm
        val canUndo = undoId != null || undoRoute != null || undoAlarm != null
        val result = snackbarHostState.showSnackbar(
            message = notice.message,
            actionLabel = if (canUndo) "되돌리기" else null,
            duration = if (canUndo) SnackbarDuration.Long else SnackbarDuration.Short,
        )
        if (result == SnackbarResult.ActionPerformed) {
            if (undoId != null) viewModel.setSkipped(undoId, false)
            // 더 빠른 경로로 바꾼 것을 되돌린다(11-16)
            if (undoRoute != null) viewModel.undoRouteSwitch(undoRoute)
            // 알람 시각을 바꾸기 전으로(C1-9)
            if (undoAlarm != null) viewModel.undoAlarmChange(undoAlarm)
        }
        viewModel.consumeNotice(notice)
    }

    // 알람을 해제하고 넘어왔으면 아침 기록으로 바로 들어간다. 한 번만 한다 —
    // 사용자가 뒤로 나갔는데 다시 밀어 넣으면 화면을 벗어날 수 없다.
    LaunchedEffect(openMorning) {
        if (openMorning) {
            viewModel.dismissManualArrival()
            viewModel.openMorning()
            onMorningOpened()
        }
    }

    // 경로 바꾸기 제안 알림을 눌렀다. 아침 기록과 같은 이유로 한 번만 연다.
    LaunchedEffect(openEventId) {
        openEventId?.let {
            viewModel.dismissManualArrival()
            viewModel.openTrip(it)
            onEventOpened()
        }
    }

    // Load the target plan first; tapping a notification never records arrival on its own.
    LaunchedEffect(reviewArrivalEventId, openEventId, nav.current, plan?.eventId, planError?.eventId) {
        reviewArrivalEventId?.let { eventId ->
            when {
                // The event-opening effect runs first and consumes this marker.
                openEventId == eventId -> Unit
                nav.current != AppRoute.AlarmDecision(eventId) -> onArrivalReviewOpened()
                plan?.eventId == eventId -> {
                    viewModel.markArrived(eventId)
                    onArrivalReviewOpened()
                }
                planError?.eventId == eventId -> onArrivalReviewOpened()
            }
        }
    }

    pendingManualArrival?.let { review ->
        ManualArrivalReviewDialog(
            position = review.position,
            onConfirm = viewModel::confirmManualArrival,
            onDismiss = viewModel::dismissManualArrival,
        )
    }

    // 일요일 주간 리포트 알림을 눌렀다. 위와 같은 이유로 한 번만 연다. (Partly AI-generated (Claude))
    LaunchedEffect(openReportWeek) {
        openReportWeek?.let {
            viewModel.dismissManualArrival()
            viewModel.openReportWeek(it)
            onReportOpened()
        }
    }

    // 캘린더 권한은 **사용자가 가져오기를 누를 때만** 요청한다. 앱을 처음 열
    // 때 함께 묶어 요청하면 무엇에 쓰는지 모르는 상태로 거절하게 된다.
    val calendarPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted -> viewModel.onCalendarPermissionResult(granted) }

    // Partly AI-generated (Claude)
    // ⑱ · ⑯ · 가져오기가 같이 쓴다. 한 번 거절한 뒤 시스템이 대화상자를 더 띄우지 않으면
    // ("다시 묻지 않음") 요청해도 바로 거절로 끝난다. 그때는 앱 권한 화면을 연다.
    val requestCalendarPermission: () -> Unit = {
        val activity = activityContext as? Activity
        val blocked = viewModel.calendarPermissionDenied && activity != null &&
            !activity.shouldShowRequestPermissionRationale(DeviceCalendar.PERMISSION)
        if (blocked) {
            runCatching {
                activityContext.startActivity(
                    Intent(
                        Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        "package:${activityContext.packageName}".toUri(),
                    )
                )
            }
        } else {
            calendarPermissionLauncher.launch(DeviceCalendar.PERMISSION)
        }
    }

    // Partly AI-generated (Claude)
    // "캘린더가 안 보이면" 안내의 버튼. 돌아오면 onCalendarScreenResumed 가 목록을 다시 읽는다.
    // 구글 캘린더 앱이 없으면 그 버튼은 그리지 않는다(매니페스트 <queries> 로 확인).
    val googleCalendarLaunch = remember(activityContext) {
        activityContext.packageManager.getLaunchIntentForPackage(DeviceCalendar.GOOGLE_CALENDAR_PACKAGE)
    }
    val calendarHelp = remember(activityContext, googleCalendarLaunch) {
        CalendarHelpActions(
            openSyncSettings = {
                // 계정 동기화 화면이 없는 기기도 있다. 그때는 설정 첫 화면이라도 연다.
                val opened = runCatching {
                    activityContext.startActivity(Intent(Settings.ACTION_SYNC_SETTINGS))
                }.isSuccess
                if (!opened) runCatching { activityContext.startActivity(Intent(Settings.ACTION_SETTINGS)) }
            },
            openGoogleCalendar = googleCalendarLaunch?.let { intent ->
                { runCatching { activityContext.startActivity(intent) } }
            },
        )
    }

    // Partly AI-generated (Claude)
    // 홈 첫 방문 안내(코치마크, iter4 H2-4). 첫 실행 안내 뒤 홈 탭 첫 화면에 처음 들어가면 한 번 띄운다. 목록을
    // 받은 뒤 화면 전환(280ms)이 끝나 요소가 제자리에 선 다음에 띄워야 구멍이 요소와 맞는다. 한 번 띄운 뒤에는
    // 새로 고침으로 목록이 다시 돌아도 내리지 않는다.
    val coachTargets = remember { CoachmarkTargets() }
    val onHomeRoot = nav.tab == AppTab.HOME && nav.current == AppRoute.Home
    val homeLoading by rememberUpdatedState(state.loading)
    var coachmarkShown by remember { mutableStateOf(false) }
    LaunchedEffect(homeCoachmarkPending, onHomeRoot) {
        coachmarkShown = false
        if (!homeCoachmarkPending || !onHomeRoot) return@LaunchedEffect
        snapshotFlow { homeLoading }.first { !it }
        delay(COACHMARK_DELAY_MS)
        coachmarkShown = true
    }
    // 코치마크가 떠 있으면 뒤로 가기는 코치마크만 닫는다(아래 화면의 뒤로 가기보다 나중에 등록해 먼저 받는다).
    BackHandler(enabled = coachmarkShown) { viewModel.dismissCoachmark() }

    // Partly AI-generated (Claude)
    // ⑫ 일정 화면. 수정은 전체 화면(AppRoute.EditEvent), 새 일정은 홈 위 바텀시트(H2-8 `545:192`)로 같은 화면을 쓴다.
    val addEventContent: @Composable (Modifier, Boolean) -> Unit = { modifier, inSheet ->
        AddEventScreen(
            state = addState,
            hasHome = state.hasHome,
            homePlace = state.homePlace,
            tags = eventTags,
            onTitleChange = viewModel::onAddTitleChange,
            onDateChange = viewModel::onAddDateChange,
            onTimeChange = viewModel::onAddTimeChange,
            onRepeatDayToggle = viewModel::onAddRepeatDayToggle,
            onTagChange = viewModel::onAddTagChange,
            onQueryChange = viewModel::onAddQueryChange,
            onSearch = viewModel::searchPlaces,
            onPlaceSelect = viewModel::onAddPlaceSelected,
            onDestinationHome = viewModel::onAddDestinationHome,
            onLoadMore = viewModel::loadMoreAddPlaces,
            onSortChange = viewModel::onAddSortChange,
            onOpenMap = {
                viewModel.openMapPick(HomeViewModel.MapTarget.DESTINATION)
            },
            onOpenPlaceUrl = openPlaceUrl,
            onOriginQueryChange = viewModel::onAddOriginQueryChange,
            onOriginSearch = viewModel::searchAddOriginPlaces,
            onOriginSelect = viewModel::onAddOriginSelected,
            onOriginLoadMore = viewModel::loadMoreAddOriginPlaces,
            onOriginSortChange = viewModel::onAddOriginSortChange,
            onOriginOpenMap = {
                viewModel.openMapPick(HomeViewModel.MapTarget.ORIGIN)
            },
            onUseCurrentLocation = viewModel::useCurrentLocationForAddOrigin,
            onSetHome = {
                viewModel.resetHomeSetup()
                viewModel.openHomeSetup()
            },
            onPickRoute = viewModel::openRouteChoice,
            onSubmit = viewModel::submitAdd,
            onBack = viewModel::goBack,
            inSheet = inSheet,
            onClose = viewModel::dismissAddSheet,
            recentDestinations = state.recentDestinations,
            onUndoDestination = viewModel::undoDestinationChange,
            modifier = modifier,
            onIncludePrepChange = viewModel::onAddIncludePrepChange,
            savedHomes = state.savedHomes,
            onOriginSavedHome = viewModel::onAddOriginSavedHome,
            tagAdd = tagAdd,
            onAddTag = viewModel::openTagAdd,
            onTagAddLabelChange = viewModel::onTagAddLabelChange,
            onTagAddSubmit = viewModel::submitTagAdd,
            onTagAddDismiss = viewModel::dismissTagAdd,
            tagEdit = tagEdit,
            onEditTag = viewModel::openTagEdit,
            onTagEditLabelChange = viewModel::onTagEditLabelChange,
            onTagRename = viewModel::submitTagRename,
            onTagAskDelete = viewModel::askTagDelete,
            onTagDelete = viewModel::confirmTagDelete,
            onTagEditDismiss = viewModel::dismissTagEdit,
            onSaveScope = viewModel::chooseSaveScope,
            onSaveScopeDismiss = viewModel::dismissSaveScope,
        )
    }

    // 홈 · 탭 바가 코치마크에 자리를 알리고, 코치마크는 Scaffold 위(탭 바 위)에 겹친다. 두 감싸개 안의 Scaffold 는
    // 들여쓰기를 바꾸지 않았다(바뀐 줄을 줄이려고).
    CompositionLocalProvider(LocalCoachmarkTargets provides coachTargets) {
    Box(Modifier.fillMaxSize().semantics { testTagsAsResourceId = true }) {
    Scaffold(
        modifier = Modifier.semantics { testTagsAsResourceId = true },
        containerColor = JitColor.Bg,
        // 키보드(ime)도 포함한다. edge-to-edge 에서는 adjustResize 가 창을 줄여 주지
        // 않으므로, 빼면 키보드가 아래 칸을 덮고 스크롤로도 닿지 않는다.
        contentWindowInsets = WindowInsets.systemBars.union(WindowInsets.ime),
        snackbarHost = { SnackbarHost(snackbarHostState) },
        // 하단 탭(iter4 H2-2). 탭 첫 화면과 둘러보는 화면에만 보인다(AppRoute.showsTabBar).
        bottomBar = {
            if (nav.showsTabBar) AppTabBar(selected = nav.tab, onSelect = viewModel::selectTab)
        },
    ) { innerPadding ->
        AnimatedContent(
            targetState = nav,
            transitionSpec = {
                if (initialState.tab != targetState.tab) {
                    // 탭을 바꿀 때는 밀지 않고 겹쳐 바꾼다. 탭은 옆으로 이어진 화면이 아니다(iter4 H2-2).
                    fadeIn(tween(180)) togetherWith fadeOut(tween(120))
                } else {
                    // 파고들 때는 오른쪽에서, 돌아올 때는 왼쪽에서 들어온다.
                    val direction = if (targetState.forward) 1 else -1
                    val enter = slideInHorizontally(
                        animationSpec = tween(280, easing = FastOutSlowInEasing),
                    ) { full -> direction * full / 5 } + fadeIn(tween(200))
                    val exit = slideOutHorizontally(
                        animationSpec = tween(280, easing = FastOutSlowInEasing),
                    ) { full -> -direction * full / 5 } + fadeOut(tween(160))
                    enter togetherWith exit
                }
            },
            contentKey = { it.current.toString() },
            label = "main-nav",
        ) { target ->
            when (val route = target.current) {
                // 홈 다시 그림(iter4 H2-2, Figma `540:123`). 리포트 · 아침 루틴 · 캘린더 가져오기 입구는
                // 리포트 탭과 내 정보 탭으로 옮겼다. ? 는 도움말(H2-4)이다.
                AppRoute.Home -> {
                    val devicePermissions = rememberDevicePermissions()
                    HomeScreen(
                        notificationsEnabled = devicePermissions.notifications,
                        onEnableNotifications = { com.swpp.wakeup.ui.settings.openPermissionSettings(context, MeTabLogic.PermissionKind.NOTIFICATIONS) },
                        // 잠금 화면 알람이 꺼져 있으면 홈 위에 [켜기] 안내(알파 테스트 12-01). (Partly AI-generated (Claude))
                        fullScreenAlarmAllowed = devicePermissions.fullScreen,
                        onEnableFullScreenAlarm = { com.swpp.wakeup.ui.settings.openPermissionSettings(context, MeTabLogic.PermissionKind.FULL_SCREEN) },
                        state = state,
                        onEventClick = { viewModel.openAlarmDecision(it.id) },
                        onAlarmToggle = viewModel::setAlarmEnabled,
                        onAddEventClick = viewModel::onAddEventClick,
                        onSetHomeClick = {
                            viewModel.resetHomeSetup()
                            viewModel.openHomeSetup()
                        },
                        onMorningClick = viewModel::openMorning,
                        onRoutineClick = viewModel::openRoutineEditor,
                        onConfirmNextAlarm = if (UserAlarmRule.supported(ServerWarmup.serverVersion)) {
                            { event -> viewModel.confirmAlarm(event.id, event.alarmAtMillis?.let { java.time.Instant.ofEpochMilli(it).toString() }) }
                        } else null,
                        confirmBusyId = confirmBusyId,
                        onRetry = { viewModel.refresh() },
                        modifier = Modifier.padding(innerPadding),
                        // [시각 바꾸기] → 알람 시각 바꾸기 바텀시트(H2-3).
                        onChangeAlarmTime = { viewModel.openAlarmTimeSheet(it.id) },
                        onMissedTrackClick = viewModel::startMissedAlarmTracking,
                        onMissedDismiss = viewModel::dismissMissedAlarm,
                        onHelpClick = { viewModel.openHelp() },
                        onSwitchRoute = { event ->
                            event.fasterRoute?.let { viewModel.applyFasterRoute(event.id, it.routeKey, it.alarmAtMillis) }
                        },
                        trackingEventId = trackingEventId,
                        trackingInTransit = trackingSnapshot?.let {
                            it.eventId == trackingEventId && it.phase != com.swpp.wakeup.sensing.TripGeofence.Phase.BEFORE_DEPARTURE
                        } == true,
                        onRestartTracking = viewModel::restartOngoingTracking,
                        onAnswerProposal = { event, accept ->
                            event.proposal?.let { viewModel.answerProposal(event.id, it, accept) }
                        },
                        proposalBusyId = proposalBusyId,
                    )
                }

                is AppRoute.AlarmDecision -> {
                    // 진행률은 계획(경로)과 추적 위치가 **둘 다** 있어야 낼 수
                    // 있다. 하나라도 없으면 null 로 두고 화면이 이유를 말한다.
                    // 30초마다 다시 그린다(fix/iter4-he-bugs 이식, 11-19). 예전에는 다른 값이 바뀔 때까지 "n시간 n분 남았어요" ·
                    // 위치 갱신 줄이 멈춰 있었다.
                    val nowMillis by androidx.compose.runtime.produceState(System.currentTimeMillis(), route.eventId) {
                        while (true) {
                            delay(30_000)
                            value = System.currentTimeMillis()
                        }
                    }
                    val live = tripLive?.takeIf {
                        it.eventId == route.eventId &&
                            it.accuracyM.isFinite() &&
                            it.accuracyM <= TripGeofence.MAX_ACCURACY_M &&
                            nowMillis - it.atMillis in 0..2 * 60_000L
                    }
                    val progress = plan
                        ?.takeIf { it.hasRoutePath }
                        ?.let { p ->
                            // 앞뒤 도보 구간까지 붙여 잰다(11-18: 마지막 도보 중 "경로 이탈" 오판)
                            val home = state.homePlace?.let { h -> com.swpp.wakeup.sensing.GeoPoint(h.lat, h.lng) }
                            live?.let { RouteProgress.ofJourney(p.routePath, p.originPoint ?: home, p.destinationPoint, it.point) }
                        }
                    val arrival = tripArrivals[route.eventId]
                    val stage = plan?.let { viewModel.stageOf(it, arrival, nowMillis) }
                        ?: TripStage.BEFORE_ALARM

                    // 지각 전망. 진행 바의 색이 이것으로 정해진다.
                    //
                    // 알람 전에는 내지 않는다 — 아직 시작하지 않은 여정을 두고
                    // 늦는다/안 늦는다 할 것이 없다. 기록이 없거나(지난 일정·알람
                    // 꺼짐) 어디 있는지 모를 때(출발 확인 안 됨)도 마찬가지다.
                    // 경로를 벗어났을 때도 내지 않는다: 다른 길을 가는 중이면 계획
                    // 속도로 환산한 값이 아무 뜻이 없다.
                    val outlook = plan?.takeIf {
                        stage.canJudgeLateness && progress?.onRoute != false
                    }?.let { p ->
                        if (stage == TripStage.ARRIVED) {
                            (arrival?.atMillis ?: live?.atMillis)?.let {
                                ArrivalOutlook.arrived(it, p.startAtMillis)
                            }
                        } else {
                            val now = System.currentTimeMillis()
                            val onRoute = progress?.takeIf { it.onRoute }
                            // 이동 중이면 관측 속도를 섞는다. 이동 시작 시각은
                            // 서비스가 들고 있다 — 화면에서 처음 본 좌표를
                            // 기준으로 삼으면 늦게 화면을 연 사용자가 "방금
                            // 출발했다" 로 계산된다.
                            val movingSince = live?.movingSinceMillis
                            val remaining = if (onRoute != null && movingSince != null) {
                                TripEta.remainingMinutes(
                                    travelMinutes = p.travelMinutes,
                                    totalM = onRoute.totalM,
                                    traveledM = onRoute.traveledM,
                                    movingMinutes = (now - movingSince) / 60_000.0,
                                )
                            } else {
                                TripEta.plannedRemainingMinutes(
                                    travelMinutes = p.travelMinutes,
                                    ratio = onRoute?.ratio ?: 0f,
                                )
                            }
                            ArrivalOutlook.of(p.startAtMillis, remaining, now)
                        }
                    }
                    // 이동 중 늦으면 바꿀 길(todo §2, Figma ⑦ 변형 `491:9`). 서비스가 받은 최신
                    // 현재-위치 경로로 정한다. 낡았거나 경로를 바꾸기 전에 받은 것이면 내지 않는다.
                    val rerouteBanner = if (stage == TripStage.PREPARING) {
                        // 출발 전: 알람을 끈 직후와 출발 10분 전에 서비스가 확인한 "지금 나가도 늦나"
                        // (Figma ④-c 변형 `513:9`). 출발지 기준이라 이동 중 경로와 따로 둔다.
                        preDepartureState
                            ?.takeIf {
                                it.eventId == route.eventId &&
                                    PreDepartureCheck.isFresh(it.fetchedAtMillis, nowMillis) &&
                                    state.rerouteApplied?.hidesFetchedAt(it.eventId, it.fetchedAtMillis) != true
                            }
                            ?.let { PreDepartureCheck.banner(it.route) }
                    } else {
                        liveRouteSnapshot
                            ?.takeIf {
                                stage == TripStage.IN_TRANSIT &&
                                    it.eventId == route.eventId &&
                                    it.isFresh(nowMillis) &&
                                    state.rerouteApplied?.hides(it) != true
                            }
                            ?.let { RerouteAlert.banner(it.route) }
                    }
                    // 이동 중 정류장과 늦는 이유(Figma ④-c 변형 `510:9`). 출발 시각은 서비스가 정한
                    // 이동 시작 시각이다. 첫 위치부터 집 밖이었으면 실제 출발이 아니므로 쓰지 않는다.
                    val tripOfEvent = tripLive?.takeIf { it.eventId == route.eventId }
                    val departedAt = tripOfEvent?.takeIf { !it.departureMissed }?.movingSinceMillis
                    val freshLive = liveRouteSnapshot?.takeIf {
                        it.eventId == route.eventId &&
                            it.isFresh(nowMillis) &&
                            state.rerouteApplied?.hides(it) != true
                    }
                    val baseKey = CheckpointBasis.baseRouteKey(
                        planRouteKey = plan?.routeKey,
                        appliedRerouteKey = state.rerouteApplied
                            ?.takeIf { it.eventId == route.eventId }?.routeKey,
                    )
                    LaunchedEffect(route.eventId, baseKey, stage) {
                        if (stage == TripStage.IN_TRANSIT) {
                            viewModel.loadCheckpointsIfNeeded(route.eventId, baseKey)
                        }
                    }
                    val lateCause = freshLive?.takeIf { stage == TripStage.IN_TRANSIT }?.let {
                        LateCause.line(
                            lateMinutes = it.route.lateMinutes,
                            departByMillis = plan?.departByMillis,
                            departedAtMillis = departedAt,
                            travelMinutes = plan?.travelMinutes,
                            liveArriveAtMillis = it.route.arriveAtMillis,
                        )
                    }
                    val stopRows = checkpointState
                        ?.takeIf { it.eventId == route.eventId && it.routeKey == baseKey }
                        ?.segments
                        ?.let { checkpointRows(it, plan?.eventPlace.orEmpty().substringBefore(" · "), departedAt) }
                    AlarmDecisionScreen(
                        // 다른 일정의 계획을 이 화면에 그리지 않는다(fix/iter4-he-bugs 이식)
                        plan = plan.forEvent(route.eventId),
                        // 시각 바꾸기 시트가 받아 둔 이 일정의 세 칸. 알약 이름이 서버가 정한 칸을 따른다(P14)
                        riskOptions = alarmTimeSheet.options?.takeIf { alarmTimeSheet.eventId == route.eventId },
                        planError = planError.messageFor(route.eventId),
                        routeSegments = checkpointState?.takeIf { it.eventId == route.eventId && it.routeKey == baseKey }?.segments,
                        onNeedSegments = viewModel::loadCheckpointsIfNeeded,
                        onRetryPlan = { viewModel.retryPlan(route.eventId) },
                        editBusy = editLoadingId == route.eventId,
                        deleteBusy = deletingEventId == route.eventId,
                        canTrack = com.swpp.wakeup.sensing.LocationPermissions.granted(context),
                        coarseOnly = com.swpp.wakeup.sensing.LocationPermissions.coarseOnly(context),
                        nowMillis = nowMillis,
                        onAnswerProposal = { accept ->
                            plan?.proposal?.let { viewModel.answerProposal(route.eventId, it, accept) }
                        },
                        proposalBusy = proposalBusyId == route.eventId,
                        onBack = viewModel::goBack,
                        onChangeRisk = { viewModel.openAlarmTimeSheet(route.eventId) },
                        onEditBlocks = { viewModel.openEventBlocks(route.eventId) },
                        onDelete = { viewModel.deleteEvent(route.eventId) },
                        // 반복 회차면 "이 일정만 / 이후 일정 모두 삭제" 를 묻는다(iter4 A2). 서버가 모르면 묻지 않는다.
                        deleteScopes = RecurrenceScope.deleteChoices(
                            recurring = plan?.recurring == true,
                            supported = recurrenceScopeSupported,
                        ),
                        onDeleteScoped = { viewModel.deleteEvent(route.eventId, it) },
                        // 오른쪽 위 i · 확률 줄 → "정시 도착 확률이 뭐예요?" 시트, 확률이 없거나 다른 i → 도움말(H2-4)
                        onHelp = { viewModel.openHelp(it) },
                        onRecompute = { viewModel.recomputePlan(route.eventId) },
                        // 되돌리기(BE-H3b). 서버가 0.21.0 미만이면 두지 않는다. 확인(승인)은 알람 확인 시트에서만 한다
                        serverSupportsConfirm = UserAlarmRule.supported(ServerWarmup.serverVersion),
                        confirmBusy = confirmBusyId == route.eventId,
                        onRevertAlarm = { viewModel.revertAlarmFromPlan(route.eventId) },
                        // 반복 회차의 되돌리기도 범위를 묻는다(알파 피드백 12-01, 서버 0.23.0 부터)
                        alarmScopes = RecurrenceScope.alarmChoices(
                            recurring = plan?.recurring == true,
                            supported = RecurrenceScope.alarmSupported(ServerWarmup.serverVersion),
                        ),
                        onRevertAlarmScoped = { viewModel.revertAlarmFromPlan(route.eventId, it) },
                        onConfirmAlarm = {
                            viewModel.confirmAlarm(route.eventId, plan?.alarmAtMillis?.let { java.time.Instant.ofEpochMilli(it).toString() })
                        },
                        recomputeBusy = state.recomputeBusyId == route.eventId,
                        modifier = Modifier.padding(innerPadding),
                        nickname = state.nickname,
                        initials = viewModel.avatarInitials(),
                        stage = stage,
                        progress = progress,
                        outlook = outlook,
                        arrivalClock = outlook?.let { arrivalClockLabel(it.predictedMillis) },
                        // 이 이동에서 받은 마지막 위치 기준(11-18). 새 위치가 없다고 "아직 못 받음" 으로 말하지 않는다.
                        freshness = liveNote(tripOfEvent?.atMillis, usable = live != null, nowMillis = nowMillis),
                        routeMap = routeMap?.takeIf { it.eventId == route.eventId },
                        onRouteMapViewport = viewModel::loadRouteMapImage,
                        onRouteMapFit = viewModel::fitRouteMap,
                        onRouteMapGestureEnd = viewModel::onRouteMapGestureEnd,
                        onRouteMapRecenter = viewModel::onRouteMapRecenter,
                        onSkip = { viewModel.setSkipped(route.eventId, true) },
                        onUnskip = { viewModel.setSkipped(route.eventId, false) },
                        skipBusy = state.skipUpdatingId != null,
                        onArrive = { viewModel.markArrived(route.eventId) },
                        onEdit = { viewModel.openEditEvent(route.eventId) },
                        rerouteBanner = rerouteBanner,
                        onReroute = { key -> viewModel.reroute(route.eventId, key) },
                        rerouteBusy = state.rerouteUpdatingId == route.eventId,
                        lateCause = lateCause,
                        checkpoints = stopRows,
                        checkpointsTimed = departedAt != null,
                        fasterRoute = plan?.let { p ->
                            FasterRoute.offer(
                                isComputed = p.isComputed,
                                skipped = p.skipped,
                                alarmOn = p.alarmOn,
                                alarmAtMillis = p.alarmAtMillis,
                                nowMillis = nowMillis,
                                routeKey = p.routeKey,
                                altRouteKey = p.altRouteKey,
                                altLabel = p.altRouteLabel,
                                altFasterMinutes = p.altFasterMinutes,
                                currentTravelMinutes = p.travelMinutes,
                            )
                        },
                        fasterRouteBusy = state.switchRouteBusyId == route.eventId,
                        onSwitchFasterRoute = {
                            viewModel.applyFasterRoute(route.eventId, it.routeKey, it.alarmAtMillis, previousRouteKey = plan?.routeKey)
                        },
                    )
                }

                // 일정 수정은 ⑫ 를 수정 모드로 다시 쓴다(addState.editingEventId). 새 일정은 아래 바텀시트다.
                is AppRoute.EditEvent -> addEventContent(Modifier.padding(innerPadding), false)

                AppRoute.RouteChoice -> RouteChoiceScreen(
                    state = routeState,
                    onSelect = viewModel::onRouteSelected,
                    onConfirm = viewModel::confirmRoute,
                    onRetry = viewModel::retryRouteChoice,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                    // 일정 시작 시각 = 도착 목표. 카드의 출발~도착 시각을 만든다.
                    arriveBy = addState.date.atTime(addState.hour, addState.minute),
                    loadMap = viewModel::loadCandidateMap,
                    onPreview = viewModel::openRoutePreview,
                    onClosePreview = viewModel::closeRoutePreview,
                )

                AppRoute.MapPick -> mapPickState?.let { map ->
                    MapPickScreen(
                        state = map,
                        onViewport = viewModel::loadMapImage,
                        onGestureEnd = viewModel::onMapGestureEnd,
                        onRecenter = viewModel::onMapRecenter,
                        onResearch = viewModel::researchMapArea,
                        onSelect = viewModel::onMapPlaceSelected,
                        onConfirm = viewModel::confirmMapPick,
                        onBack = {
                            viewModel.closeMapPick()
                            viewModel.goBack()
                        },
                        onOpenPlaceUrl = openPlaceUrl,
                        modifier = Modifier.padding(innerPadding),
                    )
                }

                AppRoute.PrepOnboarding -> PrepOnboardingScreen(
                    state = prepOnboardingState,
                    onMinutesChange = viewModel::onPrepOnboardingChange,
                    onSubmit = viewModel::submitPrepOnboarding,
                    onSkip = viewModel::skipPrepOnboarding,
                    // ‹ 는 시스템 뒤로와 같다 — 앞 단계가 있으면 거기로, 없으면 "나중에 입력" 이다.
                    onBack = viewModel::prepOnboardingBack,
                    modifier = Modifier.padding(innerPadding),
                    // [항목으로 나눠 적기] → 아침 루틴. 돌아오면 고르던 준비 시간 화면이 그대로 있다.
                    onSplit = viewModel::openRoutineEditor,
                )

                // Partly AI-generated (Claude) — 첫 실행 안내 세 장(iter4 H2-4). 건너뛰기 · 시작하기는 홈으로.
                // 도움말(iter4 H2-4, Figma `551:1820`). i 로 왔으면 그 질문을 펼친 채로 연다.
                is AppRoute.Help -> HelpScreen(
                    expand = route.expand,
                    onBack = viewModel::goBack,
                    onReplayIntro = viewModel::replayIntro,
                    modifier = Modifier.padding(innerPadding),
                    onSendInquiry = viewModel::sendInquiry,
                    contactEmail = state.accountEmail,
                    onInquirySent = viewModel::onInquirySent,
                )
                AppRoute.Intro -> IntroScreen(
                    onFinish = viewModel::finishIntro,
                    // 1장에서 뒤로 가면 앞 단계(캘린더 연동 등)로 돌아간다. 다시 보기로 열었으면 그대로 마친다.
                    onBack = viewModel::introBack,
                    modifier = Modifier.padding(innerPadding),
                )

                AppRoute.CalendarLink -> CalendarLinkScreen(
                    link = calendarLinkState,
                    state = calendarOnboardingState,
                    onToggle = viewModel::toggleCalendarOnboarding,
                    onRequestPermission = requestCalendarPermission,
                    onSubmit = viewModel::submitCalendarOnboarding,
                    onSkip = viewModel::skipCalendarOnboarding,
                    onBack = viewModel::calendarOnboardingBack,
                    modifier = Modifier.padding(innerPadding),
                    help = calendarHelp,
                )

                AppRoute.HomeSetup -> HomeSetupScreen(
                    state = homeSetupState,
                    onQueryChange = viewModel::onHomeQueryChange,
                    onSearch = viewModel::searchHomePlaces,
                    onSelect = viewModel::onHomePlaceSelected,
                    onLoadMore = viewModel::loadMoreHomePlaces,
                    onSortChange = viewModel::onHomeSortChange,
                    onOpenMap = { viewModel.openMapPick(HomeViewModel.MapTarget.HOME) },
                    onOpenPlaceUrl = openPlaceUrl,
                    onSubmit = viewModel::submitHomeSetup,
                    onSkip = viewModel::skipHomeSetup,
                    onBack = viewModel::homeSetupBack,
                    modifier = Modifier.padding(innerPadding),
                    onLabelChange = viewModel::onHomeLabelChange,
                    savedOnServer = state.savedHomesOnServer,
                )

                // 하단 탭 "이동" 의 첫 화면(iter4 H2-2, Figma `545:1080`). 지금부터 가장 가까운, 경로가 정해진
                // 일정의 출발 시각과 가는 길. 계획은 ④ 와 따로 받는다(viewModel.tripTab).
                AppRoute.Trip -> {
                    val tripEvent = remember(state.sections) { TripTabLogic.pick(state.sections) }
                    // 홈 목록이 바뀌어 알람·시작 시각이 달라지면 계획을 다시 받는다.
                    // 경로만 바꿔도 다시 받는다(11-17) — "장소 · 경로" 줄이 바뀐다.
                    val tripVersion = tripEvent?.let {
                        ((it.alarmAtEpochSecond ?: 0L) * 31 + it.startAtEpochSecond) * 31 + it.placeAndRoute.hashCode()
                    }
                    LaunchedEffect(tripEvent?.id, tripVersion) {
                        viewModel.loadTripPlan(tripEvent?.id, tripVersion)
                    }
                    val tripPlan = tripTab.plan?.takeIf { it.eventId == tripEvent?.id }
                    TripTabScreen(
                        canTrack = com.swpp.wakeup.sensing.LocationPermissions.granted(context),
                        coarseOnly = com.swpp.wakeup.sensing.LocationPermissions.coarseOnly(context),
                        live = tripLive,
                        homePoint = state.homePlace?.let { com.swpp.wakeup.sensing.GeoPoint(it.lat, it.lng) },
                        nickname = state.nickname,
                        initials = viewModel.avatarInitials(),
                        onArrive = tripEvent?.let { e -> { viewModel.markArrived(e.id) } },
                        event = tripEvent,
                        hasEvents = state.totalCount > 0,
                        today = state.today,
                        trip = tripTab,
                        segments = checkpointState
                            ?.takeIf { it.eventId == tripEvent?.id && it.routeKey == tripPlan?.routeKey }
                            ?.segments,
                        // 못 받아 기기 사본을 보이면 그 나이(11-17). [다시 시도] 는 구간만 다시 받는다.
                        segmentsSavedAtMillis = checkpointState
                            ?.takeIf { it.eventId == tripEvent?.id && it.routeKey == tripPlan?.routeKey }
                            ?.savedAtMillis,
                        segmentsFailed = checkpointState
                            ?.takeIf { it.eventId == tripEvent?.id && it.routeKey == tripPlan?.routeKey }
                            ?.failed == true,
                        onRetrySegments = viewModel::retryCheckpoints,
                        fasterRoute = tripPlan?.let { p ->
                            FasterRoute.offer(
                                isComputed = p.isComputed,
                                skipped = p.skipped,
                                alarmOn = p.alarmOn,
                                alarmAtMillis = p.alarmAtMillis,
                                nowMillis = System.currentTimeMillis(),
                                routeKey = p.routeKey,
                                altRouteKey = p.altRouteKey,
                                altLabel = p.altRouteLabel,
                                altFasterMinutes = p.altFasterMinutes,
                                currentTravelMinutes = p.travelMinutes,
                            )
                        },
                        fasterRouteBusy = state.switchRouteBusyId == tripEvent?.id,
                        onSwitchFasterRoute = { offer ->
                            tripEvent?.let { e ->
                                viewModel.applyFasterRoute(e.id, offer.routeKey, offer.alarmAtMillis, previousRouteKey = tripPlan?.routeKey)
                            }
                        },
                        inTransit = tripPlan?.let { viewModel.stageOf(it) } == TripStage.IN_TRANSIT,
                        onOpenEvent = viewModel::openAlarmDecision,
                        // ⑬-b 경로 바꾸기 화면이 일정에 붙기 전에는 일정 수정(⑫)의 경로 칸에서 바꾼다.
                        onChangeRoute = viewModel::openEditEvent,
                        onAddEvent = viewModel::onAddEventClick,
                        onNeedSegments = viewModel::loadCheckpointsIfNeeded,
                        onRetry = { viewModel.loadTripPlan(tripEvent?.id, tripVersion, force = true) },
                        modifier = Modifier.padding(innerPadding),
                        onHelpClick = { viewModel.openHelp() },
                    )
                }

                AppRoute.ChangePassword -> ChangePasswordScreen(
                    state = passwordChange,
                    onCurrentChange = viewModel::onCurrentPasswordChange,
                    onNewChange = viewModel::onNewPasswordChange,
                    onConfirmChange = viewModel::onNewPasswordConfirmChange,
                    onSubmit = viewModel::submitPasswordChange,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                )
                AppRoute.VerifyEmail -> EmailVerifyScreen(
                    state = emailVerify,
                    onCodeChange = viewModel::onEmailVerifyCodeChange,
                    onSubmit = viewModel::confirmEmailVerify,
                    onResend = viewModel::resendEmailVerify,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                )
                // Partly AI-generated (Claude)
                // 하단 탭 "내 정보" 의 첫 화면(iter4 H2-2, Figma `547:1244`). 도움 묶음은 도움말 · 처음 안내 다시 보기(H2-4).
                AppRoute.Me -> MeTabScreen(
                    state = state,
                    routineNames = routineNames,
                    calendarLink = calendarLinkState,
                    permissions = rememberDevicePermissions(),
                    onHomes = viewModel::openHomes,
                    onPrep = viewModel::openPrepOnboarding,
                    onRoutine = viewModel::openRoutineEditor,
                    onCalendar = viewModel::openCalendarImport,
                    onPermissions = viewModel::openPermissions,
                    onSettings = viewModel::openMeSettings,
                    modifier = Modifier.padding(innerPadding),
                    scrollState = meScroll,
                    onHelp = { viewModel.openHelp() },
                    onReplayIntro = viewModel::replayIntro,
                    onResetLearning = viewModel::askLearningReset,
                    onSendReport = { message, email ->
                        viewModel.sendInquiry(message, email, com.swpp.wakeup.domain.model.Inquiry.Source.PROBLEM_REPORT)
                    },
                    contactEmail = state.accountEmail,
                    onReportSent = viewModel::onInquirySent,
                )
                AppRoute.Homes -> HomesScreen(
                    onRenameHome = viewModel::renameSavedHome,
                    state = state,
                    onChangeHome = {
                        viewModel.resetHomeSetup()
                        viewModel.openHomeSetup()
                    },
                    // 기기에만 둔 다른 집(Figma ⑯ 변형 `498:9` ①)
                    onAddExtraHome = viewModel::openExtraHomeSetup,
                    onMakeHomeDefault = viewModel::makeSavedHomeDefault,
                    onRemoveHome = viewModel::removeSavedHome,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                )
                AppRoute.Rooms -> {
                    val roomsViewModel: com.swpp.wakeup.ui.rooms.RoomsViewModel = viewModel()
                    Box(Modifier.padding(innerPadding)) {
                        com.swpp.wakeup.ui.rooms.RoomsScreen(
                            viewModel = roomsViewModel,
                            onExit = viewModel::goBack,
                            onMembershipChanged = { viewModel.refresh() },
                        )
                    }
                }
                AppRoute.Permissions -> PermissionsScreen(
                    state = state,
                    permissions = rememberDevicePermissions(),
                    onOpenSettings = { kind -> openPermissionSettings(activityContext, kind) },
                    weeklyReminder = weeklyReminderOn,
                    onWeeklyReminderChange = { on ->
                        WeeklyReportReminder.setEnabled(activityContext, on)
                        weeklyReminderOn = on
                    },
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                )
                // 내 정보 › 설정(로그인 연결 · 비밀번호 · 로그아웃)
                AppRoute.Settings -> SettingsScreen(
                    state = state,
                    onLogout = {
                        viewModel.logout()
                        onLoggedOut()
                    },
                    onLogoutAll = { viewModel.logoutAll(onLoggedOut) },
                    logoutAllBusy = state.logoutAllBusy,
                    // 카카오·Google 연결(Figma ⑯ `496:29`). SDK 는 화면이 있어야 해서 여기서 부른다.
                    onSocialLink = { provider ->
                        val host = activity
                        if (host != null && viewModel.beginSocialLink(provider)) {
                            scope.launch {
                                var outcome: SocialSignIn.Outcome = SocialSignIn.Outcome.Cancelled
                                try {
                                    outcome = SocialSignIn.idToken(host, provider)
                                } finally {
                                    viewModel.onSocialLinkOutcome(provider, outcome)
                                }
                            }
                        }
                    },
                    onSocialUnlink = viewModel::unlinkSocial,
                    onRetryLoginMethods = viewModel::loadLoginMethods,
                    onChangePassword = viewModel::openChangePassword,
                    onVerifyEmail = viewModel::startEmailVerify,
                    emailVerifySending = emailVerify.sending,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                    // 빌드에 박힌 값이 아니라 실제로 쓰는 주소를 보여준다.
                    // 에뮬레이터면 10.0.2.2 로 바뀌어 있다.
                    devInfo = if (BuildConfig.DEV_TOOLS) {
                        buildString {
                            append("서버 = ${ApiClient.baseUrl}")
                            serverStatus?.let { append("\n$it") }
                        }
                    } else {
                        null
                    },
                    // 디버그 빌드 전용(A-6). 누르면 앱이 죽고, 다시 열 때 크래시 보고가 올라간다.
                    onDevCrash = if (BuildConfig.DEV_TOOLS) {
                        { throw RuntimeException("JustInTime 테스트 크래시(설정 › 개발 정보)") }
                    } else {
                        null
                    },
                    onDevCheck = if (BuildConfig.DEV_TOOLS) {
                        {
                            scope.launch {
                                serverStatus = try {
                                    val res = ApiClient.health.health()
                                    "서버 연결 성공  ok=${res.ok}  version=${res.version ?: "-"}"
                                } catch (e: Exception) {
                                    "서버 연결 실패  ${e.javaClass.simpleName}"
                                }
                            }
                        }
                    } else {
                        null
                    },
                )

                // 정의 편집과 일정별 체크가 같은 화면을 쓴다. 상태의 eventId 로
                // 갈리고, 저장 동작이 다르다는 사실은 화면이 문구로 밝힌다.
                AppRoute.RoutineEditor, is AppRoute.EventBlocks -> RoutineHost(
                    state = routineState,
                    viewModel = viewModel,
                    modifier = Modifier.padding(innerPadding),
                )

                AppRoute.CalendarImport -> CalendarImportScreen(
                    state = importState,
                    onBack = viewModel::goBack,
                    onToggle = viewModel::toggleImportCandidate,
                    onRequestPermission = requestCalendarPermission,
                    onRetry = viewModel::loadCalendarCandidates,
                    onImport = viewModel::submitCalendarImport,
                    modifier = Modifier.padding(innerPadding),
                    link = calendarLinkState,
                    onCalendarToggle = viewModel::setCalendarLinked,
                    help = calendarHelp,
                )

                // 하단 탭 "리포트" 의 첫 화면(iter4 H2-2, Figma `546:1943`). ? 는 도움말(H2-4).
                AppRoute.WeeklyReport -> WeeklyReportScreen(
                    report = reportState.weekly,
                    loading = reportState.loading,
                    error = reportState.error,
                    onPreviousWeek = { viewModel.shiftReportWeek(-1) },
                    onNextWeek = { viewModel.shiftReportWeek(1) },
                    onRetry = { viewModel.loadReport(reportState.week) },
                    onOpenDay = viewModel::openReportDay,
                    modifier = Modifier.padding(innerPadding),
                    scrollState = reportScroll,
                    onHelpClick = { viewModel.openHelp() },
                )

                // Partly AI-generated (Claude)
                is AppRoute.ReportDay -> ReportDayScreen(
                    report = reportState.weekly,
                    longTerm = reportState.longTerm,
                    date = route.date,
                    initialEventId = route.eventId,
                    onBack = viewModel::goBack,
                    modifier = Modifier.padding(innerPadding),
                    onSkip = { id -> viewModel.skipFromReport(route.date, id) },
                    skipEnabled = !reportState.loading && state.skipUpdatingId == null,
                )

                AppRoute.MorningProgress -> MorningProgressScreen(
                    session = morningSession,
                    onBack = viewModel::goBack,
                    onMarkDone = viewModel::markBlockDone,
                    onUndo = viewModel::undoLastBlock,
                    onFinish = viewModel::finishMorning,
                    modifier = Modifier.padding(innerPadding),
                    // 이 일정을 추적 중일 때만 "나서면 저절로 끝남" 이라고 말한다.
                    closesOnDeparture = morningSession.let { it != null && trackingEventId == it.eventId },
                    onSkipToday = viewModel::skipToday,
                    skipping = state.skipUpdatingId != null,
                )
            }
        }
    }

    // Partly AI-generated (Claude)
    // 알람 추가 바텀시트(H2-8 `545:192`). 탭 첫 화면이 보일 때만 그린다 — 경로 고르기 · 지도 · 집 주소로 가면
    // 잠시 내려가고, 돌아오면 같은 값으로 다시 뜬다(값은 뷰모델에 있다).
    // 알람 확인 시트(H2-8 `547:2095`). 알람 추가 시트가 닫히면서 이 시트로 바뀐다.
    alarmConfirm?.let { confirm ->
        AlarmConfirmSheet(
            view = confirm,
            onChangeTime = {
                viewModel.dismissAlarmConfirm()
                viewModel.openAlarmTimeSheet(confirm.eventId)
            },
            onDetails = {
                viewModel.dismissAlarmConfirm()
                viewModel.openAlarmDecision(confirm.eventId)
            },
            onConfirm = { viewModel.dismissAlarmConfirm(confirmed = true) },
            onDismiss = { viewModel.dismissAlarmConfirm() },
            // 시트를 닫고 바꾼다 — 알람이 다시 계산되므로 시트의 시각은 더 이상 맞지 않는다. 결과는 스낵바로.
            onSwitchRoute = { offer ->
                viewModel.dismissAlarmConfirm()
                viewModel.applyFasterRoute(confirm.eventId, offer.routeKey, offer.alarmAtMillis, previousRouteKey = confirm.routeKey)
            },
        )
    }
    if (addSheetOpen && !nav.canGoBack && !addState.isEditing) {
        AddEventSheet(
            locked = addState.submitting && !addState.submitSlow,
            onDismiss = viewModel::dismissAddSheet,
        ) { addEventContent(it, true) }
    }

    // 탭 바까지 덮어야 하므로 Scaffold 위에 그린다.
    AnimatedVisibility(
        visible = coachmarkShown && homeCoachmarkPending && onHomeRoot,
        enter = fadeIn(tween(220)),
        exit = fadeOut(tween(160)),
    ) {
        HomeCoachmark(
            targets = coachTargets,
            card = CoachmarkLogic.cardTarget(hasNextAlarm = state.nextAlarm != null, isEmpty = state.isEmpty),
            onDismiss = viewModel::dismissCoachmark,
        )
    }
    }
    }
}

/** 홈에 들어와 목록을 받은 뒤 코치마크를 띄우기까지. 화면 전환(280ms)이 끝나 요소가 제자리에 서도록 기다린다 */
private const val COACHMARK_DELAY_MS = 450L

/**
 * 루틴 블록 화면 호스트.
 *
 * 목록과 편집 폼을 **같은 경로 안에서** 바꿔 그린다. 폼을 별도 경로로 올리면
 * 저장 후 목록으로 돌아가는 길에 pop 을 두 번 해야 하고, 항목을 연달아 고칠 때
 * 화면 전환 애니메이션이 반복돼 거슬린다.
 *
 * 뒤로 처리는 `MainHost` 의 [BackHandler] 가 담당한다 — 폼이 열려 있으면
 * 폼만 닫는다.
 */
@Composable
private fun RoutineHost(
    state: com.swpp.wakeup.domain.model.RoutineEditorState,
    viewModel: HomeViewModel,
    modifier: Modifier = Modifier,
) {
    val draft = state.editing
    if (draft != null) {
        BlockDraftSheet(
            draft = draft,
            saving = state.saving,
            onName = viewModel::onDraftName,
            onMin = viewModel::onDraftMin,
            onMax = viewModel::onDraftMax,
            onDropCost = viewModel::onDraftDropCost,
            onParallel = viewModel::onDraftParallel,
            onIncluded = viewModel::onDraftIncluded,
            onWeekdays = viewModel::onDraftWeekdays,
            weekdaysSupported = state.weekdaysSupported,
            onSave = viewModel::saveBlockDraft,
            onDelete = viewModel::deleteBlock,
            onDismiss = viewModel::dismissBlockDraft,
            modifier = modifier,
            formError = state.error,
        )
        return
    }

    RoutineEditorScreen(
        state = state,
        onBack = viewModel::goBack,
        onToggleChecked = viewModel::toggleBlockChecked,
        onToggleIncludedByDefault = viewModel::toggleIncludedByDefault,
        onEditBlock = viewModel::startEditBlock,
        onNewBlock = viewModel::startNewBlock,
        onSaveEventBlocks = viewModel::saveEventBlocks,
        onDismissMessages = viewModel::clearRoutineMessages,
        modifier = modifier,
        onOpenRoutine = viewModel::openRoutineEditorFromEvent,
    )
}

/** 밀리초 시각을 그날의 분(0~1439)으로. 알람 시각 바꾸기 시트가 남은 시간을 셀 때 쓴다 */
private fun minutesOfDay(millis: Long): Int =
    Instant.ofEpochMilli(millis).atZone(ZoneId.systemDefault()).let { it.hour * 60 + it.minute }
