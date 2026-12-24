"""批量打开双种族大卡，抓 UberText 真值 + 条带材质，挑出「普通卡」那一套。

为什么需要：运行时 dump 到的那张 冰喉 是金卡，`Multi_RacePlate_mesh` 挂的是
`Multitribe_Nameplates_HSBG_Gold` + `_Premium_mesh`，节点缩放也和普通卡不同
（prefab 里普通 1.0608 / 金卡 1.11896）。MSE 模板要做的是**普通卡**。

流程（一张卡一轮）：
  清空搜索框 → 输入卡名 → 右键第一格放大 → fontdump + treedump → 解析
输出的关键列：材质名（Normal/Gold/Diamond）、fontSize、box、lineSpacing、
charSize、localPos、localScale。

用法：
    python probe_dual_cards.py 机械袋鼠 自爆绵羊 鱼人木乃伊
"""
import glob
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "runtime_dump"))
sys.path.insert(0, HERE)

import drive                      # noqa: E402
import send_key as SK             # noqa: E402

SEARCH_X = (1085, 982)            # 搜索框右侧的清除按钮
SEARCH_BOX = (990, 982)
FIRST_CELL = (355, 290)


def newest(pat):
    h = glob.glob(os.path.join(OUT, pat))
    h.sort(key=os.path.getmtime)
    return h[-1] if h else None


def wait_dir(prev, pat, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        p = newest(pat)
        if p and p != prev:
            time.sleep(0.4)
            return p
        time.sleep(0.25)
    return None


def cmd(name, pat, wait=6.0):
    prev = newest(pat)
    with open(os.path.join(OUT, "cmd.txt"), "w") as fh:
        fh.write(name)
    p = wait_dir(prev, pat)
    if p is None:
        time.sleep(wait)
        p = newest(pat)
    return p


def search(name):
    drive.focus()
    drive.click(*SEARCH_X, unity=True)
    time.sleep(0.6)
    drive.click(*SEARCH_BOX, unity=True)
    time.sleep(0.5)
    SK.send_text(name)
    time.sleep(1.5)
    drive.rclick(*FIRST_CELL, unity=True)
    time.sleep(1.8)


def read_texts(d):
    p = os.path.join(d, "texts.tsv")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            c = line.rstrip("\n").split("\t")
            if len(c) < len(head):
                continue
            row = dict(zip(head, c))
            if row["path"].endswith("Multi_RaceUberText"):
                return row
    return None


def read_tree_mats(d):
    p = os.path.join(d, "tree.tsv")
    if not os.path.exists(p):
        return ""
    txt = open(p, encoding="utf-8", errors="replace").read()
    mats = set(re.findall(r"Multitribe_Nameplates_HSBG_\w+", txt)) | \
        set(re.findall(r"AllyInHand_DualTribePlate\w*_mesh", txt)) | \
        set(re.findall(r"Card_InHand_Ally_\w*DualTribe\w*_mesh", txt))
    return ", ".join(sorted(mats)) or "（没有 Multitribe 材质/网格 → 不是双种族）"


def main():
    names = sys.argv[1:]
    if not names:
        names = ["机械袋鼠", "自爆绵羊", "鱼人木乃伊", "机械异种蝎", "莫尔葛工匠"]
    for nm in names:
        print("\n=== %s" % nm)
        search(nm)
        src = cmd("fontdump", "font_*")
        tree = cmd("treedump", "tree_*")
        row = read_texts(src) if src else None
        print("  材质/网格:", read_tree_mats(tree) if tree else "?")
        if not row:
            print("  !! 没有 Multi_RaceUberText（这张可能不是双种族，或者放大失败）")
            continue
        print("  text=%r  fontSize=%s charSize=%s box=%sx%s lineSpacing=%s localScale=%s"
              % (row["tmText"], row["fontSize"], row["tmCharSize"], row["width"],
                 row["height"], row["lineSpacing"], row["localScale"]))
        print("  localPos=%s  color=%s" % (row["localPos"], row["textColor"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
