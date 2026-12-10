# Publicador de Editais

Aplicação web publicada no GitHub Pages, com backend no servidor FastAPI já utilizado pelo repositório. A automação do eCrie é executada em um Chromium remoto no servidor; a tela desse navegador é transmitida para a interface por VNC sobre WebSocket (cliente noVNC).

## Endereço

https://danihmorais.github.io/PUBLICADOR-EDITAIS/

## Arquitetura

- Frontend estático em GitHub Pages: PUBLICADOR-EDITAIS/.
- API montada no backend agregador em /publicador-api.
- Chromium headful em display virtual Xvfb.
- x11vnc ligado somente em 127.0.0.1; tráfego VNC encaminhado por WebSocket autenticado.
- Cliente noVNC 1.5.0 incluído em `vendor/novnc/` e servido pelo próprio GitHub Pages; a conexão VNC não depende de CDN externo.
- O usuário visualiza e controla a janela remota no próprio site para concluir o Cloudflare Turnstile e o login.

O GitHub Pages não executa Python ou Chrome. O backend da API precisa estar ativo no servidor Ubuntu.

## Preparação única do servidor Ubuntu

No servidor que executa a API, instale os componentes gráficos e o navegador do Playwright com o mesmo usuário Linux que executa o serviço FastAPI:

    sudo apt-get update
    sudo apt-get install -y xvfb x11vnc
    cd /caminho/do/repositorio
    python -m pip install -r requirements.txt
    python -m playwright install chromium

Depois reinicie o serviço FastAPI. Os binários Xvfb e x11vnc são iniciados por sessão e escutam apenas em loopback; não abra as portas VNC na firewall.

Se a API passa por Nginx ou outro proxy reverso, a rota HTTPS da API precisa encaminhar conexões WebSocket (HTTP/1.1, cabeçalhos Upgrade e Connection). Sem o upgrade de WebSocket, a interface e a API HTTP abrem, mas a janela remota não aparece.

## Variáveis e deploy

O workflow do GitHub Pages injeta o secret API_URL como API_BASE_URL, acrescentando /publicador-api. O secret deve apontar para a URL HTTPS pública do backend já usado pelos demais aplicativos.

O backend principal libera CORS para https://danihmorais.github.io. O subapp usa token aleatório temporário por sessão; os endpoints de cadastro, análise e anexo exigem esse token. O endpoint WebSocket valida a origem e o token.

## Fluxo de uso

1. Abra o endereço do Publicador.
2. Informe usuário e senha do eCrie.
3. O servidor abre o Chrome no display virtual, preenche o login e transmite a janela para o site.
4. Na janela remota, conclua o Turnstile quando solicitado e clique em Acessar.
5. Escolha o PDF. A aplicação extrai campos básicos do texto e carrega as opções de setor, modalidade, status e ano diretamente do eCrie.
6. Revise os dados e cadastre a licitação.
7. Escolha o tipo de anexo retornado pelo portal e envie o PDF.

O cadastro e o anexo são operações separadas no eCrie. O sistema preserva o identificador criado e não repete automaticamente um POST incerto, para evitar duplicidade.

## Segurança e limitações

- Senha não é gravada em banco, arquivo, localStorage ou sessionStorage.
- Token de sessão é aleatório, temporário e mantido somente na memória da página.
- O contexto do Chromium é isolado e fechado ao encerrar a sessão ou o backend.
- Cookies HttpOnly permanecem sob controle do navegador remoto. O backend não os exporta nem os copia.
- O Turnstile é resolvido pelo usuário na janela remota; não há bypass ou resolução automatizada.
- O endpoint de início aceita apenas a origem do GitHub Pages e aplica intervalo entre inicializações. Use HTTPS no backend.
- A aplicação foi construída a partir dos nomes dos campos observados nas requisições reais fornecidas. Ainda é necessário validar o comportamento no portal, pois respostas do eCrie e seletores podem variar.
- A extração é heurística e depende de PDFs com camada de texto. Documentos digitalizados sem texto exigem preenchimento manual.
- A primeira versão não deve ser considerada homologada para publicação sem teste com um registro autorizado e conferência no eCrie.

Não exponha Xvfb, x11vnc ou o serviço FastAPI sem HTTPS. Não adicione cookies, credenciais ou tokens reais ao repositório.
