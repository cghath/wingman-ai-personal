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
