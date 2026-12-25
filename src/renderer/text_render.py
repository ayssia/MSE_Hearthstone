"""Client-accurate Hearthstone text rasterizer for CardmonyOS 540x670 canvas.

All geometry, curved meshes, font scales, colors, and underwear blockers are read
exclusively from truth/specs/card_specs.json and truth/specs/curved_meshes/*.npz.
"""
import json
import math
import os
import re
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from uber_layout import PITCH_RATIO, TAG_RE, layout_description, strip_tags

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FONT_DIR = os.path.join(ROOT, "truth", "fonts")
SPEC_DIR = os.path.join(ROOT, "truth", "specs")

FONT_NAME_PATH = os.path.join(FONT_DIR, "GLEI00M_t_Outline__809c686a.ttf")
FONT_DESC_PATH = os.path.join(FONT_DIR, "BlizzardGlobal__064a3175.ttf")
FONT_NUM_PATH = os.path.join(FONT_DIR, "BelweNumbers__d8e73c8f.ttf")

# Reference PPU from v1 native 1:1 client measurements (Card_Hand_Ally)
REF_PPU = 339.15

# Name RT calibration (verified against live client 300x47 / 300x44 RenderTexture & text.json):
# In UberTextRenderToTexture.SetupMatrices, Ortho viewport covers (bw, bh) in local units.
# zhCN Belwe_Outline FontDef scales fontSize 40 -> 45 (x1.125) and characterSize x0.95
# (confirmed to 10 digits on live client tm.characterSize = 0.0474999957 = 5f * 0.01f * 0.95f
# even on empty h=0.48 NameUberText).
# At minion (bw=1.90, bh=0.30, tm_cs=0.0475): em_ortho = 45 * 0.0475 * 0.1 = 0.21375 -> 33.75 RT px.
# Measured PIL GLEI00M font_px matching client RT core height (23px) is 33.0 -> k_pil = 33.0 / 33.75 = 0.9778.
RT_W = 300
NAME_ZHCN_FS_SCALE = 45.0 / 40.0
NAME_ZHCN_CS_SCALE = 0.95
NAME_PIL_K = 33.0 / ((45.0 * 0.0475 * 0.1 / 1.90) * 300.0)
NAME_REF_BW = 1.90
NAME_REF_STROKE = 2.25
NAME_TRACKING_PX = 1.0

# Numbers calibration (verified via v1 339.15ppu -> v2 540x670 exact similarity map, err <= 0.25px):
#   cost:   truth_center=(108.8,129.3) vs node=(112.1,124.0) -> delta=(-3.33, +5.29), em ratio=1.1338
#   attack: truth_center=(116.8,602.9) vs node=(118.6,592.3) -> delta=(-1.81, +10.59), em ratio=1.1107
#   health: truth_center=(430.8,604.0) vs node=(429.7,594.5) -> delta=(+1.08, +9.57), em ratio=1.1267
# Offsets are proportional to each gem's rendered em_px relative to the minion reference em_px.
NUM_ZHCN_SCALE = 1.125
NUM_OUTLINE_RATIO = 0.044
NUM_REF_DELTAS = {
    # role -> (dx_ref, dy_ref, ref_em_540)
    "cost":   (-3.33, +5.29, 100.15),
    "attack": (-1.81, +10.59, 94.33),
    "health": (+1.08, +9.57, 91.63),
    "armor":  (+1.08, +9.57, 91.63),
}

# Race / SpellSchool ResizeToFitAndGrow vertical factor (verified on client textshot)
RACE_K = 1.00586
RACE_ZHCN_FS = 45.0

# CardmonyOS hero-text.png sits ~7.5px lower than Unity Card_Hand_Hero/Description_mesh
# and its curved top gold corners enter clear parchment at y=462..583 (mid=522.5, x=138..402).
# Keep truth/specs/card_specs.json pure Unity truth and compensate for CardmonyOS art here.
HERO_DESC_COS_DELTA = (+1.0, +9.5)       # (dx_px, dy_px) -> center=(269.56, 522.00)
HERO_DESC_COS_BOX_LOCAL = (1.64, 0.78)   # -> box_px=(253.37, 120.50), y=[461.75..582.25]


