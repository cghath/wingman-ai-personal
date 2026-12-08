@echo off
rem Runs the co-pilot's language model on the RTX 3060 only, for Wingman to
rem use at http://127.0.0.1:%PORT%/v1 (the same address is in Wingman's
rem defaults.yaml under local_llm; change both if you change the port). Start this first, then start-wingman.cmd.
rem Close this window (or Ctrl+C) to stop the model and free the card.

rem The model file. Any .gguf chat model with tool support works; keep it
rem under about 9 GB so it fits the 3060's 12 GB together with its context.
set "MODEL=%USERPROFILE%\.lmstudio\models\lmstudio-community\Qwen3.5-4B-GGUF\Qwen3.5-4B-Q8_0.gguf"

rem Port 1234 is the usual one for local models and was already taken on this PC.
set "PORT=1240"

rem How much conversation the model can hold at once (tokens).
set "CONTEXT=16384"

rem The RTX 3060, by its hardware ID, so the order of the cards cannot matter.
rem (Shown by: nvidia-smi --query-gpu=name,uuid --format=csv)
set "CUDA_VISIBLE_DEVICES=GPU-a27afe8f-2809-710e-7ef4-1af68b3e4834"

set "SERVER=%APPDATA%\ShipBit\WingmanAI\models\local-ai\llama-server-b9488-cuda\llama-server.exe"

if not exist "%MODEL%" echo Model file not found: %MODEL% & pause & exit /b 1
if not exist "%SERVER%" echo llama-server not found: %SERVER% & pause & exit /b 1

"%SERVER%" -m "%MODEL%" --host 127.0.0.1 --port %PORT% -ngl 99 -c %CONTEXT% --jinja --reasoning off
pause
