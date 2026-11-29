# Jorah card import: the functions behind jorah-card-import.ps1 (issue #25, ADR 0013).
#
# Windows PowerShell 5.1, which ships with Windows. The pure parts (which file to take, the
# card.json text, the space rule, which imported file may be deleted) are separate so that
# tests/JorahCardImport.Tests.ps1 can check them without a card, a WSL share or a scheduled task.
#
# Nothing on the card is run or opened except to read its bytes. Nothing on the card is deleted
# except files under imported/ that the intake's result says it spooled with the same SHA-256,
# at least 7 days after they were copied.

$Script:Label = 'JORAH STORAGE'
$Script:VideoExt = @('.mov', '.mp4', '.m4v', '.mkv', '.webm', '.mts', '.m2ts', '.avi')
$Script:SoundExt = @('.wav', '.bwf', '.m4a', '.aif', '.aiff', '.flac')
$Script:JunkDirs = @('.trashes', 'system volume information', '.spotlight-v100', '.fseventsd',
                     '$recycle.bin', '.temporaryitems', '.documentrevisions-v100')
$Script:JunkNames = @('.ds_store', 'thumbs.db', 'desktop.ini', '.localized')
$Script:KeepDays = 7
$Script:SpaceFactor = 4
$Script:Invariant = [Globalization.CultureInfo]::InvariantCulture

# ---- pure ----------------------------------------------------------------------------------

function Test-JorahLabel([string]$VolumeLabel) {
    if ($null -eq $VolumeLabel) { return $false }
    return [string]::Equals($VolumeLabel.Trim(), $Script:Label, [StringComparison]::OrdinalIgnoreCase)
}

function Get-CardFileClass([string]$RelPath) {
    # video, sound or sidecar: copied. Otherwise why it stays: junk, imported, reserved, other.
    $parts = @($RelPath -split '/')
    for ($i = 0; $i -lt $parts.Count - 1; $i++) {
        if ($Script:JunkDirs -contains $parts[$i].ToLowerInvariant()) { return 'junk' }
    }
    $leaf = $parts[-1].ToLowerInvariant()
    if ($leaf.StartsWith('._') -or $Script:JunkNames -contains $leaf) { return 'junk' }
    if ($parts.Count -gt 1 -and $parts[0].ToLowerInvariant() -eq 'imported') { return 'imported' }
    if ($parts.Count -eq 1 -and $leaf -eq 'card.json') { return 'reserved' }
    $ext = [IO.Path]::GetExtension($leaf)
    if ($Script:VideoExt -contains $ext) { return 'video' }
    if ($Script:SoundExt -contains $ext) { return 'sound' }
    if ($ext -eq '.json') { return 'sidecar' }
    return 'other'
}

function Get-SkipReason([string]$Class) {
    switch ($Class) {
        'junk'     { return 'system file' }
        'reserved' { return 'card.json is the name of the import record' }
        default    { return 'not video, sound or .json' }
    }
}

