package com.swpp.wakeup.ui.home

import com.swpp.wakeup.ui.nav.AppRoute

// Partly AI-generated (Claude)
/**
 * 가입 직후 온보딩 화면의 순서.
 *
 * 보이는 순서는 **집 주소(⑭) → 준비 시간(⑮) → 캘린더 연동(⑱) → 첫 실행 안내(H2-4) → 홈** 이다. 화면
 * 스택은 마지막에 넣은 것이 먼저 보이므로 [pushOrder] 는 그 역순을 준다.
 *
 * ## 캘린더 연동은 따로 묻지 않는다
 *
 * 집 주소·준비 시간은 알람 계산에 필요한 값이라 답할 때까지 매번 다시 묻는다.
 * 캘린더는 없어도 앱을 쓸 수 있다. 그래서 **다른 온보딩 화면이 뜰 때 그 끝에 한 번만**
 * 붙인다 — 이미 가입을 마친 사용자가 앱을 열 때마다 캘린더를 묻지 않는다. 연동은
 * ⑯ 설정에서 언제든 켜고 끈다.
 *
 * 첫 실행 안내 세 장(iter4 H2-4)도 같은 규칙이다. ⑱ 뒤에 붙고, 이 기기·계정에서 한 번만 띄운다.
 */
internal object OnboardingQueue {

    /**
     * 스택에 밀어 넣을 순서.
     *
     * @param askHome 집 주소가 없고 이번 실행에서 아직 묻지 않았다
     * @param askPrep 준비 시간이 없고 이번 실행에서 아직 묻지 않았다
     * @param askCalendar 이 기기·계정에서 ⑱ 을 아직 보여 주지 않았다
     * @param askIntro 이 기기·계정에서 첫 실행 안내를 아직 마치지 않았다
     */
    fun pushOrder(askHome: Boolean, askPrep: Boolean, askCalendar: Boolean, askIntro: Boolean): List<AppRoute> =
        buildList {
            val signingUp = askHome || askPrep
            if (askIntro && signingUp) add(AppRoute.Intro)
            if (askCalendar && signingUp) add(AppRoute.CalendarLink)
            if (askPrep) add(AppRoute.PrepOnboarding)
            if (askHome) add(AppRoute.HomeSetup)
        }

    // Partly AI-generated (Claude) — UAT 2차 "온보딩 뒤로가기"
    /**
     * [current] 바로 앞에 보여 준 온보딩 화면. 없으면 null.
     *
     * 뒤로 가기가 **답한 화면을 되짚게** 하려고 쓴다. 온보딩 화면은 한 번에 모두 스택에 들어가 있고
     * 답할 때마다 한 장씩 닫히므로, 스택을 한 칸 빼면 뒤로가 오히려 다음 단계로 나아갔다(마지막
     * 단계에서는 홈으로 떨어졌다). 앞 단계는 이미 닫혀 스택에 없으니, 되돌아갈 화면을 이 순서에서 찾는다.
     *
     * @param steps 이번 온보딩에서 보여 주는 화면들, **보이는 순서**([pushOrder] 의 역순)
     * @param current 지금 맨 위 화면
     */
    fun previousStep(steps: List<AppRoute>, current: AppRoute): AppRoute? {
        val index = steps.indexOf(current)
        return if (index > 0) steps[index - 1] else null
    }
}
