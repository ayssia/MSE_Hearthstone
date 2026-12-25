"""Build the brand-new HearthstoneV2 MSE 2.6.4 game & style packages from CardmonyOS + client truth.

Generates:
    <out>/HearthstoneV2.mse-game/
    <out>/HearthstoneV2-cos.mse-style/

Single sources of truth:
    - truth/specs/card_specs.json       (exact client 3D prefab geometry & UberText metrics)
    - vendor/CardmonyOS/src/assets/img/ (330 official 540x670 card art layers)

Usage:
    python src/mse_export/build_mse_template.py
    python src/mse_export/build_mse_template.py --out build_mse_static/data --also MSE2018/data
"""
import argparse
import glob
import json
import math
import os
import shutil
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src", "renderer"))

import card_renderer as cr  # noqa: E402
import text_render as tr  # noqa: E402

SPEC_PATH = os.path.join(ROOT, "truth", "specs", "card_specs.json")
COS_IMG_DIR = os.path.join(ROOT, "vendor", "CardmonyOS", "src", "assets", "img")
BG_SRC_DIR = os.path.join(ROOT, "MSE2018", "data", "hearthstone-watermarks.mse-include", "bg")

# Card body stays strictly 540x670 (exact CardmonyOS + client truth); canvas is expanded
# vertically to 1:sqrt(2) (540x764). Default card placement is centered (+47y) then
# fine-tuned (+3x, -8y) -> (3, 39) to align cleanly inside the 1:sqrt(2) frame border.
CARD_W, CARD_H = 540, 670
CANVAS_W = 540
CANVAS_H = int(round(CANVAS_W * math.sqrt(2.0)))  # 764 (764/540 = 1.4148 ~= sqrt(2))
BASE_OFF_X = 3
BASE_OFF_Y = (CANVAS_H - CARD_H) // 2 - 8         # 47 - 8 = 39

# Background choices matching legacy hearthstone-watermarks.mse-include/background-names
BG_GROUPS = [
    ("A2x1", 2),
    ("B2x1", 2),
    ("C2x1", 2),
    ("D2x1", 2),
    ("E2x1", 2),
    ("F2x1", 2),
    ("G2x1", 2),
    ("H2x1", 2),
    ("I2x1", 2),
    ("A3x1", 3),
    ("A3x2", 6),
    ("A4x1", 4),
    ("A4x2", 8),
    ("A5x2", 10),
]

# 6 card types: (zh label, internal code)
CARD_TYPES = [
    ("随从", "minion"),
    ("法术", "spell"),
    ("武器", "weapon"),
    ("地标", "location"),
    ("英雄", "hero"),
    ("英雄技能", "power"),
]

# 12 Hearthstone classes: (zh label, CardmonyOS code)
CLASSES = [
    ("中立", "neutral"),
    ("死亡骑士", "dk"),
    ("恶魔猎手", "dh"),
    ("德鲁伊", "druid"),
    ("猎人", "hunter"),
    ("法师", "mage"),
    ("圣骑士", "paladin"),
    ("牧师", "priest"),
    ("潜行者", "rogue"),
    ("萨满祭司", "shaman"),
    ("术士", "warlock"),
    ("战士", "warrior"),
]

RARITIES = [
    ("免费", "free"),
    ("普通", "common"),
    ("稀有", "rare"),
    ("史诗", "epic"),
    ("传说", "legendary"),
]

BADGES = [
    ("无", "none"),
    ("可交易", "tradeable"),
    ("锻造", "forge"),
    ("备战", "prepare"),
]

CAMPS = [
    ("无", "none"),
    ("污手党", "goons"),
    ("暗金教", "kabal"),
    ("玉莲帮", "lotus"),
    ("星灵", "protoss"),
    ("人类", "terran"),
    ("异虫", "zerg"),
]

# All 19 canonical Death Knight rune combinations (Blood -> Frost -> Unholy)
RUNE_GROUPS = [
    ("1符文", [
        ("鲜血 (B)", ["blood"]),
        ("冰霜 (F)", ["frost"]),
        ("邪恶 (U)", ["unholy"]),
    ]),
    ("2符文", [
        ("双鲜血 (BB)", ["blood", "blood"]),
        ("血冰 (BF)", ["blood", "frost"]),
        ("血邪 (BU)", ["blood", "unholy"]),
        ("双冰霜 (FF)", ["frost", "frost"]),
        ("冰邪 (FU)", ["frost", "unholy"]),
        ("双邪恶 (UU)", ["unholy", "unholy"]),
    ]),
    ("3符文", [
        ("三鲜血 (BBB)", ["blood", "blood", "blood"]),
        ("二血一冰 (BBF)", ["blood", "blood", "frost"]),
        ("二血一邪 (BBU)", ["blood", "blood", "unholy"]),
        ("一血二冰 (BFF)", ["blood", "frost", "frost"]),
        ("血冰邪 (BFU)", ["blood", "frost", "unholy"]),
        ("一血二邪 (BUU)", ["blood", "unholy", "unholy"]),
        ("三冰霜 (FFF)", ["frost", "frost", "frost"]),
        ("二冰一邪 (FFU)", ["frost", "frost", "unholy"]),
        ("一冰二邪 (FUU)", ["frost", "unholy", "unholy"]),
        ("三邪恶 (UUU)", ["unholy", "unholy", "unholy"]),
    ]),
]

# Friendly Chinese labels for expansion emblems (fallback to uppercase code if unknown)
EMBLEM_ZH = {
    "classic": "经典",
    "legacy": "怀旧",
    "naxx": "纳克萨玛斯",
    "gvg": "地精大战侏儒",
    "brm": "黑石山的火焰",
    "tgt": "冠军的试炼",
    "loe": "探险者协会",
    "og": "上古之神的低语",
    "kara": "卡拉赞之夜",
    "msg": "龙争虎斗加基森",
    "ung": "勇闯安戈洛",
    "kft": "冰封王座的骑士",
    "k&c": "狗头人与地下世界",
    "ww": "女巫森林",
    "bp": "砰砰计划",
    "rr": "拉斯塔哈的大乱斗",
    "ros": "暗影崛起",
    "sou": "奥丹姆奇兵",
    "dod": "巨龙降临",
    "aoo": "外域的灰烬",
    "sa": "通灵学园",
    "dmf": "疯狂的暗月马戏团",
    "fitb": "贫瘠之地的锤炼",
    "uis": "暴风城下的集结",
    "fav": "奥特兰克的决裂",
    "vsc": "探寻沉没之城",
    "mcn": "纳斯利亚堡的悬案",
    "mlk": "巫妖王的进军",
    "fol": "传奇音乐节",
    "ttn": "泰坦诸神",
    "sitb": "决战荒芜之地",
    "tww": "威兹班的工坊",
    "pip": "胜地历险记",
    "gdb": "深暗领域",
    "ted": "漫游翡翠梦境",
    "tlc": "安戈洛龟途",
    "att": "穿越时间流",
    "cat": "大地的裂变",
    "cot": "时光之穴",
    "dhi": "恶魔猎手新兵",
    "poa": "阿尔萨斯之路",
    "event": "活动",
    "event-old": "旧活动",
    "cs2021": "核心2021",
    "cs2022": "核心2022",
    "cs2023": "核心2023",
    "cs2024": "核心2024",
    "cs2025": "核心2025",
    "cs2026": "核心2026",
}

# MSE Typography constants verified on 2.6.4 + BlizzardGlobal / BelweNumbers / AR LisuGB
FONT_NAME = "文鼎中隶.ttf"
FONT_DESC = "BlizzardGlobal.ttf"
FONT_NUM = "BelweNumbers.ttf"

DESC_PITCH_RATIO = 1.127
DESC_CELL_RATIO = 1.170
DESC_LINE_MULT = round(DESC_PITCH_RATIO / DESC_CELL_RATIO, 4)  # 0.9632
DESC_BOLD_STROKE = 0.3685  # exact client bold dilation: 1.00px / 40.70pt * 15 = 0.568px Euclidean at 540x670 (4x supersampled)

