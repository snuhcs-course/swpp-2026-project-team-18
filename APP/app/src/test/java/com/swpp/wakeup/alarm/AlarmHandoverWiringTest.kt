// AI-generated (Claude)
package com.swpp.wakeup.alarm

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * 울리는 동안 다른 알람으로 넘어갈 때 소리와 자동 멈춤 타이머를 새로 거는지 소스에서 고정한다(STAT-7).
 *
 * 넘길지는 [AlarmRingRules] · [AlarmHandover] 가 값으로 정한다(`AlarmRingRulesTest` · `AlarmHandoverTest`). 소리는 이제
 * 화면이 아니라 [AlarmRingSession] 이 켠다(알파 테스트 12-01, 잠금 화면 권한이 없으면 화면이 뜨지 않는다). 그런데
 * 자동 멈춤은 5분 상수라 기기 테스트가 기다릴 수 없고, 소리 확인은 소리가 없는 CI 에뮬레이터에서 건너뛴다. 그래서
 * 그 줄들이 있는지와 순서를 여기서 본다.
 *
 * ## 이 테스트가 지키는 것
 *
 * - 넘길 때만 소리를 다시 켜고 타이머를 다시 건다. 같은 알람이 다시 들어온 것(알림을 누름 · 서비스 시작)에 다시 켜면
 *   이미 멈춘 알람이 또 울린다. 그래서 소리 켜기(`ring(app)`)가 판단([AlarmRingRules.onIncoming]) 뒤에 있어야 한다.
 * - 앞 알람의 타이머를 지운 **뒤에** 새로 건다. 지우지 않으면 앞 알람이 울린 지 5분에 새 알람의 소리가 끊기고
 *   `silenced` 가 한 번 더 적힌다. 걸지 않으면 새 알람은 끝없이 울린다.
 * - 화면은 소리를 켜지 않는다. 화면과 서비스가 둘 다 켜면 소리가 겹친다.
 */
class AlarmHandoverWiringTest {

    private val session by lazy { readSource("alarm/AlarmRingSession.kt") }
    private val begin by lazy { functionBody(session, "fun begin(") }
    private val ring by lazy { functionBody(session, "private fun ring(") }

    @Test
    fun `다른 알람으로 넘길 때만 소리를 다시 켠다`() {
        // Given begin 의 본문
        val decide = begin.indexOf("AlarmRingRules.onIncoming(")
        val replace = begin.indexOf("is AlarmRingRules.Outcome.Replace")
        val sound = begin.indexOf("ring(app)")

        // Then 넘기기로 정한 갈래 안에서만 소리를 켠다
        assertTrue("넘길지 판단(AlarmRingRules.onIncoming)이 없다", decide >= 0)
        assertTrue("넘기는 갈래가 없다", replace > decide)
        assertTrue("판단보다 먼저 켜면 같은 알람이 다시 들어와도 울린다", sound > replace)
        assertTrue("소리를 켜는 곳에 AlarmRinger.start 가 없다", ring.contains("AlarmRinger.start(app)"))
    }

    @Test
    fun `넘길 때 앞 알람의 자동 멈춤을 지우고 새로 건다`() {
        // Given 소리를 켜는 함수의 본문
        val clear = ring.indexOf("handler.removeCallbacks(silenceRunnable)")
        val arm = ring.indexOf("handler.postDelayed(silenceRunnable")

        // Then 지운 다음 건다
        assertTrue("앞 알람의 타이머를 지우지 않는다", clear >= 0)
        assertTrue("새 알람의 타이머를 걸지 않는다", arm >= 0)
        assertTrue("건 다음에 지우면 새 타이머까지 지운다", clear < arm)
    }

    @Test
    fun `화면은 소리를 직접 켜지 않는다`() {
        // Given 알람 화면 소스
        val activity = readSource("alarm/AlarmActivity.kt")

        // Then 소리는 세션을 거친다
        assertTrue("화면이 AlarmRinger 를 직접 켜면 서비스와 소리가 겹친다", !activity.contains("AlarmRinger.start"))
    }

    @Test
    fun `답할 때 알람 서비스를 밖에서 멈추지 않는다`() {
        // Given 소리와 서비스를 끝내는 세션 소스
        // Then stopService 를 쓰지 않는다. 서비스가 포그라운드로 올라가기 전에 멈추면 시스템이 앱을 죽인다
        // (ForegroundServiceDidNotStartInTimeException, 12-02 에뮬레이터 확인에서 실제로 났다). 서비스가 스스로 내린다.
        assertTrue("세션이 stopService 로 알람 서비스를 멈춘다", !session.contains("stopService("))
        assertTrue("답할 때 서비스에 알리지 않는다", functionBody(session, "fun finish(").contains("host?.onFinished()"))
    }

    /** [signature] 로 시작하는 함수의 `{ … }` 본문. 괄호 짝을 센다 */
    private fun functionBody(source: String, signature: String): String {
        val at = source.indexOf(signature)
        assertTrue("$signature 를 찾지 못했다", at >= 0)
        val open = source.indexOf('{', at)
        var depth = 0
        for (i in open until source.length) {
            when (source[i]) {
                '{' -> depth++
                '}' -> if (--depth == 0) return source.substring(open + 1, i)
            }
        }
        error("$signature 의 본문이 닫히지 않는다")
    }

    private fun readSource(relative: String): String {
        val path = "src/main/java/com/swpp/wakeup/$relative"
        val candidates = listOf(File(path), File("app/$path"), File("../app/$path"), File("APP/app/$path"))
        return candidates.firstOrNull(File::exists)?.readText()?.replace("\r\n", "\n")
            ?: error("$relative 을 찾지 못했다: ${candidates.joinToString { it.absolutePath }}")
    }
}
