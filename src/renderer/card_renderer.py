"""Full 6-card-type reference card compositor (CardmonyOS 540x670 art layers + client-truth text).

Usage:
    python src/renderer/card_renderer.py              # render 6-card-type showcase grid
"""
from collections import deque
from functools import lru_cache
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from text_render import (  # noqa: E402
    load_specs,
    render_description,
    render_name,
    render_number,
    render_race,
)

COS_IMG_DIR = os.path.join(ROOT, "vendor", "CardmonyOS", "src", "assets", "img")
OUT_DIR = os.path.join(ROOT, "out")

# From vendor/CardmonyOS/src/illustrationBounds.js (canvas 540x670)
ILLUSTRATION_BOUNDS = {
    "minion":   {"cx": 271.0,  "cy": 243.0,  "w": 234.0,  "h": 326.0},
    "spell":    {"cx": 269.47, "cy": 251.94, "w": 300.86, "h": 249.81},
    "weapon":   {"cx": 271.5,  "cy": 244.0,  "w": 264.0,  "h": 264.0},
    "location": {"cx": 269.86, "cy": 225.3,  "w": 330.69, "h": 285.48},
    "hero":     {"cx": 269.71, "cy": 227.83, "w": 223.85, "h": 254.02},
    "power":    {"cx": 270.47, "cy": 233.27, "w": 170.89, "h": 165.29},
}


def _load_cos(name):
    p = os.path.join(COS_IMG_DIR, f"{name}.png")
    if not os.path.exists(p):
        raise FileNotFoundError(f"CardmonyOS asset not found: {p}")
    return Image.open(p).convert("RGBA")


def _paste_layer(canvas, name, dx=0, dy=0):
    layer = _load_cos(name)
    if dx or dy:
        shifted = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shifted.paste(layer, (dx, dy))
        layer = shifted
    return Image.alpha_composite(canvas, layer)


def _blend_composite(dst_im, src_im, mode, alpha=1.0):
    """W3C Canvas 2D blend modes (multiply / color-burn / color-dodge) over RGBA image."""
    dst = np.array(dst_im, dtype=np.float32) / 255.0
    src = np.array(src_im, dtype=np.float32) / 255.0
    sa = src[:, :, 3:4] * float(alpha)
    da = dst[:, :, 3:4]
    cb = dst[:, :, :3]
    cs = src[:, :, :3]

    if mode == "multiply":
        blended = cb * cs
    elif mode == "color-burn":
        blended = np.where(
            cb >= 1.0 - 1e-6,
            1.0,
            np.where(cs <= 1e-6, 0.0, 1.0 - np.minimum(1.0, (1.0 - cb) / np.maximum(cs, 1e-6))),
        )
    elif mode == "color-dodge":
        blended = np.where(
            cb <= 1e-6,
            0.0,
            np.where(cs >= 1.0 - 1e-6, 1.0, np.minimum(1.0, cb / np.maximum(1.0 - cs, 1e-6))),
        )
    else:
        blended = cs

    # Porter-Duff source-over with blend formula:
    # out_rgb * out_a = (1 - sa) * da * cb + sa * (1 - da) * cs + sa * da * blended
    out_a = sa + da * (1.0 - sa)
    out_pm = (1.0 - sa) * da * cb + sa * (1.0 - da) * cs + sa * da * blended
    out_rgb = np.where(out_a > 1e-5, out_pm / np.maximum(out_a, 1e-5), 0.0)
    res = np.zeros((dst.shape[0], dst.shape[1], 4), dtype=np.uint8)
    res[:, :, :3] = np.clip(np.round(out_rgb * 255.0), 0, 255).astype(np.uint8)
    res[:, :, 3:4] = np.clip(np.round(out_a * 255.0), 0, 255).astype(np.uint8)
    return Image.fromarray(res, mode="RGBA")