@lru_cache(maxsize=8)
def load_specs():
    return json.load(open(os.path.join(SPEC_DIR, "card_specs.json"), encoding="utf-8"))


@lru_cache(maxsize=16)
def load_name_mesh(card_type):
    path = os.path.join(SPEC_DIR, "curved_meshes", f"{card_type}.npz")
    d = np.load(path)
    return {
        "xy": d["xy_540"].astype(np.float64),
        "uv": d["uv"].astype(np.float64),
        "tris": d["tris"].astype(np.int64),
        "is_curved": bool(d["is_curved"]),
    }


@lru_cache(maxsize=128)
def _font(path, size_px):
    return ImageFont.truetype(path, max(6, int(round(size_px))))


def _dilate_alpha(alpha_u8, radius_px):
    """Exact Euclidean disk morphological dilation of a uint8 alpha mask."""
    r = float(radius_px)
    if r <= 0.05:
        return alpha_u8.copy()
    ir = int(math.ceil(r))
    h, w = alpha_u8.shape
    pad = np.pad(alpha_u8, ((ir, ir), (ir, ir)), mode="constant", constant_values=0)
    out = np.zeros_like(alpha_u8)
    r2 = r * r + 1e-6
    for dy in range(-ir, ir + 1):
        for dx in range(-ir, ir + 1):
            if dx * dx + dy * dy <= r2:
                sl = pad[ir + dy : ir + dy + h, ir + dx : ir + dx + w]
                np.maximum(out, sl, out=out)
    return out


def _compose_stroked_rgba(glyph_alpha_u8, fill_rgb, outline_rgb, stroke_radius_px):
    """Composite crisp stroked RGBA bitmap from supersampled glyph alpha."""
    dil = _dilate_alpha(glyph_alpha_u8, stroke_radius_px) if stroke_radius_px > 0.05 else glyph_alpha_u8
    fg = glyph_alpha_u8.astype(np.float32) / 255.0
    bg = dil.astype(np.float32) / 255.0
    out_a = np.clip(fg + bg * (1.0 - fg), 0.0, 1.0)
    denom = np.maximum(out_a, 1e-6)
    res = np.zeros((glyph_alpha_u8.shape[0], glyph_alpha_u8.shape[1], 4), dtype=np.uint8)
    for c in range(3):
        val = (fill_rgb[c] * fg + outline_rgb[c] * bg * (1.0 - fg)) / denom
        res[:, :, c] = np.clip(np.round(val), 0, 255).astype(np.uint8)
    res[:, :, 3] = np.clip(np.round(out_a * 255.0), 0, 255).astype(np.uint8)
    return res


