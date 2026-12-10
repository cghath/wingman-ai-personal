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

from skills.sc_console.pilot_face import custom_face, draw_pilot, mood_for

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


def _pointer(draw, center, radius: float, degrees: float, color) -> None:
    """Instead of a needle from the hub: a wedge at the rim that points at the
    scale and leaves the middle of the dial free."""
    tip = _point(center, radius - 3.5 * SCALE, degrees)
    left = _point(center, radius - 13 * SCALE, degrees - 5.5)
    right = _point(center, radius - 13 * SCALE, degrees + 5.5)
    draw.polygon([tip, left, right], fill=color, outline=(14, 16, 24, 255))


def _labels(draw, center, value: str, value_color, caption: str, caption_color,
            unit: str = "", unit_color=None, over_picture: bool = False) -> None:  # fmt: skip
    """The reading inside the dial (with its unit under it) and the dial's name below it.
    `over_picture`: the reading stands on a picture, so it is larger, lower
    and has a dark edge to stay readable on any colour."""
    if over_picture:
        draw.text((center[0], center[1] + 25 * SCALE), value, font=_font(15.5, bold=True), fill=value_color,
                  anchor="mm", stroke_width=int(2.2 * SCALE), stroke_fill=(10, 12, 18, 255))  # fmt: skip
    else:
        draw.text((center[0], center[1] + 22 * SCALE), value, font=_font(14.5, bold=True), fill=value_color, anchor="mm")
    if unit:
        draw.text((center[0], center[1] + 34.5 * SCALE), unit, font=_font(8.5, bold=True), fill=unit_color, anchor="mm")
    draw.text((center[0], center[1] + 72 * SCALE), caption, font=_font(13, bold=True), fill=caption_color, anchor="mm")


def _scale_text(draw, center, radius: float, marks: dict[float, str], muted) -> None:
    for fraction, label in marks.items():
        draw.text(_point(center, radius - 16.5 * SCALE, _angle(fraction)), label, font=_font(9.5, bold=True), fill=muted, anchor="mm")


def _gauge(draw, center, fraction: float, color, text, muted, label, ticks: int, major_every: int,
           marks: dict[float, str], red_from: float | None = None, red_to: float | None = None,
           background=None, needle: bool = True) -> None:  # fmt: skip
    radius = RADIUS * SCALE
    fraction = max(0.0, min(1.0, float(fraction)))
    _face(draw, center, radius, text)
    if background is not None:
        background()  # a picture on the dial's face, under the scale and the needle
    _arc(draw, center, radius, START, START + SWEEP, _shade(text, 0.26), 3)
    if red_from is not None:
        _arc(draw, center, radius, _angle(red_from), _angle(red_to), _shade(RED, 0.55), 3)
    # A soft wider arc under the bright one reads as a glow.
    _arc(draw, center, radius + SCALE, START, _angle(fraction), _shade(color, 0.45), 5)
    _arc(draw, center, radius, START, _angle(fraction), color, 3)
    _ticks(draw, center, radius, ticks, major_every, text, muted)
    _scale_text(draw, center, radius, marks, label)
    if needle:
        _needle(draw, center, radius - 9 * SCALE, _angle(fraction), color)
    else:
        _pointer(draw, center, radius, _angle(fraction), color)


