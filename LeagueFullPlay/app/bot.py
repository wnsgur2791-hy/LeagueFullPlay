"""리그 풀플레이 동작 로직

Brain: 화면 인식 결과를 보고 무엇을 누를지 결정 (ADB와 분리되어 있어 테스트 가능)
Bot:   ADB로 캡처 -> Brain 판단 -> 탭, 을 반복하는 작업 스레드
"""
import gc
import os
import threading
import time

import numpy as np
from datetime import datetime

import cv2

from adb_client import AdbError
from vision import Vision


class Brain:
    """화면 인식 결과 -> 누를 곳 결정.

    mode: 'full'(풀플레이) / 'highlight'(하이라이트) - 플레이 방식 선택 화면에서 고를 카드
    경기 화면 자체로 어느 방식인지 알 수 있어서, 경기 중에는 보이는 화면대로 처리함
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.games_done = 0
        self.sim_switches = 0
        self.last_action = {}
        self.kind = None           # 지금 경기 종류: 'full' / 'highlight' (빈 곳 탭 위치에 씀)
        self.quiet_until = 0.0     # 시즌 마무리 화면 동안 빈 곳 탭 멈춤
        self.ls_taps = 0           # 참가 리그 선택: 칸을 누른 횟수
        self.ls_swipes = 0         # 참가 리그 선택: 드래그 횟수
        self.rw_taps = 0           # 보상 선택: 카드를 누른 횟수
        self.finished = False      # 정상적으로 끝나서 멈춘 것 (숙제에서 다음으로 넘어감)
        self.reset_game()

    def reset_game(self):
        self.need_sim = False      # 시뮬레이션 전환 필요 (풀: 135 달성 / 하이라이트: 바로)
        self.sim_done = False      # 이번 경기에서 이미 시뮬레이션으로 전환함
        self.sim_seq_since = None  # 일시정지~확인 진행 중이면 시작 시각
        self.yellow_hits = 0
        self.menu_no_sim = 0       # 메뉴에서 '시뮬레이션 전환' 칸이 안 보인 연속 횟수

    def _ready(self, key, now, cooldown):
        if now - self.last_action.get(key, -1e9) >= cooldown:
            self.last_action[key] = now
            return True
        return False

    @staticmethod
    def _pt(info, name, fallback=None):
        ok, _score, pt = info[name]
        return pt if ok and pt else fallback

    def _neutral_point(self):
        if self.kind == "highlight":
            return self.cfg["neutral_tap_point_highlight"]
        return self.cfg["neutral_tap_point"]

    def step(self, info, now):
        """반환: (화면 이름, [탭할 좌표(정규화 기준)], [로그], 빈곳탭 좌표 또는 None, 'stop' 사유 또는 None)"""
        cfg = self.cfg
        taps, logs = [], []
        stop = None
        neutral_ok = True
        cd = cfg["action_cooldown_sec"]
        mode = cfg.get("mode", "full")

        # 시뮬레이션 전환 절차가 너무 오래 걸리면 처음부터 다시
        if self.sim_seq_since and now - self.sim_seq_since > cfg["sim_switch_timeout_sec"]:
            logs.append("시뮬레이션 전환이 완료되지 않아 다시 시도합니다.")
            self.sim_seq_since = None

        def has(name):
            return info[name][0]

        season = self._season_step(info, now, has, taps, logs)
        alert = has("alert_sim") or (has("alert_ok") and (has("menu_sim") or has("menu_continue")))
        if season:
            screen, stop = season
            neutral_ok = False
            self.quiet_until = now + 6
        elif alert:
            screen = "알림(시뮬레이션 전환)"
            # 우리가 전환하려던 경기면 확인 (이미 전환됐다고 기록돼 있어도 창이 떠 있으면 누름)
            if self.need_sim and self._ready("alert_ok", now, cd):
                taps.append(self._pt(info, "alert_ok", (507, 856)))
                if not self.sim_done:
                    self.sim_switches += 1
                self.sim_done = True
                self.sim_seq_since = None
                self.menu_no_sim = 0
                logs.append("시뮬레이션 전환 확인 → 경기 끝까지 자동 진행")
        elif has("coach_title"):
            screen = "코치의 조언"
            if self._ready("coach", now, cd):
                taps.append(self._pt(info, "coach_replace", (664, 312)))
                logs.append("투수 체력 저하 → 교체")
        elif has("menu_sim") or has("menu_continue"):
            screen = "일시정지 메뉴"
            if self.need_sim and not self.sim_done and has("menu_sim"):
                self.menu_no_sim = 0
                if self._ready("menu_sim", now, cd):
                    taps.append(self._pt(info, "menu_sim", (384, 954)))
                    if self.sim_seq_since is None:
                        self.sim_seq_since = now
                    logs.append("시뮬레이션 전환 선택")
            elif self.need_sim and not self.sim_done:
                # '시뮬레이션 전환' 칸이 안 보임: 알림창이 떠오르는 중일 수 있으니 기다림.
                # 여러 번 연속으로(약 3초) 안 보일 때만 '이미 전환된 경기'로 보고 계속 하기
                self.menu_no_sim += 1
                if self.menu_no_sim >= 8:
                    self.sim_done = True
                    self.sim_seq_since = None
                    if self._ready("menu_continue", now, cd):
                        taps.append(self._pt(info, "menu_continue", (541, 1149)))
                        logs.append("메뉴에 시뮬레이션 전환이 없어 이미 전환된 경기로 보고 계속 하기")
            elif self._ready("menu_continue", now, cd):
                taps.append(self._pt(info, "menu_continue", (541, 1149)))
                logs.append("일시정지 메뉴가 열려 있어 계속 하기")
        elif has("round_again"):
            screen = "라운드 결과"
            if self._ready("round_again", now, cfg["round_cooldown_sec"]):
                self.games_done += 1
                logs.append(f"경기 완료 ({self.games_done}경기째)")
                limit = int(cfg.get("max_games", 0) or 0)
                if limit and self.games_done >= limit:
                    stop = f"설정한 {limit}경기를 모두 진행했습니다."
                    self.finished = True
                else:
                    taps.append(self._pt(info, "round_again", (220, 1256)))
                    logs.append("한 번 더 하기")
                self.reset_game()
        elif has("mvp_title"):
            screen = "MVP·반복과제 보상"
            if self._ready("mvp_next", now, cd):
                taps.append(self._pt(info, "mvp_next", (384, 1274)))
        elif has("result_title"):
            screen = "경기 결과"
            if self._ready("result_next", now, cd):
                taps.append(self._pt(info, "result_next", (568, 1273)))
        elif has("select_title"):
            screen = "플레이 방식 선택"
            neutral_ok = False                       # 아래 '뒤로가기'가 눌리지 않게
            want = "highlight" if mode == "highlight" else "full"
            sel = info.get("_selected")
            if sel != want:
                if self._ready("select_card", now, cd):
                    card = self.cfg_card(want)
                    taps.append(card)
                    logs.append(f"{'하이라이트' if want == 'highlight' else '풀플레이'} 선택")
            elif self._ready("select_start", now, 3.0):
                taps.append(self._pt(info, "select_start", (384, 1142)))
                logs.append("START")
                self.reset_game()
                self.kind = want
        elif has("main_title"):
            screen = "리그 메인"
            neutral_ok = False
            if self._ready("main_playball", now, 3.0):
                taps.append(self._pt(info, "main_playball", (384, 1094)))
                logs.append("리그 메인 → PLAY BALL" if has("main_playball") else "리그 메인 → PLAY BALL/RESUME 자리 누름")
        elif has("hl_title") and has("hl_skip"):
            screen = "하이라이트 직접 플레이"
            self.kind = "highlight"
            if self._ready("hl_skip", now, cd):
                taps.append(self._pt(info, "hl_skip", (204, 1299)))
                logs.append("하이라이트 직접 플레이 → 건너 뛰기")
        elif has("hl_view"):
            screen = "하이라이트 진행"
            self.kind = "highlight"
            if not self.sim_done:
                if not self.need_sim:
                    self.need_sim = True
                    logs.append("하이라이트 경기 → 바로 시뮬레이션으로 전환합니다.")
                if has("hl_pause"):
                    self._try_pause(info, now, taps, logs, "hl_pause", None)
        elif has("catcher_lead"):
            screen = "투구"
            self.kind = "full"
            if self.need_sim and not self.sim_done:
                self._try_pause(info, now, taps, logs, "pause_btn", (736, 32))
            elif self._ready("catcher_lead", now, cfg["pitch_cooldown_sec"]):
                taps.append(self._pt(info, "catcher_lead", (642, 1085)))
        elif has("outs"):
            screen = "경기 진행"
            self.kind = "full"
            # 미션 게이지 135 체크 확인 (자동 타격 중에만 보임)
            if not self.need_sim and not self.sim_done and has("gauge_zero"):
                screen = "경기 진행(게이지 보임)"
                if info["_yellow135"] >= cfg["gauge_yellow_min_px"]:
                    self.yellow_hits += 1
                    if self.yellow_hits >= 2:
                        self.need_sim = True
                        logs.append("미션 게이지 135 달성 확인 → 시뮬레이션으로 전환합니다.")
                else:
                    self.yellow_hits = 0
            if self.need_sim and not self.sim_done:
                self._try_pause(info, now, taps, logs, "pause_btn", (736, 32))
            elif not self.sim_done:
                # 투구 직접 플레이가 꺼져 있으면 켜기
                off, on = info["pitch_off"], info["pitch_on"]
                if off[0] and off[1] > on[1] + 0.05 and self._ready("pitch_toggle", now, 4.0):
                    taps.append(off[2])
                    logs.append("투구가 OFF라서 ON으로 바꿉니다.")
        else:
            screen = "알 수 없음"

        # 일시정지 → 메뉴 → 알림 확인 중에는 빈 곳 탭을 멈춤 (바깥 탭으로 창이 닫히지 않게)
        if self.sim_seq_since and cfg["pause_neutral_tap_during_sim_switch"]:
            neutral_ok = False
        if now < self.quiet_until:               # 시즌 마무리 화면 사이(창이 바뀌는 중)에는 빈 곳 탭 안 함
            neutral_ok = False
        taps = [t for t in taps if t]
        return screen, taps, logs, (self._neutral_point() if neutral_ok else None), stop

    # ------------------------------------------------------------------ 시즌 마무리
    def _sp(self, name):
        return tuple(SEASON_POINTS[name])

    def _season_step(self, info, now, has, taps, logs):
        """144경기·포스트시즌이 끝난 뒤 화면들. 처리했으면 (화면 이름, 멈춤 사유), 아니면 None"""
        if "rd_header" not in info:
            return None
        cfg = self.cfg
        auto = (cfg.get("_live") or cfg).get("season_auto", True)
        off_stop = "시즌이 끝나서 멈췄어요. ('다음 시즌까지 자동 진행'이 꺼져 있어요)"
        if not auto:
            self.finished = True

        if has("al_skip"):
            if self._ready("al_skip", now, 2.5):
                taps.append(self._sp("alert_ok"))
                logs.append("리그 결과 화면 스킵 → 확인")
            return "알림(결과 화면 스킵)", None
        if has("al_reward"):
            if self._ready("al_reward", now, 2.5):
                taps.append(self._sp("alert_ok"))
                logs.append("보상 선택 → 확인")
            return "알림(보상 선택)", None
        if has("rw_title"):
            if not auto:
                return "리그 랭크 보상 선택", off_stop
            if info.get("_rw_ready"):
                if self._ready("rw_select", now, 3.0):
                    taps.append(self._sp("reward_select"))
                    logs.append("보상 선택 버튼")
                    self.rw_taps = 0
            elif self._ready("rw_card", now, 3.0):
                self.rw_taps += 1
                if self.rw_taps > 4:
                    return "리그 랭크 보상 선택", "보상 카드를 눌러도 선택되지 않아서 멈췄어요."
                taps.append(self._sp("reward_card"))
                logs.append("보상: 왼쪽 위 카드 선택")
            return "리그 랭크 보상 선택", None
        if has("ls_title"):
            if not auto:
                return "참가 리그 선택", off_stop
            return "참가 리그 선택", self._league_select(info, now, taps, logs)
        if has("ns_title"):
            if self._ready("ns", now, 3.0):
                taps.append(self._sp("new_season"))
                logs.append("NEW SEASON → 화면 터치")
                self.ls_taps = self.ls_swipes = 0
            return "새 시즌 시작", None
        if has("pw_title"):
            if self._ready("pw", now, 3.0):
                taps.append(self._sp("power_x"))
                logs.append("팀 전력 순위 → 닫기")
            return "팀 전력 순위", None
        if has("ss_end"):
            if self._ready("ss_end", now, 3.0):
                taps.append(self._pt(info, "ss_purple_ok", (384, 1191)))
                logs.append("리그 종료 → 확인")
            return "리그 종료", None
        if has("ss_skip") and has("ss_purple_ok"):
            if not auto:
                return "시리즈·시즌 결과", off_stop
            if self._ready("ss_skip", now, 3.0):
                taps.append(self._pt(info, "ss_skip", self._sp("skip")))
                logs.append("결과 화면 → 스킵")
            return "시리즈·시즌 결과", None
        if has("ss_pennant"):
            if self._ready("ss_pennant", now, 3.0):
                taps.append(self._pt(info, "ss_purple_ok", (384, 1136)))
                logs.append("페넌트레이스 종료 → 확인")
            return "페넌트레이스 종료", None
        if has("rd_header") and has("rd_ok") and not has("round_again"):
            if self._ready("rd_ok", now, self.cfg["round_cooldown_sec"]):
                self.games_done += 1
                logs.append(f"경기 완료 ({self.games_done}경기째) → 확인")
                self.reset_game()
                limit = int(cfg.get("max_games", 0) or 0)
                if limit and self.games_done >= limit:
                    self.finished = True
                    return "라운드 결과(확인)", f"설정한 {limit}경기를 모두 진행했습니다."
                taps.append(self._pt(info, "rd_ok", self._sp("rd_ok")))
            return "라운드 결과(확인)", None
        if has("main_playball") and has("lg_tabs") and not has("main_title"):
            if self._ready("main_playball", now, 3.0):
                taps.append(self._pt(info, "main_playball", self._sp("post_playball")))
                logs.append("포스트시즌 메인 → PLAY BALL")
            return "포스트시즌 메인", None
        if has("ss_purple_ok") and auto:
            # 처음 보는 결과·안내 화면 (탈락 등): 보라색 확인
            if self._ready("ss_purple", now, 4.0):
                taps.append(self._pt(info, "ss_purple_ok", (384, 1136)))
                logs.append("안내 화면 → 확인")
            return "안내 화면(확인)", None
        return None

    def _league_select(self, info, now, taps, logs):
        live = self.cfg.get("_live") or self.cfg
        want = live.get("season_league") or {"tier": "champions", "level": 1}
        tier, level = want.get("tier", "champions"), int(want.get("level", 1))
        name = f"{TIER_NAMES.get(tier, tier)} {level}"
        cols, sel = info.get("_ls_cols") or {}, info.get("_ls_sel") or []
        row_y = SEASON_ROWS[level - 1]
        if (tier, level) in sel:
            if self._ready("ls_ok", now, 3.0):
                taps.append(self._sp("league_ok"))
                logs.append(f"다음 시즌 리그 '{name}' 선택됨 → 확인")
            return None
        if tier in cols:
            cx = cols[tier]
            if cx < 100 or cx > 668:                 # 화면 가장자리: 가운데로 끌어옴
                if self._ready("ls_swipe", now, 2.5):
                    self.ls_swipes += 1
                    taps.append(("swipe", cx, 526, 384, 526))
                return self._ls_limit(name)
            if self._ready("ls_tap", now, 2.5):
                self.ls_taps += 1
                if self.ls_taps > 3:
                    return f"'{name}' 리그를 눌러도 선택되지 않아서 멈췄어요. (아직 열리지 않은 리그일 수 있어요)"
                taps.append((cx, row_y))
                logs.append(f"다음 시즌 리그 '{name}' 누름")
            return None
        # 원하는 리그가 안 보임: 보이는 리그와 순서를 비교해서 드래그
        order = SEASON_TIERS
        seen = [order.index(t) for t in cols if t in order]
        go_right = (not seen) or order.index(tier) > max(seen)
        if self._ready("ls_swipe", now, 2.5):
            self.ls_swipes += 1
            taps.append(("swipe", 600, 526, 200, 526) if go_right else ("swipe", 170, 526, 570, 526))
            logs.append(f"'{name}' 리그를 찾으려고 {'왼쪽' if go_right else '오른쪽'}으로 드래그")
        return self._ls_limit(name)

    def _ls_limit(self, name):
        if self.ls_swipes > 12:
            return f"참가 리그 선택 화면에서 '{name}' 리그를 찾지 못해서 멈췄어요."
        return None

    def cfg_card(self, want):
        cards = self.cfg.get("_select_cards") or {}
        if want in cards:
            return tuple(cards[want]["tap"])
        return (384, 556) if want == "highlight" else (607, 556)

    def _try_pause(self, info, now, taps, logs, name, fallback):
        if self.sim_seq_since is None and self._ready("pause", now, 3.0):
            ok, _s, pt = info[name]
            pt = pt if ok and pt else fallback
            if pt:
                taps.append(pt)
                self.sim_seq_since = now
                logs.append("일시정지")


class RcBrain:
    """랭킹챌린지 간편 매크로: 로비 → 연속 경기 → 결과 확인 → 갱신 → 반복 (선발 배치는 건드리지 않음)

    갱신 방식(kind): 'point' = 무료·포인트 갱신까지 / 'star' = 스타 갱신까지 전부
    멈추는 때
      · 포갱: 새 상대 목록인데 다음 갱신이 스타 → 이 5경기는 치르지 않고 남겨 둠
      · 스갱: 새 상대 목록인데 '금일 갱신 완료' → 이 5경기는 남겨 둠
      · 자정(날짜가 바뀜)이 되면: 진행 중인 연속 경기는 끝까지 보고, 로비로 오면 멈춤
    절대 누르지 않는 것: 포갱에서 스타 결제, [연속 경기 종료], 구매
    """
    KIND_NAME = {"free": "무료", "point": "포인트", "star": "스타", "done": "금일 갱신 완료"}

    def __init__(self, cfg, today=None):
        self.cfg = cfg
        self.today = today or datetime.now().date()
        self.kind = rc_kind_for(cfg, self.today)
        self.games_done = 0        # 끝낸 연속 경기 수 (화면의 '완료' 칸)
        self.sim_switches = 0      # 갱신 횟수 (화면의 두 번째 칸)
        self.last_action = {}
        self.series_since = None   # 연속 경기 진행 시작 시각
        self.last_thumb = None     # 화면이 멈춰 있는지 비교용
        self.still_since = None    # 화면이 그대로인 채로 지난 시각
        self.after_series = None   # 결과 확인을 누른 시각 (승급 화면 등 넘기기)
        self.after_taps = 0
        self.started_logged = False
        self.last_free_tap = None
        self.popup_seen = None     # (처음 본 시각, 판단) - 즉시 갱신 창
        self.lobby_seen = None     # (처음 본 시각, (갱신 종류, 5줄 상태)) - 로비
        self.go_grey_since = None  # 연속 경기 창의 [경기 진행]이 회색으로 보이기 시작한 시각
        self.finished = False      # 정상적으로 끝나서 멈춘 것 (숙제에서 다음으로 넘어감)
        self.sunday = self.today.weekday() == 6   # 일요일: 갱신을 못 해도 남은 5경기까지 진행

    _ready = Brain._ready

    def _p(self, name):
        return tuple(RC_POINTS[name])

    def step(self, info, now, today=None):
        cfg = self.cfg
        taps, logs = [], []
        stop = None
        if not self.started_logged:
            self.started_logged = True
            logs.append(f"랭챌 매크로: {'스갱(스타 갱신까지)' if self.kind == 'star' else '포갱(포인트 갱신까지)'}")
        midnight = (today or datetime.now().date()) != self.today

        def has(name):
            return info.get(name, (False,))[0]

        if not has("rc_cont_popup"):
            self.go_grey_since = None
        if not has("rc_refresh_popup"):
            self.popup_seen = None
        if not has("rc_lobby"):
            self.lobby_seen = None
        if has("rc_refresh_popup"):
            screen = "즉시 갱신 창"
            pk = info.get("_rc_popup_kind") or "point"
            # 창이 떠오르는 중에는 스타 아이콘이 흐려서 포인트로 보일 수 있음 → 같은 판단이 1초 이상 유지될 때만 결제
            if self.popup_seen is None or self.popup_seen[1] != pk:
                self.popup_seen = (now, pk)
            settled = now - self.popup_seen[0] >= 1.0
            if pk == "star" and self.kind != "star":
                settled = True                   # 스타가 한 번이라도 보이면 바로 닫기
            if not settled:
                pass
            elif midnight or (pk == "star" and self.kind != "star"):
                if self._ready("rc_close", now, 3.0):
                    taps.append(self._p("refresh_close"))
                    self.finished = True
                    stop = ("자정이 되어 갱신하지 않고 멈췄어요." if midnight else
                            "즉시 갱신 창에 스타가 표시돼서 누르지 않고 멈췄어요. (포갱 모드)")
            elif self._ready("rc_pay", now, 4.0):
                taps.append(self._p("refresh_pay"))
                if self.last_free_tap and now - self.last_free_tap < 15:
                    logs.append(f"(무료 갱신으로 보였는데 결제 창이 떴어요) {self.KIND_NAME[pk]} 갱신 결제")
                else:
                    self.sim_switches += 1
                    logs.append(f"{self.KIND_NAME[pk]} 갱신 결제 ({self.sim_switches}번째 갱신)")
                self.last_free_tap = None
        elif has("rc_series_result"):
            screen = "연속 경기 결과"
            if self._ready("rc_ok", now, 3.0):
                taps.append(self._p("series_ok"))
                if self.series_since is not None:
                    self.games_done += 1
                    logs.append(f"연속 경기 끝 ({(now - self.series_since) / 60:.1f}분) → 확인 "
                                f"({self.games_done}번째)")
                self.series_since = None
                self.after_series = now
                self.after_taps = 0
        elif has("rc_cont_popup"):
            screen = "연속 경기 창"
            if info.get("_rc_go_blue") is False:
                # 창이 떠오르는 중이면 버튼이 아직 파랗지 않음 → 파래질 때까지 기다림 (8초 넘게 회색이면 멈춤)
                if self.go_grey_since is None:
                    self.go_grey_since = now
                elif now - self.go_grey_since > 8:
                    stop = "연속 경기 창의 [경기 진행] 버튼이 8초 넘게 눌리지 않는 상태라 멈췄어요."
            else:
                self.go_grey_since = None
                if self._ready("rc_go", now, 4.0):
                    taps.append(self._p("cont_go"))
                    self.series_since = now
                    logs.append("경기 진행 → 연속 경기 진행 중 (보통 5분)")
        elif has("rc_lobby"):
            screen = "랭챌 로비"
            self.after_series = None
            rows = info.get("_rc_rows") or [False] * 5
            kind = info.get("_rc_kind") or "free"
            all_played, none_played = all(rows), not any(rows)
            blocked = kind == "done" or (kind == "star" and self.kind != "star")
            limit = int(cfg.get("max_games", 0) or 0)
            # 로비가 막 뜬 순간(연출·갱신 직후)에는 버튼이 어둡게 보여 '금일 갱신 완료'로 잘못 읽힐 수 있음
            # → 같은 판단(갱신 종류 + 5줄 상태)이 3초 이상 그대로일 때만 갱신하거나 멈춤
            sig = (kind, tuple(rows))
            if self.lobby_seen is None or self.lobby_seen[1] != sig:
                if self.lobby_seen is not None and self.lobby_seen[1][0] != kind:
                    logs.append(f"(갱신 버튼이 '{self.KIND_NAME[self.lobby_seen[1][0]]}' → "
                                f"'{self.KIND_NAME[kind]}'(으)로 바뀌어 보여서 잠깐 기다려요)")
                self.lobby_seen = (now, sig)
            settled = now - self.lobby_seen[0] >= cfg.get("rc_settle_sec", 3.0)
            if not settled and not midnight:
                pass
            elif midnight:
                stop = "자정이 되어 멈췄어요."
            elif limit and self.games_done >= limit:
                stop = f"설정한 연속 경기 {limit}번을 모두 진행했어요."
            elif not all_played:
                if none_played and blocked and not self.sunday:
                    stop = ("오늘 갱신을 모두 써서(금일 갱신 완료) 지금 5경기는 남겨 두고 멈췄어요."
                            if kind == "done" else
                            "다음 갱신이 스타라서 지금 5경기는 남겨 두고 멈췄어요. (포갱 모드)")
                elif self._ready("rc_cont", now, 5.0):
                    taps.append(self._p("cont_btn"))
                    extra = " (일요일이라 갱신 못 해도 진행)" if none_played and blocked else ""
                    logs.append(f"남은 경기 {rows.count(False)}개 → 연속 경기{extra}")
            else:
                if kind == "done":
                    stop = "오늘 갱신을 모두 썼어요 (금일 갱신 완료)."
                elif kind == "star" and self.kind != "star":
                    stop = "다음 갱신이 스타라서 멈췄어요. (포갱 모드)"
                elif self._ready("rc_refresh", now, 6.0):
                    taps.append(self._p("refresh_btn"))
                    if kind == "free":
                        self.sim_switches += 1
                        self.last_free_tap = now
                        logs.append(f"5경기 완료 → 무료 갱신 ({self.sim_switches}번째 갱신)")
                    else:
                        logs.append(f"5경기 완료 → {self.KIND_NAME[kind]} 갱신 버튼")
        else:
            if self.series_since is not None:
                screen = "연속 경기 진행 중"
                # 연속 경기 도중 승급 창 등이 떠서 화면이 20초 넘게 그대로면 가운데를 눌러 넘김
                thumb = info.get("_thumb")
                if thumb is not None and self.last_thumb is not None and \
                        float(np.abs(thumb - self.last_thumb).mean()) < 2.0:
                    if self.still_since is None:
                        self.still_since = now
                else:
                    self.still_since = None
                self.last_thumb = thumb
                if self.still_since is not None and now - self.still_since >= cfg.get("rc_still_sec", 20) \
                        and self._ready("rc_still", now, 6.0):
                    taps.append(self._p("center"))
                    logs.append("연속 경기 중 화면이 20초 넘게 그대로라서 가운데를 눌러 넘겨요 (승급 창일 수 있어요)")
                if now - self.series_since > cfg.get("rc_series_timeout_sec", 900):
                    stop = "연속 경기가 15분 안에 끝나지 않아서 멈췄어요."
            elif self.after_series is not None and now - self.after_series < 30:
                screen = "연속 경기 뒤 화면"
                # 승급 화면 등: 화면 가운데를 눌러 넘김 (랭챌분석기와 같은 방식)
                if self.after_taps < 5 and self._ready("rc_center", now, 3.0):
                    taps.append(self._p("center"))
                    self.after_taps += 1
                    logs.append("로비가 아닌 화면 → 화면 가운데를 눌러 넘겨요 (승급 화면일 수 있어요)")
            else:
                # 연속 경기 도중에 시작한 경우 등: 진행 중인 연속 경기로 보고 기다림 (최대 15분)
                self.series_since = now
                screen = "연속 경기 진행 중"
                logs.append("로비가 아닌 화면 → 진행 중인 연속 경기로 보고 기다려요")
        if stop and screen == "랭챌 로비":
            self.finished = True                 # 로비에서 멈춘 건 모두 정상 종료 (갱신 소진·자정·횟수)
        # 랭챌은 연속 경기 중 [연속 경기 종료]가 눌리면 안 돼서 빈 곳 탭을 하지 않음
        return screen, taps, logs, None, stop


class TnBrain:
    """토너먼트 이벤트 매크로 (16강 → 8강 → 4강 → 결승이 한 바퀴)

    메인 [PLAY BALL] → 플레이 방식 '빠른 진행' 확인 → [START] → (자동 진행)
    → 경기 결과 [다음] → 보상 화면 왼쪽 [N강전 진행] (결승 뒤에는 가운데 [확인])
    → '토너먼트 우승!' 화면 탭 → [다음 화면으로] → 다시 메인
    games_done = 끝낸 경기 수, sim_switches = 끝낸 바퀴 수. 최대 횟수는 바퀴 기준
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.games_done = 0
        self.sim_switches = 0
        self.last_action = {}
        self.waiting_since = None
        self.started_logged = False
        self.lap_counted = False

    _ready = Brain._ready

    def _p(self, name):
        return tuple(TN_POINTS[name])

    def step(self, info, now):
        cfg = self.cfg
        taps, logs = [], []
        stop = None
        cd = cfg["action_cooldown_sec"]
        if not self.started_logged:
            self.started_logged = True
            logs.append("토너먼트 매크로 시작 (빠른 진행으로 16강 → 결승 반복)")

        def has(name):
            return info.get(name, (False,))[0]

        known = True
        if has("select_title"):
            screen = "플레이 방식 선택"
            if not info.get("_tn_quick"):
                if self._ready("tn_card", now, cd):
                    taps.append(self._p("quick_card"))
                    logs.append("빠른 진행 선택")
            elif self._ready("tn_start", now, 4.0):
                taps.append(self._p("start"))
                logs.append("START (빠른 진행)")
        elif has("tn_rewards"):
            screen = "보상 화면"
            if info.get("_tn_final"):
                if self._ready("tn_final", now, 3.0):
                    taps.append(self._p("final_ok"))
                    if not self.lap_counted:
                        self.lap_counted = True
                        self.sim_switches += 1
                        logs.append(f"결승 끝 → 확인 ({self.sim_switches}바퀴 완료)")
            elif self._ready("tn_next", now, 3.0):
                taps.append(self._p("next_round"))
                logs.append("다음 라운드 진행")
        elif has("result_title"):
            screen = "경기 결과"
            if self._ready("tn_result", now, 3.0):
                taps.append(self._p("result_next"))
                if self._ready("tn_count_game", now, 15.0):
                    self.games_done += 1
                    logs.append(f"경기 끝 ({self.games_done}경기째) → 다음")
        elif has("tn_win"):
            screen = "토너먼트 우승"
            if self._ready("tn_win", now, 3.0):
                taps.append(self._p("win_tap"))
                logs.append("토너먼트 우승! → 화면 터치")
        elif has("tn_done"):
            screen = "토너먼트 완료"
            if self._ready("tn_done", now, 3.0):
                taps.append(self._p("done"))
                logs.append("다음 화면으로")
        elif has("tn_playball"):
            screen = "토너먼트 메인"
            limit = int(cfg.get("max_games", 0) or 0)
            if limit and self.sim_switches >= limit:
                stop = f"설정한 {limit}바퀴를 모두 진행했어요."
            elif self._ready("tn_play", now, 4.0):
                taps.append(self._p("playball"))
                self.lap_counted = False          # 새 바퀴 시작
                logs.append("PLAY BALL")
        else:
            known = False
            screen = "진행 중(기다림)"
        if known:
            self.waiting_since = None
        else:
            # 빠른 진행 중이거나 로딩: 기다림. 너무 오래 그대로면 멈춤 (볼 부족 같은 새 창일 수 있음)
            if self.waiting_since is None:
                self.waiting_since = now
            elif now - self.waiting_since > cfg.get("tn_wait_timeout_sec", 300):
                stop = "5분 동안 아는 화면이 나오지 않아 멈췄어요. (볼 부족·새 팝업일 수 있어요)"
        return screen, [t for t in taps if t], logs, None, stop


