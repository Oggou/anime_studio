"""Image generation through the OpenAI Codex CLI's built-in image tool.

When Codex is signed in with a ChatGPT account, image turns count against the
plan's Codex allowance instead of per-image API billing. This module refuses to
run if that would not be the case (OPENAI_API_KEY set, or an API-key login).
"""
import json
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

from ..workspace import Workspace

HOST = "codex-code-mode-host.exe" if os.name == "nt" else "codex-code-mode-host"
EXE = "codex.exe" if os.name == "nt" else "codex"


class CodexError(RuntimeError):
    pass


def candidates():
    """Every Codex binary we can find, best first."""
    found = []
    override = os.environ.get("ANIME_STUDIO_CODEX")
    if override:
        found.append(Path(override))
    if platform.system() == "Windows" and os.environ.get("LOCALAPPDATA"):
        # The desktop app keeps a full CLI (with its image-tool host) here.
        base = Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin"
        apps = [p for p in base.glob(f"*/{EXE}") if (p.parent / HOST).exists()]
        found += sorted(apps, key=lambda p: p.stat().st_mtime, reverse=True)
    on_path = shutil.which("codex")
    if on_path:
        found.append(Path(on_path))
    seen, out = set(), []
    for p in found:
        key = str(p).lower()
        if key not in seen and p.exists():
            seen.add(key)
            out.append(p)
    return out


def find_codex(ws: Workspace = None):
    configured = ws.get("codex_path") if ws else None
    if configured:
        p = Path(configured)
        if not p.exists():
            raise CodexError(f"codex_path in studio.json does not exist: {p}")
        return p
    c = candidates()
    if not c:
        raise CodexError("Codex CLI not found. Install the Codex app or `npm i -g @openai/codex`, "
                         "or set ANIME_STUDIO_CODEX to the codex executable.")
    return c[0]


def version(codex):
    out = subprocess.run([str(codex), "--version"], capture_output=True, text=True, timeout=30)
    return (out.stdout or out.stderr).strip()


def login_mode(codex):
    out = subprocess.run([str(codex), "login", "status"], capture_output=True, text=True,
                         timeout=60, stdin=subprocess.DEVNULL)
    text = (out.stdout + out.stderr).strip()
    if "ChatGPT" in text:
        return "chatgpt", text
    if "API key" in text or "api key" in text.lower():
        return "api_key", text
    return "unknown", text


def billing_guard(codex):
    if os.environ.get("OPENAI_API_KEY"):
        raise CodexError("OPENAI_API_KEY is set, so Codex would bill images to the API. "
                         "Unset it to use your ChatGPT plan.")
    mode, text = login_mode(codex)
    if mode != "chatgpt":
        raise CodexError(f"Codex is not signed in with ChatGPT ({text or 'no status'}). "
                         "Run `codex login` and choose ChatGPT.")


def _wrapper(brief, out_rel, refs, aspect):
    lines = [f"Use your image generation tool to create exactly ONE image, {aspect}.",
             f"Then copy the generated PNG into this workspace at exactly: {out_rel}",
             "Do not create, modify or delete any other files. Do not ask questions; just do it."]
    if refs:
        lines.append("Attached reference images, in order:")
        lines += [f"{i}. {label}" for i, (_, label) in enumerate(refs, 1)]
    lines += ["", "IMAGE BRIEF:", brief]
    return "\n".join(lines)


def build_args(codex, ws, ref_paths, last_message_file, prompt):
    args = [str(codex), "exec", "--skip-git-repo-check", "--ephemeral",
            "-s", "workspace-write", "-C", str(ws.root)]
    # -i accepts several files, so it must be followed by another option,
    # never directly by the prompt (or the prompt is read as an image path).
    for path in ref_paths:
        args += ["-i", str(Path(path).resolve())]
    args += ["--json", "-o", str(last_message_file)]
    if ws.get("codex_model"):
        args += ["-m", ws.get("codex_model")]
    if ws.get("codex_effort"):
        args += ["-c", f"model_reasoning_effort={ws.get('codex_effort')}"]
    args.append(prompt)
    return args


def generate_image(ws: Workspace, brief, out_path, refs=(), aspect=None, timeout=900, log_name=None):
    """Generate one image at out_path. refs: list of (path, label). Returns info dict."""
    codex = find_codex(ws)
    billing_guard(codex)
    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_rel = ws.rel(out_path)
    ws.logs.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    log = ws.logs / f"codex_{log_name or out_path.stem}_{stamp}.jsonl"
    last = ws.logs / f"codex_{log_name or out_path.stem}_{stamp}_last.txt"

    prompt = _wrapper(brief, out_rel, list(refs), aspect or ws.get("image_aspect", "16:9 landscape"))
    args = build_args(codex, ws, [p for p, _ in refs], last, prompt)

    started = time.time()
    with open(log, "w", encoding="utf-8") as f:
        proc = subprocess.run(args, stdout=f, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    seconds = round(time.time() - started, 1)

    thread_id, errors, messages = None, [], []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "thread.started":
            thread_id = ev.get("thread_id")
        elif ev.get("type") in ("error", "turn.failed"):
            errors.append(str(ev.get("message") or ev.get("error")))
        item = ev.get("item") or {}
        if item.get("type") == "agent_message":
            messages.append(item.get("text", ""))
        elif item.get("type") == "error":
            errors.append(item.get("message", ""))

    ok = out_path.exists() and out_path.stat().st_mtime >= started - 1
    if not ok and thread_id:
        # Fall back to Codex's own output folder if it skipped the copy.
        gen = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "generated_images" / thread_id
        pngs = sorted(gen.glob("*.png"), key=lambda p: p.stat().st_mtime) if gen.exists() else []
        if pngs:
            shutil.copy2(pngs[-1], out_path)
            ok = True
    if not ok:
        detail = (errors or messages or [proc.stderr.strip()[-500:]])[-1]
        raise CodexError(f"Codex produced no image ({seconds}s). Last message: {detail}. Log: {log}")
    return {"output": out_path, "seconds": seconds, "thread_id": thread_id,
            "codex": str(codex), "log": str(log), "message": messages[-1] if messages else ""}
