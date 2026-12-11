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


# Online AI services Core can talk to with the user's own key. The key is
# stored under the same name in Core's secrets.yaml. "custom" is any address
# that speaks the OpenAI format; Core calls that provider local_llm.
ONLINE_SERVICES = ("openai", "openrouter", "google", "mistral", "groq", "cerebras", "xai", "perplexity")
CUSTOM = "custom"
SECRETS_FILE = "secrets.yaml"


# The voices the speech library ships (pocket_tts, its public voice set).
# Wingman fetches a small file for one the first time a Wingman speaks in it.
BUILTIN_VOICES = (
    "alba", "anna", "azelma", "bill_boerst", "caro_davy", "charles", "cosette", "daan", "eponine",
    "estelle", "eve", "fantine", "george", "giovanni", "jane", "javert", "jean", "juergen", "lola",
    "marius", "mary", "michael", "paul", "peter_yearsley", "rafael", "stuart_bell", "vera",
)  # fmt: skip
VOICE_FILES = (".safetensors", ".wav", ".flac")
SAMPLE_FILES = (".flac", ".wav")


def voices_dir() -> str:
    return os.path.join(ROOT, "userdata", "custom_voices")


def list_voices() -> list[dict]:
    """The voices in userdata/custom_voices and the library's own: name, and
    whether a recording to listen to lies next to it."""
    folder = voices_dir()
    names: dict[str, bool] = {name: False for name in BUILTIN_VOICES}
    for file in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        stem, extension = file.split(".", 1)[0], os.path.splitext(file)[1].lower()
        if extension in VOICE_FILES:
            names[stem] = names.get(stem, False) or extension in SAMPLE_FILES
    return [{"name": name, "sample": names[name]} for name in sorted(names)]


def list_wingmen(configs: str) -> list[dict]:
    """Every Wingman file with the voice it speaks in (Pocket TTS)."""
    wingmen = []
    for folder in sorted(os.listdir(configs)):
        path = os.path.join(configs, folder)
        if not os.path.isdir(path):
            continue
        for file in sorted(os.listdir(path)):
            if not file.endswith(".yaml"):
                continue
            data = _load(os.path.join(path, file))
            wingmen.append({
                "file": f"{folder}/{file}",
                "name": f"{data.get('name') or file[:-5]} ({folder})",
                "plain_name": str(data.get("name") or file[:-5]),
                "voice": (data.get("pocket_tts") or {}).get("voice") or "",
                "key": talk_key(data),
                "default": bool(data.get("is_voice_activation_default")),
            })  # fmt: skip
    return wingmen


# Keys offered for push-to-talk. Saved by name: Wingman looks the key up on
# the PC it runs on. Left out on purpose: letters, digits and the keys a
# game needs, and right Ctrl/Alt, which a name alone cannot tell from the left.
TALK_KEYS = (
    "end", "home", "insert", "delete", "page up", "page down", "pause", "scroll lock", "caps lock",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
)  # fmt: skip


def talk_key(data: dict) -> str:
    """The Wingman's push-to-talk key, if it is one plain keyboard key.
    A combination, mouse or joystick button reads as "" (set elsewhere)."""
    bindings = data.get("record_bindings") or []
    if len(bindings) == 1 and bindings[0].get("device") == "keyboard" and len(bindings[0].get("keys") or []) == 1:
        return str(bindings[0]["keys"][0].get("name") or "").lower()
    return ""


def set_talk_key(configs: str, wingman_file: str, key: str) -> None:
    wingmen = {wingman["file"]: wingman for wingman in list_wingmen(configs)}
    if wingman_file not in wingmen:
        raise ValueError("unknown Wingman")
    if key not in TALK_KEYS:
        raise ValueError("unknown key")
    folder = wingman_file.split("/")[0]
    for other in wingmen.values():
        if other["file"] != wingman_file and other["file"].split("/")[0] == folder and other["key"] == key:
            raise ValueError(f"{other['name']} already uses this key")
    path = os.path.join(configs, *wingman_file.split("/"))
    data = _load(path)
    data["record_bindings"] = [{"device": "keyboard", "keys": [{"extended": False, "name": key, "scan_code": None}]}]
    _save(path, data)