SEASON_POINTS = {}
SEASON_ROWS = [356, 526, 696]
SEASON_TIERS = ["beginner", "amateur", "expert", "master", "major", "allstar", "challenger", "worldclass", "champions"]
TIER_NAMES = {"beginner": "비기너", "amateur": "아마추어", "expert": "익스퍼트", "master": "마스터",
              "major": "메이저", "allstar": "올스타", "challenger": "챌린저", "worldclass": "월드 클래스",
              "champions": "챔피언스"}
TN_POINTS = {}
RC_POINTS = {}
WEEK = ["월", "화", "수", "목", "금", "토", "일"]


def rc_kind_for(cfg, day):
    """모드와 요일로 오늘의 갱신 방식 ('point' / 'star')"""
    mode = cfg.get("mode")
    if mode == "rc_star":
        return "star"
    if mode == "rc_custom":
        week = cfg.get("rc_week") or ["point"] * 7
        return "star" if week[day.weekday()] == "star" else "point"
    return "point"


HW_POINTS = {}


def _hp(name):
    return tuple(HW_POINTS[name])


class HrBrain:
    """홈런레이스: 로비 → (출전선수 없으면 등록) → PLAY HOMERUN RACE → 레이스(가운데 대충 탭)
    → (홈런 목록 확인) → 결과: 횟수가 남으면 재도전, 다 하면 확인 → 로비에서 끝"""
    groups = ("hr_", "nav_back")

    def __init__(self, cfg):
        self.cfg = cfg
        self.games_done = 0
        self.sim_switches = 0
        self.last_action = {}
        self.finished = False
        self.closing = False       # 횟수를 다 채워 [확인]을 누름 → 로비가 보이면 끝
        self.racing_since = None   # PLAY/재도전을 누른 시각
        self.result_counted = False
        self.reg_taps = 0

    _ready = Brain._ready

    def want(self, name):
        return name.startswith(self.groups)

    def step(self, info, now):
        taps, logs, stop, neutral = [], [], None, None
        limit = int(self.cfg.get("max_games", 0) or 0)

        def has(n):
            return info.get(n, (False,))[0]

        def pt(n, fb):
            ok, _s, p = info.get(n, (False, 0, None))
            return p if ok and p else _hp(fb)

        if not has("hr_result"):
            self.result_counted = False
        if has("hr_result") and (has("hr_ok") or has("hr_retry")):
            screen = "홈런레이스 결과"
            self.racing_since = None
            if not self.result_counted:
                self.result_counted = True
                self.games_done += 1
                logs.append(f"홈런레이스 {self.games_done}경기 끝")
            if limit and self.games_done >= limit:
                self.closing = True
                if self._ready("hr_ok", now, 3.0):
                    taps.append(pt("hr_ok", "hr_list_ok"))
                    logs.append("정한 횟수를 다 해서 확인 → 로비로")
            elif self._ready("hr_retry", now, 3.0) and has("hr_retry"):
                taps.append(pt("hr_retry", "hr_list_ok"))
                logs.append("재도전")
                self.racing_since = now
                self.result_counted = True
        elif has("hr_detail"):
            screen = "홈런 기록"
            if self._ready("hr_detail", now, 3.0):
                taps.append(_hp("hr_list_ok"))
                logs.append("홈런 기록 → 확인")
        elif has("hr_reg"):
            screen = "선수 등록"
            if has("hr_reg_sel"):
                if self._ready("hr_reg_ok", now, 3.0):
                    taps.append(_hp("hr_reg_ok"))
                    logs.append("선수 등록 → 확인")
            elif self._ready("hr_player", now, 3.0):
                self.reg_taps += 1
                if self.reg_taps > 4:
                    stop = "선수 등록 화면에서 선수를 골라도 선택되지 않아서 멈췄어요."
                else:
                    taps.append(_hp("hr_player"))
                    logs.append("출전선수: 맨 왼쪽 위 선수 선택")
        elif has("hr_play"):
            screen = "홈런레이스 로비"
            self.racing_since = None
            if self.closing or (limit and self.games_done >= limit):
                self.finished = True
                stop = f"홈런레이스 {self.games_done}경기를 모두 진행했어요."
            elif has("hr_plus"):
                if self._ready("hr_plus", now, 3.0):
                    taps.append(_hp("hr_plus"))
                    logs.append("출전선수가 비어 있어서 + 누름")
            elif self._ready("hr_play", now, 4.0):
                taps.append(pt("hr_play", "hr_play"))
                logs.append("PLAY HOMERUN RACE")
                self.racing_since = now
                self.reg_taps = 0
        elif has("hr_score"):
            screen = "홈런레이스 진행 중"
            if self.racing_since is None:
                self.racing_since = now
            neutral = _hp("hr_center")
        elif self.racing_since is not None and now - self.racing_since < 600:
            screen = "홈런레이스 진행 중(로딩)"
            neutral = _hp("hr_center")
        else:
            screen = "알 수 없음"
        return screen, taps, logs, neutral, stop


