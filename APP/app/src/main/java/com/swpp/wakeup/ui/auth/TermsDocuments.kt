package com.swpp.wakeup.ui.auth

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitSpace

// AI-generated (Claude) — ONE store 재검증(11-28): 가입 전 약관 본문 고지
/**
 * 가입 화면에서 "보기" 로 여는 약관 본문. ONE store 검증은 개인정보를 받기 전에 수집 항목 · 목적 · 보관 기간을
 * 읽을 수 있어야 한다고 본다. 서버가 실제로 저장하는 것과 맞춰 적었다(accounts · events · observations ·
 * support). 측위 좌표는 서버로 보내지 않는다(docs/iter5/on-device-location.md). 저장 항목이 바뀌면 이 글도 함께 고친다.
 */
enum class TermsDocument(val title: String, val body: String) {
    SERVICE(
        title = "서비스 이용약관",
        body = """
제1조 (목적)
이 약관은 Team 18(이하 "운영팀")이 제공하는 JustInTime 앱과 서버(이하 "서비스")의 이용 조건과 절차, 이용자와 운영팀의 권리 · 의무를 정합니다.

제2조 (서비스 내용)
서비스는 이용자가 입력한 일정과 이동 기록을 바탕으로 출발 알람 시각을 계산하고, 경로 · 실시간 도착 정보와 주간 리포트를 제공합니다.

제3조 (회원가입과 계정)
1. 이용자는 이 약관과 개인정보 수집 · 이용에 동의하고 이메일 또는 카카오 · 구글 계정으로 가입합니다.
2. 이용자는 자신의 계정 정보를 안전하게 관리해야 하며, 다른 사람의 정보로 가입할 수 없습니다.

제4조 (서비스의 성격과 책임의 한계)
1. 알람 시각과 이동 시간은 외부 지도 · 교통 정보와 과거 기록으로 계산한 예측값이며, 실제 교통 상황과 다를 수 있습니다.
2. 기기 설정(알림 · 위치 권한, 배터리 최적화, 앱 강제 중지 등)이나 네트워크 상태에 따라 알람이 울리지 않을 수 있습니다.
3. 운영팀은 고의 또는 중대한 과실이 없는 한, 예측값과 실제의 차이로 생긴 지각 등의 손해에 책임지지 않습니다.

제5조 (이용자의 의무)
이용자는 서비스를 비정상적인 방법으로 이용하거나, 서버에 과도한 부하를 주거나, 다른 사람의 정보를 도용해서는 안 됩니다.

제6조 (서비스 변경과 중단)
운영팀은 서비스 개선, 서버 점검 등을 위해 서비스의 일부 또는 전부를 변경하거나 일시 중단할 수 있습니다.

제7조 (회원 탈퇴)
이용자는 언제든지 앱의 문의하기로 탈퇴를 요청할 수 있으며, 운영팀은 지체 없이 계정과 관련 정보를 삭제합니다.

제8조 (약관 변경)
약관을 바꿀 때에는 적용일 전에 앱 안에서 알립니다.

부칙
이 약관은 2026년 11월 28일부터 적용합니다.
""".trim(),
    ),
    PRIVACY(
        title = "개인정보 수집 · 이용 동의",
        body = """
JustInTime 운영팀(Team 18)은 서비스 제공을 위해 아래와 같이 개인정보를 수집 · 이용합니다.

1. 수집 항목
[필수 · 가입할 때]
- 이메일 가입: 이메일, 비밀번호(암호화하여 저장), 닉네임
- 카카오 · 구글 가입: 소셜 계정 식별자, 이메일, 닉네임

[서비스를 이용하면서 생성 · 입력되는 정보]
- 일정: 제목, 날짜 · 시각, 출발지 · 도착지 주소와 좌표, 태그
- 집 · 저장한 장소, 준비 루틴과 준비 시간
- 알람 기록(울린 시각, 끈 시각), 출발 · 도착 기록(판정 시각, 도착지까지 거리, 위치 정확도)
- 기기에서 측정한 위치는 출발 · 도착 판정에만 기기 안에서 쓰며, 서버로 보내지 않습니다.
- 문의: 문의 내용, 답변 받을 이메일, 기기 모델, 앱 버전
- 자동 수집: 앱 오류 정보(기기 모델, OS 버전, 오류 기록), 서비스 이용 기록

[선택]
- 캘린더: 일정 가져오기를 쓸 때만 기기 캘린더를 읽으며, 이용자가 고른 일정만 저장합니다.

2. 수집 · 이용 목적
- 회원 식별, 로그인과 계정 관리
- 출발 알람 시각 계산, 경로 · 실시간 도착 정보 제공
- 이용자별 준비 · 이동 시간 학습과 주간 리포트 제공
- 문의 응대, 오류 분석과 서비스 개선

3. 보유 및 이용 기간
회원 탈퇴 시까지 보관하며, 탈퇴를 요청하면 지체 없이 파기합니다. 탈퇴는 앱의 문의하기로 요청할 수 있습니다.

4. 개인정보 처리 위탁 및 외부 서비스
- Render: 서버 및 데이터베이스 호스팅
- Google Firebase: 푸시 알림 전송, 앱 오류 보고
- 카카오: 장소 · 주소 검색, 길찾기, 지도 이미지(검색어와 이용자가 고른 장소의 좌표 전달)
- OpenAI: 주간 리포트 문장 작성(이용 통계만 전달하며 이메일 · 이름은 보내지 않음)

5. 동의를 거부할 권리
이용자는 개인정보 수집 · 이용에 동의하지 않을 수 있습니다. 다만 필수 항목에 동의하지 않으면 회원가입과 서비스 이용이 불가능합니다.

6. 문의
개인정보 관련 문의는 앱의 문의하기로 보내 주세요.
개인정보 보호책임자: 김수연 (JustInTime 운영팀, Team 18), 연락처: 앱 문의하기
""".trim(),
    ),
}

/** 약관 본문 전체 화면. 닫기만 있다. 동의는 가입 화면의 체크박스로 한다. */
@Composable
fun TermsDetailDialog(document: TermsDocument, onDismiss: () -> Unit) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Column(
            modifier = Modifier
                .testTag("terms_detail_${document.name.lowercase()}")
                .fillMaxSize()
                .background(JitColor.Bg)
                .padding(horizontal = JitSpace.ScreenHorizontal, vertical = JitSpace.ScreenTop),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = document.title,
                    modifier = Modifier.weight(1f),
                    color = JitColor.TextPrimary,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
                TextButton(onClick = onDismiss, modifier = Modifier.testTag("terms_detail_close")) {
                    Text("닫기", color = JitColor.Accent, fontSize = 14.sp)
                }
            }
            Spacer(Modifier.height(8.dp))
            Text(
                text = document.body,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .verticalScroll(rememberScrollState()),
                color = JitColor.TextPrimary,
                fontSize = 13.sp,
                lineHeight = 20.sp,
            )
        }
    }
}
