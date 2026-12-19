"""A compact ship and pilot console on the HUD, opened and closed by voice.

"Open console" shows one small panel that follows Star Citizen's own
telemetry: speed, fuel, boost, what is powered off, the warning lights,
countermeasures, the pilot's vitals and the last telemetry events. With Star
Citizen 5.0 also shields, hull, the quantum drive (a bar that fills while it
spools, READY, a warp tunnel during the jump) and the location from the
stream; before that the location from the game log. "Close console" takes it away.

Timers: "set a timer for ten minutes", "refinery timer for 2 hours", "cancel
the refinery timer". They count down on the console, are announced when they
end whether the console is open or not, and survive a restart.

Command actions only, bound to fixed phrases: the AI is not involved and the
skill adds no tools. It reads what Core already receives; it presses nothing
and never touches the game's memory or files.
"""

import asyncio
import json
import os
import platform
import time
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING

from api.enums import SpeechPriority
from api.interface import SettingsConfig, SkillConfig
from skills.sc_console.dial import cluster_uri
from skills.sc_console.render import BOOST_COLOR, render, speed_trend
from skills.sc_console.status import animated, quantum_phase, strip_uri
from skills.sc_console.timers import parse_cancel, parse_set, spoken_duration
from skills.skill_base import Skill, command_action

if TYPE_CHECKING:
    from wingmen.wingman_context import WingmanContext

PANEL_TITLE = "Console"
SPEAKING_REFRESH_S = 2.0
TIMERS_FILE = "timers.json"
CORNER_FILE = "corner.txt"
MONITOR_FILE = "monitor.txt"
# The user's own pictures for the boost dial's face: face_<row>_<column>.png.
FACES_FOLDER = "faces"
# Clockwise, for "move console" without a corner.
CORNERS = ("top_left", "top_right", "bottom_right", "bottom_left")
MAX_TIMERS = 8
WAITING = {
    "off": "Game telemetry is switched off in Wingman's settings.",
    "waiting": "Waiting for Star Citizen.",
    "game_without_telemetry": "The game runs without telemetry. Quit the RSI Launcher completely "
    "(tray icon too), start it again and restart the game.",
    "connected": "Connected. Data comes once you have spawned.",
    "incompatible": "The game sends telemetry in a shape this Wingman does not know.",
    "unavailable": "This build cannot read the game's telemetry.",
}


def monitor_count() -> int:
    """How many monitors are connected. 1 where it cannot be asked."""
    if platform.system() != "Windows":
        return 1
    try:
        import ctypes

        return max(1, int(ctypes.windll.user32.GetSystemMetrics(80)))  # SM_CMONITORS
    except Exception:
        return 1


