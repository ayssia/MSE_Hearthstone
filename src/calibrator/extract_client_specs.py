"""Extract exact 3D prefab geometry, CurvedText meshes, and UberText specs for all 6 Hearthstone
card types, and calibrate them onto CardmonyOS's 540x670 canvas.

Outputs:
    truth/specs/card_specs.json
    truth/specs/curved_meshes/<card_type>.npz
    out/m1_calibration_overlay.png

Usage:
    python src/calibrator/extract_client_specs.py
"""
import glob
import json
import os
import re
import sys
import time
import warnings

import numpy as np
from PIL import Image, ImageDraw
import UnityPy

warnings.filterwarnings("ignore")
UnityPy.config.FALLBACK_UNITY_VERSION = "6000.3.11f1"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "truth"))
import mesh6  # noqa: E402

WIN_DIR = os.path.join(ROOT, "hs-client", "Data", "Win")
COS_IMG_DIR = os.path.join(ROOT, "vendor", "CardmonyOS", "src", "assets", "img")
OUT_DIR = os.path.join(ROOT, "out")
SPEC_DIR = os.path.join(ROOT, "truth", "specs")
MESH_OUT_DIR = os.path.join(SPEC_DIR, "curved_meshes")
CAB_MAP_PATH = os.path.join(OUT_DIR, "cab_map.json")

