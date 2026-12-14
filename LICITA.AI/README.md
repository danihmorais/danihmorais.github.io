# LICITA.AI

Aplicação web para preparação de documentos de contratação pública, com interface React/Vite, API FastAPI, fila de processamento e integração com o gateway LiteLLM pela API compatível com OpenAI.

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
| `LICITA_LITELLM_URL` | URL-base do gateway LiteLLM. Padrão: `https://servidor.tail7d4aa4.ts.net/litellm/v1`. |
| `LICITA_LITELLM_KEY` | Chave virtual do LiteLLM enviada no cabeçalho `Authorization: Bearer`. Obrigatória para chamadas de IA. |
| `LICITA_MODELO_GERACAO` | Identificador exato do modelo autorizado no LiteLLM para a fila documental. Obrigatório; não há seleção automática pelo primeiro modelo de `/models`. |
| `LICITA_LITELLM_WEB_SEARCH_MODE` | Modo de pesquisa web nativa: `auto` (padrão), `unsloth`, `chat` ou `responses`. Não configura nem contrata um mecanismo externo. |
| `LICITA_UNSLOTH_RAG_KB_ID` | Variável antiga mantida apenas para referência. Não é lida nem enviada ao LiteLLM; a integração RAG ainda não foi definida. |
| `LICITA_UNSLOTH_RAG_TOP_K` | Variável antiga mantida apenas para referência. Não é lida nem enviada ao LiteLLM; a integração RAG ainda não foi definida. |
| `LICITA_QUEUE_AI_TIMEOUT` | Timeout geral das chamadas de IA. O valor recomendado para a configuração atual é 1200 segundos. |
| `VITE_API_URL` | URL-base da API usada na compilação do front-end. |

A API e a fila usam a API Chat Completions do LiteLLM para as etapas comuns. As etapas de elaboração e consulta jurídica enviam `reasoning_effort: "high"`; o parâmetro solicita raciocínio ao gateway, que o traduz conforme o provedor e o modelo. O campo `reasoning_content` é conteúdo de resposta padronizado pelo LiteLLM, não um parâmetro de entrada. Modelos personalizados devem estar identificados no gateway com `model_info.supports_reasoning: true` quando suportarem raciocínio; consulte `/model_group/info` e configure `reasoning_effort_levels` quando o deployment aceitar somente níveis específicos.

A fila documental exige `LICITA_MODELO_GERACAO` com o identificador exato do modelo disponibilizado pelo LiteLLM. O worker não seleciona mais o primeiro item de `/models`, evitando que a ordem de retorno altere silenciosamente o modelo usado. Configure um modelo que suporte `reasoning_effort: "high"`, JSON Schema estrito, chamadas MCP e pesquisa web nativa para a etapa de consulta de habilitação. O modelo efetivamente usado é registrado em `ai_stage_completed` e no job. Nenhum parâmetro `rag_scope` é enviado: as variáveis antigas de RAG do Unsloth permanecem sem efeito até que a integração com os recursos de recuperação disponíveis no LiteLLM seja definida.

#### Pesquisa web nativa do provedor

A etapa `CONSULTA_HABILITACAO` solicita pesquisa pela própria infraestrutura do provedor selecionado. **Não usa Tavily, Perplexity, SearchAPI, `search_tools`, `websearch_interception` nem outro mecanismo externo de busca.** O modelo/provedor precisa oferecer pesquisa nativa; se não houver suporte identificado, a etapa falha explicitamente em vez de simular uma pesquisa ou retornar uma resposta sem fontes.

