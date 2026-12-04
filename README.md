# JustInTime — Iteration 5 Demo

**An alarm you set by arrival confidence, not by clock time.**

You pick how sure you want to be of arriving on time — τ, e.g. 0.90 for a class, 0.99
for an exam — and the app works backwards from the event:

```
alarm = event start − safety buffer − τ-quantile of (prep + travel)
```

Iteration 5 is **alpha and beta testing**. The second user acceptance test (11-23) and the
in-class alpha test (11-30) were run on real phones, and this snapshot carries the fixes for both:
the alarm now rings from a foreground service even when the lock-screen permission is off, a second
"지금 나가도 늦어요" (you'll be late even if you leave now) alarm rings at the last moment to leave,
every transit route is listed, a repeating event's alarm time can change for this or all following
occurrences, and morning-routine items have weekdays. The server added a fare-aware route order,
car route options, an evaluation of the learning against a fixed buffer, and the telemetry commands
used to measure the beta.

| | |
| --- | --- |
| Iteration | 5 · from 2026-11-21 (Alpha and beta testing) |
| Snapshot | `main` at [`8744879`](https://github.com/snuhcs-course/swpp-2026-project-team-18/commit/8744879) (2026-12-03, 23:53): the app and server code of [`fc9021e`](https://github.com/snuhcs-course/swpp-2026-project-team-18/commit/fc9021e) plus two CI fixes. Only this README differs from `main` |
| Version | App **0.19.0** (`versionCode` 20) · server **0.23.0** (`APP_VERSION`). The shared server reports 0.23.0 ([`/api/health`](https://justintime-api.onrender.com/api/health), checked 2026-12-03) |
| Server | `https://justintime-api.onrender.com` |
| Demo video | [`demo-video/iteration5_demo.mp4`](demo-video/iteration5_demo.mp4) (2 min 10 s, recorded 2026-12-04 on an emulator against a local server; see [below](#demo-video)) |
| Testing | UAT cycle 2 (11-23), alpha (11-30) and the beta plan (12-07 – 12-11) are in the Wiki's [Testing Documentation, Iteration 5](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/team18%E2%80%90iter5%E2%80%90testing) |

Everything needed to run the demo is on this page. The full project README (architecture, API,
deployment, configuration) is on
[`main`](https://github.com/snuhcs-course/swpp-2026-project-team-18/blob/main/README.md); the
earlier demos are on
[`iteration-1-demo`](https://github.com/snuhcs-course/swpp-2026-project-team-18/tree/iteration-1-demo) …
[`iteration-4-demo`](https://github.com/snuhcs-course/swpp-2026-project-team-18/tree/iteration-4-demo).

**Contents:** [Demo video](#demo-video) · [Demo scenario](#demo-scenario) · [What the demo shows](#what-the-demo-shows) ·
[Major progress in Iteration 5](#major-progress-in-iteration-5) ·
[Alpha test: issue → change → result](#alpha-test-issue--change--result) ·
[Tech stack and environment](#tech-stack-and-environment) · [How to run](#how-to-run) ·
[Known limitations and todos](#known-limitations-and-todos) · [Verification](#verification)

---

## Demo video

[`demo-video/iteration5_demo.mp4`](demo-video/iteration5_demo.mp4) — 2 min 10 s, no sound, sped up
3.5–25× per section. Recorded on 2026-12-04 by driving an Android 17 (API 37) emulator with the app of
this snapshot (0.19.0).

**It runs against a local server, not the shared one**, because signing in needs a password and the
shared server is the one the ONE store build uses. The server code is the same 0.23.0, the routes are
real Kakao lookups, and the report's numbers and AI summary are computed by that server from five
seeded arrivals of the week. A test account's name and email are blurred where they appear.

Scenes, in order: sign-up with home and a 30-minute prep time · an event at 광화문역 with all 13
transit routes and "더 보기" · the alarm card and "왜 오전 8:06인가요?" · a weekly event's alarm time
changed for it and the later events · a routine item set to 평일 · the alarm ringing over the lock
screen with "5분 뒤 다시" and "끄기" · the weekly report (정시 4/5, the AI summary, 90% expected against
80% actual).

The "지금 나가도 늦어요" alarm is not in the video: it fires about 40 minutes after the wake-up alarm
and the app refuses an alarm that is already too late, so it cannot be staged in a short recording.
It was checked on a Galaxy S23 on 2026-12-04 instead.

---

## Demo scenario

Run on a phone (or an emulator set up as in [How to run](#how-to-run)) against the shared server.
The scenes follow the alpha testers' complaints in order of severity.

| Scene | What it should show | Needs |
| --- | --- | --- |
| 1 · First run | Sign-up, home and prep time, then the permission step that now also asks for the **lock-screen alarm** (full-screen) permission; with it off, Home shows "잠금 화면에 알람이 뜨지 않아요 [켜기]" | A new account |
| 2 · Add an event | [+] → destination, arrival time, route. The route list shows **every transit route**: the main ones first, the rest under "더 보기 (N개)"; a cheaper route a little slower is recommended with "○분 더 걸리지만 ○원 싸요" | Shared server 0.23.0 |
| 3 · The alarm screen | "왜 오전 ○:○○인가요?" with prep, travel and margin as fixed-size boxes; **four tiles** (일정 수정 · 준비 항목 · 안 가요 · 일정 삭제) instead of three stacked buttons; [시각 바꾸기] with quick picks at least 5 minutes apart | — |
| 4 · Repeating event | Change the alarm time of a weekly event: the app asks **"이 일정만 / 이후 일정 모두"** (this one / all following) | Server ≥ 0.23.0 |
| 5 · Routine weekdays | 내 정보 › 아침 루틴: set an item to 평일 (weekdays) only; a weekend event leaves it out | Server ≥ 0.23.0 |
| 6 · Ringing | Set the alarm 2–3 minutes ahead and lock the phone. It rings from a **foreground service**; the notification has "끄기" and "5분 뒤 다시"; the ringing screen shows the time it actually rang | Phone locked |
| 7 · Late alarm | Without dismissing into a trip, wait for the **"지금 나가도 늦어요"** alarm at the last departure time (start − expected travel) | An event whose last departure is ≥ 1 min after the wake-up alarm |
| 8 · Weekly report | The report tab on the demo account: on time 4 of 5, the AI summary (prompt version 6) and the cause of a late day | `demo@demo.com` / `demo1234` |

---

## What the demo shows

Iteration 1 built one flow end to end; Iteration 2 made it trustworthy; Iteration 3 let the user
correct the plan; Iteration 4 made it usable by people who did not build it. **Iteration 5 makes it
hold up on other people's phones**: the alarm can't be silenced by a missing permission, it warns
when leaving now is already too late, and the routes, repeats and routines match how the testers
actually live.

### Features implemented (whole app, as of this snapshot)

**New in Iteration 5** is in bold.

| # | Feature | What to look for |
| --- | --- | --- |
| 1 | Navigate | Four bottom tabs — 홈 · 이동 · 리포트 · 내 정보 — each with its own back stack. **The trip tab now only links to the alarm screen, where trip progress, arrival and the map live** |
| 2 | Sign up and sign in | Email (server-checked password, login lock after 5 wrong tries), Kakao, Google; **the terms name the privacy officer** |
| 3 | First run | Home, prep time, optional calendar link, intro and coachmark. **The permission step asks for notifications, location and the lock-screen alarm; a Home banner and 내 정보 › 알림·권한 explain a missing one** |
| 4 | Home | Next-alarm card, today and tomorrow. **"이 알람 확인" (confirm this alarm) inside the card for a computed alarm not yet confirmed; a morning-routine entry; the on-time probability recomputed when the routine runs late** |
| 5 | Add and edit an event | The "알람 추가" sheet (where, arrive by, route). **Confirm, save and edit actions pinned outside the scroll area; every transit route, extra ones under "더 보기"; a fare-aware recommendation; recommended and shortest-distance car routes** |
| 6 | Change the alarm | Quick picks and a wheel; a time of one's own and [추천 시각으로 되돌리기]. **Quick picks at least 5 minutes apart and named; restoring the recommendation returns to the true default (UAT step 26); the hour wheel flips AM/PM across 11↔12; for a repeating event "이 일정만 / 이후 일정 모두"** |
| 7 | See the alarm and why | **Prep, travel and margin as boxes with their source; four tiles for edit · prep items · not going · delete; content no wider than 600 dp** |
| 8 | Wake up reliably | Full screen over the lock screen, 5-min snooze, re-registered after reboot. **Sound and vibration from a foreground service, so the alarm rings and can be stopped from its notification even without the full-screen permission; the ringing screen shows the time it rang; opening the app while it rings shows the ringing screen** |
| 9 | Late alarm | **The plan carries `last_depart_at` = start − expected travel (no buffer). If there is no departure, arrival or "안 가요" by then, the phone rings "지금 나가도 늦어요"; it is logged as `late_fired` and kept out of learning** |
| 10 | Morning routine | Items with min and max minutes. **Weekdays per item (매일 · 평일 · 주말 or single days); an item is included by default only on its days** |
| 11 | Trip and arrival | GPS departure and arrival, [도착했어요] fallback. **An event is complete only on an arrival, never because its start passed; an arrival before the start counts in the report (UAT step 39); a manual arrival far from the destination is marked and kept out of learning; no GPS coordinates are sent with trip observations** |
| 12 | Learn | Nightly training at 23:17 KST. **Trips left open are closed as "arrival unconfirmed" before training; QA accounts are excluded from learning and counts** |
| 13 | Report | Weekly on-time count, verdict, late days with their cause. **A "woke up late" cause from the alarm log; the AI summary on prompt version 6 after the team's human rating of 12-02** |
| 14 | Help and wording | Help, contact, problem report. **Every server error, including the framework's defaults, in 해요체 with a test that scans them; all text at least 12 sp; 48 dp touch targets** |

---

## Major progress in Iteration 5

Compared with [`iteration-4-demo`](https://github.com/snuhcs-course/swpp-2026-project-team-18/tree/iteration-4-demo)
(`main` `9496202`, 2026-11-19): 84 commits without merges up to `fc9021e`, plus two CI fixes up to `8744879`. Sooyeon Kim is the PM,
Jinho Kim did the app and Junha Park the server (roles rotate each iteration). The working notes are
in [`docs/iter5/`](docs/iter5/).

**After UAT cycle 2 (11-23): app 0.18.0 and server changes (11-28 – 11-29)**

- The Home, alarm and trip screens reworked from the testers' comments: pinned confirm/save, a
  routine entry on Home, trip progress inside the alarm screen, boxes instead of a timeline
  (`front-iter5`, designed in Figma first)
- Restore-the-recommendation and early-arrival defects fixed (UAT steps 26 and 39)
- Server: quick picks spread at least 5 minutes apart (P14), fare-aware transit order (P16), car
  route options (BE-8), the "woke up late" cause (P29), polite error texts (P28, N56), refresh
  tokens revoked on "log out everywhere" (N52), open trips closed before training
- Privacy: no coordinates in trip observations, old observation coordinates deleted
  (`observations.0008`), no live route calls during a trip
- Refactoring with design patterns: the alarm computation as a chain of steps, prep estimators as
  strategies, one factory for replan alternatives (server); a manual `AppContainer`, repository
  interfaces and per-screen ViewModels (app)

**After the alpha test (11-30): server 0.23.0 (12-01) and app 0.19.0 (12-02)** — see the
[next section](#alpha-test-issue--change--result).

**AI and telemetry**

- AT-21: an offline evaluation of the learning against a fixed buffer (`eval_learning_baseline`).
  Prep and travel errors meet their targets (N13, N14); spare time fell 31%, but the test
  declared in advance did not pass
- The weekly-summary evaluation set (`eval_weekly_summary`), two human ratings, and prompt version 6
- `telemetry_daily` (S-4) and `beta_summary` (S-6): daily counts and the beta objectives per tester
  and week, read-only, without personal data
- Crashlytics in the release build

**PM work**

- UAT cycle 2 (45-step flow, two testers) and its analysis; the alpha session with four testers;
  the beta testing plan; the Nov 30 meeting log
- Requirements 5.1, Design 5.0.2 and Testing 5.6 on the Wiki; the merge of `front-iter5` into
  `main` (12-03)

---

## Alpha test: issue → change → result

Four testers on 11-30, app 0.18.0 against server 0.22.0. Full table with commits in section 8.1 of
the Wiki's [Testing Documentation, Iteration 5](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/team18%E2%80%90iter5%E2%80%90testing).
Severity 1 (severe) … 4 (minor).

| Issue (severity) | Change | Result in this snapshot |
| --- | --- | --- |
| The alarm didn't show on the lock screen until the full-screen setting was turned on (2) | Sound from a foreground service; the permission asked at setup with a Home banner | ✅ built; on an emulator a real alarm rang with the permission blocked and the screen off. On a phone with a PIN lock (12-04) "끄기" and "5분 뒤 다시" worked without the PIN ✅ |
| The tester's usual route was not among the candidates (2) | No cap on transit routes; extra ones under "더 보기", never the default | ✅ built |
| Changing a repeating event's alarm time changed only that day (2) | "이 일정만 / 이후 일정 모두" (`scope`) | ✅ built |
| Three large buttons at the bottom cover the alarm screen (2) | Four tiles, no pinned bottom buttons | ✅ built |
| The app is about waking up, not about leaving (2) | The "지금 나가도 늦어요" alarm at `last_depart_at` | ✅ built; on an emulator (12-04) it rang with the screen off and logged only `late_fired`, and on a Galaxy S23 (12-04) the alarm rang ✅ |
| Routine items that aren't daily must be unchecked every time (3) | Weekdays per routine item | ✅ built |
| The big time on the ringing screen isn't the alarm time (3) | Shows the time it rang | ✅ built |
| The calendar-link check mark looks broken (4) | A drawn check | ✅ built |
| The "왜 오전 ○:○○인가요?" boxes move with longer text (4) | Fixed box size, content ≤ 600 dp | ✅ built |
| Kakao login failed (setup) | The APK was built with a signing key not registered in the Kakao console; a build by a teammate whose key is registered signs in | ✅ resolved (12-03) |
| A "매일" (every day) repeat option (4) | Not added for events: selecting all seven weekday chips already repeats every day, and other alarm apps have no such shortcut either. Routine items got 매일 · 평일 · 주말 | Won't do (team, 12-03) |
| Travel time doesn't reflect morning traffic | Already covered: the route lookup's minutes are multiplied by a learned time-of-day factor per hour and day type (`planning/estimators.py`). It starts at 1.0 and moves with recorded trips | ✅ resolved (12-03); the beta measures the gap |
| Alarms without a route, by clock time | Out of scope | Won't do |

---

## Tech stack and environment

Unchanged from Iteration 4 except Firebase Crashlytics in the app.

| Part | Stack |
| --- | --- |
| App | Kotlin, Jetpack Compose (Material 3), Retrofit + OkHttp, Room, WorkManager, Google Play services Location, Kakao SDK and Credential Manager for sign-in, Android Keystore for tokens, **Firebase Crashlytics (release build only)** · minSdk 34, targetSdk 37 · AGP 9.3, Gradle 9.5 |
| Server | Python 3.12, Django 5.2, Django REST Framework, SimpleJWT, gunicorn · Docker on Render (free plan, Singapore), deployed from `main` |
| Database | Neon Postgres |
| Scheduled jobs | GitHub Actions (`train-models.yml`: closes open trips, trains buffer, prep and travel models, recomputes the next 7 days; daily at 23:17 KST) |
| External APIs | Kakao (routes, place search, static maps, sign-in), Google sign-in, Seoul real-time subway and bus arrivals, an OpenAI-compatible LLM for the weekly summary, SMTP (Brevo) — all called by the server only |

Development and test environment this iteration: Android Studio with its bundled JBR and SDK
Platform 37; Windows 11 and an Android emulator for local runs; CI on GitHub Actions (Ubuntu, app
device tests on an API 34 emulator). The design is in the Wiki's
[Design Documentation](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/team18%E2%80%90iter1%E2%80%90design)
(5.0.2) and the requirements in the
[Requirements Specification](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/team18%E2%80%90iter1%E2%80%90reqspec) (5.1).

---

## How to run

No backend setup is needed: every build talks to the shared server (0.23.0).

### Quick start

1. `git clone -b iteration-5-demo https://github.com/snuhcs-course/swpp-2026-project-team-18.git`
2. In Android Studio, open the **`APP`** folder and wait for Gradle Sync.
3. Start an emulator (Google Play image) or connect a phone, on Android 14 (API 34) or newer.
4. Press **Run ▶**, then **sign up with an email** (or sign in with `demo@demo.com` / `demo1234`
   to see past weeks in the report). Allow the permissions the first-run step asks for.

The first request after 15 idle minutes wakes the server and takes 30–60 seconds. Kakao and Google
sign-in work only with an APK signed by a key registered in their consoles, so use email sign-up on
your own build.

### 1. Requirements

- **Android Studio**, a recent version; its bundled JDK (JBR) is what Gradle uses
- **Android SDK Platform 37** (offered during the first sync, or **Tools → SDK Manager**)
- An **emulator or phone with Android 14 (API 34) or newer**; emulators need a **Google Play** or
  **Google APIs** image (ARM64 on Apple Silicon)
- Internet access

### 2. Build and install

**Android Studio:** **File → Open** the **`APP` folder** (not the repository root), wait for Gradle
Sync, pick a device and press **Run ▶**. The Build output should show
`[JustInTime] API=https://justintime-api.onrender.com/`; if it shows another address, delete the
`devServerHost=` line from `APP/local.properties`.

**Terminal** — with an emulator running or a phone connected, from the repository root:

```bash
# macOS
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
export ANDROID_HOME="$HOME/Library/Android/sdk"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
cd APP
./gradlew installDebug
adb shell am start -n com.swpp.wakeup/.ui.auth.LoginActivity
```

```powershell
# Windows PowerShell
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:Path = "$env:ANDROID_HOME\platform-tools;$env:Path"
cd APP
.\gradlew.bat installDebug
adb shell am start -n com.swpp.wakeup/.ui.auth.LoginActivity
```

With more than one device, add `-s <device-id>` to `adb`. The APK is written to
`APP/app/build/outputs/apk/debug/app-debug.apk`. If a JustInTime signed on another computer (or the
ONE store build) is installed, uninstall it first; events and settings come back after sign-in.
Testers without developer tools install the signed release build as described in
[`docs/iter5/release-install.md`](docs/iter5/release-install.md).

### 3. Set up the emulator once

```bash
adb shell cmd alarm set-timezone Asia/Seoul                   # otherwise every time is 9 hours off
adb shell settings put secure show_ime_with_hard_keyboard 1   # on-screen keyboard for Korean input
```

Then add a Korean keyboard in the emulator (Gboard → Languages → Add keyboard → 한국어).

### 4. Permissions

The first-run permission step asks for **notifications**, **precise location** ("while using the
app" is enough) and the **lock-screen (full-screen) alarm**. Android doesn't let an app grant the
last one itself; the app opens the setting. The alarm rings without it, but doesn't open over the
lock screen. From a terminal:

```bash
adb shell pm grant com.swpp.wakeup android.permission.POST_NOTIFICATIONS
adb shell pm grant com.swpp.wakeup android.permission.ACCESS_FINE_LOCATION
adb shell pm grant com.swpp.wakeup android.permission.ACCESS_COARSE_LOCATION
adb shell pm grant com.swpp.wakeup android.permission.READ_CALENDAR
adb shell appops set com.swpp.wakeup USE_FULL_SCREEN_INTENT allow
```

To see scene 1's banner, deny the last one: `adb shell appops set com.swpp.wakeup USE_FULL_SCREEN_INTENT deny`.

### 5. On a phone instead of an emulator

USB debugging (Settings → About phone → tap *Build number* 7 times → *USB debugging*) or wireless
debugging (`adb pair`, then `adb connect`; campus Wi-Fi often blocks it). More, including battery
settings: [docs/device-setup.md](docs/device-setup.md).

### 6. Trying the Iteration 5 features

- **Every transit route**: add an event to a place a few km away and choose the route; scroll to
  "더 보기 (N개)".
- **This or all following**: create a weekly event, open one occurrence's alarm screen, [시각 바꾸기],
  save a time — the sheet asks "이 일정만 / 이후 일정 모두".
- **Routine weekdays**: 내 정보 › 아침 루틴, open an item and choose 평일; check a Saturday event's prep
  items.
- **Ringing from the service**: set the wake-up time 2–3 minutes ahead with the wheel ("직접 정하기"),
  lock the screen, wait. Pull down the notification to use "끄기" or "5분 뒤 다시".
- **Late alarm**: add an event that starts about *expected travel + 8 minutes* from now, then move its
  alarm with the wheel to 2–3 minutes ahead. The last departure (start − expected travel) is then
  about 8 minutes away. Snooze the wake-up alarm without starting a trip; at the last departure time
  "지금 나가도 늦어요" rings. If the gap is under a minute, the wake-up alarm itself
  says "지금 나가도 늦을 수 있어요".
- **Moving the emulator**: ⋯ → Location, a single point at home, then a route to the destination,
  or `adb emu geo fix <longitude> <latitude>`.

### 7. Troubleshooting

| Problem | Check, in this order |
| --- | --- |
| Can't sign in | Server address in the build output → [`/api/health`](https://justintime-api.onrender.com/api/health) → the message on screen; after idle, the first request takes up to a minute |
| Kakao or Google sign-in fails | The APK's signing key is not registered; use email sign-up |
| "이후 일정 모두" or routine weekdays don't appear | The server reports a version below 0.23.0 (`/api/health`), or `devServerHost` points at an older local server |
| Times are 9 hours off | Emulator time zone (step 3) |
| Alarm doesn't ring | Registered in the future (`adb shell dumpsys alarm`, look for `com.swpp.wakeup`) → time zone → notification permission → alarm volume. It rings without the full-screen permission but only as a notification |
| Late alarm doesn't ring | A departure or arrival was recorded, "안 가요" was tapped, or `last_depart_at` is less than 1 minute after the wake-up alarm |
| Gradle Sync or build fails | SDK Platform 37 installed → Gradle JDK set to Android Studio's JBR |

```bash
adb logcat -s AlarmScheduler AlarmReceiver AlarmRingService LateAlarms TripTrackingService
```

Logs contain locations; don't share them.

---

## Known limitations and todos

**Open before the beta (12-07)**

- Back during setup and the first-run guide still moves forward or closes the guide instead of
  returning to the previous step (UAT cycle 2); the predictive-back preview is not built
- ONE store still has 0.17.1 (versionCode 19); 0.19.0 (20) has to be uploaded and installed on every
  beta phone
- Kakao and Google sign-in work only on an APK signed with a key registered in their consoles (the
  team release key is); on a build signed with another key, use email sign-up

**Not checked yet on a phone** — starting the trip record after "끄기" with location set to "while
using the app", and the UAT fixes for steps 26 and 39.

**Limits of the alpha fixes** — the late alarm rings separately only when the last departure is at
least 1 minute after the wake-up alarm, otherwise the wake-up alarm adds "지금 나가도 늦을 수 있어요";
it only sees departures recorded on this phone, so with
location off it can ring after the user has left; routine weekdays don't yet change the GPS-learned
prep time, which pools all mornings; travel times follow morning traffic only after the learned
time-of-day factor has recorded trips, so a new user's first mornings use the route lookup's minutes.
A "매일" shortcut for event repeats (A-11) and clock-time alarms without a route (A-13) are not planned.

**Next** — the beta (12-07 – 12-11) on the ONE store build with server telemetry, then
`telemetry_daily` and `beta_summary` on 12-12 – 12-13 before the request log is purged.

---

## Verification

```bash
cd backend && python -m pytest --cov                # backend unit + API integration tests
cd backend && python scripts/run_local_suite.py     # HTTP suites against a throwaway local server
cd APP     && ./gradlew testDebugUnitTest jacocoDebugUnitTestReport lintDebug assembleDebug
cd APP     && ./gradlew connectedDebugAndroidTest   # device tests on a running emulator
```

| Suite | Result |
| --- | --- |
| Backend pytest on `fc9021e` (2026-12-03) | 3,086 passed in 100 s; line coverage 96.1% (computation 95.6%, API 96.4%) |
| App JVM tests, lint (app 0.19.0, 2026-12-02) | 1,945 passed, lint 0 errors |
| App device tests without a server (2026-12-02, local emulator) | 134 run, 0 failed (1 skipped), including `AlarmRingDeviceTest` (a real `AlarmManager` alarm with the full-screen permission blocked and the screen off) |
| CI [run on `8744879`](https://github.com/snuhcs-course/swpp-2026-project-team-18/actions/runs/47131942740) (2026-12-03) | All four jobs ✅: backend pytest · app unit tests and build · app–server contract check · device tests on the CI emulator |
| Late-alarm and lock-screen checks (2026-12-04, local emulator) | `AlarmRingDeviceTest` 3 / 3 and the 55 JVM tests for the late alarm passed |

Coverage by layer, the UAT, alpha and beta results are in the Wiki's
[Testing Documentation, Iteration 5](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/team18%E2%80%90iter5%E2%80%90testing).

---

SNU SWPP 2026 Fall · Team 18 · Momentum
