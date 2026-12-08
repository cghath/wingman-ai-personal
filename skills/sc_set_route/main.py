"""Set a quantum route in Star Citizen's starmap by voice.

Presses keys and clicks only: open the starmap, click the search box, paste
(or type) the destination, click the first result, click Set Route. It never reads or
changes the game's memory or files; the only thing it reads from Windows is
the title of the window in front, to make sure the input goes to the game.

The three click positions are not known in advance (they depend on the
resolution, the UI scale and the game version). The user saves each one once
with a fixed phrase (see `save_starmap_position`) while hovering the mouse over it; they are kept
in positions.json in this skill's generated-files folder.
"""

import asyncio
import json
import os
import sys
import time
from typing import TYPE_CHECKING

from api.interface import SettingsConfig, SkillConfig
from skills.skill_base import Skill, command_action, tool

try:
    import keyboard.keyboard as keyboard
    import mouse.mouse as mouse
except Exception:  # no input access on this system
    keyboard = None
    mouse = None

try:
    from clipboard import Clipboard  # clip-util, Windows only
except Exception:
    Clipboard = None

if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext

SPOTS = {
    "search_box": "the search box",
    "first_result": "the first search result",
    "route_button": "the Set Route button",
}
POSITIONS_FILE = "positions.json"
GAME_WINDOW_TITLE = "star citizen"
MAX_DESTINATION_CHARS = 60


def _foreground_window_title() -> str:
    """Title of the window in front (Windows). Empty when it cannot be read."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        buffer = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buffer, 256)
        return buffer.value
    except Exception:
        return ""


class ScSetRoute(Skill):
    def __init__(
        self,
        config: SkillConfig,
        settings: SettingsConfig,
        wingman: "WingmanContext",
    ) -> None:
        super().__init__(config=config, settings=settings, wingman=wingman)

    async def validate(self):
        errors = await super().validate()
        for prop in (
            "starmap_key",
            "open_pause",
            "click_pause",
            "results_pause",
            "route_pause",
            "typing_delay",
        ):
            self.retrieve_custom_property_value(prop, errors)
        return errors

    # --- settings, read when needed -----------------------------------------

    def _number(self, prop: str, default: float) -> float:
        try:
            value = float(self.retrieve_custom_property_value(prop, []))
        except (TypeError, ValueError):
            return default
        return min(max(value, 0.0), 30.0)

    def _flag(self, prop: str, default: bool) -> bool:
        value = self.retrieve_custom_property_value(prop, [])
        return default if value is None else bool(value)

    def _positions_path(self) -> str:
        return os.path.join(self.get_generated_files_dir(), POSITIONS_FILE)

    def _load_positions(self) -> dict:
        try:
            with open(self._positions_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return {
            spot: (int(xy[0]), int(xy[1]))
            for spot, xy in (data.items() if isinstance(data, dict) else [])
            if spot in SPOTS and isinstance(xy, list) and len(xy) == 2
        }

    def _game_in_front(self) -> bool:
        if not self._flag("require_game_focus", True):
            return True
        return GAME_WINDOW_TITLE in _foreground_window_title().lower()

    # --- input (blocking, run in a thread) ----------------------------------

    @staticmethod
    def _tap(key: str, hold: float = 0.08) -> None:
        keyboard.press(key)
        time.sleep(hold)
        keyboard.release(key)

    @staticmethod
    def _click_at(position: tuple[int, int]) -> None:
        x, y = position
        mouse.move(x, y, absolute=True, duration=0.15)
        # A one-pixel wiggle: some game UIs only notice a cursor that moved.
        mouse.move(1, 0, absolute=False)
        mouse.move(-1, 0, absolute=False)
        time.sleep(0.1)
        mouse.press()
        time.sleep(0.06)
        mouse.release()

    def _enter_text(self, text: str) -> None:
        """Paste the text from the clipboard (default) or type it letter by
        letter. Pasting puts the text on the clipboard, presses Ctrl+V and
        then puts back the text that was there before."""
        method = str(self.retrieve_custom_property_value("entry_method", []) or "paste")
        if method.strip().lower() == "paste" and Clipboard is not None:
            previous = None
            try:
                with Clipboard() as clipboard:
                    try:
                        previous = clipboard["text"]
                    except Exception:
                        previous = None  # empty, or not text (an image)
                    clipboard.set_clipboard(text)
                time.sleep(0.1)
                keyboard.press("ctrl")
                time.sleep(0.05)
                self._tap("v")
                time.sleep(0.05)
                keyboard.release("ctrl")
                time.sleep(0.3)
                if isinstance(previous, str) and previous:
                    with Clipboard() as clipboard:
                        clipboard.set_clipboard(previous)
                return
            except Exception as e:
                keyboard.release("ctrl")
                self.log.warning(
                    f"ScSetRoute: paste failed ({e}), typing instead.", server_only=True
                )
        delay = self._number("typing_delay", 0.03)
        keyboard.write(text, delay=delay, hold=delay)

    def _run_sequence(self, destination: str, positions: dict) -> None:
        starmap_key = str(self.retrieve_custom_property_value("starmap_key", []) or "f2")
        click_pause = self._number("click_pause", 0.6)

        self._tap(starmap_key)
        time.sleep(self._number("open_pause", 2.5))

        self._click_at(positions["search_box"])
        time.sleep(click_pause)
        self._enter_text(destination)
        time.sleep(self._number("results_pause", 1.5))

        self._click_at(positions["first_result"])
        time.sleep(self._number("route_pause", 2.0))

        self._click_at(positions["route_button"])
        time.sleep(click_pause)

        if self._flag("close_map_after", True):
            self._tap(starmap_key)

    # --- tools ----------------------------------------------------------------

    @tool(
        name="set_route",
        description="""Sets a quantum travel route in Star Citizen's starmap. Only for a direct order to set a route NOW: "route me to Area18", "plot a course to Port Tressler", "set course for Orison".

