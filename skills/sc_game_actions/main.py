"""Shields, power, doors, lights, landing gear and the lead or lag pip through
Star Citizen's own action interface (5.0 and later) instead of key presses.

One command action, bound to fixed phrases in the Wingman's commands. The
game has separate actions for "on" and "off", so "shields on" can no longer
switch them off, and it answers whether it did it: that answer is what gets
said. Only the actions in services/sc_telemetry/actions.ALLOWED can be sent.

No keys, no clicks, no game memory or files: one request to the game's own
service on this PC.
"""

from typing import TYPE_CHECKING

from api.interface import SettingsConfig, SkillConfig
from skills.skill_base import Skill, command_action

if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext


class ScGameActions(Skill):
    def __init__(self, config: SkillConfig, settings: SettingsConfig, wingman: "WingmanContext") -> None:
        super().__init__(config=config, settings=settings, wingman=wingman)

    @command_action(
        label="Game action",
        description="Asks Star Citizen to do one of its own actions, e.g. v_power_set_shields_on, v_open_all_doors, "
        "v_lights_off, v_deploy_landing_system, v_weapon_pip_set_lead.",
        respond="speak",
    )
    async def game_action(self, action: str) -> str:
        telemetry = self.wingman.sc_telemetry
        if not telemetry.available:
            return "Star Citizen telemetry is switched off in the settings, so nothing was done."
        try:
            _done, text = await telemetry.trigger(str(action).strip())
        except Exception as e:
            self.log.error(f"ScGameActions: {action} failed: {e}", server_only=True)
            return "That did not work."
        return text
