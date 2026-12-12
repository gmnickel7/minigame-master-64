# Minigame Master 64: one-click playtest with continuous capture (Windows, Project64 3.0.x).
#
# Started by "Start MM64 Playtest.cmd". It:
#   1. finds Project64 and the newest Minigame Master 64 ROM in NetplayScratch,
#   2. makes a run folder next to that ROM ("playtest <date> <time>"),
#   3. turns on Project64's debugger and log flushing, puts the ROM first in
#      the recent list, copies mm64_capture.js into Project64's Scripts folder,
#   4. starts Project64, starts the capture script and the ROM by itself,
#   5. watches until Project64 closes (MM64Watcher.cs), then collects
#      Project64's logs, settings and system information into the run folder.
# Nothing leaves this computer. It never deletes files it did not create.
#
# Options: -Rom <path>  -Pj64 <path to Project64.exe>  -NoSound  -NoFullDumps
#          -NoAutoStart (open the script and ROM yourself)  -SavestateSeconds <n> (0 = off)
#          -SelfTest (check the kit without starting Project64)
param(
    [string]$Rom,
    [string]$Pj64,
    [switch]$NoSound,
    [switch]$NoFullDumps,
    [switch]$NoAutoStart,
    [int]$SavestateSeconds = 120,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
$KitVersion = 2
$KitDir = $PSScriptRoot
$Scratch = Split-Path $KitDir -Parent
$SettingsFile = Join-Path $KitDir 'kit_settings.json'
$Latin1 = [Text.Encoding]::GetEncoding(28591)
try { $Host.UI.RawUI.WindowTitle = 'MM64 Playtest' } catch {}

function Say([string]$text, [string]$color = 'Gray') { Write-Host $text -ForegroundColor $color }
function Fail([string]$text) {
    Say ''
    Say $text 'Red'
    Read-Host 'Press Enter to close' | Out-Null
    exit 1
}

# ------------------------------------------------------------------ settings
$kit = @{}
if (Test-Path $SettingsFile) {
    try { (Get-Content $SettingsFile -Raw | ConvertFrom-Json).psobject.Properties | ForEach-Object { $kit[$_.Name] = $_.Value } } catch {}
}
function Save-KitSettings { $kit | ConvertTo-Json | Set-Content -Path $SettingsFile -Encoding UTF8 }

# ------------------------------------------------------------------ Project64
function Get-Pj64Candidates {
    $c = New-Object System.Collections.Generic.List[string]
    if ($Pj64) { $c.Add($Pj64) }
    if ($kit.ContainsKey('pj64')) { $c.Add([string]$kit['pj64']) }
    Get-Process -Name 'Project64*' -ErrorAction SilentlyContinue | ForEach-Object { try { $c.Add($_.Path) } catch {} }
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    foreach ($k in $keys) {
        Get-ItemProperty $k -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like 'Project64*' } | ForEach-Object {
            if ($_.InstallLocation) { $c.Add((Join-Path $_.InstallLocation 'Project64.exe')) }
            if ($_.DisplayIcon) { $c.Add(($_.DisplayIcon -split ',')[0].Trim('"')) }
        }
    }
    foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, $env:LOCALAPPDATA, "$env:USERPROFILE\Desktop", "$env:USERPROFILE\Downloads", 'C:\')) {
        if (-not $base) { continue }
        Get-ChildItem -Path $base -Directory -Filter 'Project64*' -ErrorAction SilentlyContinue | ForEach-Object {
            $c.Add((Join-Path $_.FullName 'Project64.exe'))
        }
    }
    $c | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
}

function Find-Pj64 {
    $found = @(Get-Pj64Candidates)
    # prefer an official 3.0.x build
    $ranked = $found | Sort-Object { $v = (Get-Item $_).VersionInfo.FileVersion; if ($v -like '3.0*') { 0 } else { 1 } }
    if ($ranked) { return @($ranked)[0] }
    Add-Type -AssemblyName System.Windows.Forms
    $d = New-Object System.Windows.Forms.OpenFileDialog
    $d.Title = 'Where is Project64.exe?'
    $d.Filter = 'Project64|Project64*.exe'
    if ($d.ShowDialog() -eq 'OK') { return $d.FileName }
    return $null
}

