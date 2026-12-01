"""컴프야 매크로.bat (또는 바탕화면 바로가기)가 부르는 시작 파일:
(지난번 업데이트 확인) -> 새 버전 확인/적용 -> 검은 창 없이(pythonw) 프로그램 켜기"""
import os
import subprocess
import sys
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(APP_DIR)
sys.path.insert(0, APP_DIR)
GUI_FLAG = "--gui"


def say(msg):
    try:
        print(msg, flush=True)
    except Exception:
        pass


def _pythonw():
    if os.name != "nt":
        return None
    p = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return p if os.path.exists(p) else None


def _quiet_output():
    """창이 없을 때(pythonw)는 출력·오류를 logs/실행오류.txt 에 남김"""
    if sys.stdout is None or sys.stderr is None or os.path.basename(sys.executable).lower() == "pythonw.exe":
        try:
            os.makedirs(os.path.join(ROOT_DIR, "logs"), exist_ok=True)
            f = open(os.path.join(ROOT_DIR, "logs", "실행오류.txt"), "a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = f
        except Exception:
            pass


def _show_error(text):
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("컴프야 매크로", text)
        r.destroy()
    except Exception:
        pass


def main():
    _quiet_output()
    gui_child = GUI_FLAG in sys.argv
    import updater
    if not gui_child:
        try:
            updater.rollback_if_needed(say)          # 지난번 새 버전이 켜지다 죽었으면 되돌림
        except Exception as e:
            say(f"  (되돌리기 확인 실패: {e})")
        if os.environ.get("LFP_RELAUNCHED") != "1":    # 되돌린 직후 다시 켤 때는 업데이트하지 않음
            say("컴프야 매크로: 새 버전 확인 중...")
            try:
                updater.auto_update(say)
            except Exception as e:
                say(f"  (업데이트 중 오류: {e}. 지금 버전으로 켤게요)")
        # 검은 창(cmd)에서 켜졌으면 창 없는 pythonw 로 다시 띄우고 이 창은 닫음
        pyw = _pythonw()
        if pyw and os.path.basename(sys.executable).lower() != "pythonw.exe":
            try:
                subprocess.Popen([pyw, os.path.abspath(__file__), GUI_FLAG], cwd=ROOT_DIR, close_fds=True,
                                 env=dict(os.environ), creationflags=0x00000008 | 0x00000200)
                say("프로그램 창을 여는 중... (이 검은 창은 곧 닫혀요)")
                return
            except Exception as e:
                say(f"  (창 없이 켜기 실패: {e}. 이 창에서 켤게요)")
    try:
        import app
    except Exception:
        err = traceback.format_exc()
        traceback.print_exc()
        # 새 버전 코드가 아예 안 읽히면 바로 되돌리고 다시 켬 (한 번만)
        if os.environ.get("LFP_RELAUNCHED") != "1" and updater.rollback_if_needed(say):
            env = dict(os.environ, LFP_RELAUNCHED="1")
            exe = _pythonw() or sys.executable
            subprocess.Popen([exe, os.path.abspath(__file__), GUI_FLAG], cwd=ROOT_DIR, env=env)
            return
        _show_error("프로그램을 켜지 못했어요.\n\n" + err[-1500:] + "\n\nlogs/실행오류.txt 를 신고해 주세요.")
        raise
    try:
        app.main()
    except Exception:
        traceback.print_exc()
        _show_error("프로그램이 오류로 꺼졌어요.\n\n" + traceback.format_exc()[-1500:])
        raise


if __name__ == "__main__":
    main()
