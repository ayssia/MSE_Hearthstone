"""按「客户区坐标」点击（坐标与游戏内截图 1920x1080 一一对应）。

要点：
  炉石窗口未必全屏，也不一定在 (0,0)。本脚本用 ClientToScreen 把客户区原点
  换算到屏幕坐标再加偏移，因此可以直接把截图上的像素坐标丢进来。

用法：
    python click_at.py 1228 960          # 点截图 (1228,960)
    python click_at.py 1228 960 --move   # 只移动（用于悬停）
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


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]


def game_window():
    hit = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, cls, 256)
        if cls.value == "UnityWndClass" and user32.IsWindowVisible(h):
            hit.append(h)
        return True

    user32.EnumWindows(cb, 0)
    return hit[0] if hit else None


def client_origin(hwnd):
    """客户区左上角在屏幕上的坐标。"""
    p = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return p.x, p.y, r.right, r.bottom


def send_mouse(flags, dx=0, dy=0):
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = MOUSEINPUT(dx, dy, 0, flags, 0, None)
    res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if res != 1:
        print("  !! SendInput failed err=%d" % ctypes.get_last_error())


def move_to(x, y):
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
               int(x * 65535 / (sw - 1)), int(y * 65535 / (sh - 1)))


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    cx, cy = int(sys.argv[1]), int(sys.argv[2])
    right = "--r" in sys.argv
    only_move = "--move" in sys.argv

    hwnd = game_window()
    if hwnd is None:
        print("game window not found")
        return 1
    ox, oy, cw, ch = client_origin(hwnd)
    sx, sy = ox + cx, oy + cy
    print("client %dx%d at (%d,%d) -> screen (%d,%d)" % (cw, ch, ox, oy, sx, sy))
    if not (0 <= cx < cw and 0 <= cy < ch):
        print("  !! 目标超出客户区，坐标会打在窗口外")

    move_to(sx, sy)
    time.sleep(0.35)
    if only_move:
        print("moved")
        return 0

    if right:
        send_mouse(MOUSEEVENTF_RIGHTDOWN)
        time.sleep(0.05)
        send_mouse(MOUSEEVENTF_RIGHTUP)
    else:
        send_mouse(MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.05)
        send_mouse(MOUSEEVENTF_LEFTUP)
    print("clicked", cx, cy)
    return 0


if __name__ == "__main__":
    sys.exit(main())
