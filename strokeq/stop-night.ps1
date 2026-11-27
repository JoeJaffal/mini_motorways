# Morning stop of a laptop training night (Plan 2 Task 1 and the Schedule, R48/R62; Windows PowerShell 5.1). The
# only allowed way to stop a night's run: killing python alone makes train.ps1 retry about 2 minutes later, and
# killing train.ps1 alone leaves its keep-awake helper running.
#
#   strokeq\stop-night.ps1 -Out output\strokeq\models\<NAME> [-DryRun]
#   strokeq\stop-night.ps1 -Auto [-DryRun]          (the scheduled task StrokeQ-stop-night, Mon-Fri 07:15)
#
# What it does:
#  1. -Auto: if <Logs>\no-stop-<yyyy-MM-dd> (today) exists (a chained night, written by that night's queue) it notes
#     that in nights.md and exits 0 without stopping anything. Otherwise -Out is the out= line of
#     <Logs>\current-job.txt (written by night-queue.ps1 when a job starts, emptied when it exits). Every -Auto run
#     past the no-stop check first writes <Logs>\stopped-<yyyy-MM-dd> (today), even with nothing running:
#     night-queue.ps1 starts no job while a stopped marker of today newer than its own start exists. With no current
#     job it stops a live night-queue powershell (pid= of night-queue.pid, or any powershell whose command line names
#     night-queue.ps1), checks it is gone, appends "stopped queue between jobs" and empties night-queue.pid; with no
#     queue alive either it appends "nothing running". Then it exits 0 (1 if the queue is still running).
#  2. Pids, all read before anything is stopped:
#     - night-queue powershell: pid= in <Logs>\night-queue.pid (written by night-queue.ps1 at its start, emptied at
#       its end), plus any powershell whose command line names night-queue.ps1; kept only if it is a running
#       powershell whose command line names night-queue.ps1;
#     - train.ps1 powershell: the last "pid N start" line of <Out>\launcher.log; kept only if it is a running
#       powershell created no later than that line (so a reused pid is never stopped). When the queue runs the job,
#       train.ps1 runs inside the queue's own powershell, so this is often the same pid as the queue's;
#     - keep-awake helper: the "keep-awake helper pid N" line after that start line; kept only if its command line
#       names keep_awake;
#     - trainer: every process below the train.ps1 powershell (cmd /c, python -m strokeq.<module>, its loader
#       workers), plus any python whose command line holds "-m strokeq." and "--out ...models\<NAME>", with all of their
#       descendants (the keep-awake helper excluded).
#  3. If launcher.log shows the run active (no final done/refused/aborted/gave-up line) and a trainer python is
#     running, it waits until ckpt.pt's modification time changes (train_bc replaces ckpt.pt atomically, so a new
#     mtime is a complete checkpoint), polling every -PollS s, for at most -WaitS s (default 600; one checkpoint is
#     about 3 min at 11 steps/s). On timeout (a run in final evaluation or a long checkpoint interval) it notes the
#     timeout and stops anyway: the run resumes from the last checkpoint. -DryRun always shows the wait, so it can be
#     tested without a live run.
#  4. Stops, in this order: the night-queue powershell, the train.ps1 powershell, the keep-awake helper, the trainer
#     python(s), then their remaining children (Stop-Process -Force; a pid already gone is skipped).
#  5. Checks for up to 30 s that none of those pids and no python of the run is left; if any is, it notes
#     "stop FAILED" and exits 1.
#  6. Appends "<NAME> stopped at step N" to <Logs>\nights.md: N is ckpt.pt's step read with -Python (torch), or, if
#     that fails, "?" with the last step logged in metrics.jsonl. Empties current-job.txt when it names this run and
#     night-queue.pid when the queue was stopped (files are emptied, never deleted).
# -DryRun prints every pid it would stop (with its state) and what it would append, waits as in 3, and changes
# nothing. Exit codes: 0 stopped or nothing to stop, 1 a process was left, 2 bad arguments.
# -Logs defaults to output\strokeq\logs under this checkout (a junction to the main worktree's output). Lines in
# nights.md are UTF-8 without BOM, LF. Not part of the trainer closure.
param(
    [string]$Out = '',
    [switch]$DryRun,
    [switch]$Auto,
    [string]$Logs = '',
    [int]$WaitS = 600,
    [int]$PollS = 2,
    [string]$Python = 'C:\Projects\490 - Project\mm-strokeq\.venv\Scripts\python.exe'
)
$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Utf8 = New-Object System.Text.UTF8Encoding $false

