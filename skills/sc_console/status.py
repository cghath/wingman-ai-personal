"""Draws the console's second strip: shields and hull as bars, and the quantum
drive as two stacked bars (spool above, calibration below, each at its own
speed) that turn to READY and become a warp tunnel during the jump.

All of it comes from what Star Citizen 5.0 added to its telemetry. A part the
game does not send is not drawn, so on an older game the strip is empty and
`strip` returns None.

Returned as a PNG data URI for the HUD panel's Markdown, like the dials.
"""

import base64
import io
import math
import random

from skills.sc_console.dial import RED, SCALE, _font, _rgb, _shade

WIDTH = 348
BAR_ROW = 42  # shields and hull
QUANTUM_ROW = 62
GREEN = (96, 226, 140)
AMBER = (255, 190, 70)
WARP = ((90, 220, 255), (170, 120, 255), (255, 110, 220), (255, 255, 255))  # streak colours
SPOOLED_AT = 0.995


def ratio(value) -> float:
    """A 0..1 ratio. A game that sends 0..100 instead is taken as a percentage."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    if value > 1.5:
        value /= 100.0
    return max(0.0, min(1.0, value))


def quantum_phase(quantum: dict | None, master_mode: dict | None) -> tuple[str, float] | None:
    """What the quantum drive is doing, and how far along: ("spooling", 0.6),
    ("calibrating", 0.3), ("ready", 1.0), ("travel", 1.0), ("cooldown", 0.0).
    None while it is off or the game sends nothing about it."""
    quantum = quantum or {}
    if not quantum.get("sent"):
        return None
    state = quantum.get("state", "unspecified")
    spool = ratio(quantum.get("spool"))
    calibration = ratio(quantum.get("calibration"))
    spooled = bool((master_mode or {}).get("spooled")) or spool >= SPOOLED_AT
    if state == "traveling":
        return "travel", 1.0
    if state == "cooldown":
        return "cooldown", 0.0
    if state == "off":
        return None
    if not spooled:
        return ("spooling", spool) if spool > 0.0 or state == "aligning" else None
    # Field test (5.0.205): the drive spools in a few seconds with the state "idle"; the calibration stays
    # at nothing until a destination is set and lined up, then runs to 1. Only then can the ship jump.
    if calibration < SPOOLED_AT:
        return "calibrating", calibration
    return "ready", 1.0


def animated(phase: tuple[str, float] | None, quantum: dict | None = None) -> bool:
    """Whether the strip changes from frame to frame without the values changing. Spooled and waiting for a
    destination can last for minutes: that stands still."""
    if phase is None or phase[0] == "cooldown":
        return False
    return not (phase[0] == "calibrating" and ratio((quantum or {}).get("calibration")) <= 0.0)


def _clock(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _far(metres: float) -> str:
    if metres >= 1e9:
        return f"{metres / 1e9:,.1f} Gm"  # gigametres, as on the ship's own display
    if metres >= 1e6:
        return f"{metres / 1e6:,.1f} Mm"
    if metres >= 1e4:
        return f"{metres / 1e3:,.0f} km"
    return f"{metres:,.0f} m"


def _text(draw, xy, text: str, font, fill, anchor: str = "la", glow=None) -> None:
    if glow is not None:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            draw.text((xy[0] + dx * SCALE, xy[1] + dy * SCALE), text, font=font, fill=glow, anchor=anchor)
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)


def _bar(draw, box, fraction: float, color, muted, segments: int = 0) -> None:
    """A rounded bar. With `segments`, the fill is cut into that many blocks."""
    x0, y0, x1, y1 = box
    radius = (y1 - y0) / 2
    draw.rounded_rectangle(box, radius=radius, fill=_shade(muted, 0.35) + (255,), outline=muted + (255,),
                           width=max(1, SCALE // 2))
    fill_to = x0 + (x1 - x0) * max(0.0, min(1.0, fraction))
    if fill_to - x0 >= radius:
        draw.rounded_rectangle([x0, y0, fill_to, y1], radius=radius, fill=color + (255,))
    if segments:
        step = (x1 - x0) / segments
        for index in range(1, segments):
            x = x0 + step * index
            draw.line([(x, y0), (x, y1)], fill=(0, 0, 0, 120), width=max(1, SCALE // 2))


def _health_color(fraction: float, accent):
    return RED if fraction < 0.25 else (AMBER if fraction < 0.5 else accent)


def _bars(draw, top: float, shields: dict, health, text, label, muted, accent) -> None:
    """Shields on the left, hull on the right, each with its reading."""
    columns = []
    if shields.get("sent"):
        columns.append(("SHIELDS", ratio(shields.get("level")), accent, [ratio(f) for f in shields.get("faces") or []]))
    if health is not None:
        columns.append(("HULL", ratio(health), GREEN, []))
    gap = 12 * SCALE
    width = (WIDTH * SCALE - gap * (len(columns) - 1) - 12 * SCALE) / len(columns)
    for index, (name, value, color, faces) in enumerate(columns):
        x = 6 * SCALE + index * (width + gap)
        color = _health_color(value, color)
        _text(draw, (x, top), name + (" DOWN" if name == "SHIELDS" and value <= 0.0 else ""),
              _font(12, bold=True), (RED if value < 0.25 else text) + (255,), glow=(0, 0, 0, 150))
        _text(draw, (x + width, top), f"{value * 100:.0f}%", _font(13, bold=True),
              (RED if value < 0.25 else (255, 255, 255)) + (255,), anchor="ra", glow=(0, 0, 0, 150))
        bar_top = top + 18 * SCALE
        _bar(draw, [x, bar_top, x + width, bar_top + 10 * SCALE], value, color, muted)
        if len(faces) > 1:  # one small block per shield face, under the bar
            face_gap = 2 * SCALE
            face_width = (width - face_gap * (len(faces) - 1)) / len(faces)
            for face_index, face in enumerate(faces):
                fx = x + face_index * (face_width + face_gap)
                fy = bar_top + 12 * SCALE
                tone = _health_color(face, accent)
                draw.rectangle([fx, fy, fx + face_width, fy + 3 * SCALE], fill=_shade(muted, 0.35) + (255,))
                if face > 0:
                    draw.rectangle([fx, fy, fx + face_width * face, fy + 3 * SCALE], fill=tone + (255,))


def _chevron_bar(draw, box, fraction: float, color, muted, frame: int) -> None:
    """The spool bar: slanted blocks that fill from the left, the newest one
    white hot, and a bright sweep running through the filled part."""
    x0, y0, x1, y1 = box
    count, slant = 26, (y1 - y0) * 0.55
    step = (x1 - x0) / count
    lit = fraction * count
    sweep = (frame * 3) % (count + 6) - 3
    for index in range(count):
        left = x0 + index * step
        shape = [(left + slant, y0), (left + step - 2 * SCALE + slant, y0), (left + step - 2 * SCALE, y1), (left, y1)]
        if index + 1 <= lit:
            tone = color
            distance = abs(index - sweep)
            if distance < 3:
                tone = tuple(int(c + (255 - c) * (1 - distance / 3) * 0.75) for c in color)
            draw.polygon(shape, fill=tone + (255,))
        elif index < lit:  # the block being filled right now
            part = lit - index
            hot = tuple(int(c + (255 - c) * 0.85) for c in color) if frame % 2 else color
            draw.polygon(shape, fill=_shade(muted, 0.35) + (255,))
            draw.polygon([shape[0], (shape[0][0] + (shape[1][0] - shape[0][0]) * part, y0),
                          (shape[3][0] + (shape[2][0] - shape[3][0]) * part, y1), shape[3]], fill=hot + (255,))
        else:
            draw.polygon(shape, fill=_shade(muted, 0.35) + (255,), outline=_shade(muted, 0.7) + (255,))


def _warp(image, draw, box, frame: int) -> None:
    """The jump: streaks flying out of a bright point, rings rushing outward,
    and colours that change with every frame."""
    from PIL import Image, ImageDraw

    x0, y0, x1, y1 = (int(v) for v in box)
    width, height = x1 - x0, y1 - y0
    layer = Image.new("RGBA", (width, height), (4, 6, 22, 255))
    pen = ImageDraw.Draw(layer)
    rng = random.Random(frame * 104729)
    centre = (width * (0.5 + 0.04 * math.sin(frame * 0.9)), height * (0.5 + 0.08 * math.cos(frame * 1.3)))
    reach = math.hypot(width, height) * 0.6
    for index in range(4):  # rings, each a little further out than last frame
        grow = ((frame * 0.23 + index / 4) % 1.0) ** 1.6
        rx, ry = reach * grow, reach * grow * 0.55
        tone = WARP[(index + frame) % 3]
        alpha = int(200 * (1 - grow))
        pen.ellipse([centre[0] - rx, centre[1] - ry, centre[0] + rx, centre[1] + ry],
                    outline=tone + (alpha,), width=max(1, int(SCALE * (0.6 + 1.6 * grow))))
    for _ in range(170):  # streaks
        angle = rng.uniform(0, math.tau)
        start = rng.uniform(0.03, 0.9) ** 1.4
        length = rng.uniform(0.08, 0.55) * (0.4 + start)
        tone = WARP[rng.randrange(len(WARP))]
        a = (centre[0] + math.cos(angle) * reach * start, centre[1] + math.sin(angle) * reach * start * 0.7)
        b = (centre[0] + math.cos(angle) * reach * (start + length),
             centre[1] + math.sin(angle) * reach * (start + length) * 0.7)
        pen.line([a, b], fill=tone + (rng.randrange(150, 255),), width=max(1, int(SCALE * rng.uniform(0.5, 2.0))))
    for size, alpha in ((26, 40), (17, 80), (10, 150), (5, 255)):  # the point everything flies out of
        r = size * SCALE * (0.8 + 0.2 * math.sin(frame * 1.7))
        pen.ellipse([centre[0] - r, centre[1] - r * 0.6, centre[0] + r, centre[1] + r * 0.6], fill=(225, 245, 255, alpha))
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, height - 1], radius=9 * SCALE, fill=255)
    image.paste(layer, (x0, y0), mask)
    edge = WARP[frame % 3]
    draw.rounded_rectangle(box, radius=9 * SCALE, outline=edge + (255,), width=max(1, int(1.5 * SCALE)))


def _quantum(image, draw, top: float, phase: tuple[str, float], quantum: dict, frame: int,
             text, label, muted, accent) -> None:
    kind, progress = phase
    left, right = 6 * SCALE, (WIDTH - 6) * SCALE
    box = [left, top, right, top + (QUANTUM_ROW - 6) * SCALE]
    destination = str(quantum.get("destination") or "")[:28]
    if kind == "travel":
        _warp(image, draw, box, frame)
        middle = (left + right) / 2
        _text(draw, (middle, top + 15 * SCALE), "Q U A N T U M", _font(15, bold=True), (255, 255, 255, 255),
              anchor="mm", glow=(10, 10, 40, 230))
        parts = [destination] if destination else []
        if quantum.get("eta_seconds") is not None:
            parts.append(_clock(quantum["eta_seconds"]))
        if quantum.get("remaining_distance_m") is not None:
            parts.append(_far(quantum["remaining_distance_m"]))
        if parts:
            _text(draw, (middle, top + 40 * SCALE), "  \u00b7  ".join(parts), _font(11, bold=True),
                  (255, 255, 255, 255), anchor="mm", glow=(10, 10, 40, 230))
        return
    draw.rounded_rectangle(box, radius=9 * SCALE, fill=(8, 12, 24, 190), outline=muted + (255,),
                           width=max(1, SCALE // 2))
    title_at, value_at = (left + 9 * SCALE, top + 6 * SCALE), (right - 9 * SCALE, top + 5 * SCALE)
    foot_at = (left + 9 * SCALE, top + 45 * SCALE)
    bar = [left + 9 * SCALE, top + 25 * SCALE, right - 9 * SCALE, top + 39 * SCALE]
    if kind in ("spooling", "calibrating", "ready"):
        # Two half-height bars, one above the other: the drive spooling up and the calibration on the
        # destination run at their own speeds, so each gets its own bar.
        ready = kind == "ready"
        spool = 1.0 if kind != "spooling" else progress
        calibration = 1.0 if ready else ratio(quantum.get("calibration"))
        pulse = 0.72 + 0.28 * math.sin(frame * 1.6)
        tone = tuple(int(c * pulse + 255 * (1 - pulse) * 0.5) for c in GREEN)
        if ready:
            draw.rounded_rectangle(box, radius=9 * SCALE, outline=tone + (255,), width=max(1, int((1 + pulse) * SCALE)))
            _text(draw, title_at, "QUANTUM DRIVE", _font(9, bold=True), label + (255,))
            _text(draw, (right - 9 * SCALE, top + 3 * SCALE), "READY", _font(12, bold=True), tone + (255,),
                  anchor="ra", glow=(0, 40, 14, 200))
        else:
            dots = "." * (1 + frame % 3)
            word = "SPOOLING" if kind == "spooling" else ("CALIBRATING" if calibration > 0.0 else "SPOOLED")
            _text(draw, title_at, f"QUANTUM DRIVE  \u00b7  {word}{dots}", _font(9, bold=True),
                  (label if kind == "spooling" else AMBER) + (255,))
        name_x, bar_x0, bar_x1 = left + 9 * SCALE, left + 50 * SCALE, right - 42 * SCALE
        for row, (name, value, color) in enumerate((("SPOOL", spool, accent), ("CALIB", calibration, AMBER))):
            y = top + (21 + row * 12) * SCALE
            full = value >= SPOOLED_AT
            color = _shade(GREEN, 0.55 + 0.45 * pulse) if ready else (GREEN if full else color)
            _text(draw, (name_x, y + 4 * SCALE), name, _font(8.5, bold=True), text + (255,), anchor="lm")
            _chevron_bar(draw, [bar_x0, y, bar_x1, y + 8 * SCALE], value, color, muted, frame + row * 5)
            _text(draw, (right - 9 * SCALE, y + 4 * SCALE), "FULL" if full else f"{value * 100:.0f}%",
                  _font(9.5, bold=True), (GREEN if full else text) + (255,), anchor="rm")
        if destination:
            _text(draw, foot_at, f"\u2192 {destination}", _font(7.5), label + (255,))
    else:  # cooldown
        _text(draw, title_at, "QUANTUM DRIVE  \u00b7  COOLING DOWN", _font(9, bold=True), _shade(label, 0.8) + (255,))
        _bar(draw, bar, 0.0, muted, muted, segments=26)


def strip(
    shields: dict | None = None,
    health=None,
    quantum: dict | None = None,
    master_mode: dict | None = None,
    frame: int = 0,
    text_color: str | None = None,
    accent_color: str | None = None,
):
    """The strip as a PIL image on a see-through background, or None when the
    game sent nothing to draw."""
    from PIL import Image, ImageDraw

    shields = shields or {}
    phase = quantum_phase(quantum, master_mode)
    with_bars = bool(shields.get("sent")) or health is not None
    if not with_bars and phase is None:
        return None
    text = _rgb(text_color, (240, 240, 240))
    accent = _rgb(accent_color, (0, 170, 255))
    muted, label = _shade(text, 0.5), _shade(text, 0.86)
    height = (BAR_ROW if with_bars else 0) + (QUANTUM_ROW if phase else 0)
    image = Image.new("RGBA", (WIDTH * SCALE, height * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if with_bars:
        _bars(draw, 1 * SCALE, shields, health, text, label, muted, accent)
    if phase:
        _quantum(image, draw, ((BAR_ROW if with_bars else 0) + 3) * SCALE, phase, quantum or {}, frame,
                 text, label, muted, accent)
    return image.resize((WIDTH, height), Image.LANCZOS)


def strip_uri(**values) -> str | None:
    """The strip as a `data:` URI for a Markdown image, or None."""
    image = strip(**values)
    if image is None:
        return None
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=1)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