MAX_NAME_LENGTH = 30


def clean_wingman_name(name: str) -> str:
    """The name as Wingman accepts it (the same rule as its own rename), or ValueError."""
    import re

    cleaned = " ".join(str(name or "").split())
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 -]*", cleaned):
        raise ValueError("use letters, numbers, spaces and '-' only, starting with a letter or number")
    return cleaned


def rename_wingman(configs: str, wingman_file: str, new_name: str, templates: str | None = None) -> str:
    """Gives a Wingman a new name, the way Wingman's own rename does: the name
    inside its file, the file itself and its picture. Returns the new file.
    The name is also what the Wingman is called by in hands-free mode."""
    new_name = clean_wingman_name(new_name)
    wingmen = {wingman["file"] for wingman in list_wingmen(configs)}
    if wingman_file not in wingmen:
        raise ValueError("unknown Wingman")
    folder, old_file = wingman_file.split("/")
    old_stem = old_file[: -len(".yaml")]
    taken = {file.split("/")[1][: -len(".yaml")].lower() for file in wingmen if file.split("/")[0] == folder}
    if new_name.lower() == old_stem.lower():
        return wingman_file
    if new_name.lower() in taken:
        raise ValueError("another Wingman here already has this name")
    old_path = os.path.join(configs, folder, old_file)
    new_path = os.path.join(configs, folder, new_name + ".yaml")
    data = _load(old_path)
    data["name"] = new_name
    _save(new_path, data)
    os.remove(old_path)
    old_picture = os.path.join(configs, folder, old_stem + ".png")
    if os.path.isfile(old_picture):
        os.replace(old_picture, os.path.join(configs, folder, new_name + ".png"))
    # A Wingman that ships as a template would be created again under its old
    # name on the next start: note the old name as deleted, like Wingman does.
    templates = templates or os.path.join(ROOT, "templates", "configs")
    context_path = os.path.join(configs, "context.yaml")
    if os.path.isfile(context_path):
        context = _load(context_path)
        deleted = context.setdefault("deleted_template_wingmen", {}) or {}
        names = list(deleted.get(folder) or [])
        if os.path.isfile(os.path.join(templates, folder, old_stem + ".template.yaml")) and old_stem not in names:
            names.append(old_stem)
        names = [name for name in names if name != new_name]
        if names:
            deleted[folder] = names
        else:
            deleted.pop(folder, None)
        context["deleted_template_wingmen"] = deleted
        _save(context_path, context)
    return f"{folder}/{new_name}.yaml"


def set_voice(configs: str, wingman_file: str, voice: str) -> None:
    known = {wingman["file"] for wingman in list_wingmen(configs)}
    if wingman_file not in known:
        raise ValueError("unknown Wingman")
    if voice not in {entry["name"] for entry in list_voices()}:
        raise ValueError("unknown voice")
    path = os.path.join(configs, *wingman_file.split("/"))
    data = _load(path)
    data.setdefault("pocket_tts", {})["voice"] = voice
    _save(path, data)


def play_voice(voice: str) -> bool:
    """Plays the voice's sample recording on the default speakers."""
    if voice not in {entry["name"] for entry in list_voices() if entry["sample"]}:
        return False
    import sounddevice
    import soundfile

    for extension in SAMPLE_FILES:
        matches = [f for f in os.listdir(voices_dir()) if f.split(".", 1)[0] == voice and f.lower().endswith(extension)]
        if matches:
            audio, rate = soundfile.read(os.path.join(voices_dir(), matches[0]), dtype="float32")
            sounddevice.play(audio[: int(rate * 12)], rate)  # the first twelve seconds are enough
            sounddevice.wait()
            return True
    return False


CORE_URL = "http://127.0.0.1:49111"
TEST_LINE = "Voice check. All systems are online and ready for launch."