function Abs([string]$p) {
    if ([System.IO.Path]::IsPathRooted($p)) { return [System.IO.Path]::GetFullPath($p) }
    return [System.IO.Path]::GetFullPath((Join-Path $Root $p))
}
if (-not $Logs) { $Logs = 'output\strokeq\logs' }
$Logs = Abs $Logs
$NightsMd = Join-Path $Logs 'nights.md'
$CurrentJob = Join-Path $Logs 'current-job.txt'
$QueuePidFile = Join-Path $Logs 'night-queue.pid'

function Say([string]$m) {
    if ($DryRun) { Write-Host "[dry-run] $m" } else { Write-Host $m }
}
function Note([string]$m) {
    $line = "- $(Get-Date -Format 's') stop-night: $m"
    if ($DryRun) { Write-Host "[dry-run] would append to ${NightsMd}: $line"; return }
    Write-Host $line
    New-Item -ItemType Directory -Force $Logs | Out-Null
    [System.IO.File]::AppendAllText($NightsMd, $line + "`n", $Utf8)
}
function Empty-File([string]$path) {
    if ($DryRun) { Say "would empty $path"; return }
    if (Test-Path -LiteralPath $path) { [System.IO.File]::WriteAllText($path, '', $Utf8) }
}
function Read-Key([string]$path, [string]$key) {
    # value of the first "key=value" line of a small text file, or '' when absent
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    foreach ($line in @(Get-Content -LiteralPath $path)) {
        if ($line -match "^\s*$key=(.*)$") { return $Matches[1].Trim() }
    }
    return ''
}

