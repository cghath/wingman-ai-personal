"""Draws the console's instrument cluster: a car-style speedometer with a
needle, and two small needle gauges for hydrogen fuel and boost.

Returned as a PNG data URI that goes straight into the HUD panel's Markdown,
so nothing is written to disk. No Wingman imports.
"""

import base64
import io
import math

SIZE = (348, 196)
SCALE = 2  # drawn larger and shrunk, for smooth edges
RED = (255, 90, 90)
BOOST = (255, 154, 60)

_fonts: dict = {}


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    key = (size, bold)
    if key not in _fonts:
        font = None
        for name in (("segoeuib.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "DejaVuSans.ttf")):
            try:
                font = ImageFont.truetype(name, size * SCALE)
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


def _point(center: tuple[float, float], radius: float, degrees: float) -> tuple[float, float]:
    """A point on a circle; 0 degrees is 3 o'clock, clockwise like PIL's arcs."""
    angle = math.radians(degrees)
    return center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)


def _text(draw, position, text: str, font, fill, anchor: str = "mm") -> None:
    draw.text(position, text, font=font, fill=fill, anchor=anchor)


def _needle(draw, center, length: float, degrees: float, color, width: int) -> None:
    tip = _point(center, length, degrees)
    tail = _point(center, length * 0.16, degrees + 180)
    draw.line([tail, tip], fill=color, width=width * SCALE)
    hub = 5 * SCALE
    draw.ellipse([center[0] - hub, center[1] - hub, center[0] + hub, center[1] + hub], fill=color)


def _arc(draw, center, radius: float, start: float, end: float, color, width: int) -> None:
    if end <= start:
        return
    box = [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius]
    draw.arc(box, start, end, fill=color, width=width * SCALE)


def _speedometer(draw, center, radius, speed, max_speed, trend, text, muted, accent) -> None:
    start, sweep = 135.0, 270.0
    fraction = max(0.0, min(1.0, speed / max_speed)) if max_speed > 0 else 0.0
    _arc(draw, center, radius, start, start + sweep, muted, 5)
    _arc(draw, center, radius, start, start + sweep * fraction, accent, 5)

    major = 200 if max_speed <= 2000 else 500
    steps = int(max_speed // (major / 2))
    for index in range(steps + 1):
        value = index * major / 2
        angle = start + sweep * value / max_speed
        is_major = index % 2 == 0
        outer = _point(center, radius - 5 * SCALE, angle)
        inner = _point(center, radius - (13 if is_major else 9) * SCALE, angle)
        draw.line([inner, outer], fill=text if is_major else muted, width=(2 if is_major else 1) * SCALE)
        if is_major:
            _text(draw, _point(center, radius - 24 * SCALE, angle), f"{value:.0f}", _font(8), muted)

    _needle(draw, center, radius - 16 * SCALE, start + sweep * fraction, accent, 3)
    arrows = {2: "▲▲", 1: "▲", -1: "▼", -2: "▼▼"}.get(trend, "")
    readout = (center[0], center[1] + radius * 0.52)
    _text(draw, readout, f"{speed:.0f}", _font(19, bold=True), accent if trend else text)
    _text(draw, (readout[0], readout[1] + 17 * SCALE), f"m/s {arrows}".strip(), _font(9), accent if trend else muted)


def _small_gauge(draw, center, radius, fraction, label, low, text, muted, accent) -> None:
    """A fuel gauge as in a car: a flat arc from E to F with a needle."""
    start, sweep = 200.0, 140.0
    fraction = max(0.0, min(1.0, float(fraction)))
    color = RED if low else accent
    _arc(draw, center, radius, start, start + sweep, muted, 4)
    _arc(draw, center, radius, start, start + sweep * 0.25, tuple(int(c * 0.6) for c in RED), 4)
    _arc(draw, center, radius, start, start + sweep * fraction, color, 4)
    for mark in (0.0, 0.5, 1.0):
        angle = start + sweep * mark
        draw.line(
            [_point(center, radius - 4 * SCALE, angle), _point(center, radius - 10 * SCALE, angle)],
            fill=text, width=SCALE,
        )  # fmt: skip
    _text(draw, _point(center, radius + 9 * SCALE, start - 4), "E", _font(8), muted)
    _text(draw, _point(center, radius + 9 * SCALE, start + sweep + 4), "F", _font(8), muted)
    _needle(draw, center, radius - 8 * SCALE, start + sweep * fraction, color, 2)
    _text(draw, (center[0], center[1] + 15 * SCALE), label, _font(9, bold=True), RED if low else text)
    _text(draw, (center[0], center[1] + 28 * SCALE), f"{fraction * 100:.0f}%", _font(9), muted)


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
    muted = tuple(int(c * 0.42) for c in text)
    image = Image.new("RGBA", (SIZE[0] * SCALE, SIZE[1] * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    _speedometer(
        draw, (104 * SCALE, 100 * SCALE), 92 * SCALE, max(0.0, float(speed)), float(max_speed), trend,
        text, muted, BOOST if boosting else accent,
    )  # fmt: skip
    _small_gauge(draw, (276 * SCALE, 62 * SCALE), 50 * SCALE, fuel, "H2 FUEL", fuel < 0.25, text, muted, accent)
    # While boosting the label pulses between two shades, frame by frame.
    boost_accent = BOOST if boosting and frame % 2 == 0 else (tuple(int(c * 0.75) for c in BOOST) if boosting else accent)
    _small_gauge(
        draw, (276 * SCALE, 152 * SCALE), 50 * SCALE, boost,
        "BOOST »" if boosting else "BOOST", boost_low and not boosting, text, muted, boost_accent,
    )  # fmt: skip
    return image.resize(SIZE, Image.LANCZOS)


def cluster_uri(**values) -> str:
    """The cluster as a `data:` URI for a Markdown image."""
    buffer = io.BytesIO()
    cluster(**values).save(buffer, format="PNG", optimize=False)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
