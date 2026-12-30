# Publicador de Editais

Aplicação web publicada no GitHub Pages, com backend no servidor FastAPI já utilizado pelo repositório. A janela do navegador é transmitida para a interface por VNC sobre WebSocket (cliente noVNC).

## Endereço

https://danihmorais.github.io/PUBLICADOR-EDITAIS/

## Arquitetura

- Frontend estático em GitHub Pages: `PUBLICADOR-EDITAIS/`.
- API montada no backend agregador em `/publicador-api`.
- Chromium ou Google Chrome instalado no Ubuntu, iniciado diretamente como processo convencional do sistema.
- Perfil de navegador isolado e temporário para cada sessão.
- Porta CDP aleatória vinculada exclusivamente a `127.0.0.1`; não é publicada nem encaminhada pela API.
- Chromium headful em display virtual Xvfb.
- x11vnc ligado somente em `127.0.0.1`; tráfego VNC encaminhado por WebSocket autenticado.
- Cliente noVNC 1.5.0 incluído em `vendor/novnc/` e servido pelo próprio GitHub Pages.

**Teste de autenticação manual:** o Chromium é iniciado por `subprocess.Popen`, sem `playwright.chromium.launch()`. O Playwright se conecta via CDP ao navegador do sistema para selecionar automaticamente São Paulo e São Francisco. O usuário informa as credenciais e resolve o desafio manualmente. A automação existente continua com a mesma sessão para as etapas de cadastro e anexação, depois que a URL autenticada é detectada.

O GitHub Pages não executa Python ou Chrome. O backend da API precisa estar ativo no servidor Ubuntu.

## Preparação única do servidor Ubuntu

Instale os componentes gráficos:

    sudo apt-get update
    sudo apt-get install -y xvfb x11vnc

Instale um Chromium ou Google Chrome do sistema e confirme o executável:

    command -v chromium
    command -v chromium-browser
    command -v google-chrome
    command -v google-chrome-stable

O Publicador procura esses executáveis nessa ordem. Caso o navegador esteja em outro caminho, configure `PUBLICADOR_CHROMIUM_PATH` no ambiente do serviço FastAPI, por exemplo:

    sudo systemctl edit python-api.service

E adicione:

    [Service]
    Environment=PUBLICADOR_CHROMIUM_PATH=/usr/bin/chromium

Use o caminho real retornado pelo comando `command -v`. Instale as dependências Python e reinicie o serviço:

    cd /caminho/do/repositorio
    python -m pip install -r PUBLICADOR-EDITAIS/requirements.txt
    sudo systemctl restart python-api.service

Não é necessário executar `python -m playwright install chromium` para iniciar o navegador deste teste. O pacote Python Playwright continua necessário para conectar via CDP somente depois da autenticação.

Os binários Xvfb, x11vnc e Chromium são iniciados por sessão. O VNC e o CDP escutam somente em loopback; não abra essas portas na firewall.

Se a API passa por Nginx ou outro proxy reverso, a rota HTTPS da API precisa encaminhar conexões WebSocket (HTTP/1.1, cabeçalhos Upgrade e Connection). Sem o upgrade de WebSocket, a interface e a API HTTP abrem, mas a janela remota não aparece.

## Variáveis e deploy

O workflow do GitHub Pages injeta o secret `API_URL` como `API_BASE_URL`, acrescentando `/publicador-api`. O secret deve apontar para a URL HTTPS pública do backend já usado pelos demais aplicativos.

O backend principal libera CORS para `https://danihmorais.github.io`. O subapp usa token aleatório temporário por sessão; os endpoints de cadastro, análise e anexo exigem esse token. O endpoint WebSocket valida a origem e o token.

## Fluxo de uso

