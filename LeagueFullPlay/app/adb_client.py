"""ADB 연결: LDPlayer 화면 캡처와 탭"""
import os
import re
import shutil
import struct
import subprocess
import time

import cv2
import numpy as np

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

COMMON_ADB_PATHS = [
    r"C:\LDPlayer\LDPlayer9\adb.exe",
    r"C:\LDPlayer\LDPlayer4.0\adb.exe",
    r"D:\LDPlayer\LDPlayer9\adb.exe",
    r"D:\LDPlayer\LDPlayer4.0\adb.exe",
    r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
    r"C:\Program Files (x86)\LDPlayer\LDPlayer9\adb.exe",
]


class AdbError(Exception):
    pass


def find_adb(configured=""):
    if configured and os.path.isfile(configured):
        return configured
    for p in COMMON_ADB_PATHS:
        if os.path.isfile(p):
            return p
    found = shutil.which("adb")
    if found:
        return found
    raise AdbError(
        "adb.exe를 찾지 못했습니다.\n"
        r"예: C:\LDPlayer\LDPlayer9\adb.exe"
    )


class Adb:
    def __init__(self, adb_path="", serial=""):
        self.adb = find_adb(adb_path)
        self.serial = serial
        self.size = None  # (가로, 세로)

    def _run(self, args, timeout=15, binary=False):
        cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + args
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                               creationflags=CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise AdbError("ADB 응답이 없습니다 (시간 초과): " + " ".join(args))
        if r.returncode != 0:
            raise AdbError((r.stderr or r.stdout).decode("utf-8", "ignore").strip()
                           or "ADB 명령 실패: " + " ".join(args))
        return r.stdout if binary else r.stdout.decode("utf-8", "ignore")

    def list_devices(self):
        """연결된 기기(LD플레이어) 이름 목록"""
        saved, self.serial = self.serial, ""
        try:
            out = self._run(["devices"])
        finally:
            self.serial = saved
        return [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]

    @staticmethod
    def serial_index(serial):
        """emulator-5554 → 0, emulator-5556 → 1, 127.0.0.1:5555 → 0 ... (LD플레이어 멀티 번호)"""
        m = re.search(r"(\d+)$", serial or "")
        if not m:
            return None
        port = int(m.group(1))
        base = 5554 if serial.startswith("emulator-") else 5555
        return (port - base) // 2 if port >= base and (port - base) % 2 == 0 else None

    def connect(self, strict=False, avoid=()):
        """기기를 찾아 연결하고 기기 이름을 반환.
        strict: 정해 둔 기기(serial)만 씀. avoid: 다른 매크로 창이 쓰는 기기는 자동으로 고를 때 건너뜀"""
        saved = self.serial
        self.serial = ""
        out = self._run(["devices"])
        devices = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
        if not devices:
            # LDPlayer 기본 포트로 한 번 시도
            for addr in ("127.0.0.1:5555", "emulator-5554"):
                try:
                    self._run(["connect", addr], timeout=8)
                except AdbError:
                    pass
            out = self._run(["devices"])
            devices = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
        if not devices:
            raise AdbError("연결된 LDPlayer를 찾지 못했습니다. LDPlayer가 켜져 있는지, "
                           "LDPlayer 설정 > 기타 설정 > ADB 디버깅이 '로컬 연결 허용'인지 확인해주세요.")
        if saved and saved in devices:
            self.serial = saved
        elif strict and saved:
            self.serial = saved
            raise AdbError(f"고른 LD플레이어({saved})가 꺼져 있거나 연결되지 않았어요. LD플레이어를 켜고 다시 시도해 주세요.")
        else:
            free = [d for d in devices if d not in avoid]
            if not free:
                raise AdbError("켜져 있는 LD플레이어를 모두 다른 매크로 창이 쓰고 있어요.")
            self.serial = free[0]
        return self.serial, devices

    def screencap(self):
        """화면을 BGR 이미지(numpy)로 반환"""
        data = self._run(["exec-out", "screencap"], binary=True)
        img = None
        if len(data) >= 12:
            w, h, _fmt = struct.unpack("<III", data[:12])
            if 0 < w < 10000 and 0 < h < 10000:
                header = len(data) - w * h * 4
                if header in (12, 16):
                    arr = np.frombuffer(data, np.uint8, offset=header).reshape(h, w, 4)
                    img = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
        if img is None:  # 예비 방식 (PNG)
            data = self._run(["exec-out", "screencap", "-p"], binary=True)
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise AdbError("화면 캡처에 실패했습니다.")
        self.size = (img.shape[1], img.shape[0])
        return img

    def tap(self, x, y):
        self._run(["shell", "input", "tap", str(int(x)), str(int(y))], timeout=10)

    # ---------- LD플레이어 재시작 (ADB가 계속 끊길 때) ----------
    def ld_console(self):
        """adb.exe 옆의 ldconsole.exe (LD플레이어 조종 프로그램)"""
        d = os.path.dirname(os.path.abspath(self.adb))
        for name in ("ldconsole.exe", "dnconsole.exe"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        return None

    def ld_index(self):
        """연결된 기기 이름 → 몇 번째 LD플레이어인지 (emulator-5554 / 127.0.0.1:5555 → 0)"""
        s = self.serial or ""
        try:
            if s.startswith("emulator-"):
                return max(0, (int(s.split("-")[1]) - 5554) // 2)
            if ":" in s:
                return max(0, (int(s.rsplit(":", 1)[1]) - 5555) // 2)
        except ValueError:
            pass
        return 0

    def _ld(self, args, timeout=40):
        con = self.ld_console()
        if not con:
            return ""
        try:
            r = subprocess.run([con] + args, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
            raw = r.stdout
            for enc in ("utf-8", "cp949"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    pass
            return raw.decode("utf-8", "ignore")
        except Exception as e:
            return f"(실패: {e})"

    def ld_instances(self):
        """ldconsole list2 → [{index, title, running, pid, vbox_pid}]"""
        rows = []
        for line in self._ld(["list2"], timeout=20).splitlines():
            p = [x.strip() for x in line.split(",")]
            if len(p) >= 7 and p[0].isdigit():
                rows.append({"index": int(p[0]), "title": p[1], "running": p[4] == "1",
                             "pid": p[5], "vbox_pid": p[6]})
        return rows

    def find_ld_target(self):
        """지금 연결된 LD플레이어가 몇 번째(멀티플레이어 목록 기준)이고 이름이 뭔지. 연결이 멀쩡할 때 미리 기억"""
        idx = self.ld_index()
        rows = self.ld_instances()
        running = [r for r in rows if r["running"]]
        pick = next((r for r in running if r["index"] == idx), None)
        if pick is None and len(running) == 1:
            pick = running[0]                     # 켜진 게 하나뿐이면 그것
        if pick is None:
            pick = next((r for r in rows if r["index"] == idx), None)
        self.ld_target = (pick["index"], pick["title"]) if pick else (idx, "")
        return self.ld_target

    def screen_lock_set(self):
        """안드로이드 화면 잠금(비밀번호·PIN·패턴)이 걸려 있으면 True, 없으면 False, 모르면 None"""
        cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + ["shell", "locksettings", "verify"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW)
        except Exception:
            return None
        out = (r.stdout + r.stderr).decode("utf-8", "ignore").lower()
        if "verified successfully" in out:
            return False
        if "didn't match" in out or "doesn't match" in out or "old password" in out or "pattern" in out:
            return True
        return None

    def after_boot_cleanup(self):
        """LD플레이어를 켠 직후: LD 광고창 닫기(뒤로가기 2번), 밀어서 잠금 풀기"""
        for key in ("4", "4", "82"):
            try:
                self._run(["shell", "input", "keyevent", key], timeout=10)
            except Exception:
                pass
            time.sleep(1)

    def current_package(self):
        """지금 화면에 떠 있는 앱의 패키지 이름"""
        import re
        out = self._run(["shell", "dumpsys", "window"], timeout=15)
        for line in out.splitlines():
            if "mCurrentFocus" in line or "mFocusedApp" in line:
                m = re.search(r"([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/", line)
                if m:
                    return m.group(1)
        return None

    def focus_line(self):
        """지금 화면 맨 앞 창 정보 한 줄 (앱이 튕겼을 때 'Application Error' 창도 여기 나옴)"""
        out = self._run(["shell", "dumpsys", "window"], timeout=15)
        for line in out.splitlines():
            if "mCurrentFocus" in line:
                return line.strip()
        return ""

    def find_game_package(self):
        """설치된 앱 중 컴프야(컴투스 야구) 패키지 찾기"""
        out = self._run(["shell", "pm", "list", "packages"], timeout=20)
        pkgs = [l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:")]
        cands = [p for p in pkgs if "com2us" in p and "baseball" in p] or [p for p in pkgs if "com2us" in p]
        return cands[0] if cands else None

    def launch_app(self, pkg):
        """앱 켜기. monkey 가 없는 LD플레이어도 있어서 안 되면 am start 로. 켠 방법 이름을 돌려줌, 다 실패하면 AdbError"""
        bad = ("not found", "inaccessible", "Error", "error:", "No activities", "aborted", "Exception")
        errs = []

        def attempt(name, args):
            try:
                out = self._run(["shell"] + args, timeout=30)
            except AdbError as e:
                errs.append(f"{name}: {str(e).strip()[:120]}")
                return False
            if any(b in out for b in bad):
                errs.append(f"{name}: {out.strip()[:120]}")
                return False
            return True

        if attempt("monkey", ["monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"]):
            return "monkey"
        # 시작 화면 이름을 물어봐서 그 화면을 직접 열기
        try:
            out = self._run(["shell", "cmd", "package", "resolve-activity", "--brief",
                             "-c", "android.intent.category.LAUNCHER", pkg], timeout=20)
            comp = next((l.strip() for l in reversed(out.splitlines())
                         if l.strip().startswith(pkg + "/")), "")
        except AdbError as e:
            comp = ""
            errs.append(f"resolve-activity: {str(e).strip()[:120]}")
        if comp and attempt("am start -n", ["am", "start", "-n", comp]):
            return "am start -n"
        if attempt("am start -p", ["am", "start", "-a", "android.intent.action.MAIN",
                                   "-c", "android.intent.category.LAUNCHER", "-p", pkg]):
            return "am start -p"
        raise AdbError("앱을 켜지 못했어요 (" + " / ".join(errs) + ")")

    def restart_ld(self, log, stop_evt, boot_timeout=300):
        """LD플레이어를 껐다 켜고 안드로이드가 다 켜질 때까지 기다림. 성공하면 True"""
        if not self.ld_console():
            log("LD플레이어 조종 프로그램(ldconsole.exe)을 adb.exe 옆에서 못 찾았어요.")
            return False
        idx, title = getattr(self, "ld_target", None) or (self.ld_index(), "")
        name = f"'{title}'({idx}번)" if title else f"{idx}번"
        i = str(idx)

        log(f"LD플레이어 {name}을 끄는 중...")
        self._ld(["quit", "--index", i])
        for _ in range(15):                       # 꺼질 때까지 최대 30초
            if stop_evt.wait(2):
                return False
            row = next((r for r in self.ld_instances() if r["index"] == idx), None)
            if row is None or not row["running"]:
                break
        else:
            # 굳어서 안 꺼지면 그 LD플레이어 프로세스만 강제로 끔
            row = next((r for r in self.ld_instances() if r["index"] == idx), None)
            if row:
                for pid in (row["pid"], row["vbox_pid"]):
                    if pid.isdigit() and pid not in ("0",):
                        subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True,
                                       creationflags=CREATE_NO_WINDOW)
            log("LD플레이어가 응답이 없어서 강제로 껐어요.")
        if stop_evt.wait(5):
            return False
        log(f"LD플레이어 {name}을 켜는 중...")
        self._ld(["launch", "--index", i])
        deadline = time.time() + boot_timeout
        while time.time() < deadline:
            if stop_evt.wait(5):
                return False
            try:
                self._run(["start-server"], timeout=20)
                if self.serial and ":" in self.serial:
                    self._run(["connect", self.serial], timeout=10)
                if self._run(["shell", "getprop", "sys.boot_completed"], timeout=10).strip() == "1":
                    log("LD플레이어가 켜졌어요.")
                    stop_evt.wait(8)
                    return True
            except Exception:
                pass
        log("LD플레이어가 5분 안에 켜지지 않았어요.")
        return False

    def swipe(self, x1, y1, x2, y2, ms=800):
        self._run(["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(ms))],
                  timeout=15)
