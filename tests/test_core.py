"""Offline tests: no Codex, Higgsfield or network calls. Run with  python -m unittest"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from anime_studio import cli, ledger
from anime_studio.cli import _set_path, build_parser
from anime_studio.engines import codex as cx
from anime_studio.engines import higgsfield as hf
from anime_studio.project import Project, build_image_brief, build_video_prompt, next_version
from anime_studio.workspace import find_workspace, init_workspace

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


class StudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = init_workspace(self.root / "ws", make_default=False, codex_model="test-model")
        sheet = self.root / "sheet.png"
        sheet.write_bytes(PNG)
        self.p = Project.create(self.ws, "demo", style="flat cel shading", rules=["never mirror the dragon"])
        self.p.add_character("hero_girl", sheet, "red scarf, short black hair")
        self.p.add_character("dragon", sheet, "long horn on his right")
        self.p.new_shot("s01", "Chase", ["hero_girl", "dragon"], "she runs", 8)

    def tearDown(self):
        self.tmp.cleanup()

    def test_workspace_found_from_subfolder(self):
        sub = self.ws.root / "projects" / "demo"
        old = os.getcwd()
        os.environ.pop("ANIME_STUDIO_HOME", None)
        try:
            os.chdir(sub)
            self.assertEqual(find_workspace().root, self.ws.root)
        finally:
            os.chdir(old)

    def test_versions_never_overwrite(self):
        d = self.p.char_dir("hero_girl")
        self.assertTrue((d / "sheet_v1.png").exists())
        self.assertEqual(next_version(d, "sheet", ".png").name, "sheet_v2.png")

    def test_image_brief_includes_style_identity_rules_and_refs(self):
        shot = self.p.shot("s01")
        shot["frames"]["start"]["prompt"] = "She sprints across the field."
        brief, refs = build_image_brief(self.p, shot, "start")
        for text in ("flat cel shading", "red scarf", "long horn on his right",
                     "never mirror the dragon", "She sprints"):
            self.assertIn(text, brief)
        self.assertEqual(len(refs), 2)

    def test_end_frame_uses_start_frame_as_reference(self):
        shot = self.p.shot("s01")
        shot["frames"]["end"]["prompt"] = "She lands."
        start = self.p.shot_dir("s01") / "start_v1.png"
        start.write_bytes(PNG)
        shot["frames"]["start"]["file"] = start.name
        _, refs = build_image_brief(self.p, shot, "end")
        self.assertEqual(refs[-1][0], start)

    def test_missing_prompts_are_refused(self):
        shot = self.p.shot("s01")
        with self.assertRaises(SystemExit):
            build_image_brief(self.p, shot, "start")
        with self.assertRaises(SystemExit):
            build_video_prompt(self.p, shot)

    def test_set_path_parses_json_values(self):
        d = {}
        _set_path(d, "video.duration", "12")
        _set_path(d, "video.prompt", "plain text")
        self.assertEqual(d, {"video": {"duration": 12, "prompt": "plain text"}})

    def test_codex_prompt_is_not_swallowed_by_image_flag(self):
        args = cx.build_args("codex", self.ws, [self.root / "a.png", self.root / "b.png"],
                             self.root / "last.txt", "THE PROMPT")
        self.assertEqual(args[-1], "THE PROMPT")
        last_i = max(i for i, a in enumerate(args) if a == "-i")
        self.assertTrue(args[last_i + 2].startswith("-"), "an option must follow the last -i file")
        self.assertIn("test-model", args)

    def test_ledger_counts_only_successes(self):
        ledger.record(self.ws, project="demo", kind="video", credits=10, status="ok")
        ledger.record(self.ws, project="demo", kind="video", credits=99, status="failed")
        self.assertEqual(ledger.spent(self.ws, "demo"), 10)

    def test_higgsfield_json_is_strict(self):
        self.assertEqual(hf.parse_json('{"credits": 10}'), {"credits": 10})
        self.assertEqual(hf.parse_json('Uploading s.png...\n{"credits": 10}'), {"credits": 10})
        with self.assertRaises(hf.HiggsfieldError):
            hf.parse_json("25 credits")  # what a truncated .cmd call printed

    def test_higgsfield_job_ids_from_any_wrapper(self):
        jid = "0611c48b-3e13-4f36-8983-b99248fe159d"
        for res in ({"id": jid}, [{"id": jid}], {"jobs": [{"id": jid}]}, {"job_ids": [jid]}, [jid]):
            self.assertEqual(hf.job_ids(res), [jid])

    def test_result_url_ignores_reference_media(self):
        job = {"id": "x", "status": "completed",
               "params": {"medias": [{"data": {"url": "https://cdn/ref.png"}}]},
               "result_url": "https://cdn/out.mp4"}
        self.assertEqual(hf.result_url(hf._checked(job, "x")), "https://cdn/out.mp4")

    def test_refused_and_unfinished_jobs(self):
        with self.assertRaises(hf.JobFailed) as e:
            hf._checked({"status": "nsfw"}, "x")
        self.assertEqual(e.exception.status, "nsfw")
        with self.assertRaises(hf.HiggsfieldError):
            hf._checked({"status": "in_progress"}, "x")

    def test_higgsfield_args(self):
        a = hf.job_args("kling_4_5_preview", {"prompt": "go", "draft": True, "off": False, "skip": None},
                        {"start-image": Path("s.png")})
        self.assertEqual(a, ["kling_4_5_preview", "--prompt", "go", "--draft", "true", "--off", "false",
                             "--start-image", "s.png"])
        with self.assertRaises(hf.HiggsfieldError):
            hf.job_args("m", {}, {"first-frame": "s.png"})

    def test_request_checked_against_model(self):
        info = {"job_type": "m", "params": [{"name": "prompt"}, {"name": "start_image"},
                                            {"name": "resolution", "enum": ["480p", "1080p"]}]}
        hf.check_request(info, {"prompt": "x", "resolution": "480p"}, {"start-image": "s.png"})
        for params, media in (({"resolutoin": "480p"}, {}), ({"resolution": "720p"}, {}),
                              ({}, {"end-image": "e.png"})):
            with self.assertRaises(hf.HiggsfieldError):
                hf.check_request(info, params, media)

    def test_cli_binary_preferred_over_batch_shim(self):
        exe = "hf.exe" if sys.platform == "win32" else "hf"
        npm = self.root / "npm"
        vendor = npm / "node_modules" / "@higgsfield" / "cli" / "vendor"
        vendor.mkdir(parents=True)
        (vendor / exe).write_bytes(b"")
        (npm / "higgsfield.cmd").write_text("@echo off")
        env = {k: v for k, v in os.environ.items() if k not in ("ANIME_STUDIO_HIGGSFIELD", "APPDATA")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(shutil, "which", lambda n: str(npm / "higgsfield.cmd") if n == "higgsfield" else None):
            self.assertEqual(hf.find_cli(), [str(vendor / exe)])
            (vendor / exe).unlink()
            with self.assertRaises(hf.HiggsfieldError):
                hf.find_cli()  # never fall back to the .cmd that truncates prompts

    def _info(self, draft=True, mode=False):
        params = [{"name": "prompt"}, {"name": "duration"}, {"name": "start_image"}, {"name": "end_image"},
                  {"name": "resolution", "enum": ["480p", "1080p"] if draft else ["720p", "1080p"]}]
        if draft:
            params += [{"name": "draft"}, {"name": "draft_job_id"}]
        if mode:
            params += [{"name": "mode", "enum": ["text-to-video", "image-to-video"]}]
        return {"job_type": "m", "params": params}

    def _shot_with_frames(self):
        shot = self.p.shot("s01")
        shot["video"]["prompt"] = "she runs"
        for frame in ("start", "end"):
            f = self.p.shot_dir("s01") / f"{frame}_v1.png"
            f.write_bytes(PNG)
            shot["frames"][frame]["file"] = f.name
        return shot

    def test_video_request_draft_and_mode(self):
        shot = self._shot_with_frames()
        _, params, media = cli._video_request(self.p, shot, self._info(draft=True))
        self.assertEqual((params["resolution"], params["draft"]), ("480p", True))
        self.assertEqual(sorted(media), ["end-image", "start-image"])
        _, params, _ = cli._video_request(self.p, shot, self._info(draft=False, mode=True))
        self.assertNotIn("draft", params)
        self.assertEqual(params["mode"], "image-to-video")
        with self.assertRaises(SystemExit):
            cli._video_request(self.p, shot, self._info(draft=True), {"n": 1, "job_id": "j", "settings": {}})
        _, params, media = cli._video_request(self.p, shot, self._info(draft=True),
                                              {"n": 1, "job_id": "j", "settings": {"draft": True}})
        self.assertEqual((params, media), ({"draft_job_id": "j", "resolution": "1080p"}, {}))

    def test_video_references_and_reference_mode(self):
        shot = self.p.shot("s01")
        shot["video"]["prompt"] = "she runs"
        ref = self.p.dir / "plate.png"
        ref.write_bytes(PNG)
        shot["video"]["references"] = {"image": ["plate.png"]}
        info = self._info(draft=False)
        info["params"] += [{"name": "image_references"},
                           {"name": "mode", "enum": ["text-to-video", "image-to-video", "reference-to-video"]}]
        _, params, media = cli._video_request(self.p, shot, info)
        self.assertEqual(media["image-references"], [ref])
        self.assertEqual(params["mode"], "reference-to-video")
        shot["video"]["references"] = {"image": ["missing.png"]}
        with self.assertRaises(SystemExit):
            cli._video_request(self.p, shot, info)
        seed = self._info(draft=True)
        seed["params"] += [{"name": "mode", "enum": ["t2v", "omni_reference", "video_edit"]}]
        _, params, _ = cli._video_request(self.p, self._shot_with_frames(), seed)
        self.assertEqual(params["mode"], "omni_reference")

    def _pending(self, job_id, credits=10):
        shot = self.p.shot("s01")
        shot.setdefault("pending", []).append({"job_id": job_id, "final_of": None, "model": "m",
                                               "settings": {"resolution": "480p", "draft": True},
                                               "credits": credits, "submitted": 0})
        self.p.save_shot("s01", shot)
        ledger.record(self.ws, project="demo", shot="s01", kind="video", credits=credits,
                      status="submitted", job_id=job_id)

    def test_collect_saves_take_and_settles_ledger(self):
        self._pending("job-ok")
        self.assertEqual(len(ledger.pending(self.ws)), 1)
        job = {"id": "job-ok", "status": "completed", "result_url": "https://cdn/out.mp4"}
        with mock.patch.object(hf, "wait", return_value=job), \
                mock.patch.object(hf, "download", side_effect=lambda u, d: Path(d)), \
                mock.patch.object(cli.media, "strip", side_effect=lambda v: Path(str(v) + ".jpg")):
            cli._collect(self.ws, self.p, "s01", "job-ok", 1)
        shot = self.p.shot("s01")
        self.assertEqual([t["file"] for t in shot["takes"]], ["take_01_480p.mp4"])
        self.assertEqual(shot["pending"], [])
        self.assertEqual(ledger.pending(self.ws), [])
        self.assertEqual(ledger.spent(self.ws, "demo"), 10)

    def test_refused_job_is_not_counted(self):
        self._pending("job-nsfw")
        with mock.patch.object(hf, "wait", side_effect=hf.JobFailed("job-nsfw", "nsfw")):
            with self.assertRaises(SystemExit):
                cli._collect(self.ws, self.p, "s01", "job-nsfw", 1)
        self.assertEqual(self.p.shot("s01")["pending"], [])
        self.assertEqual(ledger.spent(self.ws, "demo"), 0)

    def test_interrupted_wait_keeps_job_pending(self):
        self._pending("job-slow")
        with mock.patch.object(hf, "wait", side_effect=hf.HiggsfieldError("still running")):
            with self.assertRaises(SystemExit):
                cli._collect(self.ws, self.p, "s01", "job-slow", 1)
        self.assertEqual(len(self.p.shot("s01")["pending"]), 1)
        self.assertEqual(ledger.spent(self.ws, "demo"), 10)

    def test_submit_retries_only_upload_failures(self):
        calls = []
        def fake_run(args, **kw):
            calls.append(args)
            if len(calls) == 1:
                raise hf.HiggsfieldError("Higgsfield API error (HTTP 520). failed to PUT media bytes to upload_url: 520")
            return '{"id": "11111111-2222-3333-4444-555555555555"}'
        with mock.patch.object(hf, "run", side_effect=fake_run):
            job, _ = hf.submit("m", {"prompt": "x"}, pause=0)
        self.assertEqual((job, len(calls)), ("11111111-2222-3333-4444-555555555555", 2))
        with mock.patch.object(hf, "run", side_effect=hf.HiggsfieldError("insufficient credits")) as r:
            with self.assertRaises(hf.HiggsfieldError):
                hf.submit("m", {"prompt": "x"}, pause=0)
        self.assertEqual(r.call_count, 1)

    def test_no_wait_queues_job_without_collecting(self):
        import argparse
        shot = self._shot_with_frames()
        self.p.save_shot("s01", shot)
        a = argparse.Namespace(workspace=str(self.ws.root), project="demo", shot="s01", yes=True,
                               timeout=1, no_wait=True)
        with mock.patch.object(hf, "model_info", return_value=self._info(draft=True)), \
                mock.patch.object(hf, "quote", return_value=4), \
                mock.patch.object(hf, "submit", return_value=("job-q", "{}")), \
                mock.patch.object(cli, "_collect") as collect:
            cli.cmd_draft(a)
        collect.assert_not_called()
        self.assertEqual([x["job_id"] for x in self.p.shot("s01")["pending"]], ["job-q"])
        self.assertEqual(len(ledger.pending(self.ws)), 1)

    def test_cut_command_trims_and_twos(self):
        with mock.patch.object(cli.media, "need", return_value="ffmpeg"):
            cmd = cli.media.concat_cmd(["a.mp4", "b.mp4"], "out.mp4", 848, 480, twos=True,
                                       trims=[(0.5, 4.0), None], keep_audio=True)
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("[0:v]trim=start=0.500:end=4.000,setpts=PTS-STARTPTS,", graph)
        self.assertIn("[0:a]atrim=start=0.500:end=4.000,asetpts=PTS-STARTPTS[a0]", graph)
        self.assertIn("[1:a]anull[a1]", graph)
        self.assertIn("fps=12,fps=24[v0]", graph)
        self.assertIn("concat=n=2:v=1:a=1[v][a]", graph)

    def test_serve_token_ranges_and_safety(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from anime_studio import serve
        take = self.p.shot_dir("s01") / "takes" / "take_01_480p.mp4"
        take.write_bytes(bytes(range(256)) * 4)
        site = serve.Site(self.ws)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(site))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def get(path, **headers):
            req = urllib.request.Request(base + path, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                return e.code, b"", e.headers
        try:
            tok = f"/{site.tok}"
            self.assertEqual(get(tok + "/")[0], 200)
            self.assertEqual(get(tok + "/p/demo")[0], 200)
            rel = "projects/demo/shots/s01/takes/take_01_480p.mp4"
            code, body, h = get(f"{tok}/f/{rel}", Range="bytes=10-19")
            self.assertEqual((code, body, h["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/1024"))
            self.assertEqual(get(f"{tok}/f/{rel}", Range="bytes=-4")[1], bytes(range(252, 256)))
            self.assertEqual(get(f"{tok}/f/{rel}", Range="bytes=5000-")[0], 416)
            for bad in ("/wrong/", "/", f"{tok}/f/studio.json", f"{tok}/f/..%2F..%2Fsecret.txt",
                        f"{tok}/p/nope", f"{tok}/b/..%2F"):
                self.assertEqual(get(bad)[0], 404, bad)
            self.assertEqual(serve.token(self.ws), site.tok)          # kept between runs
            self.assertNotEqual(serve.token(self.ws, rotate=True), site.tok)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_rules_reach_video_prompts(self):
        shot = self.p.shot("s01")
        shot["video"]["prompt"] = "she runs"
        self.assertIn("never mirror the dragon", build_video_prompt(self.p, shot))

    def test_markdown_pages(self):
        from anime_studio.serve import markdown
        out = markdown("# Title\n\nSome **bold** <b>x</b>\n- a\n1. one\n\n> SHE: hi")
        for part in ("<h2>Title</h2>", "<strong>bold</strong>", "&lt;b&gt;", "<ul>\n<li>a</li>\n</ul>",
                     "<ol>\n<li>one</li>", "<blockquote><p>SHE: hi</p></blockquote>"):
            self.assertIn(part, out)
        tab = markdown("Intro\n\n| | A | B |\n| --- | --- | --- |\n| x | **1** | 2 |\n\nAfter")
        for part in ("<thead><tr><th></th><th>A</th><th>B</th></tr></thead>",
                     "<tr><td>x</td><td><strong>1</strong></td><td>2</td></tr>", "<p>After</p>"):
            self.assertIn(part, tab)
        links = markdown("See [Wiki](https://en.wikipedia.org/wiki/The_Chosen_One_(trope)) and [bad](javascript:alert(1)).")
        self.assertIn('<a href="https://en.wikipedia.org/wiki/The_Chosen_One_(trope)" rel="noreferrer">Wiki</a>', links)
        self.assertNotIn("javascript:alert(1)\"", links)
        self.assertNotIn('href="javascript', links)

    def test_parser_has_all_commands(self):
        p = build_parser()
        for cmd in ("init", "doctor", "new", "char", "shot", "image", "frame", "img",
                    "quote", "draft", "final", "fetch", "approve", "strip", "cut", "budget", "serve", "link"):
            p.parse_args([cmd] + {"init": ["x"], "new": ["x"], "char": ["x"], "shot": ["x"],
                                  "image": ["x", "s", "start"], "frame": ["x", "s", "end", "f.png"],
                                  "img": ["p", "--out", "o.png"], "quote": ["x", "s"], "draft": ["x", "s"],
                                  "final": ["x", "s", "1", "--no-wait"], "fetch": ["x"], "approve": ["x", "s", "1"], "strip": ["v.mp4"],
                                  "cut": ["x", "--latest", "--twos", "--size", "848x480"]}.get(cmd, []))


if __name__ == "__main__":
    unittest.main()
