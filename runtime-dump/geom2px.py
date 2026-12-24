"""用运行时几何（geom_*.json）把每个部件换算到卡牌 native 像素坐标。

解决什么问题：
  prefab 静止姿态 ≠ 运行时姿态（宝石带 Animation、被代码改 scale/position），
  所以离线按 prefab 摆出来的宝石会「尺寸偏大、位置偏上」。
  这里直接用游戏里当前的顶点 + 世界矩阵，落到卡底本地坐标，再按 671x950 归一化。

用法：python geom2px.py [geom_file.json]
"""
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DUMP = os.path.join(os.path.dirname(HERE), "runtime_dump")
CARD_W, CARD_H = 671, 950          # 客户端 native 卡面尺寸


def latest():
    return sorted(glob.glob(os.path.join(DUMP, "geom_*.json")), key=os.path.getmtime)[-1]


def mat(m):
    return np.array(m, dtype=np.float64)


def verts_of(item):
    if "verts" not in item:
        return np.zeros((0, 3))
    v = np.array(item["verts"], dtype=np.float64).reshape(-1, 3)
    if len(v) == 0:
        return v
    v4 = np.hstack([v, np.ones((len(v), 1))])
    return (mat(item["matrix"]) @ v4.T).T[:, :3]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else latest()
    d = json.load(open(path, encoding="utf-8"))
    items = {i["path"]: i for i in d["items"]}
    print("### file:", os.path.basename(path), "| root:", d["root"])

    card = items.get(d["root"] + "/RootObject/Mesh")
    if card is None:
        raise SystemExit("找不到卡底 Mesh")

    # 卡底本地坐标：用卡底 mesh 顶点的本地 AABB 作为 671x950 的映射框
    cv = np.array(card["verts"], dtype=np.float64).reshape(-1, 3)
    cmin, cmax = cv.min(axis=0), cv.max(axis=0)
    print("卡底 mesh 本地 bounds: min=%s max=%s  size=%s" % (
        cmin.round(4), cmax.round(4), (cmax - cmin).round(4)))

    def to_px(item):
        """世界顶点 -> 卡底本地 -> native 像素（左上原点，y 向下）"""
        wv = verts_of(item)
        if len(wv) == 0:
            return None
        inv = np.linalg.inv(mat(card["matrix"]))
        wv4 = np.hstack([wv, np.ones((len(wv), 1))])
        lv = (inv @ wv4.T).T[:, :3]
        px = (lv[:, 0] - cmin[0]) / (cmax[0] - cmin[0]) * CARD_W
        py = (cmax[2] - lv[:, 2]) / (cmax[2] - cmin[2]) * CARD_H
        return np.stack([px, py], axis=1)

    print("\n%-46s %8s %8s %8s %8s" % ("部件", "x0", "y0", "w", "h"))
    print("-" * 84)
    targets = [p for p in items if any(k in p for k in (
        "Gem_Mana", "Gem_Attack", "Gem_Health", "RarityGemFrame", "RarityGem",
        "AttackUberText", "CostUberText", "HealthUberText",
        "NameBanner_mesh", "Description_mesh", "RacePlate_mesh", "PortraitFrame_mesh"))]
    for p in sorted(targets):
        px = to_px(items[p])
        if px is None or len(px) < 3:
            print("%-46s (no verts)" % p[-46:])
            continue
        x0, y0 = px.min(axis=0)
        x1, y1 = px.max(axis=0)
        print("%-46s %8.1f %8.1f %8.1f %8.1f" % (p.replace(d["root"] + "/RootObject/", "")[-46:],
                                                  x0, y0, x1 - x0, y1 - y0))

    # 单独把三颗宝石 + 稀有度宝石的 UV 范围打出来（判断用的是贴图哪一块）
    print("\nUV 覆盖范围（用于判断贴图取样区域）：")
    for p in sorted(items):
        if not any(k in p for k in ("Gem_Mana", "Gem_Attack", "Gem_Health", "RarityGem")):
            continue
        it = items[p]
        uv = np.array(it["uvs"], dtype=np.float64).reshape(-1, 2)
        if len(uv) == 0:
            continue
        print("  %-44s u=[%.3f,%.3f] v=[%.3f,%.3f]  mat=%s" % (
            p.replace(d["root"] + "/RootObject/", "")[-44:],
            uv[:, 0].min(), uv[:, 0].max(), uv[:, 1].min(), uv[:, 1].max(),
            it["materials"]))


if __name__ == "__main__":
    main()
