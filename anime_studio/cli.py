"""The `studio` command line."""
import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__, ledger, media
from .engines import codex as cx
from .engines import higgsfield as hf
from .project import FRAMES, Project, build_image_brief, build_video_prompt, next_version
from .workspace import find_workspace, init_workspace



def say(*a):
    print(*a, flush=True)


# ---------------- workspace ----------------
def cmd_init(a):
    ws = init_workspace(a.folder, make_default=not a.no_default, codex_model=a.codex_model)
    say(f"Workspace ready: {ws.root}")
    say("Next: studio doctor   then   studio new <project> --style \"...\"")


def cmd_doctor(a):
    problems = 0
    say(f"anime_studio {__version__}  |  Python {sys.version.split()[0]}")
    for tool in ("ffmpeg", "ffprobe"):
        try:
            say(f"[ok]   {tool}: {media.need(tool)}")
        except SystemExit as e:
            problems += 1
            say(f"[fail] {e}")
    try:
        ws = find_workspace(a.workspace)
        say(f"[ok]   workspace: {ws.root}  ({len(ws.list_projects())} projects)")
    except SystemExit as e:
        ws = None
        problems += 1
        say(f"[fail] {e}")
    try:
        c = cx.find_codex(ws)
        say(f"[ok]   codex: {c}  ({cx.version(c)})")
        mode, text = cx.login_mode(c)
        if mode == "chatgpt" and not __import__("os").environ.get("OPENAI_API_KEY"):
            say("[ok]   codex login: ChatGPT plan (images count against your plan's Codex allowance)")
        else:
            problems += 1
            say(f"[fail] codex login: {text or mode}; images need a ChatGPT login and no OPENAI_API_KEY")
        if ws and not ws.get("codex_model"):
            say("[info] codex_model not set in studio.json; Codex's default model is used")
    except cx.CodexError as e:
        problems += 1
        say(f"[fail] codex: {e}")
    try:
        say(f"[ok]   higgsfield cli: {hf.find_cli()[0]}")
        try:
            b = hf.balance()
            say(f"[ok]   higgsfield account: {b if b is not None else '?'} credits")
        except hf.HiggsfieldError as e:
            problems += 1
            say(f"[fail] higgsfield account: {e}  (run: higgsfield auth login, then higgsfield workspace list/set)")
    except hf.HiggsfieldError as e:
        problems += 1
        say(f"[fail] {e}")
    say("All good." if not problems else f"{problems} problem(s) found.")
    sys.exit(1 if problems else 0)


# ---------------- projects, characters, shots ----------------
def cmd_new(a):
    ws = find_workspace(a.workspace)
    p = Project.create(ws, a.project, a.title, a.style or "", a.rule or [])
    say(f"Created project '{p.name}' at {p.dir}")


def cmd_list(a):
    ws = find_workspace(a.workspace)
    for name in ws.list_projects():
        p = Project(ws, name)
        say(f"{name:14s} {len(p.characters()):2d} characters  {len(p.shots()):2d} shots  "
            f"{ledger.spent(ws, name):7.1f} credits  | {p.meta.get('style', '')[:60]}")


