"""A compact ship and pilot console on the HUD, opened and closed by voice.

"Open console" shows one small panel that follows Star Citizen's own
telemetry once a second: speed, fuel, boost, what is powered off, the warning
lights, countermeasures, the pilot's vitals and the last telemetry events,
with the location from the game log. "Close console" takes it away.

Command actions only, bound to fixed phrases: the AI is not involved and the
skill adds no tools. It reads what Core already receives; it presses nothing
and never touches the game's memory or files.
"""

from typing import TYPE_CHECKING

from api.interface import SettingsConfig, SkillConfig
from skills.sc_console.render import render
from skills.skill_base import Skill, command_action

if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext

PANEL_TITLE = "Console"
WAITING = {
    "off": "Game telemetry is switched off in Wingman's settings.",
    "waiting": "Waiting for Star Citizen.",
    "game_without_telemetry": "The game runs without telemetry. Quit the RSI Launcher completely "
    "(tray icon too), start it again and restart the game.",
    "connected": "Connected. Data comes once you have spawned.",
    "incompatible": "The game sends telemetry in a shape this Wingman does not know.",
    "unavailable": "This build cannot read the game's telemetry.",
}


class ScConsole(Skill):
    def __init__(
        self,
        config: SkillConfig,
        settings: SettingsConfig,
        wingman: "WingmanContext",
    ) -> None:
        super().__init__(config=config, settings=settings, wingman=wingman)
        self._group = None
        self._subscription = None
        self._shown = ""

    def _number(self, prop: str, default: float, low: float, high: float) -> float:
        try:
            value = float(self.retrieve_custom_property_value(prop, []))
        except (TypeError, ValueError):
            return default
        return min(max(value, low), high)

    def _waiting_text(self) -> str:
        status = getattr(self.wingman.sc_telemetry.status, "state", None)
        status = getattr(status, "value", status)
        return WAITING.get(str(status), "No telemetry from the game.")

    async def _draw(self, state: dict | None) -> None:
        if self._group is None:
            return
        try:
            log_state = self.wingman.sc_gamelog.state() if self.wingman.sc_gamelog.available else None
            text = render(
                state,
                log_state,
                self.wingman.sc_telemetry.recent(3),
                self._waiting_text() if state is None else "",
            )
        except Exception as e:
            self.log.error(f"ScConsole: could not build the panel: {e}", server_only=True)
            return
        if text != self._shown and await self._group.add_info(PANEL_TITLE, text):
            self._shown = text

    def _close(self) -> None:
        if self._subscription is not None:
            self._subscription.unsubscribe()
            self._subscription = None

    @command_action(
        label="Open console",
        description="Shows the ship and pilot console on the HUD and keeps it up to date.",
        respond="speak",
    )
    async def open_console(self) -> str:
        if not self.wingman.hud.available:
            return "The HUD overlay is switched off, so the console cannot be shown."
        if self._subscription is not None:
            return "The console is already open."
        anchor = str(self.retrieve_custom_property_value("anchor", []) or "top_right")
        self._group = self.wingman.hud.group(
            "console",
            anchor=anchor,
            width=int(self._number("width", 380, 240, 900)),
            typewriter_effect=False,
            auto_fade=False,
        )
        self._shown = ""
        await self._group.show()
        await self._draw(self.wingman.sc_telemetry.state())
        self._subscription = self.wingman.sc_telemetry.on_state(
            self._draw, interval=self._number("refresh_seconds", 1.0, 0.2, 10.0)
        )
        if not self.wingman.sc_telemetry.live:
            return "Console open. " + self._waiting_text()
        return "Console open."

    @command_action(
        label="Close console",
        description="Takes the console off the HUD.",
        respond="speak",
    )
    async def close_console(self) -> str:
        if self._subscription is None:
            return "The console is not open."
        self._close()
        if self._group is not None:
            await self._group.remove_info(PANEL_TITLE)
            await self._group.hide()
        return "Console closed."

    async def unload(self) -> None:
        self._close()
        await super().unload()
