"""在收藏网格里按页扫描，找一张双种族卡（Multi_RacePlate 被启用）。

背景：双种族条用的是 `RootObject/Multi_RacePlate_mesh`（网格
AllyInHand_DualTribePlate_mesh、图集 Multitribe_HSBG_Nameplates），
`Actor.UpdateRace` 在 raceCount>1 时把它 SetActive(true)、把单种族条关掉。
网格里每张小卡也是完整 Actor，所以**不用悬停**，一次 render dump 就能看出
这一页有没有双种族卡：哪一行 enabled=1 就是。

用法：
    python scan_pages.py --pages 12            # 从当前页往后翻，最多 12 页
    python scan_pages.py --pages 5 --settle 1.5
找到就打印页号 + 该卡在屏幕上的矩形，并把 dump 目录名打出来。
"""
import glob
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "runtime_dump"))
PY = sys.executable

# 收藏网格右下角的翻页箭头（客户区 1920x1080 坐标）
NEXT_ARROW = (1276, 507)


def arg(name, default):
    for i, a in enumerate(sys.argv):
        if a == name and i + 1 < len(sys.argv):
            return type(default)(sys.argv[i + 1])
    return default


def cmd(name, wait=1.0):
    with open(os.path.join(OUT, "cmd.txt"), "w") as fh:
        fh.write(name)
    time.sleep(wait)


def newest_dump():
    hits = [p for p in glob.glob(os.path.join(OUT, "render_*.tsv"))]
    hits.sort(key=os.path.getmtime)
    return hits[-1] if hits else None


def wait_new_dump(prev, timeout=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        p = newest_dump()
        if p and p != prev:
            time.sleep(0.3)
            return p
        time.sleep(0.25)
    return None


def find_multi(tsv):
    """返回 (是否找到, 命中的行, 该页双种族条数量)。"""
    hits = []
    with open(tsv, encoding="utf-8", errors="replace") as fh:
        next(fh, None)
        for line in fh:
            if "Multi_RacePlate_mesh" not in line:
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 15:
                continue
            enabled = cols[1] == "1"
            visible = cols[2] == "1"
            if enabled or visible:
                hits.append(cols)
    return hits


def main():
    pages = arg("--pages", 10)
    settle = arg("--settle", 1.2)
    prev = newest_dump()
    for i in range(pages):
        cmd("dump", 0.6)
        p = wait_new_dump(prev)
        if p is None:
            print("!! dump 超时（第 %d 页）" % (i + 1))
            return 3
        prev = p
        hits = find_multi(p)
        print("页 %2d  %s  dual=%d" % (i + 1, os.path.basename(p), len(hits)))
        if hits:
            for c in hits:
                print("    ", c[4])
                print("     rect:", c[14] if len(c) > 14 else "")
            print("\n>>> 找到！dump = %s" % p)
            return 0
        subprocess.check_call([PY, os.path.join(HERE, "drive.py"), "click",
                               str(NEXT_ARROW[0]), str(NEXT_ARROW[1]), "--unity"],
                              stdout=subprocess.DEVNULL)
        time.sleep(settle)
    print("扫完 %d 页没找到" % pages)
    return 1


if __name__ == "__main__":
    sys.exit(main())