# ---- 1. -Auto: the marker and the current job ----
if ($Auto) {
    $marker = Join-Path $Logs ('no-stop-' + (Get-Date -Format 'yyyy-MM-dd'))
    if (Test-Path -LiteralPath $marker) {
        Note "no-stop marker $(Split-Path -Leaf $marker) present: not stopped"
        exit 0
    }
    # Today's stopped marker, written first: a queue between jobs (or one that outlives this stop) refuses to start
    # another job once it sees a marker newer than its own start.
    $stoppedMarker = Join-Path $Logs ('stopped-' + (Get-Date -Format 'yyyy-MM-dd'))
    if ($DryRun) { Say "would write marker $stoppedMarker" }
    else {
        New-Item -ItemType Directory -Force $Logs | Out-Null
        [System.IO.File]::WriteAllText($stoppedMarker, "$(Get-Date -Format o)`n", $Utf8)
    }
    $Out = Read-Key $CurrentJob 'out'
    if (-not $Out) {
        # No current job: a night-queue powershell may still be alive between jobs (polling, copying, or about to
        # start the next job). Stop it; nothing else of a run is alive without a current job.
        $live = @()
        $qp = Read-Key $QueuePidFile 'pid'
        foreach ($p in @(Get-CimInstance Win32_Process)) {
            # the pid file's pid counts only when it is such a process (a reused pid is never stopped)
            if ($p.Name -match '^(powershell|pwsh)\.exe$' -and $p.CommandLine -match 'night-queue\.ps1') {
                if ($live -notcontains [int]$p.ProcessId) { $live += [int]$p.ProcessId }
            }
        }
        if ($qp -match '^\d+$' -and $live -notcontains [int]$qp) { Say "night-queue pid $qp from ${QueuePidFile}: not running" }
        if ($live.Count -eq 0) {
            Note 'nothing running'
            Empty-File $QueuePidFile
            exit 0
        }
        foreach ($id in $live) {
            if ($DryRun) { Say "would stop night-queue powershell pid $id" }
            else {
                Write-Host "stopping night-queue powershell pid $id"
                Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
            }
        }
        if (-not $DryRun) {
            $left = @()
            for ($i = 0; $i -lt 15; $i++) {
                $left = @($live | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
                if ($left.Count -eq 0) { break }
                Start-Sleep -Seconds 2
            }
            if ($left.Count -gt 0) {
                Note "stop FAILED: night-queue pids still running: $($left -join ', ')"
                exit 1
            }
        }
        Note "stopped queue between jobs (pid $($live -join ', '))"
        Empty-File $QueuePidFile
        exit 0
    }
    Say "current job from ${CurrentJob}: $Out"
}
if (-not $Out) {
    Write-Host 'stop-night: give -Out <run folder> or -Auto'
    exit 2
}
$OutAbs = Abs $Out
$Name = Split-Path -Leaf $OutAbs
$Launcher = Join-Path $OutAbs 'launcher.log'
$Ckpt = Join-Path $OutAbs 'ckpt.pt'

# ---- 2. pids ----
$procs = @(Get-CimInstance Win32_Process)
function Proc-Of([int]$id) { return $procs | Where-Object { $_.ProcessId -eq $id } | Select-Object -First 1 }
function Is-PowerShell($p) { return ($p -and $p.Name -match '^(powershell|pwsh)\.exe$') }
function Descendants([int]$id) {
    # every process below id in the snapshot; a child must be created after its parent (no stale ParentProcessId)
    $found = @()
    $todo = New-Object System.Collections.Queue
    $todo.Enqueue($id)
    while ($todo.Count -gt 0) {
        $cur = $todo.Dequeue()
        $parent = Proc-Of $cur
        foreach ($c in $procs) {
            if ($c.ParentProcessId -eq $cur -and $c.ProcessId -ne $cur -and $found -notcontains [int]$c.ProcessId) {
                if ($parent -and $parent.CreationDate -and $c.CreationDate -and $c.CreationDate -lt $parent.CreationDate) {
                    continue
                }
                $found += [int]$c.ProcessId
                $todo.Enqueue([int]$c.ProcessId)
            }
        }
    }
    return $found
}

$trainPid = 0
$awakePid = 0
$startTime = $null
$active = $false
if (Test-Path -LiteralPath $Launcher) {
    $lines = @(Get-Content -LiteralPath $Launcher)
    $startIdx = -1
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^(\S+) pid (\d+) start:') {
            $startIdx = $i
            $trainPid = [int]$Matches[2]
            try { $startTime = [DateTime]::Parse($Matches[1]) } catch { $startTime = $null }
        }
    }
    if ($startIdx -ge 0) {
        $awakePid = 0
        for ($i = $startIdx; $i -lt $lines.Count; $i++) {
            if ($lines[$i] -match 'keep-awake helper pid (\d+)') { $awakePid = [int]$Matches[1] }
        }
        $last = $lines[$lines.Count - 1]
        $active = -not ($last -match ' (done|refused \(exit 2\).*|aborted on non-finite.*|gave up after .*)$')
    }
}
else {
    Say "no launcher.log in $OutAbs"
}

$queueCands = @()
$qp = Read-Key $QueuePidFile 'pid'
if ($qp -match '^\d+$') { $queueCands += [int]$qp }
foreach ($p in $procs) {
    if ((Is-PowerShell $p) -and $p.CommandLine -match 'night-queue\.ps1' -and $queueCands -notcontains [int]$p.ProcessId) {
        $queueCands += [int]$p.ProcessId
    }
}

