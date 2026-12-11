"""Wingman Launcher: one window instead of two command prompts.

Starts and stops the local AI model (llama-server) and Wingman AI Core, shows
whether each is running, and has a settings page for the model file, the
graphics card, the port and the game folder. On a PC where Wingman is not
installed yet it offers to install it (Python environment and packages).

Only the standard library is used, so the launcher can be built into a single
exe that needs no Python (see scripts/build_launcher.py). Everything it runs
stays on this machine: 127.0.0.1 only.
"""

import ctypes
import glob
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

if getattr(sys, "frozen", False):
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))

USERDATA = os.path.join(ROOT, "userdata")
SETTINGS_FILE = os.path.join(USERDATA, "launcher.json")
LOG_DIR = os.path.join(USERDATA, "launcher-logs")
STARTER_PACK = os.path.join(ROOT, "starter", "pack")
VENV_PYTHON = os.path.join(ROOT, "venv", "Scripts", "python.exe")
CORE_URL = "http://127.0.0.1:49111"
PYTHON_VERSION = (3, 11)
PYTHON_DOWNLOAD = "https://www.python.org/downloads/release/python-3119/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# The AI services of the Settings page: id (as scripts/launcher_config.py
# knows it) and label. "local" is the model the launcher starts itself.
AI_SERVICES = (
    ("local", "Local model on this PC"),
    ("none", "No AI (fixed commands only)"),
    ("openai", "OpenAI"),
    ("openrouter", "OpenRouter (many providers, also Claude)"),
    ("google", "Google Gemini"),
    ("mistral", "Mistral"),
    ("groq", "Groq"),
    ("cerebras", "Cerebras"),
    ("xai", "xAI"),
    ("perplexity", "Perplexity"),
    ("custom", "Other service (OpenAI-compatible address)"),
)

DEFAULT_SETTINGS = {
    # Start llama-server together with Wingman. Off for an API-key provider.
    "use_local_model": True,
    # No language model at all: Wingman only takes its fixed commands.
    "no_ai": False,
    # Voices chosen while Wingman was running, written to its files before
    # the next start: Wingman file -> voice.
    "pending_voices": {},
    "pending_keys": {},  # likewise for push-to-talk keys: Wingman file -> key
    "pending_hands_free": "",  # likewise for hands-free listening: "on", "off" or "" (no change)
    "model_path": "",
    "port": 1240,
    "context": 32768,
    # Hardware ID of the graphics card for the model and for Wingman's speech
    # recognition. Empty: let them choose.
    "gpu": "",
}


# --- settings and commands (no window needed; covered by tests) ---------------


def load_settings(path: str = SETTINGS_FILE) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        for key, default in DEFAULT_SETTINGS.items():
            if isinstance(stored.get(key), type(default)):
                settings[key] = stored[key]
    if not 1024 <= settings["port"] <= 65535:
        settings["port"] = DEFAULT_SETTINGS["port"]
    if not 2048 <= settings["context"] <= 1_000_000:
        settings["context"] = DEFAULT_SETTINGS["context"]
    return settings


def save_settings(settings: dict, path: str = SETTINGS_FILE) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)


def find_model_server(userdata: str = USERDATA) -> str | None:
    """llama-server as Wingman downloaded it: the NVIDIA build if there is
    one, then Vulkan (any card), then the processor-only build."""
    base = os.path.join(userdata, "models", "local-ai")
    for backend in ("cuda", "vulkan", "cpu"):
        found = sorted(
            glob.glob(os.path.join(base, f"llama-server-*-{backend}", "llama-server.exe"))
        )
        if found:
            return found[-1]
    return None


def has_configs(userdata: str = USERDATA) -> bool:
    return bool(glob.glob(os.path.join(userdata, "*", "configs", "settings.yaml")))


def apply_starter_pack(pack: str = STARTER_PACK, userdata: str = USERDATA) -> bool:
    """On a PC without Wingman configs, copy the starter pack in: the same
    Wingmen, commands and skills as the PC the pack was made on. Never
    touches configs that exist."""
    if has_configs(userdata) or not os.path.isdir(pack):
        return False
    shutil.copytree(pack, userdata, dirs_exist_ok=True)
    return True


def model_command(server: str, settings: dict) -> list[str]:
    return [
        server,
        "-m", settings["model_path"],
        "--host", "127.0.0.1",
        "--port", str(settings["port"]),
        "-ngl", "99",
        "-c", str(settings["context"]),
        "--parallel", "1",
        "--jinja",
        "--reasoning", "off",
    ]  # fmt: skip


def process_environment(settings: dict) -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    if settings.get("gpu"):
        env["CUDA_VISIBLE_DEVICES"] = settings["gpu"]
    if settings.get("no_ai"):
        env["WINGMAN_NO_AI"] = "1"
    else:
        env.pop("WINGMAN_NO_AI", None)
    return env


def list_graphics_cards() -> list[tuple[str, str]]:
    """(hardware ID, label) of each NVIDIA card. Empty without nvidia-smi."""
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=uuid,name,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW,
        ).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return []
    cards = []
    for line in output.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 3 and parts[0].startswith("GPU-"):
            memory = parts[2].replace(" MiB", "")
            size = f"{round(int(memory) / 1024)} GB" if memory.isdigit() else parts[2]
            cards.append((parts[0], f"{parts[1]} ({size})"))
    return cards


