# anime_studio

A command-line studio for making short anime with AI tools you already pay for:

- **Images on your ChatGPT plan.** Character sheets and start and end keyframes are made by the [OpenAI Codex](https://developers.openai.com/codex) CLI's built-in image tool. Signed in with ChatGPT, that uses your plan's Codex allowance, not per-image API billing.
- **Video with Kling.** Clips run through the official [Higgsfield CLI](https://higgsfield.ai/cli), which spends your Higgsfield plan credits. Drafts are 480p, and only the keepers get re-rendered at 1080p.
- **Everything stays organised.** Projects, characters, shots, takes and a credit ledger are kept as plain files, so you, Claude Code, Codex or any other agent can drive it.
- **ffmpeg** handles frame strips for review and final assembly.

```
studio new skyfall --style "modern TV anime: clean even lines, crisp cel shading"
studio char skyfall add mira --sheet mira.png --identity "17, short silver hair, green scarf, flight jacket"
studio shot skyfall new s01_jump --characters mira --duration 10
studio shot skyfall set s01_jump frames.start.prompt "Mira crouches at a cliff edge above the clouds..."
studio image skyfall s01_jump start     # Codex makes the keyframe (no credits)
studio image skyfall s01_jump end       # uses the start frame as a reference for continuity
studio shot skyfall set s01_jump video.prompt "She sprints and leaps off the edge, glider wings snapping open..."
studio quote skyfall s01_jump           # price it; nothing is spent
studio draft skyfall s01_jump --yes     # 480p Kling take + frame strip
studio approve skyfall s01_jump 1
studio final skyfall s01_jump 1 --yes   # 1080p re-render of the approved take
studio draft skyfall s02_turn --yes --no-wait   # queue a job and return at once
studio fetch skyfall                    # collect any job whose wait was interrupted
studio cut skyfall                      # join the approved shots into one MP4
studio cut skyfall --latest --twos      # review cut of the newest takes, anime timing
studio budget                           # credits spent per project, current balance
studio serve                            # review page for your phone over Wi-Fi (token-protected, read-only)
```

## Requirements
- Python 3.10+ (standard library only, no pip dependencies)
- ffmpeg on PATH
- For images: Codex (the desktop app or `npm i -g @openai/codex`) signed in with a ChatGPT plan that includes image generation
- For video: Node.js and the Higgsfield CLI (`npm i -g @higgsfield/cli`) with a paid Higgsfield plan

## Install
Windows (PowerShell):
```powershell
git clone https://github.com/Oggou/anime_studio.git
cd anime_studio
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Workspace "$HOME\anime_workspace"
```
macOS / Linux:
```bash
git clone https://github.com/Oggou/anime_studio.git && cd anime_studio
./install.sh --workspace ~/anime_workspace
```
Then sign in once to each service:
```
codex login                 # choose "Sign in with ChatGPT"
higgsfield auth login       # browser sign-in; then: higgsfield workspace list / set <id> if asked
studio doctor               # checks every tool, login and the workspace
```

## Documentation
[docs/GUIDE.md](docs/GUIDE.md) covers the full workflow, every command, how shots are prompted, the cost guards, and troubleshooting.

## Safety rails
- Nothing that costs credits runs without `--yes`, and every video job is quoted first.
- Every parameter and frame is checked against the model's own parameter list before the quote, so a typo can't turn into a wrong paid job.
- Paid jobs are written to the ledger the moment they're accepted. If a wait is interrupted, `studio fetch` collects the clip later; refused jobs are marked and not counted (Higgsfield refunds them).
- `max_credits_per_job` and `max_credits_total` in `studio.json` refuse jobs above your limits.
- Codex images are refused if `OPENAI_API_KEY` is set or Codex isn't signed in with ChatGPT, because either would bill images to the API.
- Approved sheets, frames and takes are never overwritten; new attempts get new version numbers.

## Status
Early (0.1). Codex keyframes and the full Kling draft path (quote, submit, wait, download) are tested against the live services. A read-only review page (`studio serve`) shows everything on your phone. Planned next: approving takes from that page, and Blender grey-box previs for camera, scale and screen direction.

## Disclaimer
Not affiliated with OpenAI, Higgsfield or Kuaishou (Kling). This tool calls their official CLIs with your own accounts. Follow each service's terms. Image allowances and credit prices are set by those services and can change.

## License
MIT. See [LICENSE](LICENSE).