class SpBrain:
    """스페셜매치(요일 경기): 목록 맨 위 경기 → 난이도 LV.1(◀로 맞춤) → START → 랜덤픽, 슬라이더 왼쪽 끝,
    직접 플레이 끔 → START → 시뮬레이션 → 결과 [다음] → REWARDS: 남으면 한 번 더 하기, 다 하면 확인"""
    groups = ("sp_",)

    def __init__(self, cfg):
        self.cfg = cfg
        self.games_done = 0
        self.sim_switches = 0
        self.last_action = {}
        self.finished = False
        self.closing = False
        self.playing_since = None
        self.reward_counted = False
        self.arrows = 0
        self.fix_taps = 0
        self.lv1_since = None

    _ready = Brain._ready

    def want(self, name):
        return name.startswith(self.groups) or name in ("result_title", "result_next", "select_title")

    def step(self, info, now):
        taps, logs, stop, neutral = [], [], None, None
        limit = int(self.cfg.get("max_games", 0) or 0)
        sp = info.get("_sp") or {}

        def has(n):
            return info.get(n, (False,))[0]

        if not has("sp_rewards"):
            self.reward_counted = False
        if not sp.get("lv1"):
            self.lv1_since = None
        if has("sp_rewards"):
            screen = "스페셜매치 보상"
            self.playing_since = None
            if not self.reward_counted:
                self.reward_counted = True
                self.games_done += 1
                logs.append(f"스페셜매치 {self.games_done}경기 끝")
            if limit and self.games_done >= limit:
                self.closing = True
                if self._ready("sp_ok", now, 3.0):
                    taps.append(_hp("sp_ok"))
                    logs.append("정한 횟수를 다 해서 확인")
            elif self._ready("sp_again", now, 3.0):
                taps.append(_hp("sp_again"))
                logs.append("한 번 더 하기")
                self.playing_since = now
        elif has("result_title") and has("result_next"):
            screen = "경기 결과"
            if self._ready("sp_next", now, 3.0):
                ok, _s, p = info["result_next"]
                taps.append(p or (568, 1273))
        elif has("sp_random") or has("select_title"):
            screen = "SELECT TYPE (랜덤픽)"
            if not sp.get("random_sel"):
                if self._ready("sp_random", now, 2.5):
                    taps.append(_hp("sp_random"))
                    logs.append("랜덤픽 플레이 선택")
            elif sp.get("direct_on"):
                if self._ready("sp_direct", now, 2.5):
                    self.fix_taps += 1
                    taps.append(_hp("sp_direct"))
                    logs.append("직접 플레이가 켜져 있어서 끔")
            elif (sp.get("slider_px") or 0) > 300:
                if self._ready("sp_slider", now, 2.5):
                    self.fix_taps += 1
                    x = (sp.get("slider_x") or 640) + 8
                    y = HW_SLIDER_Y[0]
                    taps.append(("swipe", x, y, 60, y))
                    logs.append("볼 소모 슬라이더를 왼쪽 끝으로")
            elif self._ready("sp_start2", now, 4.0):
                taps.append(_hp("sp_start2"))
                logs.append("START (랜덤픽, 볼 최소, 직접 플레이 끔)")
                self.playing_since = now
                self.fix_taps = 0
            if self.fix_taps > 8:
                stop = "랜덤픽 설정(직접 플레이·슬라이더)이 바뀌지 않아서 멈췄어요."
        elif has("sp_tabs") and has("sp_start"):
            screen = "스페셜매치 난이도"
            self.playing_since = None
            if self.closing or (limit and self.games_done >= limit):
                self.finished = True
                stop = f"스페셜매치 {self.games_done}경기를 모두 진행했어요."
            elif sp.get("lv1"):
                if self.lv1_since is None:
                    self.lv1_since = now           # 카드가 넘어가는 중일 수 있어서 1초 그대로인지 확인
                elif now - self.lv1_since >= 1.0 and self._ready("sp_start", now, 3.0):
                    taps.append(_hp("sp_start"))
                    logs.append("난이도 LV.1 → START")
                    self.arrows = 0
            elif self._ready("sp_left", now, 1.5):
                self.arrows += 1
                if self.arrows > 12:
                    stop = "난이도를 LV.1로 맞추지 못해서 멈췄어요."
                else:
                    taps.append(_hp("sp_left"))
        elif has("sp_tabs"):
            screen = "스페셜매치 목록"
            if self.closing:
                self.finished = True
                stop = f"스페셜매치 {self.games_done}경기를 모두 진행했어요."
            elif self._ready("sp_top", now, 3.0):
                taps.append(_hp("sp_top"))
                logs.append("맨 위 요일 경기 선택")
        elif self.playing_since is not None and now - self.playing_since < 1200:
            screen = "스페셜매치 경기 진행 중"
            neutral = self.cfg["neutral_tap_point"]
        else:
            screen = "알 수 없음"
        return screen, taps, logs, neutral, stop


