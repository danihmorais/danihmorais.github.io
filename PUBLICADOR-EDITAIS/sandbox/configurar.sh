#!/bin/bash
set -euo pipefail
umask 077
unit=python-api.service
dir=/etc/systemd/system/$unit.d
dropin=$dir/90-publicador-sandbox.conf
if [[ "$(systemctl show "$unit" -p User --value)" != "$(id -un)" || $EUID == 0 ]]; then
    echo 'Execute como o usuário do serviço da API no Ubuntu, sem sudo.' >&2
    exit 1
fi
envfile=/etc/publicador-sandbox.env
case "${1:-}" in
    ativar)
        if sudo test -e "$dropin" || sudo test -e "$envfile"; then
            echo "Configuração já instalada em $dropin. Desative antes de configurar outra chave." >&2
            exit 1
        fi
        read -r -p 'URL HTTPS da API, incluindo /publicador-api: ' url
        url=${url%/}
        if [[ ! $url =~ ^https://[a-zA-Z0-9.-]+(:[0-9]+)?(/[a-zA-Z0-9._-]+)*/publicador-api$ ]]; then
            echo 'Endereço inválido.' >&2
            exit 1
        fi
        key=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
        temp=$(mktemp)
        trap 'rm -f -- "$temp"' EXIT
        printf '%s\n' "PUBLICADOR_SANDBOX_URL=$url" "PUBLICADOR_SANDBOX_KEY=$key" > "$temp"
        sudo install -m 600 "$temp" "$envfile"
        printf '%s\n' '[Service]' "EnvironmentFile=$envfile" > "$temp"
        sudo install -D -m 644 "$temp" "$dropin"
        echo "Chave do Publicador para a equipe autorizada: $key"
        ;;
    senha|remover-senha)
        if [[ "$1" == senha && ! -f "$envfile" ]]; then
            echo 'Ative o Sandbox antes de cadastrar a senha da equipe.' >&2
            exit 1
        fi
        exec python3 -I "$(dirname "$0")/../publicador_acesso.py" "$1"
        ;;
    desativar)
        sudo rm -f -- "$dropin" "$envfile"
        python3 -I "$(dirname "$0")/../publicador_acesso.py" remover-senha
        ;;
    *)
        echo 'Use configurar.sh com ativar, senha, remover-senha ou desativar.' >&2
        exit 1
        ;;
esac
sudo systemctl daemon-reload
echo 'Para aplicar a mudança quando a API estiver livre, execute sudo systemctl restart python-api.service'
