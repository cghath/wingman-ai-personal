"""Draws the console's instrument cluster: three round dials of the same size
with needles, for speed, hydrogen fuel and boost. The last fifth of the boost
dial burns when the reserves get that low.

Returned as a PNG data URI that goes straight into the HUD panel's Markdown,
so nothing is written to disk. No Wingman imports.
"""

import base64
import io
import math
import random

SIZE = (348, 146)
SCALE = 3  # drawn larger and shrunk, for smooth edges
RADIUS = 47
CENTERS = ((58, 60), (174, 60), (290, 60))
START, SWEEP = 135.0, 270.0  # from bottom left, clockwise, to bottom right
RED = (255, 84, 84)
BOOST = (255, 154, 60)
FLAME = ((255, 70, 24), (255, 150, 36), (255, 228, 120))  # outside to core
FIRE_ZONE = 0.2

_fonts: dict = {}


def _font(size: float, bold: bool = False):
    from PIL import ImageFont

    key = (size, bold)
    if key not in _fonts:
        font = None
        for name in (("segoeuib.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "DejaVuSans.ttf")):
            try:
                font = ImageFont.truetype(name, int(size * SCALE))
                break
            except OSError:
                continue
        _fonts[key] = font or ImageFont.load_default()
    return _fonts[key]


def _rgb(color, default: tuple[int, int, int]) -> tuple[int, int, int]:
    """'#00aaff' -> (0, 170, 255)."""
    try:
        text = str(color).lstrip("#")
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except (TypeError, ValueError, IndexError):
        return default


def _shade(color, factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(c * factor))) for c in color[:3])


def _point(center, radius: float, degrees: float) -> tuple[float, float]:
    """A point on a circle; 0 degrees is 3 o'clock, clockwise like PIL's arcs."""
    angle = math.radians(degrees)
    return center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)


def _angle(fraction: float) -> float:
    return START + SWEEP * max(0.0, min(1.0, float(fraction)))


def _arc(draw, center, radius: float, start: float, end: float, color, width: float) -> None:
    if end <= start:
        return
    box = [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius]
    draw.arc(box, start, end, fill=color, width=max(1, int(width * SCALE)))


def _face(draw, center, radius: float, text) -> None:
    """The dial's body: a dark face inside a thin bright bezel."""
    outer = radius + 5 * SCALE
    draw.ellipse(
        [center[0] - outer, center[1] - outer, center[0] + outer, center[1] + outer],
        fill=(8, 10, 16, 150), outline=_shade(text, 0.55) + (255,), width=SCALE,
    )  # fmt: skip
    inner = radius + 3 * SCALE
    draw.ellipse(
        [center[0] - inner, center[1] - inner, center[0] + inner, center[1] + inner],
        outline=_shade(text, 0.2) + (255,), width=SCALE,
    )  # fmt: skip


def _ticks(draw, center, radius: float, count: int, major_every: int, text, muted) -> None:
    for index in range(count + 1):
        angle = _angle(index / count)
        major = index % major_every == 0
        outer = _point(center, radius - 3.5 * SCALE, angle)
        inner = _point(center, radius - (9 if major else 6.5) * SCALE, angle)
        draw.line([inner, outer], fill=text if major else muted, width=int((1.4 if major else 0.8) * SCALE))


def _needle(draw, center, length: float, degrees: float, color) -> None:
    """Tapered, with a short counterweight and a ringed hub."""
    tip = _point(center, length, degrees)
    tail = _point(center, length * 0.2, degrees + 180)
    left = _point(center, 2.2 * SCALE, degrees + 90)
    right = _point(center, 2.2 * SCALE, degrees - 90)
    draw.polygon([tip, left, tail, right], fill=color)
    hub = 4.2 * SCALE
    draw.ellipse([center[0] - hub, center[1] - hub, center[0] + hub, center[1] + hub],
                 fill=(14, 16, 24, 255), outline=color, width=int(1.3 * SCALE))  # fmt: skip


def _labels(draw, center, value: str, value_color, caption: str, caption_color,
            unit: str = "", unit_color=None) -> None:  # fmt: skip
    """The reading inside the dial (with its unit under it) and the dial's name below it."""
    draw.text((center[0], center[1] + 22 * SCALE), value, font=_font(14.5, bold=True), fill=value_color, anchor="mm")
    if unit:
        draw.text((center[0], center[1] + 34.5 * SCALE), unit, font=_font(8.5, bold=True), fill=unit_color, anchor="mm")
    draw.text((center[0], center[1] + 72 * SCALE), caption, font=_font(13, bold=True), fill=caption_color, anchor="mm")


def _scale_text(draw, center, radius: float, marks: dict[float, str], muted) -> None:
    for fraction, label in marks.items():
        draw.text(_point(center, radius - 16.5 * SCALE, _angle(fraction)), label, font=_font(9.5, bold=True), fill=muted, anchor="mm")