HW_SLIDER_Y = [964]
HW_ORDER = [("league", "리그"), ("rc", "랭챌"), ("hr", "홈런레이스"), ("sp", "스페셜매치")]


class HwBrain:
    """숙제: 체크한 것만 리그 → 랭챌 → 홈런레이스 → 스페셜매치 순서로. 하나 끝날 때마다 홈으로 나왔다가 다음 것"""

    def __init__(self, cfg, single=None):
        self.cfg = cfg
        hw = cfg.get("hw") or {}
        self.single = single is not None        # 매크로 탭의 모드 하나 (홈에서 시작해도 들어가게 감싼 것)
        if self.single:
            key, sub = single
            self.tasks = [(key, dict(HW_ORDER)[key])]
        else:
            self.tasks = [(k, name) for k, name in HW_ORDER if (hw.get(k) or {}).get("on")]
        # 숙제가 끝난 뒤 이어서 돌릴 매크로 (매크로 탭의 설정·최대 횟수 그대로)
        self.task_opts = {}
        after = cfg.get("hw_after") or {}
        maxes = cfg.get("max_by") or {}
        if not self.single:
            for k, mk, name in (("league", "league", "리그"), ("hr", "homerun", "홈런레이스")):
                if after.get(k):
                    self.task_opts[len(self.tasks)] = {"n": int(maxes.get(mk, 0) or 0),
                                                       "style": cfg.get("league_style") or "full"}
                    self.tasks.append((k, f"{name}(이어서)"))
        self.idx = 0
        self.phase = "goto"
        self.sub = None
        self.last_action = {}
        self.finished = False
        self.done_counts = {}
        self.sub_key = None
        self.nav_wait = 0.0        # 화면을 바꾸는 탭 뒤에는 잠깐 기다림 (전환 중 화면을 잘못 보지 않게)
        self.back_seen = None      # 뒤로가기가 처음 보인 시각 (2초 그대로일 때만 누름)
        self.home_in_run = None    # 진행 중에 홈 화면이 보인 시각
        self.entered, self.entered_until = None, 0.0   # 방금 모드 카드를 누른 모드
        if self.single:
            # 바로 그 모드로 시작 (로비·경기 중이면 그대로, 홈 화면이 3초 보이면 들어감)
            self.sub, self.sub_key, self.phase = single[1], 0, "run"

    _ready = Brain._ready

    @property
    def games_done(self):
        return self.sub.games_done if self.sub else 0

    @property
    def progress(self):
        """숙제 전체 진행을 한 줄로: 랭챌 ✔ → 홈런레이스 진행 중 (3/5) → 스페셜매치 대기"""
        if self.single:
            return ""
        hw = self.cfg.get("hw") or {}
        parts = []
        for i, (key, name) in enumerate(self.tasks):
            if i < self.idx:
                parts.append(f"{name} ✔")
            elif i > self.idx:
                parts.append(f"{name} 대기")
            else:
                n = (self.task_opts.get(i) or {}).get("n", (hw.get(key) or {}).get("n", 0))
                done = self.sub.games_done if self.sub else 0
                if self.phase == "leave":
                    parts.append(f"{name} ✔ (홈으로 나가는 중)")
                elif self.phase == "goto" and self.sub is None:
                    parts.append(f"{name} 들어가는 중")
                elif key == "rc":
                    parts.append(f"{name} 진행 중 (연속 경기 {done}번)")
                else:
                    parts.append(f"{name} 진행 중 ({done}/{n if n else '무제한'})")
        return "숙제: " + " → ".join(parts)

    @property
    def sim_switches(self):
        return self.sub.sim_switches if self.sub else 0

    def want(self, name):
        if self.phase == "run" and self.sub is not None:
            if name in ("nav_home", "nav_ad", "nav_mode"):
                return True
            w = getattr(self.sub, "want", None)
            return w(name) if w else not name.startswith(("hr_", "sp_", "nav_"))
        return True

    def _make_sub(self, key):
        hw = self.cfg.get("hw") or {}
        n = int((hw.get(key) or {}).get("n", 0) or 0)
        opts = self.task_opts.get(self.idx)
        if opts:
            n = opts["n"]
        if key == "league":
            mode = (opts or {}).get("style") or (hw.get("league") or {}).get("style") or "full"
            return Brain(dict(self.cfg, mode=mode, max_games=n))
        if key == "rc":
            return RcBrain(dict(self.cfg, mode="rc_custom", max_games=0))
        if key == "hr":
            return HrBrain(dict(self.cfg, max_games=n))
        return SpBrain(dict(self.cfg, max_games=n))

    @staticmethod
    def _in_lobby(key, has, info=None, just_entered=False):
        if key == "league":
            if has("main_title") or has("select_title") or (has("lg_tabs") and has("main_playball")):
                return True
            if just_entered and info:
                # 리그 카드를 누른 직후: 시즌 마무리(페넌트레이스 종료 등)나 경기 화면이 바로 뜨는 경우
                return any(v[0] for k, v in info.items() if not k.startswith("_") and isinstance(v, tuple)
                           and not k.startswith(("rc_", "tn_", "hr_", "sp_", "nav_", "hd_")))
        if key == "rc":
            return has("rc_lobby")
        if key == "hr":
            return has("hr_play")
        return has("sp_tabs")

    def step(self, info, now):
        taps, logs, stop, neutral = [], [], None, None

        def has(n):
            return info.get(n, (False,))[0]

        if not self.tasks:
            return "숙제", [], [], None, "숙제에서 체크한 항목이 없어요."
        if self.idx >= len(self.tasks):
            self.finished = True
            return "홈", [], ["숙제를 모두 끝냈어요!"], None, "숙제를 모두 끝냈어요."
        key, name = self.tasks[self.idx]
        tag = "" if self.single else f"[숙제 {self.idx + 1}/{len(self.tasks)} {name}] "

        if has("nav_ad"):
            # 홈 화면 광고창: [오늘은 그만보기]
            if self._ready("ad", now, 3.0):
                taps.append(_hp("ad_close"))
                logs.append(f"{tag}홈 광고창 → 오늘은 그만보기")
            self.home_in_run = None
            return tag + "홈 광고창", taps, logs, None, None

        if self.phase == "run":
            if has("nav_mode"):
                # 플레이 볼을 누른 모드 선택 화면에서 시작한 경우 등: 바로 그 모드 카드를 누르러 감
                self.phase = "goto"
                self.home_in_run = None
                return self.step(info, now)
            if has("nav_home"):
                # 진행 중인데 홈 화면 → 3초 그대로면 다시 그 모드로 들어감 (하던 횟수는 이어서)
                if self.home_in_run is None:
                    self.home_in_run = now
                elif now - self.home_in_run >= 3:
                    self.phase = "goto"
                    self.home_in_run = None
                    return tag + "홈", [], [f"{tag}홈 화면이라서 {name}(으)로 들어가요"], None, None
                return tag + "홈(확인 중)", [], [], None, None
            self.home_in_run = None
            screen, taps, logs, neutral, stop = self.sub.step(info, now)
            if stop and self.single:
                self.finished = getattr(self.sub, "finished", False)
                return tag + screen, taps, logs, neutral, stop
            if stop:
                if getattr(self.sub, "finished", False):
                    logs.append(f"{tag}끝: {stop} → 홈으로 나가요")
                    stop = None
                    neutral = None
                    self.phase = "leave"
                    self.last_action.pop("back", None)
                else:
                    stop = f"{tag}{stop}"
            return tag + screen, taps, logs, neutral, stop

        if self.phase == "goto":
            if not has("nav_back"):
                self.back_seen = None
            if self._in_lobby(key, has, info, self.entered == key and now < self.entered_until):
                if self.sub is None or self.sub_key != self.idx:
                    self.sub = self._make_sub(key)
                    self.sub_key = self.idx
                    logs.append(f"{tag}시작")
                else:
                    logs.append(f"{tag}다시 시작 (하던 것 이어서)")
                    if hasattr(self.sub, "lobby_seen"):
                        self.sub.lobby_seen = None     # 랭챌 로비는 다시 3초 지켜본 뒤 판단
                self.phase = "run"
                self.nav_wait = 0.0
                screen, t2, l2, neutral, st = self.sub.step(info, now)
                return tag + screen, t2, logs + l2, neutral, (f"{tag}{st}" if st and not self.sub.finished else None)
            if has("nav_mode"):
                if self._ready("card", now, 4.0):
                    taps.append(_hp("card_" + key))
                    logs.append(f"{tag}모드 선택 → {name}")
                    self.nav_wait = now + 10       # 로비가 뜰 때까지 (중간에 홈처럼 보이는 화면이 지나감)
                    self.entered, self.entered_until = key, now + 30
                return tag + "모드 선택", taps, logs, None, None
            if now < self.nav_wait:
                return tag + f"{name} 들어가는 중", [], [], None, None
            if has("nav_home"):
                if self._ready("home", now, 4.0):
                    taps.append(_hp("home_playball"))
                    logs.append(f"{tag}홈 → 플레이 볼")
                    self.nav_wait = now + 3
                return tag + "홈", taps, logs, None, None
            if has("nav_back"):
                if self.back_seen is None:
                    self.back_seen = now
                elif now - self.back_seen >= 2.5 and self._ready("back", now, 4.0):
                    taps.append(_hp("back"))
                    logs.append(f"{tag}다른 로비라서 뒤로가기")
                    self.nav_wait = now + 3
                    self.back_seen = None
                return tag + "이동 중", taps, logs, None, None
            return tag + "알 수 없음", [], [], None, None

        # leave: 홈으로 나가기
        if has("nav_home"):
            self.idx += 1
            self.phase = "goto"
            self.sub = None
            self.sub_key = None
            self.nav_wait = 0.0
            if self.idx >= len(self.tasks):
                self.finished = True
                return "홈", [], ["숙제를 모두 끝냈어요!"], None, "숙제를 모두 끝냈어요."
            return tag + "홈", [], [f"다음 숙제: {self.tasks[self.idx][1]}"], None, None
        if has("nav_mode"):
            if self._ready("mode_x", now, 3.0):
                taps.append(_hp("mode_x"))
            return tag + "모드 선택(닫기)", taps, logs, None, None
        if has("hr_result") and has("hr_ok"):
            if self._ready("leave_ok", now, 3.0):
                taps.append(info["hr_ok"][2] or _hp("hr_list_ok"))
            return tag + "홈런레이스 결과", taps, logs, None, None
        if has("hr_detail"):
            if self._ready("leave_ok", now, 3.0):
                taps.append(_hp("hr_list_ok"))
            return tag + "홈런 기록", taps, logs, None, None
        if has("sp_rewards"):
            if self._ready("leave_ok", now, 3.0):
                taps.append(_hp("sp_ok"))
            return tag + "스페셜매치 보상", taps, logs, None, None
        if has("round_again") or (has("rd_header") and has("rd_ok")):
            if self._ready("leave_ok", now, 3.0):
                taps.append(info["rd_ok"][2] or (547, 1256))
                logs.append(f"{tag}라운드 결과 → 확인")
            return tag + "라운드 결과", taps, logs, None, None
        if has("nav_back"):
            if self._ready("back", now, 3.0):
                taps.append(_hp("back"))
                logs.append(f"{tag}뒤로가기")
            return tag + "홈으로 나가는 중", taps, logs, None, None
        return tag + "알 수 없음", [], [], None, None


