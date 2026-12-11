"""Switches of this personal build. Edit here, restart Core.

DISABLED_SKILLS: skill folder names (under skills/ or custom_skills/) that
this build treats as not installed. They are not listed, not offered to any
Wingman and cannot be imported, even if a config file names them. The code
stays in the repository so upstream updates merge without conflicts; to get
one back, remove its name from the set.
"""

import os

# No-AI mode: set by the launcher (WINGMAN_NO_AI=1). Fixed phrases, routes,
# macros, the console and timers work as always; a sentence none of them
# takes gets NO_AI_REPLY instead of a call to a language model.
NO_AI_REPLY = "That is not one of my commands."


def no_ai() -> bool:
    return os.environ.get("WINGMAN_NO_AI") == "1"


DISABLED_SKILLS: frozenset[str] = frozenset(
    {
        # Gives the AI power over the PC or the network.
        "file_manager",
        "control_windows",
        "api_request",
        # Not wanted.
        "sc_accountant",
        "radio_chatter",
        "auto_screenshot",
        # Other games and services the user does not use.
        "spotify",
        "msfs2020_control",
        "ats_telemetry",
        "image_generation",
    }
)


def skill_disabled(skill_module_or_folder: str) -> bool:
    """True for 'file_manager', 'skills.file_manager.main' or a path to it."""
    parts = (
        skill_module_or_folder.replace("\\", "/").replace(".", "/").strip("/").split("/")
    )
    return any(part in DISABLED_SKILLS for part in parts)


def without_wingman_name(transcript: str, name: str) -> str:
    """The sentence without the Wingman's name in front of it: "Red, route to
    Gaslight" -> "route to Gaslight". Hands-free, every order starts with the
    name, whatever the Wingman is called, and the skills' own patterns know
    none of them. Only a name at the very start (or after one word such as
    "hey") is taken off: "Route to Red Wind" keeps its place name."""
    import re

    from services.name_match import find_name, words_of

    found = find_name(words_of(transcript), name)
    if found is None or found[0] > 1:
        return transcript
    words = list(re.finditer(r"[\w'-]+", transcript))
    if found[1] >= len(words):
        return transcript  # nothing but the name
    return transcript[words[found[1]].start():]