def _gauge(draw, center, fraction: float, color, text, muted, label, ticks: int, major_every: int,
           marks: dict[float, str], red_from: float | None = None, red_to: float | None = None) -> None:  # fmt: skip
    radius = RADIUS * SCALE
    fraction = max(0.0, min(1.0, float(fraction)))
    _face(draw, center, radius, text)
    _arc(draw, center, radius, START, START + SWEEP, _shade(text, 0.26), 3)
    if red_from is not None:
        _arc(draw, center, radius, _angle(red_from), _angle(red_to), _shade(RED, 0.55), 3)
    # A soft wider arc under the bright one reads as a glow.
    _arc(draw, center, radius + SCALE, START, _angle(fraction), _shade(color, 0.45), 5)
    _arc(draw, center, radius, START, _angle(fraction), color, 3)
    _ticks(draw, center, radius, ticks, major_every, text, muted)
    _scale_text(draw, center, radius, marks, label)
    _needle(draw, center, radius - 9 * SCALE, _angle(fraction), color)


def _tongue(base, height: float, width: float, lean: float, sway: float, phase: float) -> list:
    """The outline of one flame: wide near its foot, drawn to a point, bent
    by `lean` and wavering with `sway` on the way up."""
    steps = 12
    left, right = [], []
    for step in range(steps + 1):
        t = step / steps
        # Fat low down, a long taper to the tip.
        half = width * (math.sin(math.pi * min(1.0, t * 1.15)) ** 0.7) * (1.0 - t) ** 0.55 + width * 0.12 * (1 - t)
        x = base[0] + lean * height * t ** 1.4 + sway * width * math.sin(t * math.pi * 2.2 + phase) * t
        y = base[1] - height * t
        left.append((x - half, y))
        right.append((x + half, y))
    return left + right[::-1]


def _flames(image, center, frame: int, strength: float):
    """Fire on the first fifth of the dial, composited onto `image`: a glow,
    tongues of several sizes in four colours from deep red to a white-hot
    core, and sparks with tails. Every frame draws them differently, so they
    flicker. `strength` 0..1 makes the fire taller. Returns the new image."""
    from PIL import Image, ImageDraw, ImageFilter

    radius = RADIUS * SCALE
    rng = random.Random(frame * 7919)
    colors = ((200, 30, 12), FLAME[0], FLAME[1], FLAME[2], (255, 250, 225))
    # Only the strip the fire can reach is worked on: blurring the whole
    # cluster four times a second would cost several times as much.
    whole, origin = image, (max(0, int(center[0] - radius - 34 * SCALE)), 0)
    box = (origin[0], 0, min(image.width, int(center[0] - radius * 0.2)), min(image.height, int(center[1] + radius)))
    image = whole.crop(box)
    center = (center[0] - origin[0], center[1])
    layers = [Image.new("RGBA", image.size, (0, 0, 0, 0)) for _ in colors]
    pens = [ImageDraw.Draw(layer) for layer in layers]

    # Embers on the arc itself.
    for pen, color, width in ((pens[1], colors[1], 5.5), (pens[2], colors[2], 3.5), (pens[3], colors[3], 1.6)):
        _arc(pen, center, radius + 1.5 * SCALE, START - 2, _angle(FIRE_ZONE) + 2, color + (255,), width)

    tongues = []
    for index in range(7):  # the main fire
        position = (index + 0.5 + rng.uniform(-0.35, 0.35)) / 7 * FIRE_ZONE
        tongues.append((position, rng.uniform(0.75, 1.25), 1.0))
    for _ in range(6):  # small flames between them
        tongues.append((rng.uniform(0.0, FIRE_ZONE), rng.uniform(0.3, 0.55), 0.6))
    for position, size, girth in sorted(tongues, key=lambda tongue: -tongue[1]):
        base = _point(center, radius + 1.5 * SCALE, _angle(position))
        outward = (base[0] - center[0]) / radius  # -1 on the dial's left side
        height = (13 + 12 * strength) * SCALE * size
        width = 4.4 * SCALE * girth * (0.8 + 0.4 * size)
        lean = outward * 0.42 + rng.uniform(-0.22, 0.22)
        sway, phase = rng.uniform(0.25, 0.6), rng.uniform(0, math.tau)
        for depth, pen in enumerate(pens):
            shrink = 1.0 - depth * 0.19
            foot = (base[0] + outward * depth * 0.5 * SCALE, base[1] + depth * 0.4 * SCALE)
            pen.polygon(
                _tongue(foot, height * shrink, width * shrink, lean, sway, phase),
                fill=colors[depth] + (255,),
            )

    # Sparks thrown up and away, each with a short tail.
    for _ in range(7):
        start = _point(center, radius + rng.uniform(6, 16) * SCALE, _angle(rng.uniform(0, FIRE_ZONE)))
        rise = rng.uniform(8, 26 + 14 * strength) * SCALE
        drift = rng.uniform(-5, 2) * SCALE
        head = (start[0] + drift, start[1] - rise)
        tail = (head[0] - drift * 0.25, head[1] + rng.uniform(2.5, 5) * SCALE)
        pens[2].line([tail, head], fill=colors[2] + (255,), width=max(1, int(0.9 * SCALE)))
        size = rng.uniform(0.7, 1.3) * SCALE
        pens[3].ellipse([head[0] - size, head[1] - size, head[0] + size, head[1] + size], fill=colors[3] + (255,))

    # A soft halo from the two outer colours, then the fire itself on top.
    glow = Image.alpha_composite(layers[0], layers[1]).filter(ImageFilter.GaussianBlur(4.5 * SCALE))
    glow.putalpha(glow.getchannel("A").point(lambda alpha: int(alpha * 0.75)))
    image = Image.alpha_composite(image, glow)
    for depth, layer in enumerate(layers):
        if depth < 2:  # the outer colours get slightly soft edges
            layer = layer.filter(ImageFilter.GaussianBlur(0.6 * SCALE))
        image = Image.alpha_composite(image, layer)
    whole.paste(image, box[:2])
    return whole


