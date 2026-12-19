"""Asks Star Citizen (5.0 and later) to do one of its own input actions, by name, over the telemetry service.

The game decides what may be triggered (ListTriggerableActions) and answers every request: done, not available in
this seat, refused. Core adds its own, shorter list on top: only what is named in ALLOWED is ever sent, so a
misheard word cannot reach `v_eject` or `v_self_destruct`. Loopback only, with the game's passphrase.
"""
from __future__ import annotations

import grpc

from services.sc_telemetry.schema import TRIGGER_METHOD, action_classes

TIMEOUT_S = 3.0

# action -> what is said when the game did it.
ALLOWED: dict[str, str] = {
    "v_power_set_shields_on": "Shields on.",
    "v_power_set_shields_off": "Shields off.",
    "v_power_toggle_shields": "Shields toggled.",
    "v_power_set_on": "Main power on.",
    "v_power_set_off": "Main power off.",
    "v_power_toggle": "Main power toggled.",
    "v_power_set_thrusters_on": "Thrusters on.",
    "v_power_set_thrusters_off": "Thrusters off.",
    "v_power_toggle_thrusters": "Thrusters toggled.",
    "v_power_set_weapons_on": "Weapons on.",
    "v_power_set_weapons_off": "Weapons off.",
    "v_power_toggle_weapons": "Weapons toggled.",
    "v_open_all_doors": "Doors open.",
    "v_close_all_doors": "Doors closed.",
    "v_lock_all_doors": "Doors locked.",
    "v_unlock_all_doors": "Doors unlocked.",
    "v_lights_on": "Lights on.",
    "v_lights_off": "Lights off.",
    "v_lights": "Lights toggled.",
    "v_deploy_landing_system": "Gear down.",
    "v_retract_landing_system": "Gear up.",
    "v_toggle_landing_system": "Landing gear toggled.",
    "v_weapon_pip_set_lead": "Lead pip.",
    "v_weapon_pip_set_lag": "Lag pip.",
    "v_weapon_pip_toggle_lead_lag": "Pip switched.",
    # The key for this is the fire button held down: outside navigation mode that fires the guns.
    "v_toggle_qdrive_engagement": "Quantum drive engaged.",
    "v_master_mode_set_nav": "Navigation mode.",
    "v_master_mode_set_scm": "Combat mode.",
    "v_master_mode_cycle": "Master mode switched.",
}

REFUSALS = {
    "UNKNOWN_ACTION": "The game does not know that action.",
    "MAP_INACTIVE": "Not available right now. You have to be in the right seat for it.",
    "RATE_LIMITED": "Too fast. Try again in a moment.",
    "FAILED": "The game could not do it.",
    "HOLD_NOT_ALLOWED": "The game could not do it.",
    "FILTERED": "The game does not allow that action.",
}
NO_GAME = "Star Citizen is not answering, so nothing was done."
LOCKED = "Star Citizen refused the telemetry passphrase, so nothing was done."
NOT_ALLOWED = "That action is not on Wingman's list."


def trigger(action: str, passphrase: str, address: str) -> tuple[bool, str]:
    """(done, what to say). Blocking: call it off the event loop."""
    if action not in ALLOWED:
        return False, NOT_ALLOWED
    host, _, port = address.rpartition(":")
    if host != "127.0.0.1" or not port.isdigit():
        raise ValueError("game actions go to loopback only")
    request_cls, response_cls = action_classes()
    channel = grpc.insecure_channel(address)
    try:
        call = channel.unary_unary(TRIGGER_METHOD, request_serializer=lambda request: request.SerializeToString(),
                                   response_deserializer=response_cls.FromString)
        metadata = (("authorization", f"Bearer {passphrase}"),) if passphrase else None
        response = call(request_cls(action_name=action), timeout=TIMEOUT_S, metadata=metadata)
    except grpc.RpcError as error:
        return False, LOCKED if error.code() == grpc.StatusCode.UNAUTHENTICATED else NO_GAME
    finally:
        channel.close()
    status = response_cls.DESCRIPTOR.fields_by_name["status"].enum_type.values_by_number.get(response.status)
    name = (status.name if status else "").removeprefix("TRIGGER_GAME_ACTION_STATUS_")
    if name == "OK":
        return True, ALLOWED[action]
    return False, REFUSALS.get(name, "The game did not do it.")