def _render_name_rt(name, name_spec, rt_scale=3, ss=2):
    """Render card name into supersampled RenderTexture space matching client UberText RT.

    Uses UberTextRenderToTexture.SetupMatrices ortho viewport (bw x bh) + zhCN m_LocalizedSettings
    (e.g. Location font_size_modifier=0.85, outline_modifier=0.80, resize_to_fit_width_modifier=0.78).
    """
    bw, bh = name_spec["box_local"]
    rt_w = RT_W
    rt_h = max(24, int(round(RT_W * bh / bw)))

    loc = name_spec.get("zhcn_override") or {}
    fs_mod = float(loc.get("font_size_modifier") or 1.0)
    out_mod = float(loc.get("outline_modifier") or 1.0)
    w_mod = float(loc.get("resize_to_fit_width_modifier") or 1.0)
    if w_mod <= 0:
        w_mod = 1.0

    fs_eff = name_spec["font_size"] * NAME_ZHCN_FS_SCALE * fs_mod
    cs_prefab = name_spec["char_size_prefab"] * 0.01  # e.g. 5.0 -> 0.05
    cs_init = cs_prefab * NAME_ZHCN_CS_SCALE          # zhCN Belwe_Outline m_CharacterSizeModifier = 0.95

    # Client ResizeToFit: shrink cs by 0.95 steps until text fits within RT width & height.
    # Single-line GLEI00M glyph height is ~0.74 * em_ortho (from TTF glyf bbox 0.71..0.74),
    # which fits inside all 6 card prefabs' bh without spurious vertical shrinking.
    fit_w_limit = rt_w * 0.92 * w_mod

    cs = cs_init
    base_stroke = NAME_REF_STROKE * (name_spec["outline_size"] / 3.0) * out_mod * (NAME_REF_BW / bw)
    # Cap outline thickness on flat HeroPower (outline_size=4.5) so white core remains clean
    base_stroke = min(base_stroke, 2.75)

    for _ in range(30):
        em_ortho = fs_eff * cs * 0.1
        fpx = (em_ortho / bw) * rt_w * NAME_PIL_K
        trk = NAME_TRACKING_PX * (cs / cs_prefab) * fs_mod
        stroke_cur = base_stroke * (cs / cs_prefab)
        f_meas = _font(FONT_NAME_PATH, fpx * 4)
        total_w = sum(f_meas.getlength(ch) / 4.0 for ch in name) + trk * max(0, len(name) - 1)
        fits_w = (total_w + 2.0 * stroke_cur) <= fit_w_limit
        fits_h = (em_ortho * 0.74) <= bh
        if fits_w and fits_h:
            break
        cs *= 0.95

    em_ortho = fs_eff * cs * 0.1
    fpx = (em_ortho / bw) * rt_w * NAME_PIL_K
    trk = NAME_TRACKING_PX * (cs / cs_prefab) * fs_mod
    stroke = base_stroke * (cs / cs_prefab)

    # Draw at K = rt_scale * ss for subpixel precision
    K = rt_scale * ss
    KW, KH = int(round(rt_w * K)), int(round(rt_h * K))
    font = _font(FONT_NAME_PATH, fpx * K)
    advs = [font.getlength(ch) for ch in name]
    trk_k = trk * K
    total_w_k = sum(advs) + trk_k * max(0, len(name) - 1)

    mask = Image.new("L", (KW, KH), 0)
    draw = ImageDraw.Draw(mask)
    x = (KW - total_w_k) * 0.5
    # Measure exact glyph ink vertical center so text is optically centered in RT
    bb_y0, bb_y1 = KH, 0
    xs = []
    for ch, adv in zip(name, advs):
        xs.append(x)
        b = draw.textbbox((x, KH * 0.5), ch, font=font, anchor="lm")
        if b[3] > b[1]:
            bb_y0 = min(bb_y0, b[1])
            bb_y1 = max(bb_y1, b[3])
        x += adv + trk_k

    y_mid = KH * 0.5
    if bb_y1 > bb_y0:
        y_mid += (KH * 0.5) - (bb_y0 + bb_y1) * 0.5

    for ch, cx in zip(name, xs):
        draw.text((cx, y_mid), ch, font=font, fill=255, anchor="lm")

    fill_rgb = tuple((name_spec.get("text_color") or [255, 255, 255, 255])[:3])
    out_rgb = tuple((name_spec.get("outline_color") or [10, 8, 5, 255])[:3])
    rgba_hi = _compose_stroked_rgba(np.array(mask), fill_rgb, out_rgb, stroke * K)

    # Downsample from K to rt_scale using bicubic (premultiplied alpha to avoid dark halos)
    tw, th = int(round(rt_w * rt_scale)), int(round(rt_h * rt_scale))
    return _resize_premult(rgba_hi, (tw, th))


