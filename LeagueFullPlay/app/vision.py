"""화면 인식: 템플릿 매칭 + 미션 게이지 135 체크 판정

모든 화면은 768 x 1366 (9:16) 크기로 맞춘 뒤 비교합니다.
템플릿 좌표도 이 기준 좌표입니다.
"""
import json
import os

import cv2
import numpy as np

NORM_W = 768
NORM_H = 1366
SCALES = (1.0, 0.98, 1.02, 0.96, 1.04)   # 작은 해상도(540x960 등)에서는 글자 크기가 조금씩 달라서 촘촘하게


def imread_any(path):
    """한글 등이 들어간 경로도 읽기 (cv2.imread 는 윈도우에서 한글 경로를 못 읽음)"""
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


SEASON_PREFIX = ("rd_", "ss_", "lg_", "al_", "rw_", "ls_", "ns_", "pw_", "hd_")
SEASON_QUIET_OK = {"result_next", "main_playball", "alert_ok", "select_start", "mvp_next", "nav_back"}


def white_mask(img):
    """흰 글자만 남긴 흑백 그림 (밝고 색이 거의 없는 점 = 255)"""
    g = img.min(axis=2) if img.ndim == 3 else img
    mx = img.max(axis=2) if img.ndim == 3 else img
    m = ((g > 175) & (mx.astype(np.int16) - g < 45)).astype(np.uint8) * 255
    return cv2.GaussianBlur(m, (3, 3), 0)


EXTRA_PREFIX = ("hr_", "sp_", "nav_", "pp_")     # 홈런레이스·스페셜매치·홈 이동: 그 모드일 때만 찾음 (pp_ = 구매 팝업, Bot.run 이 따로 찾음)


def default_want(name):
    return not name.startswith(EXTRA_PREFIX)


