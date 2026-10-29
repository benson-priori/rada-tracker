$capabilitiesPath = Join-Path (Get-Location).Path "features"

if (-not (Test-Path -LiteralPath $capabilitiesPath -PathType Container)) {
    throw "Run this script from the frontend directory containing features."
}

$utf8 = [System.Text.UTF8Encoding]::new($false)

function New-FileIfMissing {
    param(
        [string]$Path,
        [string]$Content
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        [System.IO.File]::WriteAllText($Path, $Content, $utf8)
    }
}

$rules = @'
## Ownership

Describe what this capability owns, its public operations, and required ports.

## Dependency rules

- domain/: its own domain code; no framework, storage, or network dependencies.
- application/: its domain, its ports, and approved shared interfaces.
- application/ports/: interfaces required by application use cases.
- infrastructure/: implementations of ports using approved shared infrastructure.
- tests/: workflow and adapter verification.
- src/index.ts: the only public entry point.

Do not import other features or their internal files.
Connect features through ports in the host application's composition layer.
Keep screens and platform-specific presentation in the host applications.
The API owns authoritative authorization and business-state transitions.
'@

Get-ChildItem -LiteralPath $capabilitiesPath -Directory | ForEach-Object {
    $capability = $_

    foreach ($relativePath in @(
        "src/domain"
        "src/application/ports"
        "src/infrastructure"
        "tests"
    )) {
        $directory = Join-Path $capability.FullName $relativePath

        if (-not (Test-Path -LiteralPath $directory)) {
            New-Item -ItemType Directory -Path $directory | Out-Null
        }

        # Preserve empty directories in Git.
        New-FileIfMissing `
            -Path (Join-Path $directory ".gitkeep") `
            -Content ""
    }

    New-FileIfMissing `
        -Path (Join-Path $capability.FullName "src/index.ts") `
        -Content "export {};`n"

    New-FileIfMissing `
        -Path (Join-Path $capability.FullName "README.md") `
        -Content ("# " + $capability.Name + "`n`n" + $rules + "`n")

    $manifest = [ordered]@{
        name    = "@rada/$($capability.Name)"
        version = "0.1.0"
        private = $true
        type    = "module"
        exports = [ordered]@{
            "." = "./src/index.ts"
        }
    }

    New-FileIfMissing `
        -Path (Join-Path $capability.FullName "package.json") `
        -Content (($manifest | ConvertTo-Json -Depth 5) + "`n")

    Write-Host "Prepared: $($capability.Name)"
}