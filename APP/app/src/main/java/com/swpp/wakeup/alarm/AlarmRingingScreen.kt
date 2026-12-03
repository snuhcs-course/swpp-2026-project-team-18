package com.swpp.wakeup.alarm

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.swpp.wakeup.ui.common.JitCard
import com.swpp.wakeup.ui.common.JitDotLabel
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitRadius
import com.swpp.wakeup.ui.theme.JitSpace

/**
 * 울리는 알람 화면([AlarmActivity])의 내용. 액티비티와 떼어 두어 기기 테스트가 화면만 그려 본다
 * (`AlarmRingingScreenTest`). 글은 [AlarmRingText] 에 있다.
 *
 * - 기상 알람: 울린 시각을 크게, 일정 카드, [일어났어요]·[5분 뒤 다시]. 늦을 수 있으면 카드 위에 그 줄을 단다.
 * - 늦음 알람: "지금 나가도 늦어요" 를 크게, 일정(시작 시각과 제목), [출발할게요]·[안 가요].
 */
@Composable
internal fun AlarmRingingScreen(
    ring: AlarmRing,
    canTrack: Boolean,
    onDismiss: () -> Unit,
    onSnooze: () -> Unit,
    skip: LateSkipState = LateSkipState(),
    onSkip: () -> Unit = {},
    onTurnOff: () -> Unit = {},
) {
    // 뒤로 가기로 알람을 지울 수 없게 한다.
    BackHandler(enabled = true) { /* 의도적으로 아무것도 하지 않는다 */ }

    Box(
        Modifier
            .semantics { testTagsAsResourceId = true }
            .fillMaxSize()
            // **배경을 직접 칠한다.** 다른 화면은 MainActivity 의
            // Scaffold(containerColor = JitColor.Bg) 안에 있어서 배경이
            // 깔리지만 이 액티비티에는 Scaffold 가 없다. 빼먹으면 창 배경이
            // 액티비티 테마(밝은 색)로 나오고 흰 바탕에 흰 글자가 된다 —
            // 에뮬레이터에서 실제로 그렇게 떴다.
            .background(JitColor.Bg)
            .safeDrawingPadding()
            .padding(
                horizontal = JitSpace.ScreenHorizontal,
                vertical = JitSpace.ScreenBottom,
            )
    ) {
        Column(
            Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            if (ring.late) LateHeader(ring) else WakeHeader(ring)

            Column(verticalArrangement = Arrangement.spacedBy(JitSpace.Section)) {
                EventCard(ring)
                if (canTrack) TrackingNote(late = ring.late)
            }

            if (ring.late) {
                LateButtons(canTrack, skip, onDepart = onDismiss, onSkip = onSkip, onTurnOff = onTurnOff)
            } else {
                WakeButtons(canTrack, onDismiss = onDismiss, onSnooze = onSnooze)
            }
        }
    }
}

@Composable
private fun WakeHeader(ring: AlarmRing) {
    Column {
        Spacer(Modifier.height(24.dp))
        Text(
            text = AlarmRingText.HEADLINE,
            color = JitColor.TextSecondary,
            fontSize = 14.sp,
        )
        Spacer(Modifier.height(10.dp))
        // "오전 7:32" — 앱 전체 표기와 같게 오전/오후를 앞에(11-18, 예전에는 "7:32 AM" · 오후는 "17:50 PM")
        val (word, digits) = AlarmRingText.clock(ring)
        Row(verticalAlignment = Alignment.Bottom) {
            if (word.isNotEmpty()) {
                Text(
                    text = word,
                    color = JitColor.TextSecondary,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(bottom = 12.dp).testTag("alarm_meridiem"),
                )
                Spacer(Modifier.width(8.dp))
            }
            Text(
                text = digits,
                color = JitColor.TextPrimary,
                fontSize = 68.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.testTag("alarm_clock"),
            )
        }
        if (ring.lateLine) {
            Spacer(Modifier.height(12.dp))
            JitDotLabel(
                text = AlarmRingText.LATE_LINE,
                dotColor = JitColor.Amber,
                textColor = JitColor.Amber,
                fontSize = 15,
                modifier = Modifier.testTag("alarm_late_line"),
            )
        }
    }
}

@Composable
private fun LateHeader(ring: AlarmRing) {
    Column {
        Spacer(Modifier.height(24.dp))
        Text(
            text = AlarmRingText.lateCaption(ring),
            color = JitColor.TextSecondary,
            fontSize = 14.sp,
            modifier = Modifier.testTag("alarm_late_caption"),
        )
        Spacer(Modifier.height(10.dp))
        Text(
            text = AlarmRingText.LATE_HEADLINE,
            color = JitColor.Amber,
            fontSize = 44.sp,
            lineHeight = 52.sp,
            fontWeight = FontWeight.Bold,
            // 360dp 에서 두 줄이 될 때 "지금 나가도 / 늦어요" 처럼 어절 사이에서 끊는다(12-02 Figma 검토)
            style = androidx.compose.material3.LocalTextStyle.current.copy(
                lineBreak = androidx.compose.ui.text.style.LineBreak.Heading,
                localeList = androidx.compose.ui.text.intl.LocaleList("ko-KR"),
            ),
            modifier = Modifier.testTag("alarm_late_headline"),
        )
    }
}

