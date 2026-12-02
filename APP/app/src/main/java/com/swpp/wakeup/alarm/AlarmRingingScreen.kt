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
 */
@Composable
internal fun AlarmRingingScreen(
    ring: AlarmRing,
    canTrack: Boolean,
    onDismiss: () -> Unit,
    onSnooze: () -> Unit,
) {
    // 뒤로 가기로 알람을 지울 수 없게 한다.
    BackHandler(enabled = true) { /* 의도적으로 아무것도 하지 않는다 */ }

    val schedule = ring.schedule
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
            }

            Column(verticalArrangement = Arrangement.spacedBy(JitSpace.Section)) {
                JitCard {
                    Text(
                        text = schedule.eventLine,
                        color = JitColor.TextPrimary,
                        fontSize = 17.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    schedule.placeName?.let {
                        Text(text = it, color = JitColor.TextSecondary, fontSize = 13.sp)
                    }
                    schedule.arrivalLine?.let {
                        JitDotLabel(
                            text = it,
                            dotColor = JitColor.Green,
                            textColor = JitColor.TextPrimary,
                            fontSize = 13,
                        )
                    }
                }

                if (canTrack) {
                    JitCard {
                        JitDotLabel(
                            text = "해제하면 이동을 따라가요",
                            dotColor = JitColor.Blue,
                            fontSize = 12,
                        )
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

            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = onDismiss,
                    modifier = Modifier.fillMaxWidth().testTag("alarm_dismiss"),
                    shape = RoundedCornerShape(JitRadius.Button),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = JitColor.Accent,
                        contentColor = JitColor.Bg,
                    ),
                    contentPadding = PaddingValues(vertical = 18.dp),
                ) {
                    Text(
                        text = AlarmRingText.dismissButton(canTrack),
                        fontSize = 16.sp,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center,
                    )
                }

                Button(
                    onClick = onSnooze,
                    modifier = Modifier.fillMaxWidth().testTag("alarm_snooze"),
                    shape = RoundedCornerShape(JitRadius.Button),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = JitColor.Surface2,
                        contentColor = JitColor.TextSecondary,
                    ),
                    contentPadding = PaddingValues(vertical = 15.dp),
                ) {
                    Text(
                        text = AlarmRingText.snooze,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }

                Text(
                    text = "미루면 정시 도착 확률이 그만큼 떨어져요",
                    color = JitColor.TextSecondary,
                    fontSize = 12.sp,
                    modifier = Modifier.fillMaxWidth(),
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}
