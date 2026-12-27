"""컴프야 매크로 - 컴투스 프로야구 V26 리그·랭챌·토너먼트·홈런레이스·스페셜매치·숙제 자동 진행 프로그램"""
import json
import re
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import cv2

APP_DIR = os.path.dirname(os.path.abspath(__file__))   # 프로그램 코드 (업데이트로 바뀜)
ROOT_DIR = os.path.dirname(APP_DIR)                     # 내 설정·로그·저장 화면 (업데이트로 안 바뀜)
os.chdir(ROOT_DIR)
sys.path.insert(0, APP_DIR)

import report  # noqa: E402
import updater  # noqa: E402
from adb_client import Adb, AdbError  # noqa: E402
from bot import CAPTURE_DIR, SEASON_TIERS, TIER_NAMES, WEEK, Bot, make_brain, rc_kind_for, save_capture  # noqa: E402
from version import REPO, VERSION  # noqa: E402
from vision import Vision, imread_any  # noqa: E402

DEFAULT_CONFIG = os.path.join(APP_DIR, "config_default.json")

TN_WARNING = ("최고 난이도 토너먼트에서, 패배가 없다는 가정으로 동작해요.\n"
              "경기에서 지면 진행 화면이 달라져서 매크로가 멈추거나 엉뚱한 곳을 누를 수 있어요.")


def add_tooltip(widget, text):
    """마우스를 올리면 작은 설명창을 띄움"""
    tip = {"w": None}

    def show(_e):
        if tip["w"]:
            return
        w = tk.Toplevel(widget)
        w.wm_overrideredirect(True)
        w.wm_geometry(f"+{widget.winfo_rootx() + 20}+{widget.winfo_rooty() + 20}")
        tk.Label(w, text=text, justify="left", bg="#fff8dc", relief="solid", borderwidth=1,
                 padx=6, pady=4).pack()
        tip["w"] = w

    def hide(_e):
        if tip["w"]:
            tip["w"].destroy()
            tip["w"] = None

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)


# 고급 설정에 보여줄 이름 (화면 흐름 순서)
TEMPLATE_NAMES = {
    "main_title": "리그 메인 (NEXT MATCH)",
    "main_playball": "리그 메인 PLAY BALL 버튼",
    "select_title": "플레이 방식 선택 (SELECT TYPE)",
    "select_start": "START 버튼",
    "catcher_lead": "포수 리드 버튼 (투구 화면)",
    "pitch_off": "투구 OFF 표시",
    "pitch_on": "투구 ON 표시",
    "outs": "경기 중 OUTS 글자",
    "gauge_zero": "미션 게이지 (0칸 체크)",
    "pause_btn": "풀플레이 일시정지 버튼",
    "coach_title": "코치의 조언 제목",
    "coach_replace": "코치의 조언 교체 버튼",
    "hl_view": "하이라이트 화면 (ON THE MOUND)",
    "hl_pause": "하이라이트 일시정지 버튼",
    "hl_title": "하이라이트 직접 플레이 제목",
    "hl_skip": "건너 뛰기 버튼",
    "menu_sim": "메뉴 '시뮬레이션 전환'",
    "menu_continue": "메뉴 '계속 하기'",
    "alert_sim": "알림창 문구",
    "alert_ok": "알림창 확인 버튼",
    "result_title": "경기 결과 제목",
    "result_next": "경기 결과 다음 버튼",
    "mvp_title": "반복과제 보상 제목",
    "mvp_next": "반복과제 보상 다음 버튼",
    "round_again": "한 번 더 하기 버튼",
    "tn_playball": "토너먼트 메인 PLAY BALL",
    "tn_rewards": "토너먼트 보상 화면 (REWARDS)",
    "tn_win": "토너먼트 우승 화면",
    "tn_done": "토너먼트 '다음 화면으로' 버튼",
    "rd_header": "라운드 결과 (AWAY/HOME 줄)",
    "rd_ok": "라운드 결과 파란 확인 버튼",
    "ss_pennant": "페넌트레이스 종료",
    "ss_purple_ok": "보라색 확인 버튼",
    "lg_tabs": "리그 메인 탭 줄 (포스트시즌 메인)",
    "ss_skip": "결과 화면 스킵 버튼",
    "al_skip": "알림: 리그 결과 화면 스킵",
    "al_reward": "알림: 보상 선택",
    "rw_title": "리그 랭크 보상 선택",
    "ss_end": "리그 종료",
    "ls_title": "참가 리그 선택",
    "ns_title": "NEW SEASON",
    "pw_title": "팀 전력 순위",
    "hd_beginner": "리그 이름: 비기너",
    "hd_amateur": "리그 이름: 아마추어",
    "hd_expert": "리그 이름: 익스퍼트",
    "hd_master": "리그 이름: 마스터",
    "hd_major": "리그 이름: 메이저",
    "hd_allstar": "리그 이름: 올스타",
    "hd_challenger": "리그 이름: 챌린저",
    "hd_worldclass": "리그 이름: 월드 클래스",
    "hd_champions": "리그 이름: 챔피언스",
    "nav_home": "홈 화면 '플레이 볼'",
    "nav_mode": "모드 선택 화면 '리그 모드'",
    "nav_back": "로비 아래 '뒤로가기'",
    "nav_ad": "홈 광고창 '오늘은 그만보기'",
    "hr_play": "홈런레이스 PLAY HOMERUN RACE",
    "hr_plus": "홈런레이스 출전선수 빈 칸(+)",
    "hr_reg": "홈런레이스 선수 등록",
    "hr_reg_sel": "선수 등록: 선수 고른 뒤 '파워'",
    "hr_score": "홈런레이스 진행 중 '최고 스코어'",
    "hr_detail": "홈런레이스 '세부 기록'",
    "hr_result": "홈런레이스 결과",
    "hr_retry": "홈런레이스 '재도전'",
    "hr_ok": "홈런레이스 '확인'",
    "sp_tabs": "스페셜매치 '요일 경기' 탭",
    "sp_start": "스페셜매치 START",
    "sp_random": "스페셜매치 '랜덤픽 플레이'",
    "sp_rewards": "스페셜매치 REWARDS",
    "rc_lobby": "랭챌 로비",
    "rc_cont_popup": "랭챌 연속 경기 창",
    "rc_refresh_popup": "랭챌 즉시 갱신 창",
    "rc_series_result": "랭챌 연속 경기 결과",
}
USER_CONFIG = os.path.join(ROOT_DIR, "config.json")
NOTICES_SHOWN = set()
PROFILE = [None]          # LD플레이어를 여럿 쓸 때 이 창이 맡은 LD플레이어 이름 (None = 기본)
# 창마다 따로 두지 않고 config.json 하나에만 두는 값 (사용자 번호, 공지 읽음 표시 등)
GLOBAL_KEYS = {"user_id", "user_counted", "seen_msgs", "notice_counts", "msgs_init", "shortcut_done",
               "auto_update", "adb_path"}


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(name)).strip("_") or "LD"


def profile_path(profile):
    return os.path.join(ROOT_DIR, f"config_{safe_name(profile)}.json") if profile else USER_CONFIG


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"{os.path.basename(path)}을 읽지 못해서 건너뜁니다: {e}")
        return {}


def _defaults():
    with open(DEFAULT_CONFIG, encoding="utf-8") as f:
        return json.load(f)


def load_config():
    """기본 설정 위에 내 설정(config.json)을 덮어씀. 새 버전에서 생긴 설정은 기본값으로 채워짐"""
    cfg = _defaults()
    mine = _read_json(USER_CONFIG)
    cfg.update(mine)
    if PROFILE[0]:
        # LD플레이어별 설정: 처음엔 기본 설정을 이어받고, 그 LD플레이어에서 바꾼 것만 덮어씀
        prof = {k: v for k, v in _read_json(profile_path(PROFILE[0])).items() if k not in GLOBAL_KEYS}
        cfg.update(prof)
        mine = dict(mine, **prof)
    if cfg.get("mode") in ("rc_point", "rc_star"):     # v1.4.1까지의 포갱/스갱 선택 → 요일별 갱신으로
        cfg["mode"] = "rc_custom"
    if "max_by" not in mine and mine.get("max_games"):  # v1.7까지 하나였던 최대 횟수 → 그 모드 칸으로
        cfg["max_by"] = dict(cfg["max_by"], **{macro_key(cfg.get("mode")): int(mine["max_games"])})
    return cfg


