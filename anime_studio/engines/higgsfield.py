"""Kling (and other) video jobs through the official Higgsfield CLI.

The CLI (`npm i -g @higgsfield/cli`, then `higgsfield auth login`) spends the
credits of the signed-in Higgsfield plan; no API key is involved.

Output shapes this module relies on (Higgsfield CLI 1.2.x, `--json`):
  account status        {"credits": 3936.75, "email": ..., "subscription_plan_type": ...}
  generate cost         {"credits": 10}
  model get <model>     {"job_type": ..., "type": "video", "params": [{"name": ..., ...}], ...}
  generate get|wait     {"id": ..., "status": "completed", "result_url": "https://...mp4", "params": {...}}
  generate wait         exits 3 with 'job <id> ended with status "nsfw"' when a job is refused
Refused and failed jobs are refunded by Higgsfield.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
DONE = "completed"
# Statuses that end a job without a result. Higgsfield refunds these.
FAILED = ("failed", "nsfw", "canceled", "cancelled", "error", "rejected")
# Media flags the CLI accepts, and the model param each one fills.
MEDIA_PARAMS = {"start-image": "start_image", "end-image": "end_image",
                "image-references": "image_references", "video-references": "video_references",
                "audio-references": "audio_references"}


class HiggsfieldError(RuntimeError):
    pass


class JobFailed(HiggsfieldError):
    def __init__(self, job_id, status, message=""):
        super().__init__(message or f"job {job_id} ended with status {status!r}")
        self.job_id, self.status = job_id, status


def _vendor_binaries(start):
    """The CLI's native binary near an npm shim or package folder."""
    exe = "hf.exe" if sys.platform == "win32" else "hf"
    start = Path(start)
    for base in (start, start.parent):
        yield base / "node_modules" / "@higgsfield" / "cli" / "vendor" / exe
        yield base / "vendor" / exe


def find_cli():
    """Return the command that runs the Higgsfield CLI, as a list.

    On Windows npm installs `higgsfield.cmd`, and cmd.exe cuts arguments at the
    first newline and mangles % ^ & and quotes, so a multi-line prompt would be
    truncated and every flag after it silently dropped. The CLI ships a native
    binary (vendor/hf.exe), so we call that directly instead.
    """
    env = os.environ.get("ANIME_STUDIO_HIGGSFIELD")
    if env:
        if not Path(env).exists():
            raise HiggsfieldError(f"ANIME_STUDIO_HIGGSFIELD points to a missing file: {env}")
        return [env]
    shim = shutil.which("higgsfield") or shutil.which("higgs")
    places = []
    if shim:
        places += [Path(shim).parent, Path(shim).resolve().parent]
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        places.append(Path(os.environ["APPDATA"]) / "npm")
    for place in places:
        for cand in _vendor_binaries(place):
            if cand.is_file():
                return [str(cand)]
    if shim and not shim.lower().endswith((".cmd", ".bat")):
        return [shim]
    if shim:
        raise HiggsfieldError(
            f"Found only the batch shim {shim}, which cannot pass multi-line prompts safely. "
            "Set ANIME_STUDIO_HIGGSFIELD to the CLI's hf.exe (inside node_modules\\@higgsfield\\cli\\vendor).")
    raise HiggsfieldError("Higgsfield CLI not found. Install it with:  npm i -g @higgsfield/cli")


def run(args, timeout=120, want_json=True):
    cmd = find_cli() + list(args) + (["--json"] if want_json else [])
    env = {**os.environ, "HIGGSFIELD_INSTALL_METHOD": os.environ.get("HIGGSFIELD_INSTALL_METHOD", "npm")}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        raise HiggsfieldError(f"higgsfield {' '.join(args[:2])} did not finish within {timeout}s")
    out, err = proc.stdout.strip(), proc.stderr.strip()
    if proc.returncode != 0:
        text = err or out
        m = re.search(r"job (\S+) ended with status \"?([A-Za-z_]+)\"?", text)
        if m:
            raise JobFailed(m.group(1), m.group(2).lower(), text.splitlines()[-1])
        lines = [l for l in text.splitlines() if l.strip()]
        raise HiggsfieldError(" ".join(lines[-3:]) if lines else f"higgsfield exited {proc.returncode}")
    if not want_json:
        return out
    return parse_json(out, " ".join(args[:2]))


def parse_json(out, what="higgsfield"):
    """Parse --json output strictly; tolerate only progress lines before the document."""
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        pass
    for i, line in enumerate(out.splitlines()):
        if line.lstrip().startswith(("{", "[")):
            try:
                return json.loads("\n".join(out.splitlines()[i:]))
            except json.JSONDecodeError:
                break
    raise HiggsfieldError(f"{what} did not return JSON (got: {out[:200]!r})")


