"""分析 runtime_dump/render_*.json：把「真实渲染状态」按需要切出来看。

用法：
    python analyze_render.py                       # 最新一份 dump 的全局统计
    python analyze_render.py gem                   # 宝石/卡框相关材质全属性
    python analyze_render.py shaders               # 出现过的 shader 清单
    python analyze_render.py visible               # 屏幕上真正可见的 renderer
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 插件写的是 MSE_Hearthstone/runtime_dump（下划线），本脚本位于 runtime-dump（连字符）
DUMP = os.path.join(os.path.dirname(HERE), "runtime_dump")


def latest(pattern="render_*.json"):
    files = sorted(glob.glob(os.path.join(DUMP, pattern)))
    if not files:
        raise SystemExit("no dump found in " + DUMP)
    return files[-1]


def load(path=None):
    path = path or latest()
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    # v3.0 的 screenRect 忘了加引号（v3.1 已修），这里兜底把它补成字符串
    text = re.sub(r'"screenRect": (\[[^\]]*\][^,\n]*)', r'"screenRect": "\1"', text)
    data = json.loads(text)
    print("### file:", os.path.basename(path))
    print("### cardRoot:", data.get("cardRoot"), "| renderers:", len(data["renderers"]),
          "| screen:", data.get("screen"))
    return data


def kind(prop_val):
    if not isinstance(prop_val, str):
        return "num"
    if prop_val.startswith("c("):
        return "color"
    if prop_val.startswith("v("):
        return "vector"
    if "x" in prop_val and "(" in prop_val:
        return "texture"
    return "str"


def show_material(m, indent="    "):
    print(indent + "- slot %s | mat '%s'" % (m.get("slot"), m.get("name")))
    print(indent + "  shader=%s  shaderQueue=%s  materialQueue=%s  renderType=%s queueTag=%s" % (
        m.get("shader"), m.get("shaderQueue"), m.get("materialQueue"),
        m.get("renderTypeTag"), m.get("queueTag")))
    kws = m.get("keywords") or []
    print(indent + "  keywords: " + (", ".join(kws) if kws else "(none)"))
    bh = m.get("blendHints") or {}
    print(indent + "  blendHints: " + (json.dumps(bh) if bh else "(none)"))
    props = m.get("props") or {}
    # 先打非默认纹理/颜色，避免噪音
    keys = sorted(props)
    for k in keys:
        v = props[k]
        print(indent + "    %-28s %s" % (k, v))


def cmd_gem(data):
    pat = re.compile(r"Gem|Rune|Rarity|CostObject|Health|Attack|Damage", re.I)
    seen = set()
    for r in data["renderers"]:
        if not pat.search(r["path"]):
            continue
        if not pat.search(r["name"]):
            continue
        key = (r["name"], r["mesh"]["name"] if r.get("mesh") else None)
        print("\n[%s] %s" % ("VIS" if r["isVisible"] else "   ", r["path"]))
        print("   enabled=%s visible=%s active=%s sortingOrder=%s boundsC=%s size=%s" % (
            r["enabled"], r["isVisible"], r["activeInHierarchy"], r["sortingOrder"],
            r["bounds"]["c"], r["bounds"]["s"]))
        if r.get("mesh"):
            mm = r["mesh"]
            print("   mesh=%s verts=%s subMeshes=%s boundsS=%s" % (
                mm["name"], mm["verts"], mm["subMeshes"], mm["boundsS"]))
        for m in r["materials"]:
            if m.get("null"):
                print("    - null material slot", m["slot"])
                continue
            show_material(m)
        seen.add(key)


def cmd_shaders(data):
    from collections import Counter
    c = Counter()
    q = {}
    for r in data["renderers"]:
        for m in r["materials"]:
            if m.get("null"):
                continue
            name = m.get("shader")
            c[name] += 1
            q[name] = (m.get("shaderQueue"), m.get("materialQueue"))
    for name, n in c.most_common():
        print("%6d  %-46s q=%s" % (n, name, q[name]))


def cmd_visible(data):
    n = 0
    for r in data["renderers"]:
        if not r["isVisible"]:
            continue
        m0 = next((m for m in r["materials"] if not m.get("null")), None)
        print("%-70s %-40s %-8s %s" % (
            r["path"][-70:], m0.get("shader") if m0 else "-",
            m0.get("materialQueue") if m0 else "-", r["screenRect"]))
        n += 1
    print("visible count:", n)


def cmd_card(data):
    from collections import Counter
    roots = Counter()
    for r in data["renderers"]:
        root = r["path"].split("/")[0]
        roots[root] += 1
    for name, n in roots.most_common(30):
        print("%6d  %s" % (n, name))


def cmd_actor(data, prefix):
    """列出某个根节点（如 CurrentBigActor）下所有 renderer 的完整材质状态。"""
    n = 0
    for r in data["renderers"]:
        if not r["path"].startswith(prefix):
            continue
        n += 1
        print("\n[%s] %s" % ("VIS" if r["isVisible"] else "   ", r["path"]))
        print("   enabled=%s vis=%s active=%s order=%s boundsC=%s size=%s rect=%s" % (
            r["enabled"], r["isVisible"], r["activeInHierarchy"], r["sortingOrder"],
            r["bounds"]["c"], r["bounds"]["s"], r.get("screenRect")))
        if r.get("mesh"):
            print("   mesh=%s verts=%s subMeshes=%s" % (
                r["mesh"]["name"], r["mesh"]["verts"], r["mesh"]["subMeshes"]))
        for m in r["materials"]:
            if m.get("null"):
                print("    - null slot", m["slot"])
            else:
                show_material(m)
    print("\n### total under %s: %d" % (prefix, n))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "shaders"
    path = None
    for a in sys.argv[2:]:
        if a.endswith(".json"):
            path = a
    data = load(path)
    print()
    if mode == "gem":
        cmd_gem(data)
    elif mode == "shaders":
        cmd_shaders(data)
    elif mode == "visible":
        cmd_visible(data)
    elif mode == "roots":
        cmd_card(data)
    elif mode == "actor":
        cmd_actor(data, sys.argv[2])
    else:
        print("unknown mode", mode)


if __name__ == "__main__":
    main()