def make_brain(cfg, vision=None):
    if vision is not None and vision.rc:
        RC_POINTS.update(vision.rc.get("points", {}))
    if vision is not None and vision.tn:
        TN_POINTS.update(vision.tn.get("points", {}))
    if vision is not None and vision.season:
        SEASON_POINTS.update(vision.season.get("points", {}))
        SEASON_ROWS[:] = vision.season.get("rows", SEASON_ROWS)
    if vision is not None and vision.hw:
        HW_POINTS.update(vision.hw.get("points", {}))
        HW_SLIDER_Y[0] = vision.hw.get("slider_y", HW_SLIDER_Y[0])
    mode = cfg.get("mode")
    if mode == "homework":
        return HwBrain(cfg)
    if mode == "tournament":
        return TnBrain(cfg)
    # 나머지 모드는 홈 화면에서 시작해도 그 모드로 들어가게 감쌈
    if mode == "homerun":
        return HwBrain(cfg, single=("hr", HrBrain(cfg)))
    if mode == "special":
        return HwBrain(cfg, single=("sp", SpBrain(cfg)))
    if str(mode or "").startswith("rc_"):
        return HwBrain(cfg, single=("rc", RcBrain(cfg)))
    return HwBrain(cfg, single=("league", Brain(cfg)))


