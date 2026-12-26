"""Pixel-for-pixel port of Shubhmanglam's JS North Indian Kundli PNG renderer.

Composites pre-baked hand-drawn bitmap assets (``KUNDLI_TEMPLATES`` +
``KUNDLI_ATLAS`` + ``KUNDLI_ATLAS_INDEX``) from ``data/kundli_assets/`` onto a
deterministic sinusoidal-grain parchment canvas (``#F7EEDC`` + ``#7A5A2A`` vignette).
"""

from __future__ import annotations

import io
import json
import math
import zlib
from pathlib import Path
from typing import Any

from PIL import Image

from astrology_kundli.domain.entities import KundliSnapshotRecord
from astrology_kundli.domain.fingerprint import parse_hms
from astrology_kundli.domain.vedic_rules import SIGNS

CANVAS_WIDTH = 1080
CANVAS_HEIGHT = 1350
_PIXEL_COUNT = CANVAS_WIDTH * CANVAS_HEIGHT

# Template ink palette (matches JS INK table verbatim)
_INK: dict[int, tuple[int, int, int]] = {
    1: (157, 183, 222),  # #9DB7DE light blue
    2: (224, 138, 138),  # #E08A8A light red / pink
    3: (28, 58, 140),  # #1C3A8C primary blue (default/fallback)
    4: (200, 25, 27),  # #C8191B primary red
    5: (138, 109, 59),  # #8A6D3B warm brown / antique gold
    6: (221, 208, 180),  # #DDD0B4 cream / muted parchment
}
_INK_DEFAULT = _INK[3]
_BLUE = (28, 58, 140)
_RED = (200, 25, 27)

# Verbatim HOUSE_NUM and HOUSE_CENTRE tables from backend/kundli-image.mjs
_HOUSE_NUM: tuple[tuple[int, int], ...] = (
    (540, 592),
    (350, 418),
    (318, 440),
    (498, 630),
    (318, 820),
    (350, 862),
    (540, 676),
    (730, 862),
    (780, 820),
    (582, 630),
    (780, 440),
    (730, 418),
)
_HOUSE_CENTRE: tuple[tuple[int, int], ...] = (
    (540, 450),
    (350, 300),
    (225, 440),
    (350, 630),
    (225, 820),
    (350, 955),
    (540, 830),
    (730, 955),
    (855, 820),
    (730, 630),
    (855, 440),
    (730, 300),
)

_MASK32 = 0xFFFFFFFF


def _imul32(a: int, b: int) -> int:
    """Exact 32-bit unsigned wrapping multiplication matching JS Math.imul."""
    return (a * b) & _MASK32


class _JsRng:
    """Exact port of JS FNV-1a + Mulberry32 deterministic PRNG."""

    def __init__(self, seed_text: str) -> None:
        h = 2166136261
        for ch in seed_text:
            h ^= ord(ch)
            h = _imul32(h, 16777619)
        self._h = h

    def next(self) -> float:
        self._h = (self._h + 1831565813) & _MASK32
        t = self._h
        t = _imul32(t ^ (t >> 15), t | 1)
        t = (t ^ ((t + _imul32(t ^ (t >> 7), t | 61)) & _MASK32)) & _MASK32
        return ((t ^ (t >> 14)) & _MASK32) / 4294967296.0

    def between(self, a: float, b: float) -> float:
        return a + (b - a) * self.next()


def _parts3(hour: int) -> int:
    """Map 24-hour clock value to JS PARTS3 index (0=Morning..3=Night)."""
    if hour < 4:
        return 3
    if hour < 12:
        return 0
    if hour < 16:
        return 1
    if hour < 20:
        return 2
    return 3


def _digits2(value: int | str) -> list[dict[str, Any]]:
    text = str(value)
    last_idx = len(text) - 1
    return [
        {"k": f"d{ch}", "gap": 1 if i < last_idx else 14} for i, ch in enumerate(text)
    ]


def _clamp_u8(val: float) -> int:
    iv = int(val)
    if iv < 0:
        return 0
    if iv > 255:
        return 255
    return iv


