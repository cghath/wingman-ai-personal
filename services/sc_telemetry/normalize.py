"""One telemetry frame (protobuf JSON dict, field names as in the schema) -> a plain, complete state dict.

Missing fields read as their defaults (false, 0), because the stream leaves out default values. Values the game never
fills (doors, presets, quantum fuel, manufacturer) are not reported as if they worked. Rules: the field-test report.

Star Citizen 5.0 added shields, hull health, master mode and quantum travel to the ship, location, tracked contract,
crime stat and operator mode to the pilot, and a `game` frame (state, performance, network, server). Each of those
parts carries `sent`, or is None, when the game left it out: a 4.10 game, or a 5.0 one that does not fill it, must
not read as "shields at zero". What the 5.0 values look like in play has not been field-tested yet.
"""
from __future__ import annotations

NO_PLANET_ALTITUDE = 1e30
"""Altitude above this (the game sends 3.4028235e38) means: not inside a planet's frame."""

POWER_FLAGS = ("powerplants", "engines", "weapons", "coolers", "life_support", "gravity_generators", "sensors",
               "shield_generators", "shield_emitters")
LIGHTS = ("pwr", "wpn", "thr", "shld", "cool", "qdrv", "radr", "prox", "hit", "misl")
SETTINGS = ("ifcs_coupled", "ifcs_esp", "ifcs_gravity_compensation", "ifcs_g_safe", "ifcs_cruise_mode",
            "ifcs_speed_limiter", "ifcs_proximity_assist", "ifcs_proximity_assist_landing", "ifcs_stability",
            "ifcs_core", "ifcs_wind_compensation", "ifcs_command_behaviour")
FLAG_SETTINGS = ("ifcs_spacebreak_enables_boost", "advanced_hud_enabled_scm", "advanced_hud_enabled_nav",
                 "advanced_hud_labels", "course_prediction", "ifcs_g_safe_disabled_by_boost",
                 "flight_light_amplification")
MANUFACTURERS = {
    "AEGS": "Aegis", "ANVL": "Anvil", "ARGO": "Argo", "BANU": "Banu", "CNOU": "Consolidated Outland",
    "CRUS": "Crusader", "DRAK": "Drake", "ESPR": "Esperia", "GAMA": "Gatac", "GRIN": "Greycat", "KRIG": "Kruger",
    "MISC": "MISC", "MRAI": "Mirai", "ORIG": "Origin", "RSI": "RSI", "TMBL": "Tumbril", "XIAN": "Aopoa",
    "XNAA": "Aopoa", "VNCL": "Vanduul",
}


def _enum(value: str | int | None, prefix: str) -> str:
    """'ACTOR_LOCOMOTION_STATE_ON_FOOT' -> 'on_foot'; missing -> 'unspecified'. A value a newer game sends but the
    schema does not know arrives as its number: 'unknown_7', so the rest of the frame still counts."""
    if not value:
        return "unspecified"
    if not isinstance(value, str):
        return f"unknown_{value}"
    return value.removeprefix(prefix).lower()


def _gauge(gauge: dict | None) -> tuple[float, float]:
    gauge = gauge or {}
    return float(gauge.get("current", 0.0)), float(gauge.get("max", 0.0))


def _fraction(current: float, maximum: float) -> float:
    return current / maximum if maximum > 0 else 0.0


def _name(location: dict | None) -> str:
    """A LocationName as text: its display name, else its id."""
    location = location or {}
    return str(location.get("display_name") or location.get("id") or "")


def _optional_float(block: dict, key: str) -> float | None:
    return float(block[key]) if key in block else None


def _location(location: dict | None) -> dict | None:
    if location is None:
        return None
    return {
        # In the order the game sends them; which end is the star system is not field-tested.
        "names": [name for name in map(_name, location.get("hierarchy", [])) if name],
        "jurisdiction": _name(location.get("jurisdiction")),
        "armistice": bool(location.get("armistice_zone", False)),
    }