# role, pid, verified (running and this run's process), state text
$targets = New-Object System.Collections.ArrayList
function Add-Target([string]$role, [int]$id, [bool]$ok, [string]$state) {
    [void]$targets.Add([pscustomobject]@{ Role = $role; Pid = $id; Ok = $ok; State = $state })
}
foreach ($id in $queueCands) {
    $p = Proc-Of $id
    if (-not $p) { Add-Target 'night-queue powershell' $id $false 'not running' }
    elseif ((Is-PowerShell $p) -and $p.CommandLine -match 'night-queue\.ps1') { Add-Target 'night-queue powershell' $id $true 'running' }
    else { Add-Target 'night-queue powershell' $id $false "running but not a night-queue powershell ($($p.Name)): skipped" }
}
if ($trainPid) {
    $p = Proc-Of $trainPid
    if (-not $p) { Add-Target 'train.ps1 powershell' $trainPid $false 'not running' }
    elseif ((Is-PowerShell $p) -and ((-not $startTime) -or $p.CreationDate -le $startTime.AddSeconds(60))) {
        Add-Target 'train.ps1 powershell' $trainPid $true 'running'
    }
    else { Add-Target 'train.ps1 powershell' $trainPid $false "running but not this run's powershell ($($p.Name), created $($p.CreationDate)): skipped" }
}
else { Say "no 'pid N start' line in $Launcher" }
if ($awakePid) {
    $p = Proc-Of $awakePid
    if (-not $p) { Add-Target 'keep-awake helper' $awakePid $false 'not running' }
    elseif ($p.CommandLine -match 'keep_awake') { Add-Target 'keep-awake helper' $awakePid $true 'running' }
    else { Add-Target 'keep-awake helper' $awakePid $false "running but not a keep-awake helper ($($p.Name)): skipped" }
}

$trainerRoots = @()
$trainerKids = @()
$verifiedTrain = @($targets | Where-Object { $_.Role -eq 'train.ps1 powershell' -and $_.Ok })
foreach ($t in $verifiedTrain) {
    foreach ($d in (Descendants $t.Pid)) {
        if ($d -eq $awakePid) { continue }
        $p = Proc-Of $d
        if ($p.Name -match '^python' -and $p.CommandLine -match '-m\s+strokeq\.') { $trainerRoots += $d } else { $trainerKids += $d }
    }
}
# train.ps1 always passes --out "<Out>"; anchoring on --out keeps a run that only names this folder elsewhere (e.g. a
# chained segment's --init-from output\strokeq\models\<NAME>\model.pt) out of the match
$outPattern = '--out\s+"?([^"]*\\)?models\\' + [regex]::Escape($Name) + '\\?"?(\s|$)'
foreach ($p in $procs) {
    if ($p.Name -match '^python' -and $p.CommandLine -match '-m\s+strokeq\.' -and $p.CommandLine -match $outPattern) {
        if ($trainerRoots -notcontains [int]$p.ProcessId) { $trainerRoots += [int]$p.ProcessId }
    }
}
foreach ($r in $trainerRoots) {
    foreach ($d in (Descendants $r)) {
        if ($d -ne $awakePid -and $trainerRoots -notcontains $d -and $trainerKids -notcontains $d) { $trainerKids += $d }
    }
}
$trainerKids = @($trainerKids | Where-Object { $trainerRoots -notcontains $_ })
foreach ($id in $trainerRoots) { Add-Target 'trainer python' $id $true 'running' }
foreach ($id in $trainerKids) { Add-Target 'trainer child' $id $true "running ($((Proc-Of $id).Name))" }

foreach ($t in $targets) { Say "$($t.Role) pid $($t.Pid): $($t.State)" }
$anyRunning = @($targets | Where-Object { $_.Ok }).Count -gt 0
if (-not $anyRunning -and -not $DryRun) {
    Note "$Name nothing running (no live process of $OutAbs)"
    if ((Read-Key $CurrentJob 'out') -and ((Abs (Read-Key $CurrentJob 'out')) -ieq $OutAbs)) { Empty-File $CurrentJob }
    exit 0
}

