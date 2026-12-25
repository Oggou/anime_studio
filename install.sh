#!/usr/bin/env bash
# Installs anime_studio on macOS or Linux and checks what it needs.
#   ./install.sh                 install and check
#   ./install.sh --dev           editable install for working on the code
#   ./install.sh --workspace ~/anime_workspace [--codex-model gpt-6-astra]
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
DEV=0; WORKSPACE=""; CODEX_MODEL=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dev) DEV=1 ;;
    --workspace) WORKSPACE="$2"; shift ;;
    --codex-model) CODEX_MODEL="$2"; shift ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then PY="$c"; break; fi
done
[ -n "$PY" ] || { echo "Python 3.10+ is required"; exit 1; }
echo "[ok] Python: $($PY --version)"

if [ "$DEV" = 1 ]; then "$PY" -m pip install --user -e "$REPO"; else "$PY" -m pip install --user "$REPO"; fi
echo "[ok] anime_studio installed"
command -v studio >/dev/null 2>&1 || echo "[warn] 'studio' not on PATH; add ~/.local/bin (Linux) or your Python user bin, or use 'python3 -m anime_studio'"

command -v ffmpeg >/dev/null 2>&1 && echo "[ok] ffmpeg" || echo "[warn] ffmpeg missing: brew install ffmpeg  |  sudo apt install ffmpeg"
command -v higgsfield >/dev/null 2>&1 && echo "[ok] Higgsfield CLI" || echo "[warn] Higgsfield CLI missing: npm i -g @higgsfield/cli"
command -v codex >/dev/null 2>&1 && echo "[ok] Codex CLI" || echo "[warn] Codex CLI missing: npm i -g @openai/codex  (then: codex login, choose ChatGPT)"

if [ -n "$WORKSPACE" ]; then
  if [ -n "$CODEX_MODEL" ]; then "$PY" -m anime_studio init "$WORKSPACE" --codex-model "$CODEX_MODEL"; else "$PY" -m anime_studio init "$WORKSPACE"; fi
fi
echo; "$PY" -m anime_studio doctor || true
echo; echo "Next: codex login (ChatGPT), higgsfield auth login, studio init <folder>, then see docs/GUIDE.md"
