"""Compare v2 reference renderer directly against real Hearthstone client runtime dumps.

Measures:
1. Client NameUberText RenderTexture (300x47 / 300x44) vs our _render_name_rt()
2. Side-by-side 540x670 visual comparison (Client screenshot vs v2 renderer)

Usage:
    python src/renderer/compare_client.py
"""
import glob
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from card_renderer import render_card  # noqa: E402
from text_render import _render_name_rt, load_specs  # noqa: E402

DUMP_DIR = os.path.join(ROOT, "runtime_dump", "cards")
OUT_DIR = os.path.join(ROOT, "out")


def measure_rt(arr):
    a = arr[:, :, 3]
    ys, xs = np.where(a >= 64)
    if len(xs) == 0:
        return None
    wmask = (a >= 200) & (arr[:, :, 0] >= 180) & (arr[:, :, 1] >= 180) & (arr[:, :, 2] >= 180)
    wys, wxs = np.where(wmask)
    ink_w, ink_h = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
    core_w = int(wxs.max() - wxs.min() + 1) if len(wxs) else 0
    core_h = int(wys.max() - wys.min() + 1) if len(wys) else 0
    cy = float((ys.min() + ys.max()) * 0.5)
    return {
        "rt_wh": (arr.shape[1], arr.shape[0]),
        "ink": (ink_w, ink_h),
        "core": (core_w, core_h),
        "cy": cy,
        "stroke_y": (ink_h - core_h) * 0.5,
    }


def extract_card_from_dump(folder_name):
    base = os.path.join(DUMP_DIR, folder_name)
    txts = sorted(glob.glob(os.path.join(base, "**", "text.json"), recursive=True))
    rts = sorted(glob.glob(os.path.join(base, "**", "x_300x*.png"), recursive=True))
    shots = sorted(glob.glob(os.path.join(base, "shot_cmd_*.png")))
    # Pick the clean shot (not textsame/same) if available
    clean_shots = [s for s in shots if "same" not in os.path.basename(s)]
    shot_path = clean_shots[0] if clean_shots else (shots[0] if shots else None)
    data = json.load(open(txts[0], encoding="utf-8")) if txts else {}
    return data, (rts[0] if rts else None), shot_path


def main():
    specs = load_specs()
    print("=== 1. Client Name RT vs v2 _render_name_rt() ===")
    for folder, ctype in [
        ("长文本法术1", "spell"),
        ("双种族-元素／鱼人", "minion"),
        ("长文本1", "minion"),
    ]:
        data, rt_path, shot_path = extract_card_from_dump(folder)
        name = ""
        tm_fs = tm_cs = None
        for it in data.get("texts", []):
            if "NameUberText" in it.get("path", ""):
                name = it.get("text", "")
                tm_fs = it.get("tm", {}).get("fontSize")
                tm_cs = it.get("tm", {}).get("characterSize")
                break
        if rt_path and name:
            cli = measure_rt(np.array(Image.open(rt_path).convert("RGBA")))
            ours_3x = _render_name_rt(name, specs[ctype]["uber_texts"]["name"], rt_scale=1, ss=4)
            ours = measure_rt(ours_3x)
            print(f"\n[{ctype}] {folder} -> {name!r} (tm fs={tm_fs}, cs={tm_cs})")
            print(f"  CLIENT RT {cli['rt_wh']}: ink={cli['ink']} core={cli['core']} cy={cli['cy']:.1f} stroke_y={cli['stroke_y']:.2f}")
            print(f"  OURS   RT {ours['rt_wh']}: ink={ours['ink']} core={ours['core']} cy={ours['cy']:.1f} stroke_y={ours['stroke_y']:.2f}")

    print("\n=== 2. Dump card fields for direct comparison ===")
    compare_cards = []
    for folder, ctype, cls, rarity in [
        ("双种族-元素／鱼人", "minion", "shaman", "common"),
        ("长文本1", "minion", "dh", "legendary"),
        ("长文本法术1", "spell", "mage", "rare"),
    ]:
        data, _, shot_path = extract_card_from_dump(folder)
        fields = {"type": ctype, "cls": cls, "rarity": rarity}
        races = []
        for it in data.get("texts", []):
            leaf = it.get("path", "").split("/")[-1]
            t = it.get("text", "")
            if leaf == "NameUberText":
                fields["name"] = t
            elif leaf == "PowersUberText":
                fields["text"] = t
            elif leaf == "CostUberText":
                fields["cost"] = t
            elif leaf == "AttackUberText":
                fields["attack"] = t
            elif leaf == "HealthUberText":
                fields["health"] = t
            elif leaf in ("RaceUberText", "Multi_RaceUberText") and t.strip():
                races.append((leaf, t.strip()))
        # Prefer Multi_RaceUberText if present and contains newline
        if races:
            multi = [t for lf, t in races if lf == "Multi_RaceUberText" and "\n" in t]
            fields["race"] = multi[0] if multi else races[0][1]
        print(f"  {folder}: {fields}")
        if shot_path:
            compare_cards.append((folder, fields, shot_path))

    # Build side-by-side visual compare image (Client screenshot crop | v2 render)
    # In SoloStone collection big-card shot (1920x1080), card is centered horizontally around x=450..900 or center;
    # let's detect exact card crop via screenshot brightness/known collection modal region or save full card crop.
    rows = []
    for folder, fields, shot_path in compare_cards:
        ours_im = render_card(fields)
        shot = Image.open(shot_path).convert("RGBA")
        # Save a simple height-matched crop around the big card in collection inspect view
        # Find where the big card sits by looking at non-dark / high-saturation center area?
        # Even better: check shot size and crop the center big-card area (~x=480..1080 or proportional)
        sw, sh = shot.size
        # In 1920x1080 collection inspect view, big card is left-of-center (~x=470..960, y=170..890)
        # Let's include a tight 540x670 scaled crop using rootBounds from text.json if available, or simple crop!
        # In 1920x1080 collection inspect view, CurrentBigActor sits around x=[650, 1265], y=[95, 860]
        crop = shot.crop((645, 95, 1265, 865)).resize((540, 670), Image.BICUBIC)
        pair = Image.new("RGBA", (540 * 2, 670), (20, 22, 26, 255))
        pair.paste(crop, (0, 0))
        pair.paste(ours_im, (540, 0), ours_im)
        d = ImageDraw.Draw(pair)
        d.text((12, 10), f"CLIENT SHOT: {folder}", fill=(255, 255, 0, 255))
        d.text((552, 10), f"V2 RENDER: {fields.get('name')}", fill=(0, 255, 160, 255))
        rows.append(pair)

    if rows:
        out = Image.new("RGBA", (540 * 2, 670 * len(rows)), (20, 22, 26, 255))
        for i, r in enumerate(rows):
            out.paste(r, (0, i * 670))
        out_path = os.path.join(OUT_DIR, "m2_vs_client_compare.png")
        out.save(out_path)
        print(f"\nSaved comparison -> {out_path}")


if __name__ == "__main__":
    main()
