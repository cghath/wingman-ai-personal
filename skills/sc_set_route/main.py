"""Set a quantum route in Star Citizen's starmap by voice.

Presses keys and clicks only: open the starmap, click the search box, paste
(or type) the destination, click the first result, click Set Route. By default it asks
"Route to X?" first and only acts on the user's yes. It never reads or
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
import re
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
SAVE_PHRASES = {
    "search_box": "save search box",
    "first_result": "save first result",
    "route_button": "save route button",
}
POSITIONS_FILE = "positions.json"
GAME_WINDOW_TITLE = "star citizen"
MAX_DESTINATION_CHARS = 60
# Bright pixels that must appear in the search box strip for a paste to count
# as arrived: an empty box measures about 0, a short name over a hundred.
TEXT_ARRIVED_INK = 40
ROUTE_CLICKS = 3
ROUTE_PANEL_SHOWN = 0.06  # share of lit pixels in the panel's header; 0.12 with the panel, 0 without

# "Route to X", "set a course for X", "plot a route to X", "navigate to X",
# with or without the Wingman's name and "please" in front. Group 1 is X.
ROUTE_REQUEST = re.compile(
    # Lead-in words people say before an order ("So route to...", "OK, now...").
    r"^(?:(?:hey\s+)?computer[,.!\s]+)?(?:(?:so|ok|okay|now|and|then|well|alright|again|please)[,\s]+)*"
    r"(?:(?:set|plot|chart|make|give\s+me|get\s+me|i\s+need)\s+(?:a\s+|the\s+|me\s+a\s+)?(?:route|course|path)"
    # "Rat to", "root to": how the speech model sometimes hears "route to".
    r"|(?:route|rout|root|rat)(?:\s+(?:me|us))?|navigate|set\s+course)"
    r"\s+(?:to|for)\s+(?:the\s+)?(.+?)\s*(?:please|now|again)?[.!?]*$",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def route_destination(transcript: str) -> str | None:
    """The place a plain route order names, or None when the sentence is not
    one (or names no place). The whole sentence is tried first, then its last
    part: "Didn't work. Route to Orbituary." is still an order."""
    text = " ".join(str(transcript).split())
    for candidate in dict.fromkeys((text, SENTENCE_END.split(text)[-1])):
        match = ROUTE_REQUEST.match(candidate)
        if not match:
            continue
        destination = LEADING_ARTICLE.sub("", match.group(1).strip(" .,!?\"'"))
        if destination and not VAGUE_DESTINATIONS.search(destination):
            return destination
        return None
    return None


# "A Checkmate": the speech model adds an article in front of a name.
LEADING_ARTICLE = re.compile(r"^(?:a|an)\s+", re.IGNORECASE)
# Not names: these need the AI (or a real name) to make sense of.
VAGUE_DESTINATIONS = re.compile(
    r"^(?:there|here|it|that|this|home|base|somewhere|anywhere)$|^(?:next|nearest|closest|my|our|any|some|where)\b"
    r"|^(?:station|planet|moon|gateway|jump\s+point|outpost|city|place|location|destination|system|refinery|shop|hangar)s?$"
    # The tracked mission has no name to search for (ScServiceShip's macro).
    r"|^(?:(?:current|active|tracked)\s+)?(?:mission|contract|objective)s?(?:\s+marker)?$",
    re.IGNORECASE,
)
# A route waits this long for the user's yes, and a yes that comes sooner than
# the minimum cannot be the user's: it is the model answering its own question.
CONFIRM_MAX_SECONDS = 30.0
CONFIRM_MIN_SECONDS = 2.0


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
        # (destination, time asked) while a route waits for the user's yes.
        self._pending: tuple[str, float] | None = None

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
        # Star Citizen 5.0's starmap lights a button up a moment after the cursor arrives and ignores a
        # click before that, or one that is too short.
        time.sleep(0.3)
        mouse.press()
        time.sleep(0.12)
        mouse.release()

    @staticmethod
    def _box_ink(search_box: tuple[int, int]) -> int | None:
        """How much bright (text) colour the search box shows right now, from a
        screenshot of the strip left of the saved click spot. About 0 for an
        empty box and several hundred with a name in it. None when the screen
        cannot be read."""
        try:
            import ctypes

            from PIL import ImageGrab

            image = ImageGrab.grab().convert("RGB")
            scale = image.width / max(1, ctypes.windll.user32.GetSystemMetrics(0))
            x, y = search_box
            strip = image.crop(
                (int((x - 260) * scale), int((y - 14) * scale), int((x + 20) * scale), int((y + 14) * scale))
            )
            # Counted on a strip of fixed size, whatever the screen resolution.
            strip = strip.resize((245, 25))
            pixels = strip.tobytes()
            return sum(
                1 for i in range(0, len(pixels), 3) if min(pixels[i], pixels[i + 1], pixels[i + 2]) > 170
            )
        except Exception:
            return None

    # The modifier is held well before and after the key: with 0.05 s the game
    # missed Ctrl and the paste never arrived (found with "test paste").
    def _chord(self, modifier: str, key: str) -> None:
        keyboard.press(modifier)
        time.sleep(0.12)
        self._tap(key)
        time.sleep(0.1)
        keyboard.release(modifier)

    def _enter_text(
        self, text: str, search_box: tuple[int, int], method: str | None = None, keys_fallback: bool = True
    ) -> str | None:
        """Put the destination into the search box. Returns the text that was
        on the clipboard before, for the caller to put back later.

        'paste' (default) pastes it and then looks at the box: if no text
        arrived, it tries the other paste shortcut, and as a last resort
        presses the keys, which the game sometimes doubles. 'keys' always
        presses one key per letter. `_entered_with`
        says afterwards what put the text there ("" when nothing did)."""
        method = method or str(self.retrieve_custom_property_value("entry_method", []) or "paste")
        method = method.strip().lower()
        self._entered_with = "keys"
        if method == "type":
            delay = self._number("typing_delay", 0.03)
            keyboard.write(text, delay=delay, hold=delay)
            self.log.info(f"ScSetRoute: typed '{text}'.", server_only=True)
            return None
        if method != "paste" or Clipboard is None:
            self._press_keys(text)
            return None

        previous = None
        try:
            with Clipboard() as clipboard:
                try:
                    previous = clipboard["text"]
                except Exception:
                    previous = None  # empty, or not text (an image)
                clipboard.set_clipboard(text)
            time.sleep(0.2)
            # Another program can take the clipboard in between: paste only
            # what is really there.
            with Clipboard() as clipboard:
                on_clipboard = clipboard["text"]
            if on_clipboard != text:
                raise RuntimeError("the clipboard does not hold the destination")
        except Exception as e:
            self.log.warning(f"ScSetRoute: clipboard failed ({e}), pressing keys.", server_only=True)
            self._press_keys(text)
            return None
        previous = previous if isinstance(previous, str) and previous else None

        empty = self._box_ink(search_box)
        for name, modifier, key in (("Ctrl+V", "ctrl", "v"), ("Shift+Insert", "shift", "insert")):
            try:
                self._chord(modifier, key)
            except Exception:
                keyboard.release(modifier)
                continue
            time.sleep(0.4)
            ink = self._box_ink(search_box)
            if empty is None or ink is None:
                self._entered_with = "unchecked"
                self.log.info(f"ScSetRoute: pasted '{text}' with {name} (not checked).", server_only=True)
                return previous
            # Either way counts: Star Citizen 5.0 shows "SEARCH LOCATIONS..." in the empty box, so a short
            # name leaves less bright text than there was before.
            if abs(ink - empty) >= TEXT_ARRIVED_INK:
                self._entered_with = name
                self.log.info(f"ScSetRoute: pasted '{text}' with {name}.", server_only=True)
                return previous
            self.log.warning(f"ScSetRoute: {name} left the search box empty.", server_only=True)
        self._entered_with = ""
        if keys_fallback:
            self._entered_with = "keys"
            self._press_keys(text)
        return previous

    def _run_paste_test(self, positions: dict) -> None:
        starmap_key = str(self.retrieve_custom_property_value("starmap_key", []) or "f2")
        self._tap(starmap_key)
        time.sleep(self._number("open_pause", 2.5))
        self._click_at(positions["search_box"])
        time.sleep(self._number("click_pause", 0.6))
        previous = self._enter_text(
            "test", tuple(positions["search_box"]), method="paste", keys_fallback=False
        )
        time.sleep(0.5)
        self._debug_shot("paste-test")
        self._restore_clipboard(previous)
        self._tap(starmap_key)

    def _press_keys(self, text: str) -> None:
        """Enter the text as real key presses, one key per character, like a
        person typing. The starmap search does not care about capitals, so
        everything is lower case and Shift is never needed."""
        delay = self._number("typing_delay", 0.03)
        names = {" ": "space"}
        sent = []
        for character in text.lower():
            if not (character.isascii() and (character.isalnum() or character in " -'.")):
                continue  # nothing a starmap name needs
            try:
                self._tap(names.get(character, character), hold=max(delay, 0.02))
                sent.append(character)
            except Exception:
                continue  # a key this keyboard layout does not have
            time.sleep(delay)
        self.log.info(f"ScSetRoute: keyed in '{''.join(sent)}'.", server_only=True)

    def _restore_clipboard(self, previous: str | None) -> None:
        if previous is None or Clipboard is None:
            return
        try:
            with Clipboard() as clipboard:
                clipboard.set_clipboard(previous)
        except Exception:
            pass

    def _debug_shot(self, step: str) -> None:
        """With 'debug_screenshots' on: a picture of the screen after a step,
        kept on this PC only, to see what the game showed when a route failed.
        The newest twelve are kept."""
        if not self._flag("debug_screenshots", False):
            return
        try:
            from PIL import ImageGrab

            folder = os.path.join(self.get_generated_files_dir(), "debug")
            os.makedirs(folder, exist_ok=True)
            image = ImageGrab.grab()
            image.thumbnail((1920, 1080))
            name = time.strftime("%Y%m%d-%H%M%S") + f"-{step}.jpg"
            image.convert("RGB").save(os.path.join(folder, name), quality=70)
            for old in sorted(os.listdir(folder))[:-12]:
                os.remove(os.path.join(folder, old))
            self.log.info(
                f"ScSetRoute: {step}: window in front is '{_foreground_window_title()}'.",
                server_only=True,
            )
        except Exception as e:
            self.log.warning(f"ScSetRoute: no debug picture ({e}).", server_only=True)

    @staticmethod
    def _route_panel() -> tuple[float, bytes] | None:
        """The place on the starmap where the "Quantum Travel" panel appears once
        a route is set: how much of its header is lit (about 0 without the panel)
        and a small grey picture of the destination lines, to see a change.
        None when the screen cannot be read."""
        try:
            from PIL import ImageGrab

            image = ImageGrab.grab().convert("RGB")
            w, h = image.size
            header = image.crop((int(w * 0.716), int(h * 0.222), int(w * 0.858), int(h * 0.262))).resize((140, 24))
            pixels = header.tobytes()
            lit = sum(1 for i in range(0, len(pixels), 3) if min(pixels[i], pixels[i + 1], pixels[i + 2]) > 110)
            lines = image.crop((int(w * 0.69), int(h * 0.29), int(w * 0.86), int(h * 0.38)))
            return lit / (len(pixels) // 3), lines.convert("L").resize((120, 30)).tobytes()
        except Exception:
            return None

    def _run_sequence(self, destination: str, positions: dict) -> None:
        starmap_key = str(self.retrieve_custom_property_value("starmap_key", []) or "f2")
        click_pause = self._number("click_pause", 0.6)

        self._tap(starmap_key)
        time.sleep(self._number("open_pause", 2.5))

        self._click_at(positions["search_box"])
        time.sleep(click_pause)
        previous_clipboard = self._enter_text(destination, tuple(positions["search_box"]))
        time.sleep(self._number("results_pause", 1.5))
        self._debug_shot("1-after-paste")
        # Only now: put back too early, a slow game pastes the old text.
        self._restore_clipboard(previous_clipboard)

        self._click_at(positions["first_result"])
        time.sleep(self._number("route_pause", 4.0))
        self._debug_shot("2-before-set-route")

        # Star Citizen 5.0 sometimes ignores this click. A set route shows as the
        # "Quantum Travel" panel on the right of the starmap: while it is not
        # there, the click is repeated.
        before = self._route_panel()
        self._route_confirmed = None
        for attempt in range(ROUTE_CLICKS):
            self._click_at(positions["route_button"])
            # The game works out the route after this click; closing the map too
            # early can drop it.
            time.sleep(max(click_pause, 1.5))
            after = self._route_panel()
            if before is None or after is None:
                break  # the screen cannot be read: one click, as before
            if after[0] >= ROUTE_PANEL_SHOWN:
                # A panel that was there before the click belongs to an older
                # route: whether this click changed it cannot be seen (the map
                # moves behind it). Not known.
                self._route_confirmed = True if before[0] < ROUTE_PANEL_SHOWN else None
                break
            self._route_confirmed = False
            self.log.warning(f"ScSetRoute: no route after click {attempt + 1}.", server_only=True)
        self._debug_shot("3-after-set-route")

        if self._flag("close_map_after", True):
            self._tap(starmap_key)

    # --- tools ----------------------------------------------------------------

    async def on_transcript_shortcut(self, transcript: str) -> str | None:
        """Called by Core before the model sees a sentence. A plain route
        order is carried out here, every time it is said; the model, asked the
        same thing twice, answers "already set" and presses nothing."""
        destination = route_destination(transcript)
        if destination is None:
            return None
        return await self._ask_or_go(destination)

    @tool(
        name="set_route",
        description="""Sets a quantum travel route in Star Citizen's starmap. Only for a direct order to set a route NOW: "route me to Area18", "plot a course to Port Tressler", "set course for Orison".

