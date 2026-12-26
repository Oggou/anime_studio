"""Projects, characters and shots, stored as JSON next to their images and clips.

projects/<name>/
  project.json                  title, style, rules
  characters/<char>/character.json   identity line + current sheet file
  characters/<char>/sheet_vN.png
  shots/<shot>/shot.json        frames, video settings, takes, status
  shots/<shot>/start_vN.png, end_vN.png, takes/
  cuts/
"""
import re
import shutil
from pathlib import Path

from .workspace import read_json, write_json

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
FRAMES = ("start", "end")
STATUSES = ("planned", "frames", "drafted", "approved", "final")


def check_name(kind, name):
    if not NAME_RE.match(name):
        raise SystemExit(f"{kind} name '{name}' must be lowercase letters, digits and underscores")
    return name


def next_version(folder, stem, ext):
    folder = Path(folder)
    n = 1
    while (folder / f"{stem}_v{n}{ext}").exists():
        n += 1
    return folder / f"{stem}_v{n}{ext}"


class Project:
    def __init__(self, ws, name):
        self.ws = ws
        self.name = name
        self.dir = ws.projects / name
        if not (self.dir / "project.json").exists():
            known = ", ".join(ws.list_projects()) or "none"
            raise SystemExit(f"No project '{name}' in {ws.root}. Known: {known}")
        self.meta = read_json(self.dir / "project.json")

    # ---------- creation ----------
    @staticmethod
    def create(ws, name, title=None, style="", rules=None):
        check_name("Project", name)
        d = ws.projects / name
        if (d / "project.json").exists():
            raise SystemExit(f"Project '{name}' already exists")
        for sub in ("characters", "shots", "cuts"):
            (d / sub).mkdir(parents=True, exist_ok=True)
        write_json(d / "project.json", {
            "name": name, "title": title or name.replace("_", " ").title(),
            "style": style, "rules": list(rules or []),
        })
        return Project(ws, name)

    def save(self):
        write_json(self.dir / "project.json", self.meta)

    # ---------- characters ----------
    def char_dir(self, char):
        return self.dir / "characters" / char

    def character(self, char):
        f = self.char_dir(char) / "character.json"
        if not f.exists():
            raise SystemExit(f"No character '{char}' in project '{self.name}'")
        data = read_json(f)
        data["sheet_path"] = self.char_dir(char) / data["sheet"] if data.get("sheet") else None
        return data

    def characters(self):
        d = self.dir / "characters"
        if not d.exists():
            return []
        return sorted(c.name for c in d.iterdir() if (c / "character.json").exists())

    def add_character(self, char, sheet=None, identity=""):
        check_name("Character", char)
        d = self.char_dir(char)
        d.mkdir(parents=True, exist_ok=True)
        f = d / "character.json"
        data = read_json(f) if f.exists() else {"name": char, "identity": "", "sheet": None, "history": []}
        if identity:
            data["identity"] = identity
        if sheet:
            src = Path(sheet)
            if not src.exists():
                raise SystemExit(f"Sheet not found: {src}")
            dest = next_version(d, "sheet", src.suffix.lower())
            shutil.copy2(src, dest)
            data["sheet"] = dest.name
            data.setdefault("history", []).append(dest.name)
        write_json(f, data)
        return data

    # ---------- shots ----------
    def shot_dir(self, shot):
        return self.dir / "shots" / shot

    def shot(self, shot):
        f = self.shot_dir(shot) / "shot.json"
        if not f.exists():
            raise SystemExit(f"No shot '{shot}' in project '{self.name}'")
        return read_json(f)

    def save_shot(self, shot, data):
        write_json(self.shot_dir(shot) / "shot.json", data)

    def shots(self):
        d = self.dir / "shots"
        if not d.exists():
            return []
        return sorted(s.name for s in d.iterdir() if (s / "shot.json").exists())

    def new_shot(self, shot, title="", characters=(), action="", duration=10, model=None):
        check_name("Shot", shot)
        if (self.shot_dir(shot) / "shot.json").exists():
            raise SystemExit(f"Shot '{shot}' already exists")
        for c in characters:
            self.character(c)          # fails early on a typo
        data = {
            "id": shot, "title": title, "action": action,
            "characters": list(characters),
            "frames": {f: {"prompt": "", "file": None, "history": []} for f in FRAMES},
            "video": {"model": model or self.ws.get("video_model"), "duration": duration,
                      "use_frames": ["start", "end"], "prompt": "", "params": {}},
            "takes": [], "status": "planned", "notes": "",
        }
        (self.shot_dir(shot) / "takes").mkdir(parents=True, exist_ok=True)
        self.save_shot(shot, data)
        return data

    def frame_path(self, shot_data, frame):
        f = shot_data["frames"].get(frame, {}).get("file")
        return self.shot_dir(shot_data["id"]) / f if f else None


# ---------- prompt building ----------
def identity_lines(project, chars):
    lines = []
    for c in chars:
        ident = project.character(c).get("identity", "").strip()
        if ident:
            lines.append(f"- {c}: {ident}")
    return lines


def build_image_brief(project, shot_data, frame, override=None):
    """Return (brief, refs). refs is a list of (path, label) in attach order."""
    fp = override or shot_data["frames"][frame]["prompt"]
    if not fp.strip():
        raise SystemExit(f"Shot '{shot_data['id']}' has no {frame} prompt. Set frames.{frame}.prompt in shot.json")
    refs = []
    for c in shot_data["characters"]:
        sheet = project.character(c)["sheet_path"]
        if sheet and sheet.exists():
            refs.append((sheet, f"character sheet for {c}: copy identity, colors and costume only, not the sheet layout"))
    if frame == "end":
        start = project.frame_path(shot_data, "start")
        if start and start.exists():
            refs.append((start, "the START frame of this same shot: keep the location, lighting, camera style and designs consistent with it"))
    parts = [f"It is the {frame.upper()} frame of an anime shot: one cinematic frame, not a character sheet, no text, captions or labels."]
    if project.meta.get("style"):
        parts.append(f"Drawing style: {project.meta['style']}")
    ids = identity_lines(project, shot_data["characters"])
    if ids:
        parts.append("Characters (keep these traits exactly):\n" + "\n".join(ids))
    for rule in project.meta.get("rules", []):
        parts.append(f"Rule: {rule}")
    parts.append("Frame: " + fp.strip())
    return "\n\n".join(parts), refs


def build_video_prompt(project, shot_data):
    vp = shot_data["video"].get("prompt", "").strip()
    if not vp:
        raise SystemExit(f"Shot '{shot_data['id']}' has no video prompt. Set video.prompt in shot.json")
    parts = []
    if project.meta.get("style"):
        parts.append(f"Style: {project.meta['style']}.")
    ids = identity_lines(project, shot_data["characters"])
    if ids:
        parts.append("Characters: " + " ".join(i.lstrip("- ") for i in ids))
    for rule in project.meta.get("rules", []):
        parts.append(f"Rule: {rule}")
    parts.append(vp)
    return "\n".join(parts)