def speak_voice(configs: str, voice: str, text: str = TEST_LINE) -> bool:
    """Has the running Wingman say a line in this voice, with its real speech
    engine: what the voice will sound like in use. Works for every voice,
    also those without a sample recording. Returns when it has been said."""
    import urllib.parse
    import urllib.request

    if voice not in {entry["name"] for entry in list_voices()}:
        return False
    speed = (_load(os.path.join(configs, "defaults.yaml")).get("pocket_tts") or {}).get("speed") or 1.0
    body = {
        "config": {"voice": voice, "speed": float(speed), "output_streaming": True},
        "sound_config": {"play_beep": False, "play_beep_apollo": False, "effects": [], "volume": 1.0},
    }
    request = urllib.request.Request(
        f"{CORE_URL}/voices/preview/pocket-tts?" + urllib.parse.urlencode({"text": text}),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status == 200
    except Exception as error:
        sys.stderr.write(f"Voice test failed: {error}\n")
        return False


def _is_local(endpoint: str) -> bool:
    return "://127.0.0.1" in endpoint or "://localhost" in endpoint


def get_values(configs: str) -> dict:
    """What the launcher shows. Keys are never returned, only whether one is saved."""
    settings = _load(os.path.join(configs, "settings.yaml"))
    defaults = _load(os.path.join(configs, "defaults.yaml"))
    secrets_path = os.path.join(configs, SECRETS_FILE)
    secrets = _load(secrets_path) if os.path.isfile(secrets_path) else {}
    local_llm = defaults.get("local_llm") or {}
    endpoint = local_llm.get("endpoint") or ""
    provider = (defaults.get("features") or {}).get("conversation_provider") or ""
    if provider == "local_llm":
        service = "local" if _is_local(endpoint) or not endpoint else CUSTOM
    else:
        service = provider
    models = {name: (defaults.get(name) or {}).get("conversation_model") or "" for name in ONLINE_SERVICES}
    models[CUSTOM] = local_llm.get("conversation_model") or ""
    saved = [name for name in ONLINE_SERVICES if secrets.get(name)]
    if secrets.get("local_llm"):
        saved.append(CUSTOM)
    return {
        "game_path": (settings.get("star_citizen") or {}).get("game_path") or "",
        "endpoint": endpoint,
        "provider": provider,
        "service": service,
        "models": models,
        "keys_saved": saved,
        "wingmen": list_wingmen(configs),
        "voices": list_voices(),
        "talk_keys": list(TALK_KEYS),
        "hands_free": bool((settings.get("voice_activation") or {}).get("enabled")),
        # A Wingman marked as default answers everything that names nobody.
        "hands_free_default": next(
            (wingman["name"] for wingman in list_wingmen(configs) if wingman.get("default")), ""
        ),
    }


def set_service(configs: str, service: str, model: str, endpoint: str, key: str) -> None:
    """Point Core at an online AI service and store its key, if one was given."""
    path = os.path.join(configs, "defaults.yaml")
    defaults = _load(path)
    features = defaults.setdefault("features", {})
    if service == CUSTOM:
        if not endpoint.startswith(("https://", "http://")):
            raise ValueError("the address must start with https://")
        features["conversation_provider"] = "local_llm"
        local_llm = defaults.setdefault("local_llm", {})
        local_llm["endpoint"] = endpoint
        local_llm["conversation_model"] = model or None
    elif service in ONLINE_SERVICES:
        features["conversation_provider"] = service
        if model:
            defaults.setdefault(service, {})["conversation_model"] = model
    else:
        raise ValueError(f"unknown service {service}")
    _save(path, defaults)
    if key:
        secrets_path = os.path.join(configs, SECRETS_FILE)
        secrets = _load(secrets_path) if os.path.isfile(secrets_path) else {}
        secrets["local_llm" if service == CUSTOM else service] = key
        with open(secrets_path, "w", encoding="utf-8") as f:
            yaml.dump(secrets, f)


def set_hands_free(configs: str, on: bool) -> None:
    """Hands-free listening (Wingman's voice activation). A sentence is then
    answered by the Wingman it names; push-to-talk keeps working."""
    path = os.path.join(configs, "settings.yaml")
    settings = _load(path)
    voice_activation = settings.setdefault("voice_activation", {})
    if bool(voice_activation.get("enabled")) != on:
        voice_activation["enabled"] = on
        _save(path, settings)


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
            or local_llm.get("conversation_model")
        ):
            local_llm["endpoint"] = endpoint
            # A model name left from a custom online service means nothing here.
            local_llm["conversation_model"] = None
            features["conversation_provider"] = "local_llm"
            _save(path, defaults)
        # A helper model that is served by the launcher's model (starter pack)
        # moves with it.
        path = os.path.join(configs, "settings.yaml")
        settings = _load(path)
        llama_cpp = settings.get("llama_cpp") or {}
        if llama_cpp.get("mode") == "server" and llama_cpp.get("support_remote_port") != port:
            if "127.0.0.1" in str(llama_cpp.get("support_remote_host")):
                llama_cpp["support_remote_port"] = port
                _save(path, settings)


