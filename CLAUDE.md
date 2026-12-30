# 작업 메모 (Claude용)

- 프로그램 원본: `LeagueFullPlay/` (Python + tkinter + OpenCV, Windows 사용자용). LDPlayer + ADB로 컴프야V26 리그모드를 자동 진행.
  사용자 설명은 한국어, 비전공자 눈높이로.
- 구조: `LeagueFullPlay/app/` = 업데이트로 바뀌는 코드·템플릿. `LeagueFullPlay/` 바로 아래 config.json(사용자가 바꾼 설정만), logs, captures, 업데이트백업 은 사용자 것.
  기본 설정은 `app/config_default.json`. 템플릿 좌표는 화면을 768x1366으로 맞춘 기준 (`app/templates/meta.json`).
- 새 버전 배포: 코드 수정 → `python tools/release.py X.Y.Z "바뀐 내용" ...`
  (version.py 수정 + commit/push → 그 커밋 번호와 파일 목록(sha256)을 latest.json 에 적어 commit/push).
- 사용자 PC는 맨 위 `컴프야 매크로.bat`(LeagueFullPlay 폴더로 들어가 실행) → `app/launcher.py` → `app/updater.py`가 main 의 latest.json 을 읽고, 다른 파일만
  raw.githubusercontent.com/<repo>/<ref>/LeagueFullPlay/<경로> 에서 받아 적용. .bat 파일은 반영 안 됨.
  배포용 zip: release.py가 `dist/컴프야매크로.zip`(맨 위 bat + LeagueFullPlay 폴더)을 매 버전 새로 만듦.
  새 버전이 켜지다 죽으면 다음 실행 때 업데이트백업에서 되돌림.
