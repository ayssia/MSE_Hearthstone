"""鼠标操作：移动到物理像素坐标并点击。

SendInput 用「物理屏幕像素」绝对坐标（0..65535 归一化），
所以传进来的 x,y 应是 2560x1440 这种实际窗口像素，而不是 Unity 的 1920x1080。

用法：
    python mouse_click.py 548 608          # 左键单击
    python mouse_click.py 548 608 --r      # 右键单击
    python mouse_click.py 548 608 --move   # 只移动
"""
import ctypes
import sys
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]


def send(*flags):
    for f in flags:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(0, 0, 0, f, 0, None)
        res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if res != 1:
            print("  !! SendInput failed err=%d cbSize=%d" % (
                ctypes.get_last_error(), ctypes.sizeof(INPUT)))
        time.sleep(0.05)


def move_abs(x, y):
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    nx = int(x * 65535 / (sw - 1))
    ny = int(y * 65535 / (sh - 1))
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi = MOUSEINPUT(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, None)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    time.sleep(0.2)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    x, y = int(sys.argv[1]), int(sys.argv[2])
    right = "--r" in sys.argv
    only_move = "--move" in sys.argv

    print("screen:", user32.GetSystemMetrics(0), "x", user32.GetSystemMetrics(1))
    move_abs(x, y)
    if only_move:
        print("moved to", x, y)
        return 0

    if right:
        send(MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
    else:
        send(MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    print("clicked", x, y, "right" if right else "left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
