# Publicador de Editais

O [Publicador de Editais](https://danihmorais.github.io/PUBLICADOR-EDITAIS/) usa o backend FastAPI do repositório em `/publicador-api`. A equipe acessa a página sem instalar programas ou extensões. O noVNC mostra o Chromium do Ubuntu na própria página. O login no eCrie é manual e o Playwright só se conecta após a autenticação.

## Migração do Windows Sandbox

1. Encerre a sessão em uso e confira os componentes do Ubuntu abaixo. **Não execute `configurar.sh desativar`**. Esse comando apaga a chave e a senha da equipe. Preserve `/etc/publicador-sandbox.env`, o arquivo `90-publicador-sandbox.conf` do serviço e a conta Linux da API. A variável `PUBLICADOR_SANDBOX_KEY` continua sendo a chave do Publicador. A URL antiga é ignorada.
2. Atualize a API e a página. Se necessário, reinicie `python-api.service` quando estiver livre. Confira `"sandbox":false` e `"login":"remote"` em `/publicador-api/api/health`. Recarregue a página e valide a abertura do noVNC com a senha existente.
3. Se a tarefa antiga estiver instalada, desative-a no PowerShell do servidor após confirmar que ninguém está usando o conector.

```powershell
Stop-ScheduledTask -TaskName PublicadorConector
Disable-ScheduledTask -TaskName PublicadorConector
```

## Chave para instalação nova

Somente em uma instalação sem chave, execute `bash PUBLICADOR-EDITAIS/sandbox/configurar.sh ativar` na raiz do repositório como usuário do serviço no Ubuntu. Guarde a chave exibida e reinicie a API. O caminho do script foi preservado para os comandos existentes. Sem chave válida, a API recusa a abertura da sessão.

### Senha da equipe

O administrador pode cadastrar uma senha alternativa para iniciar o Publicador. A chave original continua válida. Cada operador também faz login no eCrie na janela remota. Prefira uma frase longa e exclusiva do Publicador. Não reutilize senhas pessoais ou de outros sistemas.

Após o deploy, abra outra janela do PowerShell na conta Windows do servidor. Com a API em execução, use o comando abaixo para cadastrar ou trocar a senha. O exemplo usa o Ubuntu com o usuário `daniel`, o mesmo do serviço.

```powershell
wsl.exe -d Ubuntu -u daniel --exec /bin/bash -c 'cd /proc/$(systemctl show python-api.service -p MainPID --value)/cwd && bash PUBLICADOR-EDITAIS/sandbox/configurar.sh senha'
```

Digite a senha duas vezes no terminal, com 8 a 128 caracteres. A digitação fica oculta. São aceitos acentos, espaços e símbolos. A senha não deve ser escrita na linha de comando. Se a confirmação falhar, a configuração anterior permanece intacta.

Para remover apenas a senha da equipe, execute o comando abaixo.

```powershell
wsl.exe -d Ubuntu -u daniel --exec /bin/bash -c 'cd /proc/$(systemctl show python-api.service -p MainPID --value)/cwd && bash PUBLICADOR-EDITAIS/sandbox/configurar.sh remover-senha'
```

As alterações valem para novos acessos, sem reiniciar a API ou interromper a sessão em andamento.

O Ubuntu guarda um verificador scrypt com salt aleatório em `~/.local/state/publicador/senha-equipe`, com permissão 600, fora do projeto. Evite registrar o cabeçalho `X-Publicador-Acesso` no proxy. Após cinco falhas em um minuto, a API limita novas verificações da senha para toda a equipe. A chave original permanece disponível, respeitando a ocupação da sessão e o intervalo de abertura.

## Perfil compartilhado da equipe

A API cria `~/.local/state/publicador/chrome-ecrie` com permissão 700 no primeiro acesso após a atualização. O caminho é relativo à conta Linux que executa o serviço. Mantenha a mesma conta e um diretório pessoal gravável e persistente. O perfil fica fora do repositório, separado do Chrome pessoal e do arquivo de senha da equipe. Os perfis temporários antigos não são importados. Não é preciso cadastrar a senha novamente.

Cada acesso abre um novo processo do Chrome no noVNC com o mesmo perfil `Default`. **Encerrar sessão** fecha o navegador, encerra o acesso remoto e invalida o token do Publicador. As preferências, o histórico e os dados que o Chrome mantém em disco continuam disponíveis para o próximo operador, inclusive cookies persistentes. Quem tiver acesso ao Publicador poderá encontrar o eCrie já conectado. Use apenas a conta institucional compartilhada. Não entre em contas pessoais nem salve senhas no navegador. Para sair da conta do portal, use a opção de saída do próprio eCrie antes de encerrar o acesso remoto.

A API bloqueia o uso simultâneo do diretório. Se o perfil aparecer ocupado, confira se existe outro acesso ou processo do Chrome usando esse diretório no Ubuntu. A API preserva o bloqueio do Chrome mesmo após uma interrupção inesperada. Não remova arquivos de bloqueio com o navegador em execução. Se precisar recomeçar com um perfil limpo, pare o serviço, confirme o encerramento do navegador e mova somente a pasta `chrome-ecrie` para um local privado antes de reiniciar. Preserve o diretório pai e o arquivo `senha-equipe`.

## Preparar o modo Ubuntu

Instale os componentes gráficos:

    sudo apt-get update
    sudo apt-get install -y xvfb x11vnc

Use Google Chrome 144 ou superior ou um Chromium compatível com a [autorização de depuração no navegador](https://developer.chrome.com/blog/chrome-devtools-mcp-debug-your-browser-session). Confirme o executável e a disponibilidade de `chrome://inspect/#remote-debugging` no Ubuntu.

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

Atualize juntos a página e a API. Antes de iniciar o Chrome, a API desativa a preferência de depuração remota do acesso anterior em `Local State` e remove a referência antiga de `DevToolsActivePort`. O Chrome inicia sem parâmetros de depuração. A API aguarda o bloqueio do Chrome e o diretório Default. Durante o login, `GET /api/status` consulta em modo somente leitura a última visita ao eCrie registrada desde a abertura atual em `Default/History` desse perfil. O histórico pode demorar alguns segundos para ser gravado. Se o navegador estiver com histórico desativado ou o banco estiver indisponível, o botão ficará oculto. Verifique as políticas do navegador e se o perfil usa a pasta Default.

O indicador `ready_to_connect` apenas libera as instruções. A URL não sai na resposta. Após o clique, `POST /api/conectar` valida origem, token, validade da sessão e última visita, lê `DevToolsActivePort` do mesmo perfil e solicita autorização pelo WebSocket local do Chrome. O Playwright confere a aba HTTPS aberta no mesmo host do eCrie e o caminho autenticado antes de liberar os documentos. Uma visita anterior sozinha não autoriza o cadastro. A confirmação do navegador é manual a cada sessão.

Os binários Xvfb, x11vnc e Chromium são iniciados por sessão. O VNC e o CDP escutam somente em loopback; não abra essas portas na firewall.

Se a API passa por Nginx ou outro proxy reverso, a rota HTTPS da API em `/publicador-api/api/remote/` precisa encaminhar conexões WebSocket (HTTP/1.1, cabeçalhos Upgrade e Connection). Sem o upgrade de WebSocket, a interface e a API HTTP abrem, mas a janela remota não aparece.

## Variáveis e deploy

O workflow do GitHub Pages injeta o secret `API_URL` como `API_BASE_URL`, acrescentando `/publicador-api`. O secret deve apontar para a URL HTTPS pública do backend já usado pelos demais aplicativos.

O backend principal libera CORS para `https://danihmorais.github.io`. O subapp usa token aleatório temporário por sessão; os endpoints de cadastro, análise e anexo exigem esse token. O endpoint WebSocket valida a origem e o token. Oculte o caminho da conexão nos logs, pois ele contém o token temporário. Apenas uma sessão pode ficar aberta por vez. Use **Encerrar sessão** para liberar o acesso da equipe.

## Fluxo de uso

1. Abra o Publicador, informe a senha da equipe ou a chave e clique em **Acessar eCrie**.
2. Se a sessão do portal ainda estiver válida, abra a área autenticada e siga para o passo 5. Se o login for solicitado na janela do noVNC, selecione **São Paulo** e **São Francisco**.
3. Informe usuário e senha diretamente na página do eCrie.
4. Conclua a verificação do Cloudflare se solicitada e clique em **Acessar**.
5. Após entrar em `/Sistema/Autenticado/`, aguarde as instruções acima da janela. Preserve a aba do eCrie. Abra outra aba **dentro do noVNC**, digite `chrome://inspect/#remote-debugging` e ative a depuração remota. Clique em **Conectar** no Publicador e permita a conexão solicitada pelo Chrome remoto em até 25 segundos. A visualização fecha após a validação. Se recusar ou expirar, confira a aba do eCrie e clique novamente. Não autorize solicitações inesperadas.
6. Selecione o **Edital (PDF)** e o **AVISO DE LICITAÇÃO (Word .docx)**. O edital é lido para extrair os dados do cadastro e será anexado à licitação após a criação. O aviso Word será convertido para HTML, mantendo negrito, itálico, sublinhado, fontes, tamanhos, cores, alinhamentos e tabelas.
7. O campo de conteúdo recebe primeiro a expressão **CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL**, centralizada e em Times New Roman 12 pt, e, em seguida, o conteúdo do aviso Word com sua formatação. O campo Número da licitação é enviado ao eCrie como somente 2 ou 3 dígitos, sem `/AAAA`; o campo Número do processo mantém o formato completo `XX/AAAA` ou `XXX/AAAA`. O título mantém o ano no padrão `Processo Administrativo nº XX/XXXX - Modalidade nº XX/XXXX`. A hora de publicação recebe a hora local do usuário com minutos `00`, e o status padrão é `Aberto`. Revise os dados e cadastre a licitação.
8. Após a confirmação, o Publicador consulta a licitação pela **Listagem.aspx**, abre diretamente `Gerenciar.aspx?id=ID`, clica no controle `lnkDivAnexo` para disparar o postback do eCrie e só então aguarda o carregamento dos tipos de anexo. O link **Abrir gerenciamento da licitação no eCrie** permanece disponível na etapa de anexo.
9. Escolha o tipo de anexo retornado pelo portal e envie o **Edital (PDF)**. O título do anexo é preenchido com o nome do documento (sem a extensão `.pdf`) e permanece disponível para conferência e edição antes do envio. Se as opções não forem carregadas, use **Recarregar opções de anexo** ou abra o gerenciamento pelo link; o cadastro confirmado nunca é repetido.

O cadastro e o anexo são operações separadas no eCrie. O sistema preserva o identificador criado e não repete automaticamente um POST incerto, para evitar duplicidade. O log do backend registra o status HTTP, o redirecionamento, a URL final e trechos da resposta do portal para diagnóstico, sem registrar credenciais ou cookies.

## Segurança e limitações

- O vídeo e os comandos da janela remota passam pela API. Use somente servidores e proxies de confiança.
- O perfil do navegador é compartilhado pela equipe. A validade do login e as verificações a cada acesso dependem do portal.
- O Chrome escolhe a porta CDP. A API conecta somente em `127.0.0.1`. Não publique essa porta. O Publicador não impede que um operador com controle do navegador altere as configurações manualmente antes do login.
- Cookies HttpOnly permanecem sob controle do navegador remoto. O backend não os exporta nem os copia.
- O usuário conclui o Turnstile no próprio navegador. A aprovação depende do Cloudflare e do portal.
- O endpoint de início aceita apenas a origem do GitHub Pages e aplica intervalo entre inicializações. Use HTTPS no backend.
- O noVNC exibe a janela inteira para permitir a seleção manual de estado e município.
- Após confirmar a gravação, a automação abre diretamente `Licitacoes/Listagem.aspx`, pesquisa pelo título cadastrado e obtém o ID na linha correspondente; em resultados duplicados, escolhe o maior ID numérico.
- A aplicação foi construída a partir dos nomes dos campos observados nas requisições reais fornecidas. Respostas do eCrie e seletores podem variar.
- A leitura automática dos dados do edital continua dependendo de PDF com camada de texto. O aviso deve ser enviado em Word `.docx` com texto editável.
- A primeira versão não deve ser considerada homologada para publicação sem teste com um registro autorizado e conferência no eCrie.

Não exponha Xvfb, x11vnc, a porta CDP ou o serviço FastAPI sem HTTPS. Não adicione cookies, credenciais ou tokens reais ao repositório.

## Validação

Na pasta PUBLICADOR-EDITAIS, execute os testes com as dependências instaladas.

```bash
python -m unittest discover -s tests
node --check app.js
node tests/check-local-novnc.mjs
node tests/check-novnc-login.mjs
bash -n sandbox/configurar.sh
```

No servidor, confira que uma senha inválida não abre o navegador. Com a senha correta, verifique vídeo, teclado e mouse, tente abrir outra sessão e confirme que ela é recusada. Antes do login, confirme que o processo não recebeu parâmetros de depuração e que o botão Conectar está oculto. Após o login, habilite a depuração, recuse o primeiro pedido e confira que o noVNC continua aberto e os documentos bloqueados. Repita e permita a conexão. Confira se a janela fecha e os campos de documentos são liberados. Crie um favorito de teste antes de conectar. Encerre sem publicar e repita com a chave original após o intervalo de 30 segundos. Confirme que o favorito continua disponível e a depuração começa desativada. Se o portal pedir login, confira que o histórico antigo não libera Conectar. Exclua o favorito ao final.
