param(
    [ValidateSet('Status', 'Add', 'Remove')]
    [string] $Action = 'Status',
    [string] $Address = '169.254.49.2'
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogDirectory = Join-Path $ProjectRoot 'logs'
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$LogPath = Join-Path $LogDirectory ('network-{0}-{1}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $PID)
Start-Transcript -Path $LogPath | Out-Null
$ExitCode = 0

try {
    Write-Host "Log file: $LogPath"
    $ParsedAddress = $null
    if (-not [System.Net.IPAddress]::TryParse($Address, [ref] $ParsedAddress) -or
        $ParsedAddress.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'Address must be an IPv4 address.'
    }

    $Loopback = Get-NetIPAddress -AddressFamily IPv4 -IPAddress '127.0.0.1'
    $Assigned = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $Address -ErrorAction SilentlyContinue
    if ($Assigned -and $Assigned.InterfaceIndex -ne $Loopback.InterfaceIndex) {
        throw "$Address is assigned to another interface, not the Windows loopback interface."
    }

    if ($Action -eq 'Status') {
        if ($Assigned) {
            Write-Host "$Address is assigned to the Windows loopback interface."
        } else {
            Write-Host "$Address is not assigned."
        }
    } elseif ($Action -eq 'Add') {
        if ($Assigned) {
            Write-Host "$Address is already assigned to the Windows loopback interface."
        } else {
            $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
            $Principal = [Security.Principal.WindowsPrincipal]::new($Identity)
            if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
                throw 'Adding the loopback alias requires an administrator PowerShell window.'
            }
            New-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Loopback.InterfaceIndex `
                -IPAddress $Address -PrefixLength 24 -SkipAsSource $true | Out-Null
            Write-Host "Added $Address to the Windows loopback interface."
        }
    } else {
        if (-not $Assigned) {
            Write-Host "$Address is not assigned; nothing to remove."
        } else {
            $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
            $Principal = [Security.Principal.WindowsPrincipal]::new($Identity)
            if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
                throw 'Removing the loopback alias requires an administrator PowerShell window.'
            }
            $Connections = @(
                Get-NetTCPConnection -LocalAddress $Address -ErrorAction SilentlyContinue
                Get-NetUDPEndpoint -LocalAddress $Address -ErrorAction SilentlyContinue
            )
            if ($Connections.Count -gt 0) {
                throw "$Address is still used by a TCP or UDP socket. Stop the bridge first."
            }
            Remove-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Loopback.InterfaceIndex `
                -IPAddress $Address -Confirm:$false
            Write-Host "Removed $Address from the Windows loopback interface."
        }
    }
} catch {
    Write-Host "ERROR: $($_.Exception.Message)"
    $ExitCode = 1
} finally {
    Write-Host "Log saved to: $LogPath"
    Stop-Transcript | Out-Null
}
exit $ExitCode
