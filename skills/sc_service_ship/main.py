"""Refuel, repair and restock in Star Citizen by replaying recorded clicks.

The maintenance screen is a mobiGlas app that is worked with the mouse, and
where its buttons sit depends on the resolution and the game version. So the
user records the clicks once, separately for the three macros refuel, repair
and restock: hover over a spot, say "save refuel step one", and so on in the
order they are clicked. "Refuel" then presses the mobiGlas key, clicks the
recorded spots one after the other and closes it.

A fourth macro, "mission", works the same way for setting a route to the
tracked mission. It has its own opening key and is not part of "all".

Everything here is a command action bound to a fixed phrase in the Wingman's
commands. There is no tool: the AI cannot start it and cannot claim it ran.
Keys and clicks only; the game's memory and files are never touched.
"""

import asyncio
import json
import os
import sys
import time
from typing import TYPE_CHECKING

from api.interface import SettingsConfig, SkillConfig
from skills.skill_base import Skill, command_action

try:
    import keyboard.keyboard as keyboard
    import mouse.mouse as mouse
except Exception:  # no input access on this system
    keyboard = None
    mouse = None

if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext

STEPS_FILE = "steps.json"
MAX_STEPS = 6
# Separate click sequences: macro id -> how it is called when spoken. Repair
# and restock are apart because choosing one greys out the other in the game.
MACROS = {
    "refuel": "refuel",
    "repair": "repair",
    "restock": "restock",
    "mission": "mission route",
}
# What "all" (full service) runs. The mission route macro is not part of it.
SERVICE_MACROS = ("refuel", "repair", "restock")
# Macros opened with their own key (custom property) instead of `open_key`.
OPEN_KEY_PROPERTY = {"mission": "mission_open_key"}
GAME_WINDOW_TITLE = "star citizen"
# How long the key that opens mobiGlas or the map is held, in seconds.
OPEN_KEY_HOLD = 0.15
# Below this share of changed screen, the opening key did nothing.
SCREEN_UNCHANGED = 0.03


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