def save_config(cfg):
    """기본값과 다른 설정만 config.json에 저장 (그래야 새 버전의 기본값 개선이 그대로 적용됨)"""
    base = _defaults()
    mine = {k: v for k, v in cfg.items() if base.get(k) != v and not str(k).startswith("_")}
    if not PROFILE[0]:
        with open(USER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(mine, f, ensure_ascii=False, indent=2)
        return
    # LD플레이어별 창: 공통 값만 config.json 에 고쳐 쓰고, 나머지는 config_<이름>.json 에
    common = _read_json(USER_CONFIG)
    for k in GLOBAL_KEYS:
        if k in mine:
            common[k] = mine[k]
        else:
            common.pop(k, None)
    with open(USER_CONFIG, "w", encoding="utf-8") as f:
        json.dump(common, f, ensure_ascii=False, indent=2)
    with open(profile_path(PROFILE[0]), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in mine.items() if k not in GLOBAL_KEYS}, f, ensure_ascii=False, indent=2)


# ---------- 여러 매크로 창이 같은 LD플레이어를 잡지 않게 (logs/.locks/<기기>.lock 에 프로그램 번호) ----------
LOCK_DIR = os.path.join(ROOT_DIR, "logs", ".locks")


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            from ctypes import windll
            h = windll.kernel32.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes_ulong()
            windll.kernel32.GetExitCodeProcess(h, ctypes_byref(code))
            windll.kernel32.CloseHandle(h)
            return code.value == 259                                  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def ctypes_ulong():
    import ctypes
    return ctypes.c_ulong()


def ctypes_byref(x):
    import ctypes
    return ctypes.byref(x)


