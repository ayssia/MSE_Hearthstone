"""Exact Hearthstone UberText description layout engine (ported from decompiled UberTextLineWrapper.cs).

Supports:
- Rich text tags (<b>, </b>, <i>, </i>) and explicit newlines (\n)
- CJK kinsoku line-breaking (leading punctuation stays attached; ASCII words stay intact)
- Client Underwear blockers (both bottom corners flip=False and top corners flip=True for Spells)
- Discrete 0.95 character-size reduction loop (ReduceText_CharSize)

Usage:
    python src/renderer/uber_layout.py --check
"""
import os
import re
import sys
from functools import lru_cache

from PIL import ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FONT_DESC = os.path.join(ROOT, "truth", "fonts", "BlizzardGlobal__064a3175.ttf")

# Client-measured BlizzardGlobal vertical metrics relative to em:
PITCH_RATIO = 1.127      # baseline-to-baseline / em
LINE_H_RATIO = 1.2012    # single-line TextMesh bounds.size.y / em
SHRINK_FACTOR = 0.95
MAX_SHRINK_STEPS = 40

# CJK leading-forbidden punctuation (cannot start a line; glued to previous token)
NO_START = set("，。、；：？！…—·’”）】》」』％%.,;:?!)]}～~")
# CJK trailing-forbidden punctuation (cannot end a line; glued to next token)
NO_END = set("（【《「『“‘([{")

TAG_RE = re.compile(r"(</?[biBI]>)")


@lru_cache(maxsize=64)
def _load_font(size_px):
    return ImageFont.truetype(FONT_DESC, size_px)


def strip_tags(s):
    return TAG_RE.sub("", s)


def _measure_px(text, em_px, measure_scale=4):
    """Measure plain-text advance width in float px at the given em size."""
    if not text:
        return 0.0
    fsize = max(8, int(round(em_px * measure_scale)))
    font = _load_font(fsize)
    return font.getlength(text) * (em_px / fsize)


def _tokenize_line(raw_line):
    """Split a single paragraph (no '\\n') into atomic breakable units preserving <b>/<i> tags.

    Rules matching UberTextLineWrapper.BreakStringIntoWords for zhCN:
    - CJK characters break individually, except NO_START punctuation glues to the preceding unit
      and NO_END punctuation glues to the following unit.
    - Contiguous ASCII word characters (letters/digits/signs like +1/-1) stay together as one word.
    - Inline tags (<b>, </b>, <i>, </i>) stay attached to adjacent characters without adding width.
    """
    # Parse into (char_or_tag, is_tag)
    parts = TAG_RE.split(raw_line)
    atoms = []  # list of (text, is_tag)
    for p in parts:
        if not p:
            continue
        if TAG_RE.fullmatch(p):
            atoms.append((p, True))
        else:
            for ch in p:
                atoms.append((ch, False))

    # Group into base tokens (each visible token carries leading/trailing tags)
    tokens = []
    buf = ""
    pending_tags = ""

    def flush():
        nonlocal buf
        if buf:
            tokens.append(buf)
            buf = ""

    i = 0
    n = len(atoms)
    while i < n:
        txt, is_tag = atoms[i]
        if is_tag:
            if txt.startswith("</"):
                # Closing tag attaches to the current or previous token
                if buf:
                    buf += txt
                elif tokens:
                    tokens[-1] += txt
                else:
                    pending_tags += txt
            else:
                pending_tags += txt
            i += 1
            continue

        ch = txt
        if ch.isspace():
            flush()
            tokens.append(pending_tags + ch)
            pending_tags = ""
            i += 1
            continue

        # ASCII word run (e.g. "20", "+1/+1", "Murloc")
        if ord(ch) < 128 and ch not in NO_START and ch not in NO_END:
            flush()
            word = pending_tags + ch
            pending_tags = ""
            i += 1
            while i < n:
                t2, tag2 = atoms[i]
                if tag2:
                    if t2.startswith("</"):
                        word += t2
                        i += 1
                    else:
                        break
                elif ord(t2) < 128 and not t2.isspace() and t2 not in NO_START and t2 not in NO_END:
                    word += t2
                    i += 1
                else:
                    break
            tokens.append(word)
            continue

        # CJK or punctuation
        flush()
        tokens.append(pending_tags + ch)
        pending_tags = ""
        i += 1

    if pending_tags:
        if tokens:
            tokens[-1] += pending_tags
        else:
            tokens.append(pending_tags)

    # Kinsoku pass 1: glue NO_START tokens onto preceding token
    glued1 = []
    for tok in tokens:
        plain = strip_tags(tok)
        if plain and plain[0] in NO_START and glued1 and not strip_tags(glued1[-1]).isspace():
            glued1[-1] += tok
        else:
            glued1.append(tok)

    # Kinsoku pass 2: glue NO_END tokens onto following token
    glued2 = []
    i = 0
    while i < len(glued1):
        tok = glued1[i]
        plain = strip_tags(tok)
        if plain and plain[-1] in NO_END and i + 1 < len(glued1):
            glued2.append(tok + glued1[i + 1])
            i += 2
        else:
            glued2.append(tok)
            i += 1

    return glued2


