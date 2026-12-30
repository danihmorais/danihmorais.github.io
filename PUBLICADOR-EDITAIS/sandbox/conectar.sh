#!/bin/bash
set -euo pipefail
umask 077
cd /mnt/c/Windows/System32
if [[ ! ${WSL_INTEROP:-} =~ ^/run/WSL/[0-9]+_interop$ || ! -S $WSL_INTEROP ]]; then
    echo 'Abra o conector pelo PowerShell do servidor com a conta do Windows Sandbox.' >&2
    exit 1
fi
dir="$HOME/.local/state/publicador"
mkdir -p "$dir"
exec 9>"$dir/conector.lock"
flock -n 9 || { echo 'O conector já está ativo.' >&2; exit 1; }
./cmd.exe /d /c wsb.exe list >/dev/null
./WindowsPowerShell/v1.0/powershell.exe -NoProfile -NonInteractive -Command '
    $ErrorActionPreference = "Stop"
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
'
printf '%s\n' "$WSL_INTEROP" > "$dir/interop.tmp"
mv -f "$dir/interop.tmp" "$dir/interop"
trap 'rm -f -- "$dir/interop"' EXIT
echo 'Publicador conectado ao Windows. Mantenha esta janela minimizada. Ctrl+C para sair.'
while [[ -S $WSL_INTEROP ]]; do sleep 5; done