def devices_in_use():
    """다른 매크로 창이 지금 쓰고 있는 기기들"""
    used = set()
    try:
        names = os.listdir(LOCK_DIR)
    except OSError:
        return used
    for n in names:
        if not n.endswith(".lock"):
            continue
        try:
            with open(os.path.join(LOCK_DIR, n), encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            continue
        if d.get("pid") != os.getpid() and _pid_alive(d.get("pid")):
            used.add(d.get("serial"))
    return used


def lock_device(serial):
    os.makedirs(LOCK_DIR, exist_ok=True)
    with open(os.path.join(LOCK_DIR, safe_name(serial) + ".lock"), "w", encoding="utf-8") as f:
        json.dump({"serial": serial, "pid": os.getpid()}, f)


def unlock_device(serial):
    if not serial:
        return
    path = os.path.join(LOCK_DIR, safe_name(serial) + ".lock")
    try:
        with open(path, encoding="utf-8") as f:
            if json.load(f).get("pid") == os.getpid():
                os.remove(path)
    except Exception:
        pass


PERIODIC_TIP = ("장시간(몇 시간 이상) 켜 두는 분께만 권장합니다.\n"
                "게임을 오래 켜 두면 LD플레이어(VirtualBox Headless Frontend)의 메모리가 계속 늘어납니다.\n"
                "정해 둔 시간이 지나면 경기가 끝난 화면이나 로비처럼 끊어도 되는 때에 "
                "LD플레이어와 컴프야를 다시 켜서 메모리를 비우고, 홈부터 하던 것을 이어서 진행합니다.\n"
                "다시 켜는 데 2~3분 걸립니다. 토너먼트에는 적용되지 않습니다.")

MACRO_MODES = [("league", "리그"), ("rc", "랭챌"), ("tournament", "토너먼트"),
               ("homerun", "홈런레이스"), ("special", "스페셜매치")]
MACRO_HINT = {
    "league": "홈 화면, 리그 메인, 경기 중 어디서든 [▶ 시작]을 누르세요.",
    "rc": "홈 화면이나 랭킹챌린지 로비에서 [▶ 시작]을 누르세요. 선발 배치는 건드리지 않아요.",
    "tournament": "토너먼트 메인(PLAY BALL 화면)에서 [▶ 시작]을 누르세요.",
    "homerun": "홈 화면이나 홈런레이스 로비에서 [▶ 시작]을 누르세요.",
    "special": "홈 화면이나 스페셜매치 요일 경기 목록에서 [▶ 시작]을 누르세요. (맨 위 경기, LV.1, 랜덤픽)",
}
MAX_LABEL = {"league": "최대 경기 수", "rc": "최대 연속 경기 수", "tournament": "바퀴 수",
             "homerun": "경기 수", "special": "경기 수"}


def macro_key(mode):
    """설정의 mode 값 → 매크로 탭 버튼 이름"""
    if mode in ("full", "highlight"):
        return "league"
    if str(mode).startswith("rc_"):
        return "rc"
    return mode if mode in ("tournament", "homerun", "special") else "league"


def set_window_icon(root):
    try:
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("compya.macro")   # 작업표시줄도 이 아이콘으로
    except Exception:
        pass
    try:
        root.iconbitmap(default=os.path.join(APP_DIR, "icon.ico"))
    except Exception:
        try:
            root._icon = tk.PhotoImage(file=os.path.join(APP_DIR, "icon.png"))
            root.iconphoto(True, root._icon)
        except Exception:
            pass


class App:
    def __init__(self, root, profile=None, vision=None):
        self.root = root
        self.dead = False
        PROFILE[0] = profile
        root.title(f"컴프야 매크로 v{VERSION}" + (f"  -  {profile}" if profile else ""))
        set_window_icon(root)
        self.cfg = load_config()
        self.vision = vision or Vision(os.path.join(APP_DIR, "templates"))
        self.adb = None
        self.bot = None
        self.q = queue.Queue()
        self.started_at = None
        os.makedirs("logs", exist_ok=True)
        tag = f"_{safe_name(profile)}" if profile else ""
        self.log_path = os.path.join("logs", f"log_{datetime.now():%Y%m%d}{tag}.txt")
        CAPTURE_DIR[0] = os.path.join("captures", safe_name(profile)) if profile else "captures"
        self.locked_serial = None
        self.vision.set_thresholds(self.cfg.get("thresholds"))
        pad = {"padx": 8, "pady": 4}

        # ---- 맨 위: 연결 상태 · 업데이트 ----
        top = ttk.Frame(root)
        top.pack(fill="x", **pad)
        self.conn_var = tk.StringVar(value="연결 안 됨")
        ttk.Label(top, text="LDPlayer:").pack(side="left")
        self.ld_choices = {}
        self.ld_var = tk.StringVar(value=self.profile_label(profile))
        self.ld_box = ttk.Combobox(top, textvariable=self.ld_var, state="readonly", width=22,
                                   postcommand=self.refresh_ld_list)
        self.ld_box.pack(side="left", padx=(4, 6))
        self.ld_box.bind("<<ComboboxSelected>>", lambda e: self.on_ld_selected())
        ttk.Label(top, textvariable=self.conn_var).pack(side="left", padx=6)
        self.btn_update = ttk.Button(top, text="업데이트 확인", command=self.check_update)
        self.btn_update.pack(side="right")
        self.auto_upd_var = tk.BooleanVar(value=self.cfg.get("auto_update", True))
        ttk.Checkbutton(top, text="켤 때 자동 업데이트", variable=self.auto_upd_var,
                        command=self.toggle_auto_update).pack(side="right", padx=8)

        # ---- 탭: 매크로 / 숙제 / 고급 설정 ----
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="x", padx=6)
        self.tab_macro = ttk.Frame(self.nb)
        self.tab_hw = ttk.Frame(self.nb)
        adv = ttk.Frame(self.nb)
        self.nb.add(self.tab_macro, text="  매크로  ")
        self.nb.add(self.tab_hw, text="  숙제  ")
        self.nb.add(adv, text="  고급 설정  ")
        self.build_macro_tab(self.tab_macro)
        self.build_hw_tab(self.tab_hw)
        self.build_advanced(adv)
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.on_tab_changed())

        # ---- 공통: 버튼 · 진행 상황 · 로그 ----
        btns = ttk.Frame(root)
        btns.pack(fill="x", **pad)
        self.btn_connect = ttk.Button(btns, text="연결 확인", command=self.connect)
        self.btn_start = ttk.Button(btns, text="▶ 시작", command=self.start)
        self.btn_stop = ttk.Button(btns, text="■ 정지", command=self.stop, state="disabled")
        self.btn_save = ttk.Button(btns, text="화면 저장", command=self.save_screen)
        self.btn_test = ttk.Button(btns, text="인식 테스트", command=self.test_screen)
        self.btn_report = ttk.Button(btns, text="신고·건의", command=self.open_report)
        for b in (self.btn_connect, self.btn_start, self.btn_stop, self.btn_save, self.btn_test, self.btn_report):
            b.pack(side="left", padx=3)

        stat = ttk.LabelFrame(root, text="진행 상황")
        stat.pack(fill="x", **pad)
        self.screen_var = tk.StringVar(value="-")
        self.hwline_var = tk.StringVar(value="")
        self.games_var = tk.StringVar(value="0")
        self.sim_var = tk.StringVar(value="0")
        self.time_var = tk.StringVar(value="00:00:00")
        self.games_label = tk.StringVar(value="완료한 경기")
        self.sim_label = tk.StringVar(value="시뮬레이션 전환")
        ttk.Label(stat, text="현재 화면").grid(row=0, column=0, sticky="w", padx=8, pady=2)
        ttk.Label(stat, textvariable=self.screen_var).grid(row=0, column=1, columnspan=3, sticky="w", padx=8)
        self.hwline_label = ttk.Label(stat, textvariable=self.hwline_var, foreground="#1a6fb0")
        self.hwline_label.grid(row=1, column=0, columnspan=4, sticky="w", padx=8, pady=2)
        ttk.Label(stat, textvariable=self.games_label).grid(row=2, column=0, sticky="w", padx=8, pady=2)
        ttk.Label(stat, textvariable=self.games_var, width=8).grid(row=2, column=1, sticky="w", padx=8)
        ttk.Label(stat, textvariable=self.sim_label).grid(row=2, column=2, sticky="w", padx=8)
        ttk.Label(stat, textvariable=self.sim_var, width=8).grid(row=2, column=3, sticky="w", padx=8)
        ttk.Label(stat, text="실행 시간").grid(row=3, column=0, sticky="w", padx=8, pady=2)
        ttk.Label(stat, textvariable=self.time_var).grid(row=3, column=1, sticky="w", padx=8)

        logf = ttk.LabelFrame(root, text="로그")
        logf.pack(fill="both", expand=True, **pad)
        self.log_box = tk.Text(logf, height=12, width=76, state="disabled", wrap="word")
        sb = ttk.Scrollbar(logf, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=sb.set)
        self.log_box.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show_macro(self.macro_var.get(), quiet=True)
        self.on_tab_changed()
        self.root.after(100, self.poll)
        self.log(f"컴프야 매크로 v{VERSION}을 켰습니다. 먼저 [연결 확인]을 눌러주세요.")
        self.root.after(3000, self.confirm_update)
        self.root.after(5000, self.make_shortcut)
        self.root.after(8000, self.count_user)
        self.root.after(12000, self.check_messages)

    # ---------- 매크로 탭 ----------
    def build_macro_tab(self, parent):
        pad = {"padx": 8, "pady": 4}
        bar = ttk.Frame(parent)
        bar.pack(fill="x", padx=8, pady=(8, 4))
        self.macro_var = tk.StringVar(value=macro_key(self.cfg.get("mode", "full")))
        for key, name in MACRO_MODES:
            tk.Radiobutton(bar, text=name, value=key, variable=self.macro_var, indicatoron=0, width=10,
                           pady=5, selectcolor="#cfe3ff", relief="raised", offrelief="raised",
                           command=lambda k=key: self.show_macro(k)).pack(side="left", padx=2)
        self.panel_box = ttk.Frame(parent)
        self.panel_box.pack(fill="x", **pad)
        self.hint_var = tk.StringVar()
        ttk.Label(parent, textvariable=self.hint_var, foreground="#666666").pack(anchor="w", padx=12, pady=(0, 8))

        self.panels = {}
        self.max_vars = {}
        maxes = self.cfg.get("max_by") or {}
        for key, _name in MACRO_MODES:
            f = ttk.LabelFrame(self.panel_box, text=f"{_name} 설정")
            self.panels[key] = f
            v = tk.StringVar(value=str(maxes.get(key, 0)))
            self.max_vars[key] = v

        # 리그
        f = self.panels["league"]
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=3)
        ttk.Label(r, text="방식", width=11).pack(side="left")
        self.league_style_var = tk.StringVar(value=self.cfg.get("league_style") or
                                             ("highlight" if self.cfg.get("mode") == "highlight" else "full"))
        for text, val in (("풀플레이", "full"), ("하이라이트", "highlight")):
            ttk.Radiobutton(r, text=text, value=val, variable=self.league_style_var,
                            command=self.change_mode).pack(side="left", padx=6)
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=3)
        ttk.Label(r, text="시즌 끝나면", width=11).pack(side="left")
        self.season_auto_var = tk.BooleanVar(value=self.cfg.get("season_auto", True))
        ttk.Checkbutton(r, text="다음 시즌까지 자동 진행 → 다음 시즌 리그:", variable=self.season_auto_var,
                        command=self.change_season).pack(side="left", padx=6)
        lg = self.cfg.get("season_league") or {"tier": "champions", "level": 1}
        self.season_tier_var = tk.StringVar(value=TIER_NAMES.get(lg.get("tier"), "챔피언스"))
        cb = ttk.Combobox(r, textvariable=self.season_tier_var, state="readonly", width=9,
                          values=[TIER_NAMES[t] for t in SEASON_TIERS])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.change_season())
        self.season_level_var = tk.StringVar(value=str(lg.get("level", 1)))
        cb = ttk.Combobox(r, textvariable=self.season_level_var, state="readonly", width=3, values=("1", "2", "3"))
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.change_season())

        # 랭챌
        f = self.panels["rc"]
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=3)
        ttk.Label(r, text="요일별 갱신", width=11).pack(side="left")
        week = list(self.cfg.get("rc_week") or ["point"] * 7)
        self.week_vars = []
        for i, day in enumerate(WEEK):
            ttk.Label(r, text=day).pack(side="left", padx=(4, 1))
            v = tk.StringVar(value="스갱" if week[i] == "star" else "포갱")
            cb = ttk.Combobox(r, textvariable=v, values=("포갱", "스갱"), width=4, state="readonly")
            cb.pack(side="left")
            cb.bind("<<ComboboxSelected>>", lambda e: self.change_week())
            self.week_vars.append(v)
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=3)
        ttk.Label(r, text="", width=11).pack(side="left")
        self.today_var = tk.StringVar()
        ttk.Label(r, textvariable=self.today_var, foreground="#1a6fb0").pack(side="left", padx=4)
        ttk.Label(r, text="(일요일은 갱신을 못 해도 남은 5경기까지 진행, 자정에 멈춤)",
                  foreground="#666666").pack(side="left", padx=4)
        self.update_today_label()

        # 토너먼트
        f = self.panels["tournament"]
        r = ttk.Frame(f)
        r.pack(fill="x", padx=6, pady=3)
        ttk.Label(r, text="빠른 진행으로 16강 → 결승을 한 바퀴로 반복해요").pack(side="left")
        warn = tk.Label(r, text=" ! ", fg="white", bg="#e08a00", font=("", 9, "bold"), cursor="hand2")
        warn.pack(side="left", padx=6)
        add_tooltip(warn, TN_WARNING)
        warn.bind("<Button-1>", lambda e: messagebox.showwarning("토너먼트 매크로 주의", TN_WARNING))

        # 홈런레이스 / 스페셜매치 설명
        ttk.Label(self.panels["homerun"], text="출전선수가 비면 맨 왼쪽 위 선수로 등록, 레이스 중엔 가운데를 대충 눌러요."
                  ).pack(anchor="w", padx=6, pady=3)
        ttk.Label(self.panels["special"], text="맨 위 요일 경기 → LV.1 → 랜덤픽 (볼 슬라이더 맨 왼쪽, 직접 플레이 끔)"
                  ).pack(anchor="w", padx=6, pady=3)

        # 모드마다 최대 횟수 칸
        for key, _name in MACRO_MODES:
            r = ttk.Frame(self.panels[key])
            r.pack(fill="x", padx=6, pady=(3, 6))
            ttk.Label(r, text=MAX_LABEL[key], width=11).pack(side="left")
            sb = ttk.Spinbox(r, from_=0, to=999, width=6, textvariable=self.max_vars[key],
                             command=self.save_max)
            sb.pack(side="left")
            sb.bind("<FocusOut>", lambda e: self.save_max())
            ttk.Label(r, text="(0 = 무제한)", foreground="#666666").pack(side="left", padx=6)

    def show_macro(self, key, quiet=False):
        for k, f in self.panels.items():
            if k == key:
                f.pack(fill="x")
            else:
                f.pack_forget()
        self.hint_var.set(MACRO_HINT[key])
        self.fit_tab()
        if not quiet:
            self.change_mode()

    def fit_tab(self):
        """탭 높이를 지금 보이는 내용만큼으로 (빈 공간 없이)"""
        if not hasattr(self, "nb"):
            return
        try:
            frame = self.nb.nametowidget(self.nb.select())
            self.root.update_idletasks()
            self.nb.configure(height=frame.winfo_reqheight())
        except tk.TclError:
            pass

    def current_mode(self):
        key = self.macro_var.get()
        if key == "league":
            return self.league_style_var.get()
        if key == "rc":
            return "rc_custom"
        return key

    def save_max(self):
        maxes = {}
        for key, v in self.max_vars.items():
            try:
                maxes[key] = max(0, int(v.get()))
            except ValueError:
                maxes[key] = 0
                v.set("0")
        self.cfg["max_by"] = maxes
        save_config(self.cfg)

    # ---------- 숙제 탭 ----------
    def build_hw_tab(self, parent):
        ttk.Label(parent, foreground="#666666", justify="left", text=(
            "체크한 것만 리그 → 랭챌 → 홈런레이스 → 스페셜매치 순서로 해요.\n"
            "하나 끝나면 로비 아래 [뒤로가기]로 홈에 나왔다가 다음 모드로 들어가요. "
            "홈 화면이나 아무 로비에서 [▶ 숙제 시작]을 누르세요.")).pack(anchor="w", padx=12, pady=(10, 4))
        hwf = ttk.LabelFrame(parent, text="할 것")
        hwf.pack(fill="x", padx=8, pady=4)
        hw = self.cfg.get("hw") or {}
        self.hw_vars = {}
        for key, label, has_n in (("league", "리그", True), ("rc", "랭챌 (요일표대로, 갱신 다 쓰면 끝)", False),
                                  ("hr", "홈런레이스", True), ("sp", "스페셜매치", True)):
            d = hw.get(key) or {}
            r = ttk.Frame(hwf)
            r.pack(fill="x", padx=6, pady=3)
            on = tk.BooleanVar(value=d.get("on", True))
            ttk.Checkbutton(r, text=label, variable=on, command=self.change_hw, width=36 if not has_n else 12
                            ).pack(side="left")
            n = tk.StringVar(value=str(d.get("n", 1)))
            if has_n:
                sb = ttk.Spinbox(r, from_=1, to=200, width=5, textvariable=n, command=self.change_hw)
                sb.pack(side="left")
                sb.bind("<FocusOut>", lambda e: self.change_hw())
                ttk.Label(r, text="경기").pack(side="left", padx=(2, 10))
            if key == "league":
                ttk.Label(r, text="방식:").pack(side="left")
                style = d.get("style", "full")
                self.hw_style_var = tk.StringVar(value="하이라이트" if style == "highlight" else "풀플레이")
                cb = ttk.Combobox(r, textvariable=self.hw_style_var, values=("풀플레이", "하이라이트"),
                                  width=8, state="readonly")
                cb.pack(side="left", padx=4)
                cb.bind("<<ComboboxSelected>>", lambda e: self.change_hw())
            self.hw_vars[key] = (on, n)
        aff = ttk.LabelFrame(parent, text="숙제가 끝나면 이어서 돌리기 (매크로 탭의 설정·최대 횟수 그대로)")
        aff.pack(fill="x", padx=8, pady=4)
        after = self.cfg.get("hw_after") or {}
        r = ttk.Frame(aff)
        r.pack(fill="x", padx=6, pady=4)
        self.after_vars = {}
        for key, label in (("league", "리그"), ("hr", "홈런레이스")):
            v = tk.BooleanVar(value=bool(after.get(key)))
            ttk.Checkbutton(r, text=label, variable=v, command=self.change_hw).pack(side="left", padx=(0, 14))
            self.after_vars[key] = v
        ttk.Label(r, text="(둘 다 고르면 리그 → 홈런레이스. 리그 최대 경기가 0(무제한)이면 홈런레이스까지 안 가요)",
                  foreground="#666666").pack(side="left")
        ttk.Label(parent, foreground="#666666", text=(
            "랭챌은 갱신을 다 쓰거나 자정이 되면 정상으로 끝난 걸로 보고 다음으로 넘어가요. "
            "다른 이유로 멈추면 숙제 전체가 멈춰요."), wraplength=600, justify="left").pack(anchor="w", padx=12, pady=(4, 10))

    def on_tab_changed(self):
        try:
            idx = self.nb.index(self.nb.select())
        except tk.TclError:
            return
        if idx == 1:
            self.btn_start.configure(text="▶ 숙제 시작")
        else:
            self.btn_start.configure(text="▶ 시작")
        self.fit_tab()

    # ---------- 사용자 수 세기 (익명 번호, 처음 한 번만) ----------
    def ensure_user_id(self):
        if not self.cfg.get("user_id"):
            import uuid
            self.cfg["user_id"] = uuid.uuid4().hex[:8]
            save_config(self.cfg)
        return self.cfg["user_id"]

    def count_user(self):
        uid = self.ensure_user_id()
        if self.cfg.get("user_counted"):
            return

        def work():
            try:
                report.new_user(REPO, VERSION, uid)
                self.q.put(("user_counted", None))
            except Exception:
                pass                    # 못 보내면 다음에 켤 때 다시 (매크로 동작과는 상관없음)
        threading.Thread(target=work, daemon=True).start()

    # ---------- 개발자 답장·공지 (저장소 messages.json, 켤 때와 10분마다) ----------
    def check_messages(self):
        if self.dead:
            return
        uid = self.ensure_user_id()

        def work():
            try:
                msgs = report.fetch_messages(REPO)
            except Exception:
                msgs = None
            self.q.put(("messages", (uid, msgs)))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(10 * 60 * 1000, self.check_messages)

    def on_messages(self, data):
        uid, msgs = data
        if not msgs:
            return
        seen = list(self.cfg.get("seen_msgs") or [])
        first = not self.cfg.get("msgs_init")
        counts = dict(self.cfg.get("notice_counts") or {})
        shown_now = NOTICES_SHOWN          # 이 프로그램을 켠 동안 이미 보여준 공지 (LD플레이어를 바꿔도 다시 안 띄움)
        new = []
        for m in msgs:
            mid, to = str(m.get("id", "")), str(m.get("to", "all"))
            repeat = int(m.get("repeat", 0) or 0)
            if mid and to == "all" and repeat > 0:
                # 공지사항: 처음 켠 사람도 포함, 켤 때마다 한 번씩 정해진 횟수까지
                n = counts.get(mid, 1 if mid in seen else 0)
                if n < repeat and mid not in shown_now:
                    counts[mid] = n + 1
                    shown_now.add(mid)
                    new.append(dict(m, _notice=f"{n + 1}/{repeat}"))
                continue
            if not mid or mid in seen or to not in ("all", uid):
                continue
            seen.append(mid)
            if first and to == "all":
                continue                      # 처음 켠 사람에게 예전 공지까지 보여주지 않음
            new.append(m)
        self.cfg["seen_msgs"] = seen[-300:]
        self.cfg["notice_counts"] = {k: v for k, v in counts.items() if any(str(m.get("id")) == k for m in msgs)}
        self.cfg["msgs_init"] = True
        save_config(self.cfg)
        for m in new:
            title = ("📢 공지사항" if m.get("_notice") else
                     "📨 개발자 답장" if m.get("to") != "all" else "📢 공지")
            text = str(m.get("text", "")).strip()
            self.log(f"{title}: {text}")
            if m.get("_notice"):
                if self.show_notice(title, text):          # '다시 보지 않기' 체크 → 확인한 걸로 보고 그만 띄움
                    self.cfg.setdefault("notice_counts", {})[str(m["id"])] = int(m.get("repeat", 1))
                    save_config(self.cfg)
            else:
                messagebox.showinfo(title, text, parent=self.root)

    def show_notice(self, title, text):
        """공지사항 창 ([다시 보지 않기] 체크 칸 + [확인]). 체크했으면 True"""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.resizable(False, False)
        ttk.Label(win, text=text, justify="left", wraplength=420).pack(padx=20, pady=(18, 12), anchor="w")
        dont = tk.BooleanVar(value=False)
        bottom = ttk.Frame(win)
        bottom.pack(fill="x", padx=16, pady=(0, 14))
        ttk.Checkbutton(bottom, text="다시 보지 않기", variable=dont).pack(side="left")
        ttk.Button(bottom, text="확인", command=win.destroy).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        try:
            win.grab_set()
        except tk.TclError:
            pass
        win.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - win.winfo_width()) // 2)
        y = self.root.winfo_rooty() + 120
        win.geometry(f"+{x}+{y}")
        win.focus_set()
        self.root.wait_window(win)
        return bool(dont.get())

    # ---------- 바탕화면 바로가기 ----------
    def make_shortcut(self):
        """처음 한 번: 야구공 아이콘이 달린 '컴프야 매크로' 바로가기를 바탕화면에 만듦 (검은 창 없이 켜짐)"""
        if os.name != "nt" or self.cfg.get("shortcut_done"):
            return
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(pyw):
            return
        launcher = os.path.join(APP_DIR, "launcher.py")
        ps = ("$d=[Environment]::GetFolderPath('Desktop');"
              "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d '컴프야 매크로.lnk'));"
              f"$s.TargetPath='{pyw}';$s.Arguments='\"{launcher}\"';$s.WorkingDirectory='{ROOT_DIR}';"
              f"$s.IconLocation='{os.path.join(APP_DIR, 'icon.ico')},0';$s.Description='컴프야 매크로';$s.Save()")

        def work():
            import base64
            import subprocess
            try:
                enc = base64.b64encode(ps.encode("utf-16-le")).decode()
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                                   capture_output=True, timeout=30, creationflags=0x08000000)
                ok = r.returncode == 0
            except Exception:
                ok = False
            self.q.put(("log", "바탕화면에 '컴프야 매크로' 바로가기를 만들었어요. 다음부터는 그걸로 켜면 검은 창 없이 켜져요."
                        if ok else "바탕화면 바로가기를 만들지 못했어요. (bat 파일로 켜도 괜찮아요)"))
            if ok:
                self.q.put(("shortcut_done", None))
        threading.Thread(target=work, daemon=True).start()

    # ---------- 신고·건의 ----------
    def open_report(self):
        if getattr(self, "report_win", None) and self.report_win.winfo_exists():
            self.report_win.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("신고·건의")
        self.report_win = win
        pad = {"padx": 10, "pady": 4}

        kindf = ttk.Frame(win)
        kindf.pack(fill="x", **pad)
        ttk.Label(kindf, text="종류:").pack(side="left")
        kind_var = tk.StringVar(value="bug")
        ttk.Radiobutton(kindf, text="고장 신고", value="bug", variable=kind_var).pack(side="left", padx=6)
        ttk.Radiobutton(kindf, text="건의", value="idea", variable=kind_var).pack(side="left", padx=6)

        namef = ttk.Frame(win)
        namef.pack(fill="x", **pad)
        ttk.Label(namef, text="이름(선택):").pack(side="left")
        name_var = tk.StringVar(value=self.cfg.get("report_name", ""))
        ttk.Entry(namef, textvariable=name_var, width=24).pack(side="left", padx=6)

        ttk.Label(win, text="내용 (어떤 화면에서 무엇이 잘못됐는지, 또는 바라는 점을 적어주세요)").pack(anchor="w", **pad)
        text = tk.Text(win, width=60, height=8, wrap="word")
        text.pack(fill="both", expand=True, padx=10)

        attf = ttk.LabelFrame(win, text="고장 신고에 같이 보낼 것")
        attf.pack(fill="x", **pad)
        log_var = tk.BooleanVar(value=True)
        scr_var = tk.BooleanVar(value=True)
        cb_log = ttk.Checkbutton(attf, text="최근 로그", variable=log_var)
        cb_scr = ttk.Checkbutton(attf, text="지금 게임 화면 사진 (게임 닉네임이 보일 수 있어요)", variable=scr_var)
        cb_log.pack(anchor="w", padx=6)
        cb_scr.pack(anchor="w", padx=6)
        ttk.Label(attf, text="버전·플레이 방식·해상도·현재 화면 판단은 자동으로 같이 가요.",
                  foreground="#666666").pack(anchor="w", padx=6, pady=(0, 4))

        # 사진 첨부 (고장 신고·건의 둘 다): 막힌 화면 캡처 등을 최대 3장
        photof = ttk.LabelFrame(win, text="사진 첨부 (선택, 최대 3장)")
        photof.pack(fill="x", **pad)
        photos = []
        photo_lbl = tk.StringVar(value="고른 사진 없음")

        def pick_photos():
            from tkinter import filedialog
            paths = filedialog.askopenfilenames(
                parent=win, title="보낼 사진 고르기",
                initialdir=os.path.join(ROOT_DIR, CAPTURE_DIR[0]) if os.path.isdir(CAPTURE_DIR[0]) else ROOT_DIR,
                filetypes=[("사진", "*.png *.jpg *.jpeg *.bmp *.webp"), ("모든 파일", "*.*")])
            for path in paths:
                if len(photos) >= 3:
                    messagebox.showinfo("사진 첨부", "사진은 3장까지 보낼 수 있어요.", parent=win)
                    break
                if path not in photos:
                    photos.append(path)
            photo_lbl.set(", ".join(os.path.basename(x) for x in photos) or "고른 사진 없음")

        def clear_photos():
            photos.clear()
            photo_lbl.set("고른 사진 없음")
        pr = ttk.Frame(photof)
        pr.pack(fill="x", padx=6, pady=4)
        ttk.Button(pr, text="사진 고르기...", command=pick_photos).pack(side="left")
        ttk.Button(pr, text="지우기", command=clear_photos).pack(side="left", padx=4)
        ttk.Label(pr, textvariable=photo_lbl, foreground="#1a6fb0", wraplength=380).pack(side="left", padx=6)

        def on_kind(*_):
            st = "normal" if kind_var.get() == "bug" else "disabled"
            cb_log.configure(state=st)
            cb_scr.configure(state=st)
            attf.configure(text="고장 신고에 같이 보낼 것" if st == "normal" else "건의는 로그·지금 화면은 안 보내요")
        kind_var.trace_add("write", on_kind)

        btnf = ttk.Frame(win)
        btnf.pack(fill="x", **pad)
        send_btn = ttk.Button(btnf, text="보내기")
        send_btn.pack(side="right")
        ttk.Button(btnf, text="닫기", command=win.destroy).pack(side="right", padx=6)

        def do_send():
            body = text.get("1.0", "end").strip()
            if not body:
                messagebox.showinfo("신고·건의", "내용을 적어주세요.", parent=win)
                return
            wait = 30 - (time.time() - getattr(self, "last_report", 0))
            if wait > 0:
                messagebox.showinfo("신고·건의", f"{int(wait) + 1}초 뒤에 다시 보낼 수 있어요.", parent=win)
                return
            self.cfg["report_name"] = name_var.get().strip()
            save_config(self.cfg)
            send_btn.configure(state="disabled", text="보내는 중...")
            kind = kind_var.get()
            opts = {"log": kind == "bug" and log_var.get(), "screen": kind == "bug" and scr_var.get(),
                    "photos": list(photos)}
            threading.Thread(target=self._send_report, daemon=True,
                             args=(kind, name_var.get(), body, opts, win, send_btn)).start()
        send_btn.configure(command=do_send)

    def _send_report(self, kind, name, body, opts, win, send_btn):
        try:
            info = []
            log_text = screen = None
            if kind == "bug":
                w_h = f"{self.adb.size[0]}x{self.adb.size[1]}" if self.adb and self.adb.size else "연결 안 됨"
                mode = self.mode_name()
                info = [f"v{VERSION} · {mode} · {w_h} · 현재 화면: {self.screen_var.get()} · "
                        f"완료 {self.games_var.get()}경기"]
                if opts["log"]:
                    try:
                        with open(self.log_path, encoding="utf-8") as f:
                            log_text = "".join(f.readlines()[-200:])
                    except OSError:
                        log_text = None
                if opts["screen"]:
                    frame = None
                    if self.bot and self.bot.is_alive() and self.bot.last_frame is not None:
                        frame = self.bot.last_frame
                    elif self.adb:
                        try:
                            frame = self.adb.screencap()
                        except Exception:
                            frame = None
                    if frame is not None:
                        h, w = frame.shape[:2]
                        small = cv2.resize(frame, (540, int(h * 540 / w)), interpolation=cv2.INTER_AREA)
                        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
                        screen = buf.tobytes() if ok else None
            else:
                info = [f"v{VERSION}"]
            info.append(f"답장 ID: `{self.cfg.get('user_id', '?')}`")
            pics = []
            for path in opts.get("photos") or []:
                img = imread_any(path)
                if img is None:
                    raise RuntimeError(f"사진을 열 수 없어요: {os.path.basename(path)}")
                h, w = img.shape[:2]
                if max(h, w) > 1600:
                    k = 1600 / max(h, w)
                    img = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ok:
                    pics.append(buf.tobytes())
            report.send(REPO, VERSION, kind, name, body, info, log_text, screen, photos=pics)
            self.last_report = time.time()
            self.q.put(("report_done", (True, "보냈어요. 고마워요!", win, send_btn)))
        except Exception as e:
            self.q.put(("report_done", (False, f"보내지 못했어요: {e}\n인터넷 연결을 확인하고 다시 시도해주세요.",
                                        win, send_btn)))

    def on_report_done(self, data):
        ok, msg, win, send_btn = data
        self.log("신고·건의: " + msg.splitlines()[0])
        try:
            if win.winfo_exists():
                send_btn.configure(state="normal", text="보내기")
                messagebox.showinfo("신고·건의", msg, parent=win)
                if ok:
                    win.destroy()
        except tk.TclError:
            pass

    # ---------- 고급 설정 ----------
    def build_advanced(self, parent):
        prf = ttk.LabelFrame(parent, text="LD플레이어 정기 재시작")
        prf.pack(fill="x", padx=8, pady=(8, 2))
        r = ttk.Frame(prf)
        r.pack(fill="x", padx=6, pady=4)
        self.periodic_var = tk.StringVar(value=f"{float(self.cfg.get('periodic_restart_hours', 0) or 0):g}")
        sb = ttk.Spinbox(r, from_=0, to=48, increment=1, width=5, textvariable=self.periodic_var,
                         command=self.save_periodic)
        sb.pack(side="left")
        sb.bind("<FocusOut>", lambda e: self.save_periodic())
        ttk.Label(r, text="시간마다 LD플레이어와 컴프야 다시 켜기 (0 = 끔)").pack(side="left", padx=6)
        warn = tk.Label(r, text=" ! ", fg="white", bg="#e08a00", font=("", 9, "bold"), cursor="hand2")
        warn.pack(side="left", padx=4)
        add_tooltip(warn, PERIODIC_TIP)
        warn.bind("<Button-1>", lambda e: messagebox.showinfo("LD플레이어 정기 재시작", PERIODIC_TIP, parent=self.root))

        ttk.Label(parent, justify="left", wraplength=560, text=(
            "일치도: 화면의 그림이 버튼 그림과 얼마나 닮아야 '찾았다'고 볼지 정하는 기준이에요 (0.30~0.99).\n"
            "· 버튼을 못 찾고 지나가면 → 그 항목을 조금 낮추세요 (예: 0.75 → 0.70)\n"
            "· 엉뚱한 화면에서 버튼을 눌러버리면 → 그 항목을 조금 높이세요\n"
            "[지금 화면 점수 보기]를 누르면 지금 게임 화면에서 각 항목의 점수가 나와요. "
            "점수가 일치도 이상이면 초록색(찾음), 아래면 회색이에요. 바꾼 값은 [저장]을 눌러야 적용돼요."
        )).pack(fill="x", padx=8, pady=(8, 4))

        bar = ttk.Frame(parent)
        bar.pack(fill="x", padx=8, pady=4)
        ttk.Button(bar, text="지금 화면 점수 보기", command=self.adv_show_scores).pack(side="left", padx=3)
        ttk.Button(bar, text="저장", command=self.adv_save).pack(side="left", padx=3)
        ttk.Button(bar, text="모두 기본값으로", command=self.adv_reset).pack(side="left", padx=3)

        # 항목이 많아서 스크롤되는 표로 만듦
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True, padx=8, pady=4)
        canvas = tk.Canvas(box, height=300, highlightthickness=0)
        sb = ttk.Scrollbar(box, orient="vertical", command=canvas.yview)
        table = ttk.Frame(canvas)
        table.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=table, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        wheel = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))

        for col, head in enumerate(("항목", "일치도", "기본값", "지금 화면 점수")):
            ttk.Label(table, text=head, font=("", 9, "bold")).grid(row=0, column=col, sticky="w", padx=6, pady=2)
        self.adv_vars, self.adv_score_labels = {}, {}
        names = [n for n in TEMPLATE_NAMES if n in self.vision.templates]
        names += [n for n in self.vision.templates if n not in TEMPLATE_NAMES]
        for i, name in enumerate(names, start=1):
            t = self.vision.templates[name]
            ttk.Label(table, text=TEMPLATE_NAMES.get(name, name)).grid(row=i, column=0, sticky="w", padx=6)
            var = tk.StringVar(value=f"{t['threshold']:.2f}")
            ttk.Spinbox(table, from_=0.30, to=0.99, increment=0.01, width=6, textvariable=var,
                        format="%.2f").grid(row=i, column=1, padx=6)
            ttk.Label(table, text=f"{t['default_threshold']:.2f}").grid(row=i, column=2, padx=6)
            lab = tk.Label(table, text="-", width=8, anchor="w")
            lab.grid(row=i, column=3, padx=6, sticky="w")
            self.adv_vars[name] = var
            self.adv_score_labels[name] = lab
        r = len(names) + 1
        ttk.Separator(table).grid(row=r, column=0, columnspan=4, sticky="ew", pady=4)
        ttk.Label(table, text="게이지 135 체크 노란 픽셀 수 (이상이면 달성)").grid(row=r + 1, column=0, sticky="w", padx=6)
        self.adv_gauge_var = tk.StringVar(value=str(self.cfg.get("gauge_yellow_min_px", 60)))
        ttk.Spinbox(table, from_=5, to=400, increment=5, width=6,
                    textvariable=self.adv_gauge_var).grid(row=r + 1, column=1, padx=6)
        ttk.Label(table, text="60").grid(row=r + 1, column=2, padx=6)
        self.adv_gauge_label = tk.Label(table, text="-", width=8, anchor="w")
        self.adv_gauge_label.grid(row=r + 1, column=3, padx=6, sticky="w")

    def adv_show_scores(self):
        frame = self.grab()
        if frame is None:
            return
        self.adv_save(quiet=True)
        norm, _, _ = Vision.normalize(frame)
        info = self.vision.analyze(norm, full=True)
        for name, lab in self.adv_score_labels.items():
            ok, score, _pt = info[name]
            lab.configure(text=f"{score:.2f}", fg=("#1a8f2e" if ok else "#888888"))
        y = info["_yellow135"]
        self.adv_gauge_label.configure(text=str(y),
                                       fg=("#1a8f2e" if y >= self.cfg["gauge_yellow_min_px"] else "#888888"))
        self.log("고급 설정: 지금 화면의 점수를 표시했어요.")

    def adv_save(self, quiet=False):
        th = {}
        for name, var in self.adv_vars.items():
            try:
                v = round(min(0.99, max(0.30, float(var.get()))), 2)
            except ValueError:
                v = self.vision.templates[name]["default_threshold"]
            var.set(f"{v:.2f}")
            if abs(v - self.vision.templates[name]["default_threshold"]) > 1e-6:
                th[name] = v
        self.cfg["thresholds"] = th
        try:
            self.cfg["gauge_yellow_min_px"] = max(1, int(float(self.adv_gauge_var.get())))
        except ValueError:
            pass
        self.adv_gauge_var.set(str(self.cfg["gauge_yellow_min_px"]))
        self.vision.set_thresholds(th)        # 진행 중이어도 바로 적용
        save_config(self.cfg)
        if not quiet:
            changed = ", ".join(f"{TEMPLATE_NAMES.get(k, k)} {v:.2f}" for k, v in th.items()) or "모두 기본값"
            self.log(f"고급 설정 저장: {changed} / 게이지 기준 {self.cfg['gauge_yellow_min_px']}")

    def save_periodic(self):
        try:
            v = max(0.0, min(48.0, float(self.periodic_var.get())))
        except ValueError:
            v = 0.0
        self.periodic_var.set(f"{v:g}")
        if v != float(self.cfg.get("periodic_restart_hours", 0) or 0):
            self.cfg["periodic_restart_hours"] = v
            save_config(self.cfg)
            self.log(f"LD플레이어 정기 재시작: {v:g}시간마다 (다음 [▶ 시작]부터 적용)" if v else "LD플레이어 정기 재시작: 끔")

    def adv_reset(self):
        for name, var in self.adv_vars.items():
            var.set(f"{self.vision.templates[name]['default_threshold']:.2f}")
        self.adv_gauge_var.set("60")
        self.adv_save()

    # ---------- 업데이트 ----------
    def confirm_update(self):
        """새 버전이 정상으로 켜졌다고 표시 (안 하면 다음에 켤 때 이전 버전으로 되돌림)"""
        try:
            m = updater.confirm_ok()
        except Exception:
            m = None
        if m:
            self.log(f"v{m.get('from')} → v{m.get('to')} 으로 업데이트됐어요.")
            for line in str(m.get("notes") or "").splitlines():
                self.log(f"  {line}")

    def mode_name(self, mode=None):
        mode = mode or self.cfg.get("mode", "full")
        if mode == "rc_custom":
            k = rc_kind_for(self.cfg, datetime.now().date())
            return f"랭챌 요일별 갱신 (오늘은 {'스갱' if k == 'star' else '포갱'})"
        if mode == "homework":
            hw = self.cfg.get("hw") or {}
            parts = []
            for key, name in (("league", "리그"), ("rc", "랭챌"), ("hr", "홈런레이스"), ("sp", "스페셜매치")):
                d = hw.get(key) or {}
                if d.get("on"):
                    parts.append(name if key == "rc" else f"{name} {d.get('n', 0)}경기")
            after = self.cfg.get("hw_after") or {}
            maxes = self.cfg.get("max_by") or {}
            for key, mk, name in (("league", "league", "리그"), ("hr", "homerun", "홈런레이스")):
                if after.get(key):
                    n = maxes.get(mk, 0)
                    parts.append(f"{name}(이어서) {n}경기" if n else f"{name}(이어서) 무제한")
            return "숙제: " + (" → ".join(parts) or "(체크한 것 없음)")
        return {"full": "리그 풀플레이", "highlight": "리그 하이라이트", "tournament": "토너먼트 이벤트",
                "rc_point": "랭챌 포갱", "rc_star": "랭챌 스갱", "homerun": "홈런레이스",
                "special": "스페셜매치"}.get(mode, mode)

    def change_mode(self):
        self.cfg["mode"] = self.current_mode()
        self.cfg["league_style"] = self.league_style_var.get()
        save_config(self.cfg)
        self.update_today_label()
        self.log(f"선택: {self.mode_name()} ({MACRO_HINT[self.macro_var.get()]})")

    def change_hw(self):
        hw = {}
        for key, (on, n) in self.hw_vars.items():
            d = {"on": bool(on.get())}
            if key != "rc":
                try:
                    d["n"] = max(1, int(n.get()))
                except ValueError:
                    d["n"] = 1
            hw[key] = d
        hw["league"]["style"] = "highlight" if self.hw_style_var.get() == "하이라이트" else "full"
        self.cfg["hw"] = hw
        if hasattr(self, "after_vars"):
            self.cfg["hw_after"] = {k: bool(v.get()) for k, v in self.after_vars.items()}
        save_config(self.cfg)

    def change_season(self):
        rev = {v: k for k, v in TIER_NAMES.items()}
        tier = rev.get(self.season_tier_var.get(), "champions")
        level = int(self.season_level_var.get() or 1)
        self.cfg["season_auto"] = bool(self.season_auto_var.get())
        self.cfg["season_league"] = {"tier": tier, "level": level}
        save_config(self.cfg)
        if self.cfg["season_auto"]:
            self.log(f"시즌이 끝나면 다음 시즌 '{TIER_NAMES[tier]} {level}' 리그로 계속 진행해요.")
        else:
            self.log("시즌이 끝나면 멈춰요.")

    def change_week(self):
        self.cfg["rc_week"] = ["star" if v.get() == "스갱" else "point" for v in self.week_vars]
        save_config(self.cfg)
        self.update_today_label()
        self.log("요일별 갱신: " + " ".join(f"{d}{v.get()[0]}" for d, v in zip(WEEK, self.week_vars)))

    def update_today_label(self):
        day = datetime.now().date()
        k = rc_kind_for(dict(self.cfg, mode="rc_custom"), day)
        self.today_var.set(f"오늘({WEEK[day.weekday()]}): {'스갱' if k == 'star' else '포갱'}")

    def toggle_auto_update(self):
        self.cfg["auto_update"] = bool(self.auto_upd_var.get())
        save_config(self.cfg)
        self.log("켤 때 자동 업데이트: " + ("켬" if self.cfg["auto_update"] else "끔"))

    def check_update(self):
        if self.bot and self.bot.is_alive():
            messagebox.showinfo("업데이트", "자동 진행을 멈춘 뒤에 확인해주세요.")
            return
        self.btn_update.configure(state="disabled")
        self.log("새 버전 확인 중...")

        def work():
            try:
                v = updater.update_now(lambda m: self.q.put(("log", m.strip())))
                self.q.put(("update_done", v))
            except Exception as e:
                self.q.put(("log", f"업데이트 확인 실패: {e}"))
                self.q.put(("update_done", False))
        threading.Thread(target=work, daemon=True).start()

    def on_update_done(self, v):
        self.btn_update.configure(state="normal")
        if v:
            self.log(f"v{v}을 받았어요. 프로그램을 껐다가 컴프야 매크로.bat으로 다시 켜면 적용돼요.")
            messagebox.showinfo("업데이트", f"v{v}을 받았어요.\n프로그램을 껐다가 컴프야 매크로.bat으로 다시 켜면 적용돼요.")
        elif v is None:
            self.log("지금이 최신 버전이에요.")

    # ---------- 공통 ----------
    def log(self, msg):
        if self.dead:
            return
        line = f"[{datetime.now():%H:%M:%S}] {msg}"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line + "\n")
        if int(self.log_box.index("end-1c").split(".")[0]) > 1500:   # 오래 돌려도 메모리가 쌓이지 않게
            self.log_box.delete("1.0", "500.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def poll(self):
        if self.dead:
            return
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "log":
                    self.log(data)
                elif kind == "lock":
                    if data:
                        from bot import LOCK_GUIDE
                        msg = ("LD플레이어에 안드로이드 화면 잠금(비밀번호)이 걸려 있어요.\n"
                               "LD플레이어가 굳어서 매크로가 자동으로 재시작하면, 잠금 화면에서 막혀 이어서 할 수 없어요.\n\n"
                               "끄는 방법: " + LOCK_GUIDE)
                        self.log("⚠ " + msg.replace("\n", " "))
                        messagebox.showwarning("화면 잠금을 꺼 주세요", msg, parent=self.root)
                elif kind == "messages":
                    self.on_messages(data)
                elif kind == "user_counted":
                    self.cfg["user_counted"] = True
                    save_config(self.cfg)
                elif kind == "shortcut_done":
                    self.cfg["shortcut_done"] = True
                    save_config(self.cfg)
                elif kind == "status":
                    screen, games, sims = data[:3]
                    # 바뀐 칸만 고침 (1초마다 같은 글자를 계속 새로 넣으면 오래 켜둘수록 메모리가 조금씩 늘어남)
                    for var, val in ((self.hwline_var, data[3] if len(data) > 3 else ""),
                                     (self.screen_var, screen), (self.games_var, str(games)),
                                     (self.sim_var, str(sims))):
                        if var.get() != val:
                            var.set(val)
                elif kind == "stop":
                    self.on_bot_stopped(data)
                elif kind == "update_done":
                    self.on_update_done(data)
                elif kind == "report_done":
                    self.on_report_done(data)
        except queue.Empty:
            pass
        if self.started_at:
            s = int(time.time() - self.started_at)
            t = f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
            if self.time_var.get() != t:
                self.time_var.set(t)
        self.root.after(200, self.poll)

    def ensure_adb(self):
        if self.adb is None:
            self.connect()
        return self.adb is not None

    # ---------- 버튼 ----------
    def connect(self):
        try:
            in_use = devices_in_use()
            want = self.cfg.get("serial", "") if PROFILE[0] else self.cfg.get("serial", "")
            if PROFILE[0] and want in in_use:
                raise AdbError(f"'{PROFILE[0]}'은(는) 다른 매크로 창에서 쓰고 있어요.")
            adb = Adb(self.cfg.get("adb_path", ""), want if want not in in_use else "")
            serial, devices = adb.connect(strict=bool(PROFILE[0] and want), avoid=in_use)
            frame = adb.screencap()
        except AdbError as e:
            self.adb = None
            self.conn_var.set("연결 실패")
            self.log(f"연결 실패: {e}")
            if "adb.exe를 찾지" in str(e):
                if messagebox.askyesno("adb.exe 찾기",
                                       "LDPlayer의 adb.exe를 찾지 못했어요.\n"
                                       "LDPlayer 설치 폴더에서 adb.exe를 직접 고를까요?\n"
                                       "(보통 C:\\LDPlayer\\LDPlayer9 폴더 안에 있어요)"):
                    path = filedialog.askopenfilename(title="adb.exe 고르기",
                                                      filetypes=[("adb", "adb.exe"), ("모든 파일", "*.*")])
                    if path:
                        self.cfg["adb_path"] = path
                        save_config(self.cfg)
                        self.log(f"adb 위치를 저장했어요: {path}")
                        self.connect()
                return
            messagebox.showerror("연결 실패", str(e))
            return
        self.adb = adb
        if self.locked_serial != serial:
            unlock_device(self.locked_serial)
        lock_device(serial)
        self.locked_serial = serial
        w, h = adb.size
        self.conn_var.set(f"{serial}  ({w}x{h})")
        self.log(f"연결됨: {serial}, 화면 {w}x{h}, adb: {adb.adb}")
        if not getattr(self, "lock_checked", False):
            self.lock_checked = True
            threading.Thread(target=lambda: self.q.put(("lock", adb.screen_lock_set())), daemon=True).start()
        if not PROFILE[0]:
            # 자동으로 붙은 LD플레이어에 전에 고른 전용 설정이 있으면 그 설정으로 바꿔 엶
            for fn in os.listdir(ROOT_DIR):
                if fn.startswith("config_") and fn.endswith(".json"):
                    prof = _read_json(os.path.join(ROOT_DIR, fn))
                    if prof.get("serial") == serial:
                        self.root.after(50, lambda n=fn[7:-5], sr=serial: self.open_profile(n, sr))
                        return
        if len(devices) > 1 and not PROFILE[0]:
            self.log(f"LD플레이어가 {len(devices)}개 켜져 있어요. 맨 위 'LDPlayer' 칸에서 이 창이 쓸 LD플레이어를 고르면 "
                     "설정·로그가 따로 저장돼요. 매크로를 한 번 더 켜면 다른 LD플레이어도 같이 돌릴 수 있어요.")
        if w > h:
            self.log("⚠ 화면이 가로로 잡힙니다. 게임은 세로 화면이라 인식이 안 될 수 있어요.")
        elif abs(h / w - 16 / 9) > 0.03:
            self.log("⚠ 화면 비율이 9:16이 아닙니다. LDPlayer 해상도를 900x1600 같은 9:16으로 맞추면 정확해요.")

    def start(self, special_mode=None):
        if self.bot and self.bot.is_alive():
            return
        if not self.ensure_adb():
            return
        if special_mode is None and self.nb.index(self.nb.select()) == 1:
            special_mode = "homework"             # 숙제 탭에서 누르면 숙제
        self.save_max()
        self.cfg["mode"] = self.current_mode()
        self.cfg["max_games"] = self.cfg["max_by"].get(self.macro_var.get(), 0)
        if special_mode == "homework":
            self.change_hw()
            self.cfg["league_style"] = self.league_style_var.get()
            if not any(d.get("on") for d in self.cfg["hw"].values()) and \
                    not any((self.cfg.get("hw_after") or {}).values()):
                messagebox.showinfo("숙제", "숙제 칸에서 할 것을 하나 이상 체크해 주세요.")
                return
        save_config(self.cfg)
        run_cfg = dict(self.cfg, mode=special_mode, _live=self.cfg) if special_mode else self.cfg
        m = run_cfg["mode"]
        rc = m.startswith("rc_")
        tn = m == "tournament"
        self.games_label.set("끝낸 연속 경기" if rc else "끝낸 경기" if tn else
                             "완료한 경기 (지금 숙제)" if m == "homework" else "완료한 경기")
        self.sim_label.set("갱신 횟수" if rc else "완료한 바퀴" if tn else
                           "갱신 횟수 (랭챌)" if m == "homework" else "시뮬레이션 전환")
        self.log("시작: " + self.mode_name(m))
        self.bot = Bot(self.adb, self.vision, run_cfg,
                       on_log=lambda m: self.q.put(("log", m)),
                       on_status=lambda *a: self.q.put(("status", a)),
                       on_stop=lambda r: self.q.put(("stop", r)))
        self.started_at = time.time()
        self.bot.start()
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.hwline_var.set("")
        self.btn_connect.configure(state="disabled")

    def stop(self):
        if self.bot:
            self.bot.stop()
            self.log("정지하는 중...")

    def on_bot_stopped(self, reason):
        self.log(f"멈춤: {reason}")
        self.started_at = None
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.btn_connect.configure(state="normal")
        if "정지 버튼" not in reason:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass
            messagebox.showinfo("컴프야 매크로 멈춤", reason)

    def grab(self):
        if self.bot and self.bot.is_alive() and self.bot.last_frame is not None:
            return self.bot.last_frame
        if not self.ensure_adb():
            return None
        try:
            return self.adb.screencap()
        except AdbError as e:
            self.log(f"캡처 실패: {e}")
            return None

    def save_screen(self):
        frame = self.grab()
        if frame is not None:
            path = save_capture(frame, "화면")
            self.log(f"화면을 저장했습니다: {os.path.join(ROOT_DIR, path)}")

    def test_screen(self):
        """지금 화면을 인식해서 점수를 보여줌 (아무것도 누르지 않음)"""
        frame = self.grab()
        if frame is None:
            return
        norm, _, _ = Vision.normalize(frame)
        info = self.vision.analyze(norm, full=True)
        brain = make_brain(self.cfg, self.vision)
        screen, taps, _logs, _n, _s = brain.step(info, time.time())
        self.log(f"── 인식 테스트: '{screen}' 으로 판단 (누를 위치 {taps or '없음'}) ──")
        parts = []
        for name in self.vision.templates:
            ok, score, _pt = info[name]
            parts.append(f"{'●' if ok else '○'}{name} {score:.2f}")
        self.log(" / ".join(parts))
        self.log(f"게이지 135 노란 픽셀: {info['_yellow135']} (기준 {self.cfg['gauge_yellow_min_px']} 이상이면 달성)")
        path = save_capture(frame, "테스트")
        self.log(f"테스트 화면 저장: {path}")

    def on_close(self):
        if self.bot and self.bot.is_alive():
            if not messagebox.askyesno("종료", "자동 진행 중입니다. 멈추고 종료할까요?"):
                return
            self.bot.stop()
        unlock_device(self.locked_serial)
        self.root.destroy()

    # ---------- LD플레이어 고르기 (여러 개 쓸 때 창마다 하나씩) ----------
    AUTO_LABEL = "자동 (켜진 것 중 하나)"

    def profile_label(self, profile):
        return profile if profile else self.AUTO_LABEL

    def refresh_ld_list(self):
        """켜져 있는 LD플레이어 목록을 이름으로 보여줌"""
        choices = {self.AUTO_LABEL: (None, None)}
        try:
            adb = Adb(self.cfg.get("adb_path", ""))
            devices = adb.list_devices()
            titles = {r["index"]: r["title"] for r in adb.ld_instances()} if adb.ld_console() else {}
        except Exception:
            devices, titles = [], {}
        used = devices_in_use()
        for d in devices:
            idx = Adb.serial_index(d)
            name = titles.get(idx) or d
            label = name + ("  (다른 창에서 쓰는 중)" if d in used else "")
            choices[label] = (name, d)
        self.ld_choices = choices
        self.ld_box.configure(values=list(choices))

    def on_ld_selected(self):
        label = self.ld_var.get()
        name, serial = self.ld_choices.get(label, (None, None))
        if (name or None) == PROFILE[0] and (serial is None or serial == self.cfg.get("serial")):
            return
        if self.bot and self.bot.is_alive():
            messagebox.showinfo("LD플레이어 바꾸기", "자동 진행을 멈춘 뒤에 바꿀 수 있어요.", parent=self.root)
            self.ld_var.set(self.profile_label(PROFILE[0]))
            return
        if serial and serial in devices_in_use():
            messagebox.showinfo("LD플레이어 바꾸기", f"'{name}'은(는) 다른 매크로 창에서 쓰고 있어요.", parent=self.root)
            self.ld_var.set(self.profile_label(PROFILE[0]))
            return
        self.open_profile(name, serial)

    def open_profile(self, name, serial):
        """이 창을 그 LD플레이어 전용으로 다시 열기 (설정·로그·캡처가 LD플레이어마다 따로)"""
        save_config(self.cfg)
        unlock_device(self.locked_serial)
        self.dead = True
        if name:
            prof = _read_json(profile_path(name))
            prof["serial"] = serial
            with open(profile_path(name), "w", encoding="utf-8") as f:
                json.dump(prof, f, ensure_ascii=False, indent=2)
        for w in self.root.winfo_children():
            w.destroy()
        new = App(self.root, profile=name, vision=self.vision)
        new.log(f"이 창은 LD플레이어 '{name}' 전용이에요. 설정·로그·캡처가 따로 저장돼요." if name
                else "이 창은 켜진 LD플레이어 중 하나에 자동으로 연결해요.")
        new.connect()


def main():
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
