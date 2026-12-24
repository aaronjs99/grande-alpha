param(
    [Parameter(Position = 0)]
    [ValidateSet('setup', 'verify', 'build', 'release', 'doctor', 'install', 'run', 'cli', 'help')]
    [string]$Task = 'help',
    [switch]$Packaged,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$TaskArgs
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$WindowsTools = Join-Path $ProjectRoot 'scripts\windows'
. (Join-Path $WindowsTools 'runtime.ps1')

function Invoke-Python([string[]]$Arguments) {
    $PythonExe = Get-GrandeAlphaPython $ProjectRoot
    & $PythonExe @Arguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

function Remove-GeneratedPackageMetadata {
    $MetadataDir = Join-Path $ProjectRoot 'grande_alpha.egg-info'
    if (-not (Test-Path -LiteralPath $MetadataDir -PathType Container)) { return }
    $MetadataItem = Get-Item -LiteralPath $MetadataDir -Force
    if ($MetadataItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        Write-Warning "Leaving linked metadata directory intact: $MetadataDir"
        return
    }

    $ExpectedFiles = @(
        'PKG-INFO', 'SOURCES.txt', 'dependency_links.txt',
        'entry_points.txt', 'requires.txt', 'top_level.txt'
    )
    $Entries = @(Get-ChildItem -LiteralPath $MetadataDir -Force)
    if (@($Entries | Where-Object { $_.PSIsContainer -or $_.Name -notin $ExpectedFiles }).Count -gt 0) {
        Write-Warning "Leaving $MetadataDir intact because it contains unexpected files."
        return
    }
    foreach ($Entry in $Entries) { Remove-Item -LiteralPath $Entry.FullName -Force }
    Remove-Item -LiteralPath $MetadataDir
}

# $TaskArgs holds plain text, and splatting an array binds '-Full' as a positional value. Declaring
# the options above would instead swallow 'cli broker inspect --full', so bind them by name here.
function Get-TaskOptions([string[]]$Switches = @(), [string[]]$Values = @()) {
    $Options = @{}
    $Given = @($TaskArgs | Where-Object { $null -ne $_ })
    for ($Index = 0; $Index -lt $Given.Count; $Index++) {
        $Argument = $Given[$Index]
        $Name = $Argument.TrimStart('-').TrimEnd(':')
        if ($Argument.StartsWith('-') -and $Name -in $Switches) {
            $Options[$Name] = $true
        } elseif ($Argument.StartsWith('-') -and $Name -in $Values) {
            $Index++
            if ($Index -ge $Given.Count -or $Given[$Index].StartsWith('-')) { throw "Option -$Name needs a value." }
            $Options[$Name] = $Given[$Index]
        } else {
            $Known = @($Switches + $Values | ForEach-Object { "-$_" }) -join ', '
            if (-not $Known) { $Known = 'none' }
            throw "Unknown $Task option: $Argument. Options: $Known."
        }
    }
    return $Options
}

switch ($Task) {
    'setup' {
        $PythonExe = Get-GrandeAlphaPython $ProjectRoot
        try {
            & $PythonExe -m pip install --user -e "${ProjectRoot}[desktop,dev]"
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            Remove-GeneratedPackageMetadata
        }
        Write-Host 'Setup complete.' -ForegroundColor Green
        Write-Host "Python: $PythonExe" -ForegroundColor Green
    }
    'verify' {
        Invoke-Python -Arguments @('-m', 'ruff', 'check', 'scripts', 'tools')
        Invoke-Python -Arguments @('-m', 'compileall', '-q', 'scripts', 'tools')
        Invoke-Python -Arguments @('tools/verify.py')
        Write-Host 'Verification passed.' -ForegroundColor Green
    }
    'build' {
        $Options = Get-TaskOptions -Switches 'PreparedEnvironment' -Values 'PythonExecutable'
        & (Join-Path $WindowsTools 'build.ps1') @Options
        exit $LASTEXITCODE
    }
    'release' {
        $Options = Get-TaskOptions
        & (Join-Path $WindowsTools 'release.ps1') @Options
        exit $LASTEXITCODE
    }
    'doctor' {
        $Options = Get-TaskOptions -Switches 'Full', 'Broker'
        & (Join-Path $WindowsTools 'doctor.ps1') @Options
        exit $LASTEXITCODE
    }
    'install' {
        $Options = Get-TaskOptions
        & (Join-Path $WindowsTools 'install.ps1') -Packaged:$Packaged @Options
        exit $LASTEXITCODE
    }
    'run' {
        $PythonExe = Get-GrandeAlphaPython $ProjectRoot
        & $PythonExe -c 'import grande_alpha.app'
        if ($LASTEXITCODE -ne 0) { throw 'App dependencies are missing. Run .\grande.ps1 setup first.' }
        $PythonExe = Get-GrandeAlphaPython $ProjectRoot -Windowed
        Start-Process -FilePath $PythonExe -ArgumentList '-m', 'grande_alpha.app' -WorkingDirectory $ProjectRoot
    }
    'cli' { Invoke-Python -Arguments (@('-m', 'grande_alpha.cli') + $TaskArgs) }
    'help' {
        Write-Host 'Usage: .\grande.ps1 <setup|verify|build|release|doctor|install|run|cli> [arguments]'
        Write-Host 'Use .\grande.ps1 cli --help for product commands.'
        Write-Host 'Use .\grande.ps1 build [-PythonExecutable <path>] to package with a chosen Python.'
        Write-Host 'Use .\grande.ps1 install [-Packaged] to add shortcuts, with -Packaged to the built executable.'
        Write-Host 'Use .\grande.ps1 doctor [-Full] [-Broker] to add local verification or a read-only broker check.'
    }
}
