# LICITA.AI

Aplicação web para preparação de documentos de contratação pública, com interface React/Vite, API FastAPI, fila de processamento e integração com servidor de modelos compatível com a API OpenAI.

## Arquitetura

- `src/`: aplicação React, validação e interação com o usuário.
- `main.py`: API FastAPI do LICITA.AI, montada pelo agregador na rota `/licita`.
- `fila.py`: persistência e operações da fila em arquivos JSON.
- `fila_pipeline.py`: integração com o servidor de IA, controle de timeout e validação de respostas.
- `fila_pipeline_unificado.py`: worker, etapas da geração, persistência de resultados e montagem do ZIP.
- `pipeline_prompts.py`: templates de instrução mantidos no servidor. Dados do processo são enviados como conteúdo JSON, não como instruções de sistema.
- `processador_docx.py`: preenchimento dos modelos DOCX.
- `tests/backend` e `tests/unit`: testes de backend e front-end.

A fila mantém os arquivos JSON como espelho de recuperação e usa um índice SQLite em modo WAL para consultas por `job_id`, status, posição e resumos administrativos paginados. Os resumos não carregam os dados integrais do pedido nem imagens em base64. O banco `queue.sqlite3` é criado automaticamente no diretório configurado em `LICITA_QUEUE_DIR`; os índices são reconstruídos a partir dos arquivos existentes quando necessário. A exclusão administrativa e a rotina de retenção removem também as linhas correspondentes do SQLite e fazem checkpoint do WAL. O heartbeat atualiza o arquivo `.processing`; jobs abandonados são recuperados após o limite configurado. O worker continua usando os arquivos para claim e recuperação durante esta etapa de migração. Não compartilhe o diretório da fila entre servidores sem armazenamento e coordenação comuns.

## Configuração

Configure as variáveis no serviço do backend. Não grave senhas, chaves ou tokens no repositório.

### API e IA

| Variável | Finalidade |
| --- | --- |
| `LICITA_UNSLOTH_URL` | URL do servidor de modelos compatível com OpenAI. Quando ausente, utiliza `UNSLOTH_URL`; se ambas estiverem ausentes, o padrão é `http://127.0.0.1:8888/v1`. |
| `LICITA_UNSLOTH_KEY` | Chave de acesso ao servidor de modelos. Quando ausente, utiliza `API_UNSLOTH`. |
| `LICITA_UNSLOTH_RAG_KB_ID` | ID da base de conhecimento do Unsloth a ser consultada. Quando vazia ou ausente, nenhuma requisição envia `rag_scope` e o RAG permanece desativado. |
| `LICITA_UNSLOTH_RAG_TOP_K` | Quantidade padrão de trechos recuperados pelo RAG (1 a 20; padrão: 5). Só tem efeito quando o ID da base está configurado. |
| `AI_TIMEOUT_SECONDS` | Timeout geral das chamadas de IA. O valor recomendado para a configuração atual é 1200 segundos. |
| `VITE_API_URL` | URL-base da API usada na compilação do front-end. |

Para habilitar a base de conhecimento **Licitação**, obtenha o `kb_id` no endpoint de listagem de bases do Unsloth e configure `LICITA_UNSLOTH_RAG_KB_ID` no ambiente do serviço do backend. O backend acrescenta explicitamente `rag_scope` às chamadas da fila e da API pontual, com `autoinject: true` e `default_top_k` configurável. Na etapa `CONSULTA_HABILITACAO`, a pesquisa na web permanece habilitada e o modo thinking também é ativado; quando o `kb_id` estiver configurado, a mesma chamada poderá consultar a base de conhecimento pelo RAG. A configuração é exclusivamente no servidor: o navegador não pode escolher outro `kb_id`. Sem essa variável, o payload permanece sem `rag_scope` e o Unsloth não consulta a base. Após alterar as variáveis, reinicie o serviço do backend e o worker da fila.

### SMTP e destinatário

