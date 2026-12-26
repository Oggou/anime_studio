# anime_studio guide

## 1. How it fits together

| Step | Tool | Costs |
| --- | --- | --- |
| Character sheets, start and end keyframes | Codex CLI image tool (`codex exec`) | Your ChatGPT plan's Codex allowance |
| Kling video takes (480p drafts, 1080p finals) | Higgsfield CLI (`higgsfield generate`) | Higgsfield plan credits |
| Frame strips, assembly | ffmpeg | Free |

The studio adds the parts those tools lack:
- a fixed place for every file
- prompts assembled the same way every time: style, character identity, rules, then the shot
- versions instead of overwrites
- quotes before spending, and a ledger of every job

## 2. Setup

1. **Install.** Run `install.ps1` (Windows) or `install.sh` (macOS/Linux) from the repo folder. Both install the package, check ffmpeg, the Higgsfield CLI and Codex, and run `studio doctor`.
2. **Codex.** Run `codex login` and choose ChatGPT. Image generation needs a ChatGPT plan that includes it. Make sure `OPENAI_API_KEY` is not set, or Codex bills images to the API (the studio refuses to run in that case).
3. **Higgsfield.** Run `higgsfield auth login`, which signs in through your browser. If a command later says "No workspace selected", run `higgsfield workspace list`, then `higgsfield workspace set <id>`.
4. **Workspace.** Run `studio init <folder>`. A workspace holds `studio.json`, `projects/`, `logs/` and `ledger.csv`. It's found automatically from any folder inside it, from `ANIME_STUDIO_HOME`, or as the default set by `init`. Keep workspaces outside the code repo; they hold your art.
5. **Check.** Run `studio doctor` until every line says `[ok]`.

### Settings in studio.json
| Key | Default | Meaning |
| --- | --- | --- |
| `codex_model` | none | Model for image turns. Set it if your Codex default is refused for ChatGPT logins (e.g. `"gpt-6-astra"`). |
| `codex_effort` | `"low"` | Reasoning effort for image turns. Low keeps them fast. |
| `codex_path` | auto | Full path to a codex executable, if auto-detection picks the wrong one. |
| `image_aspect` | `"16:9 landscape"` | Default frame shape. |
| `video_model` | `"kling_4_5_preview"` | Default model for new shots. |
| `max_credits_per_job` | `40` | A quote above this is refused. |
| `max_credits_total` | none | Refuse jobs that would push the ledger past this total. |
| `serve_port` | `8765` | Port for `studio serve`. |
| `serve_token` | created on first `serve` | Secret part of every review link. `studio serve --new-token` replaces it. |

## 3. Workflow

### Project and style
```
studio new skyfall --style "hand-drawn anime film look: clean ink lines, flat cel shading, muted colors" \
  --rule "The dragon's long horn is always on HIS RIGHT; never mirror him"
```
The style and rules are added to every image and video prompt in the project.

### Characters
```
studio char skyfall add mira --sheet mira_sheet.png --identity "17, short silver hair, green scarf, brown flight jacket, goggles on her forehead"
studio char skyfall           # list
```
- **The sheet** is attached as a reference whenever the character is in a shot.
- **The identity line** is repeated in every prompt.

Keep the identity to the traits that must never drift: age, hair, colors, costume and asymmetries. To change a design, add a new sheet. It becomes `sheet_v2.png`, and the old one is kept.

### Shots
One shot is **one action**, 5–15 seconds, with one or two characters and one location.
```
studio shot skyfall new s01_dive --characters mira,drake --duration 10 --title "The dive"
studio shot skyfall set s01_dive frames.start.prompt "Dusk over cliffs. Mira runs left to right along the edge..."
studio shot skyfall set s01_dive frames.end.prompt "Same place and camera side. The dragon has passed overhead..."
studio shot skyfall set s01_dive video.prompt "The dragon dives low over Mira; she throws herself flat on the rock..."
studio shot skyfall show s01_dive
```
- `shot set` accepts `@file.txt` to read a long prompt from a file.
- JSON values are parsed, so `studio shot skyfall set s01_dive video.duration 8` sets a number.
- Model-specific video parameters go under `video.params`, e.g. `video.params.aspect_ratio "16:9"`.

### Keyframes (Codex, no credits)
```
studio image skyfall s01_dive start
studio image skyfall s01_dive end
studio image skyfall s01_dive start --dry-run    # show the assembled brief and references
```
- The **end** frame automatically gets the **start** frame as a reference, so the location, lighting and camera side match.
- Each run writes `start_vN.png` or `end_vN.png` and points the shot at the newest version.
- Codex takes about one to two minutes per image.

Made an image somewhere else (ChatGPT, Blender, a drawing)? Import it:
```
studio frame skyfall s01_dive start C:\path\to\image.png
```

