"""Reads and writes the few Wingman config values the launcher shows.

Run by the launcher with the venv's Python (the launcher itself has no YAML
library): `get` prints JSON, `set` changes values. Only files under
`userdata/<version>/configs` are touched, and only while Core is stopped.
"""

import argparse
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def config_dir() -> str | None:
    """The newest `userdata/<version>/configs` folder, if Core made one."""
    base = os.path.join(ROOT, "userdata")
    found = [
        os.path.join(base, name, "configs")
        for name in (os.listdir(base) if os.path.isdir(base) else [])
        if os.path.isfile(os.path.join(base, name, "configs", "settings.yaml"))
    ]
    return max(found, key=os.path.getmtime) if found else None


def _load(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _save(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False, width=1000)


def get_values(configs: str) -> dict:
    settings = _load(os.path.join(configs, "settings.yaml"))
    defaults = _load(os.path.join(configs, "defaults.yaml"))
    return {
        "game_path": (settings.get("star_citizen") or {}).get("game_path") or "",
        "endpoint": (defaults.get("local_llm") or {}).get("endpoint") or "",
        "provider": (defaults.get("features") or {}).get("conversation_provider") or "",
    }


def set_values(configs: str, game_path: str | None, port: int | None) -> None:
    if game_path is not None:
        path = os.path.join(configs, "settings.yaml")
        settings = _load(path)
        star_citizen = settings.setdefault("star_citizen", {})
        if star_citizen.get("game_path") != game_path:
            star_citizen["game_path"] = game_path
            star_citizen["plays"] = bool(game_path)
            _save(path, settings)
    if port is not None:
        path = os.path.join(configs, "defaults.yaml")
        defaults = _load(path)
        endpoint = f"http://127.0.0.1:{port}/v1"
        local_llm = defaults.setdefault("local_llm", {})
        features = defaults.setdefault("features", {})
        if (
            local_llm.get("endpoint") != endpoint
            or features.get("conversation_provider") != "local_llm"
        ):
            local_llm["endpoint"] = endpoint
            features["conversation_provider"] = "local_llm"
            _save(path, defaults)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["get", "set"])
    parser.add_argument("--game-path")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    configs = config_dir()
    if configs is None:
        sys.stdout.write(json.dumps({"missing": True}))
        return 0
    if args.action == "set":
        set_values(configs, args.game_path, args.port)
    sys.stdout.write(json.dumps(get_values(configs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