def _tint_mask(emblem_im, hex_rgb):
    """Fill an RGBA layer with solid hex_rgb masked by emblem_im's alpha (destination-in)."""
    arr = np.array(emblem_im)
    r = int(hex_rgb[1:3], 16)
    g = int(hex_rgb[3:5], 16)
    b = int(hex_rgb[5:7], 16)
    out = np.zeros_like(arr)
    out[:, :, 0] = r
    out[:, :, 1] = g
    out[:, :, 2] = b
    out[:, :, 3] = arr[:, :, 3]
    return Image.fromarray(out, mode="RGBA")


# Expansion watermark layout & blend spec matching CardGenerate.vue drawEmblem()
EMBLEM_CFG = {
    "minion":   {"scale": 1.00, "dx":  0.0, "dy":  0.0, "c1": "#d9d9d9", "m1": "color-burn",  "c2": "#585858"},
    "spell":    {"scale": 0.90, "dx": -5.0, "dy": 19.0, "c1": "#e9e9e9", "m1": "color-burn",  "c2": "#505050"},
    "weapon":   {"scale": 0.96, "dx": -4.0, "dy":  0.0, "c1": "#484848", "m1": "color-dodge", "c2": "#272727"},
    "location": {"scale": 0.78, "dx": -2.0, "dy": 46.0, "c1": "#e9e9e9", "m1": "color-burn",  "c2": "#505050"},
    "hero":     {"scale": 0.78, "dx": -6.0, "dy": 35.0, "c1": "#e9e9e9", "m1": "color-burn",  "c2": "#505050"},
}


def _draw_emblem(canvas, ctype, emblem_code, mini=False, has_race=False):
    if ctype not in EMBLEM_CFG or not emblem_code or emblem_code == "none":
        return canvas
    name = f"emblem-{emblem_code}-mini" if mini else f"emblem-{emblem_code}"
    if not os.path.exists(os.path.join(COS_IMG_DIR, f"{name}.png")):
        name = f"emblem-{emblem_code}"
        if not os.path.exists(os.path.join(COS_IMG_DIR, f"{name}.png")):
            return canvas
    src = _load_cos(name)
    cfg = EMBLEM_CFG[ctype]
    w, h = 540, 670
    sc = cfg["scale"]
    y_shift = -10.0 if (has_race and ctype in ("minion", "spell")) else 0.0
    dx = cfg["dx"] + w * (1.0 - sc) * 0.5
    dy = y_shift + cfg["dy"] + h * (1.0 - sc) * 0.5

    placed = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if abs(sc - 1.0) > 1e-4:
        nw, nh = int(round(w * sc)), int(round(h * sc))
        resized = src.resize((nw, nh), Image.BICUBIC)
        placed.paste(resized, (int(round(dx)), int(round(dy))))
    else:
        placed.paste(src, (int(round(dx)), int(round(dy))))

    c1 = _tint_mask(placed, cfg["c1"])
    c2 = _tint_mask(placed, cfg["c2"])
    canvas = _blend_composite(canvas, c1, cfg["m1"], alpha=0.95)
    canvas = _blend_composite(canvas, placed, "multiply", alpha=0.95)
    canvas = _blend_composite(canvas, placed, "multiply", alpha=0.68)
    canvas = _blend_composite(canvas, c2, "color-dodge", alpha=0.68)
    return canvas


def _parse_runes(runes):
    """Normalize runes (e.g. 'bfu' or ['blood', 'frost', 'unholy']) into sorted list of <=3."""
    if not runes:
        return []
    alias = {"b": "blood", "f": "frost", "u": "unholy", "blood": "blood", "frost": "frost", "unholy": "unholy"}
    if isinstance(runes, str):
        raw = [alias[ch] for ch in runes.lower() if ch in alias]
    else:
        raw = [alias[str(x).lower()] for x in runes if str(x).lower() in alias]
    order = {"blood": 0, "frost": 1, "unholy": 2}
    raw.sort(key=lambda r: order[r])
    return raw[:3]


