import random
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

BASE_SERIF_FONT = "/System/Library/Fonts/Supplemental/Georgia.ttf"
WORDS_FILE = Path(__file__).parent / "words.txt"

COLS = 5
BASE = 50
BG_Y_MIN = -460
BG_Y_MAX = 1620
BG_INSET_X = 18
WORD_GAP = 520

LETTERS = [chr(ord("A") + i) for i in range(26)]
STATES = ("idle", "gray", "yellow", "green")


def load_words(path: Path) -> list[str]:
    words = []
    seen = set()
    for line in path.read_text().splitlines():
        word = line.strip().upper()
        if len(word) == COLS and word.isascii() and word.isalpha() and word not in seen:
            seen.add(word)
            words.append(word)
    return words


def hex_rgba(value: str) -> tuple[float, float, float, float]:
    h = value.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        1.0,
    )


def make_empty_glyph():
    return TTGlyphPen(None).glyph()


def make_bg_glyph(width: int):
    pen = TTGlyphPen(None)
    x0 = BG_INSET_X
    x1 = x0 + max(width - 2 * BG_INSET_X, 60)
    pen.moveTo((x0, BG_Y_MIN))
    pen.lineTo((x0, BG_Y_MAX))
    pen.lineTo((x1, BG_Y_MAX))
    pen.lineTo((x1, BG_Y_MIN))
    pen.closePath()
    return pen.glyph()


def copy_serif_glyph(src: TTFont, char: str):
    gname = src.getBestCmap()[ord(char)]
    pen = TTGlyphPen(None)
    src.getGlyphSet()[gname].draw(pen)
    return pen.glyph(), src["hmtx"][gname]


def multiplicity_slots(secret: str) -> tuple[str, str]:
    counts = Counter(secret)
    triples = [f"D3_{ch}" for ch, n in sorted(counts.items()) if n >= 3]
    doubles = [f"D2_{ch}" for ch, n in sorted(counts.items()) if n == 2]
    slots = (triples + doubles + ["M_NONE", "M_NONE"])[:2]
    return slots[0], slots[1]


def build_yellow_lookup(letter: str, max_count: int) -> list[str]:
    lines = [f"lookup score_yellow_{letter} useExtension {{"]

    for k_pos in range(COLS):
        k_slots = [
            f"K_{letter}" if i == k_pos else (f"@NK_{letter}" if i < k_pos else "@K")
            for i in range(COLS)
        ]
        k_ctx = " ".join(k_slots)
        for col in range(COLS):
            t_slots = [
                f"{letter}.idle'" if i == col else f"@OTHER_{letter}"
                for i in range(COLS)
            ]
            lines.append(
                f"    sub {k_ctx} @M @M row {' '.join(t_slots)} by {letter}.yellow;"
            )

    if max_count >= 2:
        m_match = f"[D2_{letter} D3_{letter}]" if max_count >= 3 else f"D2_{letter}"
        m_contexts = (f"{m_match} @M", f"@M {m_match}")
        for col in range(COLS):
            other_cols = [i for i in range(COLS) if i != col]
            for scored_col in other_cols:
                t_slots = [
                    f"{letter}.idle'"
                    if i == col
                    else (f"@SCORED_{letter}" if i == scored_col else f"@OTHER_{letter}")
                    for i in range(COLS)
                ]
                t_ctx = " ".join(t_slots)
                for m_ctx in m_contexts:
                    lines.append(f"    sub {m_ctx} row {t_ctx} by {letter}.yellow;")

    if max_count >= 3:
        for col in range(COLS):
            other_cols = [i for i in range(COLS) if i != col]
            for pair in combinations(other_cols, 2):
                scored_set = set(pair)
                t_slots = [
                    f"{letter}.idle'"
                    if i == col
                    else (f"@SCORED_{letter}" if i in scored_set else f"@OTHER_{letter}")
                    for i in range(COLS)
                ]
                lines.append(
                    f"    sub D3_{letter} @M row {' '.join(t_slots)} by {letter}.yellow;"
                )

    lines.append(f"}} score_yellow_{letter};")
    return lines


