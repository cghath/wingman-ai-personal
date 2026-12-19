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

    # An empty line between blocks: the HUD runs adjacent lines into one paragraph.
    assert text.splitlines() == ["Waiting for Star Citizen.", "", "- 30s ago: The shields are down."]


def test_quantum_fuel_appears_only_once_the_game_sends_it():
    state = next(s for s in _states() if s["vehicle"])
    assert "Quantum" not in render(state)

    state["vehicle"]["instruments"].update(quantum_fuel=0.5, quantum_fuel_sent=True)
    assert "Quantum | 50 accent" in render(state)


def test_fuel_is_a_gauge_and_low_fuel_says_so():
    state = next(s for s in _states() if s["vehicle"])
    state["vehicle"]["instruments"]["hydrogen_fuel"] = 0.9
    assert "Hydrogen | 90 accent" in render(state)
    state["vehicle"]["instruments"]["hydrogen_fuel"] = 0.12
    assert "Hydrogen LOW | 12 text" in render(state)


def test_boosting_moves_from_frame_to_frame():
    state = next(s for s in _states() if s["vehicle"])
    state["vehicle"]["instruments"].update(boost_engaged=True, boost_reserves=0.6)
    frames = [render(state, motion={"trend": 0, "frame": frame}) for frame in (1, 2)]
    assert all("**BOOST" in frame for frame in frames)
    assert frames[0] != frames[1]

    state["vehicle"]["instruments"]["boost_engaged"] = False
    assert "BOOST" not in render(state, motion={"trend": 0, "frame": 1})


def test_speed_trend_follows_the_change_of_the_last_second():
    from skills.sc_console.render import speed_trend

    assert speed_trend([(0.0, 100.0), (1.0, 101.0)]) == 0
    assert speed_trend([(0.0, 100.0), (1.0, 110.0)]) == 1
    assert speed_trend([(0.0, 100.0), (1.0, 200.0)]) == 2
    assert speed_trend([(0.0, 200.0), (1.0, 180.0)]) == -1
    assert speed_trend([(0.0, 200.0), (1.0, 20.0)]) == -2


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


def test_the_dial_replaces_the_bars_and_keeps_what_it_has_no_needle_for():
    state = next(s for s in _states() if s["vehicle"])
    state["vehicle"]["instruments"].update(quantum_fuel=0.5, quantum_fuel_sent=True, radar_altitude=1200.0)
    text = render(state, motion={"trend": 0, "frame": 1, "dial": "data:image/png;base64,AAAA"})

    assert "![](data:image/png;base64,AAAA)" in text
    assert "```bar" not in text and "Speed |" not in text
    assert "Altitude 1.2 km · Quantum 50%" in text


def test_the_needle_moves_with_the_speed():
    from skills.sc_console.dial import cluster

    slow, fast = cluster(speed=100, max_speed=1400), cluster(speed=1300, max_speed=1400)
    assert slow.size == fast.size == (348, 146)
    assert slow.tobytes() != fast.tobytes()
    # Beyond the top of the scale the needle stays at the end stop; the number still counts.
    assert cluster(speed=9000, max_speed=1400).size == (348, 146)


def test_own_face_pictures_follow_the_boost(tmp_path):
    from PIL import Image

    from skills.sc_console.pilot_face import custom_face

    assert custom_face(str(tmp_path), 1.0, False, 0, 30) is None  # an empty folder shows nothing
    for row, color in enumerate(((0, 200, 0), (200, 0, 0))):
        for column in (0, 7):
            Image.new("RGBA", (10, 12), color + (255,)).save(tmp_path / f"face_{row}_{column}.png")

    healthy = custom_face(str(tmp_path), 0.9, False, 0, 24)
    worst = custom_face(str(tmp_path), 0.1, False, 0, 24)
    assert healthy.size == (20, 24)
    assert healthy.getpixel((5, 5))[:3] == (0, 200, 0)
    assert worst.getpixel((5, 5))[:3] == (200, 0, 0)


def test_the_monitor_asked_for_is_one_that_is_connected():
    from skills.sc_console.main import wanted_monitor

    assert wanted_monitor("next", 1, 2) == 2
    assert wanted_monitor("other", 2, 2) == 1
    assert wanted_monitor("two", 1, 3) == 2
    assert wanted_monitor("3", 1, 3) == 3
    assert wanted_monitor("main", 2, 2) == 1
    assert wanted_monitor("three", 1, 2) is None  # not connected
    assert wanted_monitor("left", 1, 2) is None


