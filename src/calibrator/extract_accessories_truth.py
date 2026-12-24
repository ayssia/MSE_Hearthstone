"""Extract client render JSON & 3D prefab truth for card accessories:
- Death Knight Runes (1 / 2 / 3 slots)
- Keyword Badges (Tradeable / Prepare / Forge)
- Multiclass Ribbon & Faction Banners
- Expansion Watermarks (Description_mesh _SecondTex shader params)

Outputs:
    truth/specs/accessories_client_truth.json
    out/m2_accessories_calibration.png

Usage:
    python src/calibrator/extract_accessories_truth.py
"""
import glob
import json
import os
import sys
import warnings

import numpy as np
from PIL import Image, ImageDraw

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract_client_specs import (  # noqa: E402
    CARD_DEFS,
    COS_IMG_DIR,
    PrefabLoader,
    build_or_load_cab_map,
    cos_bbox,
    transform_pts,
    world_to_px,
)

DUMP_DIR = os.path.join(ROOT, "runtime_dump", "cards")
SPEC_DIR = os.path.join(ROOT, "truth", "specs")
OUT_DIR = os.path.join(ROOT, "out")
SPECS = json.load(open(os.path.join(SPEC_DIR, "card_specs.json"), encoding="utf-8"))


def project_geom_item_to_540(item, root_mat_inv, ctype):
    pts = np.array(item["verts"], dtype=np.float64).reshape(-1, 3)
    m = np.array(item["matrix"], dtype=np.float64)
    world_pts = transform_pts(m, pts)
    local_pts = transform_pts(root_mat_inv, world_pts)
    tf = SPECS[ctype]["transform"]
    xy = world_to_px(local_pts, tf["ppu"], tf["origin_x"], tf["origin_y"])
    return [
        round(float(xy[:, 0].min()), 2),
        round(float(xy[:, 1].min()), 2),
        round(float(xy[:, 0].max()), 2),
        round(float(xy[:, 1].max()), 2),
    ]


def project_bounds_to_540(bounds_dict, root_mat_inv, ctype):
    c = np.array(bounds_dict["c"], dtype=np.float64)
    h = np.array(bounds_dict["s"], dtype=np.float64) * 0.5
    corners = np.array([
        c + [sx * h[0], sy * h[1], sz * h[2]]
        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
    ], dtype=np.float64)
    local_pts = transform_pts(root_mat_inv, corners)
    tf = SPECS[ctype]["transform"]
    xy = world_to_px(local_pts, tf["ppu"], tf["origin_x"], tf["origin_y"])
    return [
        round(float(xy[:, 0].min()), 2),
        round(float(xy[:, 1].min()), 2),
        round(float(xy[:, 0].max()), 2),
        round(float(xy[:, 1].max()), 2),
    ]


def bbox_diff(pred, cos_b):
    if not pred or not cos_b:
        return None
    px0, py0, px1, py1 = pred
    cx0, cy0, cx1, cy1 = cos_b
    return {
        "pred_bbox": [round(px0, 2), round(py0, 2), round(px1, 2), round(py1, 2)],
        "cos_bbox": [round(cx0, 2), round(cy0, 2), round(cx1, 2), round(cy1, 2)],
        "d_center": [round(((px0 + px1) - (cx0 + cx1)) * 0.5, 2), round(((py0 + py1) - (cy0 + cy1)) * 0.5, 2)],
        "d_size": [round((px1 - px0) - (cx1 - cx0), 2), round((py1 - py0) - (cy1 - cy0), 2)],
    }


