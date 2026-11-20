# Launcher for long strokeq.train_bc runs (Windows PowerShell 5.1 or later; -Module strokeq.train_q runs the pilot's
# trainer the same way, default strokeq.train_bc). Run it detached, e.g.
#   Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','strokeq\train.ps1',
#       '-Out','output\strokeq\models\<name>','-TrainArgs','"--games output\strokeq\games\w1-clean --steps 100000"'
#       -WindowStyle Hidden
# It runs from the repo root with OPENBLAS_NUM_THREADS=1, MKL_NUM_THREADS=8 and PYTHONUNBUFFERED=1, holds
# evolved_rules.power.keep_awake in a helper process for the whole run, adds --resume only when <Out>\config.json
# exists, and retries a crashed run up to -Tries times, sleeping -BackoffS * try seconds between tries. Exit codes
# that a retry cannot fix end it at once: 0 done, 2 refused (bad arguments, seed guard, resume across a code change),
# 5 aborted on non-finite losses (EXIT_NONFINITE of train_bc and train_q). Each try's exit code goes to <Out>\launcher.log; the
# trainer's output is appended to <Out>\train.log. The script exits with the last try's code.
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [Parameter(Mandatory = $true)][string]$TrainArgs,
    [int]$Tries = 5,
    [int]$BackoffS = 120,
    [string]$Python = '.venv\Scripts\python.exe',
    [switch]$NoKeepAwake,
    [string]$Module = 'strokeq.train_bc'
)
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '8'
$env:PYTHONUNBUFFERED = '1'
New-Item -ItemType Directory -Force $Out | Out-Null
$launcherLog = Join-Path $Out 'launcher.log'
$runLog = Join-Path $Out 'train.log'
function Log($m) { "$(Get-Date -Format o) $m" | Out-File -Append -Encoding ascii $launcherLog }

$head = git rev-parse HEAD
$dirty = git status --porcelain strokeq
Log "pid $PID start: head $head dirty=[$dirty] module=$Module out=$Out args=$TrainArgs tries=$Tries backoff=${BackoffS}s"

$awake = $null
if (-not $NoKeepAwake) {
    $awake = Start-Process $Python -ArgumentList '-c', '"import time; from evolved_rules.power import keep_awake; cm = keep_awake(); print(cm.__enter__(), flush=True); time.sleep(10**7)"' -WindowStyle Hidden -PassThru
    Log "keep-awake helper pid $($awake.Id)"
}

$code = -1
try {
    for ($try = 1; $try -le $Tries; $try++) {
        $resume = ''
        if (Test-Path (Join-Path $Out 'config.json')) { $resume = '--resume' }
        Log "try $try of $Tries $resume"
        $line = "`"$Python`" -m $Module $TrainArgs --out `"$Out`" $resume >> `"$runLog`" 2>&1"
        # Start-Process passes the argument string to cmd verbatim (PowerShell 5.1 would re-quote a native call's
        # arguments); cmd /c then strips the outer pair of quotes.
        $proc = Start-Process cmd -ArgumentList "/c `"$line`"" -NoNewWindow -Wait -PassThru
        $code = $proc.ExitCode
        Log "try $try exit $code"
        if ($code -eq 0 -or $code -eq 2 -or $code -eq 5) { break }
        if ($try -lt $Tries) {
            $wait = $BackoffS * $try
            Log "crashed; retrying in $wait s"
            Start-Sleep -Seconds $wait
        }
    }
}
finally {
    if ($awake) { Stop-Process -Id $awake.Id -ErrorAction SilentlyContinue }
}
if ($code -eq 0) { Log 'done' } elseif ($code -eq 2) { Log 'refused (exit 2): not retried' } elseif ($code -eq 5) { Log 'aborted on non-finite losses (exit 5): not retried' } else { Log "gave up after $Tries tries (last exit $code)" }
exit $code
