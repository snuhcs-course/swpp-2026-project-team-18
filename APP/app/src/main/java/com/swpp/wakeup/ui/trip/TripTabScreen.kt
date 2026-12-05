// Partly AI-generated (Claude)
package com.swpp.wakeup.ui.trip

import com.swpp.wakeup.domain.model.ProbabilityRule
import com.swpp.wakeup.ui.common.JitRetryButton
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.swpp.wakeup.ui.common.rememberTextWidth
import androidx.compose.ui.unit.sp
import com.swpp.wakeup.domain.model.AlarmPlanView
import com.swpp.wakeup.domain.model.RouteSegment
import com.swpp.wakeup.domain.model.RouteSegments
import com.swpp.wakeup.domain.model.UpcomingEvent
import com.swpp.wakeup.ui.common.JitChip
import com.swpp.wakeup.ui.common.JitDotLabel
import com.swpp.wakeup.ui.common.LineIcons
import com.swpp.wakeup.ui.events.SegmentPalette
import com.swpp.wakeup.ui.home.HomeLabels
import com.swpp.wakeup.ui.home.HomeViewModel
import com.swpp.wakeup.ui.home.riskColor
import com.swpp.wakeup.ui.theme.JitColor
import com.swpp.wakeup.ui.theme.JitRadius
import com.swpp.wakeup.ui.theme.JitSpace
import com.swpp.wakeup.ui.theme.JitTheme
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

// Partly AI-generated (Claude)
/** "가는 길" 카드(Figma `card 가는 길`). 시각 · 점과 선 · 할 일, 아래에 [지도로 보기] [경로 바꾸기]. */
@Composable
internal fun TripItineraryCard(
    plan: AlarmPlanView,
    segments: RouteSegments?,
    onNeedSegments: (Long, String?) -> Unit,
    onMap: () -> Unit,
    onChangeRoute: () -> Unit,
    showMapAction: Boolean = true,
) {
    LaunchedEffect(plan.eventId, plan.routeKey) { onNeedSegments(plan.eventId, plan.routeKey) }

    val zone = ZoneId.systemDefault()
    val departAt = plan.departByMillis?.let { LocalDateTime.ofInstant(Instant.ofEpochMilli(it), zone) }
    val arriveAt = plan.arriveAtMillis?.let { LocalDateTime.ofInstant(Instant.ofEpochMilli(it), zone) }
    val destination = plan.eventPlace.substringBefore(" · ").ifBlank { "도착지" }
    // 집에서 나서는 일정만 준비 시간이 있다(AlarmPlanView.prepApplies). 아니면 일정에 고른 출발지다.
    val origin = if (plan.prepApplies) "집에서 출발" else "출발지에서 출발"
    val endSub = TripTabLogic.endSub(plan.sensitivityTag, plan.startAtMillis, plan.arriveAtMillis)
    val steps = segments?.items
        ?.let { TripTabLogic.steps(it, departAt, origin, destination, endSub) }
        ?.takeIf { it.isNotEmpty() }
        ?: TripTabLogic.simpleSteps(plan.routeKey, plan.travelMinutes, departAt, arriveAt, origin, destination, endSub)
    val totalMinutes = if (plan.departByMillis != null && plan.arriveAtMillis != null) {
        ((plan.arriveAtMillis - plan.departByMillis) / 60_000L).toInt()
    } else {
        plan.travelMinutes
    }

    Column(
        modifier = Modifier
            .testTag("trip_route")
            .fillMaxWidth()
            .clip(RoundedCornerShape(JitRadius.Card))
            .background(JitColor.Surface)
            .padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(text = "가는 길", color = JitColor.TextPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            TripTabLogic.summary(totalMinutes, segments?.items)?.let {
                Text(text = it, color = JitColor.TextSecondary, fontSize = 12.sp, fontWeight = FontWeight.Medium)
            }
        }

        Column {
            steps.forEachIndexed { index, step ->
                StepRow(step = step, last = index == steps.lastIndex)
            }
        }

        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (showMapAction) SecondaryButton(
                text = "지도로 보기",
                icon = LineIcons.mapPin,
                onClick = onMap,
                modifier = Modifier.weight(1f).testTag("trip_open_map"),
            )
            SecondaryButton(
                text = "경로 바꾸기",
                icon = LineIcons.route,
                onClick = onChangeRoute,
                modifier = Modifier.weight(1f).testTag("trip_change_route"),
            )
        }
    }
}