O modo `auto` (padrão) escolhe a integração pelo identificador do modelo:
- Unsloth/GGUF: envia `enable_tools: true` e `enabled_tools: ["web_search"]` ao endpoint Chat Completions do LiteLLM e consome o fluxo SSE do loop nativo de ferramentas até a resposta final. Não habilita Python nem terminal.
- OpenAI GPT e ChatGPT/Codex: usam o endpoint `/responses` do LiteLLM com a ferramenta nativa `web_search` e `reasoning.effort`. Modelos OpenAI dedicados à busca, como `gpt-5-search-api`, usam Chat Completions com `web_search_options: {}`. Para grupos `chatgpt/`, a knowledge base `unsloth_kb` é consultada antes por Chat Completions com o MCP do LiteLLM; a síntese retornada é incorporada à entrada da Responses API, que recebe somente a ferramenta nativa `web_search`.
- Anthropic/Claude, Gemini/Vertex AI e xAI/Grok: usa Chat Completions com `web_search_options: {}`, que o LiteLLM encaminha à busca nativa do respectivo provedor.

Quando o nome público do modelo não permite identificar o provedor, configure `LICITA_LITELLM_WEB_SEARCH_MODE`:
- `unsloth`: Unsloth com ferramenta nativa do servidor.
- `chat`: provedores/modelos compatíveis com pesquisa nativa via `web_search_options`.
- `responses`: modelos OpenAI comuns com pesquisa via Responses API.
- `auto`: detecção pelo nome do modelo (padrão).

