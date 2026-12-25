<#
.SYNOPSIS
  Installs anime_studio on Windows and checks everything it needs.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Yes -Workspace "$HOME\anime_workspace"

.PARAMETER Yes
  Install missing tools (ffmpeg via winget, Higgsfield CLI via npm) without asking.
.PARAMETER Dev
  Editable install (pip install -e) for working on the code.
.PARAMETER Workspace
  Create a workspace folder here and make it the default.
.PARAMETER CodexModel
  Codex model to use for image turns, if your Codex default is refused (e.g. gpt-6-astra).
#>
param(
  [switch]$Yes,
  [switch]$Dev,
  [string]$Workspace = "",
  [string]$CodexModel = ""
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path

function Ask([string]$Question) {
  if ($Yes) { return $true }
  $a = Read-Host "$Question [y/N]"
  return $a -match '^(y|yes)$'
}
function Have([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

Write-Host "== anime_studio installer ==" -ForegroundColor Cyan

# 1. Python 3.10+
$Py = $null
foreach ($c in @("py -3", "python", "python3")) {
  try {
    $v = & ([scriptblock]::Create("$c -c `"import sys; print('%d.%d' % sys.version_info[:2])`"")) 2>$null
    if ($v -and [version]$v -ge [version]"3.10") { $Py = $c; break }
  } catch {}
}
if (-not $Py) { throw "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ and re-run." }
Write-Host "[ok] Python: $Py ($v)"

# 2. The package
$editable = if ($Dev) { "-e " } else { "" }
$pipArgs = "-m pip install --user --no-warn-script-location --disable-pip-version-check $editable`"$Repo`""
$ErrorActionPreference = "Continue"     # pip writes progress to stderr; judge it by its exit code
& ([scriptblock]::Create("$Py $pipArgs")) 2>&1 | Where-Object { $_ -notmatch '^\s*$' } | ForEach-Object { "  $_" }
$pipExit = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($pipExit -ne 0) { throw "pip install failed" }
Write-Host "[ok] anime_studio installed"
if (-not (Have "studio")) {
  $scripts = (& ([scriptblock]::Create("$Py -c `"import sysconfig; print(sysconfig.get_path('scripts', 'nt_user'))`""))).Trim()
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  if (($userPath -split ';') -notcontains $scripts -and (Ask "Add $scripts to your user PATH so 'studio' works in new terminals?")) {
    [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(';') + ";" + $scripts), "User")
    $env:Path += ";$scripts"
    Write-Host "[ok] added to user PATH (open a new terminal to pick it up)"
  } else {
    Write-Host "[warn] 'studio' is not on PATH. Add this folder to PATH, or run 'python -m anime_studio':" -ForegroundColor Yellow
    Write-Host "       $scripts"
  }
}

# 3. ffmpeg
if (Have "ffmpeg") { Write-Host "[ok] ffmpeg" }
elseif ((Have "winget") -and (Ask "ffmpeg is missing. Install it with winget (Gyan.FFmpeg)?")) {
  winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
} else { Write-Host "[warn] ffmpeg missing: needed for frame strips and assembly" -ForegroundColor Yellow }

# 4. Higgsfield CLI (Kling video)
if (Have "higgsfield") { Write-Host "[ok] Higgsfield CLI" }
elseif ((Have "npm") -and (Ask "Higgsfield CLI is missing. Install it with npm (@higgsfield/cli)?")) {
  npm i -g @higgsfield/cli
} else { Write-Host "[warn] Higgsfield CLI missing: needed for video (npm i -g @higgsfield/cli)" -ForegroundColor Yellow }

# 5. Workspace
if ($Workspace) {
  $initArgs = "-m anime_studio init `"$Workspace`""
  if ($CodexModel) { $initArgs += " --codex-model $CodexModel" }
  & ([scriptblock]::Create("$Py $initArgs"))
}

# 6. Health check
Write-Host ""
& ([scriptblock]::Create("$Py -m anime_studio doctor"))
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "  1. Codex (images): install the Codex app or 'npm i -g @openai/codex', then 'codex login' and pick ChatGPT."
Write-Host "  2. Higgsfield (video): 'higgsfield auth login', then 'higgsfield workspace list' and 'higgsfield workspace set <id>' if asked."
Write-Host "  3. 'studio init <folder>' if you did not pass -Workspace, then 'studio doctor'."
Write-Host "  4. Read docs/GUIDE.md for the full workflow."