RACE_CELL_RATIO = 1.0187
DUAL_RACE_PITCH = 0.855
DUAL_RACE_LINE_MULT = round(DUAL_RACE_PITCH / RACE_CELL_RATIO, 4)  # 0.8393

# Initial GDI line-box -> ink-center shift for BelweNumbers at 540x670
# Scaled proportionally from v1 verified 339.15ppu calibration (shift_v1 / em_v1)
# v1: cost 12.0/199.95=0.0600, attack 11.0/184.49=0.0596, health 9.0/181.80=0.0495
NUM_GDI_SHIFT_FRAC = {
    "cost":   (-0.0025, 0.0520),
    "attack": (-0.0027, 0.0596),
    "health": (0.0000,  0.0495),
    "armor":  (0.0000,  0.0495),
}


def discover_emblems():
    """Discover all CardmonyOS emblem codes and which have -mini variants."""
    paths = sorted(glob.glob(os.path.join(COS_IMG_DIR, "emblem-*.png")))
    bases = []
    minis = set()
    for p in paths:
        stem = os.path.basename(p)[len("emblem-") : -4]
        if stem.endswith("-mini"):
            minis.add(stem[:-5])
        else:
            bases.append(stem)
    return bases, minis


def emblem_label(code):
    zh = EMBLEM_ZH.get(code)
    return f"{zh} ({code})" if zh else code.upper()


def mse_switch(expr_var, mapping, default_val):
    """Build a clean MSE `if ... then ... else ...` chain."""
    parts = []
    for k, v in mapping.items():
        parts.append(f'if {expr_var} == "{k}" then {v}')
    return " else ".join(parts) + f" else {default_val}"


def compute_name_params(specs):
    """Compute exact unshrunk hs_name design-space params per card type matching text_render.py."""
    out = {}
    for _, ct in CARD_TYPES:
        cspec = specs[ct]
        ns = cspec["uber_texts"]["name"]
        bw, bh = ns["box_local"]
        rt_w = tr.RT_W
        rt_h = max(24, int(round(tr.RT_W * bh / bw)))

        loc = ns.get("zhcn_override") or {}
        fs_mod = float(loc.get("font_size_modifier") or 1.0)
        out_mod = float(loc.get("outline_modifier") or 1.0)
        w_mod = float(loc.get("resize_to_fit_width_modifier") or 1.0)
        if w_mod <= 0:
            w_mod = 1.0

        fs_eff = ns["font_size"] * tr.NAME_ZHCN_FS_SCALE * fs_mod
        cs_prefab = ns["char_size_prefab"] * 0.01
        cs = cs_prefab * tr.NAME_ZHCN_CS_SCALE

        for _ in range(20):
            em_ortho = fs_eff * cs * 0.1
            if (em_ortho * 0.74) <= bh:
                break
            cs *= 0.95

        em_ortho = fs_eff * cs * 0.1
        em_px = (em_ortho / bw) * rt_w * tr.NAME_PIL_K
        trk = tr.NAME_TRACKING_PX * (cs / cs_prefab) * fs_mod
        base_stroke = tr.NAME_REF_STROKE * (ns["outline_size"] / 3.0) * out_mod * (tr.NAME_REF_BW / bw)
        base_stroke = min(base_stroke, 2.75)
        stroke = base_stroke * (cs / cs_prefab)
        shrink_to = 0.92 * w_mod

        x0, y0, x1, y1 = cspec["name_mesh"]["bbox_px"]
        out[ct] = {
            "left": round(x0, 2),
            "top": round(y0, 2),
            "width": round(x1 - x0, 2),
            "height": round(y1 - y0, 2),
            "rt_w": rt_w,
            "rt_h": rt_h,
            "em": round(em_px, 2),
            "tracking": round(trk, 3),
            "stroke": round(stroke, 3),
            "shrink_to": round(shrink_to, 4),
            "outline_color": tuple((ns.get("outline_color") or [10, 8, 5, 255])[:3]),
        }
    return out


def compute_desc_params(specs):
    """Compute exact description box & typography params per card type."""
    out = {}
    for _, ct in CARD_TYPES:
        ds = specs[ct]["uber_texts"]["desc"]
        loc = ds.get("zhcn_override") or {}
        cs_mod = float(loc.get("unbound_char_size_modifier") or 1.0)
        cx, cy = list(ds["center_px"])
        bw, bh = list(ds["box_px"])
        if ct == "hero":
            # Compensate for CardmonyOS hero-text.png sitting ~7.5px lower than Unity Description_mesh
            ppu = specs[ct]["transform"]["ppu"]
            sc = ds["world_scale"][0]
            cx += tr.HERO_DESC_COS_DELTA[0]
            cy += tr.HERO_DESC_COS_DELTA[1]
            bw = tr.HERO_DESC_COS_BOX_LOCAL[0] * sc * ppu
            bh = tr.HERO_DESC_COS_BOX_LOCAL[1] * sc * ppu
        em_px = ds["em_px_540"] * cs_mod
        size_pt = round(em_px * 0.75, 2)
        min_pt = round(em_px * 0.20 * 0.75, 2)
        col = tuple((ds.get("text_color") or [30, 23, 16, 255])[:3])
        out[ct] = {
            "left": round(cx - bw / 2.0, 2),
            "top": round(cy - bh / 2.0, 2),
            "width": round(bw, 2),
            "height": round(bh, 2),
            "size_pt": size_pt,
            "min_pt": min_pt,
            "color": col,
            "uw_w": round(float(ds["underwear_width"]), 4),
            "uw_h": round(float(ds["underwear_height"]), 4),
            "uw_flip": bool(ds["underwear_flip"]),
        }
    return out


def compute_number_params(specs):
    """Compute exact BelweNumbers gem params per (role, card_type)."""
    out = {"cost": {}, "attack": {}, "health": {}}
    for _, ct in CARD_TYPES:
        ut = specs[ct]["uber_texts"]
        for field_name in ("cost", "attack", "health"):
            role = "armor" if (field_name == "health" and ct == "hero") else field_name
            if role not in ut:
                continue
            ns = ut[role]
            raw_em = ns["em_px_540"]
            em_px = raw_em * tr.NUM_ZHCN_SCALE
            cx, cy = list(ns["center_px"])
            # Apply client ink-center offset from text_render.py
            if ct == "power" and role == "cost":
                cy += 9.57 * (raw_em / 91.63)
            elif role in tr.NUM_REF_DELTAS:
                dx_r, dy_r, em_r = tr.NUM_REF_DELTAS[role]
                sc_d = raw_em / em_r
                cx += dx_r * sc_d
                cy += dy_r * sc_d

            # Subtract MSE GDI line-box vertical shift so glyph ink lands on (cx, cy)
            sx_f, sy_f = NUM_GDI_SHIFT_FRAC[role]
            cx_mse = cx - sx_f * em_px
            cy_mse = cy - sy_f * em_px

            size_pt = round(em_px * 0.75, 2)
            # Exact client 4x Euclidean outline radius: BelweNumbers gh ~ 0.65 * em_px,
            # verified against live SoloStone & official client renders -> ~0.044 * gh = 0.0285 * em_px
            # (cost ~3.21px, attack ~3.02px, health ~2.94px, power cost ~2.43px at 540x670).
            stroke_px = em_px * 0.0285
            stroke_r_15 = round(stroke_px * 15.0 / size_pt, 4)
            # Editor rect: wide enough for 2 digits, tall enough (>= 1.25 * em) so MSE never auto-shrinks!
            box_w = int(round(max(100, em_px * 1.35)))
            box_h = int(round(em_px * 1.28))
            col_out = tuple((ns.get("outline_color") or [10, 10, 10, 255])[:3])

            out[field_name][ct] = {
                "left": round(cx_mse - box_w / 2.0, 2),
                "top": round(cy_mse - box_h / 2.0, 2),
                "width": box_w,
                "height": box_h,
                "size_pt": size_pt,
                "min_pt": round(size_pt * 0.25, 2),
                "stroke_color": col_out,
                "stroke_r": stroke_r_15,
            }
    return out