def build_features(words: list[str], rng: random.Random) -> str:
    n_words = len(words)
    n_hi = (n_words + BASE - 1) // BASE
    last_hi, last_lo = divmod(n_words - 1, BASE)

    max_count = {c: max(w.count(c) for w in words) for c in LETTERS}
    has_double = [c for c in LETTERS if max_count[c] >= 2]
    has_triple = [c for c in LETTERS if max_count[c] >= 3]
    m_glyphs = ["M_NONE", *(f"D2_{c}" for c in has_double), *(f"D3_{c}" for c in has_triple)]

    lines = [
        *(f"@{st.upper()} = [{' '.join(f'{c}.{st}' for c in LETTERS)}];" for st in STATES),
        "@ANY = [@IDLE @GRAY @YELLOW @GREEN];",
        f"@K = [{' '.join(f'K_{c}' for c in LETTERS)}];",
        f"@M = [{' '.join(m_glyphs)}];",
        f"@HI = [{' '.join(f'H{i}' for i in range(n_hi))}];",
        f"@WH = [{' '.join(f'WH{i}' for i in range(n_hi))}];",
        "@HI_ANY = [@HI @WH];",
        f"@LO = [{' '.join(f'L{i}' for i in range(BASE))}];",
    ]

    for c in LETTERS:
        if max_count[c] == 0:
            continue
        nk = " ".join(f"K_{x}" for x in LETTERS if x != c)
        other = " ".join(
            f"{x}.{st}"
            for x in LETTERS
            for st in STATES
            if not (x == c and st in ("green", "yellow"))
        )
        lines.append(f"@NK_{c} = [{nk}];")
        lines.append(f"@SCORED_{c} = [{c}.green {c}.yellow];")
        lines.append(f"@OTHER_{c} = [{other}];")

    for i in range(1, 4):
        lines.extend([
            f"lookup collapse_spaces_{i} {{",
            "    sub space space by space;",
            f"}} collapse_spaces_{i};",
        ])

    lines.extend([
        "lookup eat_spaces {",
        *(f"    sub space {c}.idle by {c}.idle;" for c in LETTERS),
        "} eat_spaces;",
    ])

    lines.extend([
        "lookup seed_to_hl useExtension {",
        *(f"    sub s{k} by H{k // BASE} L{k % BASE};" for k in range(n_words)),
        "} seed_to_hl;",
    ])

    start_indices = rng.sample(range(n_words), len(LETTERS))
    lines.extend([
        "lookup start_from_letter {",
        *(
            f"    sub {c}.idle by H{idx // BASE} L{idx % BASE} {c}.idle;"
            for c, idx in zip(LETTERS, start_indices)
        ),
        "} start_from_letter;",
        "lookup mark_unseeded_start {",
        "    ignore sub [@IDLE @LO] @IDLE';",
        "    sub @IDLE' lookup start_from_letter;",
        "} mark_unseeded_start;",
    ])

    lines.extend([
        "lookup prepend_next {",
        *(f"    sub {c}.idle by next_h next_l {c}.idle;" for c in LETTERS),
        "} prepend_next;",
        "lookup mark_row_boundaries {",
        "    sub [@LO next_l] @IDLE @IDLE @IDLE @IDLE @IDLE @IDLE' lookup prepend_next;",
        "} mark_row_boundaries;",
    ])

    lines.append("lookup propagate_hl useExtension {")
    for k, secret in enumerate(words):
        a, b = divmod(k, BASE)
        nxt_a = ((k + 1) % n_words) // BASE
        seq = " ".join(f"{ch}.idle" for ch in secret)
        lines.append(f"    sub [H{a} WH{a}] L{b} {seq} next_h' by WH{nxt_a};")
    for a in range(n_hi):
        lines.append(f"    sub [H{a} WH{a}] @LO @IDLE @IDLE @IDLE @IDLE @IDLE next_h' by H{a};")
    lines.append(
        f"    sub [H{last_hi} WH{last_hi}] L{last_lo} @IDLE @IDLE @IDLE @IDLE @IDLE WH0 next_l' by L0;"
    )
    for b in range(BASE):
        lines.append(
            f"    sub @HI_ANY L{b} @IDLE @IDLE @IDLE @IDLE @IDLE @WH next_l' by L{(b + 1) % BASE};"
        )
    for b in range(BASE):
        lines.append(
            f"    sub @HI_ANY L{b} @IDLE @IDLE @IDLE @IDLE @IDLE @HI next_l' by L{b};"
        )
    lines.append("} propagate_hl;")

    lines.extend([
        "lookup normalize_wh {",
        "    sub @WH by @HI;",
        "} normalize_wh;",
        "lookup pack_hl_to_w useExtension {",
        *(f"    sub H{k // BASE} L{k % BASE} by w{k};" for k in range(n_words)),
        "} pack_hl_to_w;",
        "lookup expand_secret useExtension {",
        *(
            f"    sub w{k} by {' '.join(f'K_{ch}' for ch in secret)} {' '.join(multiplicity_slots(secret))} row;"
            for k, secret in enumerate(words)
        ),
        "} expand_secret;",
    ])

    lines.append("lookup score_green useExtension {")
    for col in range(COLS):
        for c in LETTERS:
            k_slots = " ".join(f"K_{c}" if i == col else "@K" for i in range(COLS))
            t_slots = " ".join(f"{c}.idle'" if i == col else "@ANY" for i in range(COLS))
            lines.append(f"    sub {k_slots} @M @M row {t_slots} by {c}.green;")
    lines.append("} score_green;")

    for c in LETTERS:
        if max_count[c] > 0:
            lines.extend(build_yellow_lookup(c, max_count[c]))

    lines.extend([
        "lookup score_gray {",
        *(
            f"    sub row {' '.join('@IDLE\'' if i == col else '@ANY' for i in range(COLS))} by @GRAY;"
            for col in range(COLS)
        ),
        "} score_gray;",
    ])

    calt_lookups = [
        *(f"collapse_spaces_{i}" for i in range(1, 4)),
        "eat_spaces",
        "seed_to_hl",
        "mark_unseeded_start",
        "mark_row_boundaries",
        "propagate_hl",
        "normalize_wh",
        "pack_hl_to_w",
        "expand_secret",
        "score_green",
        *(f"score_yellow_{c}" for c in LETTERS if max_count[c] > 0),
        "score_gray",
    ]
    lines.extend([
        "feature calt {",
        *(f"    lookup {name};" for name in calt_lookups),
        "} calt;",
        "feature kern {",
        "  lookup inline_word_gaps {",
        f"      pos row @ANY @ANY @ANY @ANY @ANY' <0 0 {WORD_GAP} 0>;",
        "  } inline_word_gaps;",
        "} kern;",
    ])

    return "\n".join(lines)


