# Jorah card import: copies a JORAH STORAGE card into the PC's media intake, checks every byte,
# and ejects the card (issue #25, ADR 0013, docs/runbooks/video-card-import.md).
#
# Runs in Adam's own Windows session, with no admin rights, as the logon task "Jorah Card
# Import" that install-card-import.ps1 registers. Windows PowerShell 5.1: nothing to download.
#
#   jorah-card-import.ps1           watch for the card and import it each time it is inserted
#   jorah-card-import.ps1 -Once     import a card that is in now, then exit
#
# For an exFAT volume labelled JORAH STORAGE (any case; never the system drive) it:
#   1. deletes files in the card's imported/ folder copied 7 or more days ago, but only those the
#      intake's state/cards/<batch>.json says it spooled with the same SHA-256, and only when
#      the card file and the spool copy still have the size recorded;
#   2. copies video, sound and .json files outside imported/ into
#      <Target>\incoming\card-YYYYMMDD-HHMMSS\, keeping their card paths, hashing the card's
#      bytes while it reads them and hashing the copy again (a mismatch is copied once more,
#      then the import fails);
#   3. writes card.json last (jorah-media/card@1), the intake's signal that the batch is whole;
#   4. moves each copied file on the card to imported/<YYYY-MM-DD>/<same path>;
#   5. shows "copied and checked, safe to remove" and ejects the card.
# A failure says why in a notification, leaves the card as it was, removes the half-copied
# batch, and does not eject. Other files stay on the card and are listed in card.json.
# The log is %LOCALAPPDATA%\Jorah\card-import\card-import.log; it holds paths, never contents.
param(
    [string]$Target = '\\wsl.localhost\jorah\srv\jorah-media',
    [switch]$Once,
    [int]$PollSeconds = 3
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Import-Module (Join-Path $PSScriptRoot 'JorahCardImport.psm1') -Force

$Data = Join-Path $env:LOCALAPPDATA 'Jorah\card-import'
$Records = Join-Path $Data 'records'
$LogPath = Join-Path $Data 'card-import.log'
[void][IO.Directory]::CreateDirectory($Records)
[void][IO.Directory]::CreateDirectory((Join-Path $Records 'done'))
$Inv = [Globalization.CultureInfo]::InvariantCulture

function Write-Log([string]$Text) {
    try {
        if ((Test-Path -LiteralPath $LogPath) -and (Get-Item -LiteralPath $LogPath).Length -gt 1MB) {
            Move-Item -Force -LiteralPath $LogPath "$LogPath.old"
        }
        $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss', $Inv)
        Add-Content -LiteralPath $LogPath -Value "$stamp $Text" -Encoding UTF8
    } catch { }
    if ($Once) { Write-Host $Text }
}

function Format-GB([long]$Bytes) { return ('{0:N1} GB' -f ($Bytes / 1GB)) }

function Get-JorahCards {
    $system = [IO.Path]::GetPathRoot($env:SystemRoot)
    foreach ($d in [IO.DriveInfo]::GetDrives()) {
        try {
            if (-not $d.IsReady -or $d.Name -ieq $system) { continue }
            if ($d.DriveFormat -ne 'exFAT' -or -not (Test-JorahLabel $d.VolumeLabel)) { continue }
            $id = $d.Name.TrimEnd('\')
            $serial = (Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$id'").VolumeSerialNumber
            [pscustomobject]@{ Root = $d.Name; Label = $d.VolumeLabel; Serial = [string]$serial }
        } catch { }
    }
}

function Remove-EmptyDirs([string]$Dir) {
    if (-not (Test-Path -LiteralPath $Dir)) { return }
    Get-ChildItem -LiteralPath $Dir -Directory -Recurse -Force |
        Sort-Object { $_.FullName.Length } -Descending |
        ForEach-Object { try { [IO.Directory]::Delete($_.FullName) } catch { } }
}

function Clear-OldImported($Card) {
    # Step 1. Returns the bytes freed. Anything unknown (no result yet, a share that isn't up)
    # keeps the file.
    $freed = [long]0
    foreach ($file in Get-ChildItem -LiteralPath $Records -Filter 'card-*.json' -File) {
        try { $rec = Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json } catch { continue }
        if ($rec.volume_serial -ne $Card.Serial) { continue }
        $resultPath = Join-Path $Target "state\cards\$($rec.batch).json"
        try { $result = Get-Content -Raw -LiteralPath $resultPath -ErrorAction Stop | ConvertFrom-Json }
        catch { continue }
        $root = $Card.Root
        $cardStat = {
            param($rel)
            $p = Join-Path $root ($rel.Replace('/', '\'))
            if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
            $i = Get-Item -LiteralPath $p -Force
            return @{ size = $i.Length; mtime = (Format-Utc $i.LastWriteTimeUtc) }
        }.GetNewClosure()
        $tgt = $Target
        $spoolStat = {
            param($take, $media)
            if (-not $take -or -not $media) { return $null }
            $p = Join-Path $tgt ("spool\$take\media\" + $media.Replace('/', '\'))
            if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
            return @{ size = (Get-Item -LiteralPath $p -Force).Length }
        }.GetNewClosure()
        $ok = @(Select-DeletableImported $rec $result (Get-Date) $cardStat $spoolStat)
        foreach ($f in $ok) {
            $p = Join-Path $root ($f.imported_path.Replace('/', '\'))
            try {
                [IO.File]::Delete($p)
                $f | Add-Member -Force -NotePropertyName deleted -NotePropertyValue $true
                $freed += [long]$f.size
                Write-Log "deleted imported $($f.imported_path) (spooled in $($rec.batch))"
            } catch { Write-Log "could not delete $($f.imported_path): $($_.Exception.Message)" }
        }
        if ($ok.Count -gt 0) {
            Write-Utf8NoBom $file.FullName (ConvertTo-Json -InputObject $rec -Depth 6)
        }
        if (@($rec.files | Where-Object { -not $_.deleted }).Count -eq 0) {
            Move-Item -Force -LiteralPath $file.FullName (Join-Path $Records "done\$($file.Name)")
        }
    }
    Remove-EmptyDirs (Join-Path $Card.Root 'imported')
    return $freed
}

function Import-Card($Card) {
    $started = Get-Date
    Write-Log "card $($Card.Root) serial $($Card.Serial): starting"
    $freed = Clear-OldImported $Card
    $all = Get-CardFiles $Card.Root
    $take = @($all | Where-Object { @('video', 'sound', 'sidecar') -contains $_.class })
    $skipped = @($all | Where-Object { @('other', 'reserved') -contains $_.class } |
                 ForEach-Object { @{ path = $_.rel; reason = (Get-SkipReason $_.class) } })
    $note = ''
    if ($freed -gt 0) { $note = " Freed $(Format-GB $freed) of old imports." }
    if ($take.Count -eq 0) {
        Write-Log 'nothing new to copy'
        $ejected = Invoke-Eject $Card.Root
        $tail = 'Safe to remove.'
        if (-not $ejected) { $tail = 'Windows did not eject it; use Safely Remove.' }
        [void](Show-JorahToast 'JORAH STORAGE' "Nothing new on the card.$note $tail")
        return
    }
    $total = [long]0
    foreach ($f in $take) { $total += $f.size }
    $free = Get-FreeBytes $Target
    if ($free -lt 0) { throw "can't read the free space at $Target (is WSL running?)" }
    if (-not (Test-SpaceOk $free $total)) {
        throw "the PC has $(Format-GB $free) free and needs $(Format-GB (4 * $total)) for $(Format-GB $total) of clips"
    }
    $batch = New-BatchName $started
    $dest = Join-Path $Target "incoming\$batch"
    for ($n = 2; Test-Path -LiteralPath $dest; $n++) {
        $batch = (New-BatchName $started) + "-$n"
        $dest = Join-Path $Target "incoming\$batch"
    }
    [void][IO.Directory]::CreateDirectory($dest)
    $copied = @()
    try {
        foreach ($f in $take) {
            $to = Join-Path $dest ($f.rel.Replace('/', '\'))
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to))
            $sha = $null
            for ($attempt = 1; $attempt -le 2 -and -not $sha; $attempt++) {
                Write-Log "copying $($f.rel) ($(Format-GB $f.size)), attempt $attempt"
                $cardSha = Copy-WithHash $f.full $to
                $now = Get-Item -LiteralPath $f.full -Force
                $copySha = Get-FileSha256 $to
                if ($cardSha -eq $copySha -and $now.Length -eq $f.size -and
                    (Format-Utc $now.LastWriteTimeUtc) -eq $f.mtime) {
                    $sha = $cardSha
                } else {
                    Write-Log "$($f.rel): the copy differs from the card"
                    [IO.File]::Delete($to)
                }
            }
            if (-not $sha) { throw "$($f.rel) copied twice and differed from the card both times" }
            [IO.File]::SetLastWriteTimeUtc($to, $f.mtimeUtc)
            $copied += @{ path = $f.rel; size = $f.size; sha256 = $sha; mtime = $f.mtime; full = $f.full }
        }
        $manifest = @{ label = $Card.Label; volume_serial = $Card.Serial
                       started_at = (Format-Utc $started); finished_at = (Format-Utc (Get-Date))
                       files = $copied; skipped = $skipped }
        $tmp = Join-Path $dest '.card.json.tmp'
        Write-Utf8NoBom $tmp (ConvertTo-CardJson $manifest)
        [IO.File]::Move($tmp, (Join-Path $dest 'card.json'))  # last: the intake starts now
    } catch {
        $why = $_.Exception.Message
        Write-Log "failed: $why; removing $dest"
        try { Remove-Item -LiteralPath $dest -Recurse -Force } catch { Write-Log "could not remove $dest" }
        throw
    }
    Write-Log "card.json written for $batch, $($copied.Count) file(s), $(Format-GB $total)"
    # Step 4: on the card, move what was copied into imported/<date>/.
    $moved = @(); $stuck = 0
    foreach ($c in $copied) {
        $rel = $null
        for ($a = 1; $a -le 20; $a++) {
            $try = Get-ImportedRelPath $c.path $started $a
            if (-not (Test-Path -LiteralPath (Join-Path $Card.Root ($try.Replace('/', '\'))))) { $rel = $try; break }
        }
        try {
            if (-not $rel) { throw 'no free name' }
            $to = Join-Path $Card.Root ($rel.Replace('/', '\'))
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($to))
            [IO.File]::Move($c.full, $to)
            $moved += [ordered]@{ path = $c.path; imported_path = $rel; size = $c.size
                                  sha256 = $c.sha256; mtime = $c.mtime }
        } catch {
            $stuck++
            Write-Log "could not move $($c.path) into imported/: $($_.Exception.Message)"
        }
    }
    $record = [ordered]@{ batch = $batch; label = $Card.Label; volume_serial = $Card.Serial
                          imported_at = (Format-Utc $started); files = $moved }
    Write-Utf8NoBom (Join-Path $Records "$batch.json") (ConvertTo-Json -InputObject $record -Depth 6)
    $text = "Copied and checked $($copied.Count) file(s), $(Format-GB $total), into $batch.$note"
    if ($stuck -gt 0) { $text += " $stuck file(s) could not be moved to imported/ on the card; they stay where they were." }
    if ($skipped.Count -gt 0) { $text += " $($skipped.Count) other file(s) stayed on the card." }
    if (Invoke-Eject $Card.Root) {
        $text += ' Safe to remove.'
    } else {
        $text += ' Windows did not eject it: use Safely Remove before you pull it.'
    }
    Write-Log $text
    [void](Show-JorahToast 'JORAH STORAGE copied and checked' $text)
}

function Invoke-Safely($Card) {
    try { Import-Card $Card }
    catch {
        $why = $_.Exception.Message
        Write-Log "import failed: $why"
        [void](Show-JorahToast 'JORAH STORAGE import failed' "$why. Nothing on the card was moved; it is not ejected.")
    }
}

$mutex = New-Object Threading.Mutex($false, 'Local\JorahCardImport')
if (-not $mutex.WaitOne(0)) { Write-Log 'another card import is running; exiting'; exit 0 }
try {
    if ($Once) {
        $cards = @(Get-JorahCards)
        if ($cards.Count -eq 0) { Write-Host 'No JORAH STORAGE card (exFAT) is in.'; exit 1 }
        foreach ($c in $cards) { Invoke-Safely $c }
        exit 0
    }
    Write-Log "watching for JORAH STORAGE, target $Target"
    $seen = @{}
    while ($true) {
        $now = @{}
        foreach ($c in @(Get-JorahCards)) {
            $key = "$($c.Root)|$($c.Serial)"
            $now[$key] = $true
            if (-not $seen.ContainsKey($key)) { Invoke-Safely $c }
        }
        $seen = $now  # a card handled once is handled again only after it is taken out
        Start-Sleep -Seconds $PollSeconds
    }
} finally { $mutex.ReleaseMutex(); $mutex.Dispose() }