def url_answers(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            # Read to the end: closing with unread data resets the connection,
            # which Core logs as an error every time.
            response.read()
            return response.status == 200
    except Exception:
        return False


def find_python() -> str | None:
    """A Python of the version Wingman needs, to create the environment with."""
    wanted = "%d.%d" % PYTHON_VERSION
    probe = "import sys; print(sys.executable)"
    for command in (["py", f"-{wanted}", "-c", probe], ["python", "-c", probe]):
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW
            )
            path = result.stdout.strip()
            if result.returncode != 0 or not os.path.isfile(path):
                continue
            version = subprocess.run(
                [path, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW,
            ).stdout.strip()  # fmt: skip
            if version == wanted:
                return path
        except (OSError, subprocess.SubprocessError):
            continue
    return None


# --- child processes -----------------------------------------------------------


class KillOnExitJob:
    """A Windows job: every process put in it ends when the launcher ends,
    however that happens, so no model keeps a graphics card occupied."""

    def __init__(self) -> None:
        self.handle = None
        if sys.platform != "win32":
            return
        try:
            from ctypes import wintypes

            class BasicLimits(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IoCounters(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in "abcdef"]

            class ExtendedLimits(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", BasicLimits),
                    ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
            ]  # fmt: skip
            kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            handle = kernel32.CreateJobObjectW(None, None)
            limits = ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # kill on job close
            if handle and kernel32.SetInformationJobObject(
                handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                self.handle = handle
                self._assign = kernel32.AssignProcessToJobObject
        except Exception:
            self.handle = None

    def add(self, process: subprocess.Popen) -> None:
        if self.handle:
            try:
                self._assign(self.handle, int(process._handle))
            except Exception:
                pass


class Child:
    """One background program whose output goes to a log file and a queue."""

    def __init__(self, name: str, lines: "queue.Queue[tuple[str, str]]", job: KillOnExitJob):
        self.name = name
        self.lines = lines
        self.job = job
        self.process: subprocess.Popen | None = None

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, command: list[str], env: dict, cwd: str = ROOT) -> None:
        os.makedirs(LOG_DIR, exist_ok=True)
        self.process = subprocess.Popen(
            command, cwd=cwd, env=env, creationflags=NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )  # fmt: skip
        self.job.add(self.process)
        threading.Thread(target=self._pump, args=(self.process,), daemon=True).start()

    def _pump(self, process: subprocess.Popen) -> None:
        path = os.path.join(LOG_DIR, f"{self.name}.log")
        with open(path, "w", encoding="utf-8", errors="replace") as log:
            for raw in iter(process.stdout.readline, b""):
                line = ANSI.sub("", raw.decode("utf-8", errors="replace")).rstrip()
                log.write(line + "\n")
                log.flush()
                self.lines.put((self.name, line))
        self.lines.put((self.name, f"--- {self.name} stopped (code {process.wait()}) ---"))

    def stop(self, timeout: float = 8.0) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            process.kill()


# --- window --------------------------------------------------------------------


def run_window() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText

    lines: "queue.Queue[tuple[str, str]]" = queue.Queue()
    job = KillOnExitJob()
    model = Child("model", lines, job)
    core = Child("wingman", lines, job)
    installer = Child("install", lines, job)
    runner = Child("download", lines, job)
    state = {
        "settings": load_settings(),
        "wanted": False,  # the user pressed Start and not yet Stop
        "restart": False,  # Wingman has been shut down for a restart and is to be started again
        "model_up": False,
        "core_up": False,
        "busy": False,
    }

    root = tk.Tk()
    root.title("Wingman Launcher")
    root.geometry("860x520")
    root.minsize(760, 420)
    icon = os.path.join(ROOT, "assets", "wingman-ai.ico")
    if os.path.isfile(icon):
        try:
            root.iconbitmap(icon)
        except tk.TclError:
            pass

    top = ttk.Frame(root, padding=12)
    top.pack(fill="x")
    status_labels = {}
    for row, (key, title) in enumerate((("model", "AI model"), ("core", "Wingman"))):
        dot = tk.Label(top, text="\u25cf", fg="#999999", font=("Segoe UI", 14))
        dot.grid(row=row, column=0, padx=(0, 6))
        ttk.Label(top, text=title, width=10, font=("Segoe UI", 10, "bold")).grid(
            row=row, column=1, sticky="w"
        )
        text = ttk.Label(top, text="Stopped")
        text.grid(row=row, column=2, sticky="w")
        status_labels[key] = (dot, text)
    top.columnconfigure(2, weight=1)

    buttons = ttk.Frame(top)
    buttons.grid(row=0, column=3, rowspan=2, sticky="e")
    start_button = ttk.Button(buttons, text="Start", width=12)
    stop_button = ttk.Button(buttons, text="Stop", width=12)
    restart_button = ttk.Button(buttons, text="Restart Wingman", width=16)
    settings_button = ttk.Button(buttons, text="Settings", width=12)
    for column, button in enumerate((start_button, restart_button, stop_button, settings_button)):
        button.grid(row=0, column=column, padx=3)

    hint = ttk.Label(root, text="", padding=(12, 0), wraplength=720, foreground="#8a5a00")
    hint.pack(fill="x")

    log_box = ScrolledText(root, height=12, state="disabled", font=("Consolas", 9), wrap="word")
    log_box.pack(fill="both", expand=True, padx=12, pady=(6, 4))
    bottom = ttk.Frame(root, padding=(12, 0, 12, 10))
    bottom.pack(fill="x")
    ttk.Button(
        bottom, text="Open log folder", command=lambda: os.startfile(LOG_DIR)
        if os.path.isdir(LOG_DIR) else None,
    ).pack(side="left")  # fmt: skip
    show_model = tk.BooleanVar(value=False)
    ttk.Checkbutton(bottom, text="Show the AI model's output too", variable=show_model).pack(
        side="right"
    )

    def say(text: str) -> None:
        log_box.configure(state="normal")
        log_box.insert("end", text + "\n")
        if int(log_box.index("end-1c").split(".")[0]) > 1500:
            log_box.delete("1.0", "400.0")
        log_box.see("end")
        log_box.configure(state="disabled")

    def set_status(key: str, color: str, text: str) -> None:
        dot, label = status_labels[key]
        dot.configure(fg=color)
        label.configure(text=text)

    def installed() -> bool:
        return os.path.isfile(VENV_PYTHON)

    def model_problem() -> str | None:
        settings = state["settings"]
        if not settings["use_local_model"]:
            return None
        if not settings["model_path"]:
            return "No AI model file is chosen yet. Open Settings and pick a .gguf file."
        if not os.path.isfile(settings["model_path"]):
            return f"The AI model file was not found: {settings['model_path']}"
        return None

    # --- start / stop ---

    def start_model_if_ready() -> None:
        settings = state["settings"]
        if not settings["use_local_model"] or model.running() or state["model_up"]:
            return
        if runner.running():
            return  # still unpacking
        if model_problem():
            return
        server = find_model_server()
        if server is None:
            return
        say("Starting the AI model...")
        model.start(model_command(server, settings), process_environment(settings),
                    cwd=os.path.dirname(server))  # fmt: skip

    def start() -> None:
        if not installed():
            install()
            return
        problem = model_problem()
        if problem:
            messagebox.showwarning("Wingman Launcher", problem)
            return
        settings = state["settings"]
        os.makedirs(USERDATA, exist_ok=True)  # makes Wingman keep its data here
        try:
            if apply_starter_pack():
                say("First start: the starter settings (Wingmen, commands, skills) were copied in.")
        except OSError as e:
            say(f"The starter settings could not be copied: {e}")
        if settings["use_local_model"] and find_model_server() is None and not runner.running():
            if not has_configs():
                messagebox.showinfo(
                    "Wingman Launcher",
                    "Wingman has no settings yet. Switch off the local AI model in Settings, "
                    "start Wingman once, then switch it on again.",
                )
                return
            backend = "cuda" if list_graphics_cards() else "vulkan"
            if not messagebox.askyesno(
                "Wingman Launcher",
                "The program that runs AI models (llama.cpp) is not on this PC yet.\n\n"
                "Download it now from github.com/ggml-org/llama.cpp? "
                "This is a few hundred MB and happens once.",
            ):
                return
            say("Downloading the model runner. The AI model starts when it is finished.")
            runner.start(
                [VENV_PYTHON, os.path.join(ROOT, "scripts", "launcher_config.py"),
                 "get-runner", "--backend", backend],
                process_environment(settings),
            )  # fmt: skip
        state["wanted"] = True
        if settings["use_local_model"]:
            sync_config(port=settings["port"])
            start_model_if_ready()
        if not core.running() and not state["core_up"]:
            pending = settings.get("pending_voices") or {}
            if pending:
                for file, voice in pending.items():
                    config_tool("set-voice", "--wingman", str(file), "--voice", str(voice))
                settings["pending_voices"] = {}
            if settings.get("pending_hands_free") in ("on", "off"):
                config_tool("set-hands-free", "--on", "yes" if settings["pending_hands_free"] == "on" else "no")
                settings["pending_hands_free"] = ""
                save_settings(settings)
            pending_keys = settings.get("pending_keys") or {}
            if pending_keys:
                for file, key in pending_keys.items():
                    answer = config_tool("set-key", "--wingman", str(file), "--key", str(key))
                    if answer.get("error"):
                        say(f"The talk key was not changed: {answer['error']}.")
                settings["pending_keys"] = {}
                save_settings(settings)
            say("Starting Wingman...")
            core.start([VENV_PYTHON, "main.py"], process_environment(settings))

    def shut_wingman_down() -> None:
        """Wingman only, not the AI model. Runs in a worker thread."""
        if state["core_up"]:
            try:  # a clean exit also stops Wingman's own helper programs
                request = urllib.request.Request(CORE_URL + "/shutdown", method="POST")
                urllib.request.urlopen(request, timeout=3).close()
                for _ in range(40):
                    if not core.running() and not url_answers(CORE_URL + "/docs", 0.5):
                        break
                    time.sleep(0.25)
            except Exception:
                pass
        core.stop()

    def stop() -> None:
        state["wanted"] = False
        state["restart"] = False
        say("Stopping...")

        def work() -> None:
            shut_wingman_down()
            model.stop()
            lines.put(("launcher", "Stopped."))

        threading.Thread(target=work, daemon=True).start()

    def restart_wingman() -> None:
        """Stop and start Wingman while the AI model stays loaded: a change
        to Wingman takes effect without waiting for the model again."""
        if state["restart"]:
            return
        say("Restarting Wingman (the AI model stays loaded)...")

        def work() -> None:
            shut_wingman_down()
            state["restart"] = True  # picked up by refresh(), on the window's own thread

        threading.Thread(target=work, daemon=True).start()

    # --- config values kept in Wingman's own files ---

    def config_tool(*arguments: str, secret: str = "") -> dict:
        """`secret` (an API key) goes to the tool on standard input, never as
        an argument and never into a log."""
        if not installed():
            return {"missing": True}
        try:
            result = subprocess.run(
                [VENV_PYTHON, os.path.join(ROOT, "scripts", "launcher_config.py"), *arguments],
                input=secret, capture_output=True, text=True, timeout=30, cwd=ROOT,
                creationflags=NO_WINDOW,
            )  # fmt: skip
            return json.loads(result.stdout)
        except Exception:
            return {"missing": True}

    def sync_config(port: int | None = None, game_path: str | None = None) -> None:
        """Wingman's files are only written while Wingman is stopped."""
        if state["core_up"] or core.running():
            return
        arguments = ["set"]
        if port is not None:
            arguments += ["--port", str(port)]
        if game_path is not None:
            arguments += ["--game-path", game_path]
        config_tool(*arguments)

    # --- first-time install ---

    def install() -> None:
        if installer.running():
            return
        python = find_python()
        wanted = "%d.%d" % PYTHON_VERSION
        if python is None:
            if messagebox.askyesno(
                "Wingman Launcher",
                f"Wingman needs Python {wanted}, which was not found on this PC.\n\n"
                "Open the Python download page? Install it with the option "
                "'Add python.exe to PATH' ticked, then press Install again.",
            ):
                webbrowser.open(PYTHON_DOWNLOAD)
            return
        if not messagebox.askyesno(
            "Wingman Launcher",
            "Install Wingman's packages into this folder now?\n\n"
            "This downloads several GB from the Python package index and can "
            "take 10 to 30 minutes.",
        ):
            return
        venv = os.path.join(ROOT, "venv")
        pip_install = (
            f'"{python}" -m venv "{venv}" && "{VENV_PYTHON}" -m pip install --upgrade pip'
            f' && "{VENV_PYTHON}" -m pip install -r requirements.txt'
        )
        say("Installing. Leave this window open until it says it is finished.")
        installer.start(["cmd", "/d", "/s", "/c", pip_install], dict(os.environ))

    # --- settings page ---

    def open_settings() -> None:
        settings = state["settings"]
        running = state["core_up"] or core.running()
        try:
            if installed() and not running:
                os.makedirs(USERDATA, exist_ok=True)
                apply_starter_pack()  # so the AI service can be chosen before the first start
        except OSError:
            pass
        page = tk.Toplevel(root)
        page.title("Settings")
        page.transient(root)
        page.grab_set()
        page.resizable(False, False)
        frame = ttk.Frame(page, padding=14)
        frame.pack(fill="both", expand=True)

        use_model = tk.BooleanVar(value=settings["use_local_model"])
        model_path = tk.StringVar(value=settings["model_path"])
        port = tk.StringVar(value=str(settings["port"]))
        context = tk.StringVar(value=str(settings["context"]))
        cards = [("", "Let Wingman choose")] + list_graphics_cards()
        if settings["gpu"] and settings["gpu"] not in [card[0] for card in cards]:
            cards.append((settings["gpu"], f"Saved card (not found now): {settings['gpu']}"))
        card = tk.StringVar(
            value=next(label for uuid, label in cards if uuid == settings["gpu"])
        )
        stored = config_tool("get")
        game_path = tk.StringVar(value=stored.get("game_path", ""))
        labels = dict(AI_SERVICES)
        current = stored.get("service") if stored.get("service") in labels else "local"
        if settings["no_ai"]:
            current = "none"
        service = tk.StringVar(value=labels[current])
        models = dict(stored.get("models") or {})
        model_name = tk.StringVar(value=models.get(current, ""))
        address = tk.StringVar(value=stored.get("endpoint", "") if current == "custom" else "")
        api_key = tk.StringVar(value="")
        key_note = tk.StringVar(value="")
        can_change_service = not stored.get("missing") and not running

        def service_id() -> str:
            return next(key for key, label in AI_SERVICES if label == service.get())

        def row(index: int, label: str, widget, extra=None, note: str = "") -> None:
            ttk.Label(frame, text=label).grid(row=index * 2, column=0, sticky="w", pady=(8, 0))
            widget.grid(row=index * 2, column=1, sticky="we", padx=6, pady=(8, 0))
            if extra is not None:
                extra.grid(row=index * 2, column=2, pady=(8, 0))
            if note:
                ttk.Label(frame, text=note, foreground="#666666", wraplength=430).grid(
                    row=index * 2 + 1, column=1, columnspan=2, sticky="w", padx=6
                )

        def browse_model() -> None:
            chosen = filedialog.askopenfilename(
                parent=page, title="Choose the AI model file",
                filetypes=[("GGUF model", "*.gguf"), ("All files", "*.*")],
            )  # fmt: skip
            if chosen:
                model_path.set(os.path.normpath(chosen))

        def browse_game() -> None:
            chosen = filedialog.askdirectory(parent=page, title="Choose the Star Citizen folder")
            if chosen:
                game_path.set(os.path.normpath(chosen))

        service_box = ttk.Combobox(
            frame, textvariable=service, values=[label for _, label in AI_SERVICES], state="readonly",
        )  # fmt: skip
        service_note = (
            "Local needs no key. An online service uses your own key and its prices. "
            "No AI: only the fixed commands, routes, macros, console and timers; no questions."
        )
        if stored.get("missing"):
            service_note = "Install Wingman first."
        elif running:
            service_note = "Stop Wingman to change the AI service or its key."
        row(0, "AI service", service_box, note=service_note)
        online = ttk.Frame(frame)
        online.columnconfigure(1, weight=1)
        ttk.Label(online, text="Model").grid(row=0, column=0, sticky="w")
        model_entry = ttk.Entry(online, textvariable=model_name, width=46)
        model_entry.grid(row=0, column=1, sticky="we", padx=6)
        address_label = ttk.Label(online, text="Address")
        address_entry = ttk.Entry(online, textvariable=address, width=46)
        ttk.Label(online, text="API key").grid(row=2, column=0, sticky="w", pady=(6, 0))
        key_entry = ttk.Entry(online, textvariable=api_key, width=46, show="\u2022")
        key_entry.grid(row=2, column=1, sticky="we", padx=6, pady=(6, 0))
        ttk.Label(online, textvariable=key_note, foreground="#666666", wraplength=430).grid(
            row=3, column=1, sticky="w", padx=6
        )
        online.grid(row=2, column=1, columnspan=2, sticky="we", padx=0, pady=(4, 0))

        def show_service(*_):
            chosen = service_id()
            if chosen in ("local", "none"):
                online.grid_remove()
            else:
                online.grid()
                model_name.set(models.get(chosen, ""))
                if chosen == "custom":
                    address_label.grid(row=1, column=0, sticky="w", pady=(6, 0))
                    address_entry.grid(row=1, column=1, sticky="we", padx=6, pady=(6, 0))
                else:
                    address_label.grid_remove()
                    address_entry.grid_remove()
                saved = chosen in (stored.get("keys_saved") or [])
                key_note.set(
                    "A key is saved. Leave empty to keep it." if saved
                    else "Paste your key here. It is stored on this PC only, in Wingman's secrets file."
                )
            use_model.set(chosen == "local")

        service_box.bind("<<ComboboxSelected>>", show_service)
        show_service()
        if not can_change_service:
            for widget in (service_box, model_entry, address_entry, key_entry):
                widget.configure(state="disabled")
        row(2, "Model file", ttk.Entry(frame, textvariable=model_path, width=58),
            ttk.Button(frame, text="Browse...", command=browse_model),
            "A .gguf chat model that supports tools. It must fit into the card's memory.")  # fmt: skip
        row(3, "Graphics card", ttk.Combobox(
            frame, textvariable=card, values=[label for _, label in cards], state="readonly",
        ), note="Used for the AI model and for speech recognition. Pick the card the "
                "game does not use, if you have two.")  # fmt: skip
        row(4, "Port", ttk.Entry(frame, textvariable=port, width=10),
            note="Change only if another program already uses this port.")  # fmt: skip
        row(5, "Context size", ttk.Entry(frame, textvariable=context, width=10),
            note="How much conversation the model holds at once, in tokens. "
                 "Smaller needs less card memory.")  # fmt: skip
        game_entry = ttk.Entry(frame, textvariable=game_path, width=58)
        game_button = ttk.Button(frame, text="Browse...", command=browse_game)
        game_note = "The folder that contains LIVE, for example C:\\Games\\StarCitizen."
        if stored.get("missing"):
            game_note = "Available after Wingman has been started once."
        elif running:
            game_note = "Stop Wingman to change the game folder."
        if stored.get("missing") or running:
            game_entry.configure(state="disabled")
            game_button.configure(state="disabled")
        row(6, "Star Citizen folder", game_entry, game_button, game_note)

        # Voices: one per Wingman. Choices are collected here and written on Save.
        wingmen = list(stored.get("wingmen") or [])
        voice_names = [entry["name"] for entry in stored.get("voices") or []]
        with_sample = {entry["name"] for entry in stored.get("voices") or [] if entry.get("sample")}
        chosen_voices = {wingman["file"]: wingman["voice"] for wingman in wingmen}
        chosen_voices.update({
            file: voice for file, voice in (settings.get("pending_voices") or {}).items() if file in chosen_voices
        })  # fmt: skip
        wingman_pick = tk.StringVar(value=next(
            (w["name"] for w in wingmen if w["file"].startswith("Star Citizen/") and not w["file"].endswith("/ATC.yaml")),
            wingmen[0]["name"] if wingmen else "",
        ))  # fmt: skip
        voice_pick = tk.StringVar()
        voice_frame = ttk.Frame(frame)
        wingman_box = ttk.Combobox(voice_frame, textvariable=wingman_pick, state="readonly", width=24,
                                   values=[w["name"] for w in wingmen])  # fmt: skip
        voice_box = ttk.Combobox(voice_frame, textvariable=voice_pick, state="readonly", width=18, values=voice_names)
        test_button = ttk.Button(voice_frame, text="Test voice")
        stop_voice_button = ttk.Button(voice_frame, text="Stop voice", state="disabled")
        wingman_box.pack(side="left")
        ttk.Label(voice_frame, text="speaks as").pack(side="left", padx=6)
        voice_box.pack(side="left")
        test_button.pack(side="left", padx=(6, 2))
        stop_voice_button.pack(side="left")

        def picked_file() -> str:
            return next((w["file"] for w in wingmen if w["name"] == wingman_pick.get()), "")

        def show_wingman_voice(*_):
            voice_pick.set(chosen_voices.get(picked_file(), ""))
            show_test()

        def show_test(*_):
            if picked_file():
                chosen_voices[picked_file()] = voice_pick.get()
            testable = bool(voice_pick.get()) and (state["core_up"] or voice_pick.get() in with_sample)
            test_button.configure(state="normal" if testable else "disabled")

        playing: list = []  # the sample that is playing, if any

        def stop_sample(*_) -> None:
            was_speaking = False
            while playing:
                process = playing.pop()
                if process.poll() is None:
                    process.terminate()
                    was_speaking = True
            if was_speaking and state["core_up"]:
                # A line Wingman itself is speaking goes on after its request ends: stop that too.
                def hush() -> None:
                    try:
                        request = urllib.request.Request(CORE_URL + "/stop-playback", method="POST")
                        urllib.request.urlopen(request, timeout=3).close()
                    except Exception:
                        pass

                threading.Thread(target=hush, daemon=True).start()

        def test_voice() -> None:
            stop_sample()  # one voice at a time
            voice = voice_pick.get()
            # With Wingman running it speaks a line in the voice itself, which
            # works for every voice. Without it, a sample recording plays.
            action = "speak-voice" if state["core_up"] else "play-voice"
            if voice and installed() and (state["core_up"] or voice in with_sample):
                # In the background: it plays for a few seconds.
                playing.append(subprocess.Popen(
                    [VENV_PYTHON, os.path.join(ROOT, "scripts", "launcher_config.py"), action, "--voice", voice],
                    cwd=ROOT, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ))  # fmt: skip

        # Picking another voice or Wingman, or closing the page, ends the sample.
        wingman_box.bind("<<ComboboxSelected>>", lambda event: (stop_sample(), show_wingman_voice()))
        voice_box.bind("<<ComboboxSelected>>", lambda event: (stop_sample(), show_test()))
        page.bind("<Destroy>", lambda event: stop_sample() if event.widget is page else None)
        test_button.configure(command=test_voice)
        stop_voice_button.configure(command=stop_sample)

        def watch_sample() -> None:
            """Stop voice is only clickable while a sample plays."""
            if not page.winfo_exists():
                return
            active = any(process.poll() is None for process in playing)
            stop_voice_button.configure(state="normal" if active else "disabled")
            page.after(300, watch_sample)

        watch_sample()
        show_wingman_voice()
        voice_note = (
            "With Wingman running, Test voice has it speak a line in that voice. "
            "Without it, only voices with a sample recording can be tested."
        )
        if stored.get("missing") or not wingmen:
            voice_note = "Available after Wingman has been started once."
        elif running:
            voice_note = "Test voice speaks a line in the chosen voice. To keep a new voice, stop Wingman first, then save."
        if not wingmen:
            wingman_box.configure(state="disabled")
            voice_box.configure(state="disabled")
        row(7, "Voice", voice_frame, note=voice_note)

        # Push-to-talk key of the Wingman picked in the Voice row.
        chosen_keys = {wingman["file"]: wingman.get("key", "") for wingman in wingmen}
        chosen_keys.update({
            file: key for file, key in (settings.get("pending_keys") or {}).items() if file in chosen_keys
        })  # fmt: skip
        key_pick = tk.StringVar()
        key_frame = ttk.Frame(frame)
        key_owner = ttk.Label(key_frame, text="")
        key_box = ttk.Combobox(key_frame, textvariable=key_pick, state="readonly", width=14,
                               values=[key.title() for key in stored.get("talk_keys") or []])  # fmt: skip
        key_owner.pack(side="left")
        key_box.pack(side="left", padx=6)

        def show_wingman_key(*_):
            key_owner.configure(text=f"{wingman_pick.get()}: hold" if wingman_pick.get() else "")
            key_pick.set(chosen_keys.get(picked_file(), "").title())

        def keep_key(*_):
            if picked_file():
                chosen_keys[picked_file()] = key_pick.get().lower()

        wingman_box.bind("<<ComboboxSelected>>", show_wingman_key, add="+")
        key_box.bind("<<ComboboxSelected>>", keep_key)
        show_wingman_key()
        if not wingmen:
            key_box.configure(state="disabled")
        row(8, "Talk key", key_frame, note=(
            "The key to hold while speaking, for the Wingman picked above. Pick one the game does not use. "
            "Empty: it is a key combination or a mouse or joystick button, set in the Wingman's file."
        ))  # fmt: skip
        # Hands-free: Wingman listens all the time and answers who is called by name.
        hands_free_now = bool(stored.get("hands_free"))
        if settings.get("pending_hands_free") in ("on", "off"):
            hands_free_now = settings["pending_hands_free"] == "on"
        hands_free = tk.BooleanVar(value=hands_free_now)
        hands_free_box = ttk.Checkbutton(frame, text="Listen all the time and answer when called by name",
                                         variable=hands_free)  # fmt: skip
        hands_free_note = (
            'Say the name first: "Computer, landing gear". Sentences without a name are ignored. '
            "The talk keys keep working. Shift+X mutes the microphone. Best with a headset."
        )
        if stored.get("hands_free_default"):
            hands_free_note = (
                f"{stored['hands_free_default']} is set as the default and answers everything you say, "
                "also without its name. The talk keys keep working. Shift+X mutes the microphone."
            )
        if stored.get("missing"):
            hands_free_box.configure(state="disabled")
            hands_free_note = "Available after Wingman has been started once."
        row(9, "Hands-free", hands_free_box, note=hands_free_note)

        # The name of the Wingman picked in the Voice row: what it is called by.
        chosen_names = {wingman["file"]: wingman.get("plain_name", "") for wingman in wingmen}
        name_pick = tk.StringVar()
        name_entry = ttk.Entry(frame, textvariable=name_pick, width=24)

        def show_wingman_name(*_):
            name_pick.set(chosen_names.get(picked_file(), ""))

        def keep_name(*_):
            if picked_file():
                chosen_names[picked_file()] = name_pick.get()

        wingman_box.bind("<<ComboboxSelected>>", show_wingman_name, add="+")
        name_pick.trace_add("write", keep_name)
        show_wingman_name()
        name_note = (
            "What the Wingman picked above is called, also in hands-free mode. An unusual name is "
            "triggered by accident less often than a common word. Its saved memories stay under the old name."
        )
        if running or not wingmen:
            name_entry.configure(state="disabled")
            name_note = "Stop Wingman to rename one." if wingmen else "Available after Wingman has been started once."
        row(10, "Name", name_entry, note=name_note)
        frame.columnconfigure(1, weight=1)

        def save() -> None:
            try:
                new_port, new_context = int(port.get()), int(context.get())
            except ValueError:
                messagebox.showwarning("Settings", "Port and context size must be numbers.",
                                       parent=page)  # fmt: skip
                return
            if not 1024 <= new_port <= 65535 or not 2048 <= new_context <= 1_000_000:
                messagebox.showwarning(
                    "Settings", "The port must be between 1024 and 65535, the context size "
                    "at least 2048.", parent=page,
                )  # fmt: skip
                return
            chosen = service_id()
            if can_change_service and chosen not in ("local", "none"):
                if not api_key.get().strip() and chosen not in (stored.get("keys_saved") or []):
                    if chosen != "custom":
                        messagebox.showwarning("Settings", "Enter the API key for this service.",
                                               parent=page)  # fmt: skip
                        return
                answer = config_tool(
                    "set-service", "--service", chosen, "--model", model_name.get().strip(),
                    "--endpoint", address.get().strip(), secret=api_key.get().strip(),
                )  # fmt: skip
                api_key.set("")
                if answer.get("error") or answer.get("missing"):
                    messagebox.showwarning(
                        "Settings", "The AI service was not saved: "
                        + str(answer.get("error", "Wingman's settings were not found.")), parent=page,
                    )  # fmt: skip
                    return
            settings.update(
                no_ai=chosen == "none",
                use_local_model=use_model.get(),
                model_path=model_path.get().strip().strip('"'),
                port=new_port,
                context=new_context,
                gpu=next(uuid for uuid, label in cards if label == card.get()),
            )
            changed_voices = {
                wingman["file"]: chosen_voices.get(wingman["file"], "")
                for wingman in wingmen
                if chosen_voices.get(wingman["file"], "") not in ("", wingman["voice"])
            }
            changed_keys = {
                wingman["file"]: chosen_keys.get(wingman["file"], "")
                for wingman in wingmen
                if chosen_keys.get(wingman["file"], "") not in ("", wingman.get("key", ""))
            }
            for file, key in changed_keys.items():
                folder = file.split("/")[0]
                clash = next((w["name"] for w in wingmen if w["file"] != file and w["file"].split("/")[0] == folder
                              and chosen_keys.get(w["file"], "") == key), None)  # fmt: skip
                if clash:
                    messagebox.showwarning("Settings", f"{clash} already uses {key.title()} as its talk key. "
                                           "Pick a different key for one of them.", parent=page)  # fmt: skip
                    return
            renames = {
                wingman["file"]: " ".join(chosen_names.get(wingman["file"], "").split())
                for wingman in wingmen
                if " ".join(chosen_names.get(wingman["file"], "").split()) not in ("", wingman.get("plain_name", ""))
            }
            if running:
                renames = {}
            for file, new_name in renames.items():
                answer = config_tool("rename", "--wingman", file, "--name", new_name)
                if answer.get("error") or not answer.get("file"):
                    messagebox.showwarning(
                        "Settings", f"The name '{new_name}' was not saved: "
                        + str(answer.get("error", "Wingman's settings were not found.")) + ".", parent=page,
                    )  # fmt: skip
                    return
                # What else was changed for this Wingman now belongs to its new file.
                for changes in (changed_voices, changed_keys):
                    if file in changes:
                        changes[answer["file"]] = changes.pop(file)
                for pending in ("pending_voices", "pending_keys"):
                    if file in (settings.get(pending) or {}):
                        settings[pending][answer["file"]] = settings[pending].pop(file)
                say(f"Renamed to {new_name}.")
            hands_free_changed = not stored.get("missing") and hands_free.get() != hands_free_now
            if hands_free_changed and running:
                settings["pending_hands_free"] = "on" if hands_free.get() else "off"
                say("Hands-free " + ("on" if hands_free.get() else "off") + " saved. It takes effect after Restart Wingman.")
            if changed_keys and running:
                settings["pending_keys"] = {**settings.get("pending_keys", {}), **changed_keys}
                say("New talk key saved. It takes effect after Restart Wingman.")
            if changed_voices and running:
                # Wingman owns its files while it runs: keep the choice for its next start.
                settings["pending_voices"] = {**settings.get("pending_voices", {}), **changed_voices}
                say("New voice saved. It takes effect after Restart Wingman.")
            save_settings(settings)
            if not stored.get("missing") and not running:
                for file, voice in changed_voices.items():
                    config_tool("set-voice", "--wingman", file, "--voice", voice)
                for file, key in changed_keys.items():
                    config_tool("set-key", "--wingman", file, "--key", key)
                if hands_free_changed:
                    config_tool("set-hands-free", "--on", "yes" if hands_free.get() else "no")
                    settings["pending_hands_free"] = ""
                    save_settings(settings)
                sync_config(game_path=game_path.get().strip())
                if chosen == "local":
                    sync_config(port=new_port)
            page.destroy()
            if state["wanted"] or state["core_up"] or state["model_up"]:
                say("Settings saved. They apply after Stop and Start.")
            else:
                say("Settings saved.")

        actions = ttk.Frame(frame)
        actions.grid(row=20, column=0, columnspan=3, sticky="e", pady=(16, 0))
        ttk.Button(actions, text="Save", command=save).pack(side="left", padx=4)
        ttk.Button(actions, text="Cancel", command=page.destroy).pack(side="left")

    # --- regular updates ---

    def check_health() -> None:
        port = state["settings"]["port"]
        while True:
            state["model_up"] = url_answers(f"http://127.0.0.1:{port}/health")
            state["core_up"] = url_answers(CORE_URL + "/docs")
            port = state["settings"]["port"]
            time.sleep(2)

    def refresh() -> None:
        try:
            while True:
                name, line = lines.get_nowait()
                if name != "model" or show_model.get() or line.startswith("---"):
                    say(line if name == "launcher" else f"[{name}] {line}")
                if name == "install" and line.startswith("---"):
                    if installed() and line.endswith("(code 0) ---"):
                        say("Installed. Open Settings to pick a model file, then press Start.")
                    else:
                        say("The installation did not finish. The lines above say why.")
        except queue.Empty:
            pass

        settings = state["settings"]
        if state["wanted"]:
            start_model_if_ready()
        if not settings["use_local_model"]:
            set_status(
                "model", "#999999",
                "Not used (no AI mode)" if settings["no_ai"] else "Not used (online AI service)",
            )  # fmt: skip
        elif state["model_up"]:
            name = os.path.basename(settings["model_path"]) if model.running() else "started elsewhere"
            set_status("model", "#2e9e44", f"Running on port {settings['port']} ({name})")
        elif model.running():
            set_status("model", "#e0a000", "Loading the model...")
        else:
            set_status("model", "#999999", "Stopped")
        if state["core_up"]:
            set_status("core", "#2e9e44", "Running" if core.running() else "Running (started elsewhere)")
        elif core.running():
            set_status("core", "#e0a000", "Starting...")
        else:
            set_status("core", "#999999", "Stopped")

        active = core.running() or model.running() or state["core_up"]
        if not installed():
            start_button.configure(text="Install", state="disabled" if installer.running() else "normal")
            hint.configure(text="Wingman is not installed in this folder yet. Press Install.")
        else:
            # Wingman alone can be started while the AI model is still loaded.
            wingman_active = core.running() or state["core_up"] or state["restart"]
            start_button.configure(text="Start", state="disabled" if wingman_active else "normal")
            hint.configure(text=model_problem() or "")
        stop_button.configure(state="normal" if active or state["wanted"] else "disabled")
        restart_button.configure(
            state="normal" if installed() and (core.running() or state["core_up"]) and not state["restart"] else "disabled"
        )
        if state["restart"] and not core.running() and not state["core_up"]:
            state["restart"] = False
            start()
        root.after(400, refresh)

    def on_close() -> None:
        if core.running() or model.running():
            if not messagebox.askyesno(
                "Wingman Launcher", "Closing the launcher stops Wingman and the AI model. Close?"
            ):
                return
            try:
                request = urllib.request.Request(CORE_URL + "/shutdown", method="POST")
                urllib.request.urlopen(request, timeout=2).close()
                core.process.wait(6)
            except Exception:
                pass
            core.stop(2)
            model.stop(2)
        root.destroy()

    start_button.configure(command=start)
    stop_button.configure(command=stop)
    restart_button.configure(command=restart_wingman)
    settings_button.configure(command=open_settings)
    root.protocol("WM_DELETE_WINDOW", on_close)
    threading.Thread(target=check_health, daemon=True).start()
    say(f"Folder: {ROOT}")
    refresh()
    root.mainloop()


if __name__ == "__main__":
    run_window()
