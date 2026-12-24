"""Render full accessory reference sheets (Runes, Badges, Multiclass/Faction, Watermarks)
and side-by-side comparisons against real client screenshots from runtime_dump/cards/.

Outputs:
    out/m2_accessories_showcase.png
    out/m2_accessories_vs_client.png

Usage:
    python src/renderer/render_accessories_ref.py
"""
import glob
import json
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from card_renderer import render_card  # noqa: E402

DUMP_DIR = os.path.join(ROOT, "runtime_dump", "cards")
OUT_DIR = os.path.join(ROOT, "out")


ACCESSORY_SHOWCASE = [
    {
        "label": "DK 3-RUNES + WATERMARK (mlk)",
        "card": {
            "type": "minion",
            "cls": "dk",
            "rarity": "legendary",
            "name": "老腐和老墓",
            "cost": 6,
            "attack": 5,
            "health": 6,
            "race": "亡灵",
            "runes": "bfu",
            "emblem": "mlk",
            "text": "<b>战吼：</b>消耗你所有的<b>残骸</b>，召唤一个属性值等同于所消耗<b>残骸</b>数量的软泥怪。",
        },
    },
    {
        "label": "TRADEABLE + WATERMARK (cs2024)",
        "card": {
            "type": "minion",
            "cls": "neutral",
            "rarity": "common",
            "name": "锈烂蝰蛇",
            "cost": 3,
            "attack": 3,
            "health": 4,
            "race": "野兽",
            "badge": "tradeable",
            "emblem": "cs2024",
            "text": "<b>可交易</b>\n<b>战吼：</b>摧毁对手的武器。",
        },
    },
    {
        "label": "FORGE + SPELL WATERMARK (ttn)",
        "card": {
            "type": "spell",
            "cls": "warrior",
            "rarity": "rare",
            "name": "熔火锻造",
            "cost": 2,
            "race": "火焰",
            "badge": "forge",
            "emblem": "ttn",
            "text": "<b>锻造：</b>获得5点护甲值。抽一张武器牌，使其获得+2/+2。",
        },
    },
    {
        "label": "PREPARE + EVENT WATERMARK",
        "card": {
            "type": "minion",
            "cls": "neutral",
            "rarity": "common",
            "name": "坑道地卜师",
            "cost": 2,
            "attack": 2,
            "health": 3,
            "badge": "prepare",
            "emblem": "event",
            "text": "<b>预备</b>\n<b>战吼：</b>使一个友方随从获得+1/+1。",
        },
    },
    {
        "label": "DUAL-CLASS + MULTICLASS + KABAL + WATERMARK",
        "card": {
            "type": "minion",
            "cls": "warlock",
            "second_cls": "mage",
            "rarity": "legendary",
            "name": "卡扎库斯",
            "cost": 4,
            "attack": 3,
            "health": 3,
            "multi_tag": True,
            "camp": "kabal",
            "emblem": "msg",
            "text": "<b>战吼：</b>如果你的牌库里没有相同的牌，则为你量身打造一个自定义法术。",
        },
    },
    {
        "label": "ZERG CAMP + MINISET WATERMARK (gdb-mini)",
        "card": {
            "type": "minion",
            "cls": "dk",
            "rarity": "epic",
            "name": "感染者",
            "cost": 3,
            "attack": 3,
            "health": 2,
            "race": "亡灵",
            "camp": "zerg",
            "emblem": "gdb",
            "mini": True,
            "text": "<b>亡语：</b>在本局对战的剩余时间内，你的异虫随从拥有+1/+1。",
        },
    },
]


def load_dump_fields(folder, ctype, cls, rarity, badge=None, emblem=None, mini=False):
    base = os.path.join(DUMP_DIR, folder)
    tfs = sorted(glob.glob(os.path.join(base, "**", "text.json"), recursive=True))
    shots = [s for s in sorted(glob.glob(os.path.join(base, "shot_cmd_*.png"))) if "same" not in os.path.basename(s)]
    d = json.load(open(tfs[0], encoding="utf-8"))
    fields = {
        "type": ctype,
        "cls": cls,
        "rarity": rarity,
        "badge": badge,
        "emblem": emblem,
        "mini": mini,
    }
    races = []
    for it in d.get("texts", []):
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
    if races:
        multi = [t for lf, t in races if lf == "Multi_RaceUberText" and "\n" in t]
        fields["race"] = multi[0] if multi else races[0][1]
    return fields, (shots[0] if shots else None)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    # 1. 3x2 Accessories Reference Showcase
    grid = Image.new("RGBA", (540 * 3, 670 * 2), (20, 22, 26, 255))
    for i, item in enumerate(ACCESSORY_SHOWCASE):
        im = render_card(item["card"])
        d = ImageDraw.Draw(im)
        d.text((10, 6), item["label"], fill=(210, 230, 255, 255))
        grid.paste(im, ((i % 3) * 540, (i // 3) * 670), im)
        print(f"Showcase [{i+1}/6] {item['label']} -> {item['card']['name']}")
    out_showcase = os.path.join(OUT_DIR, "m2_accessories_showcase.png")
    grid.save(out_showcase)
    print(f"Saved showcase -> {out_showcase}")

    # 2. Side-by-side comparison against real client dumps (可交易1/2, 预备1/2)
    cmp_specs = [
        ("可交易1", "minion", "neutral", "common", "tradeable", None, False),
        ("可交易2", "spell",  "hunter",  "common", "tradeable", "cs2024", False),
        ("预备1",   "minion", "neutral", "epic",   "prepare",   "event", False),
        ("预备2",   "minion", "neutral", "rare",   "prepare",   "tlc", False),
    ]
    rows = []
    for folder, ctype, cls, rarity, badge, emblem, mini in cmp_specs:
        fields, shot_path = load_dump_fields(folder, ctype, cls, rarity, badge=badge, emblem=emblem, mini=mini)
        print(f"Compare {folder}: name={fields.get('name')!r} badge={badge} emblem={emblem} race={fields.get('race')!r}")
        ours = render_card(fields)
        shot = Image.open(shot_path).convert("RGBA")
        crop = shot.crop((645, 95, 1265, 865)).resize((540, 670), Image.BICUBIC)
        pair = Image.new("RGBA", (540 * 2, 670), (20, 22, 26, 255))
        pair.paste(crop, (0, 0))
        pair.paste(ours, (540, 0), ours)
        d = ImageDraw.Draw(pair)
        d.text((12, 10), f"CLIENT SHOT: {folder}", fill=(255, 255, 0, 255))
        d.text((552, 10), f"V2 RENDER: {fields.get('name')}", fill=(0, 255, 160, 255))
        rows.append(pair)

    out_cmp = Image.new("RGBA", (540 * 2, 670 * len(rows)), (20, 22, 26, 255))
    for i, r in enumerate(rows):
        out_cmp.paste(r, (0, i * 670))
    cmp_path = os.path.join(OUT_DIR, "m2_accessories_vs_client.png")
    out_cmp.save(cmp_path)
    print(f"Saved client comparison -> {cmp_path}")


if __name__ == "__main__":
    main()
