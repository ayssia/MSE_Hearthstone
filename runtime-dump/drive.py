"""驱动客户端：聚焦 / 点击 / 按键 / 截图，一条命令一件事。

为什么单独一个脚本：`mouse_click.py` 只发事件不管前台，`send_key.py` 只管键盘。
窗口非前台时点击会落到别的窗口上，所以这里统一「先聚焦再动」。

物理坐标 = 屏幕像素（2560x1440）。Unity 内部渲染 1920x1080，换算比 1.3333。

用法：
    python drive.py focus
    python drive.py click 1770 938
    python drive.py key F7
    python drive.py shot out.png
    python drive.py state            # 聚焦 + 截图，一行搞定
"""
import ctypes
import os
from ctypes import wintypes
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

user32 = ctypes.WinDLL("user32", use_last_error=True)

import send_key as SK          # 复用 find_game_window / force_foreground
import mouse_click as MC       # 复用 SendInput 点击


def focus():
    wins = SK.find_game_window()
    if not wins:
        print("no UnityWndClass window")
        return None
    hwnd, title = wins[0]
    ok = SK.force_foreground(hwnd)
    print("focus hwnd=%s title=%r ok=%s" % (hwnd, title, ok))
    return hwnd if ok else None


def client_origin(hwnd):
    """客户区左上角在屏幕上的物理坐标（窗口是 1920x1080 窗口化，不是全屏）。"""
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def click(x, y, unity=False):
    x, y = int(x), int(y)
    hwnd = focus()
    if hwnd is None:
        return False
    if unity:
        ox, oy = client_origin(hwnd)
        x, y = int(x) + ox, int(y) + oy
    MC.move_abs(int(x), int(y))
    MC.send(MC.MOUSEEVENTF_LEFTDOWN, MC.MOUSEEVENTF_LEFTUP)
    time.sleep(0.35)
    print("click screen=(%d,%d) unity=(%d,%d)" % (x, y, x - client_origin(hwnd)[0], y - client_origin(hwnd)[1]))
    return True


def rclick(x, y, unity=False):
    x, y = int(x), int(y)
    hwnd = focus()
    if hwnd is None:
        return False
    if unity:
        ox, oy = client_origin(hwnd)
        x, y = x + ox, y + oy
    MC.move_abs(x, y)
    MC.send(MC.MOUSEEVENTF_RIGHTDOWN, MC.MOUSEEVENTF_RIGHTUP)
    time.sleep(0.35)
    print("rclick screen=(%d,%d)" % (x, y))
    return True


def move(x, y, unity=False):
    """只移动鼠标不点击（悬停大卡要用它）。"""
    x, y = int(x), int(y)
    hwnd = focus()
    if hwnd is None:
        return False
    if unity:
        ox, oy = client_origin(hwnd)
        x, y = x + ox, y + oy
    MC.move_abs(x, y)
    print("move screen=(%d,%d)" % (x, y))
    return True


def type_text(text):
    """往当前输入框塞文本（Unicode 直发，中文可用）。"""
    if focus() is None:
        return False
    SK.send_text(text)
    print("type", text)
    return True


def key(name):
    if focus() is None:
        return False
    SK.send_vk(SK.VK[name.upper()] if name.upper() in SK.VK else ord(name))
    print("key", name)
    return True


def shot(path):
    subprocess.check_call([sys.executable, os.path.join(HERE, "screenshot.py"), path])
    return path


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    if cmd == "focus":
        return 0 if focus() else 1
    if cmd == "click":
        return 0 if click(sys.argv[2], sys.argv[3], "--unity" in sys.argv) else 1
    if cmd == "rclick":
        return 0 if rclick(sys.argv[2], sys.argv[3], "--unity" in sys.argv) else 1
    if cmd == "move":
        return 0 if move(sys.argv[2], sys.argv[3], "--unity" in sys.argv) else 1
    if cmd == "key":
        return 0 if key(sys.argv[2]) else 1
    if cmd == "type":
        return 0 if type_text(sys.argv[2]) else 1
    if cmd == "shot":
        shot(sys.argv[2])
        return 0
    if cmd == "state":
        focus()
        time.sleep(0.3)
        shot(sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "..", "runtime_dump", "_state.png"))
        return 0
    print("unknown:", cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main())