def _contract(contract: dict | None) -> dict | None:
    details = (contract or {}).get("details")
    if details is None:
        return None
    return {
        "id": details.get("contract_id", ""),
        "title": details.get("title", ""),
        "giver": details.get("giver_name", ""),
        "objective": (details.get("current_objective") or {}).get("text", ""),
        "objectives_completed": int(details.get("objectives_completed", 0)),
        "objectives_total": int(details.get("objectives_total", 0)),
        "ends_at_unix_ms": int(details["ends_at_unix_ms"]) if "ends_at_unix_ms" in details else None,
        "revision": int(contract.get("revision", 0)),
    }


def _game(game: dict | None) -> dict | None:
    if game is None:
        return None
    debug = game.get("debug")
    out = {
        "state": _enum(game.get("state"), "GAME_STATE_"),
        "menu_open": bool(game.get("menu_open", False)),
        "mode": game.get("game_mode", ""),
        "performance_sent": debug is not None,
    }
    if debug is not None:
        vram, network, server = debug.get("vram"), debug.get("network"), debug.get("server")
        out |= {
            "fps": float(debug.get("fps", 0.0)),
            "frame_time_ms": float(debug.get("frame_time_ms", 0.0)),
            "main_thread_ms": float(debug.get("main_thread_ms", 0.0)),
            "render_thread_ms": float(debug.get("render_thread_ms", 0.0)),
            "gpu_ms": _optional_float(debug, "gpu_ms"),
            "vram_used_mb": int(vram.get("used_mb", 0)) if vram is not None else None,
            "vram_budget_mb": int(vram.get("budget_mb", 0)) if vram is not None else None,
            "network": None if network is None else {
                "ping_ms": float(network.get("ping_ms", 0.0)),
                "packet_loss_percent": float(network.get("packet_loss_percent", 0.0)),
                "bits_per_second_in": int(network.get("bits_per_second_in", 0)),
                "bits_per_second_out": int(network.get("bits_per_second_out", 0)),
            },
            "server": None if server is None else {
                "fps": float(server.get("fps", 0.0)),
                "min_frame_time_ms": float(server.get("min_frame_time_ms", 0.0)),
                "max_frame_time_ms": float(server.get("max_frame_time_ms", 0.0)),
                "hitch_count": int(server.get("hitch_count", 0)),
            },
            "universe_time_unix_ms": int(debug.get("universe_time_unix_ms", 0)),
            "shard_id": debug.get("shard_id", ""),
            "shard_name": debug.get("shard_name", ""),
        }
    return out


def _player(actor: dict | None) -> dict | None:
    if actor is None:
        return None
    state = actor.get("state", {})
    vitals = actor.get("vitals", {})
    env = actor.get("environment")
    gauges = {}
    for key in ("health", "oxygen", "hunger", "thirst", "body_temperature"):
        current, maximum = _gauge(vitals.get(key))
        gauges[key] = current
        gauges[f"{key}_max"] = maximum
        gauges[f"{key}_fraction"] = _fraction(current, maximum)
    return {
        "locomotion": _enum(state.get("locomotion"), "ACTOR_LOCOMOTION_STATE_"),
        "seat": state.get("seat_name", ""),
        "crew_role": _enum(state.get("crew_role"), "ACTOR_CREW_ROLE_"),
        "uec_balance": int(state.get("uec_balance", 0)),
        **gauges,
        "heart_rate": float(vitals.get("heart_rate", 0.0)),
        "gravity": float(vitals.get("gravity", 0.0)),
        "pressure": float(vitals.get("pressure", 0.0)),
        "intoxication": int(vitals.get("intoxication_level", 0)),
        "environment_known": env is not None,
        "outside_temperature": float((env or {}).get("external_temperature", 0.0)),
        "radiation": float((env or {}).get("ambient_radiation_rate", 0.0)),
        "breathable": bool((env or {}).get("breathable_atmosphere", False)),
        # Star Citizen 5.0.
        "operator_mode": _enum(state.get("operator_mode"), "ACTOR_OPERATOR_MODE_"),
        "player_name": state.get("player_name", ""),
        "crime_stat": int(state.get("crime_stat", 0)),
        "location": _location(state.get("location")),
        "contract": _contract(state.get("tracked_contract")),
    }


