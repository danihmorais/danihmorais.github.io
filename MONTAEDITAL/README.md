# MONTAEDITAL

## Número do processo

Na etapa **Processo e Sessão**, digite o número tradicional (por exemplo, `42/2026` ou `123/2026`) ou cole o número do SEI Cidades (por exemplo, `3549003.429.00000001/2025-24`).

Ao sair do campo com apenas dois ou três dígitos, o sistema completa o ano atual. Com 24 dígitos seguidos, aplica a pontuação do SEI automaticamente. A validação confere a estrutura, sem consultar o SEI nem calcular os dígitos verificadores. O número da modalidade continua no formato tradicional.

## Verificação local

Na pasta MONTAEDITAL, execute `npm ci`, `npm run build` e `node --test tests/*.test.mjs` (Node.js 24). Para testar a geração de documentos com as dependências de requirements.txt instaladas, execute `python -m unittest discover -s tests`.