Do NOT call it when the user only mentions, plans or guesses a place ("next stop is Lorville", "I think we go to Orison later", "Area18 is nice"), for something already done, or for trade and price questions. When unsure, answer in words and do not call it.""",
        summarize=False,
    )
    async def set_route(self, destination: str) -> str:
        """
        Args:
            destination: Only the name of the place, as spelled in the starmap, e.g. "Area18", "Port Tressler", "Grim HEX". No verbs or other words from the sentence: for "mark Grim HEX on the map" it is "Grim HEX".
        """
        if keyboard is None or mouse is None:
            return "Keyboard and mouse control are not available, so no route was set."

        destination = " ".join(str(destination).split())[:MAX_DESTINATION_CHARS]
        if not destination or not all(ch.isprintable() for ch in destination):
            return "No usable destination name was given."

        positions = self._load_positions()
        missing = [label for spot, label in SPOTS.items() if spot not in positions]
        if missing:
            return (
                "The starmap positions are not set up yet. Missing: "
                + ", ".join(missing)
                + ". Open the starmap, hover the mouse over each one and say 'save starmap search box', 'save starmap first result' or 'save starmap route button'."
            )
        if not self._game_in_front():
            return "Star Citizen is not the active window, so nothing was pressed."

        try:
            await asyncio.to_thread(self._run_sequence, destination, positions)
        except Exception as e:
            self.log.error(f"ScSetRoute: sequence failed: {e}", server_only=True)
            return f"Setting the route failed: {e}"
        return f"Route steps done for {destination}. Check the starmap result."

    # Not a tool: the AI never sees this. It is bound to fixed phrases in the
    # Wingman's commands ("save starmap search box" and so on), so it can only
    # fire when the user says one of them.
    @command_action(
        label="Save starmap position",
        description="Remembers where the mouse pointer is as one of the three starmap click spots: search_box, first_result or route_button.",
        respond="speak",
    )
    def save_starmap_position(self, spot: str) -> str:
        if mouse is None:
            return "Mouse control is not available, so the position was not saved."
        spot = str(spot).strip().lower().replace(" ", "_")
        if spot not in SPOTS:
            return "Unknown spot. Use search_box, first_result or route_button."

        x, y = mouse.get_position()
        positions = self._load_positions()
        positions[spot] = (int(x), int(y))
        try:
            with open(self._positions_path(), "w", encoding="utf-8") as f:
                json.dump({k: list(v) for k, v in positions.items()}, f, indent=2)
        except OSError as e:
            self.log.error(f"ScSetRoute: could not save positions: {e}", server_only=True)
            return f"Could not save the position: {e}"

        left = [label for key, label in SPOTS.items() if key not in positions]
        done = f"Saved {SPOTS[spot]} at {int(x)}, {int(y)}."
        return done + (f" Still to save: {', '.join(left)}." if left else " All three are set.")