1. Abra o endereço do Publicador e clique em **Abrir Chromium convencional**.
2. O backend conecta-se ao Chromium e seleciona automaticamente São Paulo e São Francisco.
3. Informe usuário e senha diretamente na página do eCrie.
4. Resolva manualmente o Cloudflare Turnstile e clique em Acessar.
5. Quando o eCrie abrir uma página em `/Sistema/Autenticado/`, a aplicação identifica a autenticação, encerra a visualização remota e libera a etapa de seleção do PDF. O Chromium continua aberto no backend para executar o cadastro e o anexo.
6. Selecione o **Edital (PDF)** e o **AVISO DE LICITAÇÃO (Word .docx)**. O edital é lido para extrair os dados do cadastro e será anexado à licitação após a criação. O aviso Word será convertido para HTML, mantendo negrito, itálico, sublinhado, fontes, tamanhos, cores, alinhamentos e tabelas.
7. O campo de conteúdo recebe primeiro a expressão **CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL**, centralizada e em Times New Roman 12 pt, e, em seguida, o conteúdo do aviso Word com sua formatação. O campo Número da licitação é enviado ao eCrie como somente 2 ou 3 dígitos, sem `/AAAA`; o campo Número do processo mantém o formato completo `XX/AAAA` ou `XXX/AAAA`. O título mantém o ano no padrão `Processo Administrativo nº XX/XXXX - Modalidade nº XX/XXXX`. A hora de publicação recebe a hora local do usuário com minutos `00`, e o status padrão é `Aberto`. Revise os dados e cadastre a licitação.
8. Após a confirmação, o Publicador consulta a licitação pela **Listagem.aspx**, abre diretamente `Gerenciar.aspx?id=ID`, clica no controle `lnkDivAnexo` para disparar o postback do eCrie e só então aguarda o carregamento dos tipos de anexo. O link **Abrir gerenciamento da licitação no eCrie** permanece disponível na etapa de anexo.
9. Escolha o tipo de anexo retornado pelo portal e envie o **Edital (PDF)**. O título do anexo é preenchido com o nome do documento (sem a extensão `.pdf`) e permanece disponível para conferência e edição antes do envio. Se as opções não forem carregadas, use **Recarregar opções de anexo** ou abra o gerenciamento pelo link; o cadastro confirmado nunca é repetido.

O cadastro e o anexo são operações separadas no eCrie. O sistema preserva o identificador criado e não repete automaticamente um POST incerto, para evitar duplicidade. O log do backend registra o status HTTP, o redirecionamento, a URL final e trechos da resposta do portal para diagnóstico, sem registrar credenciais ou cookies.

## Segurança e limitações

- Usuário e senha são informados diretamente na janela do eCrie; o Publicador não os recebe nem os armazena.
- O perfil do Chromium é exclusivo da sessão, criado em diretório temporário e removido ao encerrar a sessão.
- A porta CDP é aleatória e escuta somente em `127.0.0.1`. Não a publique na internet.
- A automação só se conecta ao CDP depois que a navegação autenticada do eCrie é detectada.
- Cookies HttpOnly permanecem sob controle do navegador remoto. O backend não os exporta nem os copia.
- O Turnstile é resolvido pelo usuário na janela remota; não há bypass ou resolução automatizada.
- O endpoint de início aceita apenas a origem do GitHub Pages e aplica intervalo entre inicializações. Use HTTPS no backend.
- O uso de Chromium convencional é um teste diagnóstico, não uma garantia de aprovação do Cloudflare. A rede de saída, a configuração do navegador e as políticas do próprio eCrie ainda podem resultar em reprovação.
- O enquadramento da janela é calculado a partir dos campos de login e do widget, com o recorte deslocado para cima e para a esquerda para reduzir o conteúdo visível à direita, zoom fixo e arraste desativado.
- A conexão CDP continua sendo uma interface de depuração local; o fato de a automação só se conectar depois do login não garante que o portal aceite as ações automatizadas posteriores.
- Após confirmar a gravação, a automação abre diretamente `Licitacoes/Listagem.aspx`, pesquisa pelo título cadastrado e obtém o ID na linha correspondente; em resultados duplicados, escolhe o maior ID numérico.
- A aplicação foi construída a partir dos nomes dos campos observados nas requisições reais fornecidas. Respostas do eCrie e seletores podem variar.
- A leitura automática dos dados do edital continua dependendo de PDF com camada de texto. O aviso deve ser enviado em Word `.docx` com texto editável.
- A primeira versão não deve ser considerada homologada para publicação sem teste com um registro autorizado e conferência no eCrie.

Não exponha Xvfb, x11vnc, a porta CDP ou o serviço FastAPI sem HTTPS. Não adicione cookies, credenciais ou tokens reais ao repositório.