$firstRun = -not $kit.ContainsKey('pj64')
$exe = Find-Pj64
if ($exe -and $firstRun -and -not $Pj64) {
    Say "Found Project64 at: $exe ($((Get-Item $exe).VersionInfo.FileVersion))" 'Cyan'
    $other = Read-Host 'Press Enter to use it, or paste the full path of the Project64.exe you play with'
    if ($other) { $exe = $other.Trim('"') }
}
if (-not $exe -or -not (Test-Path $exe)) { Fail 'Project64.exe was not found. Run again with -Pj64 "C:\path\to\Project64.exe".' }
$exe = (Resolve-Path $exe).Path
$pjDir = Split-Path $exe -Parent
$pjVersion = (Get-Item $exe).VersionInfo.FileVersion
$kit['pj64'] = $exe
Save-KitSettings
Say "Project64: $exe (version $pjVersion)" 'Cyan'
if ($pjVersion -notlike '3.0*') { Say 'This kit was written for Project64 3.0.x; other versions may not work.' 'Yellow' }

# ------------------------------------------------------------------ the watcher (compiled now)
$cs = Join-Path $KitDir 'MM64Watcher.cs'
if (-not ('MM64.Watcher' -as [type])) {
    try { Add-Type -Path $cs -ReferencedAssemblies 'System.Drawing', 'System.Core' }
    catch { Say "The watcher did not compile: $($_.Exception.Message)" 'Red'; $script:NoWatcher = $true }
}

if ($SelfTest) {
    Say ''
    Say 'Self-test' 'Cyan'
    Say ("  watcher compiled: " + [bool]('MM64.Watcher' -as [type]))
    Say ("  Scripts folder writable: " + (Test-Path (Join-Path $pjDir 'Scripts')))
    Say ("  Project64.cfg: " + (Test-Path (Join-Path $pjDir 'Config\Project64.cfg')))
    Say ("  free port: " + [MM64.Watcher]::FreePort())
    Read-Host 'Press Enter to close' | Out-Null
    exit 0
}

if (Get-Process -Name 'Project64*' -ErrorAction SilentlyContinue) {
    Say 'Project64 is open. Close it (the kit changes its settings before it starts).' 'Yellow'
    while (Get-Process -Name 'Project64*' -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 500 }
}

# ------------------------------------------------------------------ the ROM
function Pick-Rom {
    if ($Rom) { return (Resolve-Path $Rom).Path }
    $roms = Get-ChildItem -Path $Scratch -Recurse -Depth 2 -File -Include '*.z64', '*.n64', '*.v64' -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like 'Minigame Master 64*' -or $_.Name -like 'mm64*' } |
            Sort-Object LastWriteTime -Descending | Select-Object -First 6
    if (-not $roms) {
        Add-Type -AssemblyName System.Windows.Forms
        $d = New-Object System.Windows.Forms.OpenFileDialog
        $d.Title = 'Pick the Minigame Master 64 ROM'
        $d.InitialDirectory = $Scratch
        $d.Filter = 'N64 ROM|*.z64;*.n64;*.v64'
        if ($d.ShowDialog() -eq 'OK') { return $d.FileName }
        return $null
    }
    Say ''
    Say 'ROMs (newest first):'
    for ($i = 0; $i -lt $roms.Count; $i++) {
        Say ("  [{0}] {1}   ({2:yyyy-MM-dd HH:mm})" -f ($i + 1), ($roms[$i].FullName.Substring($Scratch.Length + 1)), $roms[$i].LastWriteTime)
    }
    Write-Host 'Starting [1] in 5 seconds. Press a number to pick another, or Enter to start now: ' -NoNewline
    $deadline = (Get-Date).AddSeconds(5)
    while ((Get-Date) -lt $deadline) {
        if ([Console]::KeyAvailable) {
            $k = [Console]::ReadKey($true)
            if ($k.Key -eq 'Enter') { break }
            $n = 0
            if ([int]::TryParse([string]$k.KeyChar, [ref]$n) -and $n -ge 1 -and $n -le $roms.Count) { Write-Host $n; return $roms[$n - 1].FullName }
        }
        Start-Sleep -Milliseconds 50
    }
    Write-Host ''
    return $roms[0].FullName
}

$RomPath = Pick-Rom
if (-not $RomPath) { Fail 'No ROM picked.' }
$romItem = Get-Item $RomPath
Say "ROM: $RomPath" 'Cyan'

