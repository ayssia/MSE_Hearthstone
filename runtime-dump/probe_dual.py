"""在收藏网格的 8 个格子上逐个悬停，找出哪一张是双种族卡。

判据：悬停后 `CurrentBigActor/RootObject/Multi_RacePlate_mesh` 的 enabled=1
（`Actor.UpdateRace` 在 raceCount>1 时才会把它打开，见 Actor.UpdateRace）。

用法：
    python probe_dual.py                 # 扫当前页 8 格
    python probe_dual.py --next 3        # 扫 3 页（每页扫完自动翻页）
"""
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "runtime_dump"))
PY = sys.executable

# 当前布局下 8 个卡格中心（客户区 1920x1080）
CELLS = [(292, 270), (532, 270), (758, 270), (982, 270),
         (292, 562), (532, 562), (758, 562), (982, 562)]
NEXT_ARROW = (1276, 507)


def arg(name, default):
    for i, a in enumerate(sys.argv):
        if a == name and i + 1 < len(sys.argv):
            return type(default)(sys.argv[i + 1])
    return default


def newest():
    h = glob.glob(os.path.join(OUT, "render_*.tsv"))
    h.sort(key=os.path.getmtime)
    return h[-1] if h else None


def dump():
    prev = newest()
    with open(os.path.join(OUT, "cmd.txt"), "w") as fh:
        fh.write("dump")
    t0 = time.time()
    while time.time() - t0 < 20:
        p = newest()
        if p and p != prev:
            time.sleep(0.35)
            return p
        time.sleep(0.2)
    return None


def big_multi(tsv):
    with open(tsv, encoding="utf-8", errors="replace") as fh:
        next(fh, None)
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < 5:
                continue
            if c[4] == "CurrentBigActor/RootObject/Multi_RacePlate_mesh":
                return c[1] == "1"
    return False


def drive(*args):
    subprocess.check_call([PY, os.path.join(HERE, "drive.py")] + [str(a) for a in args],
                          stdout=subprocess.DEVNULL)


def main():
    pages = arg("--next", 1)
    for pg in range(pages):
        for i, (x, y) in enumerate(CELLS):
            drive("move", x, y, "--unity")
            time.sleep(float(arg("--settle", 0.9)))
            p = dump()
            if p is None:
                print("  dump 超时 cell%d" % (i + 1))
                continue
            if big_multi(p):
                print(">>> 第 %d 页 第 %d 格是双种族卡！  cell=(%d,%d)  dump=%s"
                      % (pg + 1, i + 1, x, y, os.path.basename(p)))
                return 0
            print("  页 %d cell %d  unit(no)" % (pg + 1, i + 1))
        drive("click", NEXT_ARROW[0], NEXT_ARROW[1], "--unity")
        time.sleep(1.3)
    print("本批未找到")
    return 1


if __name__ == "__main__":
    sys.exit(main())