def extract_runtime_dump_truth():
    """Extract real client render JSON + geom JSON truth from runtime_dump/cards/*."""
    runtime_records = {}
    for card in sorted(os.listdir(DUMP_DIR)):
        cdir = os.path.join(DUMP_DIR, card)
        if not os.path.isdir(cdir):
            continue
        rfs = sorted(glob.glob(os.path.join(cdir, "render_cmd_*.json")))
        gfs = sorted(glob.glob(os.path.join(cdir, "geom_cmd_*.json")))
        tfs = sorted(glob.glob(os.path.join(cdir, "**", "text.json"), recursive=True))
        if not rfs:
            continue

        # Identify card name & type
        card_name = card
        ctype = "spell" if "法术" in card else "minion"
        if tfs:
            td = json.load(open(tfs[0], encoding="utf-8"))
            for it in td.get("texts", []):
                if "NameUberText" in it.get("path", ""):
                    card_name = it.get("text", card)
                    if "NonQuestObjects" in it.get("path", "") or "300x44" in str(it.get("tex", {})):
                        ctype = "spell"
                    break

        rd = json.load(open(rfs[0], encoding="utf-8"))
        items = rd.get("items") or rd.get("renderers") or []
        gd = json.load(open(gfs[0], encoding="utf-8")) if gfs else {}
        root_m = np.array(gd["rootMatrix"], dtype=np.float64) if "rootMatrix" in gd else None
        root_inv = np.linalg.inv(root_m) if root_m is not None else None
        geom_by_rel = {}
        for it in gd.get("items", []):
            if it.get("verts"):
                gp = it["path"]
                geom_by_rel[gp] = it
                if "CurrentBigActor/" in gp:
                    geom_by_rel[gp.split("CurrentBigActor/", 1)[-1]] = it
                if gp.startswith("RootObject/"):
                    geom_by_rel[gp] = it

        rec = {
            "card_name": card_name,
            "card_type": ctype,
            "source_render_json": os.path.relpath(rfs[0], ROOT).replace("\\", "/"),
            "source_geom_json": os.path.relpath(gfs[0], ROOT).replace("\\", "/") if gfs else None,
            "watermark": None,
            "badges": [],
            "runes": [],
            "multiclass_or_faction": [],
        }

        for it in items:
            p = it.get("path", "")
            if "CurrentBigActor" not in p:
                continue
            if not (it.get("enabled", True) and it.get("activeInHierarchy", True)):
                continue
            rel = p.split("CurrentBigActor/", 1)[-1]
            low = rel.lower()
            mats = it.get("materials") or []
            m0 = mats[0] if mats else {}
            props = m0.get("props") or {}

            entry = {
                "path": rel,
                "shader": m0.get("shader", ""),
                "material": m0.get("name", ""),
                "props": props,
            }
            g_item = geom_by_rel.get(p) or geom_by_rel.get(rel)
            if root_inv is not None and g_item is not None:
                entry["bbox_540"] = project_geom_item_to_540(g_item, root_inv, ctype)
            elif root_inv is not None and isinstance(it.get("bounds"), dict) and "c" in it["bounds"]:
                entry["bbox_540"] = project_bounds_to_540(it["bounds"], root_inv, ctype)
                entry["screen_rect"] = it.get("screenRect")

            if rel.endswith("Description_mesh"):
                rec["watermark"] = {
                    "path": rel,
                    "shader": m0.get("shader", ""),
                    "second_tex": props.get("_SecondTex"),
                    "second_tint": props.get("_SecondTint"),
                    "blend_intensity": props.get("_BlendIntensity"),
                    "bbox_540": entry.get("bbox_540"),
                }
            elif any(k in low for k in ("tradable", "tradeable", "prepareable", "forge")):
                rec["badges"].append(entry)
            elif "rune" in low:
                rec["runes"].append(entry)
            elif any(k in low for k in ("multiclass", "faction")):
                rec["multiclass_or_faction"].append(entry)

        runtime_records[card] = rec
    return runtime_records


