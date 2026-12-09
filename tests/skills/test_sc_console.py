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


def test_spoken_timer_orders_are_understood():
    from skills.sc_console.timers import parse_cancel, parse_set

    assert parse_set("Set a timer for ten minutes.") == (600, "")
    assert parse_set("Refinery timer for 2 hours") == (7200, "refinery")
    assert parse_set("Start a twenty-five minute timer for the scan") == (1500, "scan")
    assert parse_set("Computer, set a timer for an hour and a half") == (5400, "")
    assert parse_set("Set a timer for 1 hour, 15 minutes and 30 seconds") == (4530, "")
    assert parse_cancel("Cancel the refinery timer.") == "refinery"
    assert parse_cancel("Cancel all timers") == "*"
    assert parse_cancel("Stop timer") == ""


def test_other_sentences_are_not_timer_orders():
    from skills.sc_console.timers import parse_cancel, parse_set

    for sentence in ("Set a timer", "Route to Pyro V", "Remind me in ten minutes to eat", "What timers are running?"):
        assert parse_set(sentence) is None
    assert parse_cancel("Cancel the route") is None
