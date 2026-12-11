import json
import os

import launcher


def test_settings_fall_back_to_defaults_for_bad_values(tmp_path):
    path = tmp_path / "launcher.json"
    path.write_text(
        json.dumps({"port": 80, "context": "big", "model_path": "m.gguf", "gpu": 3}),
        encoding="utf-8",
    )
    settings = launcher.load_settings(str(path))
    assert settings["model_path"] == "m.gguf"
    assert settings["port"] == launcher.DEFAULT_SETTINGS["port"]
    assert settings["context"] == launcher.DEFAULT_SETTINGS["context"]
    assert settings["gpu"] == ""


def test_settings_survive_a_save(tmp_path):
    path = str(tmp_path / "sub" / "launcher.json")
    settings = dict(launcher.DEFAULT_SETTINGS, model_path="m.gguf", port=1300)
    launcher.save_settings(settings, path)
    assert launcher.load_settings(path) == settings


def test_model_server_prefers_the_nvidia_build(tmp_path):
    base = tmp_path / "models" / "local-ai"
    for backend in ("cpu", "vulkan", "cuda"):
        folder = base / f"llama-server-b1-{backend}"
        folder.mkdir(parents=True)
        (folder / "llama-server.exe").write_bytes(b"")
    assert os.path.basename(
        os.path.dirname(launcher.find_model_server(str(tmp_path)))
    ) == "llama-server-b1-cuda"
    assert launcher.find_model_server(str(tmp_path / "nothing")) is None


def test_model_only_listens_on_this_machine_and_card_is_pinned():
    settings = dict(launcher.DEFAULT_SETTINGS, model_path="m.gguf", port=1300, gpu="GPU-x")
    command = launcher.model_command("server.exe", settings)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--port") + 1] == "1300"
    assert launcher.process_environment(settings)["CUDA_VISIBLE_DEVICES"] == "GPU-x"


def test_starter_pack_only_fills_a_pc_without_configs(tmp_path):
    pack = tmp_path / "pack" / "1_0_0" / "configs"
    pack.mkdir(parents=True)
    (pack / "settings.yaml").write_text("from: pack", encoding="utf-8")
    userdata = tmp_path / "userdata"
    userdata.mkdir()

    assert launcher.apply_starter_pack(str(tmp_path / "pack"), str(userdata)) is True
    mine = userdata / "1_0_0" / "configs" / "settings.yaml"
    mine.write_text("from: me", encoding="utf-8")
    assert launcher.apply_starter_pack(str(tmp_path / "pack"), str(userdata)) is False
    assert mine.read_text(encoding="utf-8") == "from: me"


def _configs(tmp_path):
    import yaml

    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "settings.yaml").write_text("star_citizen: {game_path: ''}\n", encoding="utf-8")
    (configs / "defaults.yaml").write_text(
        yaml.safe_dump(
            {
                "features": {"conversation_provider": "local_llm"},
                "local_llm": {"endpoint": "http://127.0.0.1:1240/v1"},
                "openrouter": {"conversation_model": "a/b", "endpoint": "https://openrouter.ai/api/v1"},
            }
        ),
        encoding="utf-8",
    )
    return str(configs)


def test_an_online_service_is_selected_and_its_key_is_never_handed_back(tmp_path):
    from scripts import launcher_config

    configs = _configs(tmp_path)
    assert launcher_config.get_values(configs)["service"] == "local"

    launcher_config.set_service(configs, "openrouter", "c/d", "", "made-up-key")
    values = launcher_config.get_values(configs)
    assert values["service"] == "openrouter" and values["models"]["openrouter"] == "c/d"
    assert values["keys_saved"] == ["openrouter"]
    assert "made-up-key" not in json.dumps(values)

    # Saving again without a key keeps the stored one.
    launcher_config.set_service(configs, "openrouter", "c/d", "", "")
    assert launcher_config.get_values(configs)["keys_saved"] == ["openrouter"]


def test_going_back_to_the_local_model_points_core_at_it_again(tmp_path):
    from scripts import launcher_config

    configs = _configs(tmp_path)
    launcher_config.set_service(configs, "custom", "some-model", "https://example.invalid/v1", "k")
    assert launcher_config.get_values(configs)["service"] == "custom"

    launcher_config.set_values(configs, None, 1300)
    values = launcher_config.get_values(configs)
    assert values["service"] == "local" and values["endpoint"] == "http://127.0.0.1:1300/v1"
    assert values["models"]["custom"] == ""


