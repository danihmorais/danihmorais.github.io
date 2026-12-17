# Gerador de Extrato de Atas e Contratos

Aplicação web para transformar PDFs de **Atas de Registro de Preços** e **Contratos** em extratos `.docx` padronizados.

## O que faz

- recebe vários PDFs de fornecedores em uma única operação;
- identifica, por documento, modalidade, instrumento e respectivos números;
- extrai processo, objeto, contratada, CNPJ, valor, assinatura e vigência;
- permite conferir e corrigir os dados antes da exportação;
- calcula a vigência final a partir da vigência inicial e do prazo extraído;
- gera um único DOCX com todos os extratos selecionados;
- oferece visualização do PDF lado a lado com os campos extraídos;
- possui modo claro/escuro.

### Extração de números

A identificação do número da **ATA/CONTRATO** é contextual. O backend procura primeiro o número explicitamente associado ao título do instrumento e, em seguida, nas linhas imediatamente posteriores. Números de processo ou modalidade que aparecem antes do título não são usados como fallback para o número do instrumento.

Isso é importante em documentos como:

```text
Processo nº 76/2025 – Pregão Presencial nº 46/2025
ATA DE REGISTRO DE PREÇOS
ATA nº 01/2026
```

Nesse caso, o número do instrumento é `01/2026`, e não `76/2025` ou `46/2025`.

Em contratos por dispensa com adesão a uma ata, por exemplo, o contrato atual pode trazer **Contrato nº 59/2026**, **Processo nº 53/2026** e **Dispensa nº 15/2026**, enquanto a seção `REFERÊNCIA` informa **Ata nº 04/2026** e **Pregão Eletrônico nº 90010/2025**. Esses números pertencem a procedimentos diferentes e não podem ser intercambiados.

> PDFs escaneados sem camada de texto continuam dependendo de OCR para uma extração automática confiável.

## Arquitetura

- **Frontend:** React + TypeScript + Vite.
- **Backend:** FastAPI + Python.
- **PDF:** `pypdf`.
- **DOCX:** `python-docx`.
- **Modelo:** `modelo/EXTRATO.docx`.
- **API:** `/api/analyze` e `/api/generate-docx`.

O `main.py` mantém a API e a geração DOCX de `main_original.py`, mas direciona a leitura dos campos para `extractor.py`. A extração utiliza o texto integral do PDF e associa cada dado ao seu rótulo e à sua posição no documento; a seção `REFERÊNCIA` é tratada separadamente para não confundir a contratação atual com o pregão ou a ata de origem.

## Desenvolvimento local

### Backend

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload
```

### Frontend

```powershell
npm install
npm run dev
```

A URL da API pode ser definida por `VITE_API_URL`. Sem essa variável, o frontend usa `http://127.0.0.1:8000`.

## Fluxo de uso

1. informe setor, vigência inicial e data do extrato;
2. selecione um ou vários PDFs;
3. confira os campos identificados;
4. corrija manualmente qualquer campo que não tenha sido localizado;
5. clique em **Exportar DOCX**.

## Estrutura

```text
GERADOREXTRATO/
├── main.py                 # camada de extração contextual
├── main_original.py        # API e geração DOCX
├── modelo/EXTRATO.docx     # modelo de saída
├── src/                    # frontend React
├── requirements.txt        # dependências Python
└── package.json            # dependências e scripts do frontend
```