# 6 canonical card types: (prefab bundle, root GameObject name, CardmonyOS preview layers, anchor mapping)
# anchor mapping: list of (client_node_subpath_list, cos_png_name, weight)
CARD_DEFS = {
    "minion": {
        "bundle": "essential_base_global-prefab-0.unity3d",
        "root": "Card_Hand_Ally",
        "cos_preview": [
            "minion-warlock.png", "minion-text.png", "minion-name.png",
            "minion-race.png", "cost.png", "minion-atk.png", "minion-hp.png",
        ],
        "anchors": [
            (["RootObject/Mesh", "RootObject/Mesh/PortraitFrame_mesh"], "minion-warlock.png", 2.0),
            (["RootObject/Mesh/NameBanner_mesh"], "minion-name.png", 1.5),
            (["RootObject/Mesh/Description_mesh"], "minion-text.png", 1.5),
            (["RootObject/CostObject/Gem_Mana"], "cost.png", 1.0),
            (["RootObject/AttackObject/Gem_Attack"], "minion-atk.png", 1.0),
            (["RootObject/HealthObject/Gem_Health"], "minion-hp.png", 1.0),
            (["RootObject/RacePlate_mesh"], "minion-race.png", 0.0),
            (["RootObject/Multi_RacePlate_mesh"], "minion-second-race.png", 0.0),
        ],
        "uber_nodes": {
            "name": "RootObject/Mesh/NameBanner_mesh/NameUberText",
            "desc": "RootObject/Mesh/Description_mesh/PowersUberText",
            "cost": "RootObject/CostObject/CostUberText",
            "attack": "RootObject/AttackObject/AttackUberText",
            "health": "RootObject/HealthObject/HealthUberText",
            "race": "RootObject/RacePlate_mesh/RaceUberText",
            "multi_race": "RootObject/Multi_RacePlate_mesh/Multi_RaceUberText",
        },
        "curved_mesh_node": "RootObject/Mesh/NameBanner_mesh/Card_InHand_Ally_CurvedText",
    },
    "spell": {
        "bundle": "essential_base_global-prefab-0.unity3d",
        "root": "Card_Hand_Ability",
        "cos_preview": [
            "spell-mage.png", "spell-text.png", "spell-name.png",
            "spell-race.png", "cost.png",
        ],
        "anchors": [
            (["RootObject/NonQuestObjects/Mesh", "RootObject/NonQuestObjects/Mesh/PortraitFrame_mesh"], "spell-mage.png", 2.0),
            (["RootObject/NonQuestObjects/Mesh/NameBanner_mesh"], "spell-name.png", 1.5),
            (["RootObject/NonQuestObjects/Mesh/Description_mesh"], "spell-text.png", 1.5),
            (["RootObject/NonQuestObjects/CostObject/Gem_Mana"], "cost.png", 1.0),
        ],
        "uber_nodes": {
            "name": "RootObject/NonQuestObjects/Mesh/NameBanner_mesh/NameUberText",
            "desc": "RootObject/NonQuestObjects/Mesh/Description_mesh/PowersUberText",
            "cost": "RootObject/NonQuestObjects/CostObject/CostUberText",
            "race": "RootObject/NonQuestObjects/Mesh/Description_mesh/RaceUberText",
        },
        "curved_mesh_node": "RootObject/NonQuestObjects/Mesh/NameBanner_mesh/Card_InHand_Ally_CurvedText",
    },
    "weapon": {
        "bundle": "essential_base_global-prefab-0.unity3d",
        "root": "Card_Hand_Weapon",
        "cos_preview": [
            "weapon-warrior.png", "weapon-text.png", "weapon-name.png",
            "cost.png", "weapon-atk.png", "weapon-hp.png",
        ],
        "anchors": [
            (["RootObject/Mesh", "RootObject/Mesh/PortraitFrame_mesh"], "weapon-warrior.png", 2.0),
            (["RootObject/Mesh/NameBanner_mesh"], "weapon-name.png", 1.5),
            (["RootObject/Mesh/Description_mesh"], "weapon-text.png", 1.5),
            (["RootObject/CostObject/Gem_Mana"], "cost.png", 1.0),
            (["RootObject/Wep_Swords"], "weapon-atk.png", 1.0),
            (["RootObject/Wep_SheildBroken"], "weapon-hp.png", 1.0),
        ],
        "uber_nodes": {
            "name": "RootObject/Mesh/NameBanner_mesh/NameUberText",
            "desc": "RootObject/Mesh/Description_mesh/PowersUberText",
            "cost": "RootObject/CostObject/CostUberText",
            "attack": "RootObject/Wep_Swords/AttackUberText",
            "health": "RootObject/Wep_SheildBroken/HealthUberText",
        },
        "curved_mesh_node": None,
    },
    "location": {
        "bundle": "initial_base_global-2ebe64b8-prefab-0.unity3d",
        "root": "Card_Hand_Location",
        "cos_preview": [
            ("location-mage.png", 0, 0), ("location-border.png", 0, 0),
            ("location-text.png", 0, 0), ("location-name.png", 0, 0),
            ("cost.png", 0, 8), ("weapon-hp.png", 0, 0),
        ],
        "anchors": [
            (["RootObject/Mesh", "RootObject/Mesh/PortraitFrame_mesh"], ["location-mage.png", "location-border.png"], 2.0, 0.0),
            (["RootObject/Mesh/NameBanner_mesh"], "location-name.png", 1.5, 0.0),
            (["RootObject/CostObject/Gem_Mana"], "cost.png", 1.5, 8.0),
            (["RootObject/Wep_SheildBroken"], "weapon-hp.png", 1.5, 0.0),
            (["RootObject/Mesh/Description_mesh"], "location-text.png", 0.0, 0.0),
        ],
        "uber_nodes": {
            "name": "RootObject/Mesh/NameBanner_mesh/NameUberText",
            "desc": "RootObject/Mesh/Description_mesh/PowersUberText",
            "cost": "RootObject/CostObject/CostUberText",
            "health": "RootObject/Wep_SheildBroken/HealthUberText",
            "race": "RootObject/RacePlate_mesh/RaceUberText",
        },
        "curved_mesh_node": "RootObject/Mesh/NameBanner_mesh/Card_InHand_Ally_CurvedText",
    },
    "hero": {
        "bundle": "initial_base_global-2ebe64b8-prefab-0.unity3d",
        "root": "Card_Hand_Hero",
        "cos_preview": [
            "hero-mage.png", "hero-text.png", "hero-name.png",
            "cost.png", "hero-hp.png",
        ],
        "anchors": [
            (["RootObject/Mesh", "RootObject/Mesh/PortraitFrame_mesh"], "hero-mage.png", 2.0),
            (["RootObject/Mesh/NameBanner_mesh"], "hero-name.png", 1.5),
            (["RootObject/Mesh/Description_mesh"], "hero-text.png", 1.5),
            (["RootObject/CostObject/Gem_Mana"], "cost.png", 1.0),
            (["RootObject/ArmorObject/Armor_whole/pasted__Armor_mesh/Armor_Whole_mesh"], "hero-hp.png", 1.0),
        ],
        "uber_nodes": {
            "name": "RootObject/Mesh/NameBanner_mesh/NameUberText",
            "desc": "RootObject/Mesh/Description_mesh/PowersUberText",
            "cost": "RootObject/CostObject/CostUberText",
            "armor": "RootObject/ArmorObject/ArmorUberText",
            "attack": "RootObject/AttackObject/AttackUberText",
        },
        "curved_mesh_node": "RootObject/Mesh/NameBanner_mesh/Card_InHand_Hero_CurvedText",
    },
    "power": {
        "bundle": "essential_base_global-prefab-0.unity3d",
        "root": "History_HeroPower",
        "cos_preview": [
            "power-base.png", "power-cost.png",
        ],
        "anchors": [
            (["RootObject/Mesh/FrameMesh", "RootObject/Mesh", "RootObject/Gem_Mana"], ["power-base.png", "power-cost.png"], 2.0),
            (["RootObject/Mesh/FrameMesh"], "power-base.png", 2.0),
            (["RootObject/Mesh", "RootObject/Gem_Mana"], "power-cost.png", 0.0),
        ],
        "uber_nodes": {
            "name": "RootObject/NameUberText",
            "desc": "RootObject/PowersUberText",
            "cost": "RootObject/CostUberText",
        },
        "curved_mesh_node": None,
    },
}