class ScServiceShip(Skill):
    def __init__(
        self,
        config: SkillConfig,
        settings: SettingsConfig,
        wingman: "WingmanContext",
    ) -> None:
        super().__init__(config=config, settings=settings, wingman=wingman)

    async def validate(self):
        errors = await super().validate()
        self.retrieve_custom_property_value("open_pause", errors)
        self.retrieve_custom_property_value("click_pause", errors)
        return errors

    # --- settings and stored steps --------------------------------------------

    def _number(self, prop: str, default: float) -> float:
        try:
            value = float(self.retrieve_custom_property_value(prop, []))
        except (TypeError, ValueError):
            return default
        return min(max(value, 0.0), 30.0)

    def _flag(self, prop: str, default: bool) -> bool:
        value = self.retrieve_custom_property_value(prop, [])
        return default if value is None else bool(value)

    def _steps_path(self) -> str:
        return os.path.join(self.get_generated_files_dir(), STEPS_FILE)

    def _load_all(self) -> dict[str, dict[int, tuple[int, int]]]:
        try:
            with open(self._steps_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        macros: dict[str, dict[int, tuple[int, int]]] = {name: {} for name in MACROS}
        for name in MACROS:
            stored = data.get(name) if isinstance(data, dict) else None
            for key, xy in (stored.items() if isinstance(stored, dict) else []):
                if str(key).isdigit() and isinstance(xy, list) and len(xy) == 2:
                    if 1 <= int(key) <= MAX_STEPS:
                        macros[name][int(key)] = (int(xy[0]), int(xy[1]))
        return macros

    def _save_all(self, macros: dict[str, dict[int, tuple[int, int]]]) -> None:
        with open(self._steps_path(), "w", encoding="utf-8") as f:
            json.dump(
                {
                    name: {str(k): list(v) for k, v in sorted(steps.items())}
                    for name, steps in macros.items()
                },
                f,
                indent=2,
            )

    # --- input (blocking, run in a thread) --------------------------------------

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

    @staticmethod
    def _screen_sample():
        """A small grey copy of the screen, to tell whether a key press
        changed what is shown. None when the screen cannot be read."""
        try:
            from PIL import ImageGrab

            return ImageGrab.grab().convert("L").resize((160, 90))
        except Exception:
            return None

    @staticmethod
    def _screen_change(before, after) -> float | None:
        """The share of the screen that looks clearly different, 0 to 1."""
        if before is None or after is None:
            return None
        a, b = before.tobytes(), after.tobytes()
        return sum(1 for x, y in zip(a, b) if abs(x - y) > 25) / max(1, len(a))

    def _run_sequence(self, macro: str, positions: list[tuple[int, int]]) -> None:
        key_property = OPEN_KEY_PROPERTY.get(macro, "open_key")
        open_key = str(self.retrieve_custom_property_value(key_property, []) or "").strip()
        click_pause = self._number("click_pause", 1.5)
        if open_key:
            # Held longer than a quick tap: the game has missed short presses.
            before = self._screen_sample()
            self._tap(open_key, hold=OPEN_KEY_HOLD)
            time.sleep(self._number("open_pause", 2.5))
            changed = self._screen_change(before, self._screen_sample())
            if changed is not None and changed < SCREEN_UNCHANGED:
                # A screen like the map changes most of the picture. Nothing
                # changed, so the press did not arrive: once more.
                self.log.warning(
                    f"ScServiceShip: the screen did not change after '{open_key}' "
                    f"({changed:.1%} of it), pressing it again.",
                    server_only=True,
                )
                self._tap(open_key, hold=OPEN_KEY_HOLD * 2)
                time.sleep(self._number("open_pause", 2.5))
            else:
                shown = "not checked" if changed is None else f"{changed:.0%} of the screen changed"
                self.log.info(f"ScServiceShip: pressed '{open_key}' ({shown}).", server_only=True)
        for position in positions:
            self._click_at(position)
            time.sleep(click_pause)
        if open_key and self._flag("close_after", True):
            self._tap(open_key, hold=OPEN_KEY_HOLD)

    # --- command actions (bound to fixed phrases) -------------------------------

    def _ready(self, macro: str, steps: dict[int, tuple[int, int]]) -> str | None:
        """Why this macro cannot run, or None when it can."""
        label = MACROS[macro]
        if not steps:
            return (
                f"No {label} steps are recorded yet. Do it by hand once: "
                f"hover over each spot you click and say save {macro} step one, "
                "then two, and so on."
            )
        missing = [n for n in range(1, max(steps) + 1) if n not in steps]
        if missing:
            return f"{label.capitalize()} step {missing[0]} is missing. Save it, or say clear {macro} steps."
        return None

    @command_action(
        label="Run service macro",
        description="Opens mobiGlas and replays the recorded clicks of a macro: refuel, repair, restock, mission, several joined with + (repair+restock), or all (the three service macros).",
        respond="speak",
    )
    async def run_service(self, macro: str) -> str:
        if keyboard is None or mouse is None:
            return "Keyboard and mouse control are not available."
        macro = str(macro).strip().lower()
        # "all", or several joined with "+": each runs as its own visit to the
        # maintenance screen, one after the other.
        names = list(SERVICE_MACROS) if macro == "all" else [n.strip() for n in macro.split("+")]
        if not names or any(name not in MACROS for name in names):
            return "Unknown macro. Use refuel, repair, restock, mission or all."
        macros = self._load_all()
        for name in names:
            problem = self._ready(name, macros[name])
            if problem:
                return problem
        if self._flag("require_game_focus", True) and (
            GAME_WINDOW_TITLE not in _foreground_window_title().lower()
        ):
            return "Star Citizen is not the active window, so nothing was pressed."
        try:
            for index, name in enumerate(names):
                if index:
                    await asyncio.sleep(self._number("open_pause", 2.5))
                steps = macros[name]
                await asyncio.to_thread(
                    self._run_sequence, name, [steps[n] for n in sorted(steps)]
                )
        except Exception as e:
            self.log.error(f"ScServiceShip: sequence failed: {e}", server_only=True)
            return f"The service sequence failed: {e}"
        return ", ".join(MACROS[name] for name in names).capitalize() + " clicks done."

    @command_action(
        label="Save service step",
        description="Remembers where the mouse pointer is as click number `step` of the macro `macro` (refuel, repair, restock or mission).",
        respond="speak",
    )
    def save_service_step(self, macro: str, step: int) -> str:
        if mouse is None:
            return "Mouse control is not available, so the step was not saved."
        macro = str(macro).strip().lower()
        if macro not in MACROS:
            return "Unknown macro. Use refuel, repair, restock or mission."
        try:
            step = int(step)
        except (TypeError, ValueError):
            return "That is not a step number."
        if not 1 <= step <= MAX_STEPS:
            return f"Steps go from 1 to {MAX_STEPS}."
        x, y = mouse.get_position()
        macros = self._load_all()
        macros[macro][step] = (int(x), int(y))
        try:
            self._save_all(macros)
        except OSError as e:
            self.log.error(f"ScServiceShip: could not save steps: {e}", server_only=True)
            return f"Could not save the step: {e}"
        return (
            f"Saved {MACROS[macro]} step {step} at {int(x)}, {int(y)}. "
            f"{len(macros[macro])} recorded."
        )

    @command_action(
        label="Clear service steps",
        description="Forgets the recorded clicks of the macro `macro` (refuel, repair, restock or mission).",
        respond="speak",
    )
    def clear_service_steps(self, macro: str) -> str:
        macro = str(macro).strip().lower()
        if macro not in MACROS:
            return "Unknown macro. Use refuel, repair, restock or mission."
        macros = self._load_all()
        macros[macro] = {}
        try:
            self._save_all(macros)
        except OSError as e:
            return f"Could not clear the steps: {e}"
        return f"{MACROS[macro].capitalize()} steps cleared."