def get_runner(configs: str, backend: str) -> bool:
    """Downloads llama-server with Core's own downloader, into userdata."""
    sys.path.insert(0, ROOT)
    from api.interface import LlamaCppSettings
    from services.local_model_manager import LocalModelManager

    settings = _load(os.path.join(configs, "settings.yaml")).get("llama_cpp") or {}
    manager = LocalModelManager(LlamaCppSettings(**settings))
    return bool(manager.download_llama_server_sync(backend))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["get", "set", "set-service", "set-voice", "set-key", "rename", "set-hands-free", "play-voice", "speak-voice", "get-runner"])
    parser.add_argument("--game-path")
    parser.add_argument("--port", type=int)
    parser.add_argument("--service")
    parser.add_argument("--model", default="")
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--wingman", default="")
    parser.add_argument("--voice", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--on", choices=["yes", "no"], default="no")
    parser.add_argument("--backend", choices=["cuda", "vulkan", "cpu"], default="vulkan")
    args = parser.parse_args()
    configs = config_dir()
    if configs is None:
        sys.stdout.write(json.dumps({"missing": True}))
        return 0
    if args.action == "get-runner":
        ok = get_runner(configs, args.backend)
        sys.stdout.write("Model runner ready.\n" if ok else "Model runner download failed.\n")
        return 0 if ok else 1
    if args.action == "play-voice":
        return 0 if play_voice(args.voice) else 1
    if args.action == "speak-voice":
        return 0 if speak_voice(configs, args.voice) else 1
    if args.action == "set-hands-free":
        set_hands_free(configs, args.on == "yes")
    if args.action == "rename":
        try:
            new_file = rename_wingman(configs, args.wingman, args.name)
        except ValueError as error:
            sys.stdout.write(json.dumps({"error": str(error)}))
            return 0
        sys.stdout.write(json.dumps({"file": new_file}))
        return 0
    if args.action == "set-key":
        try:
            set_talk_key(configs, args.wingman, args.key)
        except ValueError as error:
            sys.stdout.write(json.dumps({"error": str(error)}))
            return 0
    if args.action == "set-voice":
        try:
            set_voice(configs, args.wingman, args.voice)
        except ValueError as error:
            sys.stdout.write(json.dumps({"error": str(error)}))
            return 0
    if args.action == "set-service":
        # The key comes on standard input, never as an argument: arguments
        # of a running program can be read by other programs.
        key = sys.stdin.read().strip()
        try:
            set_service(configs, args.service or "", args.model.strip(), args.endpoint.strip(), key)
        except ValueError as error:
            sys.stdout.write(json.dumps({"error": str(error)}))
            return 0
    if args.action == "set":
        set_values(configs, args.game_path, args.port)
    sys.stdout.write(json.dumps(get_values(configs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
