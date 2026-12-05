<#
ACXi Windows setup. SPDX-License-Identifier: MPL-2.0

Builds ACXi from the player's own IPA using only the tools shipped in this
package, then stages a playable folder under source\local\player.
Package layout (this script sits at its root):
  setup.ps1, Setup-ACXi.bat, Play-ACXi.bat, README.txt
  source\        this repository
  tools-bundle\  python, llvm-mingw, rust, cargo-home, cmake, ninja, angle
Runs on Windows PowerShell 5.1: keep this file ASCII and avoid PowerShell 7 syntax.
#>
param([string]$IpaPath)
$ErrorActionPreference = 'Stop'
$packageRoot = $PSScriptRoot
$logPath = Join-Path $packageRoot 'setup-log.txt'
$subst = Join-Path $env:SystemRoot 'System32\subst.exe'
$cmd = Join-Path $env:SystemRoot 'System32\cmd.exe'
$mappedDrive = $null
$log = $null

function Write-Log([string]$Text, [string]$Color = '') {
    if ($Color) { Write-Host $Text -ForegroundColor $Color } else { Write-Host $Text }
    if ($log) { $log.WriteLine($Text); $log.Flush() }
}

# Runs one command line through cmd so stderr is merged into stdout as plain
# text. PowerShell 5.1 would otherwise turn native stderr into error records,
# which stop the script under ErrorActionPreference Stop. Every line is shown
# and logged. The command line must not need quoting: callers use only paths
# on the short mapped drive and pass anything else through the environment.
function Invoke-Logged([string]$CommandLine) {
    & $cmd /d /c "$CommandLine 2>&1" | ForEach-Object { Write-Host $_; $log.WriteLine($_) }
    $code = $LASTEXITCODE
    $log.Flush()
    return $code
}