def _mesh_height_local(n_lines, em_local):
    """Exact Unity TextMesh bounds.size.y for n_lines (N >= 1) in box-local units."""
    if n_lines <= 0:
        return 0.0
    return ((n_lines - 1) * PITCH_RATIO + LINE_H_RATIO) * em_local


def _is_underwear_needed(paragraphs, org_w, em_local, em_px, px_per_local, use_underwear, flip):
    """Port of UberTextLineWrapper.IsUnderwearNeeded."""
    if not use_underwear:
        return False
    if not flip:
        return True
    # For flip=True (Spells): needed if explicit newline exists OR single-line width >= org_w
    if len(paragraphs) > 1:
        return True
    plain = strip_tags(paragraphs[0])
    w_local = _measure_px(plain, em_px) / px_per_local
    return w_local >= org_w


def _wrap_at_char_size(
    raw_text,
    box_w,
    box_h,
    font_size,
    char_size,
    node_scale,
    use_underwear=True,
    underwear_w=0.25,
    underwear_h=0.17,
    underwear_flip=False,
    px_per_local=300.0,
):
    """Wrap raw_text in box-local coordinates matching UberTextLineWrapper.Wrap."""
    # In UberText local space (detached scale=1 during PrepareTextForUnderwear):
    # Actually UberText.GetWidth()/GetHeight() are in UberText local units, and
    # TextMesh em in UberText local units = font_size * char_size * 0.1
    em_local = font_size * char_size * 0.1
    em_px = em_local * px_per_local

    # Build flat word list with explicit '\n' markers
    paragraphs = raw_text.split("\n")
    uw_flag = _is_underwear_needed(
        paragraphs, box_w, em_local, em_px, px_per_local, use_underwear, underwear_flip
    )

    narrow_w = box_w * (1.0 - underwear_w)
    uw_h_adj = box_h * underwear_h if underwear_flip else box_h * (1.0 - underwear_h)

    lines = []          # committed lines (raw with tags)
    lines_plain = []    # committed lines (plain text)
    lines_w = []        # committed line widths (local units)
    cur_raw = ""
    cur_plain = ""
    widest_committed = 0.0
    bottom_narrowed = False

    def container_width_for_next_word():
        nonlocal bottom_narrowed
        if not (use_underwear and uw_flag):
            return box_w
        if underwear_flip:
            # In UberTextLineWrapper: s_newText holds committed lines + trailing '\n' if any.
            # Unity TextMesh bounds.size.y of "" is 0; of "line1\n" is 2 lines tall; etc.
            y_committed = 0.0 if not lines else _mesh_height_local(len(lines) + 1, em_local)
            if y_committed - (box_h - y_committed) * 0.2 < uw_h_adj:
                return narrow_w
            return box_w
        else:
            if bottom_narrowed:
                return narrow_w
            # Bottom blockers: PrepareTextForUnderwear shifts pivot +0.25H -> threshold H*0.75
            # Check committed lines (including the active line count when lines already exist)
            n_check = len(lines) + (1 if lines else 0)
            y_committed = _mesh_height_local(n_check, em_local)
            if y_committed >= box_h * 0.75 and widest_committed >= narrow_w:
                bottom_narrowed = True
                return narrow_w
            return box_w

    def commit_line():
        nonlocal cur_raw, cur_plain, widest_committed
        trimmed_raw = cur_raw.rstrip(" ")
        trimmed_plain = cur_plain.rstrip(" ")
        w_loc = _measure_px(trimmed_plain, em_px) / px_per_local
        lines.append(trimmed_raw)
        lines_plain.append(trimmed_plain)
        lines_w.append(w_loc)
        if w_loc > widest_committed:
            widest_committed = w_loc
        cur_raw = ""
        cur_plain = ""

    for p_idx, para in enumerate(paragraphs):
        tokens = _tokenize_line(para)
        if not tokens and p_idx < len(paragraphs) - 1:
            commit_line()
            continue
        for tok in tokens:
            tok_plain = strip_tags(tok)
            if not cur_plain and tok_plain.isspace():
                continue
            cand_plain = cur_plain + tok_plain
            cand_w = _measure_px(cand_plain.rstrip(" "), em_px) / px_per_local
            limit_w = container_width_for_next_word()

            if cur_plain and cand_w > limit_w:
                commit_line()
                if not tok_plain.isspace():
                    cur_raw = tok
                    cur_plain = tok_plain
            else:
                cur_raw += tok
                cur_plain = cand_plain

        if cur_raw or cur_plain:
            commit_line()

    # Balance inline <b>/<i> tags across line boundaries so each line is self-contained
    balanced = _balance_tags_per_line(lines)
    max_w = max(lines_w) if lines_w else 0.0
    total_h = _mesh_height_local(len(lines), em_local)
    # In UberText ReduceText_CharSize, block height check is N * pitch <= box_h (or total_h <= box_h)
    # Empirically verified on 8 client cards: N * pitch * em_local <= box_h
    fit_h = len(lines) * PITCH_RATIO * em_local
    return {
        "lines": balanced,
        "lines_plain": lines_plain,
        "line_widths_local": lines_w,
        "max_width_local": max_w,
        "mesh_height_local": total_h,
        "fit_height_local": fit_h,
        "char_size": char_size,
        "em_local": em_local,
    }