def cluster(
    speed: float,
    max_speed: float = 1400.0,
    trend: int = 0,
    fuel: float = 0.0,
    boost: float = 0.0,
    boosting: bool = False,
    boost_low: bool = False,
    frame: int = 0,
    text_color: str | None = None,
    accent_color: str | None = None,
):
    """The instrument cluster as a PIL image on a see-through background."""
    from PIL import Image, ImageDraw

    text = _rgb(text_color, (240, 240, 240))
    accent = _rgb(accent_color, (0, 170, 255))
    muted = _shade(text, 0.5)
    label = _shade(text, 0.86)  # scale numbers and dial names: nearly as bright as the readings
    image = Image.new("RGBA", (SIZE[0] * SCALE, SIZE[1] * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    centers = [(x * SCALE, y * SCALE) for x, y in CENTERS]

    # Speed: a tick every 100 m/s, a number every 400, the top tenth marked red.
    speed, max_speed = max(0.0, float(speed)), max(1.0, float(max_speed))
    speed_color = BOOST if boosting else accent
    hundreds = max(2, int(round(max_speed / 100)))
    marks = {value / max_speed: f"{value / 100:.0f}" for value in range(400, int(max_speed), 400)}  # hundreds, as on a rev counter: 4 is 400 m/s
    _gauge(draw, centers[0], speed / max_speed, speed_color, text, muted, label, hundreds, 2, marks, 0.9, 1.0)
    arrows = {2: " ▲▲", 1: " ▲", -1: " ▼", -2: " ▼▼"}.get(trend, "")
    _labels(draw, centers[0], f"{speed:.0f}", speed_color if (trend or boosting) else text,
            f"SPEED{arrows}", speed_color if trend else label, "m/s", label)  # fmt: skip

    # Hydrogen: E to F like a car's fuel gauge, the last quarter red.
    fuel = max(0.0, min(1.0, float(fuel)))
    fuel_low = fuel < 0.25
    _gauge(draw, centers[1], fuel, RED if fuel_low else accent, text, muted, label, 8, 2,
           {0.04: "E", 0.96: "F"}, 0.0, 0.25)  # fmt: skip
    _labels(draw, centers[1], f"{fuel * 100:.0f}%", RED if fuel_low else text,
            "FUEL LOW" if fuel_low else "FUEL", RED if fuel_low else label, "H2", label)  # fmt: skip

    # Boost: the last fifth is the fire zone, and it burns once the reserves are in it.
    boost = max(0.0, min(1.0, float(boost)))
    burning = boost <= FIRE_ZONE
    boost_color = BOOST if (boosting or burning) else accent
    if boosting and frame % 2:
        boost_color = _shade(boost_color, 0.8)  # a pulse, frame by frame
    _gauge(draw, centers[2], boost, boost_color, text, muted, label, 10, 5, {}, 0.0, FIRE_ZONE)
    _arc(draw, centers[2], RADIUS * SCALE, START, _angle(FIRE_ZONE), FLAME[0] if burning else _shade(FLAME[0], 0.6), 3)
    if burning:
        image = _flames(image, centers[2], frame, 1.0 - boost / FIRE_ZONE)
        draw = ImageDraw.Draw(image)
        _needle(draw, centers[2], (RADIUS - 9) * SCALE, _angle(boost), FLAME[1])
    _labels(draw, centers[2], f"{boost * 100:.0f}%", FLAME[1] if burning else (boost_color if boosting else text),
            "BOOST »" if boosting else "BOOST", FLAME[1] if burning else (boost_color if boosting else label))  # fmt: skip
    return image.resize(SIZE, Image.LANCZOS)


def cluster_uri(**values) -> str:
    """The cluster as a `data:` URI for a Markdown image."""
    buffer = io.BytesIO()
    # Lightly compressed: packing it tightly would take longer than drawing it.
    cluster(**values).save(buffer, format="PNG", compress_level=1)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