def cmd_char(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    if a.action == "add":
        if not a.name:
            raise SystemExit("studio char <project> add <name> [--sheet file] [--identity text]")
        data = p.add_character(a.name, a.sheet, a.identity or "")
        say(f"{a.name}: sheet={data.get('sheet')}  identity={data.get('identity')[:80]!r}")
    else:
        for c in p.characters():
            d = p.character(c)
            say(f"{c:16s} {d.get('sheet') or '(no sheet)':16s} {d.get('identity', '')[:90]}")


def _set_path(data, dotted, value):
    keys = dotted.split(".")
    cur = data
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    try:
        cur[keys[-1]] = json.loads(value)
    except json.JSONDecodeError:
        cur[keys[-1]] = value


def cmd_shot(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    if a.action == "new":
        chars = [c for c in (a.characters or "").split(",") if c]
        p.new_shot(a.shot, a.title or "", chars, a.action_text or "", a.duration)
        say(f"Created shot '{a.shot}'. Set its prompts with:\n"
            f"  studio shot {p.name} set {a.shot} frames.start.prompt \"...\"\n"
            f"  studio shot {p.name} set {a.shot} video.prompt \"...\"")
    elif a.action == "set":
        if not a.key or a.value is None:
            raise SystemExit("studio shot <project> set <shot> <dotted.key> <value|@file>")
        value = Path(a.value[1:]).read_text(encoding="utf-8") if a.value.startswith("@") else a.value
        data = p.shot(a.shot)
        _set_path(data, a.key, value)
        p.save_shot(a.shot, data)
        say(f"{a.shot}.{a.key} updated")
    elif a.action == "show":
        say(json.dumps(p.shot(a.shot), indent=2, ensure_ascii=False))
    else:
        for s in p.shots():
            d = p.shot(s)
            frames = "".join("S" if d["frames"]["start"].get("file") else "-") + \
                     ("E" if d["frames"]["end"].get("file") else "-")
            say(f"{s:20s} {d['status']:9s} frames:{frames} takes:{len(d['takes'])}  {d.get('title', '')}")


# ---------------- images (Codex) ----------------
def cmd_image(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    shot = p.shot(a.shot)
    brief, refs = build_image_brief(p, shot, a.frame, a.prompt)
    refs += [(Path(r), "extra reference supplied by the user") for r in (a.ref or [])]
    out = next_version(p.shot_dir(a.shot), a.frame, ".png")
    say(f"Codex: generating {a.project}/{a.shot} {a.frame} frame with {len(refs)} reference(s) -> {out.name}")
    if a.dry_run:
        say("\n".join(f"  ref: {r[0]}" for r in refs))
        say("---- brief ----\n" + brief)
        return
    try:
        info = cx.generate_image(ws, brief, out, refs, log_name=f"{a.project}_{a.shot}_{a.frame}")
    except cx.CodexError as e:
        ledger.record(ws, project=a.project, shot=a.shot, kind="image", engine="codex",
                      status="failed", note=str(e)[:300])
        raise SystemExit(f"Failed: {e}")
    fr = shot["frames"][a.frame]
    fr["file"] = out.name
    fr.setdefault("history", []).append(out.name)
    if shot["status"] == "planned" and all(shot["frames"][f].get("file") for f in FRAMES):
        shot["status"] = "frames"
    p.save_shot(a.shot, shot)
    ledger.record(ws, project=a.project, shot=a.shot, kind="image", engine="codex",
                  model=ws.get("codex_model") or "default", credits=0, seconds=info["seconds"],
                  status="ok", output=ws.rel(out), job_id=info["thread_id"] or "")
    say(f"Done in {info['seconds']}s: {out}")


def cmd_frame(a):
    """Import an image made elsewhere (ChatGPT, Blender, a drawing) as a shot frame."""
    import shutil
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    shot = p.shot(a.shot)
    src = Path(a.file)
    if not src.exists():
        raise SystemExit(f"Not found: {src}")
    out = next_version(p.shot_dir(a.shot), a.frame, src.suffix.lower())
    shutil.copy2(src, out)
    fr = shot["frames"][a.frame]
    fr["file"] = out.name
    fr.setdefault("history", []).append(out.name)
    if shot["status"] == "planned" and all(shot["frames"][f].get("file") for f in FRAMES):
        shot["status"] = "frames"
    p.save_shot(a.shot, shot)
    ledger.record(ws, project=a.project, shot=a.shot, kind="image", engine="import", credits=0,
                  status="ok", output=ws.rel(out), note=f"from {src.name}")
    say(f"{a.shot} {a.frame} frame -> {out.name}")


def cmd_img(a):
    ws = find_workspace(a.workspace)
    refs = [(Path(r), "reference image") for r in (a.ref or [])]
    out = Path(a.out)
    if not out.is_absolute():
        out = ws.root / out
    info = cx.generate_image(ws, a.prompt, out, refs, aspect=a.aspect)
    ledger.record(ws, kind="image", engine="codex", model=ws.get("codex_model") or "default",
                  credits=0, seconds=info["seconds"], status="ok", output=ws.rel(out),
                  job_id=info["thread_id"] or "")
    say(f"Done in {info['seconds']}s: {out}")


# ---------------- video (Higgsfield / Kling) ----------------
def _draftable(info):
    """Models with a cheap draft that can later be re-rendered at full resolution
    from the draft's job id (Kling 4.5 Preview, as of Higgsfield CLI 1.2)."""
    names = {x["name"] for x in info["params"]}
    return {"draft", "draft_job_id"} <= names


def _video_request(p, shot, info, final_of=None):
    v = shot["video"]
    model = info["job_type"]
    draftable = _draftable(info)
    if final_of:
        if not draftable:
            raise SystemExit(f"{model} has no draft-to-full-resolution path; draft at full resolution instead")
        if not (final_of.get("settings") or {}).get("draft"):
            raise SystemExit(f"Take {final_of['n']} was not a 480p draft, so there is nothing to re-render")
        return model, {"draft_job_id": final_of["job_id"], "resolution": "1080p"}, {}
    params = {"prompt": build_video_prompt(p, shot), "duration": v.get("duration", 10)}
    params.update(v.get("params") or {})
    res_enum = next((x.get("enum") or [] for x in info["params"] if x["name"] == "resolution"), [])
    if draftable and "480p" in res_enum:
        params.setdefault("resolution", "480p")
        if params["resolution"] == "480p":
            params.setdefault("draft", True)
    media_args = {}
    for frame in v.get("use_frames", []):
        f = p.frame_path(shot, frame)
        if f and f.exists():
            media_args[f"{frame}-image"] = f
    # video.references: {"image": [...], "video": [...], "audio": [...]}, paths relative to the
    # project folder or the workspace. Numbered in the order given ("Image 1 is ...").
    for kind, refs in (v.get("references") or {}).items():
        if kind not in ("image", "video", "audio"):
            raise SystemExit(f"video.references.{kind}: use image, video or audio")
        paths = []
        for r in refs or []:
            rp = Path(r)
            if not rp.is_absolute():
                rp = p.dir / rp if (p.dir / rp).exists() else p.ws.root / rp
            if not rp.exists():
                raise SystemExit(f"Reference not found: {r}")
            paths.append(rp)
        if paths:
            media_args[f"{kind}-references"] = paths
    # Models such as Kling 4.0 default to text-to-video and refuse frames in that mode.
    mode = next((x for x in info["params"] if x["name"] == "mode"), None)
    if mode and media_args and "mode" not in params:
        enum = mode.get("enum") or []
        has_refs = any(k.endswith("-references") for k in media_args)
        # Frames alone: image-to-video, or Seedance's omni_reference, its only mode that takes frames.
        for choice in (["reference-to-video", "omni_reference"] if has_refs else []) + ["image-to-video", "omni_reference"]:
            if choice in enum:
                params["mode"] = choice
                break
    return model, params, media_args


def _check_caps(ws, credits):
    cap = ws.get("max_credits_per_job")
    if cap is not None and credits > float(cap):
        raise SystemExit(f"Quote {credits} credits is above max_credits_per_job={cap} in studio.json")
    total = ws.get("max_credits_total")
    if total is not None and ledger.spent(ws) + credits > float(total):
        raise SystemExit(f"Would pass max_credits_total={total} (spent {ledger.spent(ws)})")


def _settings(params):
    return {k: v for k, v in params.items() if k != "prompt"}


def _submit(a, final=False):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    shot = p.shot(a.shot)
    take = None
    if final:
        take = next((t for t in shot["takes"] if t["n"] == a.take), None)
        if not take:
            raise SystemExit(f"No take {a.take} in {a.shot}")
    info = hf.model_info(shot["video"].get("model") or ws.get("video_model"))
    model = info["job_type"]
    model, params, media_args = _video_request(p, shot, info, take)
    hf.check_request(info, params, media_args)
    credits = hf.quote(model, params, media_args)
    say(f"{model}  {json.dumps(_settings(params))}  frames: {', '.join(media_args) or 'none'}")
    say(f"Quote: {credits} credits")
    _check_caps(ws, credits)
    if a.quote_only or not a.yes:
        if not a.quote_only:
            say("Not submitted. Add --yes to spend these credits.")
        return
    settings = json.dumps(_settings(params))
    note = f"1080p of take {take['n']}" if final else "draft"
    job_id, raw = hf.submit(model, params, media_args)
    if not job_id:
        ledger.record(ws, project=p.name, shot=a.shot, kind="video", engine="higgsfield", model=model,
                      settings=settings, credits=credits, status="submitted",
                      note="no job id in CLI output: " + raw[:150].replace("\n", " "))
        raise SystemExit("Submitted, but the CLI printed no job id. Find it with "
                         "`higgsfield generate list --video`, then run "
                         f"`studio fetch {p.name} {a.shot} --job <id>`.")
    ledger.record(ws, project=p.name, shot=a.shot, kind="video", engine="higgsfield", model=model,
                  settings=settings, credits=credits, status="submitted", job_id=job_id, note=note)
    shot.setdefault("pending", []).append({"job_id": job_id, "final_of": take["n"] if final else None,
                                           "model": model, "settings": json.loads(settings),
                                           "credits": credits, "submitted": time.time()})
    p.save_shot(a.shot, shot)
    if getattr(a, "no_wait", False):
        say(f"Submitted job {job_id}. Not waiting: `studio fetch {p.name}` collects every queued job.")
        return
    say(f"Submitted job {job_id}. Waiting up to {a.timeout} min (safe to stop; "
        f"`studio fetch {p.name} {a.shot}` collects it later).")
    _collect(ws, p, a.shot, job_id, a.timeout)


def _collect(ws, p, shot_name, job_id, timeout):
    """Wait for one job, then save it as a take (or as a take's 1080p file)."""
    shot = p.shot(shot_name)
    pend = next((x for x in shot.get("pending", []) if x["job_id"] == job_id), None)
    try:
        job = hf.wait(job_id, timeout)
    except hf.JobFailed as e:
        shot["pending"] = [x for x in shot.get("pending", []) if x["job_id"] != job_id]
        p.save_shot(shot_name, shot)
        ledger.update(ws, job_id, status=e.status, note=f"ended {e.status}; Higgsfield refunds refused jobs")
        raise SystemExit(f"Job {job_id} ended with status {e.status!r}; no take saved. "
                         "Higgsfield refunds refused and failed jobs.")
    except hf.HiggsfieldError as e:
        raise SystemExit(f"{e}\nThe job stays recorded. Collect it later with: studio fetch {p.name} {shot_name}")
    if pend is None:  # a job started outside the studio
        params = job.get("params") or {}
        pend = {"job_id": job_id, "final_of": None, "model": job.get("job_type", ""), "credits": None,
                "settings": {k: v for k, v in params.items() if k not in ("prompt", "medias")}}
    takes_dir = p.shot_dir(shot_name) / "takes"
    final_of = pend.get("final_of")
    if final_of:
        take = next(t for t in shot["takes"] if t["n"] == final_of)
        dest = takes_dir / f"take_{final_of:02d}_1080p.mp4"
    else:
        n = max([t["n"] for t in shot["takes"]], default=0) + 1
        dest = takes_dir / f"take_{n:02d}_{pend['settings'].get('resolution', 'full')}.mp4"
    hf.download(hf.result_url(job), dest)
    strip = media.strip(dest)
    if final_of:
        take.update({"final_file": dest.name, "final_job_id": job_id, "final_credits": pend["credits"]})
        shot["status"] = "final"
    else:
        shot["takes"].append({"n": n, "file": dest.name, "strip": strip.name, "job_id": job_id,
                              "model": pend["model"], "settings": pend["settings"],
                              "credits": pend["credits"], "approved": False, "notes": ""})
        if shot["status"] in ("planned", "frames"):
            shot["status"] = "drafted"
    shot["pending"] = [x for x in shot.get("pending", []) if x["job_id"] != job_id]
    p.save_shot(shot_name, shot)
    seconds = round(time.time() - pend["submitted"], 1) if pend.get("submitted") else ""
    if not ledger.update(ws, job_id, status="ok", output=ws.rel(dest), seconds=seconds):
        ledger.record(ws, project=p.name, shot=shot_name, kind="video", engine="higgsfield",
                      model=pend["model"], settings=json.dumps(pend["settings"]), status="ok",
                      output=ws.rel(dest), job_id=job_id, note="fetched; cost not recorded by studio")
    say(f"Saved {dest}" + (f"  ({seconds}s)" if seconds else "") + f"\nFrame strip: {strip}")


def cmd_quote(a):
    a.quote_only, a.yes = True, False
    _submit(a, final=False)


def cmd_draft(a):
    a.quote_only = False
    _submit(a, final=False)


def cmd_final(a):
    a.quote_only = False
    _submit(a, final=True)


def cmd_fetch(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    if a.job:
        if not a.shot:
            raise SystemExit("--job needs a shot to attach the take to")
        jobs = [(a.shot, a.job)]
    else:
        names = [a.shot] if a.shot else p.shots()
        jobs = [(s, x["job_id"]) for s in names for x in p.shot(s).get("pending", [])]
    if not jobs:
        say("Nothing pending.")
        return
    for shot_name, job_id in jobs:
        say(f"{shot_name}: collecting {job_id}")
        _collect(ws, p, shot_name, job_id, a.timeout)


def cmd_approve(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    shot = p.shot(a.shot)
    for t in shot["takes"]:
        t["approved"] = (t["n"] == a.take)
    if not any(t["approved"] for t in shot["takes"]):
        raise SystemExit(f"No take {a.take} in {a.shot}")
    if shot["status"] != "final":
        shot["status"] = "approved"
    p.save_shot(a.shot, shot)
    say(f"{a.shot}: take {a.take} approved")


def cmd_strip(a):
    say(media.strip(a.video, frames=a.frames))


def cmd_cut(a):
    ws = find_workspace(a.workspace)
    p = Project(ws, a.project)
    order = a.shots.split(",") if a.shots else p.shots()
    files, trims = [], []
    for s in order:
        shot = p.shot(s)
        t = next((t for t in shot["takes"] if t.get("approved")), None)
        if not t and a.latest and shot["takes"]:
            t = shot["takes"][-1]
        if not t:
            say(f"skip {s}: no approved take" + ("" if a.latest else " (--latest uses the newest take)"))
            continue
        files.append(p.shot_dir(s) / "takes" / (t.get("final_file") or t["file"]))
        edit = shot.get("edit") or {}
        trims.append((edit.get("in"), edit.get("out")) if (edit.get("in") or edit.get("out")) else None)
    twos = a.twos if a.twos is not None else p.meta.get("timing") == "twos"
    w, h = (int(x) for x in a.size.lower().split("x"))
    out = next_version(p.dir / "cuts", f"{p.name}_cut", ".mp4")
    media.concat(files, out, width=w, height=h, twos=twos, trims=trims)
    say(f"Assembled {len(files)} shot(s){' on twos' if twos else ''}: {out}")


def cmd_budget(a):
    ws = find_workspace(a.workspace)
    for proj, s in sorted(ledger.summary(ws).items()):
        say(f"{proj:14s} {s['credits']:8.1f} credits  {s['images']:3d} images  {s['videos']:3d} videos  {s['failed']} failed")
    say(f"{'total':14s} {ledger.spent(ws):8.1f} credits recorded by studio")
    try:
        say(f"Higgsfield balance: {hf.balance()} credits")
    except hf.HiggsfieldError as e:
        say(f"Higgsfield balance unavailable: {e}")


# ---------------- review over the local network ----------------
def cmd_serve(a):
    from . import serve
    serve.serve(find_workspace(a.workspace), host=a.host, port=a.port, rotate=a.new_token)


def cmd_link(a):
    from . import serve
    ws = find_workspace(a.workspace)
    if not a.paths:
        say(serve.base_url(ws, port=a.port) + "/")
    for item in a.paths:
        path = Path(item)
        if not path.is_absolute() and not path.exists():
            path = ws.root / item
        if not path.exists():
            raise SystemExit(f"Not found: {item}")
        try:
            say(serve.file_url(ws, path, port=a.port))
        except ValueError:
            raise SystemExit(f"{path} is outside the workspace {ws.root}")


# ---------------- parser ----------------
def build_parser():
    ap = argparse.ArgumentParser(prog="studio", description="Plan, generate and assemble anime clips "
                                 "with Codex images and Kling video.")
    ap.add_argument("--workspace", "-w", help="workspace folder (default: auto-detect)")
    ap.add_argument("--version", action="version", version=f"anime_studio {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create a workspace folder")
    s.add_argument("folder")
    s.add_argument("--codex-model", help="Codex model for image turns, e.g. gpt-6-astra")
    s.add_argument("--no-default", action="store_true", help="don't make it the default workspace")
    s.set_defaults(fn=cmd_init)

    sub.add_parser("doctor", help="check tools, logins and workspace").set_defaults(fn=cmd_doctor)
    sub.add_parser("list", help="list projects").set_defaults(fn=cmd_list)

    s = sub.add_parser("new", help="create a project")
    s.add_argument("project")
    s.add_argument("--title")
    s.add_argument("--style", help="drawing style added to every prompt")
    s.add_argument("--rule", action="append", help="continuity rule added to every prompt (repeatable)")
    s.set_defaults(fn=cmd_new)

    s = sub.add_parser("char", help="list or add characters")
    s.add_argument("project")
    s.add_argument("action", nargs="?", choices=["list", "add"], default="list")
    s.add_argument("name", nargs="?")
    s.add_argument("--sheet", help="character sheet image (copied in as a new version)")
    s.add_argument("--identity", help="one line of traits added to every prompt")
    s.set_defaults(fn=cmd_char)

    s = sub.add_parser("shot", help="list, create, show or edit shots")
    s.add_argument("project")
    s.add_argument("action", nargs="?", choices=["list", "new", "show", "set"], default="list")
    s.add_argument("shot", nargs="?")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.add_argument("--title")
    s.add_argument("--characters", help="comma-separated character names")
    s.add_argument("--action-text", dest="action_text", help="the one action this shot shows")
    s.add_argument("--duration", type=int, default=10)
    s.set_defaults(fn=cmd_shot)

    s = sub.add_parser("image", help="generate a shot's start or end frame with Codex (no credits)")
    s.add_argument("project")
    s.add_argument("shot")
    s.add_argument("frame", choices=FRAMES)
    s.add_argument("--prompt", help="override the frame prompt for this run")
    s.add_argument("--ref", action="append", help="extra reference image (repeatable)")
    s.add_argument("--dry-run", action="store_true", help="print the brief and references only")
    s.set_defaults(fn=cmd_image)

    s = sub.add_parser("frame", help="import an image made elsewhere as a shot's start or end frame")
    s.add_argument("project")
    s.add_argument("shot")
    s.add_argument("frame", choices=FRAMES)
    s.add_argument("file")
    s.set_defaults(fn=cmd_frame)

    s = sub.add_parser("img", help="one-off Codex image outside any shot")
    s.add_argument("prompt")
    s.add_argument("--out", required=True)
    s.add_argument("--ref", action="append")
    s.add_argument("--aspect")
    s.set_defaults(fn=cmd_img)

    for name, fn, helptext in (("quote", cmd_quote, "price a shot's video job (spends nothing)"),
                               ("draft", cmd_draft, "generate a video take (480p draft when the model supports it)")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("project")
        s.add_argument("shot")
        s.add_argument("--yes", action="store_true", help="actually spend the credits")
        s.add_argument("--timeout", type=int, default=30, help="minutes to wait for the job")
        s.add_argument("--no-wait", action="store_true",
                       help="submit and return; collect later with `studio fetch` (queue several shots at once)")
        s.set_defaults(fn=fn)

    s = sub.add_parser("final", help="re-render an approved 480p take at 1080p")
    s.add_argument("project")
    s.add_argument("shot")
    s.add_argument("take", type=int)
    s.add_argument("--yes", action="store_true")
    s.add_argument("--timeout", type=int, default=30)
    s.add_argument("--no-wait", action="store_true", help="submit and return; collect later with `studio fetch`")
    s.set_defaults(fn=cmd_final)

    s = sub.add_parser("fetch", help="collect video jobs whose wait was interrupted")
    s.add_argument("project")
    s.add_argument("shot", nargs="?")
    s.add_argument("--job", help="a job id to attach to the shot (e.g. one started elsewhere)")
    s.add_argument("--timeout", type=int, default=30)
    s.set_defaults(fn=cmd_fetch)

    s = sub.add_parser("approve", help="mark the take to use in the cut")
    s.add_argument("project")
    s.add_argument("shot")
    s.add_argument("take", type=int)
    s.set_defaults(fn=cmd_approve)

    s = sub.add_parser("strip", help="frame strip of any video, for quick review")
    s.add_argument("video")
    s.add_argument("--frames", type=int, default=8)
    s.set_defaults(fn=cmd_strip)

    s = sub.add_parser("cut", help="join approved takes into one MP4")
    s.add_argument("project")
    s.add_argument("--shots", help="comma-separated order (default: shot names in order)")
    s.add_argument("--latest", action="store_true", help="use each shot's newest take when none is approved (review cuts)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--twos", dest="twos", action="store_true", default=None,
                   help="anime timing: hold every drawing for two frames (default: project timing setting)")
    g.add_argument("--no-twos", dest="twos", action="store_false")
    s.add_argument("--size", default="1920x1080", help="output size, e.g. 848x480 for drafts")
    s.set_defaults(fn=cmd_cut)

    sub.add_parser("budget", help="credits spent per project and current balance").set_defaults(fn=cmd_budget)

    s = sub.add_parser("serve", help="read-only review page for phones and PCs on your network")
    s.add_argument("--host", default="0.0.0.0", help="address to listen on (127.0.0.1 = this PC only)")
    s.add_argument("--port", type=int, help="port (default: serve_port in studio.json, else 8765)")
    s.add_argument("--new-token", action="store_true", help="make a new secret token; old links stop working")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("link", help="print network links to workspace files (or the review page)")
    s.add_argument("paths", nargs="*")
    s.add_argument("--port", type=int)
    s.set_defaults(fn=cmd_link)
    return ap


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (cx.CodexError, hf.HiggsfieldError) as e:
        raise SystemExit(f"Error: {e}")
    except KeyboardInterrupt:
        raise SystemExit("Interrupted")
