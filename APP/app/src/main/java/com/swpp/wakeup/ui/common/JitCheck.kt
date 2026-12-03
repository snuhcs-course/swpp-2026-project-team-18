package com.swpp.wakeup.ui.common

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 체크 표시. 글자 "✓" 대신 그린다(알파 테스트 12-01: 캘린더 체크 상자에서 표시가 가운데에 오지 않았다).
 *
 * 글꼴의 ✓ 는 좌우 여백과 기준선이 글꼴마다 달라 상자 가운데에 놓아도 오른쪽 아래로 치우친다.
 * 여기서는 [size] 상자의 가운데를 기준으로 선을 직접 긋는다. 꺾이는 점들의 가로 · 세로 범위가
 * 상자 가운데에 오도록 잡았다(가로 20~80%, 세로 28~72%). 선 굵기는 크기에 비례한다.
 *
 * 장식이다. 체크 여부는 부모의 semantics(선택됨 · 체크됨)로 알린다.
 */
// Partly AI-generated (Claude)
@Composable
fun JitCheck(color: Color, size: Dp = 12.dp, modifier: Modifier = Modifier) {
    Canvas(modifier.size(size)) {
        val w = this.size.width
        val h = this.size.height
        val path = Path().apply {
            moveTo(w * 0.20f, h * 0.52f)
            lineTo(w * 0.42f, h * 0.72f)
            lineTo(w * 0.80f, h * 0.28f)
        }
        drawPath(
            path = path,
            color = color,
            style = Stroke(width = w * 0.16f, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}