@Composable
private fun EventCard(ring: AlarmRing) {
    val schedule = ring.schedule
    JitCard {
        Text(
            text = schedule.eventLine,
            color = JitColor.TextPrimary,
            fontSize = 17.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.testTag("alarm_event_line"),
        )
        schedule.placeName?.let {
            Text(text = it, color = JitColor.TextSecondary, fontSize = 13.sp)
        }
        // 늦음 알람에서 "도착 예정" 은 이미 맞지 않는다. 기상 알람에만 보인다.
        schedule.arrivalLine?.takeUnless { ring.late }?.let {
            JitDotLabel(
                text = it,
                dotColor = JitColor.Green,
                textColor = JitColor.TextPrimary,
                fontSize = 13,
            )
        }
    }
}

@Composable
private fun TrackingNote(late: Boolean) {
    JitCard {
        JitDotLabel(
            text = if (late) "출발하면 이동을 따라가요" else "해제하면 이동을 따라가요",
            dotColor = JitColor.Blue,
            fontSize = 12,
        )
        if (!late) {
            Text(
                // 기록은 학습 배치가 돌아야 보정에 반영된다(R-3). "다음 알람이
                // 더 정확해진다" 고 약속하지 않는다.
                text = "집에서 나가는 시각과 목적지에 닿는 시각을 " +
                    "위치로 알아서 기록해요. 이 기록이 쌓이면 이동 " +
                    "시간을 더 정확하게 맞춰요",
                color = JitColor.TextSecondary,
                fontSize = 12.sp,
            )
        }
    }
}

@Composable
private fun WakeButtons(canTrack: Boolean, onDismiss: () -> Unit, onSnooze: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        PrimaryButton(AlarmRingText.dismissButton(canTrack), onDismiss, Modifier.testTag("alarm_dismiss"))
        SecondaryButton(AlarmRingText.snooze, onSnooze, Modifier.testTag("alarm_snooze"))
        Footnote("미루면 정시 도착 확률이 그만큼 떨어져요")
    }
}

@Composable
private fun LateButtons(
    canTrack: Boolean,
    skip: LateSkipState,
    onDepart: () -> Unit,
    onSkip: () -> Unit,
    onTurnOff: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        PrimaryButton(AlarmRingText.DEPART, onDepart, Modifier.testTag("alarm_dismiss"), enabled = !skip.busy)
        when {
            // 저장하지 못했다. 소리는 이미 멈췄으니 그냥 끌 수 있게 한다. 홈에서 다시 "안 가요" 를 누를 수 있다.
            skip.error != null -> SecondaryButton(AlarmRingText.TURN_OFF, onTurnOff, Modifier.testTag("alarm_turn_off"))
            else -> SecondaryButton(
                if (skip.busy) "표시하는 중…" else AlarmRingText.SKIP,
                onSkip,
                Modifier.testTag("alarm_skip"),
                enabled = !skip.busy,
            )
        }
        val error = skip.error
        if (error != null) {
            Footnote(error, color = JitColor.Amber, tag = "alarm_skip_error")
        } else {
            Footnote(if (canTrack) "안 가면 이 일정의 알람과 기록을 멈춰요" else "안 가면 이 일정의 알람을 멈춰요")
        }
    }
}

@Composable
private fun PrimaryButton(text: String, onClick: () -> Unit, modifier: Modifier, enabled: Boolean = true) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(JitRadius.Button),
        colors = ButtonDefaults.buttonColors(
            containerColor = JitColor.Accent,
            contentColor = JitColor.Bg,
        ),
        contentPadding = PaddingValues(vertical = 18.dp),
    ) {
        Text(
            text = text,
            fontSize = 16.sp,
            fontWeight = FontWeight.Bold,
            textAlign = TextAlign.Center,
        )
    }
}

@Composable
private fun SecondaryButton(text: String, onClick: () -> Unit, modifier: Modifier, enabled: Boolean = true) {
    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(JitRadius.Button),
        colors = ButtonDefaults.buttonColors(
            containerColor = JitColor.Surface2,
            contentColor = JitColor.TextSecondary,
        ),
        contentPadding = PaddingValues(vertical = 15.dp),
    ) {
        Text(
            text = text,
            fontSize = 14.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

@Composable
private fun Footnote(text: String, color: Color = JitColor.TextSecondary, tag: String? = null) {
    Text(
        text = text,
        color = color,
        fontSize = 12.sp,
        modifier = Modifier.fillMaxWidth().let { if (tag != null) it.testTag(tag) else it },
        textAlign = TextAlign.Center,
    )
}
