"""ffmpeg helpers: frame strips for review and simple assembly."""
import json
import shutil
import subprocess
from pathlib import Path


def need(tool):
    p = shutil.which(tool)
    if not p:
        raise SystemExit(f"{tool} not found on PATH. Install ffmpeg (it includes ffprobe).")
    return p


def probe(video):
    out = subprocess.run([need("ffprobe"), "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,width,height", "-of", "json", str(video)],
                         capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {"duration": float(data.get("format", {}).get("duration") or 0),
            "width": v.get("width"), "height": v.get("height"),
            "audio": any(s.get("codec_type") == "audio" for s in streams)}


def strip(video, out=None, frames=8, width=320):
    """One image with `frames` evenly spaced stills, left to right."""
    video = Path(video)
    out = Path(out) if out else video.with_name(video.stem + "_strip.jpg")
    dur = probe(video)["duration"] or 1
    fps = frames / dur
    subprocess.run([need("ffmpeg"), "-loglevel", "error", "-y", "-i", str(video), "-vf",
                    f"fps={fps:.5f},scale={width}:-2,tile={frames}x1:padding=4:color=white",
                    "-frames:v", "1", "-q:v", "3", str(out)], check=True)
    return out


def concat_cmd(videos, out, width=1920, height=1080, fps=24, twos=False, trims=None, keep_audio=None):
    """The ffmpeg command that joins clips. trims: one (in, out) pair in seconds per clip, or None.
    twos: hold every drawing for two frames (anime "on twos" timing)."""
    videos = [Path(v) for v in videos]
    if not videos:
        raise SystemExit("Nothing to assemble")
    trims = list(trims or [None] * len(videos))
    if keep_audio is None:
        keep_audio = all(probe(v)["audio"] for v in videos)
    rate = f"fps={fps // 2},fps={fps}" if twos else f"fps={fps}"
    cmd = [need("ffmpeg"), "-loglevel", "error", "-y"]
    for v in videos:
        cmd += ["-i", str(v)]
    chains, labels = [], []
    for i, tr in enumerate(trims):
        vcut = acut = ""
        if tr:
            a, b = tr
            span = f"start={float(a or 0):.3f}" + (f":end={float(b):.3f}" if b is not None else "")
            vcut = f"trim={span},setpts=PTS-STARTPTS,"
            acut = f"atrim={span},asetpts=PTS-STARTPTS"
        chains.append(f"[{i}:v]{vcut}scale={width}:{height}:force_original_aspect_ratio=decrease,"
                      f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,{rate}[v{i}]")
        if keep_audio:
            chains.append(f"[{i}:a]{acut or 'anull'}[a{i}]")
        labels.append(f"[v{i}]" + (f"[a{i}]" if keep_audio else ""))
    n = len(videos)
    graph = ";".join(chains) + ";" + "".join(labels) + \
        f"concat=n={n}:v=1:a={1 if keep_audio else 0}[v]" + ("[a]" if keep_audio else "")
    cmd += ["-filter_complex", graph, "-map", "[v]"]
    if keep_audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(out)]
    return cmd


def concat(videos, out, width=1920, height=1080, fps=24, twos=False, trims=None):
    """Join clips in order. Re-encodes so clips of different sizes or rates fit together."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(concat_cmd(videos, out, width, height, fps, twos, trims), check=True)
    return out
