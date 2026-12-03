// AI-generated (Claude)
package com.swpp.wakeup.ui.settings

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.BasicAlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.swpp.wakeup.ui.me.MeTabLogic
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitRadius

/**
 * 첫 실행 권한 단계의 잠금 화면 알람 안내(알파 테스트 12-01). 알림 · 정밀 위치는 시스템 대화상자로 묻고, 이 권한은
 * 앱이 줄 수 없어 기기 설정(`Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT`)을 연다. 꺼져 있어도 알람 소리는
 * 울린다는 것을 함께 말한다. 한 번만 띄운다([com.swpp.wakeup.data.local.FirstRunGuideStore.fullScreenAsked]).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun FullScreenAlarmDialog(
    onOpenSettings: () -> Unit,
    onLater: () -> Unit,
) {
    BasicAlertDialog(onDismissRequest = onLater) {
        Column(
            modifier = Modifier
                .testTag("full_screen_alarm_dialog")
                .clip(RoundedCornerShape(JitRadius.Card))
                .background(JitColor.Surface)
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = MeTabLogic.FullScreenAsk.TITLE,
                color = JitColor.TextPrimary,
                fontSize = 16.sp,
                fontWeight = FontWeight.Bold,
            )
            Text(
                text = MeTabLogic.FullScreenAsk.BODY,
                color = JitColor.TextSecondary,
                fontSize = 14.sp,
            )
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
            ) {
                TextButton(onClick = onLater, modifier = Modifier.testTag("full_screen_alarm_later")) {
                    Text(MeTabLogic.FullScreenAsk.LATER, color = JitColor.TextSecondary)
                }
                TextButton(onClick = onOpenSettings, modifier = Modifier.testTag("full_screen_alarm_open")) {
                    Text(MeTabLogic.FullScreenAsk.OPEN, color = JitColor.Accent, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}