def _instance(name: str) -> tuple[str, str]:
    """'DRAK_Cutter_907038284543' -> ('DRAK_Cutter', '907038284543')."""
    head, _, tail = name.rpartition("_")
    return (head, tail) if head and tail.isdigit() else (name, "")


def _vehicle(vehicle: dict | None) -> dict | None:
    state = (vehicle or {}).get("state")
    if state is None:
        return None
    name = state.get("name", "")
    class_name = state.get("class_name") or _instance(name)[0]
    flight = state.get("flight", {})
    instruments = flight.get("instruments", {})
    boost = instruments.get("boost", {})
    g_current, g_max = _gauge(instruments.get("g_meter"))
    flight_state = flight.get("state", {})
    settings = flight.get("settings", {})
    lights = state.get("annunciators", {})
    shields, mode, quantum = state.get("shields"), state.get("master_mode"), state.get("quantum_travel")
    return {
        "name": name,
        "instance_id": _instance(name)[1],
        "class_name": class_name,
        # 5.0 sends the ship's display name ("RSI Meteor PYAM Exec") and its maker; before, an instance name.
        "display_name": name if " " in name else "",
        "manufacturer": MANUFACTURERS.get(class_name.split("_", 1)[0], "") or state.get("manufacturer", ""),
        "type": _enum(state.get("type"), "VEHICLE_TYPE_"),
        "lights_on": bool(state.get("lights_enabled", False)),
        "landed": bool(flight_state.get("is_landed", False)),
        "gear": _enum(flight_state.get("gear"), "VEHICLE_COMPONENT_DEPLOYMENT_STATE_"),
        "vtol": _enum(flight_state.get("vtol"), "VEHICLE_COMPONENT_DEPLOYMENT_STATE_"),
        "instruments": {
            "speed": float(instruments.get("speed", 0.0)),
            "heading": float(instruments.get("heading", 0.0)),
            "altitude": float(instruments.get("altitude", 0.0)),
            "radar_altitude": float(instruments.get("radar_altitude", 0.0)),
            "vertical_speed": float(instruments.get("vertical_speed_indicator", 0.0)),
            "atmospheric_density": float(instruments.get("atmospheric_density", 0.0)),
            "g": g_current,
            "g_max": g_max,
            "hydrogen_fuel": float(instruments.get("hydrogen_fuel", 0.0)),
            # Personal build: the game leaves this empty today (4.10.2). Kept apart from a real
            # reading by quantum_fuel_sent, so nothing shows a made-up empty tank.
            "quantum_fuel": float(instruments.get("quantum_fuel", 0.0)),
            "quantum_fuel_sent": "quantum_fuel" in instruments,
            "boost_engaged": bool(boost.get("engaged", False)),
            "boost_output": float(boost.get("output", 0.0)),
            "boost_reserves": float(boost.get("reserves", 0.0)),
            "boost_critical": bool(boost.get("critical", False)),
            "altitude_sent": "altitude" in instruments,
        },
        "settings": {key: {"enabled": bool(settings.get(key, {}).get("enabled", False)),
                           "active": bool(settings.get(key, {}).get("active", False))} for key in SETTINGS}
        | {key: bool(settings.get(key, False)) for key in FLAG_SETTINGS},
        "power": {flag: bool(state.get("power", {}).get(flag, False)) for flag in POWER_FLAGS},
        "lights": {light: _enum(lights.get(light), "ANNUNCIATOR_STATE_") for light in LIGHTS},
        # Star Citizen 5.0. `sent` False (or health None): the game did not send the part, nothing is known.
        "shields": {"sent": shields is not None, "level": float((shields or {}).get("level", 0.0)),
                    "faces": [float(face) for face in (shields or {}).get("faces", [])]},
        "health": _optional_float(state, "health"),
        "master_mode": {"sent": mode is not None,
                        "mode": _enum((mode or {}).get("mode"), "VEHICLE_MASTER_MODE_"),
                        "spooled": bool((mode or {}).get("spooled", False))},
        "quantum": {"sent": quantum is not None,
                    "state": _enum((quantum or {}).get("state"), "QUANTUM_TRAVEL_STATE_"),
                    "spool": float((quantum or {}).get("spool_ratio", 0.0)),
                    "calibration": float((quantum or {}).get("calibration_ratio", 0.0)),
                    "destination": _name((quantum or {}).get("destination")),
                    "eta_seconds": _optional_float(quantum or {}, "eta_seconds"),
                    "remaining_distance_m": _optional_float(quantum or {}, "remaining_distance_m")},
    }