- 저장소 루트 `config.json` 의 discord_webhook_b64 = [신고·건의]를 받는 디스코드 웹훅(base64). 바꾸면 즉시 반영 (app/report.py가 GitHub API→raw 순으로 읽음).
- 고급 설정 탭: 템플릿별 일치도 덮어쓰기는 사용자 config.json 의 thresholds. 포수 리드는 meta.json 의 search 영역(아래쪽 절반 전체)에서 찾음.
- 랭챌 매크로(v1.4.0~): bot.py RcBrain. 모드 rc_point/rc_star/rc_custom(요일표 rc_week). 템플릿 rc_* 와 meta.json `_rc`(버튼 좌표, 갱신 버튼 판정 영역, 로비 5줄 PLAY BALL 밝기 영역)는 랭챌분석기(918x1633)에서 옮겨 768x1366으로 맞춤. 로비 줄 판정: PLAY BALL 칸 밝은 픽셀 비율 ≥0.55 = 안 치름 (실측 0.85 / 치름 0.25). 랭챌은 빈 곳 탭 안 함.
- 토너먼트 이벤트(v1.5.0~): bot.py TnBrain, 모드 "tournament". 템플릿 tn_playball/tn_rewards/tn_win/tn_done, meta.json `_tn`(좌표, 빠른 진행 카드 테두리 판정 영역, 보상 화면 왼쪽 버튼 색으로 결승 여부 판정). 선택 화면은 리그의 select_title/select_start 재사용. 최대 횟수 = 바퀴 수. 빈 곳 탭 안 함.
- 시즌 루프(v1.6.0~): Brain._season_step (리그 모드에서 다른 분기보다 먼저). 템플릿 rd_*/ss_*/lg_tabs/al_skip/al_reward/rw_title/ls_title/ns_title/pw_title/hd_<등급>(참가 리그 선택 열 이름 9개), meta.json `_season`(좌표, 보상 버튼 노란 판정 영역, 리그 칸 줄 범위). 설정 season_auto, season_league{tier,level}. 리그 찾기는 adb swipe, 노란 테두리로 선택 확인, 3번 눌러도 안 되면 멈춤. 보상은 왼쪽 위 카드 고정(나중에 보상 선택 로직 예정). 포스트시즌 경기도 max_games에 셈.
- 숙제·홈런레이스·스페셜매치(v1.7.0~): bot.py HrBrain(mode "homerun") / SpBrain("special") / HwBrain("homework", cfg hw{league{on,n,style},rc{on},hr{on,n},sp{on,n}}). 템플릿 nav_*(홈 플레이 볼, 모드 선택 '리그 모드', 로비 뒤로가기) hr_* sp_*, meta.json `_hw`(좌표, 난이도 배지·랜덤픽 테두리·슬라이더·직접 플레이 판정 영역). hr_/sp_/nav_ 템플릿은 그 브레인의 want()가 허락할 때만 찾음(vision.analyze(norm, want)). 각 브레인 finished=True 면 정상 종료 → 숙제는 다음으로. 랭챌은 일요일이면 갱신 막혀도 남은 5경기 진행.
- GUI(v1.8.0~): 탭 매크로(모드 버튼 5개 → 그 모드 설정 패널만 표시, 최대 횟수는 cfg max_by[league/rc/tournament/homerun/special]) / 숙제 / 고급 설정. 버튼·진행·로그는 탭 아래 공통, [▶ 시작]은 숙제 탭이면 숙제. 진행 상황에 HwBrain.progress 한 줄 (Bot.on_status 4번째 값). 아이콘 app/icon.ico·icon.png. launcher.py: bat(콘솔)에서 켜지면 업데이트 후 pythonw로 `--gui` 다시 띄우고 종료, 출력은 logs/실행오류.txt. 첫 실행 때 바탕화면 바로가기(pythonw + launcher, cfg shortcut_done). 숙제는 홈 광고창(nav_ad '오늘은 그만보기') 닫음.
- 사용자 수(v1.8.1~): 처음 켤 때 익명 user_id(8자리) 만들고 저장소 config.json 의 discord_stats_webhook_b64 로 "🆕 새 사용자" 한 번 보냄 (report.new_user). 성공하면 사용자 config user_counted=true. 실패하면 다음 실행 때 다시.
- 홈에서 시작(v1.8.4~): make_brain 이 리그/랭챌/홈런/스페셜 단독 모드를 HwBrain(cfg, single=(key, 서브브레인))으로 감쌈 → run 단계로 바로 시작, 홈 화면 3초 보이면 그 모드로 들어감. 서브가 멈추면 그대로 멈춤. 토너먼트는 감싸지 않음.
- v1.8.5: nav_back 은 meta "white": true → 흰 글자만 비교(vision.white_mask, 팀 테마마다 뒤로가기 줄 색이 달라서). 진행 중 모드 선택 화면(nav_mode)이 보이면 그 모드 카드로 감.
- 개발자 답장·공지: 저장소 루트 messages.json {messages:[{id,to(8자리 답장ID|all),date,text}]}. 보내기 = `python tools/reply.py <ID|all> "말"` (commit+push). 매크로는 켤 때 12초 뒤·10분마다 읽어서 창으로 보여주고 cfg seen_msgs 에 기록. 처음 읽을 때 예전 all 공지는 건너뜀. 신고 글에 '답장 ID' 줄 포함.
- LD플레이어 자동 재시작(v1.9.0~): Bot.run 에서 화면 캡처 5번 연속 실패 → Bot._restart_ld: adb_client.restart_ld (adb.exe 옆 ldconsole.exe/dnconsole.exe quit→안 꺼지면 list2 pid taskkill→launch→boot_completed) → 컴프야 패키지(시작 때 current_package, 없으면 pm list 의 com2us) monkey 실행 → 홈부터 HwBrain 이 이어감. 시작할 때 find_ld_target 으로 멀티플레이어 몇 번째/이름 기억(포트 계산, 켜진 게 하나면 그것). 1시간 3번 넘으면 멈춤. 토너먼트 제외. cfg auto_restart_ld. 리그 메인 PLAY BALL 자리를 RESUME 이어도 누름(템플릿 없으면 고정 좌표).
- v1.9.1: 화면 찍기 간격 loop_interval_sec 1.0(풀플레이 포함), 기다리는 화면(SLOW_SCREENS: '진행 중','하이라이트 진행','로딩','(기다림)')은 slow_interval_sec 2.0. 빈 곳 탭은 기다리는 사이에도 neutral_tap_interval_sec(0.7)로 계속. 연결 때 adb `locksettings verify`로 안드로이드 화면 잠금 확인 → 걸려 있으면 끄라는 안내 창(LOCK_GUIDE). LD 재시작 뒤 뒤로가기 2번(LD 광고)+MENU, 잠금 있으면 안내하고 멈춤.
- 공지사항(v1.9.2~): messages.json 항목에 "repeat": N 이면 처음 켠 사람 포함 모두에게 켤 때마다 1번씩 N번까지 (cfg notice_counts). 보내기 = `python tools/reply.py --notice 3 "말"`.
- v1.9.3: 공지사항 창에 [다시 보지 않기] 체크 (App.show_notice) → 체크하면 notice_counts 를 repeat 로 채워 더 안 띄움.
- v1.9.4: 숙제 탭 '숙제가 끝나면 이어서 돌리기' 체크(cfg hw_after{league,hr}) → HwBrain.tasks 뒤에 "리그(이어서)"/"홈런레이스(이어서)" 추가, task_opts[idx]={n: max_by[league|homerun], style: cfg league_style}. sub_key 는 이제 task 순번(idx).
- v1.10.0 튕김 복구: Bot.run 에서 '알 수 없음'이 12초 넘으면 10초마다 adb.focus_line(dumpsys window mCurrentFocus) 확인 → 컴프야 패키지가 아니거나 Application Error/Not Responding 이면 (뒤로가기) + launch_app, last_known+150. 1시간 5번 넘으면 멈춤. cfg auto_relaunch_game. 토너먼트 제외. (adb_client 에 import re 빠져 있던 것 고침)
- v1.10.0 LD 여러 개: 맨 위 'LDPlayer' 콤보(App.refresh_ld_list: adb devices + ldconsole list2, Adb.serial_index 로 이름 매칭) → App.open_profile 로 창을 그 LD 전용으로 다시 만듦(PROFILE[0]). 설정 = config.json 위에 config_<이름>.json 덮어씀, GLOBAL_KEYS(user_id·공지 기록 등)는 config.json 에만. 로그 log_날짜_<이름>.txt, 캡처 captures/<이름>(bot.CAPTURE_DIR). 창끼리 logs/.locks/<기기>.lock(pid)로 같은 LD 못 잡게, 자동 연결은 남는 기기, 그 기기 serial 을 가진 config_*.json 있으면 자동으로 그 프로필로.
- v1.10.1: 진행 상황 칸은 값이 바뀔 때만 set (매초 같은 글자 set 이 쌓여 Tk 메모리가 조금씩 늘던 것). 측정: 봇 루프(화면 분석)는 400초 163MB 고정, 로그 칸도 고정.
- v1.10.2 정기 재시작: 고급 설정 'N시간마다 LD플레이어와 컴프야 다시 켜기'(cfg periodic_restart_hours, 0=끔, ! 툴팁 PERIODIC_TIP). Bot.run 이 시간이 되면 SAFE_RESTART_SCREENS(라운드 결과·리그 메인·각 로비)나 '홈'에서 _restart_ld(periodic=True) (ADB 끊김 횟수 제한에 안 셈). 토너먼트 제외. LD 메모리(VirtualBox Headless)가 장시간 쌓이는 문제 대책.
- v1.10.3: 신고·건의 창에 '사진 첨부(최대 3장)' (고장 신고·건의 둘 다). 고른 파일을 imread_any(한글 경로)로 읽어 긴 변 1600px jpg 로 줄여 report.send(photos=[...]) → photo1.jpg… 로 디스코드에 첨부.
- v1.10.4: adb.launch_app 이 monkey 없는 LD(“monkey: inaccessible or not found”)도 켜도록: monkey → cmd package resolve-activity --brief 로 시작 화면 찾아 am start -n → am start -a MAIN -c LAUNCHER -p. 켠 방법 이름을 돌려주고 monkey 가 아니면 로그에 남김. 다 실패하면 AdbError.
- v1.10.5 구매 팝업 닫기: Bot.run 이 매 화면 Bot._purchase_popup → 템플릿 pp_close(아래 X 버튼, white) + pp_notice('청약 철회' 안내 글) 둘 다 보이거나, 모르는 화면에서 X 가 3초 넘게 보이면 X 를 2.5초마다 누르고 그 장면 브레인 탭은 안 함. 1분 넘게 안 닫히면 last_known 갱신 안 해서 멈춤 판정으로. pp_ 는 EXTRA_PREFIX(analyze 에선 안 찾음). 템플릿은 '구단 99레벨 패키지' 팝업에서 땀 (모든 모드, 토너먼트 포함).

