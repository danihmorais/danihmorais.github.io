# Publicador de Editais

O [Publicador de Editais](https://danihmorais.github.io/PUBLICADOR-EDITAIS/) usa o backend FastAPI do repositório em `/publicador-api`. A equipe acessa a página sem instalar programas ou extensões. Há duas opções de navegador no servidor.

- **Windows Sandbox** abre o Microsoft Edge em uma Área Restrita nova. O operador precisa ter acesso à janela do Edge na sessão Windows do servidor.
- **Ubuntu** é o padrão enquanto o Sandbox estiver desativado. Usa Chromium ou Chrome, Xvfb e noVNC.

Nos dois modos, o operador seleciona São Paulo e São Francisco, digita as credenciais e conclui a verificação de segurança. O Playwright só se conecta depois que o eCrie abre a área autenticada. O Publicador só libera o cadastro quando detecta o acesso autenticado. A escolha do navegador não garante a aprovação da verificação pelo portal.

## Ativar o Windows Sandbox no servidor

É uma configuração do servidor. O merge e a publicação do site, por si só, mantêm o modo Ubuntu. Use uma conta Windows com Área Restrita habilitada, Edge disponível no convidado, `wsb.exe` com os comandos `start`, `list`, `connect` e `stop`, unidade D: em NTFS e Ubuntu no WSL 2 com acesso ao disco D:. Mantenha um único processo da API e Python 3.11 ou posterior.

1. Salve o trabalho e feche a Área Restrita de testes. O Publicador recusa a abertura se já houver um Sandbox ativo. Ele não usa a pasta de testes.
2. Atualize o código do servidor. Na raiz do repositório, no Ubuntu, com o ambiente Python da API ativado, execute os comandos abaixo. O script pede a URL HTTPS de confiança que atende a própria API, por exemplo `https://api.exemplo.gov.br/publicador-api`. Use a mesma base configurada no site, incluindo o caminho final. O Edge envia dados sensíveis para esse destino. Confira o endereço antes de confirmar.

   ```bash
   python -m pip install -r PUBLICADOR-EDITAIS/requirements.txt
   bash PUBLICADOR-EDITAIS/sandbox/configurar.sh ativar
   ```

3. Guarde a chave exibida. Se cadastrar a senha de equipe abaixo, você pode reservar a chave para administração. O script grava `PUBLICADOR_SANDBOX_URL` e `PUBLICADOR_SANDBOX_KEY` em `/etc/publicador-sandbox.env`, com permissão 600, e adiciona o arquivo `90-publicador-sandbox.conf` ao serviço. Quando os aplicativos do servidor estiverem livres, aplique a mudança e obtenha o caminho do conector.

   ```bash
   sudo systemctl restart python-api.service
   wslpath -w "$(realpath PUBLICADOR-EDITAIS/sandbox/registrar-conector.ps1)"
   ```

4. Quando a API atualizada estiver publicada e ninguém estiver usando o Publicador, abra o Windows PowerShell 5.1 na conta que usa a Área Restrita. Execute uma vez o caminho exibido pelo comando anterior, entre aspas, precedido por `&`. Exemplo para Ubuntu no WSL:

   ```powershell
   & '\\wsl.localhost\Ubuntu\home\daniel\Downloads\danihmorais.github.io\PUBLICADOR-EDITAIS\sandbox\registrar-conector.ps1'
   ```

O instalador compila o aplicativo Windows em `%LOCALAPPDATA%\Publicador`, verifica a proteção de `D:\PublicadorSandbox` e instala a tarefa interativa `PublicadorConector`. Ao migrar, salva a tarefa antiga em `tarefa-anterior.xml` e substitui os disparos periódicos por um único disparo ao entrar no Windows. A tarefa inicia imediatamente e verifica a comunicação com uma mensagem de teste. Aguarde **PublicadorConector ativo. Canal local confirmado.** Se o Agendador recusar a alteração, use PowerShell elevado na mesma conta que criou a tarefa. Rode o instalador novamente ao atualizar o executável.

Mantenha a conta Windows conectada. O conector funciona sem console e inicia o gerenciador da Área Restrita diretamente. Se o processo falhar, o Agendador tenta reiniciá-lo até cinco vezes em intervalos de um minuto. A janela da própria Área Restrita pode aparecer durante uma sessão. Limite o acesso local à máquina e não interaja com essa janela.

A API envia pedidos de verificação, início e parada por arquivos temporários em `/mnt/d/PublicadorSandbox/conector-v1`. Somente o diretório de uma sessão é mapeado no convidado. A pasta de comunicação permanece fora desse mapeamento. Garanta que a API possa ler e escrever nela. Não conceda acesso a outras contas. Uma reinicialização do WSL não exige reabrir o conector no Windows. Se o canal não responder, confira `Get-ScheduledTaskInfo PublicadorConector` e as permissões do disco D: nos dois sistemas.

### Senha da equipe

Com o Sandbox ativado, o administrador pode cadastrar uma senha alternativa para iniciar o Publicador. A chave original continua válida. Cada operador também faz login no eCrie diretamente no servidor. Prefira uma frase longa e exclusiva do Publicador. Não reutilize senhas pessoais ou de outros sistemas.

Após o deploy, abra outra janela do PowerShell na conta Windows do servidor. Com a API em execução, use o comando abaixo para cadastrar ou trocar a senha. O exemplo usa o Ubuntu com o usuário `daniel`, o mesmo do serviço.

```powershell
wsl.exe -d Ubuntu -u daniel --exec /bin/bash -c 'cd /proc/$(systemctl show python-api.service -p MainPID --value)/cwd && bash PUBLICADOR-EDITAIS/sandbox/configurar.sh senha'
```

Digite a senha duas vezes no terminal, com 8 a 128 caracteres. A digitação fica oculta. São aceitos acentos, espaços e símbolos. A senha não deve ser escrita na linha de comando. Se a confirmação falhar, a configuração anterior permanece intacta.

Para remover apenas a senha da equipe, execute o comando abaixo.

```powershell
wsl.exe -d Ubuntu -u daniel --exec /bin/bash -c 'cd /proc/$(systemctl show python-api.service -p MainPID --value)/cwd && bash PUBLICADOR-EDITAIS/sandbox/configurar.sh remover-senha'
```

As alterações valem para novos acessos, sem reiniciar a API ou interromper a sessão em andamento. O script de desativação do Sandbox também remove a senha da equipe.

O Ubuntu guarda um verificador scrypt com salt aleatório em `~/.local/state/publicador/senha-equipe`, com permissão 600, fora do projeto e da pasta compartilhada. Evite registrar o cabeçalho `X-Publicador-Acesso` no proxy. Após cinco falhas em um minuto, a API limita novas verificações da senha para toda a equipe. A chave original permanece disponível, respeitando a ocupação da sessão e o intervalo de abertura.

### Login no Edge do servidor

Mantenha a URL e a chave do Sandbox em `/etc/publicador-sandbox.env`. A API ignora `PUBLICADOR_ECRIE_USER` e `PUBLICADOR_ECRIE_PASSWORD`. Remova essas duas variáveis se ainda estiverem configuradas. O canal local `conector-v1` também dispensa SSH e as credenciais do Windows. O acesso legado só é selecionado se o diretório do canal estiver ausente.

Para atualizar uma instalação que já usa o conector local, atualize o repositório e execute `sudo systemctl restart python-api.service` quando o serviço estiver livre. Em `/publicador-api/api/health`, confira `"sandbox":true` e `"login":"windows"`. O auxiliar do Edge é compilado dentro de cada Sandbox. Esta mudança dispensa reinstalar a tarefa do Windows.

Digite a senha da equipe no Publicador. Mantenha essa página aberta. Quando a Área Restrita abrir no servidor Windows, use **o Edge dessa janela** para entrar no eCrie. Uma sessão aberta em outro navegador não será usada. Há 15 minutos para concluir o login a partir da conexão do auxiliar. Se o Cloudflare solicitar verificação, siga as instruções no próprio Edge. Em caso de falha, tente novamente nessa janela ou encerre a sessão no Publicador para liberar o servidor.

Ao detectar a entrada, o Publicador carrega as opções do eCrie automaticamente. Volte à página do Publicador e deixe o Edge aberto sem navegar nele até encerrar a sessão.

### Rede e ciclo de vida da sessão

- Use HTTPS com certificado válido para o Edge e os clientes. O proxy deve encaminhar os upgrades de WebSocket na rota `/publicador-api/api/sandbox/edge`, preservar `Authorization` e `Origin` quando enviados e permitir conexões longas. O convidado precisa alcançar o eCrie e a própria API. Evite registro de cabeçalhos, mensagens, imagens e dados digitados no proxy.
- A sessão recebe um identificador aleatório. O servidor mapeia apenas sua subpasta temporária em `C:\Publicador` como leitura, desabilita vGPU e redirecionamentos de áudio de entrada, câmera, impressora e área de transferência. O `LogonCommand` compila o auxiliar com o .NET Framework dentro do convidado. O Edge usa um perfil temporário e se comunica localmente com o auxiliar. Este abre uma conexão WSS de saída com uma credencial exclusiva. Os dois pontos de depuração ficam em loopback. Não é preciso abrir portas de depuração no firewall.
- Durante o login, o auxiliar consulta localmente `/json/list` do Edge e aguarda duas leituras consecutivas de uma aba em `https://ecrie.com.br/Sistema/Autenticado/` ou subdomínio autorizado do eCrie. Nesse período, ele responde ao pedido de status com `waiting`. Ao confirmar, informa apenas o endereço base da área autenticada, sem parâmetros nem lista de abas. Só então a API abre o canal de automação local e inicia o Playwright. Ele confere novamente a aba antes de usá-la. A detecção usa a URL. Se o portal mudar a rota de destino, será necessário atualizar o auxiliar e a API.
- **Encerrar sessão** cancela a inicialização ou fecha a sessão em andamento. O servidor também encerra por inatividade após 30 minutos. O comando de parada usa somente o identificador criado para aquela sessão. Se a conexão com o Windows for interrompida, verifique se a Área Restrita ficou aberta antes de iniciar novamente.
- Para voltar ao Ubuntu, encerre a sessão, pare e desative a tarefa PublicadorConector, execute `bash PUBLICADOR-EDITAIS/sandbox/configurar.sh desativar` na raiz do repositório e reinicie `python-api.service` quando estiver livre. Isso remove a configuração criada pelo script. O modo Ubuntu requer os componentes abaixo.

## Preparar o modo Ubuntu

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

Não é necessário executar `python -m playwright install chromium` para iniciar o navegador deste teste. A API usa a lista local de abas para detectar a área autenticada. O Playwright se conecta via CDP após o login.

Os binários Xvfb, x11vnc e Chromium são iniciados por sessão. O VNC e o CDP escutam somente em loopback; não abra essas portas na firewall.

Se a API passa por Nginx ou outro proxy reverso, a rota HTTPS da API precisa encaminhar conexões WebSocket (HTTP/1.1, cabeçalhos Upgrade e Connection). Sem o upgrade de WebSocket, a interface e a API HTTP abrem, mas a janela remota não aparece.

## Variáveis e deploy

O workflow do GitHub Pages injeta o secret `API_URL` como `API_BASE_URL`, acrescentando `/publicador-api`. O secret deve apontar para a URL HTTPS pública do backend já usado pelos demais aplicativos.

O backend principal libera CORS para `https://danihmorais.github.io`. O subapp usa token aleatório temporário por sessão; os endpoints de cadastro, análise e anexo exigem esse token. O endpoint WebSocket valida a origem e o token.

## Fluxo de uso

1. Abra o Publicador, informe a senha da equipe ou a chave se solicitado e clique em **Acessar eCrie**.
2. No Edge da Área Restrita do servidor Windows ou na janela remota do modo Ubuntu, selecione **São Paulo** e **São Francisco**.
3. Informe usuário e senha diretamente na página do eCrie.
4. Conclua a verificação do Cloudflare se solicitada e clique em **Acessar**.
5. Quando o eCrie abrir uma página em `/Sistema/Autenticado/`, a aplicação conecta o Playwright à mesma sessão, fecha a visualização remota no modo Ubuntu e libera a etapa de seleção do PDF. O navegador continua aberto no servidor para executar o cadastro e o anexo.
6. Selecione o **Edital (PDF)** e o **AVISO DE LICITAÇÃO (Word .docx)**. O edital é lido para extrair os dados do cadastro e será anexado à licitação após a criação. O aviso Word será convertido para HTML, mantendo negrito, itálico, sublinhado, fontes, tamanhos, cores, alinhamentos e tabelas.
7. O campo de conteúdo recebe primeiro a expressão **CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL**, centralizada e em Times New Roman 12 pt, e, em seguida, o conteúdo do aviso Word com sua formatação. O campo Número da licitação é enviado ao eCrie como somente 2 ou 3 dígitos, sem `/AAAA`; o campo Número do processo mantém o formato completo `XX/AAAA` ou `XXX/AAAA`. O título mantém o ano no padrão `Processo Administrativo nº XX/XXXX - Modalidade nº XX/XXXX`. A hora de publicação recebe a hora local do usuário com minutos `00`, e o status padrão é `Aberto`. Revise os dados e cadastre a licitação.
8. Após a confirmação, o Publicador consulta a licitação pela **Listagem.aspx**, abre diretamente `Gerenciar.aspx?id=ID`, clica no controle `lnkDivAnexo` para disparar o postback do eCrie e só então aguarda o carregamento dos tipos de anexo. O link **Abrir gerenciamento da licitação no eCrie** permanece disponível na etapa de anexo.
9. Escolha o tipo de anexo retornado pelo portal e envie o **Edital (PDF)**. O título do anexo é preenchido com o nome do documento (sem a extensão `.pdf`) e permanece disponível para conferência e edição antes do envio. Se as opções não forem carregadas, use **Recarregar opções de anexo** ou abra o gerenciamento pelo link; o cadastro confirmado nunca é repetido.

O cadastro e o anexo são operações separadas no eCrie. O sistema preserva o identificador criado e não repete automaticamente um POST incerto, para evitar duplicidade. O log do backend registra o status HTTP, o redirecionamento, a URL final e trechos da resposta do portal para diagnóstico, sem registrar credenciais ou cookies.

## Segurança e limitações

- No Windows, o Publicador não transmite o vídeo, os cliques nem as teclas do login. No Ubuntu, os comandos da janela remota passam pela API. Use somente servidores e proxies de confiança.
- O perfil do navegador é exclusivo da sessão, criado em diretório temporário e removido ao encerrar a sessão.
- A porta CDP é aleatória e escuta somente em `127.0.0.1`. Não a publique na internet.
- Cookies HttpOnly permanecem sob controle do navegador remoto. O backend não os exporta nem os copia.
- O usuário conclui o Turnstile no próprio navegador. A aprovação depende do Cloudflare e do portal.
- O endpoint de início aceita apenas a origem do GitHub Pages e aplica intervalo entre inicializações. Use HTTPS no backend.
- No modo Ubuntu, o noVNC exibe a janela inteira para permitir a seleção manual de estado e município.
- Após confirmar a gravação, a automação abre diretamente `Licitacoes/Listagem.aspx`, pesquisa pelo título cadastrado e obtém o ID na linha correspondente; em resultados duplicados, escolhe o maior ID numérico.
- A aplicação foi construída a partir dos nomes dos campos observados nas requisições reais fornecidas. Respostas do eCrie e seletores podem variar.
- A leitura automática dos dados do edital continua dependendo de PDF com camada de texto. O aviso deve ser enviado em Word `.docx` com texto editável.
- A primeira versão não deve ser considerada homologada para publicação sem teste com um registro autorizado e conferência no eCrie.

Não exponha Xvfb, x11vnc, a porta CDP ou o serviço FastAPI sem HTTPS. Não adicione cookies, credenciais ou tokens reais ao repositório.
