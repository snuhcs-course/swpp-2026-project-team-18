package com.swpp.wakeup.ui.auth

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.swpp.wakeup.R
import com.swpp.wakeup.ui.common.JitPrimaryButton
import com.swpp.wakeup.ui.common.JitTextField
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitRadius
import com.swpp.wakeup.ui.theme.JitSpace
import com.swpp.wakeup.ui.theme.JitTheme

// Partly AI-generated (Claude)
/**
 * 회원가입 화면. Figma "10. 회원가입" (node 61:2).
 *
 * 비밀번호 규칙 표시는 **클라이언트 판단이 아니다.** 서버의 Django 검증기
 * (`AUTH_PASSWORD_VALIDATORS`)가 최종 판정을 하고, 여기서는 규칙을 미리
 * 알려주는 안내로만 쓴다. 두 곳에 검증 로직을 두면 반드시 어긋난다.
 * 다만 "비밀번호 확인 일치"만은 왕복 없이 즉시 알 수 있어 클라이언트에서도 본다.
 */
@Composable
fun SignupScreen(
    email: String,
    nickname: String,
    password: String,
    passwordConfirm: String,
    /** 두 비밀번호 칸이 같은지. 확인 칸 오른쪽 ✓ 로만 쓴다. */
    passwordsMatch: Boolean,
    /** 확인 칸에 적힌 것이 위 비밀번호와 다른지. 적는 동안 테두리·라벨이 빨개지고 칸 아래에 이유가 붙는다 */
    passwordConfirmMismatch: Boolean = false,
    termsAgreed: Boolean,
    loading: Boolean,
    error: String?,
    canSubmit: Boolean,
    onEmailChange: (String) -> Unit,
    onNicknameChange: (String) -> Unit,
    onPasswordChange: (String) -> Unit,
    onPasswordConfirmChange: (String) -> Unit,
    onTermsAgreedChange: (Boolean) -> Unit,
    onSubmitClick: () -> Unit,
    onBackToLoginClick: () -> Unit,
    modifier: Modifier = Modifier,
    /** 잠든 공용 서버를 깨우는 중. 오래 걸릴 때만 true 가 된다. */
    waking: Boolean = false,
    passwordCheck: com.swpp.wakeup.data.remote.PasswordCheckResponse? = null,
    passwordCheckError: String? = null,
    /** 서버가 400 으로 거절한 닉네임의 이유. 닉네임 칸 아래에 붙는다(iter4 H2-11) */
    nicknameError: String? = null,
) {
    Column(
        modifier = modifier
            .fillMaxSize()
            .background(JitColor.Bg)
            .verticalScroll(rememberScrollState())
            .testTag("signup_scroll")
            .padding(
                start = JitSpace.ScreenHorizontal,
                end = JitSpace.ScreenHorizontal,
                top = JitSpace.ScreenTop,
                bottom = JitSpace.ScreenBottom
            ),
        verticalArrangement = Arrangement.spacedBy(JitSpace.Section)
    ) {
        // Figma header — 뒤로가기 + "회원가입"
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBackToLoginClick, enabled = !loading) {
                Text(
                    text = "‹",
                    color = JitColor.TextPrimary,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Medium
                )
                Spacer(Modifier.width(10.dp))
                Text(
                    text = stringResource(R.string.auth_signup),
                    color = JitColor.TextSecondary,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }

        Text(
            text = stringResource(R.string.signup_heading),
            color = JitColor.TextPrimary,
            fontSize = 26.sp,
            fontWeight = FontWeight.Bold
        )

        Text(
            text = stringResource(R.string.signup_sub),
            color = JitColor.TextSecondary,
            fontSize = 13.sp
        )

        // 칸 아래 안내 · 글자 수 · 오류 이유(iter4 H2-11, Figma `549:2029`)
        NicknameField(
            label = stringResource(R.string.auth_nickname),
            value = nickname,
            onValueChange = onNicknameChange,
            enabled = !loading,
            serverError = nicknameError,
        )

        EmailField(
            label = stringResource(R.string.auth_email),
            inputTag = "signup_email",
            errorTag = "signup_email_error",
            value = email,
            onValueChange = onEmailChange,
            enabled = !loading
        )

        JitTextField(
            label = stringResource(R.string.auth_password),
            inputTag = "signup_password",
            value = password,
            onValueChange = onPasswordChange,
            isPassword = true,
            passwordToggle = true,
            keyboardType = KeyboardType.Password,
            enabled = !loading
        )

        // Figma 순서: 비밀번호 → 조건 카드 → 비밀번호 확인
        PasswordRuleCard(lengthPassed = passwordCheck?.minLength, mixPassed = passwordCheck?.lettersAndDigits)
        // 검사 API 의 `messages`("이 비밀번호는 너무 짧습니다…" 등)는 그리지 않는다.
        // 조건 카드의 점 색이 같은 내용을 이미 말한다(사용자 결정 10-06).
        // 검사 자체가 실패한 경우(네트워크 등)만 알린다.
        passwordCheckError?.let { ErrorText(it) }
        // 두 점이 다 초록인데 남은 이유(흔한 비밀번호)는 점으로 말할 수 없어 서버 문구를 그대로 보인다(fix/iter4-he-bugs 이식)
        passwordCheck?.extraReason?.let { ErrorText(it, modifier = Modifier.testTag("signup_password_reason")) }

        // 확인 칸은 적는 동안 바로 알려 준다: 다르면 빨간 테두리 + 이유, 완전히 같아지면 초록 ✓
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            JitTextField(
                label = stringResource(R.string.auth_password_confirm),
                inputTag = "signup_password_confirm",
                value = passwordConfirm,
                onValueChange = onPasswordConfirmChange,
                isPassword = true,
                keyboardType = KeyboardType.Password,
                imeAction = ImeAction.Done,
                // 키보드의 완료 키 = 가입 버튼. 버튼이 켜져 있을 때만 제출한다.
                onImeAction = { if (canSubmit) onSubmitClick() },
                enabled = !loading,
                passwordToggle = true,
                isError = passwordConfirmMismatch,
                trailing = if (passwordsMatch) {
                    {
                        Text(
                            text = "✓",
                            color = JitColor.Green,
                            fontSize = 16.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier
                                .testTag("signup_password_confirm_ok")
                                .semantics { contentDescription = "비밀번호가 일치해요" }
                        )
                    }
                } else null
            )
            if (passwordConfirmMismatch) {
                Text(
                    text = stringResource(R.string.auth_password_confirm_mismatch),
                    modifier = Modifier.testTag("signup_password_confirm_error"),
                    color = JitColor.Red,
                    fontSize = 12.sp
                )
            }
        }

        TermsAgreementRow(
            checked = termsAgreed,
            onCheckedChange = onTermsAgreedChange,
            enabled = !loading
        )

        // 가입 요청이 거절되면 버튼 바로 위 빨간 카드(Figma `549:2094`). 꺼진 버튼은 Track 바탕 · 회색 글자(JitPrimaryButton)
        if (error != null) {
            SignupErrorCard(error)
        }

        // 잠든 서버를 깨우는 동안. 버튼만 돌고 있으면 앱이 멈춘 줄 안다.
        if (waking) {
            Text(
                text = stringResource(R.string.auth_waking_server),
                modifier = Modifier.fillMaxWidth(),
                color = JitColor.Amber,
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
            )
        }

        Spacer(Modifier.height(4.dp))

        JitPrimaryButton(
            label = stringResource(R.string.signup_submit),
            modifier = Modifier.testTag("signup_submit"),
            onClick = onSubmitClick,
            enabled = canSubmit,
            loading = loading
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = stringResource(R.string.signup_have_account),
                color = JitColor.TextSecondary,
                fontSize = 12.sp
            )
            Spacer(Modifier.width(6.dp))
            TextButton(onClick = onBackToLoginClick, enabled = !loading) {
                Text(
                    text = stringResource(R.string.auth_login),
                    color = JitColor.Accent,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }
    }
}

