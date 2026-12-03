package com.swpp.wakeup.alarm

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.swpp.wakeup.R
import com.swpp.wakeup.domain.model.ArrivalVerdict

/**
 * 알림 채널과 알림 생성.
 *
 * 채널을 둘로 나눈다. 알람은 잠금화면을 뚫고 소리를 내야 하고, 이동 추적은
 * 조용히 상태바에만 있어야 한다. 한 채널로 묶으면 사용자가 알람 소리를
 * 끄려다 추적까지 끄거나 그 반대가 된다.
 */
object AlarmNotifications {

    const val CHANNEL_ALARM = "jit.alarm"

    // Partly AI-generated (Claude)
    /**
     * 울리는 알람의 포그라운드 서비스 알림 채널([AlarmRingService]). **소리가 없다** — 소리는 [AlarmRinger] 가 낸다.
     * 소리 있는 [CHANNEL_ALARM] 에 띄우면 채널 소리와 알람 소리가 겹친다. 헤드업과 잠금 화면 위 화면을 띄우려고
     * IMPORTANCE_HIGH 다. [CHANNEL_ALARM] 은 서비스를 못 띄운 기기의 마지막 수단으로 남긴다.
     */
    const val CHANNEL_RINGING = "jit.alarm.ringing"
    const val CHANNEL_TRIP = "jit.trip"

    /**
     * 도착 결과 채널.
     *
     * [CHANNEL_TRIP] 과 나눈다. 추적 알림은 30분 동안 조용히 상태바에 있어야
     * 해서 IMPORTANCE_LOW 인데, 도착 결과는 **그 아침의 답**이라 한 번은 눈에
     * 띄어야 한다. 같은 채널에 두면 둘 중 하나가 반드시 잘못된 중요도로 뜬다.
     */
    const val CHANNEL_ARRIVAL = "jit.arrival"

    /**
     * 이동 중 경로 바꾸기 제안 채널. 늦을 때만, 경로마다 한 번 뜨는 **헤드업** 알림이라
     * IMPORTANCE_HIGH 다. 추적 채널(LOW)에 두면 상태바에만 숨어 바꿀 때를 놓친다.
     */
    const val CHANNEL_REROUTE = "jit.reroute"

    /** "알람을 바꿀까요?" 제안 · 마감에 바꿨다는 알림(BE-H3d). 헤드업 */
    const val CHANNEL_PROPOSAL = "jit.proposal"
    private const val NOTIFICATION_PROPOSAL_BASE = 5_000
    private const val REQUEST_PROPOSAL_OPEN = 3_005

    // Partly AI-generated (Claude) — AT-20
    /**
     * 아침 준비가 밀렸다는 알림 채널. 사용자는 대개 화면 앞에 없다(씻는 중) — 소리 · 진동이 있는 헤드업이라
     * IMPORTANCE_HIGH 다. 블록마다 한 번까지만 뜬다([com.swpp.wakeup.domain.model.MorningLateRisk]).
     */
    const val CHANNEL_MORNING = "jit.morning"

    /** 준비가 밀렸다는 알림 id. 기록은 한 번에 하나라 한 장을 고쳐 쓴다 */
    const val NOTIFICATION_MORNING_LATE = 1006
    private const val REQUEST_MORNING_OPEN = 3_006

    /** 알람 알림 id. 한 번에 하나만 울리므로 고정값을 쓴다. */
    const val NOTIFICATION_ALARM = 1001

    /** 울릴 것이 없는 알람 서비스가 잠깐 올리는 알림 id([ringIdleNotification]) */
    const val NOTIFICATION_RING_IDLE = 1007

    /** 경로 바꾸기 제안 알림 id. 한 번에 하나만 둔다(새 제안이 앞 것을 갈아 끼운다) */
    const val NOTIFICATION_REROUTE = 1004

    /** 경로 바꾸기 제안 본문을 눌러 여는 화면의 요청 코드. 다른 알림의 열기와 겹치지 않게 둔다 */
    private const val REQUEST_REROUTE_OPEN = 3004

    /** 이동 추적 포그라운드 서비스 알림 id. */
    const val NOTIFICATION_TRIP = 1002

    /**
     * 도착 결과 알림 id.
     *
     * **[NOTIFICATION_TRIP] 과 달라야 한다.** 같은 id 를 쓰면 그것이 곧
     * 포그라운드 서비스 알림이고, 서비스가 멈추는 순간 시스템이 함께 치운다 —
     * 도착 결과가 사용자 눈앞에서 사라진다. 실제로 그렇게 동작하고 있었다.
     */
    const val NOTIFICATION_ARRIVAL = 1003

