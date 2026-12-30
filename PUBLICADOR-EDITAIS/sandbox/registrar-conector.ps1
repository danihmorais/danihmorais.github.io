# Run in Windows PowerShell 5.1 as the interactive Sandbox user.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$task = 'PublicadorConector'
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$wsb = (Get-Command wsb.exe -CommandType Application | Select-Object -First 1).Source
if (!$wsb) { throw 'wsb.exe indisponivel nesta conta.' }
$base = Join-Path $env:LOCALAPPDATA 'Publicador'
$null = New-Item -ItemType Directory -Path $base -Force
$source = Join-Path $PSScriptRoot 'Conector.cs'
$compiler = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (!(Test-Path $compiler)) { $compiler = "$env:WINDIR\Microsoft.NET\Framework\v4.0.30319\csc.exe" }
$version = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.Substring(0,12)
$exe = Join-Path $base "PublicadorConector-$version.exe"
if (!(Test-Path -LiteralPath $exe)) {
    & $compiler /nologo /target:winexe "/out:$exe" $source
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao compilar o conector.' }
}
$dir = "D:\PublicadorSandbox"
if (-not (Test-Path -LiteralPath $dir)) {
    $folder = New-Item -ItemType Directory -Path $dir
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & icacls.exe $dir /inheritance:r /grant:r ("*" + $sid + ":(OI)(CI)F") "*S-1-5-18:(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Falha ao proteger a pasta do Publicador." }
}
$folder = Get-Item -LiteralPath $dir
if (-not $folder.PSIsContainer -or ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Pasta do Publicador invalida."
}
$acl = Get-Acl -LiteralPath $dir
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$allowed = @($sid, "S-1-5-18", "S-1-5-32-544")
if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin $allowed) {
    throw "Confira o proprietario da pasta do Publicador."
}
foreach ($entry in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
    if ($entry.AccessControlType -eq "Allow" -and $entry.IdentityReference.Value -notin $allowed) {
        throw "Restrinja D:\PublicadorSandbox a esta conta, SYSTEM e administradores."
    }
}
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $exe -Argument ('"' + $wsb + '"') -WorkingDirectory $base
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $account
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1)
$old = Get-ScheduledTask -TaskName $task -TaskPath '\' -ErrorAction SilentlyContinue
if ($old) {
    Export-ScheduledTask -TaskName $task -TaskPath '\' | Set-Content -LiteralPath (Join-Path $base 'tarefa-anterior.xml') -Encoding Unicode
    $null = Disable-ScheduledTask -InputObject $old
    Stop-ScheduledTask -TaskName $task -TaskPath '\'
}
$null = Register-ScheduledTask -TaskName $task -TaskPath '\' -Principal $principal -Action $action -Trigger $trigger -Settings $settings -Force
Start-ScheduledTask -TaskName $task -TaskPath '\'
$channel = Join-Path $dir 'conector-v1'
$id = [Guid]::NewGuid().ToString('N')
$prefix = Join-Path $channel $id
try {
    for ($i = 0; $i -lt 50; $i++) {
        Start-Sleep -Milliseconds 200
        if (Test-Path -LiteralPath $channel) { break }
    }
    if (!(Test-Path -LiteralPath $channel) -or ((Get-Item -LiteralPath $channel).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Canal indisponivel. Confira a pasta e o resultado da tarefa PublicadorConector.'
    }
    [IO.File]::WriteAllText("$prefix.tmp", 'ping - -', [Text.Encoding]::ASCII)
    [IO.File]::Move("$prefix.tmp", "$prefix.req")
    for ($i = 0; $i -lt 50; $i++) {
        Start-Sleep -Milliseconds 200
        if ((Test-Path -LiteralPath "$prefix.res") -and [IO.File]::ReadAllText("$prefix.res") -eq 'ok') {
            Write-Output 'PublicadorConector ativo. Canal local confirmado.'
            return
        }
    }
    throw 'Sem resposta. Confira a tarefa PublicadorConector e as permissoes de D:\PublicadorSandbox.'
} finally {
    Remove-Item -LiteralPath "$prefix.tmp","$prefix.req","$prefix.res" -ErrorAction SilentlyContinue
}