Do NOT call it when the user only mentions, plans or guesses a place ("next stop is Lorville", "I think we go to Orison later", "Area18 is nice"), for something already done, or for trade and price questions. When unsure, answer in words and do not call it.""",
        summarize=False,
    )
    async def set_route(self, destination: str) -> tuple[str, str]:
        """
        Args:
            destination: Only the name of the place, as spelled in the starmap, e.g. "Area18", "Port Tressler", "Grim HEX". No verbs or other words from the sentence: for "mark Grim HEX on the map" it is "Grim HEX".
        """
        # Returned twice: once for the AI's history and once to be spoken word
        # for word. Left to reword it, the model has claimed routes and saved
        # positions that never happened.
        text = await self._ask_or_go(destination)
        return text, text

    async def _ask_or_go(self, destination: str) -> str:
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
                + ". Open the starmap, hover the mouse over it and say: "
                + ", ".join(
                    f"'{SAVE_PHRASES[spot]}'" for spot in SPOTS if spot not in positions
                )
                + "."
            )
        if not self._game_in_front():
            return "Star Citizen is not the active window, so nothing was pressed."

        if self._flag("confirm_before_route", True):
            self._pending = (destination, time.monotonic())
            return f"Route to {destination}? Say confirm route."
        return await self._go(destination, positions)

    async def _go(self, destination: str, positions: dict) -> str:
        try:
            await asyncio.to_thread(self._run_sequence, destination, positions)
        except Exception as e:
            self.log.error(f"ScSetRoute: sequence failed: {e}", server_only=True)
            return f"Setting the route failed: {e}"
        confirmed = getattr(self, "_route_confirmed", None)
        if confirmed is True:
            return f"Route set to {destination}."
        if confirmed is False:
            return f"The starmap did not take the route to {destination}. Try again."
        return f"Route steps done for {destination}. Check the starmap result."

    async def _confirm(self, from_model: bool) -> str | None:
        pending, self._pending = self._pending, None
        if pending is None:
            return None
        destination, asked = pending
        age = time.monotonic() - asked
        if age > CONFIRM_MAX_SECONDS:
            return "That route request has expired. Ask for the route again."
        if from_model and age < CONFIRM_MIN_SECONDS:
            self._pending = pending  # still waiting for the user's own yes
            return f"Not confirmed yet. Ask the user: route to {destination}?"
        positions = self._load_positions()
        if any(spot not in positions for spot in SPOTS):
            return "The starmap positions are not set up yet."
        if not self._game_in_front():
            return "Star Citizen is not the active window, so nothing was pressed."
        return await self._go(destination, positions)

    # Confirming is bound to fixed phrases only ("confirm route", "yes", ...).
    # It used to be a tool as well, and the model then called it instead of
    # set_route for a plain "route to Checkmate".
    @command_action(
        label="Confirm route",
        description="Sets the route that set_route asked about.",
        respond="speak",
    )
    async def confirm_route_phrase(self) -> str:
        # None when nothing waits: a stray "yes" then does nothing at all.
        return await self._confirm(from_model=False)

    @command_action(
        label="Cancel route",
        description="Drops the route that is waiting for confirmation.",
        respond="speak",
    )
    def cancel_route(self) -> str:
        waiting, self._pending = self._pending, None
        return "Route cancelled." if waiting else "No route is waiting."

    @command_action(
        label="Test starmap paste",
        description="Opens the starmap, pastes the word 'test' into the search box, says whether it arrived, and closes the map. Sets no route.",
        respond="speak",
    )
    async def test_paste(self) -> str:
        if keyboard is None or mouse is None or Clipboard is None:
            return "Keyboard, mouse or clipboard control is not available."
        positions = self._load_positions()
        if "search_box" not in positions:
            return "The search box position is not saved yet."
        if not self._game_in_front():
            return "Star Citizen is not the active window, so nothing was pressed."
        try:
            await asyncio.to_thread(self._run_paste_test, positions)
        except Exception as e:
            return f"The paste test failed: {e}"
        result = getattr(self, "_entered_with", "")
        if result == "unchecked":
            return "Pasted, but the screen could not be read to check it."
        if result:
            return f"Paste works with {result}."
        return "Paste did not arrive: neither Ctrl V nor Shift Insert put text in the search box."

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