| Variável | Finalidade |
| --- | --- |
| `SMTP_HOST` | Servidor SMTP. |
| `SMTP_PORT` | Porta SMTP. |
| `SMTP_USERNAME` | Usuário de autenticação SMTP. |
| `SMTP_PASSWORD` | Senha SMTP. |
| `SMTP_FROM` | Endereço remetente dos e-mails. |
| `LICITA_EMAIL_ALLOWED_DOMAINS` | Lista de domínios permitidos, separados por vírgula. Quando vazia, usa a lista padrão Gmail, Hotmail, Outlook e domínios `sp.gov.br`. Quando configurada, substitui integralmente a lista padrão. |

Não é exigida confirmação do endereço por código. O sistema valida o formato do e-mail e aplica a allowlist estrita.

### Rate limit e proxy reverso

| Variável | Finalidade |
| --- | --- |
| `LICITA_TRUSTED_PROXY_CIDRS` | CIDRs dos proxies reversos confiáveis, separados por vírgula. Configure somente os endereços reais do proxy que conecta diretamente à API. |
| `LICITA_METRICS_TOKEN` | Token bearer obrigatório para acessar `/metrics`. Sem configuração, o endpoint permanece desativado. |
| `LICITA_IA_RATE_LIMIT` | Limite de chamadas pontuais por identidade de cliente, persistido no SQLite. |
| `LICITA_QUEUE_RATE_LIMIT` | Limite de criação de pedidos por IP, persistido no SQLite. |
| `LICITA_QUEUE_EMAIL_RATE_LIMIT` | Limite de criação de pedidos por e-mail, persistido no SQLite. |
| `LICITA_QUEUE_DIR` | Diretório de persistência dos jobs, SQLite e arquivos ZIP, conforme `fila.py`. |
| `LICITA_QUEUE_RETENTION_DAYS` | Retenção padrão de arquivos de pedidos concluídos. Padrão: 7 dias. |
| `LICITA_ADMIN_PASSWORD` | Senha de login do painel administrativo. |
| `LICITA_ADMIN_TOKEN_SECRET` | Segredo HMAC independente e obrigatório para assinar tokens de sessão administrativa. Não use a senha administrativa como segredo. |
| `LICITA_IA_ITEM_ALLOWED_ORIGINS` | Origens permitidas para a rota pontual `/api/ia/item`, separadas por vírgula. Padrão: GitHub Pages e localhost de desenvolvimento. |
| `LICITA_IA_ITEM_RATE_LIMIT` | Limite de chamadas pontuais de IA por IP. Padrão: 5 por janela. |
| `LICITA_IA_ITEM_RATE_WINDOW` | Janela de rate limit da rota pontual de IA, em segundos. Padrão: 60. |
| `LICITA_IA_ITEM_MAX_PROMPT_CHARS` | Limite de caracteres do prompt de auditoria por item. Padrão: 100.000. |
| `LICITA_REQUEST_MAX_BYTES` | Limite do corpo total de `/api/gerar-fase-preparatoria`. Padrão: 40 MiB. |
| `LICITA_DADOS_USUARIO_MAX_BYTES` | Limite serializado dos dados do formulário. Padrão: 22 MiB. |
| `LICITA_DOCUMENT_MAX_BYTES` | Limite individual de arquivo enviado. Padrão: 15 MiB. |
| `LICITA_PDF_MAX_PAGES` | Máximo de páginas de PDF processadas para OCR/contexto. Padrão: 25. |

O endpoint `/metrics` exige `Authorization: Bearer <LICITA_METRICS_TOKEN>`. As métricas incluem contagem de jobs por status, duração e quantidade de execuções por etapa, falhas categorizadas, requisições HTTP e uso de tokens de IA. Não são expostos e-mails nem identificadores individuais de pedidos.

A rota `/api/ia/item` confere o cabeçalho `Origin`, limita chamadas por IP e rejeita prompts acima do limite com HTTP 422. A verificação de origem reduz chamadas disparadas por páginas de terceiros, mas não equivale à autenticação: clientes HTTP não-browser podem forjar esse cabeçalho. Para uma barreira forte contra consumo deliberado da GPU, mantenha rate limit também no proxy reverso ou integre um desafio/token de acesso antes de ampliar a exposição pública.