def test_a_wingman_gets_a_new_voice_and_only_known_ones(tmp_path, monkeypatch):
    import pytest
    import yaml

    from scripts import launcher_config

    configs = tmp_path / "configs"
    (configs / "Star Citizen").mkdir(parents=True)
    wingman = configs / "Star Citizen" / "Computer.yaml"
    wingman.write_text(yaml.safe_dump({"name": "Computer", "pocket_tts": {"voice": "jane"}}), encoding="utf-8")
    voices = tmp_path / "voices"
    voices.mkdir()
    for file in ("jane.model.safetensors", "en-tom.model.safetensors", "en-tom.flac"):
        (voices / file).write_bytes(b"")
    monkeypatch.setattr(launcher_config, "voices_dir", lambda: str(voices))

    monkeypatch.setattr(launcher_config, "BUILTIN_VOICES", ("jane",))
    assert launcher_config.list_voices() == [{"name": "en-tom", "sample": True}, {"name": "jane", "sample": False}]
    assert launcher_config.list_wingmen(str(configs)) == [
        {"file": "Star Citizen/Computer.yaml", "name": "Computer (Star Citizen)", "plain_name": "Computer", "voice": "jane",
         "key": "", "default": False}
    ]

    launcher_config.set_voice(str(configs), "Star Citizen/Computer.yaml", "en-tom")
    assert yaml.safe_load(wingman.read_text(encoding="utf-8"))["pocket_tts"]["voice"] == "en-tom"
    with pytest.raises(ValueError):
        launcher_config.set_voice(str(configs), "Star Citizen/Computer.yaml", "no-such-voice")
    with pytest.raises(ValueError):
        launcher_config.set_voice(str(configs), "../secrets.yaml", "en-tom")


def test_a_talk_key_is_set_and_not_shared_within_a_folder(tmp_path):
    import pytest
    import yaml

    from scripts import launcher_config

    folder = tmp_path / "configs" / "Star Citizen"
    folder.mkdir(parents=True)

    def binding(key):
        return [{"device": "keyboard", "keys": [{"extended": False, "name": key, "scan_code": None}]}]

    for name, key in (("Computer", "end"), ("ATC", "delete")):
        (folder / f"{name}.yaml").write_text(
            yaml.safe_dump({"name": name, "record_bindings": binding(key)}), encoding="utf-8"
        )
    configs = str(tmp_path / "configs")

    launcher_config.set_talk_key(configs, "Star Citizen/Computer.yaml", "insert")
    saved = yaml.safe_load((folder / "Computer.yaml").read_text(encoding="utf-8"))
    assert saved["record_bindings"] == binding("insert")
    assert {w["name"]: w["key"] for w in launcher_config.list_wingmen(configs)} == {
        "ATC (Star Citizen)": "delete",
        "Computer (Star Citizen)": "insert",
    }
    with pytest.raises(ValueError):
        launcher_config.set_talk_key(configs, "Star Citizen/Computer.yaml", "delete")  # ATC has it
    with pytest.raises(ValueError):
        launcher_config.set_talk_key(configs, "Star Citizen/Computer.yaml", "w")  # not offered


def test_hands_free_listening_is_switched_in_the_settings_file(tmp_path):
    import yaml

    from scripts import launcher_config

    settings = tmp_path / "settings.yaml"
    settings.write_text(yaml.safe_dump({"voice_activation": {"enabled": False, "sensitivity": 0.5}}), encoding="utf-8")

    launcher_config.set_hands_free(str(tmp_path), True)
    assert yaml.safe_load(settings.read_text(encoding="utf-8"))["voice_activation"] == {"enabled": True, "sensitivity": 0.5}
    launcher_config.set_hands_free(str(tmp_path), False)
    assert yaml.safe_load(settings.read_text(encoding="utf-8"))["voice_activation"]["enabled"] is False


def test_a_wingman_is_renamed_with_its_file_and_picture(tmp_path):
    import pytest
    import yaml

    from scripts import launcher_config

    configs = tmp_path / "configs"
    folder = configs / "Star Citizen"
    folder.mkdir(parents=True)
    for name in ("Computer", "ATC"):
        (folder / f"{name}.yaml").write_text(yaml.safe_dump({"name": name, "prompt": "p"}), encoding="utf-8")
    (folder / "Computer.png").write_bytes(b"picture")
    (configs / "context.yaml").write_text(yaml.safe_dump({"deleted_template_wingmen": {}}), encoding="utf-8")
    templates = tmp_path / "templates"
    (templates / "Star Citizen").mkdir(parents=True)
    (templates / "Star Citizen" / "Computer.template.yaml").write_text("name: Computer", encoding="utf-8")

    new_file = launcher_config.rename_wingman(str(configs), "Star Citizen/Computer.yaml", " Jarvis ", str(templates))

    assert new_file == "Star Citizen/Jarvis.yaml"
    assert not (folder / "Computer.yaml").exists() and not (folder / "Computer.png").exists()
    assert yaml.safe_load((folder / "Jarvis.yaml").read_text(encoding="utf-8")) == {"name": "Jarvis", "prompt": "p"}
    assert (folder / "Jarvis.png").read_bytes() == b"picture"
    # the shipped Computer must not come back on the next start
    context = yaml.safe_load((configs / "context.yaml").read_text(encoding="utf-8"))
    assert context["deleted_template_wingmen"] == {"Star Citizen": ["Computer"]}

    with pytest.raises(ValueError):
        launcher_config.rename_wingman(str(configs), "Star Citizen/Jarvis.yaml", "atc", str(templates))  # taken
    with pytest.raises(ValueError):
        launcher_config.rename_wingman(str(configs), "Star Citizen/Jarvis.yaml", "../x", str(templates))
    assert (folder / "Jarvis.yaml").exists()