# ------------------------------------------------------------------ run folder
$stamp = Get-Date -Format 'yyyy-MM-dd HHmm'
$romDir = $romItem.DirectoryName
if ($romDir.TrimEnd('\') -ne $Scratch.TrimEnd('\') -and $romDir.StartsWith($Scratch, [StringComparison]::OrdinalIgnoreCase)) {
    $RunDir = Join-Path $romDir "playtest $stamp"
} else {
    $RunDir = Join-Path (Join-Path $Scratch 'playtests') ("$stamp " + [IO.Path]::GetFileNameWithoutExtension($romItem.Name))
}
$n = 2; $base = $RunDir
while (Test-Path $RunDir) { $RunDir = "$base ($n)"; $n++ }
New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $RunDir 'pj64') -Force | Out-Null
Start-Transcript -Path (Join-Path $RunDir 'launcher.log') -Append | Out-Null
Say "Run folder: $RunDir" 'Cyan'

# ------------------------------------------------------------------ Project64 settings
$cfgPath = Join-Path $pjDir 'Config\Project64.cfg'
$changedLogging = @{}
function Read-Ini([string]$path) {
    if (-not (Test-Path $path)) { return ,(New-Object System.Collections.Generic.List[string]) }
    $text = $Latin1.GetString([IO.File]::ReadAllBytes($path))
    $list = New-Object System.Collections.Generic.List[string]
    foreach ($l in ($text -split "`r?`n")) { $list.Add($l) }
    while ($list.Count -gt 0 -and $list[$list.Count - 1] -eq '') { $list.RemoveAt($list.Count - 1) }
    return ,$list
}
function Write-Ini([string]$path, $lines) {
    New-Item -ItemType Directory -Path (Split-Path $path -Parent) -Force | Out-Null
    [IO.File]::WriteAllBytes($path, $Latin1.GetBytes(($lines -join "`r`n") + "`r`n"))
}
function Find-Section($lines, [string]$section) {
    for ($i = 0; $i -lt $lines.Count; $i++) {
        # the first line may carry a UTF-8 byte-order mark (read as Latin-1 characters)
        $l = $lines[$i].TrimStart([char]0xEF, [char]0xBB, [char]0xBF, [char]0xFEFF).Trim()
        if ($l -ieq "[$section]") { return $i }
    }
    return -1
}
function Get-IniValue($lines, [string]$section, [string]$key) {
    $s = Find-Section $lines $section
    if ($s -lt 0) { return $null }
    for ($i = $s + 1; $i -lt $lines.Count -and -not $lines[$i].StartsWith('['); $i++) {
        $eq = $lines[$i].IndexOf('=')
        if ($eq -gt 0 -and $lines[$i].Substring(0, $eq) -ieq $key) { return $lines[$i].Substring($eq + 1) }
    }
    return $null
}
function Set-IniValue($lines, [string]$section, [string]$key, [string]$value) {
    $s = Find-Section $lines $section
    if ($s -lt 0) { $lines.Add("[$section]"); $lines.Add("$key=$value"); return }
    $end = $s + 1
    for ($i = $s + 1; $i -lt $lines.Count -and -not $lines[$i].StartsWith('['); $i++) {
        $eq = $lines[$i].IndexOf('=')
        if ($eq -gt 0 -and $lines[$i].Substring(0, $eq) -ieq $key) { $lines[$i] = "$key=$value"; return }
        if ($lines[$i].Trim() -ne '') { $end = $i + 1 }
    }
    $lines.Insert($end, "$key=$value")
}

if (Test-Path $cfgPath) { Copy-Item $cfgPath (Join-Path $RunDir 'pj64\Project64.cfg.before') }
$ini = Read-Ini $cfgPath
Set-IniValue $ini 'Debugger' 'Debugger' '1'
# Project64's own log: flush every line, and a little more detail where errors come from
$wantLog = [ordered]@{ 'Log Auto Flush' = 1; 'Exception Handler' = 3; 'N64 System' = 3; 'Recompiler' = 4; 'GFX Plugin' = 4; 'Plugins' = 4 }
foreach ($k in $wantLog.Keys) {
    $old = Get-IniValue $ini 'Logging' $k
    $oldN = 0
    if ($old -ne $null) { [void][int]::TryParse($old, [ref]$oldN) }
    if ($old -eq $null -or $oldN -lt $wantLog[$k]) { $changedLogging[$k] = $old; Set-IniValue $ini 'Logging' $k ([string]$wantLog[$k]) }
}
# our ROM first in File > Recent ROM, so the watcher can open it with one menu command
$romCfg = $Latin1.GetString([Text.Encoding]::UTF8.GetBytes($RomPath))
$recent = New-Object System.Collections.Generic.List[string]
$recent.Add($romCfg)
for ($i = 0; $i -lt 20; $i++) {
    $v = Get-IniValue $ini 'Recent File' "Recent Rom $i"
    if ($v -and $v -ine $romCfg -and -not $recent.Contains($v)) { $recent.Add($v) }
}
$keep = 10
$cnt = Get-IniValue $ini 'Settings' 'Remembered Rom Files'
if ($cnt) { [void][int]::TryParse($cnt, [ref]$keep) }
if ($keep -lt 1) { $keep = 1 }
for ($i = 0; $i -lt [Math]::Min($keep, $recent.Count); $i++) { Set-IniValue $ini 'Recent File' "Recent Rom $i" $recent[$i] }
Write-Ini $cfgPath $ini
Say 'Project64 settings: debugger on, log flushing on, ROM first in the recent list.'