class Bot(threading.Thread):
    def __init__(self, adb, vision, cfg, on_log, on_status, on_stop):
        super().__init__(daemon=True)
        self.adb, self.vision, self.cfg = adb, vision, cfg
        self.on_log, self.on_status, self.on_stop = on_log, on_status, on_stop
        self.brain = make_brain(cfg, vision)
        self._stop_evt = threading.Event()
        self.last_frame = None

    def stop(self):
        self._stop_evt.set()

    def to_device(self, pt, sx, sy):
        return pt[0] * sx, pt[1] * sy

    def _purchase_popup(self, norm, screen, unknown_for):
        """패키지(구매) 팝업이면 닫기 X 버튼 위치, 아니면 None.
        X 버튼 + 아래 '청약 철회' 안내 글이 같이 보이거나, 모르는 화면에서 X 버튼이 3초 넘게 보이면 팝업으로 봄"""
        v = self.vision
        if "pp_close" not in v.templates:
            return None
        ok, _, pt = v.found(norm, "pp_close")
        if not ok:
            return None
        if v.found(norm, "pp_notice")[0] or (screen.endswith("알 수 없음") and unknown_for >= 3):
            return pt
        return None

    def run(self):
        cfg = self.cfg
        last_neutral = 0.0
        last_known = time.time()
        last_screen = None
        reason = "정지 버튼을 눌렀습니다."
        errors = 0
        restarts = []           # LD플레이어를 재시작한 시각들
        relaunches = []         # 튕긴 컴프야를 다시 켠 시각들
        last_app_check = 0.0
        last_popup, popup_since = 0.0, None
        # 정기 재시작: N시간마다 LD플레이어와 컴프야를 다시 켜서 LD플레이어 메모리를 비움 (0 = 끔)
        every = float(cfg.get("periodic_restart_hours", 0) or 0) * 3600
        last_periodic = time.time()
        periodic_waiting = False
        game_pkg = None
        try:
            pkg = self.adb.current_package()
            if pkg and "com2us" in pkg:
                game_pkg = pkg   # 나중에 LD플레이어를 재시작하면 이 앱을 다시 켬
        except Exception:
            pass
        try:
            idx, title = self.adb.find_ld_target()   # 멀티플레이어 중 몇 번째 LD플레이어인지 (연결이 멀쩡할 때 기억)
            if title:
                self.on_log(f"LD플레이어 '{title}'({idx}번)에 연결돼 있어요. (끊기면 이 창만 재시작해요)")
        except Exception:
            pass
        self.on_log("자동 진행을 시작합니다.")
        try:
            while not self._stop_evt.is_set():
                loop_start = time.time()
                try:
                    frame = self.adb.screencap()
                    errors = 0
                except Exception as e:  # 일시적 ADB 오류는 몇 번 재시도
                    errors += 1
                    self.on_log(f"화면 캡처 오류({errors}/5): {e}")
                    if errors >= 5:
                        ok, why = self._restart_ld(restarts, game_pkg)
                        if not ok:
                            reason = why
                            break
                        game_pkg = game_pkg or why
                        errors = 0
                        last_known = time.time() + 180      # 게임이 켜지고 홈까지 오는 시간
                        continue
                    self._stop_evt.wait(2)
                    continue
                self.last_frame = frame
                try:
                    norm, sx, sy = Vision.normalize(frame)
                    info = self.vision.analyze(norm, getattr(self.brain, "want", None))
                    now = time.time()
                    screen, taps, logs, neutral, stop = self.brain.step(info, now)
                    errors = 0
                except Exception as e:   # 메모리 부족 같은 일시적 오류는 잠깐 쉬고 다시
                    errors += 1
                    self.on_log(f"화면 분석 오류({errors}/5): {e}")
                    frame = norm = info = None
                    gc.collect()
                    if errors >= 5:
                        reason = f"화면 분석 오류가 계속돼서 멈췄습니다: {e}"
                        break
                    self._stop_evt.wait(3)
                    continue

                for l in logs:
                    self.on_log(l)
                if screen != last_screen:
                    last_screen = screen

                # 패키지(구매) 팝업이 뜨면 아래 X 로 닫음 (구매 버튼은 절대 안 누름)
                pop = self._purchase_popup(norm, screen, now - last_known)
                if pop:
                    popup_since = popup_since or now
                    if now - last_popup >= 2.5:
                        last_popup = now
                        self.on_log("패키지(구매) 팝업이 떠서 X 로 닫아요")
                        try:
                            self.adb.tap(*self.to_device(pop, sx, sy))
                        except AdbError as e:
                            self.on_log(f"터치 오류: {e}")
                    if now - popup_since < 60:       # 1분 넘게 안 닫히면 '멈춤' 시간 판정에 맡김
                        last_known = now
                    self.on_status("패키지 팝업 닫는 중", self.brain.games_done, self.brain.sim_switches,
                                   getattr(self.brain, "progress", ""))
                    self._stop_evt.wait(cfg["loop_interval_sec"])
                    continue
                popup_since = None

                if every > 0 and cfg.get("mode") != "tournament" and now - last_periodic >= every:
                    if not periodic_waiting:
                        periodic_waiting = True
                        self.on_log(f"{every / 3600:g}시간이 지나서, 경기가 끝나는 등 끊어도 되는 화면에서 "
                                    "LD플레이어와 컴프야를 다시 켤게요.")
                    if any(k in screen for k in SAFE_RESTART_SCREENS) or screen.endswith("홈"):
                        self.on_log("정기 재시작: LD플레이어와 컴프야를 다시 켜서 메모리를 비워요")
                        ok, why = self._restart_ld(restarts, game_pkg, periodic=True)
                        if not ok:
                            reason = why
                            break
                        game_pkg = why
                        last_periodic = time.time()
                        periodic_waiting = False
                        last_known = time.time() + 180
                        continue
                self.on_status(screen, self.brain.games_done, self.brain.sim_switches,
                               getattr(self.brain, "progress", ""))

                if not screen.endswith("알 수 없음"):
                    last_known = now
                elif (cfg.get("auto_relaunch_game", True) and cfg.get("mode") != "tournament"
                      and now - last_known >= 12 and now - last_app_check >= 10):
                    # 모르는 화면이 12초 넘게 계속 → 컴프야가 튕겨서 꺼졌는지 확인하고, 꺼졌으면 다시 켬
                    last_app_check = now
                    try:
                        game_pkg = game_pkg or self.adb.find_game_package()
                        focus = self.adb.focus_line()
                        crashed = ("Application Error" in focus or "Not Responding" in focus
                                   or bool(game_pkg and game_pkg not in focus))
                    except Exception:
                        crashed = False
                    if crashed and game_pkg:
                        relaunches = [t for t in relaunches if now - t < 3600]
                        if len(relaunches) >= 5:
                            reason = ("컴프야가 1시간에 5번 넘게 꺼져서 멈췄어요. "
                                      "LD플레이어나 게임 상태를 확인하고, 계속되면 [신고·건의]로 알려 주세요.")
                            break
                        relaunches.append(now)
                        self.on_log(f"컴프야가 꺼진 것 같아서 다시 켜요 ({len(relaunches)}번째, 1시간에 5번까지)")
                        try:
                            if "Application Error" in focus or "Not Responding" in focus:
                                self.adb._run(["shell", "input", "keyevent", "4"], timeout=10)   # 튕김 알림 창 닫기
                            how = self.adb.launch_app(game_pkg)
                            if how != "monkey":
                                self.on_log(f"  ({how} 방법으로 켰어요)")
                        except Exception as e:
                            self.on_log(f"  (다시 켜기 실패: {e})")
                        last_known = time.time() + 150      # 게임이 켜지고 홈 화면까지 오는 시간
                        continue
                elif now - last_known > cfg["stuck_timeout_sec"]:
                    path = save_capture(frame, "멈춤")
                    reason = (f"{cfg['stuck_timeout_sec']}초 동안 아는 화면이 나오지 않아 멈췄습니다. "
                              f"(볼 소진·리그 종료·새 팝업일 수 있음) 화면 저장: {path}")
                    break

                try:
                    for pt in taps:
                        if pt[0] == "swipe":
                            x1, y1 = self.to_device(pt[1:3], sx, sy)
                            x2, y2 = self.to_device(pt[3:5], sx, sy)
                            self.adb.swipe(x1, y1, x2, y2)
                            continue
                        x, y = self.to_device(pt, sx, sy)
                        self.adb.tap(x, y)
                except AdbError as e:          # 누르다 끊기면 다음 캡처에서 재시도·재시작
                    self.on_log(f"터치 오류: {e}")

                if stop:
                    path = save_capture(frame, "멈춤")
                    reason = f"{stop} (멈출 때 화면: {path})"
                    break

                # 컷씬 스킵용 빈 곳 탭
                if not taps and neutral and now - last_neutral >= cfg["neutral_tap_interval_sec"]:
                    x, y = self.to_device(neutral, sx, sy)
                    try:
                        self.adb.tap(x, y)
                    except AdbError as e:
                        self.on_log(f"터치 오류: {e}")
                    last_neutral = time.time()

                # 다음 화면을 찍을 때까지 기다림: 기다리는 화면이면 천천히(2초), 아니면 1초.
                # 빈 곳 탭은 기다리는 동안에도 원래 간격(0.7초)대로 계속
                slow = any(k in screen for k in SLOW_SCREENS)
                interval = cfg.get("slow_interval_sec", 2.0) if slow else cfg["loop_interval_sec"]
                keep_tapping = (not taps) and neutral and not stop
                while not self._stop_evt.is_set():
                    left = interval - (time.time() - loop_start)
                    if left <= 0:
                        break
                    if keep_tapping and time.time() - last_neutral >= cfg["neutral_tap_interval_sec"]:
                        try:
                            self.adb.tap(*self.to_device(neutral, sx, sy))
                        except AdbError:
                            keep_tapping = False
                        last_neutral = time.time()
                        continue
                    nxt = cfg["neutral_tap_interval_sec"] - (time.time() - last_neutral) if keep_tapping else left
                    self._stop_evt.wait(max(0.05, min(left, nxt)))
        except Exception as e:
            reason = f"오류로 멈췄습니다: {e}"
        self.on_stop(reason)


