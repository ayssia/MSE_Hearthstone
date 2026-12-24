"""向炉石窗口发送按键（SendInput 全局模拟，需窗口前台）。

踩过的坑：
  1) INPUT 结构在 x64 上必须是 40 字节（type 4 + padding 4 + union 32）。如果 union
     里只放 KEYBDINPUT（24 字节），sizeof 会算成 32，SendInput 直接返回 0 失败，
     按键一个都送不进游戏 —— 症状就是「脚本按了但游戏没反应」。union 必须同时放
     MOUSEINPUT(32) 才能把 sizeof 撑到 40。
  2) 游戏窗口被别的窗口盖住时 Unity 会暂停 Update，抢到前台后要等一会儿再发键。

用法：
    python send_key.py F6 --focus
"""
import ctypes
import sys
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0
SW_RESTORE = 9

VK = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "ESC": 0x1B, "SPACE": 0x20, "ENTER": 0x0D, "TAB": 0x09,
    "HOME": 0x24, "END": 0x23, "INSERT": 0x2D, "DELETE": 0x2E,
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]


def find_game_window():
    hits = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        if n > 0:
            user32.GetWindowTextW(hwnd, buf, n + 1)
        # 客户端标题是本地化的（中文版为「炉石传说」），认类名最稳
        if cls.value == "UnityWndClass":
            hits.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return hits


def force_foreground(hwnd):
    """后台进程直接 SetForegroundWindow 会被系统静默拒绝，先模拟一次 Alt 再用
    AttachThreadInput 挂到目标线程的输入队列上。"""
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
    user32.ShowWindow(hwnd, SW_RESTORE)
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tg_tid = user32.GetWindowThreadProcessId(hwnd, None)
    attached = False
    if fg_tid and tg_tid and fg_tid != tg_tid:
        attached = bool(user32.AttachThreadInput(fg_tid, tg_tid, True))
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(hwnd)
    if attached:
        user32.AttachThreadInput(fg_tid, tg_tid, False)
    time.sleep(0.4)
    return user32.GetForegroundWindow() == hwnd


def send_vk(vk):
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    for flags in (0, KEYEVENTF_KEYUP):
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, None)
        res = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if res != 1:
            print("  !! SendInput failed err=%d cbSize=%d" % (
                ctypes.get_last_error(), ctypes.sizeof(INPUT)))
        time.sleep(0.03)


KEYEVENTF_UNICODE = 0x0004


def send_text(text):
    """逐字符发 KEYEVENTF_UNICODE（wVk=0, wScan=码点）。

    这样能绕过输入法直接给 Unity 的输入框塞任意 Unicode（中文、符号都能进），
    不需要切输入法、也不依赖剪贴板。
    """
    n = 0
    for ch in text:
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.u.ki = KEYBDINPUT(0, ord(ch), flags, 0, None)
            if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1:
                n += 1
            else:
                print("  !! unicode SendInput failed ch=%r err=%d"
                      % (ch, ctypes.get_last_error()))
        time.sleep(0.05)
    print("sent text %r (%d events)" % (text, n))
    return n


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    key = sys.argv[1].upper()
    vk = VK.get(key)
    if vk is None and len(key) == 1:
        vk = ord(key)
    if vk is None and key.startswith("TEXT="):
        vk = -1
    if vk is None:
        print("unknown key:", key)
        return 2

    wins = find_game_window()
    print("windows:", wins, "| INPUT size:", ctypes.sizeof(INPUT))
    if "--focus" in sys.argv and wins:
        ok = force_foreground(wins[0][0])
        print("foreground ok:", ok, "hwnd:", user32.GetForegroundWindow())
        time.sleep(1.5)

    if key.startswith("TEXT="):
        send_text(sys.argv[1][5:])
        return 0

    send_vk(vk)
    print("sent", key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
