"""대용량 현미경 사진 편집기 (Large Micrograph Editor) - 실행 파일"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _windows_setup():
    if not sys.platform.startswith('win'):
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)      # 화면 배율에서도 사진이 흐려지지 않게
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Yoo.LargeMicrographEditor')
    except Exception:
        pass


def main():
    _windows_setup()
    import tkinter as tk
    from tkinter import messagebox
    from lme.util import log_exc
    import pyvips
    pyvips.cache_set_max(64)
    pyvips.cache_set_max_mem(512 * 1024 * 1024)
    root = None
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        log_exc('tkdnd')
        root = tk.Tk()
    root.withdraw()

    def report(exc, val, tb):
        import traceback
        log_exc('tk callback')
        try:
            messagebox.showerror('오류', ''.join(traceback.format_exception_only(exc, val)).strip()[:600], parent=root)
        except Exception:
            pass
    root.report_callback_exception = report
    try:
        from lme.appicon import set_icon
        set_icon(root)
    except Exception:
        log_exc('icon')
    from lme.app import App
    paths = [p for p in sys.argv[1:] if os.path.exists(p)]
    App(root, paths)
    root.deiconify()
    root.mainloop()


def _startup_error():
    """창이 뜨기 전에 실패하면 (DLL 누락 등) 이유를 알림창으로 보여 줌"""
    import traceback
    msg = traceback.format_exc()
    try:
        from lme.util import log_exc
        log_exc('startup')
    except Exception:
        pass
    if sys.platform.startswith('win'):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, '프로그램을 시작하지 못했습니다.\n\n' + msg[-1800:],
                                             '대용량 현미경 사진 편집기', 0x10)
            return
        except Exception:
            pass
    sys.stderr.write(msg)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        _startup_error()
        sys.exit(1)
