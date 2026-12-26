"""`studio serve`: a read-only review page for phones and other computers on your network.

Every URL starts with a secret token kept in studio.json, so someone else on the
same Wi-Fi can't browse the workspace by guessing addresses. Only GET and HEAD
are answered, only files inside the workspace are served, and studio.json itself
never is. Video supports HTTP Range requests, which iPhone Safari needs to play MP4.
"""
import datetime as dt
import html
import mimetypes
import re
import secrets
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from .project import FRAMES, Project
from .workspace import MARKER, read_json, write_json

DEFAULT_PORT = 8765
VIDEO = (".mp4", ".mov", ".webm", ".m4v")
IMAGE = (".png", ".jpg", ".jpeg", ".webp", ".gif")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("image/webp", ".webp")


def token(ws, rotate=False):
    """The workspace's link token, created on first use and kept so links survive restarts."""
    tok = ws.get("serve_token")
    if rotate or not tok:
        tok = secrets.token_urlsafe(12)
        cfg = read_json(ws.config_path)
        cfg["serve_token"] = tok
        write_json(ws.config_path, cfg)
        ws.config["serve_token"] = tok
    return tok


def lan_addresses():
    """IPv4 addresses other devices can reach, the default-route one first."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))   # TEST-NET address: picks the route, sends nothing
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith(("127.", "169.254.")):
                found.append(ip)
    except OSError:
        pass
    return found or ["127.0.0.1"]


def base_url(ws, host=None, port=None):
    port = port or ws.get("serve_port", DEFAULT_PORT)
    return f"http://{host or lan_addresses()[0]}:{port}/{token(ws)}"


def file_url(ws, path, host=None, port=None):
    rel = Path(path).resolve().relative_to(ws.root).as_posix()
    return f"{base_url(ws, host, port)}/f/{quote(rel)}"


# ---------------- pages ----------------
CSS = """
body{font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#111;color:#e8e8e8}
main{max-width:1100px;margin:auto;padding:12px}
a{color:#8cc8ff;text-decoration:none} a:hover{text-decoration:underline}
h1{font-size:20px;margin:6px 0 12px} h2{font-size:17px;margin:22px 0 8px;border-bottom:1px solid #333;padding-bottom:4px}
h3{font-size:15px;margin:0 0 6px}
.card{background:#1b1b1b;border:1px solid #2c2c2c;border-radius:8px;padding:10px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:8px}
img,video{width:100%;border-radius:6px;background:#000;display:block}
.muted{color:#999;font-size:13px} .tag{display:inline-block;padding:1px 7px;border-radius:9px;background:#333;font-size:12px;margin-left:6px}
.ok{background:#1f5132}.warn{background:#5a4a12}
details{margin-top:6px} summary{cursor:pointer;color:#bbb} pre{white-space:pre-wrap;font-size:13px;color:#ccc}
nav{font-size:14px;margin-bottom:8px}
.doc{max-width:760px} .doc h2{font-size:19px} .doc h3{font-size:16px;margin-top:16px} .doc li{margin:3px 0}
.tablewrap{overflow-x:auto;margin:8px 0} .doc table{border-collapse:collapse;font-size:13px;min-width:560px} .doc th,.doc td{border:1px solid #333;padding:5px 7px;text-align:left;vertical-align:top} .doc th{background:#1b1b1b}
blockquote{border-left:3px solid #555;margin:8px 0;padding:2px 12px;color:#ddd} code{background:#222;padding:0 4px;border-radius:3px} ul.files{list-style:none;padding:0} ul.files li{padding:4px 0;border-bottom:1px solid #222}
"""


def _page(title, body, crumbs=""):
    return (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body><main><nav>{crumbs}</nav><h1>{html.escape(title)}</h1>{body}</main></body></html>")


def _when(path):
    return dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%d %b %H:%M")


def _inline(text):
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s()\"'<>]+(?:\([^\s()\"'<>]*\))?[^\s()\"'<>]*)\)",
                  r'<a href="\2" rel="noreferrer">\1</a>', text)
    return text


def markdown(src):
    """Enough Markdown for scripts and notes: headings, paragraphs, lists, quotes, tables, links, bold, code."""
    out, para, lists, quote, table = [], [], [], [], []

    def flush_para():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    def close_lists(depth=0):
        while len(lists) > depth:
            out.append(f"</{lists.pop()}>")

    def flush_quote():
        if quote:
            body = "".join(f"<p>{_inline(q)}</p>" for q in quote if q)
            out.append(f"<blockquote>{body}</blockquote>")
            quote.clear()

    def flush_table():
        if not table:
            return
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table]
        head = []
        if len(rows) > 1 and all(re.fullmatch(r":?-{3,}:?", c) for c in rows[1]):
            head, rows = rows[0], rows[2:]
        cells = lambda r, tag: "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in r)
        thead = f"<thead><tr>{cells(head, 'th')}</tr></thead>" if head else ""
        tbody = "".join(f"<tr>{cells(r, 'td')}</tr>" for r in rows)
        out.append(f"<div class='tablewrap'><table>{thead}<tbody>{tbody}</tbody></table></div>")
        table.clear()

    for raw in src.splitlines():
        line = raw.rstrip()
        m_head = re.match(r"(#{1,4})\s+(.*)", line)
        m_item = re.match(r"(\s*)([-*]|\d+\.)\s+(.*)", line)
        if line.lstrip().startswith("|"):
            flush_para(); close_lists(); flush_quote()
            table.append(line)
            continue
        flush_table()
        if line.startswith(">"):
            flush_para(); close_lists()
            quote.append(line[1:].strip())
            continue
        flush_quote()
        if not line.strip():
            flush_para()
            continue
        if m_head:
            flush_para(); close_lists()
            level = len(m_head.group(1)) + 1
            out.append(f"<h{level}>{_inline(m_head.group(2))}</h{level}>")
        elif m_item:
            flush_para()
            depth = len(m_item.group(1).replace("\t", "  ")) // 2 + 1
            kind = "ol" if m_item.group(2)[0].isdigit() else "ul"
            close_lists(depth)
            if len(lists) == depth and lists[-1] != kind:
                close_lists(depth - 1)
            while len(lists) < depth:
                lists.append(kind)
                out.append(f"<{kind}>")
            out.append(f"<li>{_inline(m_item.group(3))}</li>")
        elif lists and raw.startswith("  "):
            out[-1] = out[-1][:-5] + " " + _inline(line.strip()) + "</li>"
        else:
            close_lists()
            para.append(line.strip())
    flush_para(); flush_quote(); close_lists(); flush_table()
    return "\n".join(out)


class Site:
    def __init__(self, ws):
        self.ws = ws
        self.tok = token(ws)

    def url(self, kind, rel=""):
        return f"/{self.tok}/{kind}/{quote(rel)}" if kind else f"/{self.tok}/"

    def f(self, path):
        return self.url("f", self.ws.rel(path))

    def media(self, path, label=""):
        u = self.f(path)
        cap = f"<div class='muted'>{html.escape(label)} · <a href='{u}'>open</a></div>" if label else ""
        if path.suffix.lower() in VIDEO:
            return f"<video src='{u}' controls playsinline preload='metadata'></video>{cap}"
        return f"<a href='{u}'><img src='{u}' loading='lazy' alt=''></a>{cap}"

    def crumbs(self, *parts):
        links = [f"<a href='{self.url('')}'>studio</a>"] + list(parts)
        return " / ".join(links)

    # -- index --
    def index(self):
        body = []
        projects = self.ws.list_projects()
        rows = []
        for name in projects:
            p = Project(self.ws, name)
            shots = [p.shot(s) for s in p.shots()]
            takes = sum(len(s["takes"]) for s in shots)
            pending = sum(len(s.get("pending", [])) for s in shots)
            extra = f"<span class='tag warn'>{pending} rendering</span>" if pending else ""
            rows.append(f"<div class='card'><h3><a href='{self.url('p', name)}'>{html.escape(p.meta.get('title', name))}</a>{extra}</h3>"
                        f"<div class='muted'>{len(p.characters())} characters · {len(shots)} shots · {takes} takes</div></div>")
        body.append("<h2>Projects</h2>" + ("".join(rows) or "<p class='muted'>No projects yet.</p>"))
        recent = sorted((f for f in self.ws.projects.glob("*/shots/*/takes/*") if f.suffix.lower() in VIDEO),
                        key=lambda f: f.stat().st_mtime, reverse=True)[:6] if self.ws.projects.exists() else []
        if recent:
            cards = "".join(f"<div class='card'>{self.media(v, f'{v.parts[-5]} / {v.parts[-3]} / {v.name} · {_when(v)}')}</div>"
                            for v in recent)
            body.append(f"<h2>Latest takes</h2><div class='grid'>{cards}</div>")
        cuts = sorted(self.ws.projects.glob("*/cuts/*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True)[:4] \
            if self.ws.projects.exists() else []
        if cuts:
            body.append("<h2>Cuts</h2><div class='grid'>" +
                        "".join(f"<div class='card'>{self.media(c, f'{c.parts[-3]} / {c.name} · {_when(c)}')}</div>" for c in cuts) + "</div>")
        body.append(f"<h2>Files</h2><p><a href='{self.url('b')}'>Browse the whole workspace</a></p>")
        return _page(f"anime_studio · {self.ws.root.name}", "".join(body), self.crumbs())

    # -- project --
    def project(self, name):
        p = Project(self.ws, name)
        body = []
        if p.meta.get("style"):
            body.append(f"<p class='muted'>{html.escape(p.meta['style'])}</p>")
        docs = sorted(p.dir.glob("*.md"))
        if docs:
            body.append("<h2>Documents</h2><ul class='files'>" + "".join(
                f"<li><a href='{self.f(d)}'>{html.escape(d.stem)}</a> <span class='muted'>{_when(d)}</span></li>"
                for d in docs) + "</ul>")
        chars = []
        for c in p.characters():
            data = p.character(c)
            img = self.media(data["sheet_path"]) if data.get("sheet_path") and data["sheet_path"].exists() else ""
            chars.append(f"<div class='card'><h3>{html.escape(c)}</h3>{img}"
                         f"<div class='muted'>{html.escape(data.get('identity', ''))}</div></div>")
        if chars:
            body.append("<h2>Characters</h2><div class='grid'>" + "".join(chars) + "</div>")
        for s in p.shots():
            body.append(self.shot_card(p, p.shot(s)))
        body.append(f"<p><a href='{self.url('b', p.dir.relative_to(self.ws.root).as_posix())}'>All files in this project</a></p>")
        return _page(p.meta.get("title", name), "".join(body), self.crumbs(html.escape(name)))

    def shot_card(self, p, shot):
        sid = shot["id"]
        status = shot.get("status", "")
        tag = f"<span class='tag'>{html.escape(status)}</span>"
        pending = shot.get("pending", [])
        if pending:
            tag += f"<span class='tag warn'>{len(pending)} rendering</span>"
        out = [f"<div class='card'><h3>{html.escape(sid)} {html.escape(shot.get('title') or '')}{tag}</h3>"]
        if shot.get("action"):
            out.append(f"<div class='muted'>{html.escape(shot['action'])}</div>")
        frames = [(fr, p.frame_path(shot, fr)) for fr in FRAMES]
        frames = [(fr, f) for fr, f in frames if f and f.exists()]
        if frames:
            out.append("<div class='pair'>" + "".join(f"<div>{self.media(f, fr + ' frame')}</div>" for fr, f in frames) + "</div>")
        takes_dir = p.shot_dir(sid) / "takes"
        for t in sorted(shot.get("takes", []), key=lambda t: t["n"], reverse=True):
            label = f"take {t['n']}"
            if t.get("credits") is not None:
                label += f" · {t['credits']} credits"
            if t.get("approved"):
                label += " · approved"
            vid = takes_dir / (t.get("final_file") or t["file"])
            if vid.exists():
                out.append(f"<div style='margin-top:10px'>{self.media(vid, label)}</div>")
            strip = takes_dir / t.get("strip", "")
            if t.get("strip") and strip.exists():
                out.append(self.media(strip))
            if t.get("notes"):
                out.append(f"<div class='muted'>{html.escape(t['notes'])}</div>")
        prompt = shot.get("video", {}).get("prompt")
        if prompt:
            out.append(f"<details><summary>video prompt</summary><pre>{html.escape(prompt)}</pre></details>")
        out.append("</div>")
        return "".join(out)

    # -- file browser --
    def browse(self, rel):
        d = self.safe(rel)
        if d is None or not d.is_dir():
            return None
        items = []
        if d != self.ws.root:
            items.append(f"<li><a href='{self.url('b', d.parent.relative_to(self.ws.root).as_posix())}'>..</a></li>")
        for x in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if not self.allowed(x):
                continue
            r = x.relative_to(self.ws.root).as_posix()
            if x.is_dir():
                items.append(f"<li><a href='{self.url('b', r)}'>{html.escape(x.name)}/</a></li>")
            else:
                size = x.stat().st_size
                items.append(f"<li><a href='{self.url('f', r)}'>{html.escape(x.name)}</a> "
                             f"<span class='muted'>{size / 1e6:.1f} MB · {_when(x)}</span></li>")
        title = d.relative_to(self.ws.root).as_posix() if d != self.ws.root else self.ws.root.name
        return _page(title, f"<ul class='files'>{''.join(items)}</ul>", self.crumbs("files"))

    # -- safety --
    def allowed(self, path):
        rel = path.relative_to(self.ws.root)
        if any(part.startswith(".") for part in rel.parts):
            return False
        return not (len(rel.parts) == 1 and rel.parts[0] == MARKER) and not path.name.endswith((".part", ".tmp"))

    def safe(self, rel):
        try:
            target = (self.ws.root / unquote(rel)).resolve()
            target.relative_to(self.ws.root)
        except (ValueError, OSError):
            return None
        return target if target.exists() and self.allowed(target) else None


def make_handler(site):
    class Handler(BaseHTTPRequestHandler):
        server_version = "anime_studio"
        sys_version = ""

        def log_message(self, fmt, *args):
            sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

        def do_HEAD(self):
            self.do_GET(head=True)

        def do_GET(self, head=False):
            path = urlsplit(self.path).path
            prefix = f"/{site.tok}"
            if path == prefix:
                return self.redirect(prefix + "/")
            if not path.startswith(prefix + "/"):
                return self.error(404)
            rest = path[len(prefix) + 1:]
            kind, _, rel = rest.partition("/")
            try:
                if kind == "":
                    return self.html(site.index(), head)
                if kind == "p":
                    name = unquote(rel).strip("/")
                    if name not in site.ws.list_projects():
                        return self.error(404)
                    return self.html(site.project(name), head)
                if kind == "b":
                    page = site.browse(rel)
                    return self.html(page, head) if page else self.error(404)
                if kind == "f":
                    f = site.safe(rel)
                    if not (f and f.is_file()):
                        return self.error(404)
                    if f.suffix.lower() == ".md" and "raw" not in urlsplit(self.path).query:
                        text = f.read_text(encoding="utf-8", errors="replace")
                        title = f.stem
                        crumbs = site.crumbs(html.escape(f.parent.name), html.escape(f.name))
                        return self.html(_page(title, f"<div class='doc'>{markdown(text)}</div>", crumbs), head)
                    return self.file(f, head)
            except SystemExit as e:      # a broken project file shows as a message, not a crash
                return self.html(_page("Error", f"<pre>{html.escape(str(e))}</pre>"), head, 500)
            return self.error(404)

        def redirect(self, to):
            self.send_response(302)
            self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def error(self, code):
            body = b"Not found" if code == 404 else b"Error"
            self.send_response(code)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def html(self, page, head=False, code=200):
            data = page.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def file(self, path, head=False):
            size = path.stat().st_size
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range")
            if rng:
                m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", rng)
                if m and (m.group(1) or m.group(2)):
                    if m.group(1):
                        start = int(m.group(1))
                        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                    else:
                        start = max(0, size - int(m.group(2)))
                    if start > end or start >= size:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    code = 206
            self.send_response(code)
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix.lower() in (".md", ".txt", ".csv", ".json", ".jsonl", ".log"):
                ctype = "text/plain; charset=utf-8"
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head:
                return
            try:
                with open(path, "rb") as fh:
                    fh.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = fh.read(min(256 * 1024, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass   # the player closed the connection, which is normal while seeking

    return Handler


def serve(ws, host="0.0.0.0", port=None, rotate=False):
    port = port or ws.get("serve_port", DEFAULT_PORT)
    token(ws, rotate)
    site = Site(ws)
    httpd = ThreadingHTTPServer((host, port), make_handler(site))
    httpd.daemon_threads = True
    hosts = lan_addresses() if host in ("0.0.0.0", "") else [host]
    print(f"Serving {ws.root} read-only. Open on a device on the same network:", flush=True)
    for h in hosts:
        print(f"  http://{h}:{port}/{site.tok}/", flush=True)
    print("Ctrl+C stops it. `studio serve --new-token` invalidates old links.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