### Video (Higgsfield credits)
```
studio quote skyfall s01_dive          # price only
studio draft skyfall s01_dive --yes    # 480p draft for models that support drafts
```
- `draft` sends the video prompt plus the start and end frames named in `video.use_frames`.
- Before quoting, every parameter and frame is checked against the model's own parameter list (`higgsfield model get <model>`), so a typo or an unsupported frame fails before any credits move.
- Models with a `mode` switch (such as Kling 4.0) are set to `image-to-video` automatically when frames are sent.
- The job is written to the ledger as `submitted` the moment Higgsfield accepts it. The studio then waits, downloads the clip to `takes/take_NN_480p.mp4` and writes a frame strip next to it.
- If the wait is interrupted (timeout, closed terminal), nothing is lost: `studio fetch skyfall s01_dive` collects it later. `studio fetch skyfall` collects every pending job in the project. `--job <id>` attaches a job started elsewhere.
- Reference media: add `"references": {"image": ["characters/hero/sheet_v1.png", "plates/street.png"], "video": ["moves/kick.mp4"]}` to a shot's `video` block. Paths are relative to the project folder or the workspace, and are numbered in that order, so the prompt can say "Image 1 is ...". When a model has a reference mode (Kling 4.0's `reference-to-video`, Seedance's `omni_reference`), the studio switches to it.
- To render several shots at once, queue them with `--no-wait` (`studio draft skyfall s02_turn --yes --no-wait`, one per shot), then run `studio fetch skyfall` once to collect them all. Run the queue commands one after another, not in parallel, so the ledger stays consistent.
- A job the service refuses (status `nsfw`, `failed`) is marked in the ledger and not counted as spent, because Higgsfield refunds it.
- Review the strip and the clip, then:
```
studio approve skyfall s01_dive 2      # take 2 goes into the cut
studio final skyfall s01_dive 2 --yes  # 1080p re-render of that take (drafts only)
studio fetch skyfall s01_dive          # collect a job whose wait was interrupted
studio cut skyfall                     # approved takes in shot order -> cuts/skyfall_cut_vN.mp4
studio cut skyfall --shots s03,s01,s02
studio cut skyfall --latest --size 848x480 --twos   # quick review cut of the newest takes
studio budget
```
- `--twos` holds every drawing for two frames (12 drawings a second, played at 24), the way most TV anime is timed. It hides the floaty in-between frames video models make. Set `"timing": "twos"` in `project.json` to make it the default, and `--no-twos` turns it off for one cut.
- Trim a take in the cut by adding `"edit": {"in": 0.5, "out": 8.8}` (seconds) to the shot. Use it to drop the static second or two many clips end on.
- `--latest` uses each shot's newest take when none is approved, for review cuts before you approve anything.

Choosing a model: set `video.model` on a shot (`studio shot skyfall set s01_dive video.model kling4_0`) and extra parameters under `video.params` (`video.params.resolution 720p`). Prices quoted by `studio quote` for a 10-second shot with frames, checked on 2026-12-25; prices change, so always quote:

| Model | Frames | Draft path | 10 s quote |
| --- | --- | --- | --- |
| `kling_4_5_preview` | start + end | 480p draft, then `final` at 1080p | 10 (draft), 25 (1080p) |
| `kling4_0` | start + end | none; 720p, 1080p or 4K | 25 (720p), 37.5 (1080p) |
| `kling_4_0_flash` | start only | none; 720p | 15 |

Only models whose parameters include `draft` and `draft_job_id` get the 480p draft; `studio final` re-renders such a draft from its job id.

### Reviewing on a phone or another computer
```
studio serve                           # read-only review page on your network
studio link projects/skyfall/shots/s01_dive/takes/take_02_480p.mp4   # direct link to one file
```
- `serve` prints a link like `http://192.168.1.20:8765/<token>/`. Open it on any device on the same Wi-Fi: projects, character sheets, keyframes, every take with a video player and frame strip, latest takes and cuts, and a file browser.
- Every URL contains a secret token, so others on the network can't browse it by guessing. Only files inside the workspace are served, never `studio.json`, and nothing can be changed through it.
- Video is served with byte ranges, which iPhone Safari needs to play MP4.
- Markdown files in a project's folder (a script, notes) are listed under Documents and shown as formatted pages; add `?raw` to a link for the plain text.
- It's plain HTTP inside your network. Don't forward the port to the internet; use `--host 127.0.0.1` to keep it to this computer.
- Windows: the first time, Windows Firewall may ask whether Python may accept connections. If your Wi-Fi is set to Public and you'd rather not allow that, run `serve` with a Python that already has a firewall rule, or set the network to Private.
- Agents can send you `studio link <file>` URLs when files are too big for a chat.