function ConvertTo-CardRelPath([string]$Root, [string]$FullPath) {
    $r = $Root.TrimEnd('\') + '\'
    if (-not $FullPath.StartsWith($r, [StringComparison]::OrdinalIgnoreCase)) {
        throw "not under the card: $FullPath"
    }
    return $FullPath.Substring($r.Length).Replace('\', '/')
}

function New-BatchName([datetime]$Now) {
    return 'card-' + $Now.ToString('yyyyMMdd-HHmmss', $Script:Invariant)
}

function Get-ImportedRelPath([string]$RelPath, [datetime]$Now, [int]$Attempt = 1) {
    $day = $Now.ToString('yyyy-MM-dd', $Script:Invariant)
    if ($Attempt -gt 1) { $day = "$day-$Attempt" }
    return "imported/$day/$RelPath"
}

function Format-Utc([datetime]$Time) {
    return $Time.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", $Script:Invariant)
}

function ConvertTo-CardJson($Manifest) {
    # $Manifest: label, volume_serial, started_at, finished_at, files, skipped. Returns the text.
    $files = @($Manifest.files | ForEach-Object {
        [ordered]@{ path = $_.path; size = [long]$_.size; sha256 = $_.sha256; mtime = $_.mtime } })
    $skipped = @($Manifest.skipped | ForEach-Object { [ordered]@{ path = $_.path; reason = $_.reason } })
    $doc = [ordered]@{
        schema = 'jorah-media/card@1'
        label = $Manifest.label
        volume_serial = $Manifest.volume_serial
        started_at = $Manifest.started_at
        finished_at = $Manifest.finished_at
        files = $files
        skipped = $skipped
    }
    # -InputObject keeps a one-file list a list in PowerShell 5.1.
    return (ConvertTo-Json -InputObject $doc -Depth 6)
}

function Test-SpaceOk([long]$FreeBytes, [long]$TotalBytes) {
    # Enough for the copy and for the intake, which wants 3x the take free after the copy.
    if ($FreeBytes -lt 0) { return $false }
    return $FreeBytes -ge ($Script:SpaceFactor * $TotalBytes)
}

function Get-ResultFile($Result, [string]$CardPath) {
    if ($null -eq $Result -or $null -eq $Result.files) { return $null }
    $prop = $Result.files.PSObject.Properties[$CardPath]
    if ($null -eq $prop) { return $null }
    return $prop.Value
}

function Select-DeletableImported($Record, $Result, [datetime]$Now, [scriptblock]$CardStat,
                                  [scriptblock]$SpoolStat) {
    # Which of a batch's files may be deleted from the card's imported/ folder now. Every rule
    # must hold; anything unknown keeps the file:
    #   the batch was copied at least 7 days ago;
    #   the intake's result names the batch, says "spooled" and has the SHA-256 we copied;
    #   the file on the card still has the size and time we copied;
    #   the spool still holds a file of that size.
    # $CardStat {param($importedRel)} and $SpoolStat {param($take, $media)} return @{size; mtime}
    # or $null. Callers wrap the result in @(): it may be empty or one file.
    $out = @()
    if ($null -eq $Record -or $null -eq $Result) { return $out }
    if ($Result.schema -ne 'jorah-media/card-result@1' -or $Result.card -ne $Record.batch) { return $out }
    $copied = [datetime]::Parse($Record.imported_at, $Script:Invariant,
                                [Globalization.DateTimeStyles]::AdjustToUniversal)
    if (($Now.ToUniversalTime() - $copied).TotalDays -lt $Script:KeepDays) { return $out }
    foreach ($f in @($Record.files)) {
        if ($f.deleted) { continue }
        $r = Get-ResultFile $Result $f.path
        if ($null -eq $r -or $r.status -ne 'spooled' -or $r.sha256 -ne $f.sha256) { continue }
        $c = & $CardStat $f.imported_path
        if ($null -eq $c -or [long]$c.size -ne [long]$f.size -or $c.mtime -ne $f.mtime) { continue }
        $s = & $SpoolStat $r.take $r.media
        if ($null -eq $s -or [long]$s.size -ne [long]$f.size) { continue }
        $out += $f
    }
    return $out
}

# ---- I/O -----------------------------------------------------------------------------------

function Get-Sha256Hex([byte[]]$Hash) {
    return ([BitConverter]::ToString($Hash) -replace '-', '').ToLowerInvariant()
}

function Get-FileSha256([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $fs = [IO.File]::Open($Path, 'Open', 'Read', 'Read')
    try { return Get-Sha256Hex $sha.ComputeHash($fs) } finally { $fs.Dispose(); $sha.Dispose() }
}

function Copy-WithHash([string]$Source, [string]$Dest) {
    # Copies and hashes the card's bytes in one read. Returns the card file's SHA-256.
    $sha = [Security.Cryptography.SHA256]::Create()
    $in = [IO.File]::Open($Source, 'Open', 'Read', 'Read')
    try {
        $out = [IO.File]::Open($Dest, 'CreateNew', 'Write', 'None')
        try {
            $buf = New-Object byte[] (8MB)
            while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
                [void]$sha.TransformBlock($buf, 0, $n, $null, 0)
                $out.Write($buf, 0, $n)
            }
            [void]$sha.TransformFinalBlock($buf, 0, 0)
            $out.Flush()
        } finally { $out.Dispose() }
    } finally { $in.Dispose() }
    try { return Get-Sha256Hex $sha.Hash } finally { $sha.Dispose() }
}

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}

$Script:DiskApi = $null
function Get-FreeBytes([string]$Path) {
    # Free bytes for the caller on a local or UNC path, or -1 when Windows can't say.
    if ($null -eq $Script:DiskApi) {
        $Script:DiskApi = Add-Type -PassThru -Name 'JorahDiskFree' -Namespace 'Jorah' -MemberDefinition @'
[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
public static extern bool GetDiskFreeSpaceEx(string dir, out ulong freeToCaller, out ulong total, out ulong totalFree);
'@
    }
    $free = [uint64]0; $total = [uint64]0; $tfree = [uint64]0
    $dir = $Path.TrimEnd('\') + '\'
    if ($Script:DiskApi::GetDiskFreeSpaceEx($dir, [ref]$free, [ref]$total, [ref]$tfree)) { return [long]$free }
    return -1
}

function Get-CardFiles([string]$Root) {
    # Every file on the card, never entering a reparse point. Returns @{rel; full; size; mtime; class}.
    $out = New-Object System.Collections.Generic.List[object]
    $stack = New-Object System.Collections.Generic.Stack[IO.DirectoryInfo]
    $stack.Push((New-Object IO.DirectoryInfo $Root))
    while ($stack.Count -gt 0) {
        $d = $stack.Pop()
        try { $items = $d.GetFileSystemInfos() } catch { continue }
        foreach ($i in $items) {
            if ($i.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            $rel = ConvertTo-CardRelPath $Root $i.FullName
            if ($i -is [IO.DirectoryInfo]) {
                if ($Script:JunkDirs -notcontains $i.Name.ToLowerInvariant() -and
                    -not ($rel -ieq 'imported')) { $stack.Push($i) }
                continue
            }
            $out.Add(@{ rel = $rel; full = $i.FullName; size = [long]$i.Length
                        mtime = (Format-Utc $i.LastWriteTimeUtc); mtimeUtc = $i.LastWriteTimeUtc
                        class = (Get-CardFileClass $rel) })
        }
    }
    return ,$out
}

function Show-JorahToast([string]$Title, [string]$Text) {
    try {
        [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
        [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
        $esc = [Security.SecurityElement]
        $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
        $xml.LoadXml("<toast><visual><binding template=`"ToastGeneric`"><text>$($esc::Escape($Title))</text>" +
                     "<text>$($esc::Escape($Text))</text></binding></visual></toast>")
        $app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
            (New-Object Windows.UI.Notifications.ToastNotification $xml))
        return 'toast'
    } catch {
        try {
            Add-Type -AssemblyName System.Windows.Forms
            $n = New-Object System.Windows.Forms.NotifyIcon
            $n.Icon = [Drawing.SystemIcons]::Information
            $n.Visible = $true
            $n.ShowBalloonTip(15000, $Title, $Text, 'Info')
            Start-Sleep -Seconds 16
            $n.Dispose()
            return 'balloon'
        } catch { return 'none' }
    }
}

function Invoke-Eject([string]$DriveRoot) {
    # The Explorer "Eject" verb. True once Windows no longer lists the drive.
    $letter = $DriveRoot.TrimEnd('\')
    try {
        $item = (New-Object -ComObject Shell.Application).Namespace(17).ParseName($letter)
        if ($null -eq $item) { return $false }
        $item.InvokeVerb('Eject')
    } catch { return $false }
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Seconds 1
        if (-not (Test-Path -LiteralPath $DriveRoot)) { return $true }
    }
    return $false
}

Export-ModuleMember -Function *-*