# ------------------------------------------------------------------ capture script into Project64\Scripts
$scriptsDir = Join-Path $pjDir 'Scripts'
$runCfg = Join-Path $scriptsDir 'mm64_run.json'
try {
    New-Item -ItemType Directory -Path $scriptsDir -Force | Out-Null
    Copy-Item (Join-Path $KitDir 'mm64_capture.js') (Join-Path $scriptsDir 'mm64_capture.js') -Force
} catch {
    Say "Cannot write to $scriptsDir ($($_.Exception.Message)). Asking Windows for permission once." 'Yellow'
    $src = Join-Path $KitDir 'mm64_capture.js'
    $cmd = "New-Item -ItemType Directory -Force -Path '$scriptsDir' | Out-Null; Copy-Item -Force '$src' '$scriptsDir'; " +
           "icacls '$scriptsDir' /grant `"$($env:USERNAME):(OI)(CI)M`" | Out-Null"
    Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $cmd
}

$port = 0; $token = ''
if (-not $script:NoWatcher) {
    $port = [MM64.Watcher]::FreePort()
    $token = -join ((1..12) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
}
$runInfo = [ordered]@{
    active = (-not $script:NoWatcher); run_dir = ($RunDir -replace '\\', '/'); port = $port; token = $token
    created = (Get-Date).ToString('o'); kit_version = $KitVersion
}
try { $runInfo | ConvertTo-Json | Set-Content -Path $runCfg -Encoding ASCII } catch { Say "Cannot write $runCfg" 'Yellow' }

# ------------------------------------------------------------------ run information
$sha1 = (Get-FileHash -Algorithm SHA1 -Path $RomPath).Hash.ToLower()
$info = [ordered]@{
    kit_version = $KitVersion; started = (Get-Date).ToString('o'); rom = $RomPath; rom_sha1 = $sha1
    rom_size = $romItem.Length; project64 = $exe; project64_version = $pjVersion; computer = $env:COMPUTERNAME
}
$info | ConvertTo-Json | Set-Content -Path (Join-Path $RunDir 'run.json') -Encoding UTF8
Say "ROM SHA-1: $sha1"

# ------------------------------------------------------------------ go
$saveDirs = @((Join-Path $pjDir 'Save'))
foreach ($l in $ini) { if ($l -match '^[^=]*Instant ?Save[^=]*=(.+)$' -and (Test-Path $Matches[1] -ErrorAction SilentlyContinue)) { $saveDirs += $Matches[1] } }

$t0 = Get-Date
if ($NoAutoStart -or $script:NoWatcher) {
    $proc = Start-Process -FilePath $exe -WorkingDirectory $pjDir -ArgumentList ('"' + $RomPath + '"') -PassThru
} else {
    $proc = Start-Process -FilePath $exe -WorkingDirectory $pjDir -PassThru
}

$exitCode = $null
if ($script:NoWatcher) {
    Say 'Running without the watcher: in Project64 use Debugger > Scripts..., double-click mm64_capture.js.' 'Yellow'
    $proc.WaitForExit()
    $exitCode = $proc.ExitCode
} else {
    $o = New-Object MM64.WatcherOptions
    $o.RunDir = $RunDir; $o.Pj64Exe = $exe; $o.Pj64Dir = $pjDir; $o.RomPath = $RomPath
    $o.SaveDirs = [string[]]$saveDirs; $o.Port = $port; $o.Token = $token
    $o.AutoStart = -not $NoAutoStart; $o.AudioRing = -not $NoSound; $o.FullDumps = -not $NoFullDumps
    $o.SavestateSeconds = $SavestateSeconds
    $w = New-Object MM64.Watcher($o)
    try { $exitCode = $w.Run($proc.Id) }
    catch { Say "Watcher stopped: $($_.Exception.ToString())" 'Red'; $proc.WaitForExit(); $exitCode = $proc.ExitCode }
}

# ------------------------------------------------------------------ after Project64 closed
try { $runInfo.active = $false; $runInfo | ConvertTo-Json | Set-Content -Path $runCfg -Encoding ASCII } catch {}

# put back the log levels we raised (the debugger stays on: the kit needs it)
if ($changedLogging.Count -gt 0 -and (Test-Path $cfgPath)) {
    Copy-Item $cfgPath (Join-Path $RunDir 'pj64\Project64.cfg.after')
    $ini2 = Read-Ini $cfgPath
    foreach ($k in $changedLogging.Keys) {
        $old = $changedLogging[$k]
        if ($old -ne $null) { Set-IniValue $ini2 'Logging' $k $old }
    }
    Write-Ini $cfgPath $ini2
} elseif (Test-Path $cfgPath) { Copy-Item $cfgPath (Join-Path $RunDir 'pj64\Project64.cfg.after') }

$pjOut = Join-Path $RunDir 'pj64'
Get-ChildItem (Join-Path $pjDir 'Logs') -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -ge $t0.AddMinutes(-1) } |
    ForEach-Object { Copy-Item $_.FullName $pjOut -ErrorAction SilentlyContinue }
Get-ChildItem (Join-Path $pjDir 'Config\*') -File -Include '*.ini', '*.cfg' -ErrorAction SilentlyContinue |
    Where-Object { $_.Length -lt 2MB -and $_.Name -ne 'Project64.cfg' } | ForEach-Object { Copy-Item $_.FullName $pjOut -ErrorAction SilentlyContinue }

$sys = New-Object System.Text.StringBuilder
try {
    $os = Get-CimInstance Win32_OperatingSystem
    [void]$sys.AppendLine("Windows: $($os.Caption) $($os.Version) build $($os.BuildNumber), $([Math]::Round($os.TotalVisibleMemorySize / 1MB, 1)) GB RAM")
    Get-CimInstance Win32_Processor | ForEach-Object { [void]$sys.AppendLine("CPU: $($_.Name)") }
    Get-CimInstance Win32_VideoController | ForEach-Object { [void]$sys.AppendLine("GPU: $($_.Name), driver $($_.DriverVersion), $($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution) @ $($_.CurrentRefreshRate) Hz") }
    Get-CimInstance Win32_SoundDevice | ForEach-Object { [void]$sys.AppendLine("Sound: $($_.Name)") }
} catch { [void]$sys.AppendLine("system query failed: $($_.Exception.Message)") }
[void]$sys.AppendLine("Project64: $exe $pjVersion")
Get-ChildItem (Join-Path $pjDir 'Plugin') -Recurse -Filter '*.dll' -ErrorAction SilentlyContinue | ForEach-Object {
    [void]$sys.AppendLine("Plugin: $($_.FullName.Substring($pjDir.Length + 1)) $($_.VersionInfo.FileVersion) $($_.VersionInfo.FileDescription)")
}
[void]$sys.AppendLine("Project64 exit code: $exitCode")
Set-Content -Path (Join-Path $RunDir 'system.txt') -Value $sys.ToString() -Encoding UTF8

Say ''
Say 'Playtest finished. Everything is in:' 'Green'
Say "  $RunDir" 'Green'
if (Test-Path (Join-Path $RunDir 'summary.md')) { Get-Content (Join-Path $RunDir 'summary.md') | ForEach-Object { Say "  $_" } }
Stop-Transcript | Out-Null

if (-not $kit.ContainsKey('shortcut_asked')) {
    $kit['shortcut_asked'] = $true; Save-KitSettings
    $a = Read-Host 'Put a "MM64 Playtest" shortcut on your desktop? (y/N)'
    if ($a -match '^[yY]') {
        $ws = New-Object -ComObject WScript.Shell
        $lnk = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'MM64 Playtest.lnk'))
        $lnk.TargetPath = Join-Path $KitDir 'Start MM64 Playtest.cmd'
        $lnk.WorkingDirectory = $KitDir
        $lnk.Save()
    }
}
Read-Host 'Press Enter to close' | Out-Null