class Vision:
    def __init__(self, template_dir):
        with open(os.path.join(template_dir, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.check_box = meta.pop("_gauge_135_check_box")
        self.select_cards = meta.pop("_select_cards", {})
        self.rc = meta.pop("_rc", {})
        self.tn = meta.pop("_tn", {})
        self.season = meta.pop("_season", {})
        self.hw = meta.pop("_hw", {})
        self.templates = {}
        for name, info in meta.items():
            img = imread_any(os.path.join(template_dir, name + ".png"))
            if img is None:
                raise FileNotFoundError(f"템플릿 파일이 없습니다: {name}.png")
            white = info.get("white", False)
            if white:
                img = white_mask(img)
            variants = []
            for s in SCALES:
                if s == 1.0:
                    variants.append(img)
                else:
                    variants.append(cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
            self.templates[name] = {
                "imgs": variants,
                "box": info["box"],
                "margin": info["margin"],
                "search": info.get("search"),          # 있으면 이 넓은 영역 전체에서 찾음
                "threshold": info["threshold"],
                "default_threshold": info["threshold"],
                "white": white,                        # 흰 글자만 비교 (배경 색이 팀마다 달라도 찾게)
            }

    def set_thresholds(self, overrides):
        """고급 설정에서 바꾼 일치도 적용 ({이름: 값}). 목록에 없는 건 기본값으로"""
        overrides = overrides or {}
        for name, t in self.templates.items():
            try:
                v = float(overrides.get(name, t["default_threshold"]))
            except (TypeError, ValueError):
                v = t["default_threshold"]
            t["threshold"] = min(0.99, max(0.3, v))

    @staticmethod
    def normalize(frame):
        """기기 화면을 768x1366으로 맞춤. (정규화 이미지, x배율, y배율) 반환"""
        h, w = frame.shape[:2]
        norm = cv2.resize(frame, (NORM_W, NORM_H), interpolation=cv2.INTER_AREA)
        return norm, w / NORM_W, h / NORM_H

    def match(self, norm, name):
        """(점수, 중심좌표(정규화 기준)) 반환"""
        t = self.templates[name]
        if t["search"]:
            rx1, ry1, rx2, ry2 = t["search"]
        else:
            x1, y1, x2, y2 = t["box"]
            m = t["margin"]
            rx1, ry1 = max(0, x1 - m), max(0, y1 - m)
            rx2, ry2 = min(NORM_W, x2 + m), min(NORM_H, y2 + m)
        roi = norm[ry1:ry2, rx1:rx2]
        if t.get("white"):
            roi = white_mask(roi)
        best, best_pt = -1.0, None
        for tpl in t["imgs"]:
            th, tw = tpl.shape[:2]
            if roi.shape[0] < th or roi.shape[1] < tw:
                continue
            res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
            res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if mx > best:
                best = mx
                best_pt = (rx1 + loc[0] + tw // 2, ry1 + loc[1] + th // 2)
        return float(best), best_pt

    def found(self, norm, name):
        score, pt = self.match(norm, name)
        return score >= self.templates[name]["threshold"], score, pt

    def gauge_135_yellow(self, norm):
        """135 칸 위치의 노란 체크 픽셀 수"""
        x1, y1, x2, y2 = self.check_box
        roi = norm[y1:y2, x1:x2].astype(np.int16)
        b, g, r = roi[..., 0], roi[..., 1], roi[..., 2]
        mask = (r > 190) & (g > 160) & (b < 100) & (r - b > 110)
        return int(mask.sum())

    def selected_card(self, norm):
        """플레이 방식 선택 화면에서 하늘색 테두리로 선택된 카드 ('highlight' / 'full' / None)"""
        best, best_n = None, 0
        for name, c in self.select_cards.items():
            x1, y1, x2, y2 = c["strip"]
            roi = norm[y1:y2, x1:x2].astype(np.int16)
            b, g, r = roi[..., 0], roi[..., 1], roi[..., 2]
            n = int(((b > 200) & (g > 180) & (r < 120)).sum())
            if n > best_n:
                best, best_n = name, n
        return best if best_n >= 300 else None

    # ---------- 랭킹챌린지 (랭챌분석기와 같은 판정, 768x1366 기준으로 옮김) ----------
    @staticmethod
    def _rgb(norm, box):
        x1, y1, x2, y2 = box
        a = norm[y1:y2, x1:x2].astype(np.int32)
        return a[..., 2], a[..., 1], a[..., 0]          # r, g, b

    def rc_refresh_kind(self, norm):
        """로비 갱신 버튼: 'free'(무료 n/3) / 'point'(P) / 'star'(스타) / 'done'(금일 갱신 완료)"""
        r, g, b = self._rgb(norm, self.rc["refresh_box"])
        mn = np.minimum(np.minimum(r, g), b)
        white = float((mn > 215).mean())
        gray = float(((mn > 160) & (mn < 205)).mean())
        if white < 0.15 and gray > 0.35:
            return "done"
        r, g, b = self._rgb(norm, self.rc["free_box"])
        mx = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        if float(((mx - mn < 20) & (mx > 100) & (mx < 170)).mean()) > 0.4:
            return "free"
        r, g, b = self._rgb(norm, self.rc["refresh_icon_box"])
        yellow = int(((r > 200) & (g > 150) & (b < 90)).sum())
        blue = int(((b > 110) & (b > r + 40) & (r < 110)).sum())
        if yellow > 28:
            return "star"
        if blue > 42:
            return "point"
        return "free"

    def rc_popup_kind(self, norm):
        """즉시 갱신 창 결제 버튼에 스타(노란색)가 있으면 'star', 아니면 'point'"""
        r, g, b = self._rgb(norm, self.rc["refresh_pay_box"])
        return "star" if int(((r > 200) & (g > 150) & (b < 90)).sum()) > 28 else "point"

    def rc_cont_go_blue(self, norm):
        """연속 경기 창의 [경기 진행] 버튼이 파란색(누를 수 있음)인지"""
        r, g, b = self._rgb(norm, self.rc["cont_go_box"])
        return float(((b > 180) & (r < 60) & (g > 40) & (g < 140)).mean()) > 0.2

    def rc_rows(self, norm):
        """로비 5줄: 각 줄이 '치름'(True) / '안 치름'(False).
        안 치른 줄에는 밝은 PLAY BALL 버튼, 치른 줄에는 어두운 바탕의 승/패 결과가 있음"""
        th = self.rc.get("playball_bright", 0.35)
        out = []
        for row in self.rc["rows"]:
            r, g, b = self._rgb(norm, row["playball"])
            bright = float((np.minimum(np.minimum(r, g), b) > 190).mean())
            out.append(bright < th)
        return out

    # ---------- 토너먼트 ----------
    def tn_quick_selected(self, norm):
        """플레이 방식 선택 화면에서 왼쪽 '빠른 진행' 카드에 하늘색 테두리가 있는지"""
        r, g, b = self._rgb(norm, self.tn["quick_strip"])
        return float(((b > 200) & (g > 180) & (r < 120)).mean()) > 0.25

    def tn_is_final(self, norm):
        """보상 화면 왼쪽 버튼 자리가 파란색 = 가운데 [확인] 하나뿐(결승 끝), 흰색 = [N강전 진행] 버튼"""
        r, g, b = self._rgb(norm, self.tn["left_btn_box"])
        return float(((b > 180) & (r < 80) & (b > g + 60)).mean()) > 0.3

    # ---------- 시즌 마무리 (리그 144경기 뒤) ----------
    @staticmethod
    def _yellow(norm, box):
        x1, y1, x2, y2 = [int(v) for v in box]
        x1, y1 = max(0, x1), max(0, y1)
        a = norm[y1:y2, x1:x2].astype(np.int16)
        return int(((a[..., 2] > 200) & (a[..., 1] > 190) & (a[..., 0] < 90)).sum())

    def season_league_info(self, norm, info):
        """참가 리그 선택 화면: 보이는 리그 열 {등급: 가운데 x}, 노란 테두리로 선택된 칸 [(등급, 단계)]"""
        cols = {}
        for t in self.season["tiers"]:
            ok, _s, pt = info.get("hd_" + t, (False, 0, None))
            if ok and pt:
                cols[t] = pt[0]
        counts = []
        for t, cx in cols.items():
            for lv, (a, b) in enumerate(self.season["row_bounds"], start=1):
                counts.append((self._yellow(norm, (cx - 95, a, cx + 95, b)), t, lv))
        counts.sort(reverse=True)
        sel = []
        # 노란 테두리 칸 = 노란 점이 가장 많고, 다음 칸보다 2배 넘게 많은 칸 (해상도마다 개수가 달라서 비율로)
        if counts and counts[0][0] >= 400 and (len(counts) == 1 or counts[0][0] >= 2 * counts[1][0]):
            sel.append((counts[0][1], counts[0][2]))
        return cols, sel

    # ---------- 스페셜매치 ----------
    def sp_info(self, norm, info):
        h = self.hw
        out = {}
        if info.get("sp_start", (False,))[0] and info.get("sp_tabs", (False,))[0]:
            x1, y1, x2, y2 = h["badge_box"]
            hsv = cv2.cvtColor(norm[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
            mean = float(norm[y1:y2, x1:x2].mean())
            # LV.1 배지만 회색 (흰 카드 배경이 지나가는 중이면 너무 밝아서 제외)
            out["lv1"] = float((hsv[..., 1] > 70).mean()) < 0.3 and 110 < mean < 215
        if info.get("sp_random", (False,))[0] or (info.get("select_title", (False,))[0]
                                                  and info.get("sp_start", (False,))[0]):
            def cyan(b):
                x1, y1, x2, y2 = b
                a = norm[y1:y2, x1:x2].astype(np.int16)
                return int(((a[..., 0] > 180) & (a[..., 1] > 180) & (a[..., 2] < 90)).sum())
            out["random_sel"] = cyan(h["cyan_right"]) > max(3000, cyan(h["cyan_left"]) * 2)
            x1, y1, x2, y2 = h["slider_box"]
            a = norm[y1:y2, x1:x2].astype(np.int16)
            m = (a[..., 2] > 180) & (a[..., 1] > 150) & (a[..., 0] < 80)
            xs = np.where(m.any(0))[0]
            out["slider_px"] = int(m.sum())
            out["slider_x"] = int(xs.max()) + x1 if len(xs) else None
            x1, y1, x2, y2 = h["toggle_box"]
            w = norm[y1:y2, x1:x2].min(axis=2) > 215
            half = w.shape[1] // 2
            out["direct_on"] = int(w[:, half:].sum()) > int(w[:, :half].sum()) + 50
        return out

    def analyze(self, norm, want=None, full=False):
        """화면에서 필요한 모든 정보를 한 번에 계산. want(이름)->bool 이 있으면 그 템플릿만 찾음.
        full=True: 고급 설정·인식 테스트용으로 모든 템플릿 점수를 계산 (평소엔 그 모드에 필요한 것만)"""
        info = {}
        if full:
            want = lambda _n: True  # noqa: E731
        if want is None:
            want = default_want
        season = [n for n in self.templates if n.startswith(SEASON_PREFIX)]
        for name in self.templates:
            if not want(name):
                info[name] = (False, 0.0, None)
                continue
            if name in season:
                continue
            ok, score, pt = self.found(norm, name)
            info[name] = (ok, score, pt)
        # 시즌 마무리 화면 템플릿은 경기 중이 아닐 때만 찾음 (매 장면 계산 시간을 아끼려고)
        busy = any(info[n][0] for n in info if n not in SEASON_QUIET_OK)
        for name in season:
            if not want(name):
                continue
            if not full and (busy or (name.startswith("hd_") and not info.get("ls_title", (False,))[0])):
                info[name] = (False, 0.0, None)
            else:
                info[name] = self.found(norm, name)
        info["_yellow135"] = self.gauge_135_yellow(norm)
        info["_selected"] = self.selected_card(norm) if info.get("select_title", (False,))[0] else None
        if self.season:
            info["_ls_cols"], info["_ls_sel"] = (self.season_league_info(norm, info)
                                                 if info.get("ls_title", (False,))[0] else ({}, []))
            info["_rw_ready"] = (self._yellow(norm, self.season["reward_btn_box"]) > 1500
                                 if info.get("rw_title", (False,))[0] else None)
        info["_sp"] = self.sp_info(norm, info) if self.hw else {}
        # 화면이 멈춰 있는지 보려고 아주 작은 흑백 그림을 같이 넘김
        info["_thumb"] = cv2.resize(cv2.cvtColor(norm, cv2.COLOR_BGR2GRAY), (24, 42),
                                    interpolation=cv2.INTER_AREA).astype(np.int16)
        if self.tn:
            info["_tn_quick"] = (self.tn_quick_selected(norm)
                                 if info.get("select_title", (False,))[0] else None)
            info["_tn_final"] = (self.tn_is_final(norm)
                                 if info.get("tn_rewards", (False,))[0] else None)
        if self.rc:
            lobby = info.get("rc_lobby", (False,))[0]
            info["_rc_kind"] = self.rc_refresh_kind(norm) if lobby else None
            info["_rc_rows"] = self.rc_rows(norm) if lobby else None
            info["_rc_popup_kind"] = (self.rc_popup_kind(norm)
                                      if info.get("rc_refresh_popup", (False,))[0] else None)
            info["_rc_go_blue"] = (self.rc_cont_go_blue(norm)
                                   if info.get("rc_cont_popup", (False,))[0] else None)
        return info
