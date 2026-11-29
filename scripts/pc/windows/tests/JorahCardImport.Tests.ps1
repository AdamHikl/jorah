# Logic tests for JorahCardImport.psm1, with no Pester, card, WSL share or scheduled task.
# Windows PowerShell 5.1 or pwsh:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\pc\windows\tests\JorahCardImport.Tests.ps1
# Exit code 0 when every check passes. Writes nothing.
$ErrorActionPreference = 'Stop'
if (-not (Get-Command Test-JorahLabel -ErrorAction SilentlyContinue)) {
    Import-Module (Join-Path $PSScriptRoot '..\JorahCardImport.psm1') -Force
}

$Script:Failed = 0; $Script:Passed = 0
function Check([string]$Name, $Got, $Want) {
    if ("$Got" -ceq "$Want") { $Script:Passed++ }
    else { $Script:Failed++; Write-Host "FAIL $Name`n  got:  $Got`n  want: $Want" }
}

# Label: exact name, any case, trimmed; nothing else.
Check 'label exact' (Test-JorahLabel 'JORAH STORAGE') $true
Check 'label case' (Test-JorahLabel 'jorah storage') $true
Check 'label trim' (Test-JorahLabel ' Jorah Storage ') $true
Check 'label other' (Test-JorahLabel 'JORAH') $false
Check 'label null' (Test-JorahLabel $null) $false

# Which files are taken.
$cases = [ordered]@{
    'DCIM/100CANON/MVI_0001.MOV' = 'video'; 'clip.mp4' = 'video'; 'a/b.MKV' = 'video'
    'x.webm' = 'video'; 'PRIVATE/AVCHD/BDMV/STREAM/00001.MTS' = 'video'; 'y.m2ts' = 'video'
    'z.avi' = 'video'; 'm.m4v' = 'video'
    'take/sound.wav' = 'sound'; 's.BWF' = 'sound'; 's.m4a' = 'sound'; 's.aif' = 'sound'
    's.aiff' = 'sound'; 's.flac' = 'sound'
    'take/take-audio.json' = 'sidecar'; 'sub/card.json' = 'sidecar'
    'card.json' = 'reserved'
    'imported/2026-11-20/clip.mp4' = 'imported'; 'imported.mp4' = 'video'
    'notes.txt' = 'other'; 'photo.jpg' = 'other'; 'run.exe' = 'other'; 'noext' = 'other'
    '._clip.mp4' = 'junk'; 'a/._x.wav' = 'junk'; '.DS_Store' = 'junk'; 'Thumbs.db' = 'junk'
    '.Trashes/501/clip.mp4' = 'junk'; '.Spotlight-V100/x.json' = 'junk'
    'System Volume Information/IndexerVolumeGuid' = 'junk'; '.fseventsd/x' = 'junk'
    'a/.Trashes/clip.mov' = 'junk'
}
foreach ($k in $cases.Keys) { Check "class $k" (Get-CardFileClass $k) $cases[$k] }
Check 'skip reason other' (Get-SkipReason 'other') 'not video, sound or .json'

