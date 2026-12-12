[CmdletBinding()]
param(
    [string]$ResourceGroupName = 'rg-databricks-self-healing-test',

    [string]$Location = 'centralindia',

    [string]$AppServicePlanName = 'asp-databricks-self-healing-test',

    [string]$AgentAppName,

    [string]$McpAppName
)

$ErrorActionPreference = 'Stop'

function Invoke-AzCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments
    )

    & az @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI command failed with exit code $LASTEXITCODE."
    }
}

function New-ApplicationArchive {
    param(
        [Parameter(Mandatory = $true)]
        [string]$SourceDirectory,

        [Parameter(Mandatory = $true)]
        [string]$DestinationPath
    )

    Add-Type -AssemblyName System.IO.Compression
    $fileStream = [System.IO.File]::Open(
        $DestinationPath,
        [System.IO.FileMode]::CreateNew
    )
    $archive = [System.IO.Compression.ZipArchive]::new(
        $fileStream,
        [System.IO.Compression.ZipArchiveMode]::Create
    )

    try {
        Get-ChildItem -LiteralPath $SourceDirectory -File -Recurse -Name |
            ForEach-Object {
                $relativePath = $_.Replace('\', '/')
                $entry = $archive.CreateEntry(
                    $relativePath,
                    [System.IO.Compression.CompressionLevel]::Optimal
                )
                $sourcePath = Join-Path $SourceDirectory $_
                $inputStream = [System.IO.File]::OpenRead($sourcePath)
                $outputStream = $entry.Open()
                try {
                    $inputStream.CopyTo($outputStream)
                }
                finally {
                    $outputStream.Dispose()
                    $inputStream.Dispose()
                }
            }
    }
    finally {
        $archive.Dispose()
        $fileStream.Dispose()
    }
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$terraformDirectory = $PSScriptRoot
$tempRoot = Join-Path $env:TEMP (
    'databricks-self-healing-' + [guid]::NewGuid().ToString('N')
)
$packageRoot = Join-Path $tempRoot 'package'
$packagePath = Join-Path $tempRoot 'app.zip'

if (-not (Get-Command terraform -ErrorAction SilentlyContinue)) {
    throw 'Terraform CLI is required but was not found on PATH.'
}

if (-not (Test-Path (Join-Path $repoRoot 'requirements.txt'))) {
    throw "Project requirements.txt was not found at $repoRoot."
}

$subscriptionId = & az account show --query id --output tsv
if ($LASTEXITCODE -ne 0 -or -not $subscriptionId) {
    throw 'Azure CLI is not logged in. Run az login and select a subscription.'
}

$suffix = [guid]::NewGuid().ToString('N').Substring(0, 8)
if (-not $AgentAppName) {
    $AgentAppName = "dba-agent-$suffix"
}
if (-not $McpAppName) {
    $McpAppName = "dba-mcp-$suffix"
}

try {
    New-Item -ItemType Directory -Path $packageRoot -Force | Out-Null
    $agentPackagePath = Join-Path $packageRoot 'agent'
    New-Item -ItemType Directory -Path $agentPackagePath -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $packageRoot 'data') -Force |
        Out-Null

    Copy-Item -Path (Join-Path $repoRoot 'agent\*.py') `
        -Destination $agentPackagePath
    Copy-Item -LiteralPath (Join-Path $repoRoot 'requirements.txt') `
        -Destination $packageRoot
    Copy-Item -LiteralPath (
        Join-Path $repoRoot 'data\approved_permissions.json'
    ) -Destination (Join-Path $packageRoot 'data')
    Copy-Item -LiteralPath (
        Join-Path $repoRoot 'data\identities.json'
    ) -Destination (Join-Path $packageRoot 'data')

    New-ApplicationArchive -SourceDirectory $packageRoot `
        -DestinationPath $packagePath

    & terraform "-chdir=$terraformDirectory" init
    if ($LASTEXITCODE -ne 0) {
        throw "terraform init failed with exit code $LASTEXITCODE."
    }

    & terraform "-chdir=$terraformDirectory" apply `
        "-var=subscription_id=$subscriptionId" `
        "-var=resource_group_name=$ResourceGroupName" `
        "-var=location=$Location" `
        "-var=app_service_plan_name=$AppServicePlanName" `
        "-var=agent_app_name=$AgentAppName" `
        "-var=mcp_app_name=$McpAppName"
    if ($LASTEXITCODE -ne 0) {
        throw "terraform apply failed with exit code $LASTEXITCODE."
    }

    $mcpUrl = "https://$McpAppName.azurewebsites.net/mcp"

    Invoke-AzCommand -Arguments @(
        'webapp', 'config', 'appsettings', 'set',
        '--resource-group', $ResourceGroupName,
        '--name', $AgentAppName,
        '--settings',
        'SCM_DO_BUILD_DURING_DEPLOYMENT=true',
        'AGENT_DATABASE_PATH=/home/data/agent_analyses.sqlite3',
        'MCP_SERVER_URL=' + $mcpUrl,
        '--output', 'none'
    )

    Invoke-AzCommand -Arguments @(
        'webapp', 'config', 'appsettings', 'set',
        '--resource-group', $ResourceGroupName,
        '--name', $McpAppName,
        '--settings',
        'SCM_DO_BUILD_DURING_DEPLOYMENT=true',
        'AGENT_AUDIT_FILE=/home/data/audit.jsonl',
        '--output', 'none'
    )

    foreach ($appName in @($AgentAppName, $McpAppName)) {
        Invoke-AzCommand -Arguments @(
            'webapp', 'deploy',
            '--resource-group', $ResourceGroupName,
            '--name', $appName,
            '--src-path', $packagePath,
            '--type', 'zip',
            '--output', 'none'
        )
    }

    Write-Output "Agent URL: https://$AgentAppName.azurewebsites.net"
    Write-Output "MCP URL: $mcpUrl"
    Write-Output 'Add the required application settings before testing.'
}
finally {
    if (Test-Path -LiteralPath $tempRoot) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