def extract_prefab_accessory_truth():
    """Extract 3D prefab mesh bboxes in 540x670 for DK runes, multiclass ribbon, and faction banners."""
    cab_map = build_or_load_cab_map()
    loader = PrefabLoader(cab_map)
    nodes = loader.walk_prefab(CARD_DEFS["minion"]["bundle"], CARD_DEFS["minion"]["root"])
    tf = SPECS["minion"]["transform"]
    ppu, ox, oy = tf["ppu"], tf["origin_x"], tf["origin_y"]

    def node_bbox(subpath):
        nd = nodes.get(subpath)
        if not nd or not nd["mf"]:
            return None
        md = loader.load_mesh(nd["bn"], nd["mf"][0], nd["mf"][1], nd["mf"][2])
        if not md or len(md["pos"]) == 0:
            return None
        wpts = transform_pts(nd["world_m"], md["pos"])
        xy = world_to_px(wpts, ppu, ox, oy)
        return [
            round(float(xy[:, 0].min()), 2),
            round(float(xy[:, 1].min()), 2),
            round(float(xy[:, 0].max()), 2),
            round(float(xy[:, 1].max()), 2),
        ]

    prefab_acc = {
        "rune_holder": {
            "client_node": "RootObject/RuneBanner/Card_Hand_Deathknight_Banner/RuneHolder_Mesh",
            "compare": bbox_diff(
                node_bbox("RootObject/RuneBanner/Card_Hand_Deathknight_Banner/RuneHolder_Mesh"),
                cos_bbox("ru-base.png"),
            ),
        },
        "rune_slots": {
            "one_1": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/OneRune/Resource_Rune/Rune"), cos_bbox("ru-blood-1.png")),
            "two_1": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/TwoRunes/Resource_Rune (1)/Rune"), cos_bbox("ru-blood-1.png")),
            "two_2": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/TwoRunes/Resource_Rune (2)/Rune"), cos_bbox("ru-blood-2.png")),
            "three_1": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/ThreeRunes/Resource_Rune (3)/Rune"), cos_bbox("ru-blood-1-3.png")),
            "three_2": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/ThreeRunes/Resource_Rune (4)/Rune"), cos_bbox("ru-blood-2-3.png")),
            "three_3": bbox_diff(node_bbox("RootObject/RuneBanner/RuneLayouts/ThreeRunes/Resource_Rune (5)/Rune"), cos_bbox("ru-blood-3-3.png")),
        },
        "multiclass_ribbon": {
            "client_node": "RootObject/Multiclass_Ribbon/Ribbon_Root/Multiclass_Ribbon_mesh",
            "compare": bbox_diff(
                node_bbox("RootObject/Multiclass_Ribbon/Ribbon_Root/Multiclass_Ribbon_mesh"),
                cos_bbox("multi-class.png"),
            ),
        },
        "faction_banner": {
            "client_node": "RootObject/Mesh/Faction_Banner_Mesh/Lettuce_Faction_Horde",
            "compare": bbox_diff(
                node_bbox("RootObject/Mesh/Faction_Banner_Mesh/Lettuce_Faction_Horde"),
                cos_bbox("camp-zerg.png"),
            ),
        },
    }
    return prefab_acc