## 4. Prompting rules that work
These lessons come from a ten-minute pilot that didn't work.
1. **One scene per shot, but chain the actions inside it.** Don't pack several locations and speakers into one generation. But a fight beat with a single action ("she swings") comes out stiff. Write three to five linked actions in half-second steps: wind-up, attack, answer, consequence.
2. **Write what the camera sees.** Inner thoughts ("she realizes…") and tiny props won't render. Show the realization as an action.
3. **Lock designs with sheets plus identity lines.** Never let a lucky take redefine a character.
4. **Asymmetry needs a rule.** A one-horned dragon or a scar on one side should be a project rule, and you should never mirror a shot to fix screen direction.
5. **Keep dialogue out of action shots.** For lines, use static medium shots, or voices added afterwards.
6. **Draft first.** Review the frame strip before paying for 1080p.
7. **For action, write sakuga cues and the camera.** For example: "animated on twos, bursts on ones in the fastest moves; each attack starts from a still wind-up; impact freezes for three frames; black-and-white impact frames on the biggest hit". Give the camera's height, distance and lens, and say it jolts on impact. Ask for crisp, hard-edged effects, not smoke.
8. **Prefer reference mode for action.** Send the character sheet, an empty location plate and creature sheets as `video.references.image`, and name them in the prompt ("Image 1 is ..."). In tests this staged fights better than a single start frame.
9. **Put a close-up on every character sheet and describe the face in the identity line.** Faces drift first. Words like "sharp, confident, athletic" pushed a female lead toward a masculine jaw; naming the jaw, chin, eyes and lashes fixed it.

## 5. Driving it from an agent
Every command is plain text in and out and works from any shell, so Claude Code, Codex or a script can run the whole loop: write prompts with `shot set`, make frames with `image`, quote, draft with `--yes` after a human approves the spend, then review the strips. The files under `projects/` are JSON and PNG/MP4, so an agent can read the state directly.

## 6. Troubleshooting
| Symptom | Fix |
| --- | --- |
| `model ... not supported when using Codex with a ChatGPT account` | Set `codex_model` in studio.json to a model your plan lists (check `~/.codex/models_cache.json`). |
| `codex-code-mode-host ... not found` / Codex can't reach the image tool | Auto-detection prefers the desktop app's full CLI. If it picked an incomplete copy, set `codex_path` or `ANIME_STUDIO_CODEX` to a codex executable that has `codex-code-mode-host` beside it. |
| `Reading prompt from stdin` | Update anime_studio. Older builds put the prompt right after `-i`, which swallowed it. |
| `OPENAI_API_KEY is set` | Remove it from your environment so images use the ChatGPT plan. |
| `Not authenticated` from Higgsfield | Run `higgsfield auth login`. |
| `No workspace selected` from Higgsfield | Run `higgsfield workspace list`, then `higgsfield workspace set <id>`. |
| `Found only the batch shim` or `did not return JSON` (Windows) | npm's `higgsfield.cmd` cuts arguments at the first newline, so a multi-line prompt would be truncated and later flags dropped. The studio calls the CLI's own `vendor\hf.exe` instead; if it can't find it, set `ANIME_STUDIO_HIGGSFIELD` to that file. |
| `--x is not a parameter of <model>` / `is not one of` | The shot asks for something the model doesn't take. Compare `video.params` with `higgsfield model get <model>`. |
| `job ... ended with status "nsfw"` | The service refused the clip; Higgsfield refunds it. Reword the prompt or change the frames, then draft again. |
| Phone can't open the `serve` link | Same Wi-Fi? Try every address `serve` prints. On Windows, check that Windows Firewall allows the Python running `serve` on your network's profile (Public or Private). Some routers isolate Wi-Fi clients ("AP isolation"). |
| `HTTP 520 ... failed to PUT media bytes` | Higgsfield's upload server hiccuped before any job existed, so nothing was charged. The studio retries twice on its own; if it still fails, run the same command again. |
| A draft stopped while waiting | Run `studio fetch <project> <shot>`; the job keeps rendering on Higgsfield's side. |
| Quote refused | Raise `max_credits_per_job` in studio.json, or shorten the shot or lower its resolution. |
| `studio` not found | Add Python's user Scripts folder to PATH, or use `python -m anime_studio`. |

## 7. File layout
```
<workspace>/
  studio.json
  ledger.csv
  logs/                          Codex event logs, one per image
  projects/<project>/
    project.json                 title, style, rules
    characters/<name>/character.json, sheet_vN.png
    shots/<shot>/shot.json       frames, video settings, takes, status
    shots/<shot>/start_vN.png, end_vN.png
    shots/<shot>/takes/take_NN_480p.mp4, take_NN_480p_strip.jpg, take_NN_1080p.mp4
    cuts/<project>_cut_vN.mp4
```