def _weapons(weapons: dict | None) -> dict | None:
    if weapons is None:
        return None
    counts = {"decoy": 0, "noise": 0}
    for cm in weapons.get("countermeasures", []):
        kind = _enum(cm.get("type"), "COUNTERMEASURE_TYPE_")
        if kind in counts:
            counts[kind] = int(cm.get("amount", 0))
    return {
        # The id tells weapon instances apart: an Ironclad pilot seat lists the pilot's guns, the turret seats their own.
        "weapons": [{"name": _instance(w.get("name", ""))[0], "id": _instance(w.get("name", ""))[1],
                     "powered": bool(w.get("is_powered", False)), "ready": bool(w.get("ready_to_fire", False))}
                    for w in weapons.get("weapons", [])],
        "gimbals_locked": bool(weapons.get("settings", {}).get("gimbals_locked", False)),
        "countermeasures": counts,
    }


def _section(read, value, broken: list[str], name: str):
    """One part of the frame. A part a game patch changed beyond reading is left out, not the whole frame."""
    try:
        return read(value)
    except (TypeError, ValueError, AttributeError, KeyError) as error:
        broken.append(f"{name}: {type(error).__name__}: {error}")
        return None


def normalize(frame: dict) -> dict:
    """The full state of one frame, with the derived flags that need only this frame. `broken` lists the parts
    that could not be read."""
    broken: list[str] = []
    vehicle = _section(_vehicle, frame.get("vehicle"), broken, "vehicle")
    instruments = vehicle["instruments"] if vehicle else {}
    altitude = instruments.get("altitude", 0.0)
    # Inside a planet's frame the game sends a real altitude; outside it sends 3.4e38. An instrument block
    # without any altitude (e.g. a frozen Ironclad) is not trusted either.
    in_planet = bool(instruments.get("altitude_sent")) and altitude < NO_PLANET_ALTITUDE
    return {
        "player": _section(_player, frame.get("actor"), broken, "actor"),
        "vehicle": vehicle,
        "weapons": _section(_weapons, frame.get("weapons"), broken, "weapons"),
        "turret": {"light_amplification": bool((frame.get("turret") or {}).get("light_amplification", False))}
        if "turret" in frame else None,
        "game_events": _section(
            lambda events: [_enum(e.get("type"), "GAME_EVENT_TYPE_") for e in (events or {}).get("events", [])],
            frame.get("events"), broken, "events") or [],
        "game": _section(_game, frame.get("game"), broken, "game"),
        "sequence": int((frame.get("header") or {}).get("sequence", 0)),
        "broken": broken,
        "derived": {
            "in_planet_frame": in_planet,
            "heading_valid": in_planet,
            "radar_valid": bool(vehicle) and instruments.get("radar_altitude") != altitude,
            "in_quantum_mode": bool(vehicle) and vehicle["lights"]["qdrv"] == "nominal",
        },
    }
