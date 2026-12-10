"""A cartoon pilot's face for the background of the boost dial. Its mood
follows the boost reserves: grinning with a full tank, then calm, worried,
gritting its teeth, and finally screaming with its hair on fire.

An original drawing made of simple shapes, in the spirit of the status faces
of old shooters. No Wingman imports.
"""

import math
import random

MOODS = 5  # 0 grinning ... 4 screaming

SKIN = ((236, 186, 146), (232, 180, 140), (228, 170, 132), (226, 150, 120), (222, 124, 104))
HAIR = (74, 50, 34)
WHITE = (245, 245, 240)
DARK = (34, 24, 22)
SWEAT = (140, 205, 255)
BRUISE = (150, 96, 150)
SOOT = (60, 52, 50)
FIRE = ((255, 70, 24), (255, 150, 36), (255, 228, 120))


def mood_for(boost: float) -> int:
    """0 with more than four fifths of the boost left, 4 with less than one."""
    boost = max(0.0, min(1.0, float(boost)))
    return min(MOODS - 1, int((1.0 - boost) * MOODS))


def _ellipse(draw, cx, cy, rx, ry, fill, outline=None, width=1) -> None:
    draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=outline, width=width)


def _dim(color, factor: float = 0.78) -> tuple:
    """Pulled towards the dark dial face: the face is a background."""
    return tuple(int(c * factor) for c in color[:3]) + (255,)