def _flames(draw, center, frame: int, strength: float) -> None:
    """Fire along the first fifth of the dial: a glow on the arc and a few
    tall tongues that lean and change height with every frame. `strength`
    0..1 makes them taller."""
    radius = RADIUS * SCALE
    rng = random.Random(frame * 7919)
    _arc(draw, center, radius + 2 * SCALE, START, _angle(FIRE_ZONE), FLAME[0] + (255,), 5)
    _arc(draw, center, radius + 1 * SCALE, START, _angle(FIRE_ZONE), FLAME[1] + (255,), 2.5)
    tongues = 5
    for index in range(tongues):
        position = (index + 0.5 + rng.uniform(-0.3, 0.3)) / tongues * FIRE_ZONE
        base = _point(center, radius + 2 * SCALE, _angle(position))
        out_x = (base[0] - center[0]) / radius
        height = (11 + 9 * strength) * SCALE * rng.uniform(0.6, 1.2)
        lean = rng.uniform(-0.3, 0.3)
        for layer, color in enumerate(FLAME):
            size = 1.0 - layer * 0.28
            h, w = height * size, 4.6 * SCALE * size
            # Away from the dial and upward, as fire climbs; the lean is the flicker.
            tip = (base[0] + out_x * h * 0.55 + lean * h * 0.35, base[1] - h * 0.85)
            belly = (base[0] + out_x * h * 0.3, base[1] - h * 0.3)
            draw.polygon(
                [(base[0] - w * 0.8, base[1] + w * 0.5), (belly[0] - w, belly[1]), tip,
                 (belly[0] + w * 0.75, belly[1] - w * 0.2), (base[0] + w * 0.8, base[1] + w * 0.3)],
                fill=color + (255,),
            )  # fmt: skip
    for _ in range(5):  # sparks
        spark = _point(center, radius + rng.uniform(8, 17) * SCALE, _angle(rng.uniform(0, FIRE_ZONE)))
        spark = (spark[0], spark[1] - rng.uniform(6, 20) * SCALE)
        size = rng.uniform(0.6, 1.2) * SCALE
        draw.ellipse([spark[0] - size, spark[1] - size, spark[0] + size, spark[1] + size], fill=FLAME[2] + (255,))


def cluster(
    speed: float,
    max_speed: float = 1400.0,
    trend: int = 0,
    fuel: float = 0.0,
    boost: float = 0.0,
    boosting: bool = False,
    boost_low: bool = False,
    frame: int = 0,
    pilot_face: bool = False,  # the drawn pilot on the boost dial
    faces_dir: str | None = None,  # or the user's own pictures (see pilot_face.custom_face)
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
    # A face fills the inside of the dial, up to the tick marks and not over them.
    inside = (RADIUS - 11) * SCALE
    picture = custom_face(faces_dir, boost, boosting, frame, int(inside * 1.9))
    with_face = pilot_face or picture is not None

    def pilot() -> None:
        head = (centers[2][0], centers[2][1] - 1 * SCALE)
        if picture is not None:  # the user's own pictures come first
            image.alpha_composite(picture, (int(head[0] - picture.width / 2), int(head[1] - picture.height / 2)))
        else:
            draw_pilot(draw, (head[0], head[1] - 4 * SCALE), inside * 0.72, mood_for(boost), frame)

    _gauge(draw, centers[2], boost, boost_color, text, muted, label, 10, 5, {}, 0.0, FIRE_ZONE,
           background=pilot if with_face else None, needle=not with_face)  # fmt: skip
    _arc(draw, centers[2], RADIUS * SCALE, START, _angle(FIRE_ZONE), FLAME[0] if burning else _shade(FLAME[0], 0.6), 3)
    if burning:
        _flames(draw, centers[2], frame, 1.0 - boost / FIRE_ZONE)
        if with_face:
            _pointer(draw, centers[2], RADIUS * SCALE, _angle(boost), FLAME[1])
        else:
            _needle(draw, centers[2], (RADIUS - 9) * SCALE, _angle(boost), FLAME[1])
    # In front of a face the reading is white (orange while boosting or burning) with a dark edge.
    reading = FLAME[2] if burning else (boost_color if boosting else text)
    if with_face and not (burning or boosting):
        reading = (255, 255, 255)
    _labels(draw, centers[2], f"{boost * 100:.0f}%", reading,
            "BOOST \u00bb" if boosting else "BOOST", FLAME[1] if burning else (boost_color if boosting else label),
            over_picture=with_face)  # fmt: skip
    return image.resize(SIZE, Image.LANCZOS)


def cluster_uri(**values) -> str:
    """The cluster as a `data:` URI for a Markdown image."""
    buffer = io.BytesIO()
    # Lightly compressed: packing it tightly would take longer than drawing it.
    cluster(**values).save(buffer, format="PNG", compress_level=1)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
