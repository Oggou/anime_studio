"""A workspace is a folder holding studio.json, projects/, logs/ and ledger.csv.

Lookup order: --workspace flag, ANIME_STUDIO_HOME, the nearest folder upward
from the current directory that has studio.json, then the default saved by
`studio init` in ~/.anime_studio/config.json.
"""
import json
import os
from pathlib import Path

MARKER = "studio.json"
USER_CONFIG = Path.home() / ".anime_studio" / "config.json"

DEFAULT_CONFIG = {
    "codex_model": None,          # e.g. "gpt-6-astra"; None uses Codex's own default
    "codex_effort": "low",
    "image_aspect": "16:9 landscape",
    "video_model": "kling_4_5_preview",
    "max_credits_per_job": 40,    # a quote above this is refused
    "max_credits_total": None,    # optional cap across the whole ledger
}


class Workspace:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.config_path = self.root / MARKER
        self.config = {**DEFAULT_CONFIG, **read_json(self.config_path)}

    @property
    def projects(self):
        return self.root / "projects"

    @property
    def logs(self):
        return self.root / "logs"

    @property
    def ledger(self):
        return self.root / "ledger.csv"

    def get(self, key, default=None):
        value = self.config.get(key)
        return default if value is None else value

    def rel(self, path):
        """Path relative to the workspace, with forward slashes."""
        return Path(path).resolve().relative_to(self.root).as_posix()

    def list_projects(self):
        if not self.projects.exists():
            return []
        return sorted(d.name for d in self.projects.iterdir() if (d / "project.json").exists())


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def find_workspace(explicit=None):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("ANIME_STUDIO_HOME"):
        candidates.append(Path(os.environ["ANIME_STUDIO_HOME"]))
    cwd = Path.cwd().resolve()
    for d in (cwd, *cwd.parents):
        if (d / MARKER).exists():
            candidates.append(d)
            break
    if USER_CONFIG.exists():
        default = read_json(USER_CONFIG).get("default_workspace")
        if default:
            candidates.append(Path(default))
    for c in candidates:
        if (c / MARKER).exists():
            return Workspace(c)
    raise SystemExit("No studio workspace found. Create one with:  studio init <folder>")


def init_workspace(folder, make_default=True, **settings):
    root = Path(folder).resolve()
    root.mkdir(parents=True, exist_ok=True)
    marker = root / MARKER
    config = read_json(marker) if marker.exists() else {}
    for k, v in DEFAULT_CONFIG.items():
        config.setdefault(k, v)
    config.update({k: v for k, v in settings.items() if v is not None})
    write_json(marker, config)
    (root / "projects").mkdir(exist_ok=True)
    (root / "logs").mkdir(exist_ok=True)
    if make_default:
        user = read_json(USER_CONFIG) if USER_CONFIG.exists() else {}
        user["default_workspace"] = str(root)
        write_json(USER_CONFIG, user)
    return Workspace(root)