def _resize_premult(rgba_u8, target_wh):
    """Resize RGBA uint8 array using premultiplied alpha + bicubic."""
    a = rgba_u8[:, :, 3:4].astype(np.float32) / 255.0
    pm = np.empty_like(rgba_u8, dtype=np.float32)
    pm[:, :, :3] = rgba_u8[:, :, :3].astype(np.float32) * a
    pm[:, :, 3:4] = rgba_u8[:, :, 3:4].astype(np.float32)
    out = np.zeros((target_wh[1], target_wh[0], 4), dtype=np.float32)
    for c in range(4):
        ch = Image.fromarray(pm[:, :, c], mode="F").resize(target_wh, Image.BICUBIC)
        out[:, :, c] = np.array(ch, dtype=np.float32)
    out_a = np.clip(out[:, :, 3:4], 0.0, 255.0)
    rgb = np.where(out_a > 0.5, out[:, :, :3] * (255.0 / np.maximum(out_a, 1e-4)), 0.0)
    res = np.zeros((target_wh[1], target_wh[0], 4), dtype=np.uint8)
    res[:, :, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    res[:, :, 3:4] = np.clip(np.round(out_a), 0, 255).astype(np.uint8)
    return res


def _warp_mesh_rgba(tex_rgba, xy_pts, uv_pts, tris, out_w=540, out_h=670, ss=2):
    """Rasterize tex_rgba onto (out_w, out_h) by inverse barycentric mapping over mesh triangles."""
    W, H = out_w * ss, out_h * ss
    xy = xy_pts * ss
    th, tw = tex_rgba.shape[:2]

    # Premultiply source texture for artifact-free bilinear filtering
    src_a = tex_rgba[:, :, 3:4].astype(np.float32) / 255.0
    src_pm = np.concatenate([tex_rgba[:, :, :3].astype(np.float32) * src_a, src_a * 255.0], axis=2)

    out_pm = np.zeros((H, W, 4), dtype=np.float32)

    for i0, i1, i2 in tris:
        p0, p1, p2 = xy[i0], xy[i1], xy[i2]
        u0, u1, u2 = uv_pts[i0], uv_pts[i1], uv_pts[i2]

        xmin = max(0, int(math.floor(min(p0[0], p1[0], p2[0]))))
        xmax = min(W - 1, int(math.ceil(max(p0[0], p1[0], p2[0]))))
        ymin = max(0, int(math.floor(min(p0[1], p1[1], p2[1]))))
        ymax = min(H - 1, int(math.ceil(max(p0[1], p1[1], p2[1]))))
        if xmax < xmin or ymax < ymin:
            continue

        v0 = p1 - p0
        v1 = p2 - p0
        denom = v0[0] * v1[1] - v1[0] * v0[1]
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom

        xs = np.arange(xmin, xmax + 1, dtype=np.float64) + 0.5
        ys = np.arange(ymin, ymax + 1, dtype=np.float64) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        dx = gx - p0[0]
        dy = gy - p0[1]

        w1 = (dx * v1[1] - dy * v1[0]) * inv_d
        w2 = (v0[0] * dy - v0[1] * dx) * inv_d
        w0 = 1.0 - w1 - w2

        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not np.any(inside):
            continue

        uu = w0[inside] * u0[0] + w1[inside] * u1[0] + w2[inside] * u2[0]
        vv = w0[inside] * u0[1] + w1[inside] * u1[1] + w2[inside] * u2[1]

        # Important: UV outside [0, 1] (e.g. Hero v in [-0.192, 1.192]) must stay transparent!
        in_uv = (uu >= 0.0) & (uu <= 1.0) & (vv >= 0.0) & (vv <= 1.0)
        if not np.any(in_uv):
            continue

        ry, rx = np.where(inside)
        ry = ry[in_uv] + ymin
        rx = rx[in_uv] + xmin
        uu = uu[in_uv]
        vv = vv[in_uv]

        # Standard Unity UV: u left->right, v bottom->top -> PIL y = (1 - v) * (th - 1)
        fx = uu * (tw - 1)
        fy = (1.0 - vv) * (th - 1)
        x0 = np.floor(fx).astype(np.int32)
        y0 = np.floor(fy).astype(np.int32)
        x1 = np.minimum(x0 + 1, tw - 1)
        y1 = np.minimum(y0 + 1, th - 1)
        tx = (fx - x0).astype(np.float32)[:, None]
        ty = (fy - y0).astype(np.float32)[:, None]

        c00 = src_pm[y0, x0]
        c10 = src_pm[y0, x1]
        c01 = src_pm[y1, x0]
        c11 = src_pm[y1, x1]
        samp = (c00 * (1 - tx) + c10 * tx) * (1 - ty) + (c01 * (1 - tx) + c11 * tx) * ty
        out_pm[ry, rx] = samp

    # Unpremultiply & downsample from ss to 1x
    a = np.clip(out_pm[:, :, 3:4], 0.0, 255.0)
    rgb = np.where(a > 0.5, out_pm[:, :, :3] * (255.0 / np.maximum(a, 1e-4)), 0.0)
    hi = np.zeros((H, W, 4), dtype=np.uint8)
    hi[:, :, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    hi[:, :, 3:4] = np.clip(np.round(a), 0, 255).astype(np.uint8)
    return _resize_premult(hi, (out_w, out_h)) if ss > 1 else hi


def render_name(card_type, name, specs=None):
    """Render card name (curved or flat per client prefab) onto a 540x670 RGBA Image."""
    if not name:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    specs = specs or load_specs()
    cspec = specs[card_type]
    name_spec = cspec["uber_texts"]["name"]
    mesh = load_name_mesh(card_type)
    rt_rgba = _render_name_rt(name, name_spec, rt_scale=3, ss=2)
    warped = _warp_mesh_rgba(rt_rgba, mesh["xy"], mesh["uv"], mesh["tris"], 540, 670, ss=2)
    return Image.fromarray(warped, mode="RGBA")


def _parse_styled_runs(line_raw):
    """Parse a single line with <b>/<i> tags into [(text, bold, italic), ...]."""
    runs = []
    bold = False
    italic = False
    for part in TAG_RE.split(line_raw):
        if not part:
            continue
        low = part.lower()
        if low == "<b>":
            bold = True
        elif low == "</b>":
            bold = False
        elif low == "<i>":
            italic = True
        elif low == "</i>":
            italic = False
        else:
            runs.append((part, bold, italic))
    return runs


def render_description(card_type, text, specs=None, color_override=None):
    """Render card description text with exact client UberTextLineWrapper onto a 540x670 RGBA Image."""
    if not text or not strip_tags(text).strip():
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    specs = specs or load_specs()
    cspec = specs[card_type]
    dspec = cspec["uber_texts"]["desc"]
    ppu = cspec["transform"]["ppu"]
    node_scale = dspec["world_scale"][0]

    loc = dspec.get("zhcn_override") or {}
    cs_mod = float(loc.get("unbound_char_size_modifier") or 1.0)
    box_local = HERO_DESC_COS_BOX_LOCAL if card_type == "hero" else dspec["box_local"]
    lay = layout_description(
        text,
        box_local,
        font_size=dspec["font_size"],
        char_size_init=dspec["char_size_prefab"] * 0.01 * cs_mod,
        node_scale=node_scale,
        use_underwear=dspec["underwear"],
        underwear_w=dspec["underwear_width"],
        underwear_h=dspec["underwear_height"],
        underwear_flip=dspec["underwear_flip"],
    )

    em_px = lay["em_local"] * node_scale * ppu
    pitch_px = em_px * PITCH_RATIO
    cx, cy = dspec["center_px"]
    if card_type == "hero":
        cx += HERO_DESC_COS_DELTA[0]
        cy += HERO_DESC_COS_DELTA[1]
    color = tuple(color_override[:3]) if color_override else tuple((dspec["text_color"] or [30, 23, 16, 255])[:3])

    ss = 4
    W, H = 540 * ss, 670 * ss
    font_ss = _font(FONT_DESC_PATH, em_px * ss)
    asc, desc_m = font_ss.getmetrics()
    # Client bold expansion = 1.00 px at 339.15 ppu -> scaled proportionally to canvas ppu
    bold_r_ss = 1.00 * (ppu / REF_PPU) * ss

    reg_mask = np.zeros((H, W), dtype=np.uint8)
    bold_mask = np.zeros((H, W), dtype=np.uint8)
    reg_im = Image.fromarray(reg_mask, mode="L")
    bold_im = Image.fromarray(bold_mask, mode="L")
    d_reg = ImageDraw.Draw(reg_im)
    d_bold = ImageDraw.Draw(bold_im)

    n_lines = len(lay["lines"])
    # Vertical centering: line centers symmetrically placed around cy
    top_center_y = cy - (n_lines - 1) * pitch_px * 0.5

    for idx, raw_line in enumerate(lay["lines"]):
        runs = _parse_styled_runs(raw_line)
        plain = strip_tags(raw_line)
        line_w_ss = font_ss.getlength(plain)
        x = cx * ss - line_w_ss * 0.5
        y_center_ss = (top_center_y + idx * pitch_px) * ss

        for seg, is_bold, is_italic in runs:
            seg_w = font_ss.getlength(seg)
            if not is_italic:
                target = d_bold if is_bold else d_reg
                target.text((x, y_center_ss), seg, font=font_ss, fill=255, anchor="lm")
            else:
                # Render slanted italic segment on small local patch
                pw = int(math.ceil(seg_w + em_px * ss * 0.6))
                ph = int(math.ceil(em_px * ss * 1.8))
                patch = Image.new("L", (pw, ph), 0)
                pd = ImageDraw.Draw(patch)
                ox_p = em_px * ss * 0.25
                pd.text((ox_p, ph * 0.5), seg, font=font_ss, fill=255, anchor="lm")
                # Shear x' = x - shear * (y - ph/2)
                shear = 0.20
                patch = patch.transform(
                    (pw, ph),
                    Image.AFFINE,
                    (1.0, shear, -shear * ph * 0.5, 0.0, 1.0, 0.0),
                    resample=Image.BICUBIC,
                )
                dst_im = bold_im if is_bold else reg_im
                px0 = int(round(x - ox_p))
                py0 = int(round(y_center_ss - ph * 0.5))
                dst_im.paste(patch, (px0, py0), patch)
            x += seg_w

    reg_arr = np.array(reg_im, dtype=np.uint8)
    bold_arr = np.array(bold_im, dtype=np.uint8)
    if bold_arr.any():
        bold_arr = _dilate_alpha(bold_arr, bold_r_ss)
    comb_a = np.maximum(reg_arr, bold_arr)

    hi = np.zeros((H, W, 4), dtype=np.uint8)
    hi[:, :, 0] = color[0]
    hi[:, :, 1] = color[1]
    hi[:, :, 2] = color[2]
    hi[:, :, 3] = comb_a
    lo = _resize_premult(hi, (540, 670))
    return Image.fromarray(lo, mode="RGBA")


def render_number(card_type, role, value, specs=None):
    """Render gem number (cost / attack / health / armor) with BelweNumbers & client outline color."""
    text = str(value).strip()
    if not text:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    specs = specs or load_specs()
    cspec = specs[card_type]
    if role not in cspec["uber_texts"]:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    nspec = cspec["uber_texts"][role]

    raw_em = nspec["em_px_540"]
    em_px = raw_em * NUM_ZHCN_SCALE
    cx, cy = nspec["center_px"]
    # Apply client TextMesh line-box -> ink-center offset calibrated from minion ground truth
    if card_type == "power" and role == "cost":
        # History_HeroPower CostUberText uses 0.45x0.35 box (same as attack/health), centered horizontally
        cy += 9.57 * (raw_em / 91.63)
    elif role in NUM_REF_DELTAS:
        dx_r, dy_r, em_r = NUM_REF_DELTAS[role]
        sc_d = raw_em / em_r
        cx += dx_r * sc_d
        cy += dy_r * sc_d
    fill_rgb = tuple((nspec.get("text_color") or [255, 255, 255, 255])[:3])
    out_rgb = tuple((nspec.get("outline_color") or [10, 10, 10, 255])[:3])

    ss = 4
    font_ss = _font(FONT_NUM_PATH, em_px * ss)
    # Render on tight local patch centered optically on (cx, cy)
    pad = int(math.ceil(em_px * ss * 0.5))
    tmp = Image.new("L", (16, 16), 0)
    td = ImageDraw.Draw(tmp)
    bb = td.textbbox((0, 0), text, font=font_ss)
    gw = max(1, bb[2] - bb[0])
    gh = max(1, bb[3] - bb[1])

    pw = gw + pad * 2
    ph = gh + pad * 2
    mask = Image.new("L", (pw, ph), 0)
    md = ImageDraw.Draw(mask)
    md.text((pad - bb[0], pad - bb[1]), text, font=font_ss, fill=255)

    # Stroke radius calibrated to client (~5% of ink height)
    stroke_r_ss = max(2.0, gh * NUM_OUTLINE_RATIO)
    rgba_hi = _compose_stroked_rgba(np.array(mask), fill_rgb, out_rgb, stroke_r_ss)
    # Downsample patch to 1x
    tw = max(1, int(round(pw / ss)))
    th = max(1, int(round(ph / ss)))
    patch_lo = _resize_premult(rgba_hi, (tw, th))

    # Measure exact alpha center of downsampled glyph to place precisely on (cx, cy)
    ys, xs = np.where(patch_lo[:, :, 3] >= 64)
    if len(xs) == 0:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    pcx = (xs.min() + xs.max()) * 0.5
    pcy = (ys.min() + ys.max()) * 0.5

    canvas = Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    px0 = int(round(cx - pcx))
    py0 = int(round(cy - pcy))
    canvas.paste(Image.fromarray(patch_lo, mode="RGBA"), (px0, py0))
    return canvas


def render_race(card_type, race_text, specs=None):
    """Render single or dual race / spell-school plate text with client ResizeToFitAndGrow."""
    if not race_text or not str(race_text).strip():
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    specs = specs or load_specs()
    cspec = specs[card_type]
    ppu = cspec["transform"]["ppu"]

    # Normalize "/" or "\n" into lines
    raw = str(race_text).strip().replace("/", "\n")
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    if not lines:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))

    is_dual = len(lines) >= 2 and "multi_race" in cspec["uber_texts"]
    role = "multi_race" if is_dual else "race"
    if role not in cspec["uber_texts"]:
        return Image.new("RGBA", (540, 670), (0, 0, 0, 0))
    rspec = cspec["uber_texts"][role]
    if is_dual:
        lines = lines[:2]
    else:
        lines = [" ".join(lines)]

    bw, bh = rspec["box_local"]
    node_scale = rspec["world_scale"][0]
    ls = rspec["line_spacing"]
    cx, cy = rspec["center_px"]
    # CardmonyOS minion-second-race.png sits +2.8px lower and +1.4px right than client mesh
    if card_type == "minion" and is_dual:
        cx += 1.4
        cy += 2.5
    elif card_type == "minion" and not is_dual:
        cy += 1.5
    n_lines = len(lines)

    # Exact client ResizeToFitAndGrow closed-form height fit
    cs_h = bh / (RACE_K * (1.0 + (n_lines - 1) * ls) * RACE_ZHCN_FS * 0.1)
    em_px = RACE_ZHCN_FS * cs_h * 0.1 * node_scale * ppu

    # Width fit: shrink proportionally if widest line exceeds box width
    max_w_px = bw * node_scale * ppu * 0.96
    f_meas = _font(FONT_NAME_PATH, em_px * 4)
    widest = max(f_meas.getlength(ln) / 4.0 for ln in lines)
    if widest > max_w_px and widest > 0:
        em_px *= max_w_px / widest

    fill_rgb = tuple((rspec.get("text_color") or [255, 255, 255, 255])[:3])
    out_rgb = tuple((rspec.get("outline_color") or [20, 16, 11, 255])[:3])

    ss = 4
    W, H = 540 * ss, 670 * ss
    font_ss = _font(FONT_NAME_PATH, em_px * ss)
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)

    pitch_px = em_px * (ls if n_lines > 1 else 1.0)
    top_cy = cy - (n_lines - 1) * pitch_px * 0.5
    for idx, ln in enumerate(lines):
        md.text((cx * ss, (top_cy + idx * pitch_px) * ss), ln, font=font_ss, fill=255, anchor="mm")

    # Client outline = 3 texels at fontSize 45 -> ~0.068 * em
    stroke_r_ss = max(1.5, em_px * 0.068 * ss)
    rgba_hi = _compose_stroked_rgba(np.array(mask), fill_rgb, out_rgb, stroke_r_ss)
    lo = _resize_premult(rgba_hi, (540, 670))
    return Image.fromarray(lo, mode="RGBA")