Não confie em `X-Forwarded-For` de clientes que não pertençam a `LICITA_TRUSTED_PROXY_CIDRS`. O Uvicorn também deve receber apenas os headers de proxy da infraestrutura confiável.

### Worker e retenção

| Variável | Finalidade |
| --- | --- |
| `LICITA_QUEUE_HEARTBEAT_SECONDS` | Intervalo do heartbeat de jobs em processamento. Padrão: 45 segundos. |
| `LICITA_QUEUE_STALE_PROCESSING_SECONDS` | Tempo sem heartbeat para considerar um job órfão. Padrão: 300 segundos. |
| `LICITA_QUEUE_SHUTDOWN_TIMEOUT_SECONDS` | Tempo máximo de espera para encerramento gracioso do worker. Padrão: 1250 segundos. |
| `LICITA_QUEUE_WORKERS` | Quantidade de workers concorrentes da fila, limitada a 1–4. Padrão: 1; aumente somente após validar concorrência de inferência, memória e estabilidade do Unsloth. |
| `LICITA_OCR_CONCURRENCY` | Concorrência máxima de processamentos de contexto/OCR. Limitada a 2. Padrão: 1. |

Os arquivos da fila e os ZIPs precisam estar em volume persistente, com permissões de leitura e escrita para o usuário do serviço. O procedimento de backup deve incluir o diretório inteiro da fila, inclusive `queue.sqlite3`, `queue.sqlite3-wal`, `queue.sqlite3-shm` e os arquivos JSON. Antes de copiar o banco, prefira o mecanismo de backup do SQLite ou interrompa o serviço para garantir consistência.

## Fluxo de geração

1. O front-end envia e-mail, instruções e dados estruturados do formulário.
2. O backend valida o formato do endereço e aplica a lista de domínios permitidos quando `LICITA_EMAIL_ALLOWED_DOMAINS` estiver configurada. Não há confirmação por código.
3. O backend monta as etapas e prompts. O cliente não pode substituir o prompt ou o schema.
As modalidades Dispensa por e-mail (`DISPENSA_EMAIL`) e Dispensa com lances na BLL (`DISPENSA_BLL`) seguem a mesma geração da fase preparatória (DFD, ETP e TR); não há documento autônomo de contratação direcionada a fornecedor específico.
4. A consulta de habilitação retorna texto livre, incorporado ao contexto das etapas seguintes. A geração do DFD, ETP e TR retorna dados estruturados conforme os JSON Schemas definidos pelo servidor.
5. DFD, ETP e TR são gerados em etapas separadas; ETP recebe DFD e TR recebe DFD e ETP.
6. DFD, ETP e TR passam por revisões específicas por documento, que corrigem somente o necessário e preservam trechos adequados. O worker monta os DOCX e o ZIP depois das revisões. Falhas ao inserir tabelas ou imagens interrompem a geração.
7. O ZIP é enviado por e-mail e permanece disponível na fila durante o período de retenção para download autenticado. O acompanhamento encerra a consulta quando o job foi removido ou retorna 404.

Tokens de status e confirmação são enviados em cabeçalhos, não na URL. O token de status deve ser tratado como credencial: não o grave em logs nem o compartilhe.

## Geração e entrega dos documentos

Não há etapa manual de revisão ou aprovação na interface. Após a geração, a IA revisa DFD, ETP e TR em três etapas sequenciais e independentes. Cada revisão recebe o documento correspondente e os resumos de referência necessários para conferir a coerência entre as fases.

A revisão retorna somente os campos que efetivamente precisam de correção. O backend aplica essas alterações ao documento original e preserva integralmente os demais campos; quando não há problema objetivo, a IA retorna uma lista vazia. Esse formato reduz a geração redundante de texto e o consumo de contexto de saída. A montagem dos DOCX e o envio do ZIP ocorrem depois das três revisões. A revisão por IA não certifica a legalidade dos documentos nem substitui a conferência do servidor responsável antes do uso.

## PDF.js e política de Content Security Policy

