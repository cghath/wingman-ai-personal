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