def _restart_ld_impl(self, restarts, game_pkg, periodic=False):
    """LD플레이어를 껐다 켜고 컴프야를 다시 실행. (성공?, 실패 사유 또는 앱 이름)
    periodic=True: 정기 재시작 (ADB 끊김 횟수 제한에 넣지 않음)"""
    cfg = self.cfg
    if not periodic:
        if not cfg.get("auto_restart_ld", True):
            return False, "ADB 연결이 계속 실패해서 멈췄습니다."
        if cfg.get("mode") == "tournament":
            return False, "ADB 연결이 계속 실패해서 멈췄습니다. (토너먼트는 자동 재시작을 하지 않아요)"
        now = time.time()
        restarts[:] = [t for t in restarts if now - t < 3600]
        if len(restarts) >= 3:
            return False, ("LD플레이어를 1시간에 3번 재시작해도 계속 끊겨서 멈췄어요. "
                           "[신고·건의]로 알려 주세요.")
        restarts.append(now)
        self.on_log(f"ADB 연결이 계속 끊겨서 LD플레이어를 재시작해요 (1시간 안에 {len(restarts)}번째)")
    if not self.adb.restart_ld(self.on_log, self._stop_evt):
        if self._stop_evt.is_set():
            return False, "정지 버튼을 눌렀습니다."
        return False, "LD플레이어를 다시 켜지 못해서 멈췄어요. [신고·건의]로 알려 주세요."
    self.adb.after_boot_cleanup()
    if self.adb.screen_lock_set():
        return False, ("LD플레이어는 다시 켰는데 안드로이드 화면 잠금(비밀번호) 때문에 이어서 할 수 없어요. " + LOCK_GUIDE)
    try:
        pkg = game_pkg or self.adb.find_game_package()
        if not pkg:
            return False, "LD플레이어는 켰는데 컴프야 앱을 찾지 못해서 멈췄어요. [신고·건의]로 알려 주세요."
        self.on_log("컴프야를 실행해요 → 홈 화면이 뜨면 하던 것을 이어서 해요")
        how = self.adb.launch_app(pkg)
        if how != "monkey":
            self.on_log(f"  ({how} 방법으로 켰어요)")
    except Exception as e:
        return False, f"컴프야를 다시 실행하지 못해서 멈췄어요: {e}"
    self._stop_evt.wait(20)
    return True, pkg


LOCK_GUIDE = ("LD플레이어 안의 [설정] 앱 → [보안] → [화면 잠금] → 지금 비밀번호 입력 → [없음]으로 바꿔 주세요.")

# 정기 재시작을 해도 되는 화면 (경기 중이 아닌 때)
SAFE_RESTART_SCREENS = ("라운드 결과", "리그 메인", "랭챌 로비", "홈런레이스 로비", "스페셜매치 목록",
                        "스페셜매치 난이도")

# 기다리기만 하는 화면 (화면을 천천히 찍어서 ADB·LD플레이어 부담을 줄임)
SLOW_SCREENS = ("진행 중", "하이라이트 진행", "로딩", "(기다림)")


CAPTURE_DIR = ["captures"]       # LD플레이어를 여럿 쓰면 captures/<이름> 으로 바뀜


def save_capture(frame, tag="화면"):
    os.makedirs(CAPTURE_DIR[0], exist_ok=True)
    path = os.path.join(CAPTURE_DIR[0], f"{tag}_{datetime.now():%Y%m%d_%H%M%S}.png")
    ok, buf = cv2.imencode(".png", frame)  # 한글 경로 대응
    if ok:
        buf.tofile(path)
    return path


Bot._restart_ld = _restart_ld_impl
