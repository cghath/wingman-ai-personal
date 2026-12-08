"""Compare local models on the co-pilot's main job: picking the right action.

For each model it starts llama-server on the RTX 3060 (same settings as
start-local-model.cmd), sends every sentence in cases.yaml with the real
Star Citizen command list from your Computer.yaml plus the route skill's
tools, and checks what the model decided to do.

Run from the wingman folder:
    venv\\Scripts\\python.exe evals\\run_eval.py
    venv\\Scripts\\python.exe evals\\run_eval.py --repeats 5 --models 4b-q8

It talks to the model directly, not through Wingman: no microphone, no
speech recognition, no keys pressed, no game needed. What it leaves out is
listed under "Limits" in the printed report.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
LM_MODELS = Path(os.environ["USERPROFILE"]) / ".lmstudio" / "models"
MODELS = {
    "4b-q8": LM_MODELS / "lmstudio-community" / "Qwen3.5-4B-GGUF" / "Qwen3.5-4B-Q8_0.gguf",
    "9b-q4": LM_MODELS / "lmstudio-community" / "Qwen3.5-9B-GGUF" / "Qwen3.5-9B-Q4_K_M.gguf",
}
APPDATA = Path(os.environ["APPDATA"]) / "ShipBit" / "WingmanAI"
SERVER = APPDATA / "models" / "local-ai" / "llama-server-b9488-cuda" / "llama-server.exe"
GPU_3060 = "GPU-a27afe8f-2809-710e-7ef4-1af68b3e4834"
PAGE_PORT = 8765  # the progress page: http://127.0.0.1:8765
PORT = 1235  # not 1234, so a model you have running for Wingman is left alone
BASE = f"http://127.0.0.1:{PORT}"

ROUTE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "set_route",
            "description": 'Sets a quantum travel route in Star Citizen\'s starmap to a destination the user names now ("route me to Area18", "plot a course to Port Tressler"). Not for trade or price questions, and not when the user only mentions a place.',
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {
                        "type": "string",
                        "description": 'Name of the place as it is spelled in the starmap, e.g. "Area18", "Port Tressler", "Seraphim Station".',
                    }
                },
                "required": ["destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_starmap_position",
            "description": "One-time setup for set_route: remembers where the mouse pointer is right now as one of the three starmap click spots. Only when the user asks to save a starmap position.",
            "parameters": {
                "type": "object",
                "properties": {
                    "spot": {
                        "type": "string",
                        "description": 'Which spot the mouse is on: "search_box", "first_result" or "route_button".',
                    }
                },
                "required": ["spot"],
            },
        },
    },
]


# --- live progress page -------------------------------------------------------

STATE = {"phase": "starting", "models": [], "total": 0, "repeats": 0, "rows": {}, "report": None}
STATE_LOCK = threading.Lock()


def set_state(**changes) -> None:
    with STATE_LOCK:
        STATE.update(changes)


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/state":
            with STATE_LOCK:
                body = json.dumps(STATE).encode()
            kind = "application/json"
        elif self.path == "/":
            body = (HERE / "progress.html").read_bytes()
            kind = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def start_page() -> ThreadingHTTPServer | None:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PAGE_PORT), PageHandler)
    except OSError as e:
        print(f"Progress page not started (port {PAGE_PORT}): {e}")
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Progress page: http://127.0.0.1:{PAGE_PORT}", flush=True)
    return server


def find_configs() -> Path:
    versions = sorted(p for p in APPDATA.iterdir() if (p / "configs").is_dir())
    return versions[-1] / "configs"


def command_tool(commands: list[dict]) -> tuple[dict, list[str]]:
    """The execute_command tool as Core builds it
    (services/command_executor.py, get_tool_definition)."""
    eligible = [
        c
        for c in commands
        if not c.get("force_instant_activation")
        and (c.get("is_system_command") or c.get("actions"))
    ]
    described = [
        f"- {c['name']}: {' '.join(c['description'].split())}"
        for c in eligible
        if (c.get("description") or "").strip()
    ]
    text = "The name of the command to execute"
    if described:
        text += ". What each one does:\n" + "\n".join(described)
    names = [c["name"] for c in eligible]
    tool = {
        "type": "function",
        "function": {
            "name": "execute_command",
            "description": (
                "Presses the keys of one of the commands below. Only when the user "
                "asks for this action now, never for a plan, a destination or "
                "something already done."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command_name": {"type": "string", "description": text, "enum": names}
                },
                "required": ["command_name"],
            },
        },
    }
    return tool, names


def build_prompt_and_tools() -> tuple[str, list[dict], list[str]]:
    configs = find_configs()
    defaults = yaml.safe_load((configs / "defaults.yaml").read_text(encoding="utf-8"))
    computer = yaml.safe_load(
        (configs / "Star Citizen" / "Computer.yaml").read_text(encoding="utf-8")
    )
    system = defaults["prompts"]["system_prompt"].format(
        user_context="",
        backstory=computer["prompts"]["backstory"],
        skills="",
        conversation_summary="",
        language_instruction="- Always answer in English",
        ttsprompt="",
    )
    tool, names = command_tool(computer.get("commands") or [])
    return system, [tool] + ROUTE_TOOLS, names


def http_json(url: str, payload: dict | None = None, timeout: float = 120) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def start_server(model_path: Path, context: int, log_path: Path) -> subprocess.Popen:
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=GPU_3060)
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [
            str(SERVER), "-m", str(model_path), "--host", "127.0.0.1",
            "--port", str(PORT), "-ngl", "99", "-c", str(context), "--jinja",
            "--chat-template-kwargs", '{"enable_thinking":false}',
        ],
        env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 180
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"llama-server stopped early, see {log_path}")
        try:
            if http_json(f"{BASE}/health", timeout=3).get("status") == "ok":
                return process
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(2)
    process.kill()
    raise RuntimeError(f"llama-server did not become ready, see {log_path}")


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def judge(expect: dict, calls: list[dict]) -> tuple[bool, str]:
    """(passed, what the model did) for one answer."""
    did = []
    for call in calls:
        fn = call.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {"_unparsable": fn.get("arguments")}
        if fn.get("name") == "execute_command":
            did.append(("command", args.get("command_name")))
        elif fn.get("name") == "set_route":
            did.append(("route", args.get("destination")))
        else:
            did.append((fn.get("name"), json.dumps(args)))
    shown = ", ".join(f"{kind}: {value}" for kind, value in did) or "nothing"

    if expect.get("none"):
        return not did, shown
    if len(did) != 1:
        return False, shown
    kind, value = did[0]
    if "command" in expect:
        wanted = expect["command"]
        wanted = wanted if isinstance(wanted, list) else [wanted]
        return kind == "command" and value in wanted, shown
    if "route" in expect:
        return kind == "route" and squash(value) == squash(expect["route"]), shown
    return False, shown


def run_model(name, model_path, cases, system, tools, repeats, context, out_dir):
    print(f"\n=== {name}: {model_path.name}", flush=True)
    set_state(phase=f"loading {name} onto the RTX 3060")
    process = start_server(model_path, context, out_dir / f"{name}.server.log")
    set_state(phase=f"testing {name}")
    rows = []
    with STATE_LOCK:
        STATE["rows"][name] = rows
    try:
        for index, case in enumerate(cases, 1):
            for attempt in range(repeats):
                started = time.time()
                error = None
                try:
                    answer = http_json(
                        f"{BASE}/v1/chat/completions",
                        {
                            "model": "local",
                            "messages": [
                                {"role": "system", "content": system},
                                {"role": "user", "content": case["say"]},
                            ],
                            "tools": tools,
                        },
                    )
                    message = answer["choices"][0]["message"]
                    passed, did = judge(case["expect"], message.get("tool_calls") or [])
                except Exception as e:  # a failed request is a failed case
                    passed, did, message, error = False, f"error: {e}", {}, str(e)
                row = {
                    "group": case["group"], "say": case["say"],
                    "expect": case["expect"], "attempt": attempt + 1,
                    "passed": passed, "did": did,
                    "said": (message.get("content") or "")[:200],
                    "seconds": round(time.time() - started, 2), "error": error,
                }
                with STATE_LOCK:
                    rows.append(row)
            print(f"  {index}/{len(cases)}", end="\r", flush=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
    (out_dir / f"{name}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return rows


def report(results: dict[str, list[dict]], repeats: int) -> str:
    names = list(results)
    groups = list(dict.fromkeys(r["group"] for r in results[names[0]]))
    lines = []
    header = f"{'group':<12}" + "".join(f"{n:>14}" for n in names)
    lines += [header, "-" * len(header)]
    for group in groups + ["ALL"]:
        cells = []
        for name in names:
            rows = [r for r in results[name] if group in ("ALL", r["group"])]
            good = sum(r["passed"] for r in rows)
            cells.append(f"{good}/{len(rows)} {100 * good / len(rows):3.0f}%")
        lines.append(f"{group:<12}" + "".join(f"{c:>14}" for c in cells))
    lines.append(
        f"{'sec/answer':<12}"
        + "".join(
            f"{sum(r['seconds'] for r in results[n]) / len(results[n]):>14.2f}" for n in names
        )
    )

    lines.append("\nSentences that did not pass every time:")
    by_case = defaultdict(dict)
    for name in names:
        for row in results[name]:
            entry = by_case[row["say"]].setdefault(name, {"good": 0, "did": []})
            entry["good"] += row["passed"]
            if not row["passed"]:
                entry["did"].append(row["did"])
            by_case[row["say"]]["_expect"] = row["expect"]
    for say, entry in by_case.items():
        if all(entry[n]["good"] == repeats for n in names):
            continue
        lines.append(f'\n  "{say}"   expected {json.dumps(entry["_expect"])}')
        for name in names:
            wrong = sorted(set(entry[name]["did"]))
            note = f"  wrong: {'; '.join(wrong)}" if wrong else ""
            lines.append(f"    {name:<8} {entry[name]['good']}/{repeats}{note}")

    lines.append(
        "\nLimits: typed sentences, not your voice through speech recognition; "
        "one sentence per conversation, no history; only the command list and "
        "the route tools are offered, not the tools of the other skills; "
        "a few dozen sentences, so small differences are noise."
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--context", type=int, default=16384)
    parser.add_argument("--cases", default=str(HERE / "cases.yaml"))
    parser.add_argument(
        "--keep-open", action="store_true",
        help="Keep the progress page up after the run, until Ctrl+C.",
    )
    args = parser.parse_args()

    cases = yaml.safe_load(Path(args.cases).read_text(encoding="utf-8"))
    system, tools, names = build_prompt_and_tools()
    for case in cases:
        wanted = case["expect"].get("command")
        for command in [wanted] if isinstance(wanted, str) else (wanted or []):
            if command not in names:
                sys.exit(f'cases.yaml: "{command}" is not a command in Computer.yaml')
    for name in args.models:
        if not MODELS[name].exists():
            sys.exit(f"Model file missing: {MODELS[name]}")

    out_dir = HERE / "results" / time.strftime("%Y-%m-%d_%H-%M-%S")
    out_dir.mkdir(parents=True)
    print(f"{len(cases)} sentences x {args.repeats} repeats, {len(names)} commands offered")
    page = start_page()
    set_state(
        models=[{"name": n, "file": MODELS[n].name} for n in args.models],
        total=len(cases) * args.repeats, repeats=args.repeats,
    )

    results = {
        name: run_model(
            name, MODELS[name], cases, system, tools, args.repeats, args.context, out_dir
        )
        for name in args.models
    }
    text = report(results, args.repeats)
    (out_dir / "report.txt").write_text(text, encoding="utf-8")
    set_state(phase="finished", report=text)
    print("\n\n" + text + f"\n\nSaved in {out_dir}", flush=True)
    if page and args.keep_open:
        print("Progress page stays up. Press Ctrl+C to close it.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
