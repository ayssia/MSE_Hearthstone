"""Build v2 showcase MSE set, headless-render via MSE 2.6.4, and compare against M2 reference.

Usage:
    python src/mse_export/verify_mse_v2.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src", "renderer"))
sys.path.insert(0, os.path.join(ROOT, "src", "mse_export"))

import build_mse_template as bmt  # noqa: E402
import card_renderer as cr  # noqa: E402

MSE_EXE = os.path.join(ROOT, "build_mse_static", "magicseteditor.exe")
SET_DIR = os.path.join(ROOT, "mse_test", "v2_showcase.mse-set")
MSE_OUT_DIR = os.path.join(ROOT, "out", "mse_v2_render")
M2_OUT_DIR = os.path.join(ROOT, "out", "m2_v2_ref")

CTYPE_ZH = {code: zh for zh, code in bmt.CARD_TYPES}
CLS_ZH = {code: zh for zh, code in bmt.CLASSES}
RAR_ZH = {code: zh for zh, code in bmt.RARITIES}
BADGE_ZH = {code: zh for zh, code in bmt.BADGES}
CAMP_ZH = {code: zh for zh, code in bmt.CAMPS}

# Map canonical rune strings ('bfu', 'bb', 'u', ...) -> MSE choice value
RUNE_CODE_TO_MSE = {}
for _grp, _items in bmt.RUNE_GROUPS:
    for _lbl, _rlist in _items:
        _code = "".join(r[0] for r in _rlist)
        RUNE_CODE_TO_MSE[_code] = f"{_grp} {_lbl}"


SHOWCASE_CARDS = [
    # ---- 6 Core Card Types ----
    {
        "group": "six_types",
        "type": "minion",
        "cls": "dk",
        "rarity": "legendary",
        "name": "冰喉",
        "cost": "7",
        "attack": "6",
        "health": "6",
        "race": "亡灵/龙",
        "text": "<b>嘲讽，亡语：</b>如果你的手牌中有龙牌，则对所有其他随从造成3点伤害。",
    },
    {
        "group": "six_types",
        "type": "spell",
        "cls": "mage",
        "rarity": "rare",
        "name": "爆炸符文",
        "cost": "3",
        "race": "火焰",
        "text": "<b>奥秘：</b>在你的对手使用一张随从牌后，对该随从造成6点伤害，超过其生命值的伤害将由对方英雄\n承受。",
    },
    {
        "group": "six_types",
        "type": "weapon",
        "cls": "warrior",
        "rarity": "epic",
        "name": "血吼",
        "cost": "7",
        "attack": "7",
        "health": "1",
        "text": "攻击随从不会消耗耐久度，改为降低1点攻击力。",
    },
    {
        "group": "six_types",
        "type": "location",
        "cls": "mage",
        "rarity": "rare",
        "name": "夜隐者圣所",
        "cost": "3",
        "health": "3",
        "text": "<b>冻结</b>一个敌方随从。召唤一个2/2的易爆骷髅。",
    },
    {
        "group": "six_types",
        "type": "hero",
        "cls": "mage",
        "rarity": "legendary",
        "name": "冰霜女巫吉安娜",
        "cost": "9",
        "armor": "5",
        "text": "<b>战吼：</b>召唤一个3/6的水元素。在本局对战的剩余时间内，你的所有元素具有<b>吸血</b>。",
    },
    {
        "group": "six_types",
        "type": "power",
        "cls": "mage",
        "rarity": "free",
        "name": "冰冷触摸",
        "cost": "2",
        "text": "<b>英雄技能</b>\n造成1点伤害。如果该英雄技能消灭了一个随从，召唤一个水元素。",
    },
    # ---- 4 Accessory Cards ----
    {
        "group": "accessories",
        "type": "minion",
        "cls": "dk",
        "rarity": "legendary",
        "name": "兵主",
        "cost": "8",
        "attack": "7",
        "health": "9",
        "race": "亡灵",
        "runes": "bfu",
        "emblem": "ttn",
        "text": "<b>泰坦</b>\n在一个技能使用后，<b>发现</b>一张对应符文的牌。",
    },
    {
        "group": "accessories",
        "type": "minion",
        "cls": "priest",
        "second_cls": "mage",
        "rarity": "epic",
        "name": "暗金教信使",
        "cost": "3",
        "attack": "2",
        "health": "2",
        "multi_tag": True,
        "camp": "kabal",
        "emblem": "msg",
        "text": "<b>战吼：</b><b>发现</b>一张法师、牧师或术士卡牌。",
    },
    {
        "group": "accessories",
        "type": "spell",
        "cls": "paladin",
        "rarity": "rare",
        "name": "神圣锻炉",
        "cost": "2",
        "race": "神圣",
        "badge": "forge",
        "emblem": "ttn",
        "text": "<b>锻造</b>\n使一个随从获得+2/+2和<b>圣盾</b>。",
    },
    {
        "group": "accessories",
        "type": "weapon",
        "cls": "rogue",
        "rarity": "common",
        "name": "走私弯刀",
        "cost": "3",
        "attack": "3",
        "health": "2",
        "badge": "tradeable",
        "emblem": "gdb",
        "mini": True,
        "text": "<b>可交易</b>\n<b>亡语：</b>抽一张牌。",
    },
]


def make_art_png(path, card_type):
    """Generate deterministic fantasy gradient portrait PNG shared by MSE and M2."""
    w, h = 512, 512
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) / 511.0
    palettes = {
        "minion":   ((130, 50, 150), (35, 18, 55)),
        "spell":    ((240, 110, 35), (65, 20, 80)),
        "weapon":   ((175, 55, 40),  (38, 28, 32)),
        "location": ((60, 145, 195), (25, 42, 72)),
        "hero":     ((80, 130, 225), (30, 36, 75)),
        "power":    ((220, 150, 45), (75, 32, 18)),
    }
    c0, c1 = palettes.get(card_type, ((120, 100, 140), (30, 30, 45)))
    r = np.sqrt((xx - 0.5) ** 2 + (yy - 0.42) ** 2) * 1.45
    t = np.clip(r, 0.0, 1.0)
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    for ch in range(3):
        arr[:, :, ch] = np.clip(c0[ch] * (1 - t) + c1[ch] * t, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path)


def fmt_field(name, val):
    if val is None or val == "":
        return ""
    s = str(val)
    if "\n" in s:
        lines = "\n".join(f"\t\t{ln}" for ln in s.split("\n"))
        return f"\t{name}:\n{lines}\n"
    return f"\t{name}: {s}\n"


def build_mse_set(target_dir=SET_DIR, bg_mode="单张"):
    if os.path.isdir(target_dir):
        shutil.rmtree(target_dir)
    os.makedirs(target_dir, exist_ok=True)

    # Create shared portrait art files per card type
    art_paths = {}
    for _, ct in bmt.CARD_TYPES:
        fn = f"art_{ct}.png"
        p = os.path.join(target_dir, fn)
        make_art_png(p, ct)
        art_paths[ct] = (fn, p)

    lines = [
        "mse version: 2.0.0\n",
        "game: HearthstoneV2\n",
        "game_version: 2.0.0\n",
        "stylesheet: cos\n",
        "stylesheet_version: 2.0.0\n",
        "set_info:\n",
        "\ttitle: HearthstoneV2 Showcase\n",
        "styling:\n",
        "\tHearthstoneV2-cos:\n",
        f"\t\t背景图片: {bg_mode}\n",
        "\t\t规则文字粗体: 手动\n",
    ]

    for c in SHOWCASE_CARDS:
        ct = c["type"]
        frame_val = CTYPE_ZH[ct] if ct == "power" else f"{CTYPE_ZH[ct]} {CLS_ZH[c.get('cls', 'neutral')]}"
        health_val = c.get("armor") if ct == "hero" else c.get("health")
        race_val = (c.get("race") or "").replace("/", "\n")
        rune_val = RUNE_CODE_TO_MSE.get(c.get("runes", ""), "无")
        badge_val = BADGE_ZH.get(c.get("badge", "none"), "无")
        camp_val = CAMP_ZH.get(c.get("camp", "none"), "无")
        sec_cls_val = CLS_ZH.get(c.get("second_cls", ""), "无")
        multi_val = "显示" if c.get("multi_tag") else "隐藏"
        emblem_val = bmt.emblem_label(c["emblem"]) if c.get("emblem") else "无"
        emblem_mini_val = "迷你系列" if c.get("mini") else "标准"

        lines.append("card:\n")
        lines.append(fmt_field("card_frame", frame_val))
        lines.append(fmt_field("second_class", sec_cls_val))
        lines.append(fmt_field("rarity", RAR_ZH[c.get("rarity", "common")]))
        lines.append(fmt_field("dragon", "自动"))
        lines.append(fmt_field("name", c["name"]))
        lines.append(fmt_field("cost", c.get("cost", "")))
        lines.append(fmt_field("attack", c.get("attack", "")))
        lines.append(fmt_field("health", health_val or ""))
        lines.append(fmt_field("rule_text", c.get("text", "")))
        lines.append(fmt_field("subtype", race_val))
        lines.append(fmt_field("image", art_paths[ct][0]))
        lines.append(fmt_field("runes", rune_val))
        lines.append(fmt_field("badge", badge_val))
        lines.append(fmt_field("multi_tag", multi_val))
        lines.append(fmt_field("camp", camp_val))
        lines.append(fmt_field("emblem", emblem_val))
        lines.append(fmt_field("emblem_mini", emblem_mini_val))

    with open(os.path.join(target_dir, "set"), "w", encoding="utf-8-sig") as f:
        f.writelines(lines)
    return art_paths


def run_mse_render(set_dir, out_dir):
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(tempfile.gettempdir(), "mse_render.txt")
    if os.path.exists(log_path):
        os.remove(log_path)
    proc = subprocess.run(
        [MSE_EXE, "--render", set_dir, out_dir],
        cwd=os.path.dirname(MSE_EXE),
        capture_output=True,
        text=True,
    )
    log_txt = ""
    if os.path.exists(log_path):
        log_txt = open(log_path, encoding="utf-8", errors="replace").read()
    return proc.returncode, proc.stdout, proc.stderr, log_txt


def make_comparison_sheet(pairs, title, out_path):
    """Build 2-row comparison sheet: top row M2 Reference, bottom row MSE 2.6.4."""
    n = len(pairs)
    hdr_h = 44
    label_h = 28
    W = n * 540
    H = hdr_h + label_h + 670 + label_h + 670
    canvas = Image.new("RGB", (W, H), (22, 24, 30))
    draw = ImageDraw.Draw(canvas)
    font_path = os.path.join(ROOT, "truth", "fonts", "BlizzardGlobal__064a3175.ttf")
    f_hdr = ImageFont.truetype(font_path, 24)
    f_lbl = ImageFont.truetype(font_path, 18)

    draw.text((16, 10), title, fill=(240, 240, 245), font=f_hdr)
    for i, (caption, m2_im, mse_im, mae) in enumerate(pairs):
        x = i * 540
        draw.text((x + 12, hdr_h + 4), f"[M2 Ref] {caption}", fill=(170, 220, 255), font=f_lbl)
        bg1 = Image.new("RGBA", (540, 670), (22, 24, 30, 255))
        bg1 = Image.alpha_composite(bg1, m2_im.convert("RGBA")).convert("RGB")
        canvas.paste(bg1, (x, hdr_h + label_h))

        y2 = hdr_h + label_h + 670
        draw.text((x + 12, y2 + 4), f"[MSE 2.6.4] {caption}  (MAE={mae:.2f})", fill=(170, 255, 195), font=f_lbl)
        bg2 = Image.new("RGBA", (540, 670), (22, 24, 30, 255))
        bg2 = Image.alpha_composite(bg2, mse_im.convert("RGBA")).convert("RGB")
        canvas.paste(bg2, (x, y2 + label_h))

    canvas.save(out_path)
    print(f"Saved comparison -> {out_path}")


def main():
    # Keep mse_test/v2_showcase.mse-set with default `单张` background for interactive GUI use
    build_mse_set(SET_DIR, bg_mode="单张")

    # Render a temporary no-bg copy for pixel-accurate card-body MAE comparison vs M2
    nobg_set = os.path.join(tempfile.gettempdir(), "v2_showcase_nobg.mse-set")
    art_paths = build_mse_set(nobg_set, bg_mode="无")

    # Warm-up render (per MSE cold-start font metric note) + actual render
    warm_dir = os.path.join(ROOT, "out", "_mse_warmup")
    rc0, _, _, _ = run_mse_render(nobg_set, warm_dir)
    if os.path.isdir(warm_dir):
        shutil.rmtree(warm_dir)

    rc, out_s, err_s, log_s = run_mse_render(nobg_set, MSE_OUT_DIR)
    print(f"MSE --render exit={rc} (warmup={rc0})")
    if out_s.strip():
        print("STDOUT:", out_s.strip())
    if err_s.strip():
        print("STDERR:", err_s.strip())
    print("--- mse_render.txt ---")
    print(log_s.strip())
    print("----------------------")

    os.makedirs(M2_OUT_DIR, exist_ok=True)
    six_pairs = []
    acc_pairs = []

    print("\nPer-card MSE vs M2 RGB MAE (over opaque card region):")
    for idx, c in enumerate(SHOWCASE_CARDS):
        c_m2 = dict(c)
        c_m2["art"] = art_paths[c["type"]][1]
        m2_im = cr.render_card(c_m2)
        m2_path = os.path.join(M2_OUT_DIR, f"{idx+1:02d}_{c['name']}.png")
        m2_im.save(m2_path)

        # Find MSE output file (MSE exports as {idx+1:02d}_{name}.png at 540x764)
        mse_path = os.path.join(MSE_OUT_DIR, f"{idx+1:02d}_{c['name']}.png")
        if not os.path.exists(mse_path):
            raise FileNotFoundError(f"Expected MSE render not found: {mse_path}")
        mse_full = Image.open(mse_path).convert("RGBA")
        # Extract the exact 540x670 card body placed at (BASE_OFF_X, BASE_OFF_Y) on white canvas
        mse_im = Image.new("RGBA", (bmt.CARD_W, bmt.CARD_H), (255, 255, 255, 255))
        mse_im.paste(mse_full, (-bmt.BASE_OFF_X, -bmt.BASE_OFF_Y))

        # Composite both over white bg (matching MSE RGB export) for apples-to-apples MAE
        bg = Image.new("RGBA", (540, 670), (255, 255, 255, 255))
        a1 = np.array(Image.alpha_composite(bg, m2_im).convert("RGB"), dtype=np.float32)
        a2 = np.array(Image.alpha_composite(bg, mse_im).convert("RGB"), dtype=np.float32)
        mask = np.array(m2_im)[:, :, 3] > 200
        mae = float(np.abs(a1[mask] - a2[mask]).mean())
        print(f"  [{idx+1:02d}] {c['type']:<8} {c['name']:<10}  MAE={mae:.2f}/255")

        entry = (f"{c['type']} {c['name']}", m2_im, mse_im, mae)
        if c["group"] == "six_types":
            six_pairs.append(entry)
        else:
            acc_pairs.append(entry)

    make_comparison_sheet(
        six_pairs,
        "M3 Verification: 6 Card Types — M2 Python Reference (Top) vs MSE 2.6.4 Engine (Bottom)",
        os.path.join(ROOT, "out", "m3_six_types_mse_vs_m2.png"),
    )
    make_comparison_sheet(
        acc_pairs,
        "M3 Verification: Accessories & Watermarks — M2 Python Reference (Top) vs MSE 2.6.4 Engine (Bottom)",
        os.path.join(ROOT, "out", "m3_accessories_mse_vs_m2.png"),
    )


if __name__ == "__main__":
    main()