def _balance_tags_per_line(lines):
    out = []
    bold = False
    italic = False
    for line in lines:
        prefix = ("<b>" if bold else "") + ("<i>" if italic else "")
        for m in TAG_RE.finditer(line):
            t = m.group(1).lower()
            if t == "<b>":
                bold = True
            elif t == "</b>":
                bold = False
            elif t == "<i>":
                italic = True
            elif t == "</i>":
                italic = False
        suffix = ("</i>" if italic else "") + ("</b>" if bold else "")
        out.append(prefix + line + suffix)
    return out


def layout_description(
    raw_text,
    box_local,
    font_size=40.0,
    char_size_init=0.05,
    node_scale=0.8,
    use_underwear=True,
    underwear_w=0.25,
    underwear_h=0.17,
    underwear_flip=False,
):
    """Run UberText ReduceText_CharSize loop (0.95 step) until text fits box_local."""
    box_w, box_h = float(box_local[0]), float(box_local[1])
    cs = float(char_size_init)
    res = None
    for step in range(MAX_SHRINK_STEPS):
        res = _wrap_at_char_size(
            raw_text,
            box_w,
            box_h,
            font_size,
            cs,
            node_scale,
            use_underwear=use_underwear,
            underwear_w=underwear_w,
            underwear_h=underwear_h,
            underwear_flip=underwear_flip,
        )
        # Note: in client ReduceText_CharSize, block fits when fit_height <= box_h and max_width <= box_w
        if res["fit_height_local"] <= box_h and res["max_width_local"] <= box_w + 1e-4:
            res["shrink_steps"] = step
            return res
        cs *= SHRINK_FACTOR
    res["shrink_steps"] = MAX_SHRINK_STEPS
    return res