def compute_race_params(specs):
    """Compute exact single & dual race / spell school params."""
    out = {}
    for ct in ("minion", "spell", "location"):
        ppu = specs[ct]["transform"]["ppu"]
        ut = specs[ct]["uber_texts"]
        for mode_key, role, n_lines in (
            (f"{ct}_single", "race", 1),
            (f"{ct}_dual", "multi_race", 2),
        ):
            if role not in ut:
                continue
            rs = ut[role]
            bw, bh = rs["box_local"]
            node_scale = rs["world_scale"][0]
            ls = rs["line_spacing"]
            cx, cy = list(rs["center_px"])
            if ct == "minion" and n_lines == 2:
                cx += 1.4
                cy += 2.5
            elif ct == "minion" and n_lines == 1:
                cy += 1.5

            cs_h = bh / (tr.RACE_K * (1.0 + (n_lines - 1) * ls) * tr.RACE_ZHCN_FS * 0.1)
            em_px = tr.RACE_ZHCN_FS * cs_h * 0.1 * node_scale * ppu
            size_pt = round(em_px * 0.75, 2)
            # Exact client 4x Euclidean outline = 3 texels at fontSize 45 -> ~0.068 * em_px
            stroke_px = em_px * 0.068
            stroke_r_15 = round(stroke_px * 15.0 / size_pt, 4)

            box_w = int(round(bw * node_scale * ppu))
            # Slightly pad box_h so MSE doesn't prematurely shrink
            box_h = int(round(bh * node_scale * ppu * 1.15))
            out[mode_key] = {
                "left": round(cx - box_w / 2.0, 2),
                "top": round(cy - box_h / 2.0, 2),
                "width": box_w,
                "height": box_h,
                "size_pt": size_pt,
                "min_pt": round(size_pt * 0.40, 2),
                "stroke_r": stroke_r_15,
            }
    return out


def prepare_emblems(style_dir, emblem_codes, mini_set):
    """Prepare 1-pass MSE multiply (light parchment) and color-dodge (weapon) emblem PNGs.

    Computes the union bbox of all CardmonyOS emblem PNGs, then solves the exact per-pixel
    effective color for MSE's `combine: multiply` (light parchment) and `combine: color dodge`
    (weapon dark slate) so 1 MSE layer matches card_renderer._draw_emblem()'s 4-pass blend!
    """
    em_dir = os.path.join(style_dir, "emblems")
    os.makedirs(em_dir, exist_ok=True)

    all_names = []
    for code in emblem_codes:
        all_names.append(code)
        if code in mini_set:
            all_names.append(f"{code}-mini")

    # Find union alpha bbox across all emblems in native 540x670 card-body space
    x0, y0, x1, y1 = CARD_W, CARD_H, 0, 0
    for nm in all_names:
        arr = np.array(Image.open(os.path.join(COS_IMG_DIR, f"emblem-{nm}.png")).convert("RGBA"))
        ys, xs = np.where(arr[:, :, 3] > 2)
        if len(xs):
            x0 = min(x0, int(xs.min()))
            y0 = min(y0, int(ys.min()))
            x1 = max(x1, int(xs.max()) + 1)
            y1 = max(y1, int(ys.max()) + 1)
    # Add 2px margin
    x0 = max(0, x0 - 2)
    y0 = max(0, y0 - 2)
    x1 = min(CARD_W, x1 + 2)
    y1 = min(CARD_H, y1 + 2)
    bbox = (x0, y0, x1, y1)
    bw, bh = x1 - x0, y1 - y0

    # Neutral reference patches representing parchment & weapon text box
    light_bg = np.full((bh, bw, 4), [204, 185, 152, 255], dtype=np.uint8)
    weapon_bg = np.full((bh, bw, 4), [54, 48, 45, 255], dtype=np.uint8)
    light_bg_im = Image.fromarray(light_bg, "RGBA")
    weapon_bg_im = Image.fromarray(weapon_bg, "RGBA")

    cfg_l = cr.EMBLEM_CFG["minion"]
    cfg_w = cr.EMBLEM_CFG["weapon"]

    for nm in all_names:
        src = Image.open(os.path.join(COS_IMG_DIR, f"emblem-{nm}.png")).convert("RGBA").crop(bbox)
        sa = np.array(src, dtype=np.float32)[:, :, 3] / 255.0

        # 1) Light parchment -> solve exact effective RGB for MSE `combine: multiply`
        c1_l = cr._tint_mask(src, cfg_l["c1"])
        c2_l = cr._tint_mask(src, cfg_l["c2"])
        ref_l = cr._blend_composite(light_bg_im, c1_l, cfg_l["m1"], alpha=0.95)
        ref_l = cr._blend_composite(ref_l, src, "multiply", alpha=0.95)
        ref_l = cr._blend_composite(ref_l, src, "multiply", alpha=0.68)
        ref_l = cr._blend_composite(ref_l, c2_l, "color-dodge", alpha=0.68)
        # In MSE `draw_combine_image(COMBINE_MULTIPLY)`:
        # out = (1 - a) * bg + a * (bg * b)  =>  b = ((out / bg) - (1 - a)) / a
        out_l = np.array(ref_l, dtype=np.float32)[:, :, :3] / 255.0
        bg_l = light_bg[:, :, :3].astype(np.float32) / 255.0
        ratio_l = out_l / np.maximum(bg_l, 1e-4)
        a3 = sa[:, :, None]
        b_l = np.where(a3 > 0.02, (ratio_l - (1.0 - a3)) / np.maximum(a3, 0.02), 1.0)
        b_l = np.clip(b_l, 0.0, 1.0)
        # Convert to neutral gray so it works harmoniously across minion/spell/location/hero
        gray_l = np.mean(b_l, axis=2, keepdims=True)
        res_l = np.zeros((bh, bw, 4), dtype=np.uint8)
        res_l[:, :, :3] = np.clip(np.round(gray_l * 255.0), 0, 255).astype(np.uint8)
        res_l[:, :, 3] = np.clip(np.round(sa * 255.0), 0, 255).astype(np.uint8)
        Image.fromarray(res_l, "RGBA").save(os.path.join(em_dir, f"light_{nm}.png"), optimize=True)

        # 2) Weapon dark slate -> solve exact effective RGB for MSE `combine: color dodge`
        c1_w = cr._tint_mask(src, cfg_w["c1"])
        c2_w = cr._tint_mask(src, cfg_w["c2"])
        ref_w = cr._blend_composite(weapon_bg_im, c1_w, cfg_w["m1"], alpha=0.95)
        ref_w = cr._blend_composite(ref_w, src, "multiply", alpha=0.95)
        ref_w = cr._blend_composite(ref_w, src, "multiply", alpha=0.68)
        ref_w = cr._blend_composite(ref_w, c2_w, "color-dodge", alpha=0.68)
        # In MSE `draw_combine_image(COMBINE_COLOR_DODGE)`:
        # dodge(bg, b) = min(1, bg / (1 - b))
        # out = (1 - a) * bg + a * dodge  =>  dodge = (out - (1 - a) * bg) / a  =>  b = 1 - bg / dodge
        out_w = np.array(ref_w, dtype=np.float32)[:, :, :3] / 255.0
        bg_w = weapon_bg[:, :, :3].astype(np.float32) / 255.0
        target_dodge = np.where(a3 > 0.02, (out_w - (1.0 - a3) * bg_w) / np.maximum(a3, 0.02), bg_w)
        # Clamp target_dodge >= bg_w so dodge stays in [0, 1)
        b_w = np.where(target_dodge > bg_w + 1e-4, 1.0 - bg_w / np.maximum(target_dodge, 1e-4), 0.0)
        gray_w = np.clip(np.mean(b_w, axis=2, keepdims=True), 0.0, 0.95)
        res_w = np.zeros((bh, bw, 4), dtype=np.uint8)
        res_w[:, :, :3] = np.clip(np.round(gray_w * 255.0), 0, 255).astype(np.uint8)
        res_w[:, :, 3] = np.clip(np.round(sa * 255.0), 0, 255).astype(np.uint8)
        Image.fromarray(res_w, "RGBA").save(os.path.join(em_dir, f"weapon_{nm}.png"), optimize=True)

    return bbox