def build_or_load_cab_map():
    os.makedirs(OUT_DIR, exist_ok=True)
    if os.path.exists(CAB_MAP_PATH):
        return json.load(open(CAB_MAP_PATH, encoding="utf-8"))
    t0 = time.time()
    files = sorted(glob.glob(os.path.join(WIN_DIR, "*.unity3d")))
    cmap = {}
    for f in files:
        try:
            with open(f, "rb") as fh:
                head = fh.read(8192)
            j = head.find(b"CAB-")
            if j >= 0:
                cab = head[j:j + 36].decode("ascii", "ignore").lower()
                cmap[cab] = os.path.basename(f)
        except Exception:
            pass
    json.dump(cmap, open(CAB_MAP_PATH, "w", encoding="utf-8"))
    print(f"Built CAB map ({len(cmap)} entries) in {time.time() - t0:.2f}s")
    return cmap


def trs_matrix(pos, rot, scale):
    """Build Unity 4x4 TRS matrix (column-vector convention: M @ v)."""
    x, y, z, w = rot.x, rot.y, rot.z, rot.w
    r = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w),     2 * (x * z + y * w)],
        [2 * (x * y + z * w),     1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w),     2 * (y * z + x * w),     1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)
    s = np.diag([scale.x, scale.y, scale.z])
    m = np.eye(4, dtype=np.float64)
    m[:3, :3] = r @ s
    m[:3, 3] = [pos.x, pos.y, pos.z]
    return m


