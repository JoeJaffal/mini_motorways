# Laptop night queue (Plan 2 Task 1 interfaces, Task 9 Step 2, Task 10 Step 5, R48/R62; Windows PowerShell 5.1).
# Each night only the jobs file is written; the code is never edited. Dry run first, then launch it detached from the pinned
# checkout:
#   strokeq\night-queue.ps1 -Night N19 -Jobs output\strokeq\logs\N19.jobs.json -DryRun
#   Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',
#       'strokeq\night-queue.ps1','-Night','N19','-Jobs','output\strokeq\logs\N19.jobs.json'
#
# Jobs file: a JSON list, run in order, of
#   {"name": "p2-c1",                       model folder output\strokeq\models\<name> and S:\models\<name>
#    "checkout_sha7": "abc1234",            the run checkout <Base>\mm-run-<sha7> that started (or starts) the run
#    "train_args": "--games ... --steps ...",  train.ps1 -TrainArgs, literal
#    "module": "strokeq.train_q",           optional: passed as train.ps1 -Module (refused if that checkout's
#                                           train.ps1 has no -Module parameter)
#    "poll_manifest": "dagger-r1.sha256-manifest",  optional (round job): wait for this manifest on the share
#    "poll_until": "04:00",                 optional, default 04:00: the first such clock time after the queue starts
#    "no_round_marker": "dagger-r1.no-round",       optional: this file on the share ends the poll at once
#    "closure_expect": "output\\strokeq\\logs\\R45a-closure.txt"}  optional, required with poll_manifest: the R45a
#                                           closure lines ("<sha256>  strokeq/<name>.py", as printed by
#                                           python -m strokeq.closure); relative paths are taken from the checkout
# Share paths (poll_manifest, no_round_marker) that are not absolute are taken from -Share (default S:\).
#
# Per job:
#  1. Round poll (only with poll_manifest): every -PollS s (default 300) until the manifest exists, the marker exists
#     or poll_until passes. Marker or no manifest in time: the job is skipped (noted) and the queue goes on. When the
#     manifest is there: Set-Location to the job's checkout; pull the set <Share>\<set> (the manifest is
#     <Share>\<set>.sha256-manifest; the set mirrors output\strokeq: games\<wave>\<file>, maskcache\<wave>\<file>;
#     a manifest with any other path or with no games wave is refused before anything is pulled) with
#     robocopy /E into <checkout>\output\strokeq; check every manifest line ("<sha256>  ./<path>", LF) with
#     Get-FileHash, case-insensitively; run "python -m strokeq.maskcache verify --games <each games\<wave> of the
#     manifest> --cache output\strokeq\maskcache --sample 200"; compare "python -m strokeq.closure <module>" with
#     closure_expect. Any failure skips the job (noted); the queue goes on.
#  2. Any job with closure_expect (round or not) is closure-checked before it starts; a mismatch skips it.
#  3. Writes <Logs>\current-job.txt (out=<absolute run folder>, name=, night=, checkout=, queue_pid=, started=), runs
#       & "<Base>\mm-run-<sha7>\strokeq\train.ps1" -Python "<Python>" -Out output\strokeq\models\<name>
#         -TrainArgs "<train_args>" [-Module <module>]
#     in this powershell (absolute script path of the job's own checkout and the absolute interpreter: train.ps1
#     changes the location to its checkout), then empties current-job.txt. A non-zero exit stops the queue (noted;
#     the queue exits with that code). A train.ps1 that is missing or cannot start also stops the queue.
#  4. After an exit 0: robocopy of model.pt, config.json, g0.json, metrics.jsonl and q_extra.pt (those present) to
#     <Share>\models\<name>\ (log <Logs>\copy-models-<name>.log), then the sha256 file <name>.sha256 written last
#     (via <name>.sha256.tmp and a rename): one line "<lowercase sha256>  <file>" per copied file, hashes of the
#     local files, LF, no BOM. robocopy exit >= 8 is a copy failure: noted, no sha256 file, never gating (the morning
#     step repairs it).
# Mac staging (Task 10 Step 4) must write the manifest as <set>.sha256-manifest.tmp on the share and then mv it to
# <set>.sha256-manifest, so the poll never sees a half-written manifest (the 30 s size check below is only a backstop).
# Morning stop marker: before each job starts (and before a round poll) the queue looks for <Logs>\stopped-<yyyy-MM-dd>
# (today's date at that moment), which every stop-night.ps1 -Auto run writes. If it exists and was written after this
# queue started, the job is not started and the queue ends (noted). An older marker (this morning's stop, seen by
# tonight's queue) is ignored.
# Pid record for stop-night.ps1: at its start the queue writes <Logs>\night-queue.pid (pid=, night=, jobs=,
# started=) and notes its pid in nights.md; it empties the pid file and current-job.txt when it ends (files are
# emptied, never deleted). train.ps1 runs inside this powershell, so launcher.log's "pid N start" is this pid too.
# -NoStopDate yyyy-MM-dd (a chained night, R62) writes the marker <Logs>\no-stop-<date> at the start, so the
# scheduled stop-night.ps1 -Auto of that morning does not stop the run.
# Every start, end, skip, failure and copy is appended to <Logs>\nights.md ("- <time> <Night>: ...", UTF-8, LF).
# -DryRun validates the jobs file and prints every command it would run (no file is written, nothing runs; the poll
# is shown as satisfied). Exit codes: 0 all jobs done or skipped, 2 bad arguments or jobs file, 3 a job's checkout
# or train.ps1 is missing or cannot start, otherwise the failed job's exit code.
param(
    [Parameter(Mandatory = $true)][string]$Night,
    [Parameter(Mandatory = $true)][string]$Jobs,
    [switch]$DryRun,
    [string]$Base = 'C:\Projects\490 - Project',
    [string]$Python = 'C:\Projects\490 - Project\mm-strokeq\.venv\Scripts\python.exe',
    [string]$Share = 'S:\',
    [string]$Logs = '',
    [int]$PollS = 300,
    [string]$NoStopDate = ''
)
$ErrorActionPreference = 'Continue'
$QueueStart = Get-Date
$Utf8 = New-Object System.Text.UTF8Encoding $false
$CopyFiles = @('model.pt', 'config.json', 'g0.json', 'metrics.jsonl', 'q_extra.pt')