try {
    $log = New-Object IO.StreamWriter($logPath, $false, (New-Object Text.UTF8Encoding $false))
    Write-Log "ACXi setup started $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    Write-Log "Windows $([Environment]::OSVersion.Version), PowerShell $($PSVersionTable.PSVersion)"
    if (-not [Environment]::Is64BitOperatingSystem) { throw '64-bit Windows is required.' }

    # A ZIP opened in Explorer without extracting runs from a temporary copy
    # that holds only this script, so check the whole layout first.
    $required = @('source\build.ps1', 'source\tools\stage_local.py', 'tools-bundle\python\python.exe',
                  'tools-bundle\llvm-mingw\bin', 'tools-bundle\rust\bin\cargo.exe', 'tools-bundle\cargo-home',
                  'tools-bundle\cmake\bin', 'tools-bundle\ninja\ninja.exe', 'tools-bundle\angle\libGLESv2.dll')
    foreach ($item in $required) {
        if (-not (Test-Path -LiteralPath (Join-Path $packageRoot $item))) {
            throw "Missing $item. Extract the entire ZIP to a normal folder first, then run Setup-ACXi.bat from that folder."
        }
    }

    try {
        $drive = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($packageRoot))
        $freeGb = $drive.AvailableFreeSpace / 1GB
        Write-Log ('Free space on {0}: {1:N1} GB' -f $drive.Name, $freeGb)
        if ($freeGb -lt 5) { Write-Log 'Warning: less than 5 GB free. The build may run out of space.' 'Yellow' }
    } catch { }

    if (-not $IpaPath) {
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'Select your Ace Combat Xi 1.1.3 IPA'
        $dialog.Filter = 'IPA files (*.ipa)|*.ipa|All files (*.*)|*.*'
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Write-Log 'No IPA selected.'; exit 0 }
        $IpaPath = $dialog.FileName
    }
    if (-not (Test-Path -LiteralPath $IpaPath -PathType Leaf)) { throw "IPA not found: $IpaPath" }
    $IpaPath = (Resolve-Path -LiteralPath $IpaPath).ProviderPath
    $stream = [IO.File]::OpenRead($IpaPath)
    try { $magic = New-Object byte[] 4; $read = $stream.Read($magic, 0, 4) } finally { $stream.Dispose() }
    if ($read -ne 4 -or $magic[0] -ne 0x50 -or $magic[1] -ne 0x4B) {
        throw "That file is not an IPA (an IPA is a ZIP archive): $IpaPath"
    }
    # The build checks the game executable inside against the supported 1.1.3 hash.
    Write-Log "IPA: $IpaPath"

    # A short drive letter keeps CMake and Ninja under the Windows path limit.
    foreach ($letter in [char[]]'ZYXWVUTSRQPONMLKJIHGFED') {
        $candidate = "${letter}:"
        if (-not (Test-Path "$candidate\")) {
            & $subst $candidate $packageRoot
            if ($LASTEXITCODE -eq 0) { $mappedDrive = $candidate; break }
        }
    }
    if (-not $mappedDrive) { throw 'Could not map a temporary drive letter for the build (all of D: to Z: are in use).' }
    $root = "$mappedDrive\"
    $tools = Join-Path $root 'tools-bundle'
    $python = Join-Path $tools 'python\python.exe'
    $llvm = Join-Path $tools 'llvm-mingw'
    $rustBin = Join-Path $tools 'rust\bin'
    Write-Log "Temporary build drive: $mappedDrive"

    # Use only the bundled tools. Settings left over from another Rust, C or
    # Python setup on this PC can change or break the build.
    foreach ($name in @('RUSTUP_TOOLCHAIN', 'RUSTC', 'RUSTC_WRAPPER', 'RUSTFLAGS', 'CARGO_ENCODED_RUSTFLAGS',
                        'CARGO_BUILD_TARGET', 'CARGO_BUILD_RUSTFLAGS', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS',
                        'PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP', 'ACXI_LLVM_MINGW')) {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
    $env:PATH = "$rustBin;$(Join-Path $tools 'cmake\bin');$(Join-Path $tools 'ninja');$env:PATH"
    $env:CARGO_HOME = Join-Path $root 'source\local\cargo-home'
    if (-not (Test-Path -LiteralPath $env:CARGO_HOME)) {
        New-Item -ItemType Directory -Force (Split-Path $env:CARGO_HOME) | Out-Null
        Copy-Item -LiteralPath (Join-Path $tools 'cargo-home') -Destination $env:CARGO_HOME -Recurse
    }
    $env:PYTHONUNBUFFERED = '1'
    $env:ACXI_SETUP_IPA = $IpaPath

    $started = Get-Date
    Write-Log ''
    Write-Log 'Building ACXi from your IPA. This can take a long time, especially on older PCs.' 'Cyan'
    Write-Log 'The window may be quiet for several minutes during compilation. Please leave it open.' 'Cyan'
    $build = "powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command $root" + 'source\build.ps1 -IpaPath $env:ACXI_SETUP_IPA' +
             " -LlvmMingwRoot $llvm -Python $python -Cargo $(Join-Path $rustBin 'cargo.exe') -Offline"
    if ((Invoke-Logged $build) -ne 0) { throw 'Build failed. See the messages above.' }

    Write-Log ''
    Write-Log 'Preparing the playable folder.' 'Cyan'
    $stage = "$python -I $(Join-Path $root 'source\tools\stage_local.py') --compiler $llvm --angle $(Join-Path $tools 'angle')"
    if ((Invoke-Logged $stage) -ne 0) { throw 'Preparing the playable folder failed. See the messages above.' }

    Write-Log ''
    Write-Log ('Ready! Setup took {0:N0} minutes. Double-click Play-ACXi.bat to play.' -f ((Get-Date) - $started).TotalMinutes) 'Green'
} catch {
    Write-Log ''
    Write-Log "Setup failed: $($_.Exception.Message)" 'Red'
    Write-Log "A full log was saved to $logPath. Include it when you report a problem." 'Yellow'
    exit 1
} finally {
    if ($mappedDrive) { & $subst $mappedDrive /D | Out-Null }
    if ($log) { $log.Dispose() }
}
