param(
    [string]$HostAddr = $env:VICTORIA_MOBILE_HOST,
    [int]$Port = 8022,
    [string]$User = $env:VICTORIA_MOBILE_USER,
    [switch]$SkipTests
)

if (-not $HostAddr) { $HostAddr = "127.0.0.1" }
if (-not $User) { $User = "mobile" }

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Target = "$User@$HostAddr"

if (-not $SkipTests) {
    Write-Host "[1/5] Running pytest..." -ForegroundColor Cyan
    Push-Location $RepoRoot
    python -m pytest -q
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) {
        Write-Error "pytest failed (exit $code). Aborting deploy."
        exit $code
    }
} else {
    Write-Host "[1/5] Skipping pytest (-SkipTests)." -ForegroundColor Yellow
}

$TmpArchive = Join-Path $env:TEMP ("victoria-deploy-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".tar.gz")
Write-Host "[2/5] Packing HEAD archive ($TmpArchive)..." -ForegroundColor Cyan
git -C $RepoRoot archive --format=tar.gz -o $TmpArchive HEAD
if ($LASTEXITCODE -ne 0) {
    Write-Error "git archive failed."
    exit 1
}

try {
    Write-Host "[3/5] Uploading archive to $Target..." -ForegroundColor Cyan
    scp -o BatchMode=yes -P $Port $TmpArchive "${Target}:~/victoria-deploy.tar.gz"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "scp upload failed."
        exit 1
    }

    Write-Host "[4/5] Creating rollback snapshot, extracting, normalizing LF, and restarting PersonalOS..." -ForegroundColor Cyan
    $RemoteScript = @'
set -euo pipefail
cd "$HOME/VictorIA"

PREV_ARCHIVE="$HOME/victoria-prev.tar.gz"
rm -f "$PREV_ARCHIVE"
tar --exclude='.venv' --exclude='data' --exclude='.env' --exclude='__pycache__' --exclude='.git' \
  -czf "$PREV_ARCHIVE" -C "$HOME/VictorIA" . || true

_normalizar_y_sincronizar() {
  if [ -f "iniciar.sh" ]; then
    sed -i 's/\r$//' "iniciar.sh"
    chmod +x "iniciar.sh"
  fi
  proot-distro login ubuntu --bind "$HOME/VictorIA:/root/VictorIA" -- bash -c '
    pkill -f "[u]vicorn.*app:app" || true
    pkill -f "[i]niciar.sh" || true
  '
}

_reiniciar_tmux() {
  tmux kill-session -t victoria 2>/dev/null || true
  sleep 2
  tmux new-session -d -s victoria "$HOME/start-victoria.sh"
}

tar -xzf "$HOME/victoria-deploy.tar.gz" -C "$HOME/VictorIA"
rm -f "$HOME/victoria-deploy.tar.gz"

_normalizar_y_sincronizar
_reiniciar_tmux

for i in $(seq 1 15); do
  if curl -fsS http://127.0.0.1:8000/estado >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8000/api/proactivo/alertas >/dev/null 2>&1; then
    echo "PersonalOS :8000 UP (smoke tests OK after ${i}s)"
    rm -f "$PREV_ARCHIVE"
    exit 0
  fi
  sleep 1
done

echo "ERROR: PersonalOS :8000 failed smoke tests within 15s; rolling back..." >&2
if [ -f "$PREV_ARCHIVE" ]; then
  tar -xzf "$PREV_ARCHIVE" -C "$HOME/VictorIA"
  rm -f "$PREV_ARCHIVE"
  _normalizar_y_sincronizar
  _reiniciar_tmux
  echo "Rollback completed to previous snapshot." >&2
fi
exit 1
'@ -replace "`r`n", "`n"

    $RemoteScript | ssh -o BatchMode=yes -p $Port $Target "tr -d '\r' | bash"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Remote deploy failed."
        exit 1
    }

    Write-Host "[5/5] Deploy complete and verified." -ForegroundColor Green
} finally {
    if (Test-Path $TmpArchive) {
        Remove-Item -Force $TmpArchive -ErrorAction SilentlyContinue
    }
}