def media_args(media):
    a = []
    for flag, paths in (media or {}).items():
        if flag not in MEDIA_PARAMS:
            raise HiggsfieldError(f"unknown media flag --{flag}")
        for p in ([paths] if isinstance(paths, (str, Path)) else paths):
            a += [f"--{flag}", str(p)]
    return a


def job_args(model, params, media=None):
    a = [model]
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        a += [f"--{k}", str(v)]
    return a + media_args(media)


def account():
    return run(["account", "status"])


def balance():
    credits = account().get("credits")
    if not isinstance(credits, (int, float)):
        raise HiggsfieldError("account status returned no credit balance")
    return float(credits)


def model_info(model):
    info = run(["model", "get", model])
    if not isinstance(info, dict) or not isinstance(info.get("params"), list):
        raise HiggsfieldError(f"model get {model} returned no parameter list")
    return info


def check_request(info, params, media=None):
    """Refuse params or media the model does not accept, before any credits move."""
    accepted = {p["name"]: p for p in info["params"]}
    problems = []
    for k, v in (params or {}).items():
        if k not in accepted:
            problems.append(f"--{k} is not a parameter of {info['job_type']}")
            continue
        enum = accepted[k].get("enum")
        if enum and v is not None and str(v) not in [str(e) for e in enum]:
            problems.append(f"--{k} {v} is not one of {', '.join(map(str, enum))}")
    for flag in (media or {}):
        if MEDIA_PARAMS.get(flag) not in accepted:
            problems.append(f"{info['job_type']} does not take --{flag}")
    if problems:
        raise HiggsfieldError("; ".join(problems))


def quote(model, params, media=None):
    res = run(["generate", "cost", *job_args(model, params, media)], timeout=300)
    credits = res.get("credits") if isinstance(res, dict) else None
    if not isinstance(credits, (int, float)):
        raise HiggsfieldError(f"generate cost returned no price: {json.dumps(res)[:200]}")
    return float(credits)


def job_ids(res):
    """Job ids from `generate create --json`, whatever wrapper it uses."""
    if isinstance(res, dict):
        for key in ("jobs", "items", "data", "results"):
            if isinstance(res.get(key), list):
                return job_ids(res[key])
        for key in ("id", "job_id"):
            if isinstance(res.get(key), str) and UUID_RE.fullmatch(res[key]):
                return [res[key]]
        for key in ("ids", "job_ids"):
            if isinstance(res.get(key), list):
                return [i for i in res[key] if isinstance(i, str) and UUID_RE.fullmatch(i)]
        return []
    if isinstance(res, list):
        ids = []
        for item in res:
            ids += [item] if isinstance(item, str) and UUID_RE.fullmatch(item) else job_ids(item)
        return ids
    return []


# A failed media upload happens before any job exists, so it is safe to try again.
UPLOAD_RETRY_RE = re.compile(r"failed to PUT media bytes|upload_url: 5\d\d", re.I)


def submit(model, params, media=None, retries=2, pause=5):
    """Start a paid job without waiting; returns (job_id, raw_output). Local files are uploaded.
    Upload failures (no job created yet) are retried; any other error is raised at once."""
    import time
    for attempt in range(retries + 1):
        try:
            out = run(["generate", "create", *job_args(model, params, media)], timeout=600, want_json=False)
            break
        except HiggsfieldError as e:
            if attempt == retries or not UPLOAD_RETRY_RE.search(str(e)):
                raise
            time.sleep(pause)
    try:
        ids = job_ids(parse_json(out, "generate create"))
    except HiggsfieldError:
        ids = []
    if not ids:
        ids = UUID_RE.findall(out)
    return (ids[0] if ids else None), out


def wait(job_id, timeout_min=30):
    """Block until the job ends. Returns the job record; raises JobFailed if it was refused."""
    job = run(["generate", "wait", job_id, "--timeout", f"{timeout_min}m", "--interval", "10s", "--quiet"],
              timeout=timeout_min * 60 + 60)
    return _checked(job, job_id)


def get(job_id):
    return run(["generate", "get", job_id])


def _checked(job, job_id):
    status = str(job.get("status", "")).lower() if isinstance(job, dict) else ""
    if status in FAILED:
        raise JobFailed(job_id, status)
    if status != DONE:
        raise HiggsfieldError(f"job {job_id} is still {status or 'unknown'}")
    return job


def result_url(job):
    """The job's own output, never one of the reference images in its params."""
    url = job.get("result_url") if isinstance(job, dict) else None
    if not url:
        raise HiggsfieldError(f"job {job.get('id')} has no result_url")
    return url


def download(url, dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "anime-studio"})
    with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(tmp, dest)
    return dest
