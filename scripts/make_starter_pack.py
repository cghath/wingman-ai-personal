"""Copies this PC's Wingman configs into `starter/` without personal details.

Run with the venv's Python: `venv\Scripts\python.exe scripts\make_starter_pack.py`.
The launcher copies `starter/pack` into `userdata` on a PC that has no
configs yet, so another person starts with the same Wingmen, commands and
skills. Left out or blanked: the game folder, audio devices, the HUD user
name, logs, memory, recorded click positions, the API token and models.
"""

import getpass
import os
import shutil
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts.launcher_config import config_dir, get_values  # noqa: E402

TEXT_FILES = (".yaml", ".yml", ".json", ".txt", ".md", ".migration")
# Caches Core writes again by itself.
# Caches, and above all the stored API keys.
SKIPPED = (".default_voices.json", ".default_azure_voices.json",
           ".default_edge_voices.json", ".default_inworld_voices.json", "secrets.yaml")  # fmt: skip


def blank_personal_settings(path: str, model_port: int | None) -> None:
    with open(path, "r", encoding="utf-8") as f:
        settings = yaml.safe_load(f) or {}
    settings["audio"] = {}
    # The helper model file is not part of the pack, so the helper work goes
    # to the model the launcher starts.
    if model_port and isinstance(settings.get("llama_cpp"), dict):
        settings["llama_cpp"].update(
            mode="server", support_remote_host="http://127.0.0.1", support_remote_port=model_port
        )
    if isinstance(settings.get("star_citizen"), dict):
        settings["star_citizen"]["game_path"] = ""
    for profile in settings.get("hud_profiles") or []:
        if isinstance(profile, dict) and "user_name" in profile:
            profile["user_name"] = ""
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(settings, f, allow_unicode=True, sort_keys=False, width=1000)


def personal_traces(folder: str) -> list[str]:
    """Lines that still name this PC's user or home folder."""
    needles = {getpass.getuser().lower(), os.path.expanduser("~").lower()}
    needles.add(os.path.expanduser("~").replace("\\", "/").lower())
    found = []
    for directory, _, files in os.walk(folder):
        for name in files:
            if not name.endswith(TEXT_FILES):
                continue
            path = os.path.join(directory, name)
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, 1):
                    if any(needle in line.lower() for needle in needles):
                        found.append(f"{os.path.relpath(path, folder)}:{number}")
    return found


def main() -> int:
    source = config_dir()
    if source is None:
        sys.stderr.write("No configs found under userdata/. Start Wingman once first.\n")
        return 1
    version = os.path.basename(os.path.dirname(source))
    pack = os.path.join(ROOT, "starter", "pack")
    target = os.path.join(pack, version, "configs")
    shutil.rmtree(pack, ignore_errors=True)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(*SKIPPED))
    endpoint = get_values(target)["endpoint"]
    port = endpoint.rsplit(":", 1)[-1].split("/")[0] if "127.0.0.1" in endpoint else ""
    blank_personal_settings(
        os.path.join(target, "settings.yaml"), int(port) if port.isdigit() else None
    )
    traces = personal_traces(target)
    if os.path.exists(os.path.join(target, "secrets.yaml")):
        traces.append("secrets.yaml (API keys)")
    if traces:
        shutil.rmtree(pack, ignore_errors=True)
        sys.stderr.write("Personal details left in: " + ", ".join(traces) + "\n")
        return 1
    count = sum(len(files) for _, _, files in os.walk(target))
    sys.stdout.write(f"Starter pack written: {count} files in {target}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
