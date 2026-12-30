# Run once as the Windows account that owns the interactive Sandbox session.
param(
    [Parameter(Mandatory)][string]$Connector,
    [ValidatePattern('^[a-z_][a-z0-9_-]*$')][string]$LinuxUser = 'daniel'
)
$ErrorActionPreference = 'Stop'
if ($Connector -notmatch '^/[a-zA-Z0-9_./-]+/conectar\.sh$') {
    throw 'Informe o caminho absoluto Linux do conectar.sh sem espacos.'
}
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\wsl.exe" -Argument "-d Ubuntu -u $LinuxUser --exec /bin/bash $Connector"
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName PublicadorConector -Principal $principal -Action $action -Settings $settings
