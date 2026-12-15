# Envio de Atas e Contratos

Aplicação para envio individual de atas e instrumentos contratuais em PDF, com identificação do segundo endereço indicado como “E-mail institucional”.

## Envio pelo webmail institucional

O envio não utiliza SMTP. O backend autentica no SOGo da Prefeitura e executa o mesmo fluxo usado pela interface web:

1. Autenticação por `POST /SOGo/connect`.
2. Criação de um rascunho pela ação `compose`.
3. Inclusão do PDF no rascunho pela ação `save`.
4. Envio da mensagem pela ação `send`.

Cada arquivo gera uma mensagem separada. O destinatário é validado antes do envio, e `prefeitura@saofrancisco.sp.gov.br` permanece bloqueado.

A sessão do SOGo, os cookies e o token XSRF ficam exclusivamente em memória no backend. O navegador recebe apenas um token aleatório temporário da aplicação, com expiração após 30 minutos sem atividade.

## Configuração no servidor Ubuntu

A conta institucional e o endereço do webmail têm valores padrão no backend. Configure as duas senhas exclusivamente no ambiente do serviço. Não coloque credenciais no GitHub, no frontend, em arquivos versionados ou em variáveis `VITE_*`.

Crie o arquivo protegido:

```bash
sudo install -m 600 /dev/null /etc/email-atas-contratos.env
sudo nano /etc/email-atas-contratos.env
```

Conteúdo:

```dotenv
SOGO_BASE_URL=https://webmail.saofrancisco.sp.gov.br
SOGO_USERNAME=licitacao@saofrancisco.sp.gov.br
SOGO_PASSWORD=COLOQUE_AQUI_A_SENHA_ATUALIZADA
EMAIL_APP_PASSWORD=DEFINA_UM_CODIGO_FORTE_E_EXCLUSIVO
```

- `SOGO_PASSWORD`: senha da conta institucional do webmail.
- `EMAIL_APP_PASSWORD`: código independente que será solicitado aos usuários autorizados antes de abrir a sessão. Como a página GitHub Pages é pública, esse código impede que qualquer visitante use diretamente a conta institucional.

Configure o serviço:

```bash
sudo systemctl edit python-api.service
```

Adicione:

```ini
[Service]
EnvironmentFile=/etc/email-atas-contratos.env
```

Instale as dependências e reinicie:

```bash
sudo systemctl daemon-reload
cd /caminho/do/repositorio
python -m pip install -r EMAIL-ATAS-CONTRATOS/requirements.txt
sudo systemctl restart python-api.service
sudo systemctl status python-api.service
```

Após atualizar a senha do webmail, altere `SOGO_PASSWORD` nesse arquivo protegido e reinicie o serviço. O código de acesso da aplicação deve ser compartilhado somente com os usuários que podem enviar mensagens pela conta institucional.

## Uso

1. Informe o código de acesso e clique em **Conectar webmail**.
2. Selecione os PDFs. O sistema procura o segundo “E-mail institucional” e sugere o destinatário.
3. Revise e, se necessário, corrija cada destinatário.
4. Ajuste o assunto e o corpo da mensagem.
5. Envie. Cada PDF é anexado ao respectivo rascunho e enviado individualmente.

As mensagens enviadas ficam na pasta **Itens Enviados** do webmail. Se houver timeout ou falha de conexão durante a etapa final de envio, confira essa pasta antes de tentar novamente: o SOGo pode ter recebido a mensagem sem que a aplicação tenha recebido a confirmação. Não há reenvio automático.

O limite por PDF é de 40 MB.

## Desenvolvimento

Backend:

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Frontend:

```bash
npm install
npm run dev
```

Testes do backend:

```bash
python -m unittest discover -s tests -v
```

Os testes simulam as chamadas ao SOGo e não enviam mensagens reais.