class PrefabLoader:
    def __init__(self, cab_map):
        self.cab_map = cab_map
        self.bcache = mesh6.BundleCache(WIN_DIR)
        self.bcache.cab_map = cab_map
        self._envs = {}
        self._parsed = {}
        self._mesh_cache = {}

    def get_env(self, bn):
        if bn not in self._envs:
            self._envs[bn] = UnityPy.load(os.path.join(WIN_DIR, bn))
        return self._envs[bn]

    def parse_prefab_bundle(self, bn):
        if bn in self._parsed:
            return self._parsed[bn]
        env = self.get_env(bn)
        go, tr, tr_of_go, kids, uber, mf = {}, {}, {}, {}, {}, {}
        exts = []
        for sf in env.files.values():
            if hasattr(sf, "externals"):
                exts = [e.path for e in sf.externals]
                break
        for o in env.objects:
            t = o.type.name
            if t == "GameObject":
                try:
                    go[o.path_id] = o.read().m_Name
                except Exception:
                    pass
            elif t == "Transform":
                try:
                    d = o.read()
                    tr[o.path_id] = d
                    gid = getattr(d.m_GameObject, "m_PathID", 0)
                    if gid:
                        tr_of_go[gid] = o.path_id
                    fid = getattr(d.m_Father, "m_PathID", 0)
                    if fid:
                        kids.setdefault(fid, []).append(o.path_id)
                except Exception:
                    pass
            elif t == "MonoBehaviour":
                try:
                    d = o.read()
                    gid = getattr(d.m_GameObject, "m_PathID", 0)
                    tt = o.read_typetree()
                    if "m_CharacterSize" in tt and "m_Width" in tt:
                        uber[gid] = tt
                except Exception:
                    pass
            elif t == "MeshFilter":
                try:
                    d = o.read()
                    gid = getattr(d.m_GameObject, "m_PathID", 0)
                    mp = d.m_Mesh
                    fid = getattr(mp, "m_FileID", 0)
                    mpid = getattr(mp, "m_PathID", 0)
                    ext_path = ""
                    if fid > 0:
                        af_exts = getattr(o.assets_file, "externals", None) or []
                        if fid <= len(af_exts):
                            ext_path = getattr(af_exts[fid - 1], "path", "") or ""
                    mf[gid] = (fid, mpid, ext_path)
                except Exception:
                    pass
        self._parsed[bn] = (go, tr, tr_of_go, kids, uber, mf)
        return self._parsed[bn]

    def load_mesh(self, src_bn, fid, mpid, ext_path):
        if mpid == 0:
            return None
        if fid == 0:
            target_bn = src_bn
        else:
            m = re.search(r"(CAB-[0-9a-f]{32})", ext_path or "", re.I)
            if not m:
                return None
            target_bn = self.cab_map.get(m.group(1).lower())
            if not target_bn:
                return None
        key = (target_bn, mpid)
        if key in self._mesh_cache:
            return self._mesh_cache[key]
        env = self.get_env(target_bn)
        res = None
        for o in env.objects:
            if o.path_id == mpid and o.type.name == "Mesh":
                res = mesh6.decode_mesh(o, self.bcache, os.path.join(WIN_DIR, target_bn))
                if res is not None:
                    res["name"] = getattr(o.read(), "m_Name", "?")
                break
        self._mesh_cache[key] = res
        return res

    def walk_prefab(self, bn, root_name):
        go, tr, tr_of_go, kids, uber, mf = self.parse_prefab_bundle(bn)
        root_tid = None
        for gid, nm in go.items():
            if nm == root_name and gid in tr_of_go:
                tid = tr_of_go[gid]
                if getattr(tr[tid].m_Father, "m_PathID", 0) == 0:
                    root_tid = tid
                    break
        if root_tid is None:
            raise RuntimeError(f"Prefab root not found: {root_name} in {bn}")

        nodes = {}
        # Root itself is treated as identity world origin (card-local space)
        def dfs(tid, parent_m, rel_path):
            d = tr[tid]
            gid = getattr(d.m_GameObject, "m_PathID", 0)
            nm = go.get(gid, "?")
            if rel_path is None:
                m = np.eye(4, dtype=np.float64)
                cur_path = ""
            else:
                local_m = trs_matrix(d.m_LocalPosition, d.m_LocalRotation, d.m_LocalScale)
                m = parent_m @ local_m
                cur_path = f"{rel_path}/{nm}" if rel_path else nm
            nodes[cur_path] = {
                "gid": gid,
                "world_m": m,
                "uber": uber.get(gid),
                "mf": mf.get(gid),
                "bn": bn,
            }
            for c in kids.get(tid, []):
                dfs(c, m, cur_path)

        dfs(root_tid, np.eye(4, dtype=np.float64), None)
        return nodes


def transform_pts(m, pts):
    p = np.asarray(pts, dtype=np.float64)
    hom = np.hstack([p, np.ones((len(p), 1), dtype=np.float64)])
    return (hom @ m.T)[:, :3]


def cos_bbox(png_names, thr=128):
    if isinstance(png_names, str):
        png_names = [png_names]
    xs_all, ys_all = [], []
    for png_name in png_names:
        path = os.path.join(COS_IMG_DIR, png_name)
        arr = np.array(Image.open(path).convert("RGBA"))
        ys, xs = np.where(arr[:, :, 3] >= thr)
        if len(xs) > 0:
            xs_all.append(xs)
            ys_all.append(ys)
    if not xs_all:
        return None
    xs = np.concatenate(xs_all)
    ys = np.concatenate(ys_all)
    return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())


def fit_similarity(pairs):
    """Fit px = ox + ppu * X, py = oy - ppu * Z by weighted least squares.
    pairs: list of (world_xmin, world_xmax, world_zmin, world_zmax, px0, py0, px1, py1, weight)
    where world_zmax maps to py0 (top) and world_zmin maps to py1 (bottom).
    """
    A, b, w = [], [], []
    for x0, x1, z0, z1, px0, py0, px1, py1, wt in pairs:
        if wt <= 0:
            continue
        # px0 = ox + ppu * x0
        A.append([x0, 1.0, 0.0]); b.append(px0); w.append(wt)
        A.append([x1, 1.0, 0.0]); b.append(px1); w.append(wt)
        # py0 = oy - ppu * z1  (top edge = max Z)
        A.append([-z1, 0.0, 1.0]); b.append(py0); w.append(wt)
        # py1 = oy - ppu * z0  (bottom edge = min Z)
        A.append([-z0, 0.0, 1.0]); b.append(py1); w.append(wt)
    A = np.array(A, dtype=np.float64)
    b = np.array(b, dtype=np.float64)
    sw = np.sqrt(np.array(w, dtype=np.float64))
    sol, _, _, _ = np.linalg.lstsq(A * sw[:, None], b * sw, rcond=None)
    return float(sol[0]), float(sol[1]), float(sol[2])


