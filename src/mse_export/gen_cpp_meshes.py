"""Generate mse-source/src/render/value/hs_name_meshes.hpp from truth/specs/curved_meshes/*.npz."""
import os
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MESH_DIR = os.path.join(ROOT, "truth", "specs", "curved_meshes")
OUT_PATH = os.path.join(ROOT, "mse-source", "src", "render", "value", "hs_name_meshes.hpp")
KINDS = ("minion", "spell", "weapon", "location", "hero", "power")


def main():
    lines = [
        "// Auto-generated from truth/specs/curved_meshes/*.npz by src/mse_export/gen_cpp_meshes.py",
        "#pragma once",
        "#include <util/string.hpp>",
        "",
        "struct HSNameMeshVert { double u, v, nx, ny; };",
        "struct HSNameMeshData {",
        "  const HSNameMeshVert* verts;",
        "  int vert_count;",
        "  const unsigned short (*tris)[3];",
        "  int tri_count;",
        "};",
        "",
    ]
    counts = {}
    for k in KINDS:
        d = np.load(os.path.join(MESH_DIR, f"{k}.npz"))
        xy = d["xy_540"].astype(np.float64)
        uv = d["uv"].astype(np.float64)
        tris = d["tris"].astype(np.int64)
        counts[k] = (len(xy), len(tris))
        x0, x1 = xy[:, 0].min(), xy[:, 0].max()
        y0, y1 = xy[:, 1].min(), xy[:, 1].max()
        dx = max(1e-9, x1 - x0)
        dy = max(1e-9, y1 - y0)
        nx = (xy[:, 0] - x0) / dx
        ny = (xy[:, 1] - y0) / dy
        K = k.upper()
        lines.append(f"static const HSNameMeshVert HS_MESH_{K}_VERTS[{len(xy)}] = {{")
        for i in range(0, len(xy), 3):
            chunk = ", ".join(
                f"{{{uv[j, 0]:.6f}, {uv[j, 1]:.6f}, {nx[j]:.6f}, {ny[j]:.6f}}}"
                for j in range(i, min(i + 3, len(xy)))
            )
            lines.append(f"  {chunk},")
        lines.append("};")
        lines.append(f"static const unsigned short HS_MESH_{K}_TRIS[{len(tris)}][3] = {{")
        for i in range(0, len(tris), 8):
            chunk = ", ".join(
                f"{{{tris[j, 0]},{tris[j, 1]},{tris[j, 2]}}}"
                for j in range(i, min(i + 8, len(tris)))
            )
            lines.append(f"  {chunk},")
        lines.append("};")
        lines.append("")

    lines.append("inline HSNameMeshData hs_name_get_mesh(const String& name) {")
    for k in KINDS:
        K = k.upper()
        nv, nt = counts[k]
        lines.append(f'  if (name == _("{k}")) return {{HS_MESH_{K}_VERTS, {nv}, HS_MESH_{K}_TRIS, {nt}}};')
    nv0, nt0 = counts["minion"]
    lines.append(f"  return {{HS_MESH_MINION_VERTS, {nv0}, HS_MESH_MINION_TRIS, {nt0}}};")
    lines.append("}")

    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {OUT_PATH} ({len(lines)} lines, 6 meshes)")


if __name__ == "__main__":
    main()
