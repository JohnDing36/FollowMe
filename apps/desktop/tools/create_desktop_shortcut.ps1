[CmdletBinding()]
param(
    [string]$RepoRoot = "",
    [string]$ShortcutName = ""
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\..\.."))
} else {
    $RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)
}

if ([string]::IsNullOrWhiteSpace($ShortcutName)) {
    # "FollowMe AI 工作台.lnk"
    $ShortcutName = "FollowMe AI " + [char]0x5DE5 + [char]0x4F5C + [char]0x53F0 + ".lnk"
}

$TargetPath = Join-Path $RepoRoot "Start-FollowMe.cmd"
$WorkingDirectory = $RepoRoot
$IconFilePath = Join-Path $RepoRoot "apps\desktop\assets\followme.ico"
$ExpectedIconLocation = "$IconFilePath,0"
$Description = "FollowMe - Desktop Work Partner (Start-FollowMe.cmd)"

if (-not (Test-Path -LiteralPath $TargetPath -PathType Leaf)) {
    throw "Expected launch target not found: $TargetPath"
}
if (-not (Test-Path -LiteralPath $IconFilePath -PathType Leaf)) {
    throw "Expected icon file not found: $IconFilePath"
}

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if ([string]::IsNullOrWhiteSpace($DesktopDir) -or -not (Test-Path -LiteralPath $DesktopDir -PathType Container)) {
    throw "Unable to resolve Desktop directory: '$DesktopDir'"
}

$ShortcutPath = Join-Path $DesktopDir $ShortcutName

$WshShell = $null
$Shortcut = $null
$VerifyShortcut = $null

try {
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $TargetPath
    $Shortcut.WorkingDirectory = $WorkingDirectory
    $Shortcut.IconLocation = $ExpectedIconLocation
    $Shortcut.Description = $Description
    $Shortcut.Save()

    if (-not (Test-Path -LiteralPath $ShortcutPath -PathType Leaf)) {
        throw "Shortcut file was not created at: $ShortcutPath"
    }

    # Read back and assert every shortcut property
    $VerifyShortcut = $WshShell.CreateShortcut($ShortcutPath)
    $ActualTarget = [string]$VerifyShortcut.TargetPath
    $ActualWorkingDir = [string]$VerifyShortcut.WorkingDirectory
    $ActualIcon = [string]$VerifyShortcut.IconLocation

    if ($ActualTarget.TrimEnd('\') -ine $TargetPath.TrimEnd('\')) {
        throw "TargetPath mismatch: expected '$TargetPath', got '$ActualTarget'"
    }
    if ($ActualWorkingDir.TrimEnd('\') -ine $WorkingDirectory.TrimEnd('\')) {
        throw "WorkingDirectory mismatch: expected '$WorkingDirectory', got '$ActualWorkingDir'"
    }
    if ($ActualIcon -ine $ExpectedIconLocation) {
        throw "IconLocation mismatch: expected '$ExpectedIconLocation', got '$ActualIcon'"
    }

    Write-Output "Verified desktop shortcut: $ShortcutPath"
    Write-Output "  TargetPath       = $ActualTarget"
    Write-Output "  WorkingDirectory = $ActualWorkingDir"
    Write-Output "  IconLocation     = $ActualIcon"
    exit 0
}
finally {
    if ($null -ne $VerifyShortcut) { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($VerifyShortcut) }
    if ($null -ne $Shortcut) { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($Shortcut) }
    if ($null -ne $WshShell) { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($WshShell) }
}
