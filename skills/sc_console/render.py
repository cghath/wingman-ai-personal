"""Turns the telemetry state into the console's text. No Wingman imports, so
it can be tested with recorded frames."""

import time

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
    lines = ["```stats"]
    lines += [f"{label} | {value}" + (" | accent" if accent else "") for label, value, accent in rows]
    return lines + ["```"]


def _ship(vehicle: dict, weapons: dict | None) -> list[str]:
    instruments = vehicle.get("instruments", {})
    name = " ".join(
        part for part in (vehicle.get("manufacturer"), vehicle.get("class_name", "").split("_", 1)[-1]) if part
    ).replace("_", " ")
    state = "landed" if vehicle.get("landed") else f"gear {vehicle.get('gear', '').replace('_', ' ')}"
    lines = [f"**{name or 'Ship'}** · {state}"]
    fuel = float(instruments.get("hydrogen_fuel", 0.0))
    rows = [
        ("Speed", f"{round(float(instruments.get('speed', 0.0)))} m/s", False),
        # Hydrogen only: the game's stream has a quantum fuel field but leaves it empty.
        ("Hydrogen", _percent(fuel), fuel < 0.25),
        ("Boost", _percent(instruments.get("boost_reserves", 0.0)), bool(instruments.get("boost_critical"))),
    ]
    if instruments.get("quantum_fuel_sent"):
        quantum = float(instruments.get("quantum_fuel", 0.0))
        rows.insert(2, ("Quantum", _percent(quantum), quantum < 0.25))
    altitude = float(instruments.get("radar_altitude", NO_READING))
    if abs(altitude) < NO_READING:
        rows.append(("Altitude", _distance(altitude), False))
    lines += _stats(rows)

    power = vehicle.get("power", {})
    off = [label for key, label in POWER_NAMES if not power.get(key, False)]
    lines.append("Off: " + ", ".join(off) if off else "All systems powered")

    warnings = [
        LIGHT_NAMES.get(light, light)
        for light, value in vehicle.get("lights", {}).items()
        if str(value).startswith(("minor", "major"))
    ]
    if warnings:
        lines.append("**Warning lights:** " + ", ".join(warnings))
    counts = (weapons or {}).get("countermeasures")
    if counts:
        lines.append(f"Decoys {counts.get('decoy', 0)} · Noise {counts.get('noise', 0)}")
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
) -> str:
    """The console panel as HUD Markdown. `state` is sc_telemetry's state (None
    while nothing comes), `log_state` the game log's, `events` the newest
    telemetry events first, `waiting` what to show without telemetry."""
    lines: list[str] = []
    place = " · ".join(
        str(value) for value in ((log_state or {}).get("location_name"), (log_state or {}).get("system")) if value
    )
    if place:
        lines.append(place)
    if state is None:
        lines.append(waiting or "No telemetry from the game.")
    else:
        vehicle, player = state.get("vehicle"), state.get("player")
        if vehicle:
            lines += _ship(vehicle, state.get("weapons"))
        elif player:
            lines.append("**On foot**")
        if player:
            lines += _pilot(player)
    now = time.time() if now is None else now
    for event in (events or [])[:3]:
        age = max(0, int(now - float(getattr(event, "time", now))))
        stamp = f"{age}s" if age < 90 else f"{age // 60}m"
        # Event text is data from the game: shown, never interpreted.
        lines.append(f"- {stamp} ago: {str(getattr(event, 'text', '')).strip()[:80]}")
    return "\n".join(lines)
