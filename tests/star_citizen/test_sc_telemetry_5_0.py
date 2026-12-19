"""What Star Citizen 5.0 added to the telemetry stream: read when it is there, never invented when it is not."""

from google.protobuf.json_format import ParseDict

from services.sc_telemetry.normalize import normalize
from services.sc_telemetry.schema import message_classes, to_dict
from skills.sc_game_events import telemetry
from tests.star_citizen.telemetry import load_frames, replay

FRAME_5_0 = {
    "header": {"sequence": "41"},
    "game": {
        "state": "GAME_STATE_IN_GAME",
        "game_mode": "PU",
        "debug": {
            "fps": 88.4, "frame_time_ms": 11.3, "vram": {"used_mb": 9000, "budget_mb": 16000},
            "network": {"ping_ms": 41.0, "packet_loss_percent": 0.5},
            "server": {"fps": 22.0, "max_frame_time_ms": 180.0, "hitch_count": 3},
            "shard_name": "use1b-050",
        },
    },
    "vehicle": {"state": {
        "name": "DRAK_Cutter_907038284543",
        "shields": {"level": 0.5, "faces": [1.0, 0.25]},
        "health": 0.9,
        "master_mode": {"mode": "VEHICLE_MASTER_MODE_NAVIGATION", "spooled": True},
        "quantum_travel": {
            "state": "QUANTUM_TRAVEL_STATE_TRAVELING", "destination": {"id": "nyx_gw", "display_name": "Nyx Gateway"},
            "eta_seconds": 95.0, "remaining_distance_m": 2.5e9,
        },
    }},
    "actor": {"state": {
        "operator_mode": "ACTOR_OPERATOR_MODE_QUANTUM_NAVIGATION",
        "crime_stat": 2,
        "player_name": "Pilot",
        "location": {"hierarchy": [{"display_name": "Pyro"}, {"id": "orbituary"}],
                     "jurisdiction": {"display_name": "Ungoverned"}, "armistice_zone": True},
        "tracked_contract": {"revision": 4, "details": {
            "contract_id": "c1", "title": "Clear the wreck", "giver_name": "XenoThreat",
            "current_objective": {"text": "Reach the site"}, "objectives_completed": 1, "objectives_total": 3,
        }},
    }},
}


def through_the_wire(frame: dict) -> dict:
    """The frame as Core gets it: serialized by a game, decoded with the bundled schema."""
    _, response = message_classes()
    message = ParseDict(frame, response())
    return to_dict(response.FromString(message.SerializeToString()))


def test_the_5_0_fields_are_read():
    state = normalize(through_the_wire(FRAME_5_0))
    assert state["broken"] == []
    assert state["sequence"] == 41
    vehicle, player, game = state["vehicle"], state["player"], state["game"]
    assert vehicle["shields"] == {"sent": True, "level": 0.5, "faces": [1.0, 0.25]}
    assert round(vehicle["health"], 3) == 0.9
    assert vehicle["master_mode"] == {"sent": True, "mode": "navigation", "spooled": True}
    assert vehicle["quantum"]["state"] == "traveling"
    assert vehicle["quantum"]["destination"] == "Nyx Gateway"
    assert vehicle["quantum"]["eta_seconds"] == 95.0
    assert player["operator_mode"] == "quantum_navigation"
    assert player["crime_stat"] == 2
    assert player["location"] == {"names": ["Pyro", "orbituary"], "jurisdiction": "Ungoverned", "armistice": True}
    assert player["contract"]["title"] == "Clear the wreck"
    assert (player["contract"]["objectives_completed"], player["contract"]["objectives_total"]) == (1, 3)
    assert player["contract"]["ends_at_unix_ms"] is None
    assert game["state"] == "in_game" and game["shard_name"] == "use1b-050"
    assert game["network"]["ping_ms"] == 41.0 and game["server"]["hitch_count"] == 3


def test_a_4_10_frame_reports_none_of_it_as_known():
    """The recorded 4.10.2 frames have no shields or hull: that must not read as shields at zero."""
    frames = load_frames("combat_2026-10-28.jsonl")
    handler, _events, _states = replay(frames)
    state = handler.state
    vehicle = state["vehicle"]
    assert vehicle is not None
    assert vehicle["shields"]["sent"] is False
    assert vehicle["health"] is None
    assert vehicle["master_mode"]["sent"] is False and vehicle["quantum"]["sent"] is False
    assert state["game"] is None
    assert state["player"]["location"] is None and state["player"]["contract"] is None
    summary = telemetry.ship_summary(state)
    assert "hull" not in summary.lower() and "Master mode" not in summary and "Quantum drive" not in summary
    assert "Crime stat" not in telemetry.player_summary(state)
    assert "5.0" in telemetry.game_summary(state)


def test_the_summaries_say_what_5_0_sent():
    frames = load_frames("combat_2026-10-28.jsonl")
    old = frames[-1][1]
    frame = through_the_wire(FRAME_5_0)
    # A full ship from the field test, with the 5.0 parts added to it.
    merged = {**old, "game": frame["game"], "header": frame["header"]}
    merged["vehicle"] = {"state": {**old["vehicle"]["state"], **{
        key: frame["vehicle"]["state"][key] for key in ("shields", "health", "master_mode", "quantum_travel")}}}
    merged["actor"] = {**old.get("actor", {}), "state": {**old.get("actor", {}).get("state", {}), **{
        key: value for key, value in frame["actor"]["state"].items()}}}
    handler, _events, _states = replay([(frames[-1][0], merged)])
    state = handler.state
    ship = telemetry.ship_summary(state)
    assert "Shields 50% (faces 100%, 25%), hull 90%." in ship
    assert "Master mode navigation, quantum drive spooled." in ship
    assert "Quantum drive traveling, destination Nyx Gateway, arriving in 1 min 35 s, 2.5 million km to go." in ship
    pilot = telemetry.player_summary(state)
    assert "Location: Pyro > orbituary (jurisdiction Ungoverned), armistice zone." in pilot
    assert "Crime stat 2." in pilot
    assert "Tracked contract: Clear the wreck (from XenoThreat): Reach the site (1/3 objectives)." in pilot
    game = telemetry.game_summary(state)
    assert "Frame rate 88 fps" in game and "Ping 41 ms, packet loss 0.5%." in game
    assert "Server 22 fps, worst frame 180 ms, 3 hitches." in game
    assert "does not send a player count" in game