def draw_pilot(draw, center, radius: float, mood: int, frame: int = 0) -> None:
    """Draw the face. `center` and `radius` are the head's, in pixels of the
    image being drawn; `frame` makes it glance around and flicker."""
    mood = max(0, min(MOODS - 1, int(mood)))
    cx, cy, r = center[0], center[1], float(radius)
    line = max(1, int(r * 0.09))
    rng = random.Random(frame * 131 + mood)
    skin = _dim(SKIN[mood])
    shadow = _dim(SKIN[mood], 0.62)

    # Neck and shoulders of a flight suit, then ears, head and jaw.
    draw.rectangle([cx - r * 0.34, cy + r * 0.7, cx + r * 0.34, cy + r * 1.12], fill=shadow)
    draw.pieslice([cx - r * 1.2, cy + r * 0.95, cx + r * 1.2, cy + r * 2.2], 180, 360, fill=_dim((70, 84, 104)))
    for side in (-1, 1):
        _ellipse(draw, cx + side * r * 0.98, cy + r * 0.05, r * 0.16, r * 0.24, shadow)
    _ellipse(draw, cx, cy, r, r * 1.08, skin)
    draw.rounded_rectangle([cx - r * 0.78, cy + r * 0.1, cx + r * 0.78, cy + r * 1.1], radius=r * 0.42, fill=skin)

    # Hair: a short crop. Singed and smoking at the end.
    hair = _dim(HAIR if mood < 4 else SOOT)
    draw.pieslice([cx - r * 1.02, cy - r * 1.16, cx + r * 1.02, cy + r * 0.5], 180, 360, fill=hair)
    draw.rectangle([cx - r * 0.86, cy - r * 0.42, cx + r * 0.86, cy - r * 0.28], fill=skin)
    _ellipse(draw, cx, cy - r * 0.2, r * 0.86, r * 0.3, skin)

    # Eyes. Every so often the pilot glances left or right.
    glance = (0, 0, -1, 0, 0, 1)[(frame // 5) % 6] if mood < 4 else rng.choice((-1, 0, 1))
    eye_y = cy - r * 0.08
    eye_rx = r * (0.2, 0.2, 0.2, 0.17, 0.26)[mood]
    eye_ry = r * (0.17, 0.16, 0.19, 0.1, 0.27)[mood]
    pupil = r * (0.085, 0.085, 0.085, 0.07, 0.05)[mood]
    for side in (-1, 1):
        ex = cx + side * r * 0.4
        _ellipse(draw, ex, eye_y, eye_rx, eye_ry, _dim(WHITE, 0.9))
        _ellipse(draw, ex + glance * eye_rx * 0.45, eye_y, pupil, pupil, DARK + (255,))
        if mood == 3:  # squinting with effort
            draw.line([ex - eye_rx, eye_y - eye_ry, ex + eye_rx, eye_y - eye_ry * 0.4 * side], fill=shadow, width=line)

    # Brows: relaxed, level, worried (inner ends up), angry (inner ends down), shot up.
    lift = (-0.02, 0.0, -0.1, 0.12, -0.2)[mood]
    for side in (-1, 1):
        inner = (cx + side * r * 0.18, eye_y - r * 0.33 + r * lift)
        outer = (cx + side * r * 0.66, eye_y - r * 0.33 - r * lift * 0.6 - (r * 0.12 if mood == 4 else 0))
        draw.line([inner, outer], fill=_dim(HAIR, 0.9), width=line + 1)

    # Nose.
    draw.line([cx, cy + r * 0.1, cx - r * 0.08, cy + r * 0.34, cx + r * 0.08, cy + r * 0.36], fill=shadow, width=line)

    # Mouth.
    mouth_y = cy + r * 0.64
    if mood == 0:  # a wide grin with teeth
        draw.chord([cx - r * 0.5, mouth_y - r * 0.42, cx + r * 0.5, mouth_y + r * 0.26], 0, 180, fill=_dim(WHITE, 0.92),
                   outline=DARK + (255,), width=line)  # fmt: skip
        draw.line([cx - r * 0.44, mouth_y - r * 0.08, cx + r * 0.44, mouth_y - r * 0.08], fill=DARK + (255,), width=line)
    elif mood == 1:  # a small smile
        draw.arc([cx - r * 0.38, mouth_y - r * 0.3, cx + r * 0.38, mouth_y + r * 0.12], 20, 160, fill=DARK + (255,), width=line + 1)
    elif mood == 2:  # a flat, uneasy line
        draw.line([cx - r * 0.3, mouth_y, cx + r * 0.1, mouth_y + r * 0.03, cx + r * 0.32, mouth_y - r * 0.05],
                  fill=DARK + (255,), width=line + 1)  # fmt: skip
    elif mood == 3:  # gritted teeth
        box = [cx - r * 0.42, mouth_y - r * 0.14, cx + r * 0.42, mouth_y + r * 0.14]
        draw.rounded_rectangle(box, radius=r * 0.07, fill=_dim(WHITE, 0.92), outline=DARK + (255,), width=line)
        draw.line([box[0], mouth_y, box[2], mouth_y], fill=DARK + (255,), width=line)
        for step in range(1, 5):
            x = box[0] + (box[2] - box[0]) * step / 5
            draw.line([x, box[1], x, box[3]], fill=DARK + (255,), width=line)
    else:  # a scream
        _ellipse(draw, cx, mouth_y + r * 0.02, r * 0.3, r * 0.3, DARK + (255,))
        _ellipse(draw, cx, mouth_y + r * 0.16, r * 0.17, r * 0.1, _dim((200, 70, 80)))
        draw.rectangle([cx - r * 0.2, mouth_y - r * 0.26, cx + r * 0.2, mouth_y - r * 0.17], fill=_dim(WHITE, 0.92))

    # What the flight is doing to him.
    if mood >= 2:  # sweat, more of it as it gets worse
        for index in range(mood - 1):
            sx = cx + (r * 0.8 if index % 2 == 0 else -r * 0.76)
            sy = cy - r * 0.3 + index * r * 0.3 + ((frame + index) % 3) * r * 0.06
            draw.polygon([(sx, sy - r * 0.15), (sx - r * 0.08, sy + r * 0.04), (sx + r * 0.08, sy + r * 0.04)], fill=SWEAT + (255,))
            _ellipse(draw, sx, sy + r * 0.04, r * 0.08, r * 0.08, SWEAT + (255,))
    if mood >= 3:  # a bruise on the cheek and a plaster on the brow
        _ellipse(draw, cx + r * 0.52, cy + r * 0.32, r * 0.2, r * 0.14, _dim(BRUISE))
        draw.line([cx - r * 0.62, cy - r * 0.56, cx - r * 0.32, cy - r * 0.44], fill=_dim((235, 215, 190)), width=line * 2)
    if mood == 4:  # soot, and the hair has caught fire
        for _ in range(5):
            _ellipse(draw, cx + rng.uniform(-0.7, 0.7) * r, cy + rng.uniform(-0.1, 0.8) * r,
                     rng.uniform(0.05, 0.12) * r, rng.uniform(0.04, 0.09) * r, _dim(SOOT))  # fmt: skip
        for index in range(6):
            base_x = cx + (index - 2.5) * r * 0.3 + rng.uniform(-0.05, 0.05) * r
            base_y = cy - r * 0.78 - math.cos((index - 2.5) * 0.5) * r * 0.2
            height = r * rng.uniform(0.45, 0.85)
            lean = rng.uniform(-0.18, 0.18) * r
            for layer, color in enumerate(FIRE):
                size = 1.0 - layer * 0.3
                draw.polygon(
                    [(base_x - r * 0.16 * size, base_y), (base_x - r * 0.1 * size, base_y - height * 0.45 * size),
                     (base_x + lean, base_y - height * size), (base_x + r * 0.1 * size, base_y - height * 0.45 * size),
                     (base_x + r * 0.16 * size, base_y)],
                    fill=color + (255,),
                )  # fmt: skip


# --- the user's own face pictures ------------------------------------------------
#
# Instead of the drawn pilot, the dial can show pictures the user put into a
# folder: `face_<row>_<column>.png`. Rows run from healthy (0) to worst, so the
# row follows the boost. Columns are variants of one row: 0 to 2 are used in
# turn while idling (a glance left and right), 7 while boosting and 5 when the
# boost is nearly gone, where they exist. The pictures stay on the user's PC;
# none are part of this repository.

_face_cache: dict = {}


def _face_files(folder: str) -> dict[tuple[int, int], str]:
    import os
    import re

    try:
        stamp = os.path.getmtime(folder)
    except OSError:
        return {}
    cached = _face_cache.get(("files", folder))
    if cached and cached[0] == stamp:
        return cached[1]
    files = {}
    for name in os.listdir(folder):
        match = re.fullmatch(r"face_(\d+)_(\d+)\.png", name.lower())
        if match:
            files[(int(match.group(1)), int(match.group(2)))] = os.path.join(folder, name)
    _face_cache[("files", folder)] = (stamp, files)
    return files


def custom_face(folder: str | None, boost: float, boosting: bool, frame: int, height: int):
    """The user's picture for this moment as an RGBA image `height` pixels
    tall, or None when the folder holds none."""
    if not folder:
        return None
    files = _face_files(folder)
    if not files:
        return None
    from PIL import Image

    rows = sorted({row for row, _ in files})
    boost = max(0.0, min(1.0, float(boost)))
    row = rows[min(len(rows) - 1, int((1.0 - boost) * len(rows)))]
    columns = sorted(column for r, column in files if r == row)
    if boost <= 0.2 and 5 in columns and (frame // 2) % 2 == 0:
        column = 5
    elif boosting and 7 in columns:
        column = 7
    else:
        idle = [c for c in (0, 1, 2) if c in columns] or columns[:1]
        column = idle[(0, 0, 1, 0, 0, 2)[(frame // 5) % 6] % len(idle)]
    key = (files[(row, column)], height)
    if key not in _face_cache:
        picture = Image.open(files[(row, column)]).convert("RGBA")
        width = max(1, round(picture.width * height / picture.height))
        # Tiny pixel art is rounded off before it is enlarged, so it does not turn into big squares.
        while picture.height * 2 <= height:
            picture = _scale2x(picture)
        _face_cache[key] = picture.resize((width, height), Image.LANCZOS)
    return _face_cache[key]


def _scale2x(picture):
    """Doubles a picture the way pixel-art scalers do (Scale2x/EPX): a pixel's
    corner takes a neighbour's colour where two neighbours agree, which turns
    staircases into diagonals instead of bigger squares."""
    import numpy as np
    from PIL import Image

    p = np.asarray(picture.convert("RGBA"))
    padded = np.pad(p, ((1, 1), (1, 1), (0, 0)), mode="edge")
    up, down = padded[:-2, 1:-1], padded[2:, 1:-1]
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]

    def same(a, b):
        return (a == b).all(axis=-1)

    out = np.repeat(np.repeat(p, 2, axis=0), 2, axis=1)
    corners = (
        (0, 0, same(left, up) & ~same(left, down) & ~same(up, right), up),
        (0, 1, same(up, right) & ~same(up, left) & ~same(right, down), right),
        (1, 0, same(down, left) & ~same(down, right) & ~same(left, up), left),
        (1, 1, same(right, down) & ~same(right, up) & ~same(down, left), down),
    )
    for dy, dx, mask, source in corners:
        view = out[dy::2, dx::2]
        view[mask] = source[mask]
    return Image.fromarray(out, "RGBA")