# 8 client ground-truth regression cases from runtime_dump/cards/
CHECK_CASES = [
    {
        "name": "扛包收尸人（随从 2 行）",
        "text": "<b>战吼：</b>获得一份<b>残骸</b>。",
        "box": (1.95, 0.87),
        "uw": (True, 0.25, 0.17, False),
        "expect_cs": 0.05000000,
        "expect": ["战吼：获得一份残", "骸。"],
    },
    {
        "name": "伪装的医生（随从 4 行，缩字号）",
        "text": "可以使用在对战面板的任意一侧。<b>亡语：</b>将4张疾疫牌洗入你的牌库。抽到疾疫牌时，造成2点伤害。",
        "box": (1.95, 0.87),
        "uw": (True, 0.25, 0.17, False),
        "expect_cs": 0.03868904,
        "expect": [
            "可以使用在对战面板的任意",
            "一侧。亡语：将4张疾疫牌洗",
            "入你的牌库。抽到疾疫牌",
            "时，造成2点伤害。",
        ],
    },
    {
        "name": "长文本1（随从 4 行）",
        "text": "<b>突袭。</b>在本随从攻击随从并存活下来后，造成等同于本随从攻击力的伤害，随机分配到所有敌人身上。",
        "box": (1.95, 0.87),
        "uw": (True, 0.25, 0.17, False),
        "expect_cs": 0.03868904,
        "expect": [
            "突袭。在本随从攻击随从并",
            "存活下来后，造成等同于本",
            "随从攻击力的伤害，随机分",
            "配到所有敌人身上。",
        ],
    },
    {
        "name": "长文本2（艾森娜，随从 5 行收窄）",
        "text": "<b>战吼：</b>\n如果在本局对战中已有20个友方随从死亡，造成20点伤害，随机分配到所有敌人身上。",
        "box": (1.95, 0.87),
        "uw": (True, 0.25, 0.17, False),
        "expect_cs": 0.03675459,
        "expect": [
            "战吼：",
            "如果在本局对战中已有20个友",
            "方随从死亡，造成20点伤害，",
            "随机分配到所有敌人",
            "身上。",
        ],
    },
    {
        "name": "长文本3（随从 5 行收窄）",
        "text": "<b>战吼：</b>随机对一个敌人造成1点伤害，射击1次！（当本牌在手牌或牌库中时使用消耗（2）点法力的牌以增加射击次数！）",
        "box": (1.95, 0.87),
        "uw": (True, 0.25, 0.17, False),
        "expect_cs": 0.03675459,
        "expect": [
            "战吼：随机对一个敌人造成1",
            "点伤害，射击1次！（当本牌",
            "在手牌或牌库中时使用消耗",
            "（2）点法力的牌以增",
            "加射击次数！）",
        ],
    },
    {
        "name": "长文本法术1（爆炸符文，UnderwearFlip=True 首行收窄）",
        "text": "<b>奥秘：</b>在你的对手使用一张随从牌后，对该随从造成6点伤害，超过其生命值的伤害将由对方英雄\n承受。",
        "box": (1.70, 0.82),
        "uw": (True, 0.26, 0.16, True),
        "expect_cs": 0.03491686,
        "expect": [
            "奥秘：在你的对手使",
            "用一张随从牌后，对该随从",
            "造成6点伤害，超过其生命",
            "值的伤害将由对方英雄",
            "承受。",
        ],
    },
    {
        "name": "灵质（法术 3 行，UnderwearFlip=True 首行收窄）",
        "text": "重新召唤被本次灵质处决消灭的所有友方随从。",
        "box": (1.70, 0.82),
        "uw": (True, 0.26, 0.16, True),
        "expect_cs": 0.05000000,
        "expect": [
            "重新召唤被本",
            "次灵质处决消灭的",
            "所有友方随从。",
        ],
    },
    {
        "name": "长文本法术2（灵质处决，法术 5 行含硬换行）",
        "text": "消灭所有随从。每个\n玩家各获取一张法力值消耗\n为（3）的法术牌，该法术可以重新召唤其\n被消灭的随从。",
        "box": (1.70, 0.82),
        "uw": (True, 0.26, 0.16, True),
        "expect_cs": 0.03491686,
        "expect": [
            "消灭所有随从。每个",
            "玩家各获取一张法力值消耗",
            "为（3）的法术牌，该法术",
            "可以重新召唤其",
            "被消灭的随从。",
        ],
    },
]


def run_check():
    all_ok = True
    for c in CHECK_CASES:
        use_uw, uw_w, uw_h, uw_flip = c["uw"]
        r = layout_description(
            c["text"],
            c["box"],
            use_underwear=use_uw,
            underwear_w=uw_w,
            underwear_h=uw_h,
            underwear_flip=uw_flip,
        )
        got = r["lines_plain"]
        cs_ok = abs(r["char_size"] - c["expect_cs"]) < 2e-6
        lines_ok = got == c["expect"]
        ok = cs_ok and lines_ok
        all_ok = all_ok and ok
        tag = "OK " if ok else "BAD"
        print(
            f"[{tag}] {c['name']:<46} {len(got)} 行  "
            f"cs={r['char_size']:.8f} (期望 {c['expect_cs']:.8f})"
        )
        if not ok:
            print("   GOT   :", got)
            print("   EXPECT:", c["expect"])
    print("\n" + ("全部通过" if all_ok else "存在差异"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(run_check())
    sys.exit(run_check())
