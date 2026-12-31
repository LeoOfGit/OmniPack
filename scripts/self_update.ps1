param(
    [Parameter(Mandatory = $true)]
    [string]$TaskPath
)

$ErrorActionPreference = "Stop"
$task = Get-Content -LiteralPath $TaskPath -Raw | ConvertFrom-Json
$logPath = Join-Path $env:TEMP ("OmniPack-self-update-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))

function Write-UpdateLog([string]$Message) {
    Add-Content -LiteralPath $logPath -Value ("[{0}] {1}" -f (Get-Date -Format "s"), $Message)
}

function Quote-CommandLineArgument([string]$Value) {
    $builder = New-Object System.Text.StringBuilder
    [void]$builder.Append('"')
    $slashes = 0
    foreach ($character in $Value.ToCharArray()) {
        if ($character -eq [char]'\') {
            $slashes++
        } elseif ($character -eq [char]'"') {
            [void]$builder.Append(('\' * (2 * $slashes + 1)))
            [void]$builder.Append('"')
            $slashes = 0
        } else {
            [void]$builder.Append(('\' * $slashes))
            [void]$builder.Append($character)
            $slashes = 0
        }
    }
    [void]$builder.Append(('\' * (2 * $slashes)))
    [void]$builder.Append('"')
    return $builder.ToString()
}

try {
    Write-UpdateLog "Waiting for OmniPack process $($task.parent_pid) to exit."
    $parent = Get-Process -Id ([int]$task.parent_pid) -ErrorAction SilentlyContinue
    if ($parent) {
        $parent.WaitForExit()
    }

    foreach ($step in $task.commands) {
        $argv = @($step.argv)
        if ($argv.Count -eq 0 -or [string]::IsNullOrWhiteSpace([string]$argv[0])) {
            throw "An update command is empty."
        }
        Write-UpdateLog "Running update command."
        $arguments = @(
            $argv | Select-Object -Skip 1 | ForEach-Object {
                Quote-CommandLineArgument ([string]$_)
            }
        ) -join " "
        $stdoutPath = Join-Path $env:TEMP ("OmniPack-update-stdout-{0}.tmp" -f [guid]::NewGuid().ToString("N"))
        $stderrPath = Join-Path $env:TEMP ("OmniPack-update-stderr-{0}.tmp" -f [guid]::NewGuid().ToString("N"))
        try {
            $process = Start-Process `
                -FilePath ([string]$argv[0]) `
                -ArgumentList $arguments `
                -WorkingDirectory $task.working_directory `
                -NoNewWindow `
                -Wait `
                -PassThru `
                -RedirectStandardOutput $stdoutPath `
                -RedirectStandardError $stderrPath

            foreach ($outputPath in @($stdoutPath, $stderrPath)) {
                if (Test-Path -LiteralPath $outputPath) {
                    Get-Content -LiteralPath $outputPath | Add-Content -LiteralPath $logPath
                }
            }
            $exitCode = $process.ExitCode
        } finally {
            Remove-Item -LiteralPath $stdoutPath, $stderrPath -Force -ErrorAction SilentlyContinue
        }

        if ($exitCode -ne 0 -and -not $step.continue_on_error) {
            throw "An update command failed with exit code $exitCode. See the log for details."
        }
        if ($exitCode -ne 0) {
            Write-UpdateLog "An optional update command failed with exit code $exitCode; continuing."
        }
    }

    Write-UpdateLog "Update completed."
    $restart = @($task.relaunch_command)
    if ($restart.Count -eq 0) {
        throw "The OmniPack restart command is empty."
    }
    $restartArguments = @(
        $restart | Select-Object -Skip 1 | ForEach-Object { Quote-CommandLineArgument ([string]$_) }
    ) -join " "
    Start-Process -FilePath $restart[0] -ArgumentList $restartArguments -WorkingDirectory $task.working_directory
} catch {
    Write-UpdateLog ("Update failed: " + $_.Exception.Message)
    try {
        $shell = New-Object -ComObject WScript.Shell
        [void]$shell.Popup(
            ("OmniPack update failed.`n`n{0}`n`nLog: {1}" -f $_.Exception.Message, $logPath),
            0,
            "OmniPack update failed",
            0x10
        )
    } catch {
        Write-UpdateLog ("Could not display the update error: " + $_.Exception.Message)
    }
} finally {
    Remove-Item -LiteralPath $TaskPath -Force -ErrorAction SilentlyContinue
}
