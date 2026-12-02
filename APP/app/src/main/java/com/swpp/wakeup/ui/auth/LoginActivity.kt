package com.swpp.wakeup.ui.auth

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.res.stringResource
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.swpp.wakeup.MainActivity
import com.swpp.wakeup.R
import com.swpp.wakeup.data.local.SessionState
import com.swpp.wakeup.data.local.TokenStore
import com.swpp.wakeup.domain.model.SocialProvider
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitTheme
import kotlinx.coroutines.launch

/**
 * 앱 진입 화면. Figma ⑦ 로그인 / ⑩ 회원가입 두 화면을 호스팅한다.
 *
 * 네비게이션 라이브러리를 넣지 않았다. 화면이 둘뿐이고 서로만 오가므로
 * [AuthViewModel.UiState.screen] 분기로 충분하다. 화면이 늘어나면
 * Navigation Compose 를 도입한다(front-spec 논의 항목).
 *
 * 로그인·가입이 성공하면 [MainActivity] 로 넘어가고 이 액티비티는 종료한다.
 * 뒤로 눌러 로그인 화면으로 되돌아오는 것을 막기 위해서다. 환영 문구는
 * 여기서 띄우지 않고 닉네임만 넘긴다. 여기서 스낵바를 띄우면 suspend 가
 * 끝날 때까지 화면 전환이 밀린다.
 */
class LoginActivity : ComponentActivity() {

    override fun onResume() {
        super.onResume()
        // 앱 아이콘이 여는 첫 화면이다. 로그인이 끊겨도 기기에 걸린 알람은 울린다 — 울리는 중이면 알람 화면을 띄운다.
        // (Partly AI-generated (Claude), 알파 테스트 12-01)
        com.swpp.wakeup.alarm.AlarmRingSession.showScreenIfRinging(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // ------------------------------------------------------------------
        // 이미 로그인했으면 이 화면을 건너뛴다
        // ------------------------------------------------------------------
        //
        // 토큰은 [TokenStore] 가 디스크에 들고 있고, access 가 만료되면
        // [com.swpp.wakeup.data.remote.TokenRefreshAuthenticator] 가 refresh 로
        // 갱신한다. 서버 설정은 access 30분 / refresh 14일이다. 즉 **유지할 재료는
        // 처음부터 다 있었고** 진입점에서 그것을 보지 않았을 뿐이다.
        //
        // `setContent` **앞에서** 판단한다. 뒤에서 하면 로그인 화면이 한 프레임
        // 그려진 뒤 전환되어 깜빡인다.
        //
        // 만료 여부는 검사하지 않는다. refresh 까지 죽었으면 첫 요청이 401 을 받고
        // authenticator 가 토큰을 지우면서 [SessionState] 를 켜고, MainActivity 가
        // 그것을 보고 이 화면으로 되돌린다. 클라이언트에서 JWT 를 파싱해 미리
        // 판단할 수도 있지만, 서버 시계와 어긋나면 **멀쩡한 세션을 버리게** 된다.
        if (TokenStore(this).isLoggedIn) {
            // 앞선 세션이 남긴 만료 표시를 내린다. 남아 있으면 들어가자마자
            // 다시 튕긴다.
            SessionState.clearExpired()
            goToMain(nickname = null)
            return
        }

        // 여기까지 왔으면 로그인이 필요한 상태다. 앞 세션의 표시를 내려 둔다.
        SessionState.clearExpired()

        enableEdgeToEdge()

        // 액티비티 전환을 페이드로 덮는다. 기본 전환은 창이 아래에서
        // 튀어오르는 모양이라 Compose 내부 전환과 결이 다르다. minSdk 34.
        overrideActivityTransition(OVERRIDE_TRANSITION_OPEN, R.anim.activity_enter, R.anim.activity_exit)
        overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, R.anim.activity_enter, R.anim.activity_exit)

        // 배경이 항상 어두우므로 시스템 바 아이콘을 밝게 고정한다.
        // enableEdgeToEdge 는 시스템 다크모드 설정을 따라가므로, 지정하지 않으면
        // 라이트 모드 기기에서 아이콘이 검게 나와 배경에 묻힌다.
        WindowInsetsControllerCompat(window, window.decorView).apply {
            isAppearanceLightStatusBars = false
            isAppearanceLightNavigationBars = false
        }

        setContent {
            JitTheme {
                AuthHost(
                    onAuthenticated = ::goToMain,
                )
            }
        }
    }