def main():
    runtime_truth = extract_runtime_dump_truth()
    prefab_truth = extract_prefab_accessory_truth()

    # Cross-check runtime badges against CardmonyOS ba-tradeable.png & ba-prepare.png
    badge_checks = {}
    for card_key, cos_png in [("可交易1", "ba-tradeable.png"), ("可交易2", "ba-tradeable.png"), ("预备1", "ba-prepare.png"), ("预备2", "ba-prepare.png")]:
        rec = runtime_truth.get(card_key, {})
        for b in rec.get("badges", []):
            if "Shadow" not in b["path"] and b.get("bbox_540"):
                badge_checks[f"{cos_png}@{card_key}"] = {
                    "cos_png": cos_png,
                    "source_card": f"{card_key} ({rec['card_name']})",
                    "client_path": b["path"],
                    "shader": b["shader"],
                    "main_tex": b["props"].get("_MainTex"),
                    "compare": bbox_diff(b["bbox_540"], cos_bbox(cos_png)),
                }

    out_json = {
        "canvas": [540, 670],
        "prefab_accessories": prefab_truth,
        "runtime_badge_checks": badge_checks,
        "runtime_cards_render_json": runtime_truth,
    }
    out_path = os.path.join(SPEC_DIR, "accessories_client_truth.json")
    json.dump(out_json, open(out_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"Saved client accessories render JSON -> {out_path}\n")

    print("=== 1. Prefab Accessories vs CardmonyOS (540x670) ===")
    for k, v in prefab_truth.items():
        if k == "rune_slots":
            for sk, sv in v.items():
                if sv:
                    print(f"  rune {sk:<10} dCenter={sv['d_center']}  dSize={sv['d_size']}  pred={sv['pred_bbox']} vs cos={sv['cos_bbox']}")
        else:
            c = v["compare"]
            if c:
                print(f"  {k:<18} dCenter={c['d_center']}  dSize={c['d_size']}  pred={c['pred_bbox']} vs cos={c['cos_bbox']}")

    print("\n=== 2. Runtime Dump Badges vs CardmonyOS (540x670) ===")
    for cos_png, info in badge_checks.items():
        c = info["compare"]
        print(f"  {cos_png:<18} ({info['source_card']}) tex={info['main_tex']}")
        print(f"     dCenter={c['d_center']}  dSize={c['d_size']}  pred={c['pred_bbox']} vs cos={c['cos_bbox']}")

    print("\n=== 3. Runtime Dump Watermarks (Description_mesh _SecondTex) ===")
    for ck, rec in runtime_truth.items():
        wm = rec.get("watermark")
        if wm:
            print(f"  {ck:<14} ({rec['card_name']:<8}) _SecondTex={wm['second_tex']}  tint={wm['second_tint']}  intensity={wm['blend_intensity']}")

    # Render a 2x2 visual calibration overlay for Runes / Tradeable / Prepare / Multiclass+Faction
    panels = []
    panel_specs = [
        ("DK 3-RUNES", ["minion-dk.png", "minion-text.png", "minion-name.png", "ru-base.png", "ru-blood-1-3.png", "ru-frost-2-3.png", "ru-unholy-3-3.png", "cost.png"], [
            (prefab_truth["rune_holder"]["compare"]["pred_bbox"], (0, 255, 255, 255)),
            (prefab_truth["rune_slots"]["three_1"]["pred_bbox"], (255, 80, 80, 255)),
            (prefab_truth["rune_slots"]["three_2"]["pred_bbox"], (80, 220, 255, 255)),
            (prefab_truth["rune_slots"]["three_3"]["pred_bbox"], (100, 255, 100, 255)),
        ]),
        ("TRADEABLE (可交易1)", ["minion-neutral.png", "minion-text.png", "minion-name.png", "ba-tradeable.png", "cost.png"], [
            (badge_checks["ba-tradeable.png@可交易1"]["compare"]["pred_bbox"], (0, 255, 120, 255)) if "ba-tradeable.png@可交易1" in badge_checks else (None, None),
        ]),
        ("PREPARE (预备1)", ["minion-neutral.png", "minion-text.png", "minion-name.png", "ba-prepare.png", "cost.png"], [
            (badge_checks["ba-prepare.png@预备1"]["compare"]["pred_bbox"], (255, 200, 0, 255)) if "ba-prepare.png@预备1" in badge_checks else (None, None),
        ]),
        ("MULTICLASS + FACTION", ["minion-left-warlock.png", "minion-right-mage.png", "multi-class.png", "camp-kabal.png", "minion-text.png", "minion-name.png", "cost.png"], [
            (prefab_truth["multiclass_ribbon"]["compare"]["pred_bbox"], (255, 80, 255, 255)),
        ]),
    ]
    grid = Image.new("RGBA", (540 * 2, 670 * 2), (18, 20, 24, 255))
    for idx, (title, imgs, boxes) in enumerate(panel_specs):
        c = Image.new("RGBA", (540, 670), (22, 24, 28, 255))
        for nm in imgs:
            p = os.path.join(COS_IMG_DIR, nm)
            if os.path.exists(p):
                c = Image.alpha_composite(c, Image.open(p).convert("RGBA"))
        d = ImageDraw.Draw(c)
        for bx, col in boxes:
            if bx:
                d.rectangle(bx, outline=col, width=2)
        d.text((12, 10), f"{title} (box = client truth)", fill=(255, 255, 255, 255))
        grid.paste(c, ((idx % 2) * 540, (idx // 2) * 670))
    ov_path = os.path.join(OUT_DIR, "m2_accessories_calibration.png")
    grid.save(ov_path)
    print(f"\nSaved accessories calibration overlay -> {ov_path}")


if __name__ == "__main__":
    main()