// Partly AI-generated (Claude)
/**
 * Figma card-비밀번호규칙 — 서버 검증기 규칙을 미리 알려준다.
 *
 * 조건별 통과 여부는 서버 검사 API(task.md B-1)의 결과를 그대로 넘겨받는다.
 * 앱에서 규칙을 따로 판정하지 않으며, 결과가 없으면(null) 회색으로 둔다.
 */
@Composable
internal fun PasswordRuleCard(
    modifier: Modifier = Modifier,
    lengthPassed: Boolean? = null,
    mixPassed: Boolean? = null,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(JitRadius.Card))
            .background(JitColor.Surface)
            .padding(JitSpace.CardPadding),
        verticalArrangement = Arrangement.spacedBy(JitSpace.CardGap)
    ) {
        RuleRow(stringResource(R.string.signup_rule_length), lengthPassed)
        RuleRow(stringResource(R.string.signup_rule_mix), mixPassed)
    }
}

// Partly AI-generated (Claude)
/** 점 색: 통과 = 초록, 미통과 = 빨강, 아직 결과 없음(null) = 회색. */
@Composable
private fun RuleRow(text: String, passed: Boolean?) {
    val dotColor = when (passed) {
        true -> JitColor.Green
        false -> JitColor.Red
        null -> JitColor.TextSecondary
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(dotColor)
        )
        Spacer(Modifier.width(9.dp))
        Text(text = text, color = JitColor.TextPrimary, fontSize = 12.sp)
    }
}

