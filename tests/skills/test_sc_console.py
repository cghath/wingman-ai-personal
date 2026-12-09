import gzip
import json
from pathlib import Path
from types import SimpleNamespace

from services.sc_telemetry.normalize import normalize
from skills.sc_console.render import render

FIXTURE = Path(__file__).parent.parent / "star_citizen" / "sc_telemetry_fixtures" / "combat_2026-10-28.jsonl.gz"


def _states() -> list[dict]:
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        return [normalize(json.loads(line)["frame"]) for line in f]


def test_console_shows_ship_pilot_and_warning_lights():
    state = next(s for s in _states() if s["vehicle"] and s["vehicle"]["lights"]["shld"] == "major_on")
    text = render(state, {"location_name": "Seraphim Station", "system": "Stanton"})

    assert text.splitlines()[0] == "Seraphim Station · Stanton"
    assert "Drake Cutter" in text
    assert "shields" in text.split("**Warning lights:**")[1].splitlines()[0]
    assert "Health | 100%" in text
    # Open space: the game sends "no reading" for the altitude, which is left out.
    assert "Altitude" not in text


def test_console_says_why_nothing_comes_and_lists_events():
    event = SimpleNamespace(text="The shields are down.", time=100.0)
    text = render(None, None, [event], waiting="Waiting for Star Citizen.", now=130.0)

    assert text.splitlines() == ["Waiting for Star Citizen.", "- 30s ago: The shields are down."]


def test_quantum_fuel_appears_only_once_the_game_sends_it():
    state = next(s for s in _states() if s["vehicle"])
    assert "Quantum" not in render(state)

    state["vehicle"]["instruments"].update(quantum_fuel=0.5, quantum_fuel_sent=True)
    assert "Quantum | 50%" in render(state)