/** 걷는 구간·모르는 구간의 선 색(Figma `line`) */
private val WalkLine = Color(0xFF48526A)

// Partly AI-generated (Claude)
/** "가는 길" 한 줄. 왼쪽 시각, 가운데 점(아래로 선), 오른쪽 할 일과 아랫글. */
@Composable
private fun StepRow(step: TripTabLogic.Step, last: Boolean) {
    val lineColor = step.line?.let { Color(SegmentPalette.fill(it)) }
    val (nodeColor, icon, iconTint) = when (step.kind) {
        TripTabLogic.StepKind.START -> Triple(JitColor.Surface2, LineIcons.door, JitColor.TextPrimary)
        TripTabLogic.StepKind.BOARD -> Triple(
            lineColor ?: JitColor.Surface2,
            if (step.line?.kind == RouteSegment.Kind.BUS) LineIcons.bus else LineIcons.train,
            step.line?.let { Color(SegmentPalette.onFill(it)) } ?: JitColor.TextPrimary,
        )
        TripTabLogic.StepKind.ALIGHT -> Triple(JitColor.Surface2, LineIcons.walk, JitColor.TextPrimary)
        TripTabLogic.StepKind.END -> Triple(JitColor.Accent, LineIcons.flag, JitColor.Bg)
    }
    val below = when (step.below) {
        null -> null
        RouteSegment.Kind.BUS, RouteSegment.Kind.SUBWAY -> lineColor ?: WalkLine
        else -> WalkLine
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(IntrinsicSize.Min)
            .heightIn(min = if (last) 34.dp else 48.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(
            text = step.time?.format(CLOCK) ?: "",
            // "12:00" 을 지금 글자 크기로 잰 폭 이상. 고정 34dp 는 두 자리 시에서 끝이 잘릴 수 있었다(11-19).
            modifier = Modifier
                .widthIn(min = maxOf(34.dp, rememberTextWidth("12:00", 13.sp, FontWeight.Bold)))
                .padding(top = 4.dp),
            color = JitColor.TextPrimary,
            fontSize = 13.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
            softWrap = false,
        )
        Column(
            modifier = Modifier.width(24.dp).fillMaxHeight(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Box(
                modifier = Modifier.size(24.dp).clip(CircleShape).background(nodeColor),
                contentAlignment = Alignment.Center,
            ) {
                Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(14.dp))
            }
            if (!last && below != null) {
                Box(Modifier.width(2.dp).weight(1f).background(below))
            }
        }
        Column(
            modifier = Modifier
                .weight(1f)
                .padding(top = 3.dp, bottom = if (last) 0.dp else 14.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                step.line?.let {
                    LineChip(it)
                    Spacer(Modifier.width(6.dp))
                }
                Text(
                    text = step.title,
                    color = JitColor.TextPrimary,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (step.sub.isNotEmpty()) {
                Text(text = step.sub, color = JitColor.TextSecondary, fontSize = 12.sp, fontWeight = FontWeight.Medium)
            }
        }
    }
}

/** 노선 칩("2호선", "5513"). 노선색 알약(Figma `line 2호선`) */
@Composable
private fun LineChip(segment: RouteSegment) {
    Text(
        text = segment.label,
        color = Color(SegmentPalette.onFill(segment)),
        fontSize = 12.sp,
        fontWeight = FontWeight.Bold,
        maxLines = 1,
        softWrap = false,
        modifier = Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(Color(SegmentPalette.fill(segment)))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    )
}

@Composable
private fun SecondaryButton(text: String, icon: ImageVector, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier
            .height(36.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(JitColor.Surface2)
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 14.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = JitColor.TextPrimary, modifier = Modifier.size(16.dp))
        Text(text = text, color = JitColor.TextPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

private val CLOCK: DateTimeFormatter = DateTimeFormatter.ofPattern("h:mm")