A importação de PDFs usa `@bundled-es-modules/pdfjs-dist` e fornece explicitamente o worker do navegador por `GlobalWorkerOptions.workerSrc`. O aviso de `eval` emitido pelo Rolldown vem do caminho de compatibilidade do worker para Node.js na dependência; no navegador, o PDF.js usa a URL do worker e o carregamento por script, sem depender desse caminho de `eval("require")`. Não adicione `'unsafe-eval'` à CSP apenas para suprimir esse aviso. A política de produção deve continuar restritiva e ser validada com a importação real de PDFs.

A versão instalada de `@bundled-es-modules/pdfjs-dist` é `3.6.172-alpha.1`, dentro da faixa afetada pelo [CVE-2024-4367](https://github.com/mozilla/pdf.js/security/advisories/GHSA-wgrm-67xf-hhpq). O aviso oficial classifica o problema como execução de JavaScript arbitrário ao abrir PDF malicioso quando `isEvalSupported` permanece habilitado e indica `isEvalSupported: false` como mitigação; a correção definitiva está disponível a partir de `pdfjs-dist` `4.2.67`. A abertura de documentos agora usa essa mitigação. Planeje uma atualização controlada para uma versão oficial corrigida, validando worker, importação de PDFs e build antes de remover a opção.

## Desenvolvimento e testes

Na pasta `LICITA.AI`:

```bash
npm ci
npm test
npm run build
node tests/dist-smoke.mjs
```

Para o backend, instale as dependências de `requirements.txt` e execute:

```bash
python -m unittest discover -s tests/backend -p 'test_*.py' -v
```

Cada aplicação possui workflow próprio, com jobs independentes para frontend e backend. Na LICITA.AI, o frontend executa testes unitários, build e smoke test; o backend executa os testes da API e a auditoria de dependências. MontaEdital, Enviador de Atas e Contratos, Gerador de Extrato e Biblioteca Municipal também têm workflows e badges próprios, cada um executando o build do seu frontend e os testes do seu backend. O workflow de validação de pull requests executa os mesmos testes dos cinco sistemas em conjunto, com jobs separados por aplicação. O agregador da raiz possui smoke test de integração no CI e no preflight de deploy.

## Deploy e rollback

1. Faça a alteração por branch e Pull Request.
2. Aguarde os jobs de validação concluírem com sucesso.
3. A publicação do Pages e o deploy do FastAPI são acionados a partir do SHA que passou nos testes.
4. Verifique o estado do deploy, `/health`, os namespaces da API e os headers CORS.
5. Em falha, interrompa novas publicações, restaure o último SHA conhecido como funcional e faça rollback do código pelo fluxo de deploy da infraestrutura. Preserve o diretório persistente da fila e os ZIPs; não remova jobs em processamento durante o rollback.

O repositório não contém segredos de deploy. O webhook de deploy e a URL pública da API permanecem configurados como secrets do GitHub Actions.


## Configuração por município

O município ativo é selecionado pelo backend com `LICITA_MUNICIPIO_ID`; se a variável não estiver definida, usa `municipio_padrao` de `config/municipios.json`. A configuração inclui:

- Nome, UF, decreto, endereço, telefone e e-mail público do setor.
- Textos municipais para cláusulas e modelos de instruções.
- Limite ME/EPP em centavos, centralizado e retornado pela API pública `/api/configuracao`.
- Diretório e nomes dos modelos DOCX de DFD, ETP e TR.

Para cadastrar outro município, adicione um identificador em `config/municipios.json`, seus campos/textos e um diretório de modelos relativo à pasta LICITA.AI. Configure `LICITA_MUNICIPIO_ID` no serviço e reinicie o backend. O frontend carrega os dados públicos da API e usa o limite configurado para cálculos, mensagens e prompts. A configuração padrão permanece São Francisco/SP.


## Observabilidade e retry

O endpoint Prometheus `/metrics` expõe contadores de requisições HTTP e de completions de IA, duração acumulada e tokens de prompt/resposta/total quando o provedor informa `usage`. Os logs de etapa incluem job, request, etapa, modelo e duração, sem registrar prompts ou respostas integrais. Falhas de validação e geração de documentos são permanentes; timeout, conexão, HTTP 5xx e rate limit são retentáveis.