def build_game_text(emblem_codes, mini_set):
    """Generate HearthstoneV2.mse-game/game content."""
    # Nested card_frame choices: 随从/法术/武器/地标/英雄 -> 12 classes, plus 英雄技能
    frame_choices = []
    for ct_zh, ct_code in CARD_TYPES:
        if ct_code == "power":
            frame_choices.append(f"\tchoice: {ct_zh}")
        else:
            frame_choices.append(f"\tchoice: {ct_zh}")
            for cl_zh, _ in CLASSES:
                frame_choices.append(f"\t\tchoice: {cl_zh}")
    frame_choices_str = "\n".join(frame_choices)

    # Rune choices (grouped by count)
    rune_choices = ["\tchoice: 无"]
    for grp_zh, items in RUNE_GROUPS:
        rune_choices.append(f"\tchoice: {grp_zh}")
        for lbl, _ in items:
            rune_choices.append(f"\t\tchoice: {lbl}")
    rune_choices_str = "\n".join(rune_choices)

    # Emblem choices & mapping script
    emblem_choices = ["\tchoice: 无"]
    emblem_map_lines = []
    for code in emblem_codes:
        lbl = emblem_label(code)
        emblem_choices.append(f"\tchoice: {lbl}")
        emblem_map_lines.append(f'\t\telse if e == "{lbl}" then "{code}"')
    emblem_choices_str = "\n".join(emblem_choices)
    emblem_map_str = "\n".join(emblem_map_lines)

    mini_cond = " or ".join(f'code == "{c}"' for c in sorted(mini_set))

    # Rune slot helper scripts (slot 1/2/3 -> "blood"/"frost"/"unholy"/"")
    rune_slot_maps = [{}, {}, {}]
    rune_count_map = {}
    for grp_zh, items in RUNE_GROUPS:
        for lbl, rlist in items:
            full_val = f"{grp_zh} {lbl}"
            rune_count_map[full_val] = len(rlist)
            for idx, rname in enumerate(rlist):
                rune_slot_maps[idx][full_val] = rname

    def _build_rune_fn(fn_name, mp, default_expr):
        lines = [f"\t{fn_name} := {{", '\t\tr := card.runes']
        first = True
        for k, v in mp.items():
            kw = "if" if first else "else if"
            first = False
            v_lit = f'"{v}"' if isinstance(v, str) else str(v)
            lines.append(f'\t\t{kw} r == "{k}" then {v_lit}')
        lines.append(f"\t\telse {default_expr}")
        lines.append("\t}")
        return "\n".join(lines)

    rune_fns = "\n\n".join([
        _build_rune_fn("rune_count", rune_count_map, "0"),
        _build_rune_fn("rune_slot1", rune_slot_maps[0], '""'),
        _build_rune_fn("rune_slot2", rune_slot_maps[1], '""'),
        _build_rune_fn("rune_slot3", rune_slot_maps[2], '""'),
    ])

    # Modern Hearthstone Chinese keyword auto-bold list
    keywords = [
        "对战开始时", "法术迸发", "荣誉消灭", "过量治疗", "法力渴求",
        "超级风怒", "双生法术", "支线任务", "星舰组件", "黑暗之赐",
        "青玉魔像", "死亡骑士", "英雄技能", "任务线", "可交易",
        "战吼", "亡语", "嘲讽", "圣盾", "冲锋", "突袭", "吸血", "剧毒",
        "风怒", "潜行", "复生", "免疫", "沉默", "冻结", "奥秘", "发现",
        "过载", "抉择", "连击", "激励", "回响", "磁力", "腐蚀", "暴怒",
        "探底", "巨型", "注能", "压轴", "锻造", "泰坦", "快枪", "发掘",
        "微缩", "微型", "扩大", "星舰", "灌注", "延系", "奇闻", "任务",
        "奖励", "被动", "反制", "招募", "流放", "休眠", "进化", "激怒",
        "传说", "秘密", "备战",
    ]
    kw_replaces = "\n".join(
        f'\t\treplace@(match:"{kw}", replace:"<b>{kw}</b>") +' for kw in keywords
    )

    sec_cls_choices = "\n".join(["\tchoice: 无"] + [f"\tchoice: {zh}" for zh, _ in CLASSES])
    rar_choices = "\n".join(f"\tchoice: {zh}" for zh, _ in RARITIES)
    badge_choices = "\n".join(f"\tchoice: {zh}" for zh, _ in BADGES)
    camp_choices = "\n".join(f"\tchoice: {zh}" for zh, _ in CAMPS)

    return f"""mse version: 2.0.0
full name: HearthstoneV2
icon: back.png
position hint: 001
installer group: HearthstoneV2/game files/

version: 2.0.0

############################################################## Functions & filters

init script:
	ctype_code := {{
		f := card.card_frame
		if contains(f, match:"英雄技能") then "power"
		else if contains(f, match:"随从") then "minion"
		else if contains(f, match:"法术") then "spell"
		else if contains(f, match:"武器") then "weapon"
		else if contains(f, match:"地标") then "location"
		else if contains(f, match:"英雄") then "hero"
		else "minion"
	}}

	cls_from_name := {{
		if input == "中立" then "neutral"
		else if input == "死亡骑士" then "dk"
		else if input == "恶魔猎手" then "dh"
		else if input == "德鲁伊" then "druid"
		else if input == "猎人" then "hunter"
		else if input == "法师" then "mage"
		else if input == "圣骑士" then "paladin"
		else if input == "牧师" then "priest"
		else if input == "潜行者" then "rogue"
		else if input == "萨满祭司" then "shaman"
		else if input == "术士" then "warlock"
		else if input == "战士" then "warrior"
		else "neutral"
	}}

	cls_code := {{
		f := card.card_frame
		if contains(f, match:"死亡骑士") then "dk"
		else if contains(f, match:"恶魔猎手") then "dh"
		else if contains(f, match:"德鲁伊") then "druid"
		else if contains(f, match:"猎人") then "hunter"
		else if contains(f, match:"法师") then "mage"
		else if contains(f, match:"圣骑士") then "paladin"
		else if contains(f, match:"牧师") then "priest"
		else if contains(f, match:"潜行者") then "rogue"
		else if contains(f, match:"萨满祭司") then "shaman"
		else if contains(f, match:"术士") then "warlock"
		else if contains(f, match:"战士") then "warrior"
		else "neutral"
	}}

	sec_cls_code := {{
		if card.second_class == "无" then ""
		else cls_from_name(card.second_class)
	}}

	rarity_code := {{
		if card.rarity == "免费" then "free"
		else if card.rarity == "普通" then "common"
		else if card.rarity == "稀有" then "rare"
		else if card.rarity == "史诗" then "epic"
		else if card.rarity == "传说" then "legendary"
		else "common"
	}}

	show_dragon := {{
		card.dragon == "显示" or (card.dragon == "自动" and card.rarity == "传说")
	}}

	show_multi_tag := {{
		card.multi_tag == "显示" or (card.multi_tag == "自动" and card.second_class != "无")
	}}

	badge_code := {{
		if card.badge == "可交易" then "tradeable"
		else if card.badge == "锻造" then "forge"
		else if card.badge == "备战" then "prepare"
		else ""
	}}

	camp_code := {{
		if card.camp == "污手党" then "goons"
		else if card.camp == "暗金教" then "kabal"
		else if card.camp == "玉莲帮" then "lotus"
		else if card.camp == "星灵" then "protoss"
		else if card.camp == "人类" then "terran"
		else if card.camp == "异虫" then "zerg"
		else ""
	}}

	emblem_code := {{
		e := card.emblem
		if e == "无" then ""
{emblem_map_str}
		else ""
	}}

	emblem_has_mini := {{
		code := input
		{mini_cond}
	}}

	emblem_stem := {{
		c := emblem_code()
		if c == "" then ""
		else if card.emblem_mini == "迷你系列" and emblem_has_mini(c) then c + "-mini"
		else c
	}}

	has_second_line := {{
		contains(card.subtype, match:"\\n")
	}}

{rune_fns}

	ruletext_filter :=
		remove_tag@(tag: "<b>") +
		replace@(match:"：", replace:"<b>：</b>") +
{kw_replaces}
		replace@(match:"法术伤害\\\\+(?:[0-9]\\{{1,5\\}})|法术伤害", replace:"<b>\\\\0</b>") +
		replace@(match:"</b><b>", replace:"") +
		replace@(match:"</b>，<b>", replace:"，") +
		replace@(match:"</b>：<b>", replace:"：")

############################################################## Set fields

set field:
	type: info
	name: Set Information
set field:
	type: text
	name: title
set field:
	type: text
	name: description
	multi line: true
set field:
	type: text
	name: copyright

default set style:
	title:
		padding left: 2
		font:
			size: 16

############################################################## Card fields

card field:
	type: choice
	name: card_frame
	description: 卡牌类型与主职业
	card list visible: true
	card list column: 2
	card list width: 100
	card list name: 类型/职业
	initial: 随从 中立
	show statistics: false
{frame_choices_str}

card field:
	type: choice
	name: second_class
	description: 双职业第二职业
	initial: 无
	show statistics: false
{sec_cls_choices}

card field:
	type: choice
	name: rarity
	description: 稀有度
	card list visible: true
	card list column: 3
	card list width: 55
	card list name: 稀有度
	initial: 普通
	show statistics: false
{rar_choices}

card field:
	type: choice
	name: dragon
	description: 传说金龙框
	initial: 自动
	show statistics: false
	choice: 自动
	choice: 显示
	choice: 隐藏

card field:
	type: text
	name: name
	identifying: true
	show statistics: false
	card list visible: true
	card list column: 1
	card list width: 150
	card list name: 卡牌名称
	description: 卡牌名称

card field:
	type: text
	name: cost
	show statistics: false
	card list visible: true
	card list column: 4
	card list width: 42
	card list name: 法力
	description: 法力值消耗

card field:
	type: text
	name: attack
	show statistics: false
	card list visible: true
	card list column: 5
	card list width: 42
	card list name: 攻击
	description: 攻击力

card field:
	type: text
	name: health
	show statistics: false
	card list visible: true
	card list column: 6
	card list width: 52
	card list name: 血/耐/甲
	description: 生命值 / 耐久度 / 护甲值

card field:
	type: text
	name: rule_text
	multi line: true
	show statistics: false
	description: 卡牌描述文本
	script: if styling.规则文字粗体 == "自动" then ruletext_filter(value) else value

card field:
	type: text
	name: subtype
	multi line: true
	show statistics: false
	description: 种族 / 法术派系（按回车可输入双种族）

card field:
	type: image
	name: image
	description: 卡牌插画
	show statistics: false

card field:
	type: choice
	name: runes
	description: 死亡骑士符文组合（1~3枚）
	initial: 无
	show statistics: false
{rune_choices_str}

card field:
	type: choice
	name: badge
	description: 关键词徽标（可交易/锻造/备战）
	initial: 无
	show statistics: false
{badge_choices}

card field:
	type: choice
	name: multi_tag
	description: 右侧多职业丝带
	initial: 自动
	show statistics: false
	choice: 自动
	choice: 显示
	choice: 隐藏

card field:
	type: choice
	name: camp
	description: 阵营徽标（加基森三家族 / 星际三阵营）
	initial: 无
	show statistics: false
{camp_choices}

card field:
	type: choice
	name: emblem
	description: 扩展包水印
	initial: 无
	show statistics: false
{emblem_choices_str}

card field:
	type: choice
	name: emblem_mini
	description: 迷你系列水印变体
	initial: 标准
	show statistics: false
	choice: 标准
	choice: 迷你系列
"""


