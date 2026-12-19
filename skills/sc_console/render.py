"""Turns the telemetry state into the console's text. No Wingman imports, so
it can be tested with recorded frames."""

import time

from skills.sc_console.status import quantum_phase, ratio as _ratio

LIGHT_NAMES = {
    "pwr": "power", "wpn": "weapons", "thr": "thrusters", "shld": "shields", "cool": "cooling",
    "qdrv": "quantum drive", "radr": "radar", "prox": "proximity", "hit": "hit", "misl": "missile",
}  # fmt: skip
POWER_NAMES = (
    ("powerplants", "Power"), ("engines", "Engines"), ("shield_generators", "Shields"),
    ("weapons", "Weapons"), ("coolers", "Coolers"), ("life_support", "Life support"),
)  # fmt: skip
# The game sends the largest float for "no reading" (altitude in open space).
NO_READING = 1e30


def _percent(fraction) -> str:
    try:
        return f"{round(max(0.0, min(1.0, float(fraction))) * 100)}%"
    except (TypeError, ValueError):
        return "-"


def _distance(metres: float) -> str:
    return f"{metres / 1000:.1f} km" if abs(metres) >= 1000 else f"{round(metres)} m"


def _stats(rows: list[tuple[str, str, bool]]) -> list[str]:
    """One block: figures side by side. Every entry of the lists built here is
    a block of its own; `render` puts an empty line between them, because the
    HUD runs lines that follow each other directly into one paragraph."""
    lines = ["```stats"]
    lines += [f"{label} | {value}" + (" | accent" if accent else "") for label, value, accent in rows]
    return ["\n".join(lines + ["```"])]


BOOST_COLOR = "#ff9a3c"
_CHEVRONS = ("\u00bb", "\u00bb\u00bb", "\u00bb\u00bb\u00bb", "\u00bb\u00bb\u00bb\u00bb")
_TREND = {2: " \u25b2\u25b2", 1: " \u25b2", 0: "", -1: " \u25bc", -2: " \u25bc\u25bc"}


def speed_trend(samples: list[tuple[float, float]]) -> int:
    """From (time, speed) samples of the last second or so: 2 speeding up
    hard, 1 speeding up, 0 steady, -1 slowing, -2 slowing hard."""
    if len(samples) < 2:
        return 0
    (t0, v0), (t1, v1) = samples[0], samples[-1]
    if t1 - t0 < 0.2:
        return 0
    rate = (v1 - v0) / (t1 - t0)  # metres per second, per second
    steady = max(2.0, 0.02 * max(abs(v0), abs(v1)))
    if abs(rate) < steady:
        return 0
    hard = abs(rate) >= max(25.0, 0.2 * max(abs(v0), abs(v1)))
    return (2 if hard else 1) * (1 if rate > 0 else -1)


def _gauge(label: str, fraction: float, low: bool = False, flowing: int | None = None) -> str:
    """One line of a ```bar block: a gauge from 0 to 100. `flowing` (a frame
    number) draws the filled part as stripes that swap every frame."""
    value = round(max(0.0, min(1.0, float(fraction))) * 100)
    label = f"{label} LOW" if low else label
    if flowing is None or value < 4:
        return f"{label} | {value} {'text' if low else 'accent'}"
    stripes, left, tones = [], value, ("accent", "text")
    index = flowing % 2
    while left > 0:
        width = min(10, left)
        stripes.append(f"{width} {tones[index % 2]}")
        left -= width
        index += 1
    return f"{label} | " + " | ".join(stripes)


