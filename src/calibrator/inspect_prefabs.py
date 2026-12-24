"""Inspect all 6 Hearthstone card-type prefabs (Transform tree, UberText fields, MeshFilters)."""
import os
import warnings
import UnityPy

warnings.filterwarnings("ignore")
UnityPy.config.FALLBACK_UNITY_VERSION = "6000.3.11f1"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WIN_DIR = os.path.join(ROOT, "hs-client", "Data", "Win")

TARGETS = [
    ("minion",   "essential_base_global-prefab-0.unity3d", "Card_Hand_Ally"),
    ("spell",    "essential_base_global-prefab-0.unity3d", "Card_Hand_Ability"),
    ("weapon",   "essential_base_global-prefab-0.unity3d", "Card_Hand_Weapon"),
    ("location", "initial_base_global-2ebe64b8-prefab-0.unity3d", "Card_Hand_Location"),
    ("hero",     "initial_base_global-2ebe64b8-prefab-0.unity3d", "Card_Hand_Hero"),
    ("power",    "essential_base_global-prefab-0.unity3d", "Card_Play_HeroPower"),
    ("power_h",  "essential_base_global-prefab-0.unity3d", "History_HeroPower"),
]

CACHE = {}


def load_bundle(bn):
    if bn in CACHE:
        return CACHE[bn]
    env = UnityPy.load(os.path.join(WIN_DIR, bn))
    go, tr, tr_of_go, kids, uber, mf, meshes = {}, {}, {}, {}, {}, {}, {}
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
                mptr = d.m_Mesh
                mf[gid] = (getattr(mptr, "m_FileID", 0), getattr(mptr, "m_PathID", 0))
            except Exception:
                pass
        elif t == "Mesh":
            try:
                d = o.read()
                meshes[o.path_id] = getattr(d, "m_Name", "?")
            except Exception:
                pass
    exts = []
    for sf in env.files.values():
        if hasattr(sf, "externals"):
            exts = [e.path for e in sf.externals]
            break
    CACHE[bn] = (go, tr, tr_of_go, kids, uber, mf, meshes, exts)
    return CACHE[bn]


def main():
    for kind, bn, root_name in TARGETS:
        go, tr, tr_of_go, kids, uber, mf, meshes, exts = load_bundle(bn)
        root_tid = None
        for gid, nm in go.items():
            if nm == root_name and gid in tr_of_go:
                tid = tr_of_go[gid]
                if getattr(tr[tid].m_Father, "m_PathID", 0) == 0:
                    root_tid = tid
                    break
        print(f"\n================ {kind}: {root_name} (bundle={bn}) ================")
        if root_tid is None:
            print("  NOT FOUND")
            continue
        stack = [(root_tid, "")]
        while stack:
            tid, pre = stack.pop()
            d = tr[tid]
            gid = getattr(d.m_GameObject, "m_PathID", 0)
            nm = go.get(gid, "?")
            path = f"{pre}/{nm}" if pre else nm
            if gid in uber:
                u = uber[gid]
                p = d.m_LocalPosition
                s = d.m_LocalScale
                print(f"  [UBER] {path}")
                print(
                    f"         pos=({p.x:.4f},{p.y:.4f},{p.z:.4f}) scale=({s.x:.4f},{s.y:.4f},{s.z:.4f}) "
                    f"box={u.get('m_Width'):.3f}x{u.get('m_Height'):.3f} fs={u.get('m_FontSize')} "
                    f"cs={u.get('m_CharacterSize'):.5f} ls={u.get('m_LineSpacing'):.3f}"
                )
                print(
                    f"         align={u.get('m_Alignment')} anchor={u.get('m_Anchor')} "
                    f"rtf={u.get('m_ResizeToFit')}/{u.get('m_ResizeToFitAndGrow')} "
                    f"uw={u.get('m_Underwear')}:{u.get('m_UnderwearWidth'):.3f}x{u.get('m_UnderwearHeight'):.3f}(flip={u.get('m_UnderwearFlip')}) "
                    f"out={u.get('m_Outline')}:{u.get('m_OutlineSize'):.2f} rtt={u.get('m_RenderToTexture')}"
                )
                # Print RenderOnObject or Mesh references if present
                for k in ("m_RenderOnObject", "m_TextColor", "m_OutlineColor"):
                    if k in u:
                        print(f"         {k}={u[k]}")
            if gid in mf:
                fid, mpid = mf[gid]
                if fid == 0:
                    mname = meshes.get(mpid, f"local:{mpid}")
                else:
                    ext_cab = exts[fid - 1] if 0 < fid <= len(exts) else f"ext[{fid}]"
                    mname = f"{ext_cab}:{mpid}"
                low = path.lower()
                if any(
                    k in low
                    for k in (
                        "mesh", "name", "desc", "race", "gem", "banner",
                        "portrait", "curved", "cost", "atk", "attack",
                        "health", "armor", "durability", "plate", "power",
                        "text", "hero", "location", "weapon",
                    )
                ):
                    print(f"  [MESH] {path:<58} -> {mname}")
            for c in reversed(kids.get(tid, [])):
                stack.append((c, path))


if __name__ == "__main__":
    main()