# ---- 3. wait for a fresh checkpoint ----
function Ckpt-Ticks {
    if (Test-Path -LiteralPath $Ckpt) { return (Get-Item -LiteralPath $Ckpt).LastWriteTimeUtc.Ticks }
    return 0
}
if ($active -and ($trainerRoots.Count -gt 0 -or $DryRun)) {
    $t0 = Ckpt-Ticks
    $deadline = (Get-Date).AddSeconds($WaitS)
    Say "waiting for $Ckpt to change (at most $WaitS s)"
    $changed = $false
    while ((Get-Date) -lt $deadline) {
        if ((Ckpt-Ticks) -ne $t0) { $changed = $true; break }
        Start-Sleep -Seconds $PollS
    }
    if ($changed) { Say 'ckpt.pt changed' } else { Note "$Name ckpt.pt unchanged after $WaitS s: stopping anyway" }
}
elseif (-not $active) { Say 'launcher.log shows the run ended: no checkpoint wait' }
else { Say 'no trainer python running: no checkpoint wait' }

# ---- 4. stop, in order ----
$order = @('night-queue powershell', 'train.ps1 powershell', 'keep-awake helper', 'trainer python', 'trainer child')
$stopped = @()
foreach ($role in $order) {
    foreach ($t in @($targets | Where-Object { $_.Role -eq $role })) {
        if ($stopped -contains $t.Pid) { continue }
        if (-not $t.Ok) {
            Say "$role pid $($t.Pid) not stopped: $($t.State)"
            continue
        }
        if ($DryRun) { Say "would stop $role pid $($t.Pid)" }
        else {
            Write-Host "stopping $role pid $($t.Pid)"
            Stop-Process -Id $t.Pid -Force -ErrorAction SilentlyContinue
        }
        $stopped += $t.Pid
    }
}

# ---- 5. verify ----
if (-not $DryRun) {
    $left = @()
    for ($i = 0; $i -lt 15; $i++) {
        $left = @($stopped | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
        foreach ($p in @(Get-CimInstance Win32_Process)) {
            if ($p.Name -match '^python' -and $p.CommandLine -match '-m\s+strokeq\.' -and $p.CommandLine -match $outPattern) {
                if ($left -notcontains [int]$p.ProcessId) { $left += [int]$p.ProcessId }
            }
        }
        if ($left.Count -eq 0) { break }
        Start-Sleep -Seconds 2
    }
    if ($left.Count -gt 0) {
        Note "$Name stop FAILED: pids still running: $($left -join ', ')"
        exit 1
    }
}

# ---- 6. record ----
$step = ''
if ((Test-Path -LiteralPath $Python) -and (Test-Path -LiteralPath $Ckpt)) {
    $code = "import sys, torch; print(int(torch.load(sys.argv[1], map_location='cpu', weights_only=True)['step']))"
    $s = & $Python -c $code $Ckpt 2>$null
    if ($LASTEXITCODE -eq 0 -and $s) { $step = ([string]($s | Select-Object -Last 1)).Trim() }
}
if ($step -match '^\d+$') { $msg = "$Name stopped at step $step (ckpt.pt)" }
else {
    $logged = '?'
    $metrics = Join-Path $OutAbs 'metrics.jsonl'
    if (Test-Path -LiteralPath $metrics) {
        foreach ($line in @(Get-Content -LiteralPath $metrics)) { if ($line -match '"step":\s*(\d+)') { $logged = $Matches[1] } }
    }
    $msg = "$Name stopped at step ? (ckpt.pt unreadable; last logged step $logged in metrics.jsonl)"
}
Note $msg
$cur = Read-Key $CurrentJob 'out'
if ($cur -and ((Abs $cur) -ieq $OutAbs)) { Empty-File $CurrentJob }
if (@($targets | Where-Object { $_.Role -eq 'night-queue powershell' -and $_.Ok }).Count -gt 0) { Empty-File $QueuePidFile }
exit 0