O modo não instala nem chama um serviço de busca. A pesquisa pode gerar custos de uso do próprio provedor de IA. No Unsloth, a ferramenta precisa estar habilitada no servidor e a chave da API deve permanecer protegida; a requisição habilita somente `web_search`, não Python ou terminal. Consulte a [documentação de API do Unsloth](https://unsloth.ai/docs/basics/api) e a [documentação de Web Search do LiteLLM](https://docs.litellm.ai/docs/completion/web_search).

#### Knowledge base legislativa via MCP

Na etapa `CONSULTA_HABILITACAO`, o modelo também recebe acesso ao servidor MCP `unsloth_kb`, cadastrado no LiteLLM. Esse servidor disponibiliza a knowledge base de legislação de licitações e contratações públicas por meio das ferramentas `list_unsloth_knowledge_bases` e `search_unsloth_kb`.

O prompt orienta o modelo a:
1. Consultar `list_unsloth_knowledge_bases` para identificar as bases e os escopos disponíveis.
2. Pesquisar a legislação pertinente com `search_unsloth_kb`, usando consultas específicas e o escopo retornado pela listagem.
3. Na consulta de habilitação, confrontar os resultados da base com a pesquisa web nativa, verificando redação, vigência, aplicabilidade e fontes oficiais.
4. Nas gerações DFD, ETP e TR, consultar a base novamente quando a fundamentação jurídica ou normativa do documento exigir, considerando o objeto e a etapa atual.
5. Informar quando a base MCP estiver indisponível ou não trouxer evidência útil, sem inventar resultados ou alegar que foi consultada.

A chamada ao LiteLLM inclui o servidor MCP com `server_url: "litellm_proxy/mcp/unsloth_kb"` e `require_approval: "never"`, permitindo que o gateway execute automaticamente as ferramentas escolhidas pelo modelo. **A chave virtual usada pelo backend precisa ter permissão para acessar o servidor `unsloth_kb`**. O MCP está disponível nas etapas `CONSULTA_HABILITACAO`, `GERACAO_DFD`, `GERACAO_ETP`, `GERACAO_TR` e também na geração unificada. Nas gerações documentais, a resposta continua sujeita ao JSON Schema estrito; o resultado da consulta é usado como contexto para redigir os campos do documento. O MCP não é anexado às revisões, à auditoria de marcas, à etapa específica de pagamento ou a tarefas sem fundamentação legislativa.

Nas chamadas de consulta de habilitação que usam a Responses API de grupos `chatgpt/`, o MCP é consultado em uma chamada Chat Completions prévia, e somente a síntese textual é encaminhada à Responses API junto à pesquisa nativa. Nas gerações documentais estruturadas, a chamada envia o MCP junto ao contrato JSON Schema pelo endpoint Chat Completions do LiteLLM. O gateway converte as ferramentas MCP em chamadas de função e executa automaticamente os resultados antes de devolver a resposta final. Esse fluxo depende de o modelo configurado suportar tool calling.

O servidor MCP é configurado no LiteLLM, não no LICITA.AI. Se o nome/alias do servidor mudar, atualize a constante `server_label`/`server_url` em `fila_pipeline.py` e os testes correspondentes. Consulte a [documentação MCP do LiteLLM](https://docs.litellm.ai/docs/mcp).

Após alterar a configuração, reinicie o serviço do LiteLLM, o backend do LICITA.AI e o worker da fila.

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
O cancelamento de um pedido em processamento interrompe a conexão HTTP ativa com o provedor de IA, quando houver, e é verificado novamente antes de avançar para a próxima etapa ou enviar os documentos.\n\n| `LICITA_QUEUE_SHUTDOWN_TIMEOUT_SECONDS` | Tempo máximo de espera para encerramento gracioso do worker. Padrão: 1250 segundos. |
| `LICITA_QUEUE_WORKERS` | Quantidade de workers concorrentes da fila, limitada a 1–4. Padrão: 1; aumente somente após validar concorrência de inferência, memória e estabilidade do LiteLLM e dos servidores de inferência. |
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
8. O identificador e o token de acompanhamento são persistidos no `localStorage` para permitir retomar a consulta após fechar e reabrir a aba no mesmo navegador. O registro é removido quando o fluxo é encerrado pelo usuário ou quando o acompanhamento é descartado; o token deve ser tratado como credencial de acesso.

Tokens de status e confirmação são enviados em cabeçalhos, não na URL. O token de status deve ser tratado como credencial: não o grave em logs nem o compartilhe.

## Geração e entrega dos documentos

Não há etapa manual de revisão ou aprovação na interface. Após a geração, a IA revisa DFD, ETP e TR em três etapas sequenciais e independentes. Cada revisão recebe o documento correspondente e os resumos de referência necessários para conferir a coerência entre as fases.

A revisão retorna somente os campos que efetivamente precisam de correção. O backend aplica essas alterações ao documento original e preserva integralmente os demais campos; quando não há problema objetivo, a IA retorna `null` nos campos sem alteração. Esse formato reduz a geração redundante de texto e o consumo de contexto de saída.

Antes do envio, o backend abre os DOCX gerados dentro do ZIP e verifica a presença de DFD, ETP e TR. Quando os itens têm valores positivos, o envio é bloqueado se o ETP não contiver a estimativa calculada pela soma dos itens atuais. A verificação também procura, como conferências indicativas, a vigência, o prazo de refazimento, as condições de execução e o nome do município. Ausências literais nesses últimos campos geram alertas no e-mail, não bloqueio automático, pois a redação pode ter sido legitimamente reformulada. A verificação não substitui a análise jurídica e administrativa do processo.

A auditoria de marcas só aceita remoção quando a IA identifica explicitamente uma sequência como marca e o backend confirma que a operação retira apenas esse trecho, sem alterar os demais tokens da descrição. O e-mail de entrega lista cada marca removida, a descrição original e a resultante para conferência.

## PDF.js e política de Content Security Policy

A importação de PDFs usa `pdfjs-dist` oficial em módulos ES e fornece explicitamente o worker do navegador por `GlobalWorkerOptions.workerSrc`, importado como URL pelo Vite. A política de produção deve continuar restritiva e ser validada com a importação real de PDFs.

A dependência foi migrada para `pdfjs-dist` `4.2.67`, versão corrigida para o [CVE-2024-4367](https://github.com/mozilla/pdf.js/security/advisories/GHSA-wgrm-67xf-hhpq). A importação mantém `isEvalSupported: false` como defesa adicional. O worker é carregado como módulo ES; a validação de build e importação real de PDFs é obrigatória antes da publicação.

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