def build_style_text(specs, mask_bboxes, emblem_bbox):
    """Generate HearthstoneV2-cos.mse-style/style content."""
    name_p = compute_name_params(specs)
    desc_p = compute_desc_params(specs)
    num_p = compute_number_params(specs)
    race_p = compute_race_params(specs)

    def sw_ct(val_map, default):
        return mse_switch("ctype_code()", val_map, default)

    # 1. Portrait `image` item (dynamic rect + exact flood-fill mask per card type)
    img_left = sw_ct({ct: str(mask_bboxes[ct][0]) for _, ct in CARD_TYPES}, "0")
    img_top = sw_ct({ct: str(mask_bboxes[ct][1]) for _, ct in CARD_TYPES}, "0")
    img_w = sw_ct({ct: str(mask_bboxes[ct][2] - mask_bboxes[ct][0]) for _, ct in CARD_TYPES}, str(CARD_W))
    img_h = sw_ct({ct: str(mask_bboxes[ct][3] - mask_bboxes[ct][1]) for _, ct in CARD_TYPES}, str(CARD_H))

    image_item = f"""\timage:
\t\tleft: {{ off_x() + ({img_left}) }}
\t\ttop: {{ off_y() + ({img_top}) }}
\t\twidth: {{ {img_w} }}
\t\theight: {{ {img_h} }}
\t\tz index: 10
\t\tdefault: art_empty.png
\t\tmask: {{ "mask_" + ctype_code() + ".png" }}
\t\tsmooth_scaling: true
"""

    # 2. Gem number items (cost / attack / health) - BEFORE rule_text so rule_text wins overlap clicks!
    # Keep text boxes visible whenever the card type supports that stat (even when empty),
    # so users can click to enter numbers on new/blank cards; only the gem PNGs hide when empty.
    num_items = []
    for fname, vis_expr in [
        ("cost", "true"),
        ("attack", 'ctype_code() == "minion" or ctype_code() == "weapon"'),
        ("health", 'ctype_code() == "minion" or ctype_code() == "weapon" or ctype_code() == "location" or ctype_code() == "hero"'),
    ]:
        pmap = num_p[fname]
        first_ct = next(iter(pmap))
        d0 = pmap[first_ct]

        def _fsw(key, fmt=str):
            return sw_ct({ct: fmt(v[key]) for ct, v in pmap.items()}, fmt(d0[key]))

        def _rgb(c):
            return f"rgb({c[0]}, {c[1]}, {c[2]})"

        num_items.append(f"""\t{fname}:
\t\tleft: {{ off_x() + ({_fsw("left", lambda x: f"{x:.2f}")}) }}
\t\ttop: {{ off_y() + ({_fsw("top", lambda x: f"{x:.2f}")}) }}
\t\twidth: {{ {_fsw("width")} }}
\t\theight: {{ {_fsw("height")} }}
\t\tz index: 33
\t\tvisible: {{ {vis_expr} }}
\t\tfont:
\t\t\tname: {FONT_NUM}
\t\t\tsize: {{ {_fsw("size_pt", lambda x: f"{x:.2f}")} }}
\t\t\tscale down to: {min(v["min_pt"] for v in pmap.values()):.2f}
\t\t\tcolor: rgb(255, 255, 255)
\t\t\tstroke_color: {{ {_fsw("stroke_color", _rgb)} }}
\t\t\tstroke_radius: {{ {_fsw("stroke_r", lambda x: f"{x:.4f}")} }}
\t\talignment: middle center
\t\tmask_layout: false
""")

    # 3. Description `rule_text` item
    def _dsw(key, fmt=str):
        return sw_ct({ct: fmt(v[key]) for ct, v in desc_p.items()}, fmt(desc_p["minion"][key]))

    rule_item = f"""\trule_text:
\t\tleft: {{ off_x() + ({_dsw("left", lambda x: f"{x:.2f}")}) }}
\t\ttop: {{ off_y() + ({_dsw("top", lambda x: f"{x:.2f}")}) }}
\t\twidth: {{ {_dsw("width", lambda x: f"{x:.2f}")} }}
\t\theight: {{ {_dsw("height", lambda x: f"{x:.2f}")} }}
\t\tz index: 34
\t\tfont:
\t\t\tname: {FONT_DESC}
\t\t\tsize: {{ {_dsw("size_pt", lambda x: f"{x:.2f}")} }}
\t\t\tscale down to: {min(v["min_pt"] for v in desc_p.values()):.2f}
\t\t\tcolor: {{ {_dsw("color", lambda c: f"rgb({c[0]}, {c[1]}, {c[2]})")} }}
\t\t\tbold stroke: {DESC_BOLD_STROKE:.4f}
\t\talignment: middle center
\t\tmask_layout: false
\t\tline height soft: {DESC_LINE_MULT:.4f}
\t\tline height hard: {DESC_LINE_MULT:.4f}
\t\tline height soft max: {DESC_LINE_MULT:.4f}
\t\tline height hard max: {DESC_LINE_MULT:.4f}
\t\tshrink step: 0.95
\t\tunderwear width: {{ {_dsw("uw_w", lambda x: f"{x:.4f}")} }}
\t\tunderwear height: {{ {_dsw("uw_h", lambda x: f"{x:.4f}")} }}
\t\tunderwear trigger: 0.7420
\t\tunderwear dynamic: true
\t\tunderwear flip: {{ ctype_code() == "spell" }}
"""

    # 4. Race / Spell School `subtype` item
    def _rsw(key, fmt=str):
        m1 = fmt(race_p["minion_single"][key])
        m2 = fmt(race_p["minion_dual"][key])
        sp = fmt(race_p["spell_single"][key])
        lo = fmt(race_p["location_single"][key])
        return (
            f'if ctype_code() == "minion" and has_second_line() then {m2} '
            f'else if ctype_code() == "spell" then {sp} '
            f'else if ctype_code() == "location" then {lo} '
            f'else {m1}'
        )

    race_item = f"""\tsubtype:
\t\tleft: {{ off_x() + ({_rsw("left", lambda x: f"{x:.2f}")}) }}
\t\ttop: {{ off_y() + ({_rsw("top", lambda x: f"{x:.2f}")}) }}
\t\twidth: {{ {_rsw("width")} }}
\t\theight: {{ {_rsw("height")} }}
\t\tz index: 32
\t\tvisible: {{ ctype_code() == "minion" or ctype_code() == "spell" or ctype_code() == "location" }}
\t\tfont:
\t\t\tname: {FONT_NAME}
\t\t\tsize: {{ {_rsw("size_pt", lambda x: f"{x:.2f}")} }}
\t\t\tscale down to: {min(v["min_pt"] for v in race_p.values()):.2f}
\t\t\tcolor: rgb(255, 255, 255)
\t\t\tstroke_color: rgb(20, 16, 11)
\t\t\tstroke_radius: {{ {_rsw("stroke_r", lambda x: f"{x:.4f}")} }}
\t\talignment: middle center
\t\tmask_layout: false
\t\tline height hard: {DUAL_RACE_LINE_MULT:.4f}
\t\tline height hard max: {DUAL_RACE_LINE_MULT:.4f}
"""

    # 5. Hidden clickable control regions for choice fields in `card style:`
    # Note: emblem (405..455) and emblem_mini (460..502) are placed cleanly above health (top~528)
    hidden_controls = """\tcard_frame:
\t\tleft: { off_x() + 42 }
\t\ttop: { off_y() + 45 }
\t\twidth: 456
\t\theight: 600
\t\tz index: 9
\t\trender style: hidden
\tname:
\t\tleft: 0
\t\ttop: 0
\t\twidth: 0
\t\theight: 0
\t\tz index: 1
\t\tvisible: false
\t\tfont:
\t\t\tname: 文鼎中隶.ttf
\t\t\tsize: 12
\trarity:
\t\tleft: { off_x() + 246 }
\t\ttop: { off_y() + 404 }
\t\twidth: 48
\t\theight: 42
\t\tz index: 31
\t\trender style: hidden
\tdragon:
\t\tleft: { off_x() + 190 }
\t\ttop: { off_y() + 14 }
\t\twidth: 160
\t\theight: 66
\t\tz index: 31
\t\trender style: hidden
\tbadge:
\t\tleft: { off_x() + 52 }
\t\ttop: { off_y() + 185 }
\t\twidth: 65
\t\theight: 55
\t\tz index: 31
\t\trender style: hidden
\trunes:
\t\tleft: { off_x() + 52 }
\t\ttop: { off_y() + 242 }
\t\twidth: 65
\t\theight: 48
\t\tz index: 31
\t\trender style: hidden
\tcamp:
\t\tleft: { off_x() + 52 }
\t\ttop: { off_y() + 292 }
\t\twidth: 55
\t\theight: 55
\t\tz index: 31
\t\trender style: hidden
\tsecond_class:
\t\tleft: { off_x() + 436 }
\t\ttop: { off_y() + 175 }
\t\twidth: 56
\t\theight: 60
\t\tz index: 31
\t\trender style: hidden
\tmulti_tag:
\t\tleft: { off_x() + 436 }
\t\ttop: { off_y() + 240 }
\t\twidth: 56
\t\theight: 55
\t\tz index: 31
\t\trender style: hidden
\temblem:
\t\tleft: { off_x() + 436 }
\t\ttop: { off_y() + 405 }
\t\twidth: 56
\t\theight: 50
\t\tz index: 31
\t\trender style: hidden
\temblem_mini:
\t\tleft: { off_x() + 436 }
\t\ttop: { off_y() + 460 }
\t\twidth: 56
\t\theight: 42
\t\tz index: 31
\t\trender style: hidden
"""

    # 6. Extra card fields (hs_name + background + all decorative image layers)
    extra_fields = [
        """extra card field:
\ttype: hs name
\tname: hs_name
\tscript: card.name
\tedit field: name
\tsave value: false
\teditable: true
"""
    ]

    layer_names = [
        "frame_bg",
        "frame_base",
        "frame_right",
        "location_border",
        "frame_dragon",
        "frame_multi_tag",
        "frame_camp",
        "frame_text",
        "frame_race",
        "frame_ra_base",
        "frame_ra_gem",
        "emblem_light",
        "emblem_weapon",
        "frame_name",
        "frame_badge",
        "frame_ru_base",
        "frame_ru_1",
        "frame_ru_2",
        "frame_ru_3",
        "frame_cost",
        "frame_atk",
        "frame_hp",
    ]
    for ln in layer_names:
        extra_fields.append(
            f"""extra card field:
\ttype: choice
\tname: {ln}
\tchoice: i
\tsave value: false
\teditable: false
"""
        )

    # 7. `hs_name` extra card style item (dynamic 6-mesh + exact client RT params)
    def _nsw(key, fmt=str):
        return sw_ct({ct: fmt(v[key]) for ct, v in name_p.items()}, fmt(name_p["minion"][key]))

    hs_name_item = f"""\ths_name:
\t\tmesh: {{ ctype_code() }}
\t\tleft: {{ off_x() + ({_nsw("left", lambda x: f"{x:.2f}")}) }}
\t\ttop: {{ off_y() + ({_nsw("top", lambda x: f"{x:.2f}")}) }}
\t\twidth: {{ {_nsw("width", lambda x: f"{x:.2f}")} }}
\t\theight: {{ {_nsw("height", lambda x: f"{x:.2f}")} }}
\t\tz index: 35
\t\tfont:
\t\t\tname: {FONT_NAME}
\t\t\tsize: {{ {_nsw("em", lambda x: f"{x:.2f}")} }}
\t\t\tcolor: rgb(255, 255, 255)
\t\t\tstroke_color: {{ {_nsw("outline_color", lambda c: f"rgb({c[0]}, {c[1]}, {c[2]})")} }}
\t\tem: {{ {_nsw("em", lambda x: f"{x:.2f}")} }}
\t\ttracking: {{ {_nsw("tracking", lambda x: f"{x:.3f}")} }}
\t\tstroke: {{ {_nsw("stroke", lambda x: f"{x:.3f}")} }}
\t\trt_width: {{ {_nsw("rt_w")} }}
\t\trt_height: {{ {_nsw("rt_h")} }}
\t\trt_scale: 3.00
\t\tsupersample: 4
\t\tshrink_to: {{ {_nsw("shrink_to", lambda x: f"{x:.4f}")} }}
\t\tdim: 1.0000
"""

    # 8. Emblem placement rects computed from EMBLEM_CFG & union emblem_bbox (in card-body 540x670 coords)
    ex0, ey0, ex1, ey1 = emblem_bbox
    ebw, ebh = ex1 - ex0, ey1 - ey0
    em_rects = {}
    for ct, cfg in cr.EMBLEM_CFG.items():
        sc = cfg["scale"]
        dx_c = cfg["dx"] + CARD_W * (1.0 - sc) * 0.5
        dy_c = cfg["dy"] + CARD_H * (1.0 - sc) * 0.5
        em_rects[ct] = (
            round(dx_c + ex0 * sc, 2),
            round(dy_c + ey0 * sc, 2),
            round(ebw * sc, 2),
            round(ebh * sc, 2),
        )

    def _emsw(idx):
        return mse_switch(
            "ctype_code()",
            {ct: f"{r[idx]:.2f}" for ct, r in em_rects.items() if ct != "weapon"},
            f"{em_rects['minion'][idx]:.2f}",
        )

    em_light_top = (
        f'off_y() + (if card.subtype != "" and (ctype_code() == "minion" or ctype_code() == "spell") then -10.0 else 0.0) + '
        f'({_emsw(1)})'
    )
    wx, wy, ww, wh = em_rects["weapon"]

    # 9. Extra card style items for background + all CardmonyOS frame & accessory layers
    extra_items = hs_name_item + f"""\tframe_bg:
\t\tleft: 0
\t\ttop: 0
\t\twidth: {CANVAS_W}
\t\theight: {CANVAS_H}
\t\tz index: 0
\t\tvisible: {{ styling.背景图片 != "无" }}
\t\trender style: image
\t\timage: {{ bg_image() }}
\tframe_base:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 12
\t\trender style: image
\t\timage: {{ if ctype_code() == "power" then "img/power-base.png" else if sec_cls_code() != "" then "img/" + ctype_code() + "-left-" + cls_code() + ".png" else "img/" + ctype_code() + "-" + cls_code() + ".png" }}
\tframe_right:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 13
\t\tvisible: {{ ctype_code() != "power" and sec_cls_code() != "" }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" and sec_cls_code() != "" then "img/" + ctype_code() + "-right-" + sec_cls_code() + ".png" else "art_empty.png" }}
\tlocation_border:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 14
\t\tvisible: {{ ctype_code() == "location" }}
\t\trender style: image
\t\timage: img/location-border.png
\tframe_dragon:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 15
\t\tvisible: {{ ctype_code() != "power" and show_dragon() }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" then "img/" + ctype_code() + "-dragon.png" else "art_empty.png" }}
\tframe_multi_tag:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 16
\t\tvisible: {{ ctype_code() != "power" and show_multi_tag() }}
\t\trender style: image
\t\timage: img/multi-class.png
\tframe_camp:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 17
\t\tvisible: {{ ctype_code() != "power" and camp_code() != "" }}
\t\trender style: image
\t\timage: {{ if camp_code() != "" then "img/camp-" + camp_code() + ".png" else "art_empty.png" }}
\tframe_text:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 18
\t\tvisible: {{ ctype_code() != "power" }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" then "img/" + ctype_code() + "-text.png" else "art_empty.png" }}
\tframe_race:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 19
\t\tvisible: {{ (ctype_code() == "minion" or ctype_code() == "spell") and card.subtype != "" }}
\t\trender style: image
\t\timage: {{ if ctype_code() == "minion" and has_second_line() then "img/minion-second-race.png" else if ctype_code() == "minion" or ctype_code() == "spell" then "img/" + ctype_code() + "-race.png" else "art_empty.png" }}
\tframe_ra_base:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 20
\t\tvisible: {{ ctype_code() != "power" and rarity_code() != "free" }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" then "img/" + ctype_code() + "-ra-base.png" else "art_empty.png" }}
\tframe_ra_gem:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 21
\t\tvisible: {{ ctype_code() != "power" and rarity_code() != "free" }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" and rarity_code() != "free" then "img/" + ctype_code() + "-ra-" + rarity_code() + ".png" else "art_empty.png" }}
\temblem_light:
\t\tleft: {{ off_x() + ({_emsw(0)}) }}
\t\ttop: {{ {em_light_top} }}
\t\twidth: {{ {_emsw(2)} }}
\t\theight: {{ {_emsw(3)} }}
\t\tz index: 22
\t\tvisible: {{ ctype_code() != "power" and ctype_code() != "weapon" and emblem_stem() != "" }}
\t\trender style: image
\t\tcombine: multiply
\t\timage: {{ if emblem_stem() != "" then "emblems/light_" + emblem_stem() + ".png" else "art_empty.png" }}
\temblem_weapon:
\t\tleft: {{ off_x() + {wx:.2f} }}
\t\ttop: {{ off_y() + {wy:.2f} }}
\t\twidth: {ww:.2f}
\t\theight: {wh:.2f}
\t\tz index: 22
\t\tvisible: {{ ctype_code() == "weapon" and emblem_stem() != "" }}
\t\trender style: image
\t\tcombine: color dodge
\t\timage: {{ if emblem_stem() != "" then "emblems/weapon_" + emblem_stem() + ".png" else "art_empty.png" }}
\tframe_name:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 23
\t\tvisible: {{ ctype_code() != "power" }}
\t\trender style: image
\t\timage: {{ if ctype_code() != "power" then "img/" + ctype_code() + "-name.png" else "art_empty.png" }}
\tframe_badge:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() + (if ctype_code() == "location" then 8 else 0) }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 24
\t\tvisible: {{ ctype_code() != "power" and badge_code() != "" }}
\t\trender style: image
\t\timage: {{ if badge_code() != "" then "img/ba-" + badge_code() + ".png" else "art_empty.png" }}
\tframe_ru_base:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 25
\t\tvisible: {{ ctype_code() != "power" and rune_count() > 0 }}
\t\trender style: image
\t\timage: img/ru-base.png
\tframe_ru_1:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 26
\t\tvisible: {{ ctype_code() != "power" and rune_count() >= 1 }}
\t\trender style: image
\t\timage: {{ if rune_count() == 3 then "img/ru-" + rune_slot1() + "-1-3.png" else if rune_count() >= 1 then "img/ru-" + rune_slot1() + "-1.png" else "art_empty.png" }}
\tframe_ru_2:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 26
\t\tvisible: {{ ctype_code() != "power" and rune_count() >= 2 }}
\t\trender style: image
\t\timage: {{ if rune_count() == 3 then "img/ru-" + rune_slot2() + "-2-3.png" else if rune_count() >= 2 then "img/ru-" + rune_slot2() + "-2.png" else "art_empty.png" }}
\tframe_ru_3:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 26
\t\tvisible: {{ ctype_code() != "power" and rune_count() == 3 }}
\t\trender style: image
\t\timage: {{ if rune_count() == 3 then "img/ru-" + rune_slot3() + "-3-3.png" else "art_empty.png" }}
\tframe_cost:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() + (if ctype_code() == "location" then 8 else 0) }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 27
\t\tvisible: {{ ctype_code() == "power" or card.cost != "" }}
\t\trender style: image
\t\timage: {{ if ctype_code() == "power" then "img/power-cost.png" else "img/cost.png" }}
\tframe_atk:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 28
\t\tvisible: {{ (ctype_code() == "minion" or ctype_code() == "weapon") and card.attack != "" }}
\t\trender style: image
\t\timage: {{ if ctype_code() == "minion" or ctype_code() == "weapon" then "img/" + ctype_code() + "-atk.png" else "art_empty.png" }}
\tframe_hp:
\t\tleft: {{ off_x() }}
\t\ttop: {{ off_y() }}
\t\twidth: {CARD_W}
\t\theight: {CARD_H}
\t\tz index: 29
\t\tvisible: {{ (ctype_code() == "minion" or ctype_code() == "weapon" or ctype_code() == "location" or ctype_code() == "hero") and card.health != "" }}
\t\trender style: image
\t\timage: {{ if ctype_code() == "minion" then "img/minion-hp.png" else if ctype_code() == "hero" then "img/hero-hp.png" else if ctype_code() == "weapon" or ctype_code() == "location" then "img/weapon-hp.png" else "art_empty.png" }}
"""

    bg_choice_lines = ["\tchoice: 单张", "\tchoice: 无"]
    for grp, cnt in BG_GROUPS:
        bg_choice_lines.append(f"\tchoice: {grp}")
        for idx in range(1, cnt + 1):
            bg_choice_lines.append(f"\t\tchoice: {idx:02d}")
    bg_choices_str = "\n".join(bg_choice_lines)

    styling_block = f"""styling field:
\ttype: choice
\tname: 背景图片
\tdescription: 1:√2 画布背景图（支持单张与多卡拼图背景）
{bg_choices_str}
\tinitial: 单张
styling field:
\ttype: text
\tname: X偏移
\tdescription: 卡牌水平相对偏移（像素，正数向右，负数向左）
styling field:
\ttype: text
\tname: Y偏移
\tdescription: 卡牌垂直相对偏移（像素，正数向下，负数向上）
styling field:
\ttype: choice
\tname: 规则文字粗体
\tchoice: 自动
\tchoice: 手动
\tinitial: 自动
"""

    style_init = f"""init script:
\tsafe_offset := {{
\t\ts := replace(input, match:"[^0-9-]", replace:"")
\t\tif s == "" or s == "-" or contains(substring(s, begin:1), match:"-") then 0
\t\telse to_int(s)
\t}}
\toff_x := {{ {BASE_OFF_X} + safe_offset(styling.X偏移) }}
\toff_y := {{ {BASE_OFF_Y} + safe_offset(styling.Y偏移) }}
\tbg_image := {{
\t\tb := styling.背景图片
\t\tif b == "无" then "art_empty.png"
\t\telse if b == "" or b == "单张" then "bg/bg.png"
\t\telse "bg/" + replace(b, match:" ", replace:"_") + ".png"
\t}}
"""

    return f"""mse version: 2.0.0
game: HearthstoneV2
short name: cos
full name: HearthstoneV2 客户端精确版 (1:√2)
icon: back.png
version: 2.0.0
depends on:
\tpackage: HearthstoneV2.mse-game
\tversion: 2.0.0

card width: {CANVAS_W}
card height: {CANVAS_H}
card dpi: 300
card view dpi: 300

{style_init}
{"".join(extra_fields)}
card style:
{image_item}{"".join(num_items)}{rule_item}{race_item}{hidden_controls}
extra card style:
{extra_items}
{styling_block}"""


