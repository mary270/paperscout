# PaperScout on a public link, from this laptop (Windows PowerShell).
#
#   powershell -ExecutionPolicy Bypass -File deploy\public_link.ps1
#
# Runs the app in production mode (DJANGO_DEBUG=false) with waitress on port 7860, then opens
# a Cloudflare quick tunnel to it. cloudflared prints the public address
# (https://....trycloudflare.com). Free, no account and no card; it works while this window
# is open, and the address changes each time. Press Ctrl+C to stop both.
#
# The data lives in backend\.cache\public, started from deploy\seed.json the first time, so
# papers judged through the link stay between runs and never touch db.sqlite3. Delete that
# folder to start again from the seed. The Groq key comes from backend\.env.

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Data = Join-Path $Backend '.cache\public'
$Port = 7860

if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    throw 'cloudflared is not installed. Run: winget install --id Cloudflare.cloudflared'
}

# Production settings for this run only.
$env:DJANGO_DEBUG = 'false'
$env:DJANGO_SECRET_KEY = -join ((1..64) | ForEach-Object { [char](Get-Random -Minimum 97 -Maximum 123) })
$env:DJANGO_ALLOWED_HOSTS = '.trycloudflare.com,localhost,127.0.0.1'
$env:DJANGO_BEHIND_HTTPS_PROXY = 'true'
$env:DJANGO_DB_PATH = Join-Path $Data 'db.sqlite3'
$env:LIBRARY_DIR = Join-Path $Data 'chroma'
$env:DJANGO_STATIC_ROOT = Join-Path $Data 'static'
$env:AGENT_LOG = Join-Path $Data 'agent.jsonl'
$env:LLM_PROVIDERS = 'groq'
$env:PYTHONUTF8 = '1'

Write-Host 'Building the React page...'
Push-Location (Join-Path $Root 'frontend')
try {
    npm run build --silent
    if ($LASTEXITCODE -ne 0) { throw 'npm run build failed.' }
} finally { Pop-Location }

Push-Location $Backend
try {
    New-Item -ItemType Directory -Force $Data | Out-Null
    $firstRun = -not (Test-Path $env:DJANGO_DB_PATH)
    uv run python manage.py migrate --no-input | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'migrate failed.' }
    if ($firstRun) {
        Write-Host 'First run: loading my saved papers from deploy\seed.json...'
        uv run python manage.py loaddata ..\deploy\seed.json
        if ($LASTEXITCODE -ne 0) { throw 'loaddata failed.' }
    }
    uv run python manage.py collectstatic --no-input | Out-Null
    uv run python manage.py library sync
    if ($LASTEXITCODE -ne 0) { throw 'library sync failed.' }

    Write-Host "Starting PaperScout on http://localhost:$Port ..."
    # One process with threads, so only one writer uses SQLite and ChromaDB. Judging can wait
    # minutes for Groq, so connections are kept for up to 5 minutes.
    $server = Start-Process -FilePath 'uv' -NoNewWindow -PassThru -ArgumentList @(
        'run', 'waitress-serve', "--listen=127.0.0.1:$Port", '--threads=4',
        '--channel-timeout=300', 'config.wsgi:application'
    )
    try {
        # cloudflared logs to stderr; Windows PowerShell must not treat that as an error.
        $ErrorActionPreference = 'Continue'
        Write-Host 'Opening the tunnel. The public address is the https://...trycloudflare.com line below.'
        # HTTP/2 over TCP, not QUIC over UDP: on my Wi-Fi QUIC connects and then drops after
        # some minutes, which leaves the address showing Cloudflare's error 1033.
        cloudflared tunnel --no-autoupdate --protocol http2 --url "http://localhost:$Port"
    } finally {
        Write-Host 'Stopping PaperScout...'
        # uv starts waitress as a child process, so stop the whole tree.
        taskkill /PID $server.Id /T /F | Out-Null
    }
} finally { Pop-Location }