def world_to_px(world_xyz, ppu, ox, oy):
    pts = np.asarray(world_xyz, dtype=np.float64)
    px = ox + pts[..., 0] * ppu
    py = oy - pts[..., 2] * ppu
    return np.stack([px, py], axis=-1)


def rgba_dict(c):
    if not c:
        return None
    return [
        int(round(c.get("r", 0) * 255)),
        int(round(c.get("g", 0) * 255)),
        int(round(c.get("b", 0) * 255)),
        int(round(c.get("a", 1) * 255)),
    ]


def main():
    os.makedirs(SPEC_DIR, exist_ok=True)
    os.makedirs(MESH_OUT_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)

    cab_map = build_or_load_cab_map()
    loader = PrefabLoader(cab_map)

    all_specs = {}
    overlays = []

    for kind, cfg in CARD_DEFS.items():
        print(f"\n==================== {kind.upper()} ({cfg['root']}) ====================")
        nodes = loader.walk_prefab(cfg["bundle"], cfg["root"])

        # 1. Decode anchor meshes and measure world X-Z bboxes
        anchor_pairs = []
        anchor_info = []
        for item in cfg["anchors"]:
            if len(item) == 4:
                subpaths, cos_png, wt, cos_dy = item
            else:
                subpaths, cos_png, wt = item
                cos_dy = 0.0
            pts_list = []
            for sp in subpaths:
                nd = nodes.get(sp)
                if nd is None or nd["mf"] is None:
                    print(f"  [WARN] missing mesh node: {sp}")
                    continue
                md = loader.load_mesh(nd["bn"], nd["mf"][0], nd["mf"][1], nd["mf"][2])
                if md is None or len(md["pos"]) == 0:
                    print(f"  [WARN] empty mesh for: {sp}")
                    continue
                pts_list.append(transform_pts(nd["world_m"], md["pos"]))
            if not pts_list:
                continue
            pts = np.vstack(pts_list)
            wx0, wx1 = float(pts[:, 0].min()), float(pts[:, 0].max())
            wz0, wz1 = float(pts[:, 2].min()), float(pts[:, 2].max())
            cb = cos_bbox(cos_png, thr=128)
            if cb is None:
                continue
            cb = (cb[0], cb[1] + cos_dy, cb[2], cb[3] + cos_dy)
            cos_label = "+".join(cos_png) if isinstance(cos_png, list) else cos_png
            if cos_dy:
                cos_label += f"(dy={cos_dy:+.0f})"
            anchor_pairs.append((wx0, wx1, wz0, wz1, cb[0], cb[1], cb[2], cb[3], wt))
            anchor_info.append((cos_label, subpaths, (wx0, wx1, wz0, wz1), cb, wt))

        ppu, ox, oy = fit_similarity(anchor_pairs)
        print(f"  Fitted transform: ppu={ppu:.4f} px/unit, origin=({ox:.2f}, {oy:.2f})")

        # Print per-anchor residuals
        residuals = {}
        for cos_png, subpaths, (wx0, wx1, wz0, wz1), (cx0, cy0, cx1, cy1), wt in anchor_info:
            px0, py0 = ox + wx0 * ppu, oy - wz1 * ppu
            px1, py1 = ox + wx1 * ppu, oy - wz0 * ppu
            dx0, dy0, dx1, dy1 = px0 - cx0, py0 - cy0, px1 - cx1, py1 - cy1
            dmx = ((px0 + px1) - (cx0 + cx1)) / 2
            dmy = ((py0 + py1) - (cy0 + cy1)) / 2
            dw = (px1 - px0) - (cx1 - cx0)
            dh = (py1 - py0) - (cy1 - cy0)
            print(
                f"  anchor {cos_png:<24} (w={wt:.1f})  "
                f"dCenter=({dmx:+5.1f},{dmy:+5.1f})  dSize=({dw:+5.1f},{dh:+5.1f})  "
                f"edges=({dx0:+4.1f},{dy0:+4.1f},{dx1:+4.1f},{dy1:+4.1f})"
            )
            residuals[cos_png] = {
                "weight": wt,
                "pred_bbox": [round(px0, 2), round(py0, 2), round(px1, 2), round(py1, 2)],
                "cos_bbox": [round(cx0, 2), round(cy0, 2), round(cx1, 2), round(cy1, 2)],
                "d_center": [round(dmx, 2), round(dmy, 2)],
                "d_size": [round(dw, 2), round(dh, 2)],
            }

        # 2. Extract all UberText specs mapped into 540x670
        uber_specs = {}
        for role, sp in cfg["uber_nodes"].items():
            nd = nodes.get(sp)
            if nd is None or nd["uber"] is None:
                print(f"  [WARN] missing UberText node: {role} -> {sp}")
                continue
            u = nd["uber"]
            m = nd["world_m"]
            # Basis vectors of the UberText node in card world space:
            # In Hearthstone prefabs, UberText lies on local X-Y plane rotated +90 deg around X onto card X-Z plane,
            # OR directly in local X-Z; check the mapped local X and local Y unit vectors!
            origin_w = transform_pts(m, [[0, 0, 0]])[0]
            ux_w = transform_pts(m, [[1, 0, 0]])[0] - origin_w
            uy_w = transform_pts(m, [[0, 1, 0]])[0] - origin_w
            uz_w = transform_pts(m, [[0, 0, 1]])[0] - origin_w

            # UberText's local width is along local +X, height is along local +Y (standard Unity TextMesh / Quad)!
            sx_world = float(np.linalg.norm(ux_w))
            sy_world = float(np.linalg.norm(uy_w))
            # Check which plane UberText's local (X, Y) projects onto in card space (X, Z)
            box_w_local = float(u.get("m_Width", 0))
            box_h_local = float(u.get("m_Height", 0))
            corners_local = np.array([
                [-box_w_local / 2, +box_h_local / 2, 0.0],  # top-left
                [+box_w_local / 2, +box_h_local / 2, 0.0],  # top-right
                [+box_w_local / 2, -box_h_local / 2, 0.0],  # bottom-right
                [-box_w_local / 2, -box_h_local / 2, 0.0],  # bottom-left
            ], dtype=np.float64)
            corners_w = transform_pts(m, corners_local)
            # Detect if local Y mapped mostly to world Y (thickness) instead of world Z (up) -> check span in world Z
            z_span = float(corners_w[:, 2].max() - corners_w[:, 2].min())
            if z_span < 1e-3:
                # Local Z was used for height instead of local Y
                corners_local = np.array([
                    [-box_w_local / 2, 0.0, +box_h_local / 2],
                    [+box_w_local / 2, 0.0, +box_h_local / 2],
                    [+box_w_local / 2, 0.0, -box_h_local / 2],
                    [-box_w_local / 2, 0.0, -box_h_local / 2],
                ], dtype=np.float64)
                corners_w = transform_pts(m, corners_local)
                sy_world = float(np.linalg.norm(uz_w))

            corners_px = world_to_px(corners_w, ppu, ox, oy)
            center_px = world_to_px(origin_w, ppu, ox, oy)
            px_w = float(corners_px[:, 0].max() - corners_px[:, 0].min())
            px_h = float(corners_px[:, 1].max() - corners_px[:, 1].min())

            # Effective em in 540x670 px:
            # From UberText/TextMesh: charSize_runtime = m_CharacterSize * 0.01 (in prefab m_CharacterSize=5.0 -> 0.05)
            # em_world = m_FontSize * (m_CharacterSize * 0.01) * 0.1 * world_scale
            # Wait: let's record exact prefab values + computed em_px_540!
            fs = float(u.get("m_FontSize", 40))
            cs = float(u.get("m_CharacterSize", 5.0))
            # World scale of text glyphs is average of sx_world, sy_world (typically isotropic)
            node_scale_w = sx_world
            em_px_540 = fs * (cs * 0.01) * 0.1 * node_scale_w * ppu

            # Extract zhCN (Locale.zhCN = 9 in Blizzard.T5.Localization.Locale; 14 is jaJP)
            loc_zhcn = {}
            ls_raw = u.get("m_LocalizedSettings")
            if isinstance(ls_raw, dict):
                for item in (ls_raw.get("m_LocaleAdjustments") or ls_raw.get("m_LocaleSettings") or []):
                    if item.get("m_Locale") == 9:
                        loc_zhcn = {
                            "font_size_modifier": float(item.get("m_FontSizeModifier") or 1.0),
                            "outline_modifier": float(item.get("m_OutlineModifier") or 1.0),
                            "resize_to_fit_width_modifier": float(item.get("m_ResizeToFitWidthModifier") or 1.0),
                            "unbound_char_size_modifier": float(item.get("m_UnboundCharacterSizeModifier") or 1.0),
                        }
                        break

            spec = {
                "node": sp,
                "center_px": [round(float(center_px[0]), 2), round(float(center_px[1]), 2)],
                "box_px": [round(px_w, 2), round(px_h, 2)],
                "corners_px": [[round(float(p[0]), 2), round(float(p[1]), 2)] for p in corners_px],
                "box_local": [round(box_w_local, 4), round(box_h_local, 4)],
                "world_scale": [round(sx_world, 5), round(sy_world, 5)],
                "font_size": fs,
                "char_size_prefab": cs,
                "em_px_540": round(em_px_540, 3),
                "line_spacing": float(u.get("m_LineSpacing", 1.0)),
                "alignment": int(u.get("m_Alignment", 1)),
                "anchor": int(u.get("m_Anchor", 1)),
                "resize_to_fit": bool(u.get("m_ResizeToFit", 0)),
                "resize_to_fit_and_grow": bool(u.get("m_ResizeToFitAndGrow", 0)),
                "underwear": bool(u.get("m_Underwear", 0)),
                "underwear_width": float(u.get("m_UnderwearWidth", 0.0)),
                "underwear_height": float(u.get("m_UnderwearHeight", 0.0)),
                "underwear_flip": bool(u.get("m_UnderwearFlip", 0)),
                "outline": bool(u.get("m_Outline", 0)),
                "outline_size": float(u.get("m_OutlineSize", 0.0)),
                "render_to_texture": bool(u.get("m_RenderToTexture", 0)),
                "text_color": rgba_dict(u.get("m_TextColor")),
                "outline_color": rgba_dict(u.get("m_OutlineColor")),
                "zhcn_override": loc_zhcn,
            }
            uber_specs[role] = spec
            print(
                f"  [UBER {role:<10}] center=({spec['center_px'][0]:5.1f},{spec['center_px'][1]:5.1f}) "
                f"box={spec['box_px'][0]:5.1f}x{spec['box_px'][1]:5.1f}  "
                f"scale=({sx_world:.3f},{sy_world:.3f}) em540={em_px_540:.2f}  "
                f"uw={int(spec['underwear'])}({spec['underwear_width']:.2f}x{spec['underwear_height']:.2f},flip={int(spec['underwear_flip'])})"
            )

        # 3. Extract CurvedText mesh (or flat quad for weapon / power)
        cm_node_path = cfg["curved_mesh_node"]
        if cm_node_path is not None:
            nd = nodes[cm_node_path]
            md = loader.load_mesh(nd["bn"], nd["mf"][0], nd["mf"][1], nd["mf"][2])
            pos_w = transform_pts(nd["world_m"], md["pos"])
            xy_540 = world_to_px(pos_w, ppu, ox, oy)
            tris = np.vstack([s.reshape(-1, 3) for s in md["subs"]])
            uv = md["uv"].astype(np.float64)
            is_curved = True
            mesh_name = md.get("name", "?")
        else:
            # Flat plane directly from NameUberText box corners
            ns = uber_specs["name"]
            c = np.array(ns["corners_px"], dtype=np.float64)  # TL, TR, BR, BL
            xy_540 = c
            pos_w = np.zeros((4, 3), dtype=np.float64)
            uv = np.array([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]], dtype=np.float64)
            tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
            is_curved = False
            mesh_name = "flat_quad"

        npz_path = os.path.join(MESH_OUT_DIR, f"{kind}.npz")
        np.savez(
            npz_path,
            pos_world=pos_w,
            xy_540=xy_540,
            uv=uv,
            tris=tris,
            is_curved=np.array(is_curved),
        )
        print(
            f"  [NAME MESH] {mesh_name} curved={is_curved} verts={len(xy_540)} tris={len(tris)} "
            f"px_x=[{xy_540[:,0].min():.1f},{xy_540[:,0].max():.1f}] px_y=[{xy_540[:,1].min():.1f},{xy_540[:,1].max():.1f}]"
        )

        all_specs[kind] = {
            "prefab_bundle": cfg["bundle"],
            "prefab_root": cfg["root"],
            "canvas": [540, 670],
            "transform": {
                "ppu": round(ppu, 5),
                "origin_x": round(ox, 3),
                "origin_y": round(oy, 3),
            },
            "name_mesh": {
                "file": f"curved_meshes/{kind}.npz",
                "mesh_name": mesh_name,
                "is_curved": is_curved,
                "verts": int(len(xy_540)),
                "tris": int(len(tris)),
                "bbox_px": [
                    round(float(xy_540[:, 0].min()), 2),
                    round(float(xy_540[:, 1].min()), 2),
                    round(float(xy_540[:, 0].max()), 2),
                    round(float(xy_540[:, 1].max()), 2),
                ],
            },
            "uber_texts": uber_specs,
            "anchor_residuals": residuals,
        }

        # 4. Render overlay preview card (540x670)
        canvas = Image.new("RGBA", (540, 670), (24, 24, 28, 255))
        for item in cfg["cos_preview"]:
            if isinstance(item, tuple):
                png, dx_p, dy_p = item
            else:
                png, dx_p, dy_p = item, 0, 0
            p = os.path.join(COS_IMG_DIR, png)
            if os.path.exists(p):
                layer = Image.open(p).convert("RGBA")
                if dx_p or dy_p:
                    shifted = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
                    shifted.paste(layer, (dx_p, dy_p))
                    layer = shifted
                canvas = Image.alpha_composite(canvas, layer)
        draw = ImageDraw.Draw(canvas)

        # Draw curved/flat name mesh wireframe in cyan
        for a, b, c_i in tris:
            pts = [tuple(xy_540[a]), tuple(xy_540[b]), tuple(xy_540[c_i]), tuple(xy_540[a])]
            draw.line(pts, fill=(0, 235, 255, 220), width=1)

        # Draw description box in bright green + underwear corner blockers in orange
        if "desc" in uber_specs:
            ds = uber_specs["desc"]
            cx, cy = ds["center_px"]
            bw, bh = ds["box_px"]
            x0, y0, x1, y1 = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
            draw.rectangle([x0, y0, x1, y1], outline=(0, 255, 80, 255), width=2)
            if ds["underwear"]:
                uw = bw * ds["underwear_width"] * 0.5
                uh = bh * ds["underwear_height"] * 0.5
                if ds["underwear_flip"]:
                    draw.rectangle([x0, y0, x0 + uw, y0 + uh], outline=(255, 165, 0, 255), width=2)
                    draw.rectangle([x1 - uw, y0, x1, y0 + uh], outline=(255, 165, 0, 255), width=2)
                else:
                    draw.rectangle([x0, y1 - uh, x0 + uw, y1], outline=(255, 165, 0, 255), width=2)
                    draw.rectangle([x1 - uw, y1 - uh, x1, y1], outline=(255, 165, 0, 255), width=2)

        # Draw race / multi_race boxes in magenta
        for rkey in ("race", "multi_race"):
            if rkey in uber_specs:
                rs = uber_specs[rkey]
                cx, cy = rs["center_px"]
                bw, bh = rs["box_px"]
                draw.rectangle([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2],
                               outline=(255, 60, 220, 255), width=2)

        # Draw number centers in yellow crosshair
        for nkey in ("cost", "attack", "health", "armor"):
            if nkey in uber_specs:
                cx, cy = uber_specs[nkey]["center_px"]
                draw.line([(cx - 12, cy), (cx + 12, cy)], fill=(255, 240, 0, 255), width=2)
                draw.line([(cx, cy - 12), (cx, cy + 12)], fill=(255, 240, 0, 255), width=2)

        draw.text((12, 10), f"{kind.upper()}  ppu={ppu:.2f}", fill=(255, 255, 255, 255))
        overlays.append(canvas)

    spec_path = os.path.join(SPEC_DIR, "card_specs.json")
    json.dump(all_specs, open(spec_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"\nSaved specs -> {spec_path}")

    # Compose 3x2 grid overlay image
    grid = Image.new("RGBA", (540 * 3, 670 * 2), (18, 18, 22, 255))
    for i, ov in enumerate(overlays):
        grid.paste(ov, ((i % 3) * 540, (i // 3) * 670))
    ov_path = os.path.join(OUT_DIR, "m1_calibration_overlay.png")
    grid.save(ov_path)
    print(f"Saved overlay -> {ov_path}")


if __name__ == "__main__":
    main()