    /**
     * @param nickname 환영 문구에 쓸 이름. **자동 로그인**은 null 이다.
     *   앱을 다시 열 때마다 "환영합니다" 가 뜨면 성가시다.
     */
    private fun goToMain(nickname: String?) {
        startActivity(
            Intent(this, MainActivity::class.java).apply {
                if (nickname != null) putExtra(MainActivity.EXTRA_WELCOME_NICKNAME, nickname)
            }
        )
        finish()
    }
}

// Partly AI-generated (Claude)
@Composable
private fun AuthHost(
    onAuthenticated: (String?) -> Unit,
) {
    val viewModel: AuthViewModel = viewModel()
    val state by viewModel.state.collectAsStateWithLifecycle()

    val snackbarHostState = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    val activity = LocalActivity.current

    // 카카오·Google SDK 는 화면이 있어야 한다(카카오톡·브라우저·계정 선택 창). 받은 토큰만
    // ViewModel 로 넘긴다. (Partly AI-generated (Claude))
    val startSocial: (SocialProvider) -> Unit = { provider ->
        if (activity != null && viewModel.beginSocial(provider)) {
            scope.launch {
                // 화면이 사라져 취소돼도 "확인 중…" 에 멈추지 않게 결과를 꼭 넘긴다.
                var outcome: SocialSignIn.Outcome = SocialSignIn.Outcome.Cancelled
                try {
                    outcome = SocialSignIn.idToken(activity, provider)
                } finally {
                    viewModel.onSocialOutcome(provider, outcome)
                }
            }
        }
    }

    // 가입 · 처음 가입 · 비밀번호 찾기에서 시스템 뒤로는 화면의 ‹ 와 같다(코드 확인 → 코드 요청 → 로그인).
    // 서버를 기다리는 동안에도 켜 두고(STAY) 움직이지 않는다 — 꺼 두면 시스템 기본 동작이 앱을 닫는다(11-19 이식,
    // PM A-3). 로그인 화면은 받지 않아 뒤로가 앱을 닫는다. (Partly AI-generated (Claude))
    BackHandler(enabled = state.handlesSystemBack) {
        viewModel.onSystemBack()
    }

    // 인증 성공을 한 번만 소비한다. 재구성마다 화면이 뛰지 않게 한다.
    // 환영 문구는 MainActivity 가 띄운다. 여기서 스낵바를 await 하면
    // 그 시간 동안 화면이 그대로 멈춰 있어 반응이 느리게 느껴진다.
    LaunchedEffect(state.authenticatedNickname) {
        val nickname = state.authenticatedNickname
        if (nickname != null) {
            viewModel.consumeAuthenticated()
            onAuthenticated(nickname)
        }
    }

    Scaffold(
        modifier = Modifier.semantics { testTagsAsResourceId = true },
        containerColor = JitColor.Bg,
        // 키보드(ime)도 포함한다. edge-to-edge 에서는 adjustResize 가 창을 줄여 주지
        // 않으므로, 빼면 키보드가 아래 칸을 덮고 스크롤로도 닿지 않는다.
        contentWindowInsets = WindowInsets.systemBars.union(WindowInsets.ime),
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { innerPadding ->
        AnimatedContent(
            targetState = state.screen,
            transitionSpec = {
                // 가입·약관으로 갈 때는 오른쪽에서, 로그인으로 돌아올 때는 왼쪽에서.
                val direction = if (targetState != AuthViewModel.Screen.LOGIN) 1 else -1
                val enter = slideInHorizontally(
                    animationSpec = tween(280, easing = FastOutSlowInEasing),
                ) { full -> direction * full / 5 } + fadeIn(tween(200))
                val exit = slideOutHorizontally(
                    animationSpec = tween(280, easing = FastOutSlowInEasing),
                ) { full -> -direction * full / 5 } + fadeOut(tween(160))
                enter togetherWith exit
            },
            label = "auth-nav",
        ) { screen ->
            when (screen) {
                AuthViewModel.Screen.LOGIN -> LoginScreen(
                    email = state.email,
                    password = state.password,
                    loading = state.loading,
                    error = state.error,
                    canSubmit = state.canSubmitLogin,
                    onEmailChange = viewModel::onEmailChange,
                    onPasswordChange = viewModel::onPasswordChange,
                    onLoginClick = viewModel::login,
                    onSignupClick = viewModel::goToSignup,
                    onGoogleClick = { startSocial(SocialProvider.GOOGLE) },
                    onKakaoClick = { startSocial(SocialProvider.KAKAO) },
                    modifier = Modifier.padding(innerPadding),
                    waking = state.waking,
                    socialBusy = state.socialBusy,
                    socialNotice = state.socialNotice,
                    onForgotClick = viewModel::goToResetRequest,
                    // 로그인 잠금은 지금 입력한 계정이 잠긴 계정일 때만 보인다(BE-A3)
                    lockedUntilMillis = state.lockedUntilMillis?.takeIf { state.locked },
                    nowMillis = state.nowMillis,
                    attemptsHint = state.attemptsHint,
                )

                AuthViewModel.Screen.RESET_REQUEST -> PasswordResetRequestScreen(
                    email = state.email,
                    loading = state.loading,
                    error = state.error,
                    canSubmit = state.canRequestReset,
                    onEmailChange = viewModel::onEmailChange,
                    onSubmitClick = viewModel::requestReset,
                    onBackClick = viewModel::goBackFromReset,
                    modifier = Modifier.padding(innerPadding),
                    waking = state.waking,
                )

                AuthViewModel.Screen.RESET_CONFIRM -> PasswordResetConfirmScreen(
                    sentTo = state.resetSentTo ?: state.email,
                    code = state.resetCode,
                    password = state.password,
                    passwordConfirm = state.passwordConfirm,
                    passwordsMatch = state.passwordsMatch,
                    passwordCheck = state.passwordCheck,
                    passwordCheckError = state.passwordCheckError,
                    loading = state.loading,
                    error = state.error,
                    info = state.resetInfo,
                    canSubmit = state.canSubmitResetConfirm,
                    onCodeChange = viewModel::onResetCodeChange,
                    onPasswordChange = viewModel::onPasswordChange,
                    onPasswordConfirmChange = viewModel::onPasswordConfirmChange,
                    onSubmitClick = viewModel::confirmReset,
                    onResendClick = viewModel::resendReset,
                    onBackClick = viewModel::goBackFromReset,
                    modifier = Modifier.padding(innerPadding),
                    waking = state.waking,
                )

                AuthViewModel.Screen.SOCIAL_TERMS -> state.socialTerms?.let { draft ->
                    SocialTermsScreen(
                        provider = draft.provider,
                        nickname = draft.nickname,
                        agreed = draft.agreed,
                        loading = state.socialBusy != null,
                        error = state.error,
                        canSubmit = state.canAgreeSocialTerms,
                        onNicknameChange = viewModel::onSocialNicknameChange,
                        onAgreedChange = viewModel::onSocialTermsAgreedChange,
                        onSubmitClick = viewModel::agreeSocialTerms,
                        onBackClick = viewModel::cancelSocialTerms,
                        modifier = Modifier.padding(innerPadding),
                        waking = state.waking,
                    )
                }

                AuthViewModel.Screen.SIGNUP -> SignupScreen(
                    email = state.email,
                    nickname = state.nickname,
                    password = state.password,
                    passwordConfirm = state.passwordConfirm,
                    passwordsMatch = state.passwordsMatch,
                    passwordConfirmMismatch = state.passwordConfirmMismatch,
                    termsAgreed = state.termsAgreed,
                    passwordCheck = state.passwordCheck,
                    passwordCheckError = state.passwordCheckError,
                    loading = state.loading,
                    error = state.error,
                    nicknameError = state.nicknameError,
                    canSubmit = state.canSubmitSignup,
                    onEmailChange = viewModel::onEmailChange,
                    onNicknameChange = viewModel::onNicknameChange,
                    onPasswordChange = viewModel::onPasswordChange,
                    onPasswordConfirmChange = viewModel::onPasswordConfirmChange,
                    onTermsAgreedChange = viewModel::onTermsAgreedChange,
                    onSubmitClick = viewModel::signup,
                    onBackToLoginClick = viewModel::goToLogin,
                    modifier = Modifier.padding(innerPadding),
                    waking = state.waking
                )
            }
        }
    }
}
