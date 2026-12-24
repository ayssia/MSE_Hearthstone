"""Inspect CardmonyOS 540x670 PNG assets and verify alignment against client geometry.

Usage:
    python src/calibrator/probe_cardmonyos.py
"""
import glob
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IMG_DIR = os.path.join(ROOT, "vendor", "CardmonyOS", "src", "assets", "img")

KEY_LAYERS = [
    "minion-warlock.png",
    "minion-name.png",
    "minion-text.png",
    "minion-race.png",
    "minion-second-race.png",
    "minion-atk.png",
    "minion-hp.png",
    "cost.png",
    "minion-dragon.png",
    "minion-ra-base.png",
    "spell-mage.png",
    "spell-name.png",
    "spell-text.png",
    "spell-race.png",
    "weapon-warrior.png",
    "weapon-name.png",
    "weapon-text.png",
    "weapon-atk.png",
    "weapon-hp.png",
    "location-mage.png",
    "location-name.png",
    "location-text.png",
    "hero-mage.png",
    "hero-name.png",
    "hero-text.png",
    "hero-hp.png",
    "power-base.png",
    "power-cost.png",
]


def alpha_bbox(path, thr=128):
    arr = np.array(Image.open(path).convert("RGBA"))
    ys, xs = np.where(arr[:, :, 3] >= thr)
    if len(xs) == 0:
        return None
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    return x0, y0, x1, y1, x1 - x0 + 1, y1 - y0 + 1


def main():
    if not os.path.isdir(IMG_DIR):
        print(f"CardmonyOS assets not found: {IMG_DIR}")
        return 1

    sizes = {}
    for p in glob.glob(os.path.join(IMG_DIR, "*.png")):
        with Image.open(p) as im:
            sizes[im.size] = sizes.get(im.size, 0) + 1

    print("=== CardmonyOS PNG size distribution ===")
    for (w, h), cnt in sorted(sizes.items(), key=lambda kv: -kv[1]):
        print(f"  {w}x{h}: {cnt} files")

    print("\n=== Key layer alpha>=128 bboxes ===")
    for name in KEY_LAYERS:
        p = os.path.join(IMG_DIR, name)
        if not os.path.exists(p):
            continue
        b = alpha_bbox(p)
        if b:
            x0, y0, x1, y1, w, h = b
            print(
                f"  {name:<26} x=[{x0:3d},{x1:3d}] y=[{y0:3d},{y1:3d}]  "
                f"size={w:3d}x{h:3d}  center=({(x0 + x1) / 2:5.1f}, {(y0 + y1) / 2:5.1f})"
            )

    # Check aspect & ppu against client Card_Hand_Ally world dimensions:
    # body width = 1.9778, body height + portrait ring top overflow = 2.8016 + 59/339.15 = 2.9756
    mb = alpha_bbox(os.path.join(IMG_DIR, "minion-warlock.png"), thr=128)
    if mb:
        w, h = mb[4], mb[5]
        ppu_x = w / 1.9778
        ppu_y = h / 2.9756
        print("\n=== Client Card_Hand_Ally vs CardmonyOS scaling ===")
        print(f"  minion-warlock: {w}x{h}  ppu_x={ppu_x:.2f}  ppu_y={ppu_y:.2f}  diff={abs(ppu_x - ppu_y) / ppu_x * 100:.2f}%")

    return 0


if __name__ == "__main__":
    sys.exit(main())