# Frame layers that form the closed portrait aperture for each card type
FRAME_APERTURE_LAYERS = {
    "minion":   ["minion-warlock", "minion-name"],
    "spell":    ["spell-mage", "spell-name"],
    "weapon":   ["weapon-warrior", "weapon-name"],
    "location": ["location-mage", "location-border", "location-name"],
    "hero":     ["hero-mage", "hero-name"],
    "power":    ["power-base", "power-cost"],
}


@lru_cache(maxsize=16)
def _portrait_mask(card_type):
    """Extract exact pixel-accurate portrait aperture mask by flood-filling the enclosed
    transparent hole inside each card type's frame layers, then dilating by 3px so art
    tucks cleanly beneath the frame rim with zero black gaps or outer bleed.
    """
    b = ILLUSTRATION_BOUNDS[card_type]
    frame = Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    for nm in FRAME_APERTURE_LAYERS[card_type]:
        frame = Image.alpha_composite(frame, _load_cos(nm))
    alpha = np.array(frame)[:, :, 3]
    # Barrier = opaque frame rim (alpha >= 200)
    solid = alpha >= 200

    sx, sy = int(round(b["cx"])), int(round(b["cy"]))
    H, W = solid.shape
    visited = np.zeros((H, W), dtype=bool)
    q = deque()
    if not solid[sy, sx]:
        visited[sy, sx] = True
        q.append((sy, sx))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < H and 0 <= nx < W and not visited[ny, nx] and not solid[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    # Sanity check: hole must be strictly enclosed (never touch canvas outer border)
    if visited[0, :].any() or visited[-1, :].any() or visited[:, 0].any() or visited[:, -1].any():
        raise RuntimeError(f"Portrait aperture not enclosed for card_type={card_type}")

    # Dilate by 3px (Euclidean) so art extends cleanly under anti-aliased inner frame edge
    r = 3
    pad = np.pad(visited, ((r, r), (r, r)), mode="constant", constant_values=False)
    dil = np.zeros_like(visited)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r:
                dil |= pad[r + dy : r + dy + H, r + dx : r + dx + W]
    return Image.fromarray((dil.astype(np.uint8) * 255), mode="L")


def _draw_art(canvas, card_type, art_path=None):
    b = ILLUSTRATION_BOUNDS[card_type]
    if art_path and os.path.exists(art_path):
        src = Image.open(art_path).convert("RGBA")
    else:
        # Procedural rich warm/cool fantasy gradient placeholder when no art supplied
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
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        for ch in range(3):
            arr[:, :, ch] = np.clip(c0[ch] * (1 - t) + c1[ch] * t, 0, 255).astype(np.uint8)
        arr[:, :, 3] = 255
        src = Image.fromarray(arr, mode="RGBA")

    # Cover fit to illustrationBounds (+4px bleed)
    tw, th = b["w"] + 8, b["h"] + 8
    scale = max(tw / src.width, th / src.height)
    nw = max(1, int(round(src.width * scale)))
    nh = max(1, int(round(src.height * scale)))
    resized = src.resize((nw, nh), Image.BICUBIC)
    ox = int(round(b["cx"] - nw * 0.5))
    oy = int(round(b["cy"] - nh * 0.5))

    art_layer = Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    art_layer.paste(resized, (ox, oy))
    mask = _portrait_mask(card_type)
    # Intersect art alpha with portrait mask
    a = np.minimum(np.array(art_layer)[:, :, 3], np.array(mask))
    arr = np.array(art_layer)
    arr[:, :, 3] = a
    return Image.alpha_composite(canvas, Image.fromarray(arr, mode="RGBA"))


def render_card(card):
    """Render a full 540x670 Hearthstone card from a card dict.

    Fields:
        type: 'minion' | 'spell' | 'weapon' | 'location' | 'hero' | 'power'
        cls: 'druid'|'hunter'|'mage'|'paladin'|'priest'|'rogue'|'shaman'|'warlock'|'warrior'|'dh'|'dk'|'neutral'
        second_cls: optional second class for dual-class cards
        rarity: 'free' | 'common' | 'rare' | 'epic' | 'legendary'
        dragon: bool (defaults True if rarity == 'legendary')
        name: str
        text: str (supports <b>, <i>, \n)
        cost: int|str|None
        attack: int|str|None
        health: int|str|None (durability for weapon/location)
        armor: int|str|None (for hero)
        race: str|None (use '/' or '\n' for dual race)
        art: optional path to portrait image
        emblem: optional expansion watermark code (e.g. 'mlk', 'ttn', 'event', 'msg', 'gdb', 'tlc')
        mini: bool (use miniset watermark variant if available)
        badge: optional keyword badge ('tradeable' | 'forge' | 'prepare')
        runes: optional DK runes (e.g. 'bfu', 'bb', ['blood', 'frost', 'unholy'])
        multi_tag: bool (show multiclass ribbon on right rim)
        camp: optional faction banner ('goons' | 'kabal' | 'lotus' | 'protoss' | 'terran' | 'zerg')
    """
    specs = load_specs()
    ctype = card["type"]
    cls = card.get("cls", "neutral")
    sec_cls = card.get("second_cls")
    rarity = card.get("rarity", "common")
    dragon = card.get("dragon", rarity == "legendary")
    race = (card.get("race") or "").strip()
    emblem = card.get("emblem")
    mini = bool(card.get("mini", False))
    badge = card.get("badge")
    runes = _parse_runes(card.get("runes"))
    multi_tag = bool(card.get("multi_tag", False))
    camp = card.get("camp")

    canvas = Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    canvas = _draw_art(canvas, ctype, card.get("art"))

    if ctype != "power":
        if sec_cls:
            canvas = _paste_layer(canvas, f"{ctype}-left-{cls}")
            canvas = _paste_layer(canvas, f"{ctype}-right-{sec_cls}")
        else:
            canvas = _paste_layer(canvas, f"{ctype}-{cls}")

        if ctype == "location":
            canvas = _paste_layer(canvas, "location-border")

        if dragon:
            canvas = _paste_layer(canvas, f"{ctype}-dragon")

        if multi_tag:
            canvas = _paste_layer(canvas, "multi-class")
        if camp and camp != "none":
            canvas = _paste_layer(canvas, f"camp-{camp}")

        canvas = _paste_layer(canvas, f"{ctype}-text")

        if ctype in ("minion", "spell") and race:
            is_dual = ("/" in race or "\n" in race) and ctype == "minion"
            if is_dual:
                canvas = _paste_layer(canvas, "minion-second-race")
            else:
                canvas = _paste_layer(canvas, f"{ctype}-race")

        if rarity and rarity != "free":
            canvas = _paste_layer(canvas, f"{ctype}-ra-base")
            canvas = _paste_layer(canvas, f"{ctype}-ra-{rarity}")

        if emblem:
            canvas = _draw_emblem(canvas, ctype, emblem, mini=mini, has_race=bool(race))

        canvas = _paste_layer(canvas, f"{ctype}-name")

        if badge and badge != "none":
            canvas = _paste_layer(canvas, f"ba-{badge}", dy=8 if ctype == "location" else 0)

        if runes:
            canvas = _paste_layer(canvas, "ru-base")
            n_r = len(runes)
            for idx, rname in enumerate(runes, 1):
                suffix = f"{idx}-3" if n_r == 3 else f"{idx}"
                canvas = _paste_layer(canvas, f"ru-{rname}-{suffix}")

        if card.get("cost") is not None and str(card.get("cost")) != "":
            canvas = _paste_layer(canvas, "cost", dy=8 if ctype == "location" else 0)

        if card.get("attack") is not None and str(card.get("attack")) != "" and ctype in ("minion", "weapon"):
            canvas = _paste_layer(canvas, f"{ctype}-atk")

        if ctype in ("minion", "weapon", "location") and card.get("health") is not None and str(card.get("health")) != "":
            hp_img = "minion-hp" if ctype == "minion" else "weapon-hp"
            canvas = _paste_layer(canvas, hp_img)
        elif ctype == "hero" and card.get("armor") is not None and str(card.get("armor")) != "":
            canvas = _paste_layer(canvas, "hero-hp")
    else:
        canvas = _paste_layer(canvas, "power-base")
        canvas = _paste_layer(canvas, "power-cost")

    # ---- Client-truth text layers ----
    if card.get("name"):
        canvas = Image.alpha_composite(canvas, render_name(ctype, card["name"], specs))

    if card.get("text"):
        canvas = Image.alpha_composite(canvas, render_description(ctype, card["text"], specs))

    if card.get("cost") is not None and str(card.get("cost")) != "":
        canvas = Image.alpha_composite(canvas, render_number(ctype, "cost", card["cost"], specs))

    if card.get("attack") is not None and str(card.get("attack")) != "" and ctype in ("minion", "weapon"):
        canvas = Image.alpha_composite(canvas, render_number(ctype, "attack", card["attack"], specs))

    if ctype in ("minion", "weapon", "location") and card.get("health") is not None and str(card.get("health")) != "":
        canvas = Image.alpha_composite(canvas, render_number(ctype, "health", card["health"], specs))
    elif ctype == "hero" and card.get("armor") is not None and str(card.get("armor")) != "":
        canvas = Image.alpha_composite(canvas, render_number(ctype, "armor", card["armor"], specs))

    if race and ctype in ("minion", "spell", "location"):
        canvas = Image.alpha_composite(canvas, render_race(ctype, race, specs))

    return canvas


DEMO_CARDS = [
    {
        "type": "minion",
        "cls": "dk",
        "rarity": "legendary",
        "name": "冰喉",
        "cost": 7,
        "attack": 6,
        "health": 6,
        "race": "亡灵/龙",
        "text": "<b>嘲讽，亡语：</b>如果你的手牌中有龙牌，则对所有其他随从造成3点伤害。",
    },
    {
        "type": "spell",
        "cls": "mage",
        "rarity": "rare",
        "name": "爆炸符文",
        "cost": 3,
        "race": "火焰",
        "text": "<b>奥秘：</b>在你的对手使用一张随从牌后，对该随从造成6点伤害，超过其生命值的伤害将由对方英雄\n承受。",
    },
    {
        "type": "weapon",
        "cls": "warrior",
        "rarity": "epic",
        "name": "血吼",
        "cost": 7,
        "attack": 7,
        "health": 1,
        "text": "攻击随从不会消耗耐久度，改为降低1点攻击力。",
    },
    {
        "type": "location",
        "cls": "mage",
        "rarity": "rare",
        "name": "夜隐者圣所",
        "cost": 3,
        "health": 3,
        "text": "<b>冻结</b>一个敌方随从。召唤一个2/2的易爆骷髅。",
    },
    {
        "type": "hero",
        "cls": "mage",
        "rarity": "legendary",
        "name": "冰霜女巫吉安娜",
        "cost": 9,
        "armor": 5,
        "text": "<b>战吼：</b>召唤一个3/6的水元素。在本局对战的剩余时间内，你的所有元素具有<b>吸血</b>。",
    },
    {
        "type": "power",
        "cls": "mage",
        "rarity": "free",
        "name": "冰冷触摸",
        "cost": 2,
        "text": "<b>英雄技能</b>\n造成1点伤害。如果该英雄技能消灭了一个随从，召唤一个水元素。",
    },
]


def main():
    os.makedirs(os.path.join(OUT_DIR, "samples"), exist_ok=True)
    grid = Image.new("RGBA", (540 * 3, 670 * 2), (20, 22, 26, 255))
    for i, c in enumerate(DEMO_CARDS):
        im = render_card(c)
        im.save(os.path.join(OUT_DIR, "samples", f"{i+1:02d}_{c['type']}_{c['name']}.png"))
        grid.paste(im, ((i % 3) * 540, (i // 3) * 670), im)
        print(f"Rendered [{c['type']:<8}] {c['name']}")
    out_path = os.path.join(OUT_DIR, "m2_six_types_showcase.png")
    grid.save(out_path)
    print(f"\nSaved 6-type showcase -> {out_path}")


if __name__ == "__main__":
    main()
