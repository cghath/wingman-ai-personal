"""The passphrase Star Citizen 5.0 asks of every telemetry client ('authorization: Bearer <passphrase>').

The game makes one when Game Telemetry is switched on, shows it in its options and saves it in the player's profile.
Core takes it from `passphrase.txt` in its own telemetry folder when the user put one there, else from the profile
of the game folder it knows. It is sent to the game on loopback and nowhere else, and never logged.
"""
from __future__ import annotations

import os
import re

FILE_NAME = "passphrase.txt"
MAX_LENGTH = 128
PROFILE = ("user", "client", "0", "Profiles", "default", "attributes.xml")
_ATTRIBUTE = re.compile(r'<Attr\b[^>]*\bname="[^"]*TelemetryPassphrase"[^>]*>', re.IGNORECASE)
_VALUE = re.compile(r'\bvalue="([^"]*)"')
_ENTITIES = {"&quot;": '"', "&apos;": "'", "&lt;": "<", "&gt;": ">", "&amp;": "&"}


def _sendable(text: str) -> str:
    """The passphrase when the game would take it (printable ASCII, up to 128 characters), else ''."""
    text = text.strip()
    return text if text and len(text) <= MAX_LENGTH and all(" " <= c <= "~" for c in text) else ""


def from_file(folder: str) -> str:
    try:
        with open(os.path.join(folder, FILE_NAME), encoding="utf-8-sig") as handle:
            return _sendable(handle.readline())
    except OSError:
        return ""


def from_profile(game_path: str, environments: tuple[str, ...] | list[str]) -> str:
    """From the profile the game wrote last: LIVE and PTU each have their own."""
    found: list[tuple[float, str]] = []
    for environment in environments:
        path = os.path.join(game_path, environment, *PROFILE)
        try:
            changed = os.path.getmtime(path)
            with open(path, encoding="utf-8", errors="replace") as handle:
                attribute = _ATTRIBUTE.search(handle.read())
        except OSError:
            continue
        value = _VALUE.search(attribute.group()) if attribute else None
        if value:
            text = value.group(1)
            for entity, character in _ENTITIES.items():
                text = text.replace(entity, character)
            if _sendable(text):
                found.append((changed, _sendable(text)))
    return max(found)[1] if found else ""


def find(folder: str, game_path: str, environments: tuple[str, ...] | list[str]) -> str:
    return from_file(folder) or (from_profile(game_path, environments) if game_path else "")