    fun ensureChannels(context: Context) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return

        val alarmSound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ALARM,
                "알람",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "계산된 기상 시각에 울려요"
                // 알람 서비스를 띄우지 못한 기기에서는 수신기가 이 채널로 알림을 띄우고,
                // 그때 이 채널 소리가 확실한 소리다. 평소 울림은 [CHANNEL_RINGING] 이 맡는다.
                setSound(
                    alarmSound,
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 500, 500)
                setBypassDnd(true)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_RINGING,
                "울리는 알람",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "알람이 울리는 동안 끄기와 다시 울림 버튼을 보여 줘요"
                // 소리와 진동은 앱이 직접 낸다(알람 음량). 채널까지 울리면 두 번 겹친다.
                setSound(null, null)
                enableVibration(false)
                setBypassDnd(true)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_TRIP,
                "이동 추적",
                NotificationManager.IMPORTANCE_LOW,
            ).apply {
                description = "출발·도착을 확인하는 동안 보여요"
                setShowBadge(false)
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ARRIVAL,
                "도착 결과",
                NotificationManager.IMPORTANCE_DEFAULT,
            ).apply {
                description = "도착했을 때 약속 시각과 비교해 알려 드려요"
                // 소리는 내지 않는다. 도착 시점은 대개 강의실 앞이고, 거기서
                // 울리면 사용자가 채널을 끈다 — 그러면 결과를 영영 못 본다.
                // 진동만으로도 상단에 뜨는 것은 보장된다.
                setSound(null, null)
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 200)
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_REROUTE,
                "경로 바꾸기 제안",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "이동 중 지금 경로로 늦을 것 같으면 더 일찍 닿는 경로를 알려 드려요"
                // 소리 없이 진동과 헤드업만. 이동 중 큰 소리는 방해가 된다.
                setSound(null, null)
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 250, 150, 250)
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_MORNING,
                "준비 지연",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "아침 준비가 계획보다 밀려 정시에 닿기 어려워지면 알려 드려요"
                enableVibration(true)
            }
        )

        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_PROPOSAL,
                "알람 바꾸기 제안",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "길이나 준비 시간이 바뀌어 알람을 옮기는 게 좋을 때 알려 드려요"
                setSound(null, null)
                enableVibration(true)
            }
        )
    }

    // Partly AI-generated (Claude)
    /**
     * "알람을 바꿀까요?" 헤드업 · 마감에 기기가 바꿨다는 알림(BE-H3d). 누르면 그 일정의 ④ 로 간다 — 거기서 답한다.
     * 일정마다 한 장(같은 id 로 덮는다).
     */
    fun postProposal(context: Context, eventId: Long, title: String, text: String) {
        ensureChannels(context)
        val open = PendingIntent.getActivity(
            context,
            REQUEST_PROPOSAL_OPEN + eventId.toInt(),
            com.swpp.wakeup.MainActivity.eventIntent(context, eventId),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_PROPOSAL)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        // 권한 확인을 여기에 펼쳐 쓴다(AlarmReceiver 와 같은 이유 — lint MissingPermission 이 도우미 함수를 넘어 보지 못한다).
        val canPost = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!canPost) return
        runCatching {
            androidx.core.app.NotificationManagerCompat.from(context)
                .notify(NOTIFICATION_PROPOSAL_BASE + eventId.toInt(), notification)
        }
    }

    // Partly AI-generated (Claude) — AT-20
    /**
     * "준비가 ○분 밀렸어요" 헤드업. 누르면 아침 기록 화면으로 간다. 한 장을 같은 id 로 고쳐 쓴다.
     * 알림 권한이 없으면 아무것도 하지 않는다 — 화면의 한 줄은 그대로 보인다.
     */
    fun postMorningLate(context: Context, eventId: Long, title: String, text: String) {
        ensureChannels(context)
        val open = PendingIntent.getActivity(
            context,
            REQUEST_MORNING_OPEN,
            com.swpp.wakeup.MainActivity.morningIntent(context, eventId),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_MORNING)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        // 권한 확인을 여기에 펼쳐 쓴다(postProposal 과 같은 이유).
        val canPost = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
        if (!canPost) return
        runCatching {
            androidx.core.app.NotificationManagerCompat.from(context)
                .notify(NOTIFICATION_MORNING_LATE, notification)
        }
    }

    // Partly AI-generated (Claude)
    /**
     * 경로 바꾸기 제안(헤드업). [바꾸기] 는 이번 이동만 바꾸고([com.swpp.wakeup.sensing.TripTrackingService]),
     * [무시] 는 닫기만 한다. 같은 경로는 다시 띄우지 않는다([com.swpp.wakeup.domain.model.RerouteAlert]).
     */
    fun rerouteNotification(
        context: Context,
        eventId: Long,
        title: String,
        text: String,
        switchIntent: PendingIntent?,
        dismissIntent: PendingIntent,
    ): Notification {
        // 본문을 누르면 그 일정의 알람 결정 화면(진행률·경로 바꾸기 카드)으로 간다.
        val open = PendingIntent.getActivity(
            context,
            REQUEST_REROUTE_OPEN,
            com.swpp.wakeup.MainActivity.eventIntent(context, eventId),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(context, CHANNEL_REROUTE)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_NAVIGATION)
            .setContentIntent(open)
            .setAutoCancel(true)
            .apply { if (switchIntent != null) addAction(0, "바꾸기", switchIntent) }
            .addAction(0, "무시", dismissIntent)
            .build()
    }

    // Partly AI-generated (Claude)
    /**
     * 울리는 알람의 알림. 포그라운드 서비스([AlarmRingService])의 알림이고, 서비스를 못 띄운 기기에서는 수신기가 직접
     * 띄운다(그때는 [CHANNEL_ALARM] — 채널 소리가 유일한 소리다).
     *
     * - `setFullScreenIntent` 로 잠금 화면 위에 알람 화면을 띄운다. 잠금 화면 권한이 꺼져 있으면 시스템은 이 알림을
     *   헤드업으로만 띄운다. 그래서 **버튼이 화면과 같은 일을 해야 한다**([AlarmActionReceiver] → [AlarmAnswers]).
     * - 소리는 [AlarmRinger] 가 낸다. 서비스 알림 채널([CHANNEL_RINGING])은 조용하다 — 채널도 울리면 두 소리가 겹친다.
     * - 밀어서 지우면 다시 띄운다(`deleteIntent`). 울리는 동안 끌 버튼이 사라지면 안 된다.
     */
    fun ringNotification(context: Context, ring: AlarmRing, channel: String = CHANNEL_RINGING): Notification {
        val fullScreen = PendingIntent.getActivity(
            context,
            ring.eventId.toInt(),
            AlarmActivity.intent(context, ring.eventId, late = ring.late),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val body = AlarmRingText.notificationBody(ring)
        // 기상 알람은 "끄기" · "5분 뒤 다시", 늦음 알람은 "출발할게요" · "끄기"(미루지 않는다)
        val (primary, secondary) = AlarmRingText.notificationActions(ring)
        val secondaryAction = if (ring.late) AlarmActionReceiver.ACTION_TURN_OFF else AlarmActionReceiver.ACTION_SNOOZE

        return NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(AlarmRingText.notificationTitle(ring))
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            // 알람은 버튼으로 답해야 사라진다.
            .setOngoing(true)
            .setAutoCancel(false)
            .setFullScreenIntent(fullScreen, true)
            .setContentIntent(fullScreen)
            .setDeleteIntent(AlarmActionReceiver.pendingIntent(context, AlarmActionReceiver.ACTION_SWIPED, ring))
            // Android 12+ 는 포그라운드 서비스 알림을 최대 10초 늦게 보일 수 있다. 알람은 바로 보여야 한다.
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .addAction(0, primary, AlarmActionReceiver.pendingIntent(context, AlarmActionReceiver.ACTION_DISMISS, ring))
            .addAction(0, secondary, AlarmActionReceiver.pendingIntent(context, secondaryAction, ring))
            .build()
    }

    /**
     * 울릴 것이 없는데 서비스가 시작됐을 때 잠깐 올리는 알림(이미 답한 알람의 시작이 늦게 닿음). 포그라운드로 한 번은
     * 올라가야 시스템이 앱을 멈추지 않는다. 곧바로 지운다. 울리는 알람의 알림([NOTIFICATION_ALARM])을 건드리지 않게
     * id 를 따로 쓴다.
     */
    fun ringIdleNotification(context: Context): Notification =
        NotificationCompat.Builder(context, CHANNEL_RINGING)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle("알람")
            .setSilent(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()

    /**
     * 이동 추적 알림. 포그라운드 서비스가 요구한다.
     *
     * 위치를 계속 읽는 동안 사용자가 그 사실을 모르면 안 된다. 무엇을 왜 하고
     * 있는지 한 줄로 적는다.
     */
    fun tripNotification(
        context: Context,
        title: String,
        text: String,
        stopIntent: PendingIntent? = null,
        /**
         * 지금 어느 단계인지. 주면 펼친 화면에 진행 표시를 함께 그린다.
         *
         * null 이면 아직 단계를 모르는 시점(서비스가 막 시작해 첫 fix 를 받기
         * 전)이다. 그때 단계를 단정하면 "준비 중" 이 잠깐 떴다가 "이동 중" 으로
         * 바뀌는데, 이미 집을 나선 사람에게는 틀린 표시다.
         */
        phase: TripPhaseLabel? = null,
        /** "도착했어요". GPS 가 도착을 못 잡았을 때 사용자가 끝낸다. null 이면 달지 않는다 */
        arriveIntent: PendingIntent? = null,
    ): Notification {
        val open = PendingIntent.getActivity(
            context,
            0,
            Intent(context, com.swpp.wakeup.MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val expanded = if (phase == null) text else "$text\n${phase.breadcrumb()}"

        return NotificationCompat.Builder(context, CHANNEL_TRIP)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(expanded))
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setOngoing(true)
            .setSilent(true)
            .setContentIntent(open)
            .apply {
                if (arriveIntent != null) addAction(0, "도착했어요", arriveIntent)
                if (stopIntent != null) addAction(0, "추적 중지", stopIntent)
            }
            .build()
    }

    /**
     * 도착 결과 알림.
     *
     * ## 왜 따로 만드는가
     *
     * 도착하면 추적 서비스는 할 일이 끝나 멈춘다. 그런데 결과를 포그라운드
     * 서비스 알림([NOTIFICATION_TRIP]) 에 써 넣고 멈추면 시스템이 그 알림을
     * 함께 치운다. 사용자가 보기 전에 사라진다. 그래서 **서비스 수명과 무관한
     * 별도 알림**으로 띄운다.
     *
     * ## 사라지는 조건
     *
     * `setAutoCancel(false)` 라서 눌러도 사라지지 않고, 시간이 지나 사라지는
     * 설정도 없다. 사라지는 유일한 정상 경로는 "확인" 이다.
     *
     * **다만 Android 14+ 에서는 사용자가 밀어서 지울 수 있다.**
     * `setOngoing(true)` 가 더 이상 스와이프를 막지 못하도록 OS 가 바뀌었다.
     * 이건 앱이 되돌릴 수 없으므로, 밀어서 지운 것도 확인으로 취급한다
     * ([com.swpp.wakeup.sensing.TripArrivalReceiver] 의 `deleteIntent`).
     * 억지로 되살리면 지울 수 없는 알림이 되어 사용자가 채널을 끈다.
     */
    fun arrivalNotification(
        context: Context,
        verdict: ArrivalVerdict,
        /** "09:30 해석개론 · 302동 105호" */
        eventLine: String,
        confirmIntent: PendingIntent,
        dismissIntent: PendingIntent? = null,
    ): Notification {
        val body = "$eventLine\n${verdict.detail()}"

        return NotificationCompat.Builder(context, CHANNEL_ARRIVAL)
            .setSmallIcon(R.drawable.ic_notification_alarm)
            .setContentTitle(verdict.headline)
            .setContentText(eventLine)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            // 눌러도 지워지지 않는다. "확인" 만이 정상 종료다.
            .setAutoCancel(false)
            .setOngoing(true)
            .addAction(0, "확인", confirmIntent)
            .apply {
                if (dismissIntent != null) setDeleteIntent(dismissIntent)
            }
            .build()
    }

    /**
     * 진행 알림에 그릴 단계.
     *
     * [com.swpp.wakeup.sensing.TripGeofence.Phase] 를 그대로 쓰지 않는다.
     * 그쪽은 판정기의 내부 상태이고 이쪽은 사용자에게 보여 줄 말이다. 섞으면
     * 판정 규칙을 고치려다 문구가 바뀌거나 그 반대가 된다.
     */
    enum class TripPhaseLabel(val label: String) {
        /** 아직 출발 전. */
        PREPARING("준비 중"),

        /** 출발했고 목적지로 가는 중. */
        IN_TRANSIT("이동 중"),

        /** 목적지 반경에 닿았다. */
        ARRIVED("도착"),
        ;

        /**
         * "● 준비 중 → ○ 이동 중 → ○ 도착"
         *
         * 제목만으로도 단계를 알 수 있지만, 세 단계가 있다는 것과 지금 몇 번째인지는
         * 나란히 놓고 봐야 분명해진다. 펼친 화면에만 넣어 접힌 줄은 그대로 둔다.
         */
        fun breadcrumb(): String = entries.joinToString(" → ") {
            if (it == this) "● ${it.label}" else "○ ${it.label}"
        }
    }
}