// Partly AI-generated (Claude)
/**
 * 이용약관 및 개인정보처리방침 동의. 체크하지 않으면 가입 버튼이 꺼진다.
 */
@Composable
internal fun TermsAgreementRow(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    enabled: Boolean,
    modifier: Modifier = Modifier,
    /** 소셜 처음 가입 화면도 같은 줄을 쓴다(Figma ⑦ 변형 `495:9`) */
    tag: String = "signup_terms",
) {
    // 약관 본문 보기(ONE store 재검증 11-28). 가입 전에 무엇을 모으는지 읽을 수 있어야 한다.
    var opened by remember { mutableStateOf<TermsDocument?>(null) }
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .testTag(tag)
                .fillMaxWidth()
                .toggleable(
                    value = checked,
                    enabled = enabled,
                    role = Role.Checkbox,
                    onValueChange = onCheckedChange
                ),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 줄 전체가 눌리므로 체크박스 자체의 클릭은 끈다(onCheckedChange = null).
            Checkbox(
                checked = checked,
                onCheckedChange = null,
                enabled = enabled,
                colors = CheckboxDefaults.colors(
                    checkedColor = JitColor.Accent,
                    uncheckedColor = JitColor.TextSecondary,
                    checkmarkColor = JitColor.Bg
                )
            )
            Spacer(Modifier.width(9.dp))
            Text(
                text = stringResource(R.string.signup_terms),
                color = JitColor.TextPrimary,
                fontSize = 12.sp
            )
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Spacer(Modifier.width(36.dp))
            TermsDocument.entries.forEach { document ->
                TextButton(
                    onClick = { opened = document },
                    modifier = Modifier.testTag("${tag}_view_${document.name.lowercase()}"),
                ) {
                    Text(
                        text = "${document.title} 보기",
                        color = JitColor.Accent,
                        fontSize = 12.sp
                    )
                }
            }
        }
    }
    opened?.let { TermsDetailDialog(document = it, onDismiss = { opened = null }) }
}

// Partly AI-generated (Claude)
@Preview(widthDp = 360, heightDp = 1000, showBackground = true, backgroundColor = 0xFF0E1320)
@Composable
private fun SignupScreenPreview() {
    JitTheme {
        SignupScreen(
            email = "jinho@snu.ac.kr",
            nickname = "김진호",
            password = "swpp2026Alarm",
            passwordConfirm = "swpp2026Alarm",
            passwordsMatch = true,
            passwordConfirmMismatch = false,
            termsAgreed = true,
            loading = false,
            error = null,
            canSubmit = true,
            onEmailChange = {},
            onNicknameChange = {},
            onPasswordChange = {},
            onPasswordConfirmChange = {},
            onTermsAgreedChange = {},
            onSubmitClick = {},
            onBackToLoginClick = {},
        )
    }
}