# Paths and names.
Check 'rel path' (ConvertTo-CardRelPath 'E:\' 'E:\DCIM\100\A.MOV') 'DCIM/100/A.MOV'
Check 'rel path no slash' (ConvertTo-CardRelPath 'E:' 'E:\a.mp4') 'a.mp4'
$threw = $false; try { ConvertTo-CardRelPath 'E:\' 'F:\a.mp4' } catch { $threw = $true }
Check 'rel path outside' $threw $true
$t = New-Object DateTime 2026, 11, 29, 14, 3, 9, ([DateTimeKind]::Local)
Check 'batch name' (New-BatchName $t) 'card-20261129-140309'
Check 'imported path' (Get-ImportedRelPath 'DCIM/A.MOV' $t) 'imported/2026-11-29/DCIM/A.MOV'
Check 'imported path 2' (Get-ImportedRelPath 'A.MOV' $t 2) 'imported/2026-11-29-2/A.MOV'
$u = New-Object DateTime 2026, 11, 29, 13, 3, 9, ([DateTimeKind]::Utc)
Check 'utc' (Format-Utc $u) '2026-11-29T13:03:09Z'

# card.json: a one-file list stays a list, empty skipped is [], schema first.
$m = @{ label = 'JORAH STORAGE'; volume_serial = 'ABCD1234'; started_at = 's'; finished_at = 'f'
        files = @(@{ path = 'DCIM/Ä 1.MOV'; size = 5GB; sha256 = ('a' * 64); mtime = 't' })
        skipped = @() }
$text = ConvertTo-CardJson $m
$back = $text | ConvertFrom-Json
Check 'json schema' $back.schema 'jorah-media/card@1'
Check 'json first key' (($text -split "`n")[1] -match '^\s*"schema":\s+"jorah-media/card@1",\s*$') $true
Check 'json files is list' ($text -match '"files":\s+\[') $true
Check 'json skipped is list' ($text -match '"skipped":\s+\[\s*\]') $true
Check 'json size' $back.files[0].size 5368709120
Check 'json path' $back.files[0].path 'DCIM/Ä 1.MOV'
$m.skipped = @(@{ path = 'notes.txt'; reason = 'not video, sound or .json' }, @{ path = 'b.jpg'; reason = 'x' })
Check 'json skipped 2' ((ConvertTo-CardJson $m | ConvertFrom-Json).skipped.Count) 2

# Space: 4x the copy; unknown free space is never enough.
Check 'space ok' (Test-SpaceOk (40GB) (10GB)) $true
Check 'space short' (Test-SpaceOk (39GB) (10GB)) $false
Check 'space unknown' (Test-SpaceOk -1 0) $false

# Deleting from imported/: every rule must hold.
$sha = 'b' * 64
function New-Record([string]$At) {
    return ('{"batch":"card-20261120-100000","volume_serial":"ABCD1234","imported_at":"' + $At + '",' +
            '"files":[{"path":"DCIM/A.MOV","imported_path":"imported/2026-11-20/DCIM/A.MOV","size":100,' +
            '"sha256":"' + $sha + '","mtime":"2026-11-20T09:00:00Z"},' +
            '{"path":"DCIM/B.MOV","imported_path":"imported/2026-11-20/DCIM/B.MOV","size":200,' +
            '"sha256":"' + $sha + '","mtime":"2026-11-20T09:00:00Z"}]}') | ConvertFrom-Json
}
function New-Result([string]$Status, [string]$Sha, [string]$Card = 'card-20261120-100000') {
    return ('{"schema":"jorah-media/card-result@1","card":"' + $Card + '","status":"done","files":{' +
            '"DCIM/A.MOV":{"take":"t1","media":"A.MOV","sha256":"' + $Sha + '","status":"' + $Status + '"},' +
            '"DCIM/B.MOV":{"take":"t1","media":"B.MOV","sha256":"' + $sha + '","status":"mismatch"}}}') | ConvertFrom-Json
}
$now = [datetime]::Parse('2026-11-29T12:00:00Z', [Globalization.CultureInfo]::InvariantCulture,
                         [Globalization.DateTimeStyles]::AdjustToUniversal)
$sizes = @{ 'imported/2026-11-20/DCIM/A.MOV' = 100; 'imported/2026-11-20/DCIM/B.MOV' = 200 }
$stamp = New-Object DateTime 2026, 11, 20, 9, 0, 0, ([DateTimeKind]::Utc)
# The same closure shape the watcher uses, calling a module function from inside it.
$card = { param($rel) if (-not $sizes.ContainsKey($rel)) { return $null }
          return @{ size = $sizes[$rel]; mtime = (Format-Utc $stamp) } }.GetNewClosure()
$spool = { param($take, $media) if ($take -eq 't1' -and $media -eq 'A.MOV') { return @{ size = 100 } }
           return $null }
$none = { param($a, $b) return $null }
$picked = @(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'spooled' $sha) $now $card $spool)
Check 'delete spooled only' (($picked | ForEach-Object { $_.path }) -join ',') 'DCIM/A.MOV'
Check 'keep under 7 days' (@(Select-DeletableImported (New-Record '2026-11-23T10:00:00Z') (New-Result 'spooled' $sha) $now $card $spool).Count) 0
Check 'keep other sha' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'spooled' ('c' * 64)) $now $card $spool).Count) 0
Check 'keep pending' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'pending' $sha) $now $card $spool).Count) 0
Check 'keep other card' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'spooled' $sha 'card-x') $now $card $spool).Count) 0
Check 'keep no result' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') $null $now $card $spool).Count) 0
Check 'keep no spool copy' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'spooled' $sha) $now $card $none).Count) 0
$sizes['imported/2026-11-20/DCIM/A.MOV'] = 99
Check 'keep changed card file' (@(Select-DeletableImported (New-Record '2026-11-20T10:00:00Z') (New-Result 'spooled' $sha) $now $card $spool).Count) 0
$sizes['imported/2026-11-20/DCIM/A.MOV'] = 100
$rec = New-Record '2026-11-20T10:00:00Z'
$rec.files[0] | Add-Member -NotePropertyName deleted -NotePropertyValue $true
Check 'skip already deleted' (@(Select-DeletableImported $rec (New-Result 'spooled' $sha) $now $card $spool).Count) 0

Write-Host "$Script:Passed passed, $Script:Failed failed"
if ($Script:Failed -gt 0) { exit 1 }
exit 0