def _build_base_canvas(
    rand: _JsRng,
    template: bytes,
) -> bytearray:
    """Render parchment grain, vignette, and composited template into RGB bytearray."""
    w = CANVAS_WIDTH
    h = CANVAS_HEIGHT
    half_w = w / 2.0
    half_h = h / 2.0

    vx = [((x - half_w) / half_w) ** 2 for x in range(w)]
    vy = [((y - half_h) / half_h) ** 2 for y in range(h)]

    px1 = rand.next() * 6.28
    px2 = rand.next() * 6.28
    py1 = rand.next() * 6.28
    py2 = rand.next() * 6.28

    mx = [
        1.3 * math.sin(x / 47.0 + px1) + 0.9 * math.sin(x / 19.0 + px2)
        for x in range(w)
    ]
    my = [
        1.3 * math.sin(y / 61.0 + py1) + 0.9 * math.sin(y / 23.0 + py2)
        for y in range(h)
    ]

    kind = template[:_PIXEL_COUNT]
    alpha = template[_PIXEL_COUNT:]
    ink = _INK
    ink_default = _INK_DEFAULT

    pixels = bytearray(_PIXEL_COUNT * 3)
    i = 0
    p = 0
    for y in range(h):
        vy_y = vy[y]
        my_y = my[y]
        for x in range(w):
            g = int(mx[x] + my_y)
            vg = 0.11 * (vx[x] + vy_y)
            if vg > 0.22:
                vg = 0.22
            vg *= 0.9

            r = 247.0 + g
            gr = 238.0 + g
            b = 220.0 + g

            r += (122.0 - r) * vg
            gr += (90.0 - gr) * vg
            b += (42.0 - b) * vg

            a = alpha[i]
            if a:
                c = ink.get(kind[i], ink_default)
                f = a / 255.0
                r += (c[0] - r) * f
                gr += (c[1] - gr) * f
                b += (c[2] - b) * f

            pixels[p] = int(r) & 0xFF
            pixels[p + 1] = int(gr) & 0xFF
            pixels[p + 2] = int(b) & 0xFF
            i += 1
            p += 3

    return pixels