if (-not (Test-Path -LiteralPath $Jobs)) { Write-Host "night-queue: no jobs file $Jobs"; exit 2 }
$JobsAbs = (Resolve-Path -LiteralPath $Jobs).Path  # before any Set-Location
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
# Paths are joined with .NET, not Join-Path: Join-Path fails in PowerShell 5.1 when the drive (S:) is not mapped,
# which would break -DryRun on a machine without the share.
function PJ([string]$a, [string]$b) { return [System.IO.Path]::Combine($a, $b) }
function Abs([string]$p, [string]$from) {
    if ([System.IO.Path]::IsPathRooted($p)) { return [System.IO.Path]::GetFullPath($p) }
    return [System.IO.Path]::GetFullPath((PJ $from $p))
}
if (-not $Logs) { $Logs = 'output\strokeq\logs' }
$Logs = Abs $Logs $Root
$NightsMd = PJ $Logs 'nights.md'
$CurrentJob = PJ $Logs 'current-job.txt'
$QueuePidFile = PJ $Logs 'night-queue.pid'

function Note([string]$m) {
    $line = "- $(Get-Date -Format 's') ${Night}: $m"
    if ($DryRun) { Write-Host "[dry-run] would append to ${NightsMd}: $line"; return }
    Write-Host $line
    [System.IO.File]::AppendAllText($NightsMd, $line + "`n", $Utf8)
}
function Show-Command([string]$c) { Write-Host "DRYRUN> $c" }
function Write-Lf([string]$path, [string[]]$lines) {
    $text = ''
    foreach ($l in $lines) { $text += $l + "`n" }
    [System.IO.File]::WriteAllText($path, $text, $Utf8)
}
function Clock-Deadline([string]$hhmm) {
    # the first time hhmm after the queue started
    $t = [DateTime]::ParseExact($hhmm, 'HH:mm', [System.Globalization.CultureInfo]::InvariantCulture)
    $d = $QueueStart.Date.Add($t.TimeOfDay)
    if ($d -le $QueueStart) { $d = $d.AddDays(1) }
    return $d
}
function Closure-Lines([string]$checkout, [string]$module) {
    Push-Location $checkout
    $out = & $Python -m strokeq.closure $module 2>$null
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { return $null }
    return @($out | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
}
function Check-Closure($job) {
    # $true when the checkout's closure equals closure_expect line for line
    $want = @(Get-Content -LiteralPath $job.ClosureExpect -ErrorAction SilentlyContinue | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $got = Closure-Lines $job.Checkout $job.Module0
    if ($null -eq $got -or $got.Count -eq 0) { Note "$($job.Name): closure check could not run"; return $false }
    if ($want.Count -eq 0) { Note "$($job.Name): $($job.ClosureExpect) is missing or empty"; return $false }
    $diff = @(Compare-Object -ReferenceObject $want -DifferenceObject $got -CaseSensitive)
    if ($diff.Count -gt 0) {
        Note "$($job.Name): closure differs from $($job.ClosureExpect) ($($diff.Count) differing lines)"
        return $false
    }
    Note "$($job.Name): closure equals $($job.ClosureExpect) ($($want.Count) files)"
    return $true
}

# ---- jobs file ----
$parsed = $null
try { $parsed = (Get-Content -Raw -LiteralPath $JobsAbs) | ConvertFrom-Json } catch { Write-Host "night-queue: bad JSON in ${JobsAbs}: $_"; exit 2 }
$jobList = @()
$bad = @()
foreach ($j in $parsed) {
    $name = [string]$j.name
    $sha = [string]$j.checkout_sha7
    if ($name -notmatch '^[A-Za-z0-9._-]+$') { $bad += "bad name '$name'"; continue }
    if ($sha -notmatch '^[0-9a-f]{7}$') { $bad += "${name}: bad checkout_sha7 '$sha'"; continue }
    if (-not $j.train_args) { $bad += "${name}: no train_args"; continue }
    $module = [string]$j.module
    if ($module -and $module -notmatch '^strokeq\.[A-Za-z0-9_]+$') { $bad += "${name}: bad module '$module'"; continue }
    $checkout = PJ $Base "mm-run-$sha"
    $job = [pscustomobject]@{
        Name = $name; Sha = $sha; Checkout = $checkout; TrainArgs = [string]$j.train_args; Module = $module
        Module0 = $(if ($module) { $module } else { 'strokeq.train_bc' })
        TrainPs1 = PJ $checkout 'strokeq\train.ps1'
        Out = "output\strokeq\models\$name"
        OutAbs = PJ $checkout "output\strokeq\models\$name"
        Manifest = ''; Marker = ''; Until = $null; ClosureExpect = ''
    }
    if ($j.closure_expect) { $job.ClosureExpect = Abs ([string]$j.closure_expect) $checkout }
    if ($j.poll_manifest) {
        if ([string]$j.poll_manifest -notmatch '\.sha256-manifest$') { $bad += "${name}: poll_manifest must end in .sha256-manifest"; continue }
        $job.Manifest = Abs ([string]$j.poll_manifest) $Share
        if ($j.no_round_marker) { $job.Marker = Abs ([string]$j.no_round_marker) $Share }
        $until = '04:00'
        if ($j.poll_until) { $until = [string]$j.poll_until }
        try { $job.Until = Clock-Deadline $until } catch { $bad += "${name}: bad poll_until '$until' (HH:mm)"; continue }
        if (-not $job.ClosureExpect) { $bad += "${name}: a round job (poll_manifest) needs closure_expect"; continue }
    }
    $jobList += $job
}
if ($NoStopDate -and $NoStopDate -notmatch '^\d{4}-\d{2}-\d{2}$') { $bad += "bad -NoStopDate '$NoStopDate' (yyyy-MM-dd)" }
if ($jobList.Count -eq 0 -and $bad.Count -eq 0) { $bad += 'no jobs' }
$names = @($jobList | ForEach-Object { $_.Name })
if (@($names | Select-Object -Unique).Count -ne $names.Count) { $bad += 'duplicate job names' }
if ($bad.Count -gt 0) {
    foreach ($b in $bad) { Write-Host "night-queue: $b" }
    exit 2
}

# ---- start ----
if (-not $DryRun) {
    New-Item -ItemType Directory -Force $Logs | Out-Null
    Write-Lf $QueuePidFile @("pid=$PID", "night=$Night", "jobs=$JobsAbs", "started=$(Get-Date -Format s)")
}
Note "queue pid $PID start: $($jobList.Count) jobs ($($names -join ', ')) from $JobsAbs; python $Python"
if ($NoStopDate) {
    $marker = PJ $Logs "no-stop-$NoStopDate"
    if ($DryRun) { Show-Command "write empty marker $marker" } else { Write-Lf $marker @() }
    Note "no-stop marker $marker written"
}

function End-Queue([int]$code, [string]$why) {
    Note $why
    if (-not $DryRun) {
        Write-Lf $CurrentJob @()
        Write-Lf $QueuePidFile @()
    }
    exit $code
}

function Check-Stopped([string]$what) {
    # end the queue when today's stopped marker was written after the queue started (stop-night.ps1 -Auto)
    $m = PJ $Logs ('stopped-' + (Get-Date -Format 'yyyy-MM-dd'))
    if ($DryRun) { Show-Command "if $m exists and is newer than the queue start: do not start $what, end the queue"; return }
    if ((Test-Path -LiteralPath $m) -and (Get-Item -LiteralPath $m).LastWriteTime -ge $QueueStart) {
        End-Queue 0 "stopped marker $([System.IO.Path]::GetFileName($m)) present: $what not started; queue ended"
    }
}

foreach ($job in $jobList) {
    # ---- 1. round poll, pull and checks ----
    if ($job.Manifest) {
        Check-Stopped "$($job.Name) (round poll)"
        $set = [System.IO.Path]::GetFileName($job.Manifest) -replace '\.sha256-manifest$', ''
        $setDir = PJ ([System.IO.Path]::GetDirectoryName($job.Manifest)) $set
        $dest = PJ $job.Checkout 'output\strokeq'
        if ($DryRun) {
            Show-Command "poll every $PollS s for $($job.Manifest) until $($job.Until.ToString('s'))$(if ($job.Marker) { " or $($job.Marker)" })"
            Show-Command "Set-Location `"$($job.Checkout)`""
            Show-Command "robocopy `"$setDir`" `"$dest`" /E /R:2 /W:5 /NP /LOG:`"$Logs\copy-$set.log`""
            Show-Command "check every line of $($job.Manifest) against $dest with Get-FileHash -Algorithm SHA256"
            Show-Command "& `"$Python`" -m strokeq.maskcache verify --games <output\strokeq\games\<wave> of the manifest> --cache output\strokeq\maskcache --sample 200"
        }
        else {
            Note "$($job.Name): polling for $($job.Manifest) until $($job.Until.ToString('s'))"
            $state = ''
            while (-not $state) {
                if ($job.Marker -and (Test-Path -LiteralPath $job.Marker)) { $state = 'marker' }
                elseif (Test-Path -LiteralPath $job.Manifest) { $state = 'ready' }
                elseif ((Get-Date) -ge $job.Until) { $state = 'timeout' }
                else { Start-Sleep -Seconds $PollS }
            }
            if ($state -eq 'marker') { Note "$($job.Name): skipped, marker $($job.Marker) present"; continue }
            if ($state -eq 'timeout') { Note "$($job.Name): skipped, no manifest by $($job.Until.ToString('s'))"; continue }
            if (-not (Test-Path -LiteralPath $job.TrainPs1)) { End-Queue 3 "$($job.Name): missing $($job.TrainPs1); queue stopped" }
            # the manifest is written onto the share in place: read it only once its size has been stable for 30 s
            $size = -1
            while ($size -ne (Get-Item -LiteralPath $job.Manifest).Length) {
                $size = (Get-Item -LiteralPath $job.Manifest).Length
                Start-Sleep -Seconds 30
            }
            # parse and check the layout before anything is pulled: every path under games\<wave>\ or
            # maskcache\<wave>\, at least one games wave (so maskcache verify always runs)
            $lines = @(Get-Content -LiteralPath $job.Manifest | Where-Object { $_.Trim() })
            $entries = @()
            $badFiles = @()
            $waves = @()
            foreach ($line in $lines) {
                if ($line -notmatch '^([0-9a-fA-F]{64})  (.+)$') { $badFiles += "malformed: $line"; continue }
                $hash = $Matches[1]
                $rel = $Matches[2] -replace '^\./', ''
                if ($rel -notmatch '^(games|maskcache)/([A-Za-z0-9._-]+)/[^/]+$' -or $rel -match '\.\.') { $badFiles += "outside games/<wave>/ or maskcache/<wave>/: $rel"; continue }
                if ($Matches[1] -eq 'games' -and $waves -notcontains $Matches[2]) { $waves += $Matches[2] }
                $entries += [pscustomobject]@{ Hash = $hash; Rel = $rel }
            }
            if ($lines.Count -eq 0 -or $badFiles.Count -gt 0 -or $waves.Count -eq 0) {
                Note "$($job.Name): skipped, manifest layout refused ($($badFiles.Count) bad of $($lines.Count) lines, $($waves.Count) games waves: $(($badFiles | Select-Object -First 3) -join '; ')); nothing pulled"
                continue
            }
            Note "$($job.Name): manifest present ($($lines.Count) files); pulling $setDir"
            Set-Location $job.Checkout
            & robocopy $setDir $dest /E /R:2 /W:5 /NP "/LOG:$Logs\copy-$set.log" | Out-Null
            $rc = $LASTEXITCODE
            if ($rc -ge 8) { Note "$($job.Name): skipped, pull of $set failed (robocopy exit $rc)"; continue }
            foreach ($e in $entries) {
                $path = PJ $dest ($e.Rel -replace '/', '\')
                if (-not (Test-Path -LiteralPath $path)) { $badFiles += "missing: $($e.Rel)"; continue }
                $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash
                if ($h -ine $e.Hash) { $badFiles += "hash: $($e.Rel)" }
            }
            if ($badFiles.Count -gt 0) {
                Note "$($job.Name): skipped, manifest check failed ($($badFiles.Count) of $($lines.Count) files: $(($badFiles | Select-Object -First 3) -join '; '))"
                continue
            }
            Note "$($job.Name): manifest ok ($($lines.Count) files; waves $($waves -join ', '))"
            $gamesArgs = @($waves | ForEach-Object { "output\strokeq\games\$_" })
            & $Python -m strokeq.maskcache verify --games @gamesArgs --cache output\strokeq\maskcache --sample 200
            $rc = $LASTEXITCODE
            if ($rc -ne 0) { Note "$($job.Name): skipped, maskcache verify failed (exit $rc)"; continue }
            Note "$($job.Name): maskcache verify ok"
        }
    }

    # ---- 2. closure check ----
    if (-not $DryRun -and -not (Test-Path -LiteralPath $job.TrainPs1)) { End-Queue 3 "$($job.Name): missing $($job.TrainPs1); queue stopped" }
    if ($job.ClosureExpect) {
        if ($DryRun) {
            Show-Command "& `"$Python`" -m strokeq.closure $($job.Module0)   (in $($job.Checkout); must equal $($job.ClosureExpect))"
        }
        elseif (-not (Check-Closure $job)) { Note "$($job.Name): skipped (closure check)"; continue }
    }

    # ---- 3. the job ----
    $line = "& `"$($job.TrainPs1)`" -Python `"$Python`" -Out $($job.Out) -TrainArgs `"$($job.TrainArgs)`""
    if ($job.Module) { $line += " -Module $($job.Module)" }
    Check-Stopped $job.Name
    if ($DryRun) {
        Show-Command "write $CurrentJob (out=$($job.OutAbs))"
        Show-Command $line
        Show-Command "empty $CurrentJob; stop the queue if the exit code is not 0"
    }
    else {
        if (-not (Test-Path -LiteralPath $job.TrainPs1)) { End-Queue 3 "$($job.Name): missing $($job.TrainPs1); queue stopped" }
        if ($job.Module -and -not (Select-String -LiteralPath $job.TrainPs1 -Pattern '\$Module' -Quiet)) {
            End-Queue 3 "$($job.Name): $($job.TrainPs1) has no -Module parameter; queue stopped"
        }
        Write-Lf $CurrentJob @("out=$($job.OutAbs)", "name=$($job.Name)", "night=$Night", "checkout=$($job.Checkout)",
            "queue_pid=$PID", "started=$(Get-Date -Format s)")
        Note "$($job.Name) start (checkout mm-run-$($job.Sha)): $line"
        $params = @{ Python = $Python; Out = $job.Out; TrainArgs = $job.TrainArgs }
        if ($job.Module) { $params.Module = $job.Module }
        $global:LASTEXITCODE = 0
        $code = 0
        try {
            & $job.TrainPs1 @params
            $code = $LASTEXITCODE
        }
        catch {
            $code = 3
            Note "$($job.Name): train.ps1 could not start: $_"
        }
        Write-Lf $CurrentJob @()
        Note "$($job.Name) exit $code"
        if ($code -ne 0) { End-Queue $code "queue stopped after $($job.Name) (exit $code)" }
    }

    # ---- 4. model copy to the share ----
    $dst = PJ $Share "models\$($job.Name)"
    $sumName = "$($job.Name).sha256"
    if ($DryRun) {
        Show-Command "robocopy `"$($job.OutAbs)`" `"$dst`" $($CopyFiles -join ' ') /R:2 /W:5 /NP /LOG+:`"$Logs\copy-models-$($job.Name).log`"   (the files present)"
        Show-Command "write LF sha256 file $dst\$sumName last; robocopy exit >= 8 = copy failure, logged, not gating"
        continue
    }
    $present = @($CopyFiles | Where-Object { Test-Path -LiteralPath (PJ $job.OutAbs $_) })
    $missing = @($CopyFiles | Where-Object { $_ -ne 'q_extra.pt' -and $present -notcontains $_ })
    if ($missing.Count -gt 0) { Note "$($job.Name): copy: missing in $($job.OutAbs): $($missing -join ', ')" }
    if ($present -notcontains 'model.pt') { Note "$($job.Name): copy FAILED: no model.pt"; continue }
    $robo = @($job.OutAbs, $dst) + $present + @('/R:2', '/W:5', '/NP', "/LOG+:$Logs\copy-models-$($job.Name).log")
    & robocopy @robo | Out-Null
    $rc = $LASTEXITCODE
    if ($rc -ge 8) { Note "$($job.Name): copy FAILED (robocopy exit $rc); the morning step repairs it"; continue }
    try {
        $sums = @($present | ForEach-Object {
            "$((Get-FileHash -Algorithm SHA256 -LiteralPath (PJ $job.OutAbs $_)).Hash.ToLowerInvariant())  $_" })
        $tmp = PJ $dst "$sumName.tmp"
        Write-Lf $tmp $sums
        Move-Item -LiteralPath $tmp -Destination (PJ $dst $sumName) -Force -ErrorAction Stop
        Note "$($job.Name): copied to $dst ($($present -join ', '); robocopy exit $rc; $sumName written)"
    }
    catch { Note "$($job.Name): copy FAILED writing ${sumName}: $_; the morning step repairs it" }
}

if ($DryRun) { Write-Host "[dry-run] $($jobList.Count) jobs checked; nothing was run" ; exit 0 }
End-Queue 0 'queue end'