def build_package(out_dir):
    specs = json.load(open(SPEC_PATH, encoding="utf-8"))
    emblem_codes, mini_set = discover_emblems()

    game_dir = os.path.join(out_dir, "HearthstoneV2.mse-game")
    style_dir = os.path.join(out_dir, "HearthstoneV2-cos.mse-style")
    img_dir = os.path.join(style_dir, "img")
    os.makedirs(game_dir, exist_ok=True)
    os.makedirs(img_dir, exist_ok=True)

    # 1. Copy all non-emblem CardmonyOS PNGs into style/img/
    copied = 0
    for p in sorted(glob.glob(os.path.join(COS_IMG_DIR, "*.png"))):
        bn = os.path.basename(p)
        if bn.startswith("emblem-") or bn == "custom-emblem-example.png":
            continue
        dst = os.path.join(img_dir, bn)
        if not os.path.exists(dst) or os.path.getmtime(p) > os.path.getmtime(dst):
            shutil.copy2(p, dst)
        copied += 1

    # 2. Generate exact flood-fill portrait masks per card type
    mask_bboxes = {}
    for _, ct in CARD_TYPES:
        mask = cr._portrait_mask(ct)
        bbox = mask.point(lambda v: 255 if v > 8 else 0).getbbox()
        mask_bboxes[ct] = bbox
        mask.crop(bbox).convert("RGB").save(os.path.join(style_dir, f"mask_{ct}.png"), optimize=True)

    # Transparent 1x1 placeholder
    Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(os.path.join(style_dir, "art_empty.png"))

    # 3. Prepare 1-pass blended emblems (light multiply + weapon color-dodge)
    emblem_bbox = prepare_emblems(style_dir, emblem_codes, mini_set)

    # 3b. Copy & resize 1:sqrt(2) background PNGs (500x707 -> 540x764) from legacy template
    bg_dir = os.path.join(style_dir, "bg")
    os.makedirs(bg_dir, exist_ok=True)
    bg_count = 0
    if os.path.isdir(BG_SRC_DIR):
        for p in sorted(glob.glob(os.path.join(BG_SRC_DIR, "*.png"))):
            dst = os.path.join(bg_dir, os.path.basename(p))
            if not os.path.exists(dst) or os.path.getmtime(p) > os.path.getmtime(dst):
                im_bg = Image.open(p).convert("RGB").resize((CANVAS_W, CANVAS_H), Image.LANCZOS)
                im_bg.save(dst, optimize=True)
            bg_count += 1

    # 4. Generate clean package icon (64x80 thumbnail of minion frame)
    icon_im = Image.open(os.path.join(COS_IMG_DIR, "minion-mage.png")).convert("RGBA")
    bg = Image.new("RGBA", icon_im.size, (26, 28, 34, 255))
    bg = Image.alpha_composite(bg, icon_im).convert("RGB").resize((64, 80), Image.LANCZOS)
    bg.save(os.path.join(game_dir, "back.png"))
    bg.save(os.path.join(style_dir, "back.png"))

    # 5. Write UTF-8-BOM `game` and `style` files
    game_text = build_game_text(emblem_codes, mini_set)
    style_text = build_style_text(specs, mask_bboxes, emblem_bbox)

    with open(os.path.join(game_dir, "game"), "w", encoding="utf-8-sig") as f:
        f.write(game_text)
    with open(os.path.join(style_dir, "style"), "w", encoding="utf-8-sig") as f:
        f.write(style_text)

    print(f"Built HearthstoneV2 -> {out_dir}")
    print(f"  game:    {game_dir} ({len(game_text)} chars)")
    print(f"  style:   {style_dir} ({len(style_text)} chars)")
    print(f"  layers:  {copied} CardmonyOS PNGs, {bg_count} backgrounds (540x764), 6 portrait masks, {len(emblem_codes)} emblems (+{len(mini_set)} minis)")
    print(f"  emblem union bbox: {emblem_bbox}")
    return game_dir, style_dir


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "build_mse_static", "data"))
    ap.add_argument("--also", action="append", default=[])
    args = ap.parse_args()

    targets = [args.out] + [p for p in args.also if p]
    for t in targets:
        build_package(t)


if __name__ == "__main__":
    main()