def build_font(words: list[str], output_path: str = "wordle.ttf", seed: int | None = None) -> None:
    src = TTFont(BASE_SERIF_FONT)
    upm = src["head"].unitsPerEm
    ascent = src["hhea"].ascent
    descent = src["hhea"].descent

    rng = random.Random(seed)
    shuffled = list(words)
    rng.shuffle(shuffled)
    n_words = len(shuffled)
    n_hi = (n_words + BASE - 1) // BASE

    max_count = {c: max(w.count(c) for w in shuffled) for c in LETTERS}
    has_double = [c for c in LETTERS if max_count[c] >= 2]
    has_triple = [c for c in LETTERS if max_count[c] >= 3]

    glyph_order = [
        ".notdef",
        "space",
        "row",
        "next_h",
        "next_l",
        "M_NONE",
        *(f"D2_{c}" for c in has_double),
        *(f"D3_{c}" for c in has_triple),
        *(f"H{i}" for i in range(n_hi)),
        *(f"WH{i}" for i in range(n_hi)),
        *(f"L{i}" for i in range(BASE)),
        *(f"K_{c}" for c in LETTERS),
        *(f"w{i}" for i in range(n_words)),
        *(f"s{i}" for i in range(n_words)),
        *(f"L_{c}" for c in LETTERS),
        *(f"BG_{c}" for c in LETTERS),
        *(f"{c}.{st}" for c in LETTERS for st in STATES),
    ]

    glyf = {name: make_empty_glyph() for name in glyph_order}
    metrics = {name: (0, 0) for name in glyph_order}

    for c in LETTERS:
        glyph, (adv_w, lsb) = copy_serif_glyph(src, c.lower())
        glyf[f"L_{c}"] = glyph
        metrics[f"L_{c}"] = (adv_w, lsb)
        glyf[f"BG_{c}"] = make_bg_glyph(adv_w)
        metrics[f"BG_{c}"] = (adv_w, BG_INSET_X)
        for st in STATES:
            metrics[f"{c}.{st}"] = (adv_w, lsb)

    cmap = {ord(" "): "space"}
    for c in LETTERS:
        cmap[ord(c)] = f"{c}.idle"
        cmap[ord(c.lower())] = f"{c}.idle"
    for d in range(min(10, n_words)):
        cmap[ord(str(d))] = f"s{d}"
    for k in range(n_words):
        cmap[0xE000 + k] = f"s{k}"

    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyf)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ascent, descent=descent)
    fb.setupNameTable({"familyName": "WordleSerif", "styleName": "Regular"})
    fb.setupOS2(
        sTypoAscender=ascent,
        sTypoDescender=descent,
        usWinAscent=ascent,
        usWinDescent=abs(descent),
    )
    fb.setupPost()

    palette = [
        hex_rgba("#1c1b18"),
        hex_rgba("#9c9a94"),
        hex_rgba("#e8c55a"),
        hex_rgba("#4c8c4a"),
        hex_rgba("#ffffff"),
    ]
    color_layers = {}
    for c in LETTERS:
        color_layers[f"{c}.idle"] = [(f"L_{c}", 0)]
        color_layers[f"{c}.gray"] = [(f"L_{c}", 1)]
        color_layers[f"{c}.yellow"] = [(f"BG_{c}", 2), (f"L_{c}", 0)]
        color_layers[f"{c}.green"] = [(f"BG_{c}", 3), (f"L_{c}", 4)]

    fb.font["CPAL"] = buildCPAL([palette])
    fb.font["COLR"] = buildCOLR(color_layers, version=0)
    fb.addOpenTypeFeatures(build_features(shuffled, rng))
    fb.save(output_path)

    print(f"Built {output_path} ({n_words} words, {len(glyph_order)} glyphs)")


def main() -> None:
    words = load_words(WORDS_FILE)
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else None
    build_font(words, "wordle.ttf", seed=seed)


if __name__ == "__main__":
    main()
