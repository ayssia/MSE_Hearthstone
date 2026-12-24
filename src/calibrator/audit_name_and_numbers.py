"""Audit exact client m_LocalizedSettings (zhCN overrides), curved mesh physical strip sizes,
and runtime_dump rendererBounds / screenshot offsets for numbers & names.
"""
import glob
import json
import os
import sys
import warnings

import numpy as np
from PIL import Image
import UnityPy

warnings.filterwarnings("ignore")
UnityPy.config.FALLBACK_UNITY_VERSION = "6000.3.11f1"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src", "calibrator"))
from extract_client_specs import CARD_DEFS, PrefabLoader, build_or_load_cab_map  # noqa: E402

SPECS = json.load(open(os.path.join(ROOT, "truth", "specs", "card_specs.json"), encoding="utf-8"))


def audit_localized_and_strips():
    cab_map = build_or_load_cab_map()
    loader = PrefabLoader(cab_map)

    print("=== 1. Curved/Flat Name Mesh Physical Dimensions on 540x670 & m_LocalizedSettings ===")
    for kind, cfg in CARD_DEFS.items():
        nodes = loader.walk_prefab(cfg["bundle"], cfg["root"])
        nd = nodes[cfg["uber_nodes"]["name"]]
        u = nd["uber"]
        d = np.load(os.path.join(ROOT, "truth", "specs", "curved_meshes", f"{kind}.npz"))
        xy, uv = d["xy_540"], d["uv"]

        # Measure strip height at center x (near u=0.5) per unit v
        mid_mask = np.abs(uv[:, 0] - 0.5) < 0.08
        if mid_mask.sum() >= 2:
            sub_y = xy[mid_mask, 1]
            sub_v = uv[mid_mask, 1]
            # linear fit y vs v -> height for v in [0, 1]
            slope = abs(np.polyfit(sub_v, sub_y, 1)[0])
        else:
            slope = float(xy[:, 1].max() - xy[:, 1].min())
        # Measure width per unit u
        span_u = abs(np.polyfit(uv[:, 0], xy[:, 0], 1)[0])

        bw, bh = float(u["m_Width"]), float(u["m_Height"])
        cs = float(u["m_CharacterSize"])
        fs = float(u["m_FontSize"])
        # Exact theoretical em on 540x670 when text is rendered to Ortho(bw, bh) and mapped to (span_u, slope):
        # TextMesh em in Ortho space = fs * (cs * 0.01) * 0.1 * zhCN_font_scale(45/40 = 1.125)
        # Fraction of RT width = em_ortho / bw; Fraction of RT height = em_ortho / bh
        em_ortho_raw = fs * (cs * 0.01) * 0.1
        em_px_by_w = (em_ortho_raw / bw) * span_u
        em_px_by_h = (em_ortho_raw / bh) * slope

        print(f"\n[{kind:<8}] box_local={bw:.2f}x{bh:.2f}  fs={fs:.0f} cs={cs:.2f}  mesh_span_u={span_u:.1f}px  strip_h(v=0..1)={slope:.1f}px")
        print(f"           aspect(mesh/box) = {(span_u/slope)/(bw/bh):.3f}   em_540(by W)={em_px_by_w:.2f}  em_540(by H)={em_px_by_h:.2f}")

        # Inspect localized settings if any
        ls = u.get("m_LocalizedSettings")
        if isinstance(ls, dict):
            arr = ls.get("m_LocaleAdjustments") or ls.get("m_LocaleSettings") or []
            for item in arr:
                loc = item.get("m_Locale")
                if loc in (12, 13, 14, "zhCN"):
                    print(f"           m_LocalizedSettings[{loc}]: {item}")
        elif ls:
            print(f"           m_LocalizedSettings: {ls}")


def audit_runtime_bounds():
    print("\n=== 2. Client Runtime Dump rendererBounds vs CardmonyOS 540x670 ===")
    dump_dir = os.path.join(ROOT, "runtime_dump", "cards")
    for folder, ctype in [
        ("双种族-元素／鱼人", "minion"),
        ("单种族-野兽", "minion"),
        ("长文本1", "minion"),
        ("长文本2", "minion"),
        ("长文本法术1", "spell"),
        ("长文本法术2", "spell"),
    ]:
        txts = sorted(glob.glob(os.path.join(dump_dir, folder, "**", "text.json"), recursive=True))
        if not txts:
            continue
        d = json.load(open(txts[0], encoding="utf-8"))
        rw = np.array(d["rootWorld"], dtype=float)
        rw_inv = np.linalg.inv(rw)
        ppu = SPECS[ctype]["transform"]["ppu"]
        ox = SPECS[ctype]["transform"]["origin_x"]
        oy = SPECS[ctype]["transform"]["origin_y"]
        print(f"\n--- {folder} ({ctype}) ---")
        for it in d.get("texts", []):
            leaf = it["path"].split("/")[-1]
            if not any(k in leaf for k in ("Cost", "Attack", "Health", "Name", "Race")):
                continue
            rb = it.get("rendererBounds")
            if not rb:
                continue
            lmin = (rw_inv @ np.array(rb["min"] + [1.0]))[:3]
            lmax = (rw_inv @ np.array(rb["max"] + [1.0]))[:3]
            x0, x1 = min(lmin[0], lmax[0]), max(lmin[0], lmax[0])
            z0, z1 = min(lmin[2], lmax[2]), max(lmin[2], lmax[2])
            px0, px1 = ox + x0 * ppu, ox + x1 * ppu
            py0, py1 = oy - z1 * ppu, oy - z0 * ppu
            lm = rw_inv @ np.array(it["world"], dtype=float)
            npx, npy = ox + lm[0, 3] * ppu, oy - lm[2, 3] * ppu
            tm = it.get("tm", {})
            tstr = it.get("text", "")
            print(
                f"  {leaf:<20} {tstr!r:<10} "
                f"node=({npx:5.1f},{npy:5.1f}) rb_c=({(px0+px1)/2:5.1f},{(py0+py1)/2:5.1f}) "
                f"rb_sz={px1-px0:5.1f}x{py1-py0:5.1f} d=({(px0+px1)/2-npx:+4.1f},{(py0+py1)/2-npy:+4.1f}) "
                f"tm_cs={tm.get('characterSize')}"
            )


def main():
    audit_localized_and_strips()
    audit_runtime_bounds()


if __name__ == "__main__":
    main()