def wanted_monitor(said: str, current: int, count: int) -> int | None:
    """The monitor number asked for: a number, a number word, "next" or
    "other". None when it is not one of the connected monitors."""
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "first": 1, "second": 2, "third": 3, "fourth": 4,
             "main": 1, "primary": 1}  # fmt: skip
    said = str(said).strip().lower()
    if said in ("next", "other"):
        return current % count + 1
    number = words.get(said) or (int(said) if said.isdigit() else 0)
    return number if 1 <= number <= count else None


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
        self._speeds: list[tuple[float, float]] = []  # (time, speed) of the last second
        self._frame = 0
        self._timers: list[dict] = []  # {"name": str, "end": unix time}
        self._active = False

    async def prepare(self) -> None:
        await super().prepare()
        self._timers = self._load_timers()
        saved = self._monitor()
        if saved > 1:  # a monitor chosen by voice earlier: the HUD starts on the one from the settings
            await asyncio.to_thread(self._show_hud_on, saved)
        if not self._active:
            self._active = True
            self.wingman.run_in_thread(self._timer_worker)

    def _number(self, prop: str, default: float, low: float, high: float) -> float:
        try:
            value = float(self.retrieve_custom_property_value(prop, []))
        except (TypeError, ValueError):
            return default
        return min(max(value, low), high)

    def _waiting_text(self) -> str:
        status = getattr(self.wingman.sc_telemetry.status, "state", None)
        status = getattr(status, "value", status)
        detail = getattr(self.wingman.sc_telemetry.status, "detail", None)
        if str(status) == "waiting" and detail:  # e.g. the game wants its telemetry passphrase
            return str(detail)
        return WAITING.get(str(status), "No telemetry from the game.")

    async def _draw(self, state: dict | None) -> None:
        if self._group is None:
            return
        # While the Wingman speaks, the console steps back: drawing the panel several times a second
        # in the same program made the voice stutter. It still follows, once every SPEAKING_REFRESH_S.
        now = time.time()
        try:
            speaking = bool(self.wingman.audio.is_playing)
        except Exception:
            speaking = False
        if speaking and state is not None and now - self.__dict__.get("_drawn_at", 0.0) < SPEAKING_REFRESH_S:
            return
        self._drawn_at = now
        try:
            log_state = self.wingman.sc_gamelog.state() if self.wingman.sc_gamelog.available else None
            instruments = ((state or {}).get("vehicle") or {}).get("instruments") or {}
            now = time.time()
            self._frame += 1
            if instruments:
                self._speeds = [s for s in self._speeds if now - s[0] <= 1.2]
                self._speeds.append((now, float(instruments.get("speed", 0.0))))
            else:
                self._speeds = []
            boosting = bool(instruments.get("boost_engaged"))
            trend = speed_trend(self._speeds)
            # Drawn off the event loop: a frame takes tens of milliseconds.
            dial = await asyncio.to_thread(self._dial, instruments, trend, boosting) if instruments else None
            vehicle = (state or {}).get("vehicle")
            status = await asyncio.to_thread(self._status, vehicle) if (dial and vehicle) else None
            text = render(
                state,
                log_state,
                self.wingman.sc_telemetry.recent(3),
                self._waiting_text() if state is None else "",
                motion={
                    "trend": trend,
                    "frame": self._frame,
                    "dial": dial,
                    "status": status,
                },
            )
        except Exception as e:
            self.log.error(f"ScConsole: could not build the panel: {e}", server_only=True)
            return
        shown = (text, boosting)
        if shown != self._shown and await self._group.add_info(
            PANEL_TITLE, text, color=BOOST_COLOR if boosting else None
        ):
            self._shown = shown

    def _dial(self, instruments: dict, trend: int, boosting: bool) -> str | None:
        """The instrument cluster as an image, or None to fall back to bars."""
        if str(self.retrieve_custom_property_value("gauge_style", []) or "dial") != "dial":
            return None
        face = str(self.retrieve_custom_property_value("boost_face", []) or "own")
        try:
            style = getattr(self.wingman.hud.profile, "style", None)
            boost = round(float(instruments.get("boost_reserves", 0.0)), 2)
            # The dials only move by themselves while boosting or burning. Otherwise the frame stays out of
            # it, so the same readings give the same picture and it is drawn once (see _cached).
            moving = boosting or boost <= 0.2
            return self._cached(
                "dial",
                cluster_uri,
                speed=round(float(instruments.get("speed", 0.0))),
                max_speed=self._number("max_speed", 1400, 100, 100000),
                trend=trend,
                fuel=round(float(instruments.get("hydrogen_fuel", 0.0)), 2),
                boost=boost,
                boosting=boosting,
                boost_low=bool(instruments.get("boost_critical")),
                frame=self._frame if moving else 0,
                pilot_face=face == "drawn",
                faces_dir=os.path.join(self.get_generated_files_dir(), FACES_FOLDER) if face == "own" else None,
                text_color=getattr(style, "text_color", None),
                accent_color=getattr(style, "accent_color", None),
            )
        except Exception as e:
            self.log.warning(f"ScConsole: no dial ({e}), showing bars.", server_only=True)
            return None

    def _cached(self, name: str, draw, **values) -> str | None:
        """`draw(**values)`, or the picture from last time when nothing changed."""
        key = repr(sorted(values.items(), key=lambda item: item[0]))
        cache = self.__dict__.setdefault("_pictures", {})
        if cache.get(name, (None, None))[0] != key:
            cache[name] = (key, draw(**values))
        return cache[name][1]

    def _status(self, vehicle: dict) -> str | None:
        """Shields, hull and the quantum drive as an image (Star Citizen 5.0 and later), or None."""
        try:
            quantum, master_mode = vehicle.get("quantum"), vehicle.get("master_mode")
            style = getattr(self.wingman.hud.profile, "style", None)
            phase = quantum_phase(quantum, master_mode)
            # The jump moves on every tick; spooling, calibrating and READY on every second one. Drawing and
            # showing a picture four times a second for minutes takes time away from the voice.
            frame = 0
            if animated(phase, quantum):
                frame = self._frame if phase[0] == "travel" else self._frame // 2
            shields = dict(vehicle.get("shields") or {})
            for key in ("level",):
                if key in shields:
                    shields[key] = round(float(shields[key]), 2)
            shields["faces"] = [round(float(face), 2) for face in shields.get("faces") or []]
            health = vehicle.get("health")
            return self._cached(
                "strip",
                strip_uri,
                shields=shields,
                health=None if health is None else round(float(health), 2),
                quantum={key: (round(value, 2) if isinstance(value, float) and key in ("spool", "calibration")
                               else (round(value) if isinstance(value, float) and key == "eta_seconds" else value))
                         for key, value in (quantum or {}).items()},
                master_mode=master_mode,
                frame=frame,
                text_color=getattr(style, "text_color", None),
                accent_color=getattr(style, "accent_color", None),
            )
        except Exception as e:
            self.log.warning(f"ScConsole: no shield and quantum strip ({e}).", server_only=True)
            return None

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
        anchor = self._corner()
        self._group = self.wingman.hud.group(
            "console",
            anchor=anchor,
            width=int(self._number("width", 380, 240, 900)),
            max_height=1100,  # dials, the shield and quantum strip, vitals, events and timers: more than the usual 400
            typewriter_effect=False,
            auto_fade=False,
        )
        self._shown = ""
        await self._group.show()
        await self._draw(self.wingman.sc_telemetry.state())
        for timer in list(self._timers):
            await self._show_timer(timer)
        self._subscription = self.wingman.sc_telemetry.on_state(
            self._draw, interval=self._number("refresh_seconds", 0.25, 0.2, 10.0)
        )
        if not self.wingman.sc_telemetry.live:
            return "Console open. " + self._waiting_text()
        return "Console open."

    # --- where the console sits ---------------------------------------------------

    def _corner(self) -> str:
        """The corner said last by voice, else the one from the settings."""
        try:
            with open(os.path.join(self.get_generated_files_dir(), CORNER_FILE), encoding="utf-8") as f:
                saved = f.read().strip()
        except OSError:
            saved = ""
        if saved in CORNERS:
            return saved
        chosen = str(self.retrieve_custom_property_value("anchor", []) or "top_right")
        return chosen if chosen in CORNERS else "top_right"

    @command_action(
        label="Move console",
        description="Moves the console to a screen corner: top_left, top_right, bottom_left, bottom_right; left, right, up or down from where it is; or next for the next corner clockwise. Remembered.",
        respond="speak",
    )
    async def move_console(self, corner: str = "next") -> str:
        current = self._corner()
        vertical, horizontal = current.split("_")
        wanted = str(corner).strip().lower().replace(" ", "_")
        if wanted in ("left", "right"):
            wanted = f"{vertical}_{wanted}"
        elif wanted in ("up", "down"):
            wanted = f"{'top' if wanted == 'up' else 'bottom'}_{horizontal}"
        elif wanted == "next":
            wanted = CORNERS[(CORNERS.index(current) + 1) % len(CORNERS)]
        if wanted not in CORNERS:
            return "Unknown corner. Use top left, top right, bottom left or bottom right."
        spoken = wanted.replace("_", " ")
        if wanted == current:
            return f"The console is already at the {spoken}."
        try:
            with open(os.path.join(self.get_generated_files_dir(), CORNER_FILE), "w", encoding="utf-8") as f:
                f.write(wanted)
        except OSError as e:
            self.log.error(f"ScConsole: could not save the corner: {e}", server_only=True)
        if self._group is not None:
            await self._group.update(anchor=wanted)
        if self._subscription is None:
            return f"The console will open at the {spoken}."
        return f"Console moved to the {spoken}."

    def _monitor(self) -> int:
        """The monitor said last by voice, else the one from Wingman's settings."""
        try:
            with open(os.path.join(self.get_generated_files_dir(), MONITOR_FILE), encoding="utf-8") as f:
                return max(1, int(f.read().strip()))
        except (OSError, ValueError):
            return max(1, int(getattr(self.settings.hud_server, "screen", 1) or 1))

    def _show_hud_on(self, monitor: int) -> bool:
        """Asks Wingman's overlay to draw on this monitor. Blocking: call it in a thread."""
        hud = self.settings.hud_server
        url = f"http://{hud.host}:{hud.port}/settings/update?" + urllib.parse.urlencode({"screen": monitor})
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=3) as response:
                return response.status == 200
        except Exception as e:
            self.log.error(f"ScConsole: the overlay did not switch monitors: {e}", server_only=True)
            return False

    @command_action(
        label="Move console to a monitor",
        description="Moves the overlay, and the console with it, to another monitor: a number (1 is the main one), or next. Remembered.",
        respond="speak",
    )
    async def move_console_monitor(self, monitor: str = "next") -> str:
        count = await asyncio.to_thread(monitor_count)
        if count < 2:
            return "I only see one monitor."
        current = min(self._monitor(), count)
        wanted = wanted_monitor(monitor, current, count)
        if wanted is None:
            return f"There are {count} monitors. Say a number from one to {count}."
        if wanted == current:
            return f"The console is already on monitor {wanted}."
        if not await asyncio.to_thread(self._show_hud_on, wanted):
            return "The overlay did not switch monitors."
        try:
            with open(os.path.join(self.get_generated_files_dir(), MONITOR_FILE), "w", encoding="utf-8") as f:
                f.write(str(wanted))
        except OSError as e:
            self.log.error(f"ScConsole: could not save the monitor: {e}", server_only=True)
        return f"Console on monitor {wanted}."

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

    # --- timers -----------------------------------------------------------------

    def _timers_path(self) -> str:
        return os.path.join(self.get_generated_files_dir(), TIMERS_FILE)

    def _load_timers(self) -> list[dict]:
        try:
            with open(self._timers_path(), "r", encoding="utf-8") as f:
                stored = json.load(f)
        except (OSError, ValueError):
            return []
        now = time.time()
        return [
            {"name": str(timer["name"])[:40], "end": float(timer["end"])}
            for timer in (stored if isinstance(stored, list) else [])
            if isinstance(timer, dict) and "name" in timer
            # One that ended while Wingman was off is not announced late.
            and isinstance(timer.get("end"), (int, float)) and timer["end"] > now
        ][:MAX_TIMERS]

    def _save_timers(self) -> None:
        try:
            with open(self._timers_path(), "w", encoding="utf-8") as f:
                json.dump(self._timers, f, indent=2)
        except OSError as e:
            self.log.error(f"ScConsole: could not save the timers: {e}", server_only=True)

    @staticmethod
    def _title(timer: dict) -> str:
        return timer["name"].capitalize()

    def _label(self, timer: dict) -> str:
        """'Timer', 'Timer 2', 'Refinery timer'."""
        title = self._title(timer)
        return title if timer["name"].startswith("timer") else f"{title} timer"

    async def _show_timer(self, timer: dict) -> None:
        """On the console, if it is open. The HUD counts down by itself."""
        if self._group is None or self._subscription is None:
            return
        remaining = timer["end"] - time.time()
        if remaining > 0:
            await self._group.show_timer(self._title(timer), remaining, auto_close=True)

    async def _set_timer(self, seconds: int, name: str) -> str:
        if not name:
            taken = {timer["name"] for timer in self._timers}
            name = next(n for n in ["timer"] + [f"timer {i}" for i in range(2, 99)] if n not in taken)
        existing = next((timer for timer in self._timers if timer["name"] == name), None)
        if existing is None and len(self._timers) >= MAX_TIMERS:
            return f"There are already {MAX_TIMERS} timers. Cancel one first."
        timer = existing or {"name": name}
        timer["end"] = time.time() + seconds
        if existing is None:
            self._timers.append(timer)
        self._save_timers()
        await self._show_timer(timer)
        return f"{self._label(timer)} {'reset to' if existing else 'set for'} {spoken_duration(seconds)}."

    async def _cancel_timers(self, which: str) -> str:
        if not self._timers:
            return "No timer is running."
        if which == "*":
            gone = list(self._timers)
        elif which:
            gone = [timer for timer in self._timers if timer["name"] == which]
            if not gone:
                names = ", ".join(self._title(timer) for timer in self._timers)
                return f"There is no {which} timer. Running: {names}."
        else:
            gone = [self._timers[-1]]
        for timer in gone:
            self._timers.remove(timer)
            if self._group is not None:
                await self._group.remove_info(self._title(timer))
        self._save_timers()
        if len(gone) == 1:
            return f"{self._title(gone[0])} cancelled."
        return f"{len(gone)} timers cancelled."

    async def on_transcript_shortcut(self, transcript: str) -> str | None:
        """Called by Core before the model sees a sentence: timer orders are
        carried out here, so the model cannot claim a timer it never set."""
        order = parse_set(transcript)
        if order:
            return await self._set_timer(*order)
        which = parse_cancel(transcript)
        if which is not None:
            return await self._cancel_timers(which)
        return None

    @command_action(
        label="Timer status",
        description="Says which console timers are running and how long each has left.",
        respond="speak",
    )
    def timer_status(self) -> str:
        now = time.time()
        running = [timer for timer in self._timers if timer["end"] > now]
        if not running:
            return "No timer is running."
        return " ".join(
            f"{self._title(timer)}: {spoken_duration(self._rounded(timer['end'] - now))} left."
            for timer in sorted(running, key=lambda timer: timer["end"])
        )

    @staticmethod
    def _rounded(seconds: float) -> int:
        """To the minute once more than two minutes are left: easier to hear."""
        return max(1, int(seconds)) if seconds < 120 else int(round(seconds / 60)) * 60

    async def _timer_worker(self) -> None:
        while self._active:
            await asyncio.sleep(1)
            if not self._active:
                break
            try:
                now = time.time()
                for timer in [timer for timer in self._timers if timer["end"] <= now]:
                    self._timers.remove(timer)
                    self._save_timers()
                    line = f"{self._label(timer)} is done."
                    await self.wingman.hud.show_message(self.wingman.name, line, duration=15.0)
                    await self.wingman.tts.speak(line, priority=SpeechPriority.EVENT)
            except Exception as e:
                self.log.error(f"ScConsole: timer check failed: {e}", server_only=True)

    async def unload(self) -> None:
        self._active = False
        self._close()
        await super().unload()
