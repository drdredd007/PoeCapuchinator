# Executed by the Windows PowerShell process after verifying a GitHub release.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$target = $env:POE_VIEW_TARGET
$stage = $env:POE_VIEW_STAGE
$pending = Join-Path $stage 'new.exe'
$backup = Join-Path $stage 'previous.exe'
$announced = $false
$swapped = $false
$oldExited = $false
$keepBackup = $false
$ownsLock = $false

function Start-Editor {
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $target
    $start.WorkingDirectory = [IO.Path]::GetDirectoryName($target)
    $start.UseShellExecute = $false
    return [Diagnostics.Process]::Start($start)
}

function Get-Digest($path) {
    $stream = [IO.File]::OpenRead($path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
    finally { $sha.Dispose(); $stream.Dispose() }
}

function Move-VerifiedFile($source, $destination) {
    # Windows releases the one-file bootloader shortly after its GUI exits.
    for ($i = 0; $i -lt 100; $i++) {
        if ([PoeView.FileMove]::MoveFileEx($source, $destination, 9)) { return }
        $err = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        if ($err -notin 5, 32, 33) { break }
        Start-Sleep -Milliseconds 200
    }
    throw [ComponentModel.Win32Exception]::new($err)
}

try {
    Add-Type -Namespace PoeView -Name FileMove -MemberDefinition '
        [System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet=System.Runtime.InteropServices.CharSet.Unicode, SetLastError=true)]
        public static extern bool MoveFileEx(string source, string destination, uint flags);'
    $original = [Diagnostics.Process]::GetProcessById([int]$env:POE_VIEW_PID)
    $null = $original.Handle
    $pathBytes = [Text.Encoding]::UTF8.GetBytes([IO.Path]::GetFullPath($target).ToUpperInvariant())
    $key = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($pathBytes)).Replace('-','')
    $mutex = [Threading.Mutex]::new($false,"Local\PoE2ViewInstall-$key")
    try { $ownsLock = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $ownsLock = $true }
    if (!$ownsLock) { throw 'Another update is already running.' }
    if ((Get-Digest $pending) -ne $env:POE_VIEW_SHA) {
        throw 'The downloaded executable changed before installation.'
    }
    [IO.File]::Copy($target,$backup,$false)
    $priorHash = Get-Digest $backup
    $eventName = 'Local\PoE2ViewReady-' + [Guid]::NewGuid().ToString('N')
    $ready = [Threading.EventWaitHandle]::new($false,[Threading.EventResetMode]::ManualReset,$eventName)
    [Console]::WriteLine('READY')
    [Console]::Out.Flush()
    $announced = $true
    if (!$original.WaitForExit(60000)) { throw 'The previous editor is still running.' }
    $oldExited = $true
    if ((Get-Digest $target) -ne $priorHash) {
        $oldExited = $false
        throw 'The installed executable changed during the update.'
    }
    Move-VerifiedFile $pending $target
    $swapped = $true
    $env:POE_VIEW_READY = $eventName
    $next = Start-Editor
    $deadline = [DateTime]::UtcNow.AddMinutes(2)
    while (!$ready.WaitOne(250)) {
        if ($next.HasExited) { throw 'The updated editor closed before opening its window.' }
        if ([DateTime]::UtcNow -gt $deadline) {
            $keepBackup = $true
            throw "Could not confirm startup. The previous executable is at $backup"
        }
    }
} catch {
    $reason = $_.Exception.Message
    if (!$announced) {
        [Console]::WriteLine($reason)
    } else {
        $env:POE_VIEW_READY = $null
        try {
            if ($swapped -and !$keepBackup) { Move-VerifiedFile $backup $target }
            if ($oldExited -and !$keepBackup) { $null = Start-Editor }
        } catch {
            $keepBackup = $true
            $reason += " Restore the previous executable from $backup"
        }
        Add-Type -AssemblyName System.Windows.Forms
        [void][Windows.Forms.MessageBox]::Show($reason,'PoE 2 View update')
    }
} finally {
    if ($ready) { $ready.Dispose() }
    if ($ownsLock) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
    if ($announced -and !$keepBackup) {
        foreach ($file in $pending,$backup) { if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) } }
        [IO.Directory]::Delete($stage)
    }
}