# --- Star Citizen 5.0: shields, hull, quantum drive, location ---------------------

def _quantum(state="idle", spool=0.0, calibration=0.0, **more):
    return {"sent": True, "state": state, "spool": spool, "calibration": calibration, "destination": "", **more}


def test_the_quantum_drive_goes_from_spooling_to_ready_to_the_jump():
    from skills.sc_console.status import quantum_phase

    off = {"sent": True, "spooled": False}
    on = {"sent": True, "spooled": True}
    assert quantum_phase({"sent": False}, on) is None  # an older game: nothing known
    assert quantum_phase(_quantum(), off) is None  # drive idle, not spooled: nothing to show
    assert quantum_phase(_quantum(spool=0.4), off) == ("spooling", 0.4)
    assert quantum_phase(_quantum(spool=40), off) == ("spooling", 0.4)  # a game that sends percent
    assert quantum_phase(_quantum("aligning", spool=1.0, calibration=0.3), on) == ("calibrating", 0.3)
    assert quantum_phase(_quantum(spool=1.0, calibration=1.0), on) == ("ready", 1.0)
    assert quantum_phase(_quantum(spool=1.0), on) == ("calibrating", 0.0)  # spooled, no destination lined up yet
    assert quantum_phase(_quantum("traveling", spool=1.0), on) == ("travel", 1.0)
    assert quantum_phase(_quantum("cooldown"), off) == ("cooldown", 0.0)
    assert quantum_phase(_quantum("off", spool=1.0), on) is None


def test_the_strip_is_drawn_only_from_what_the_game_sent():
    from skills.sc_console.status import strip

    assert strip(shields={"sent": False}, health=None, quantum={"sent": False}) is None
    bars = strip(shields={"sent": True, "level": 0.8, "faces": [1.0, 0.5]}, health=0.9)
    spooling = strip(shields={"sent": True, "level": 0.8}, health=0.9, quantum=_quantum(spool=0.5),
                     master_mode={"spooled": False})
    assert spooling.height > bars.height  # the quantum row appears once the drive spools
    jump = dict(quantum=_quantum("traveling", spool=1.0, destination="Nyx Gateway", eta_seconds=95.0,
                                 remaining_distance_m=2.5e9), master_mode={"spooled": True})
    assert strip(frame=1, **jump).tobytes() != strip(frame=2, **jump).tobytes()  # the jump moves every frame


def test_the_console_shows_the_5_0_parts_and_the_live_location():
    state = {
        "player": {"location": {"names": ["Pyro", "Orbituary"], "jurisdiction": "", "armistice": True},
                   "crime_stat": 2},
        "vehicle": {"class_name": "DRAK_Cutter", "manufacturer": "Drake", "instruments": {"speed": 10.0},
                    "shields": {"sent": True, "level": 0.5, "faces": []}, "health": 0.9,
                    "quantum": _quantum(spool=1.0, calibration=1.0, destination="Nyx Gateway"), "master_mode": {"spooled": True}},
    }
    with_dial = render(state, {"location_name": "Old place", "system": "Stanton"},
                       motion={"dial": "data:dial", "status": "data:strip"})
    assert "![](data:dial)" in with_dial and "![](data:strip)" in with_dial
    assert with_dial.startswith("Pyro · Orbituary · armistice · **CrimeStat 2**")  # the stream, not the log
    bars = render(state)
    assert "Shields | 50" in bars and "Hull | 90" in bars
    assert "Quantum drive **READY** · Nyx Gateway" in bars


def test_an_older_game_keeps_the_location_from_the_log():
    state = {"player": {"location": None, "crime_stat": 0}, "vehicle": {
        "class_name": "DRAK_Cutter", "instruments": {}, "shields": {"sent": False}, "health": None,
        "quantum": {"sent": False}, "master_mode": {"sent": False}}}
    text = render(state, {"location_name": "Area18", "system": "Stanton"})
    assert text.startswith("Area18 · Stanton")
    assert "Shields |" not in text and "Hull |" not in text and "Quantum drive" not in text


def test_countermeasures_show_as_numbers_also_once_bursts_are_counted():
    state = {"player": None, "vehicle": {"class_name": "DRAK_Cutter", "instruments": {}},
             "weapons": {"countermeasures": {"decoy": {"count": 48, "burst": 0}, "noise": {"count": 5, "burst": 0}}}}
    assert "Decoys 48 \u00b7 Noise 5" in render(state)
