# Compiles the radio firmware. It only builds: nothing here talks to a board.
#
#   .\scripts\build.ps1                 for boards connected through the S3's own USB port
#   .\scripts\build.ps1 -Link uart      for boards that only have a USB-serial chip
#   .\scripts\build.ps1 -Link sc01      for a WT32-SC01 Plus, a board with its own touchscreen (untested)
#   .\scripts\build.ps1 -Link sc01-test the same, but only for the emulator, over UART0: not kept in the project
#   .\scripts\build.ps1 -Link c6        for an ESP32-C6 with 2.4 GHz and Bluetooth tags (untested)
#
# ESP-IDF cannot build in a path with spaces, so the source is copied to $EspRoot\work first.
param(
    [ValidateSet('usb', 'uart', 'c6', 'sc01', 'sc01-test')] [string]$Link = 'usb',
    [string]$EspRoot = "$env:USERPROFILE\esp",
    [string]$Python = "$env:USERPROFILE\AppData\Local\Programs\Python\Python313"
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$work = "$EspRoot\work\$Link"

# Only for this process; the system PATH is not changed
$env:IDF_PATH = "$EspRoot\esp-idf-v5.5.5"
$env:IDF_TOOLS_PATH = "$EspRoot\tools"
Remove-Item Env:MSYSTEM -ErrorAction SilentlyContinue
$env:PATH = "$Python;$env:PATH"
. "$env:IDF_PATH\export.ps1" | Out-Null

New-Item -ItemType Directory -Force $work | Out-Null
robocopy "$project\firmware" $work /MIR /XD build /XF sdkconfig /NJH /NJS /NDL /NFL | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the source failed ($LASTEXITCODE)" }
# A stale sdkconfig would hide changes to the defaults
Remove-Item "$work\sdkconfig" -ErrorAction SilentlyContinue

$defaults = 'sdkconfig.defaults'
if ($Link -eq 'uart') { $defaults += ';sdkconfig.uart' }
if ($Link -like 'sc01*') { $defaults += ';sdkconfig.sc01' }
if ($Link -eq 'sc01-test') { $defaults += ';sdkconfig.uart' }
if ($Link -eq 'c6') { $defaults = 'sdkconfig.c6' }
$name = if ($Link -in 'c6', 'sc01') { "oepl_usb_radio_$($Link)_untested.bin" } else { "oepl_usb_radio_$Link.bin" }

$ErrorActionPreference = 'Continue'
Push-Location $work
try {
    idf.py "-DSDKCONFIG_DEFAULTS=$defaults" build
    if ($LASTEXITCODE -ne 0) { Write-Output 'BUILD FAILED'; exit 1 }
    idf.py merge-bin -o $name
    if ($LASTEXITCODE -ne 0) { Write-Output 'MERGE FAILED'; exit 1 }
} finally { Pop-Location }

if ($Link -eq 'sc01-test') { Write-Output "BUILD OK: $work\build\$name"; exit 0 }

$out = "$project\firmware-bin"
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item "$work\build\$name" $out -Force
# Without the start of the flash, for updates over the cable. In www, as servers up to 1.6.0 only fetch files from there
$own = "$project\host\www\firmware"
New-Item -ItemType Directory -Force $own | Out-Null
Copy-Item "$work\build\oepl_usb_radio.bin" "$own\$Link.bin" -Force
Write-Output "BUILD OK: $out\$name"