class PillowChartRenderer:
    """Renders deterministic 1080x1350 North Indian parchment Kundli PNGs.

    Accepts ``fonts_dir`` for drop-in compatibility with ``bootstrap.py`` and
    tests; loads bitmap templates & glyph atlas from ``assets_dir`` (defaulting
    to ``Path(fonts_dir).parent / "kundli_assets"``).
    """

    def __init__(
        self,
        fonts_dir: str | Path,
        assets_dir: str | Path | None = None,
    ) -> None:
        resolved_assets = (
            Path(assets_dir)
            if assets_dir is not None
            else Path(fonts_dir).parent / "kundli_assets"
        )
        self._assets_dir = resolved_assets
        self._atlas_index: dict[str, dict[str, Any]] = json.loads(
            (resolved_assets / "atlas_index.json").read_text(encoding="utf-8")
        )
        self._atlas: bytes = zlib.decompress(
            (resolved_assets / "atlas.bin.z").read_bytes()
        )
        self._templates: tuple[bytes, ...] = tuple(
            zlib.decompress(path.read_bytes())
            for path in sorted(resolved_assets.glob("template_*.bin.z"))
        )
        if not self._templates:
            raise FileNotFoundError(
                f"No template_*.bin.z files found in {resolved_assets}"
            )

    def _stamp(
        self,
        pixels: bytearray,
        rand: _JsRng,
        key: str,
        x: float,
        y: float,
        color: tuple[int, int, int],
        *,
        jitter: float = 0.0,
        opacity: float = 1.0,
    ) -> float:
        entry = self._atlas_index.get(key)
        if entry is None:
            return 0.0
        variants = entry["v"]
        v = variants[int(rand.next() * len(variants))]
        jx = rand.between(-jitter, jitter)
        jy = rand.between(-jitter, jitter)
        op = opacity * rand.between(0.88, 1.0)

        x0 = math.floor(x + v["ox"] + jx + 0.5)
        y0 = math.floor(y + v["oy"] + jy + 0.5)
        vw = int(v["w"])
        vh = int(v["h"])
        off = int(v["off"])
        atlas = self._atlas
        cr, cg, cb = color
        w = CANVAS_WIDTH
        h = CANVAS_HEIGHT

        for yy in range(vh):
            py = y0 + yy
            if py < 0 or py >= h:
                continue
            row_off = off + yy * vw
            py_stride = py * w
            for xx in range(vw):
                px = x0 + xx
                if px < 0 or px >= w:
                    continue
                a = atlas[row_off + xx]
                if not a:
                    continue
                f = (a / 255.0) * op
                q = (py_stride + px) * 3
                pixels[q] = _clamp_u8(pixels[q] + (cr - pixels[q]) * f)
                pixels[q + 1] = _clamp_u8(pixels[q + 1] + (cg - pixels[q + 1]) * f)
                pixels[q + 2] = _clamp_u8(pixels[q + 2] + (cb - pixels[q + 2]) * f)

        return float(entry["adv"])

    def _adv_sum(self, keys: list[str]) -> float:
        idx = self._atlas_index
        return sum(float(idx[k]["adv"]) for k in keys if k in idx)

    def _stamp_line(
        self,
        pixels: bytearray,
        rand: _JsRng,
        tokens: list[dict[str, Any]],
        cx: float,
        y: float,
        color: tuple[int, int, int],
        gap: float,
        *,
        jitter: float = 0.0,
        opacity: float = 1.0,
    ) -> None:
        idx = self._atlas_index
        total = (
            sum(
                float(idx[t["k"]]["adv"] if t["k"] in idx else 0.0)
                + float(t.get("gap", gap))
                for t in tokens
            )
            - gap
        )
        x = cx - total / 2.0
        for t in tokens:
            x += self._stamp(
                pixels,
                rand,
                t["k"],
                x,
                y + rand.between(-3.0, 3.0),
                color,
                jitter=jitter,
                opacity=opacity,
            )
            x += float(t.get("gap", gap))

    def render_north_indian_png(
        self,
        kundli: KundliSnapshotRecord,
        display_birth_label: str | None = None,
    ) -> bytes:
        del display_birth_label  # Never persisted or logged; footer uses atlas glyphs.
        d1 = dict(kundli.chart_data_json.get("d1", {}))
        lagna_sign = str(d1.get("lagna_sign", "Aries"))
        moon_sign = str(d1.get("moon_sign", "Aries"))
        lagna_idx = SIGNS.index(lagna_sign) if lagna_sign in SIGNS else 0
        moon_idx = SIGNS.index(moon_sign) if moon_sign in SIGNS else 0

        hh, mm, _ = parse_hms(kundli.birth_time)
        dt_prefix = f"{kundli.birth_date.isoformat()}T{hh:02d}:{mm:02d}"
        seed_text = f"{dt_prefix}|{kundli.latitude}|{kundli.longitude}|{lagna_sign}"
        rand = _JsRng(seed_text)

        tpl = self._templates[int(rand.next() * len(self._templates))]
        pixels = _build_base_canvas(rand, tpl)

        # Top header (centered at cx=560, y=196)
        self._stamp_line(
            pixels,
            rand,
            [
                {"k": "lbl_lagna"},
                {"k": f"sign{lagna_idx}"},
                {"k": "dot_sub"},
                {"k": "lbl_moon"},
                {"k": f"sign{moon_idx}"},
            ],
            560,
            196,
            _BLUE,
            14,
        )

        # Bucket planets by whole-sign house (preserving insertion order)
        by_house: list[list[dict[str, Any]]] = [[] for _ in range(12)]
        for p in d1.get("planets", []):
            h_num = int(p.get("house", 1))
            if 1 <= h_num <= 12:
                by_house[h_num - 1].append(p)

        for house_idx in range(12):
            nx, ny = _HOUSE_NUM[house_idx]
            cx, cy = _HOUSE_CENTRE[house_idx]
            sign_num = ((lagna_idx + house_idx) % 12) + 1
            num_key = f"num{sign_num}"
            num_entry = self._atlas_index.get(num_key)
            if num_entry is not None:
                self._stamp(
                    pixels,
                    rand,
                    num_key,
                    nx - float(num_entry["adv"]) / 2.0,
                    ny,
                    _BLUE,
                    jitter=4.0,
                )

            marks = by_house[house_idx]
            rows = [marks[i : i + 2] for i in range(0, len(marks), 2)]
            y0 = cy - (len(rows) - 1) * 24 + 14
            for row_idx, row in enumerate(rows):
                keys = [
                    f"pl_{p['name']}{'_r' if p.get('is_retrograde') else ''}"
                    for p in row
                ]
                tw = self._adv_sum(keys) + 18 * (len(keys) - 1)
                x = cx - tw / 2.0
                for key in keys:
                    x += (
                        self._stamp(
                            pixels,
                            rand,
                            key,
                            x,
                            y0 + row_idx * 46 + rand.between(-4.0, 4.0),
                            _RED,
                            jitter=3.0,
                        )
                        + 18
                    )

        # Bottom birth date/time footer (centered at cx=560, y=1170)
        hour_12 = hh % 12 or 12
        minute_str = f"{mm:02d}"
        min_tokens = _digits2(minute_str)
        footer_tokens: list[dict[str, Any]] = [
            {"k": "lbl_birth"},
            *_digits2(kundli.birth_date.day),
            {"k": f"mon{kundli.birth_date.month - 1}"},
            *_digits2(kundli.birth_date.year),
            {"k": "dot_birth"},
            {"k": f"part{_parts3(hh)}"},
            *[{**d, "gap": 1} for d in _digits2(hour_12)],
            {"k": "colon", "gap": 1},
            *[
                d if i < len(min_tokens) - 1 else {**d, "gap": 14}
                for i, d in enumerate(min_tokens)
            ],
            {"k": "baje"},
        ]
        self._stamp_line(pixels, rand, footer_tokens, 560, 1170, _RED, 14)

        # Conditional approximate-time caution note (cx=560, y=1224, jitter=2)
        if kundli.time_accuracy == "Approximate":
            note_entry = self._atlas_index.get("note")
            if note_entry is not None:
                self._stamp(
                    pixels,
                    rand,
                    "note",
                    560 - float(note_entry["adv"]) / 2.0,
                    1224,
                    _RED,
                    jitter=2.0,
                )

        img = Image.frombytes("RGB", (CANVAS_WIDTH, CANVAS_HEIGHT), bytes(pixels))
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()