def _ship(vehicle: dict, weapons: dict | None, motion: dict | None = None) -> list[str]:
    instruments = vehicle.get("instruments", {})
    motion = motion or {}
    frame = int(motion.get("frame", 0))
    trend = int(motion.get("trend", 0))
    boosting = bool(instruments.get("boost_engaged"))
    name = " ".join(
        part for part in (vehicle.get("manufacturer"), vehicle.get("class_name", "").split("_", 1)[-1]) if part
    ).replace("_", " ")
    name = vehicle.get("display_name") or name
    state = "landed" if vehicle.get("landed") else f"gear {vehicle.get('gear', '').replace('_', ' ')}"
    if boosting:
        # In place of the gear state, so the panel does not jump when it starts.
        state = f"**BOOST {_CHEVRONS[frame % len(_CHEVRONS)]}**"
    lines = [f"**{name or 'Ship'}** \u00b7 {state}"]
    altitude = float(instruments.get("radar_altitude", NO_READING))
    fuel = float(instruments.get("hydrogen_fuel", 0.0))
    quantum = float(instruments.get("quantum_fuel", 0.0)) if instruments.get("quantum_fuel_sent") else None
    dial = motion.get("dial")
    if dial:
        # The instrument cluster (skills/sc_console/dial.py) shows speed,
        # hydrogen and boost; what it has no needle for follows as text.
        lines.append(f"![]({dial})")
        if motion.get("status"):
            # Shields, hull and the quantum drive (skills/sc_console/status.py).
            lines.append(f"![]({motion['status']})")
        extra = []
        if abs(altitude) < NO_READING:
            extra.append(f"Altitude {_distance(altitude)}")
        if quantum is not None:
            extra.append(f"Quantum {_percent(quantum)}")
        if extra:
            lines.append(" \u00b7 ".join(extra))
    else:
        rows = [("Speed", f"{round(float(instruments.get('speed', 0.0)))} m/s{_TREND.get(trend, '')}", trend != 0)]
        if abs(altitude) < NO_READING:
            rows.append(("Altitude", _distance(altitude), False))
        lines += _stats(rows)

        gauges = ["```bar", "max: 100", _gauge("Hydrogen", fuel, low=fuel < 0.25)]
        # Quantum: the game's stream has the field but leaves it empty for now.
        if quantum is not None:
            gauges.append(_gauge("Quantum", quantum, low=quantum < 0.25))
        gauges.append(
            _gauge(
                "Boost",
                instruments.get("boost_reserves", 0.0),
                low=bool(instruments.get("boost_critical")),
                flowing=frame if boosting else None,
            )
        )
        shields = vehicle.get("shields") or {}
        if shields.get("sent"):
            gauges.append(_gauge("Shields", _ratio(shields.get("level")), low=_ratio(shields.get("level")) < 0.25))
        if vehicle.get("health") is not None:
            gauges.append(_gauge("Hull", _ratio(vehicle["health"]), low=_ratio(vehicle["health"]) < 0.25))
        lines.append("\n".join(gauges + ["```"]))
        phase = quantum_phase(vehicle.get("quantum"), vehicle.get("master_mode"))
        if phase:
            words = {"spooling": f"spooling {phase[1] * 100:.0f}%", "calibrating": f"calibrating {phase[1] * 100:.0f}%",
                     "ready": "**READY**", "travel": "**IN QUANTUM**", "cooldown": "cooling down"}[phase[0]]
            target = (vehicle.get("quantum") or {}).get("destination")
            lines.append(f"Quantum drive {words}" + (f" \u00b7 {target}" if target else ""))

    power = vehicle.get("power", {})
    off = [label for key, label in POWER_NAMES if not power.get(key, False)]
    systems = "Off: " + ", ".join(off) if off else "All systems powered"
    counts = (weapons or {}).get("countermeasures")
    if counts:
        # A plain number from normalize, {"count", "burst"} once the handler has counted bursts.
        decoy, noise = (c.get("count", 0) if isinstance(c, dict) else c
                        for c in (counts.get("decoy", 0), counts.get("noise", 0)))
        systems += f" \u00b7 Decoys {decoy} \u00b7 Noise {noise}"
    lines.append(systems)

    warnings = [
        LIGHT_NAMES.get(light, light)
        for light, value in vehicle.get("lights", {}).items()
        if str(value).startswith(("minor", "major"))
    ]
    if warnings:
        lines.append("**Warning lights:** " + ", ".join(warnings))
    return lines


def _pilot(player: dict) -> list[str]:
    rows = [
        (label, _percent(player.get(f"{key}_fraction", 0.0)), float(player.get(f"{key}_fraction", 1.0)) < 0.3)
        for key, label in (("health", "Health"), ("oxygen", "Oxygen"), ("hunger", "Food"), ("thirst", "Water"))
    ]
    lines = _stats(rows)
    balance = player.get("uec_balance")
    if balance:
        lines.append(f"{int(balance):,} aUEC")
    return lines


def render(
    state: dict | None,
    log_state: dict | None = None,
    events: list | None = None,
    waiting: str = "",
    now: float | None = None,
    motion: dict | None = None,
) -> str:
    """The console panel as HUD Markdown. `state` is sc_telemetry's state (None
    while nothing comes), `log_state` the game log's, `events` the newest
    telemetry events first, `waiting` what to show without telemetry, `motion`
    the speed trend (-2 to 2), a frame number for the boost animation and,
    as `dial`, the instrument cluster image that replaces the bars."""
    lines: list[str] = []
    place = " · ".join(
        str(value) for value in ((log_state or {}).get("location_name"), (log_state or {}).get("system")) if value
    )
    # Star Citizen 5.0 sends where the pilot is; that is live, the game log is the last line written.
    location = ((state or {}).get("player") or {}).get("location")
    if location and location.get("names"):
        place = " · ".join(str(name)[:40] for name in location["names"][-3:])
        if location.get("armistice"):
            place += " · armistice"
    crime = int(((state or {}).get("player") or {}).get("crime_stat") or 0)
    if crime:
        place = (place + " · " if place else "") + f"**CrimeStat {crime}**"
    if place:
        lines.append(place)
    if state is None:
        lines.append(waiting or "No telemetry from the game.")
    else:
        vehicle, player = state.get("vehicle"), state.get("player")
        if vehicle:
            lines += _ship(vehicle, state.get("weapons"), motion)
        elif player:
            lines.append("**On foot**")
        if player:
            lines += _pilot(player)
    now = time.time() if now is None else now
    recent = []
    for event in (events or [])[:3]:
        age = max(0, int(now - float(getattr(event, "time", now))))
        stamp = f"{age}s" if age < 90 else f"{age // 60}m"
        # Event text is data from the game: shown, never interpreted.
        recent.append(f"- {stamp} ago: {str(getattr(event, 'text', '')).strip()[:80]}")
    if recent:
        lines.append("\n".join(recent))
    return "\n\n".join(lines)
