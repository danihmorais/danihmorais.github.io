from __future__ import annotations

from fila_pipeline import ErroPermanente
from prompts_compartilhados import AUDITORIA_MARCAS_SYSTEM_PROMPT, DIRETRIZ_ATESTADOS_CAPACIDADE_TECNICA, REGRAS_GERAIS_SYSTEM_PROMPT


# Esquema estrito exigido pela montagem unificada DFD + ETP + TR.
_FASE_PREPARATORIA_CAMPOS = {
    "DFD": (
        "OBJETO",
        "TIPO_OBJ",
        "JUSTIFICATIVA",
        "ESTIMATIVA_QUANTIDADES",
        "RESULTADOS_ESPERADOS",
    ),
    "ETP": (
        "REQUISITOS_ETP",
        "SUBCONTRATACAO_ETP",
        "ME_EPP_ETP",
        "JUSTIFICATIVA_PAC",
        "MERCADO",
        "SOLUCAO",
        "CRITERIOS_SUSTENTABILIDADE",
        "PROVIDENCIAS_CONT",
        "CORRELATAS_INTER",
        "JUSTIFICATIVA_ESTIMATIVA",
        "GARANTIAS_ETP",
        "VISTORIA_ETP",
        "AMOSTRA_ETP",
        "PARCELAMENTO",
        "CONCLUSAO",
    ),
    "TR": (
        "REQUISITOS_TR",
        "OBRIGACOES_CONTRATADA",
        "GARANTIAS_TR",
        "EXECUCAO",
        "PRAZO_EXEC",
        "LOCAL",
        "AMOSTRA_TR",
    ),
}


def _campos_documento(
    nome: str,
    exigir_amostra_tr: bool = True,
    incluir_pagamento_etapas: bool = False,
) -> tuple[str, ...]:
    campos = list(_FASE_PREPARATORIA_CAMPOS[nome])
    if nome == "TR":
        if incluir_pagamento_etapas:
            campos.insert(campos.index("AMOSTRA_TR"), "PAGAMENTO")
        if not exigir_amostra_tr:
            campos.remove("AMOSTRA_TR")
    return tuple(campos)


_FASE_PREPARATORIA_SYSTEM_PROMPT = "\n\n".join([
    "Você é um especialista sênior em planejamento de contratações públicas brasileiras. Use a pesquisa web e a consulta de habilitação já incorporadas ao contexto, sem repetir a pesquisa web nesta etapa. Você também dispõe da knowledge base legislativa do servidor MCP unsloth_kb: consulte list_unsloth_knowledge_bases para identificar bases e escopos e, quando a fundamentação jurídica ou normativa do documento exigir, use search_unsloth_kb com consultas específicas sobre o objeto e sobre a etapa documental atual (DFD, ETP ou TR). Confronte os resultados com os dados do processo e as referências fornecidas; diferencie texto legal, orientação e entendimento. Não invente dispositivos, números de artigos, trechos, vigência ou resultados. Se a base estiver indisponível ou não trouxer evidência útil, declare a limitação no raciocínio de elaboração e não afirme que a consultou.",
    REGRAS_GERAIS_SYSTEM_PROMPT,
    DIRETRIZ_ATESTADOS_CAPACIDADE_TECNICA,
    "Priorize a Lei nº 14.133/2021, a LC nº 123/2006 e fontes oficiais identificadas. Diferencie obrigação legal de recomendação e preserve a proporcionalidade e a competitividade. Não crie exigências de habilitação sem base jurídica e relação concreta com o objeto.",
    "Na revisão documental, preserve a redação adequada e os campos sem problema; corrija somente o campo afetado por erro objetivo, omissão relevante, contradição ou incompatibilidade. Se não houver base segura, mantenha o dado original e não invente solução. No TR, mantenha os documentos adicionais do ETP com os mesmos nomes e na mesma ordem.",
    "Responda exclusivamente com objeto JSON válido conforme o esquema solicitado, sem Markdown, cercas de código, comentários ou texto externo. Nas etapas de geração, todos os campos textuais devem conter strings não vazias. Nas revisões, retorne somente o objeto correcoes previsto no esquema, com exatamente todas as propriedades permitidas: use null para cada campo sem alteração e o texto final integral para cada campo corrigido. Não retorne lista de correções nem lista vazia."
]).strip()


def _schema_campo_documento(campo: str, *, nullable: bool = False, exigir_texto: bool = False) -> dict:
    texto = {"type": "string", **({"minLength": 1} if exigir_texto else {})}
    if campo != "REQUISITOS_TR":
        if nullable:
            return {"type": ["string", "null"], **({"minLength": 1} if exigir_texto else {})}
        return texto

    item = {
        "type": "object",
        "properties": {
            "nome": {"type": "string", "minLength": 1},
            "justificativa": {"type": "string", "minLength": 1},
        },
        "required": ["nome", "justificativa"],
        "additionalProperties": False,
    }
    return {
        "type": ["array", "null"] if nullable else "array",
        "items": item,
        "maxItems": 30,
    }


def _requisitos_tr_validos(valor) -> bool:
    if not isinstance(valor, list) or len(valor) > 30:
        return False
    for item in valor:
        if not isinstance(item, dict) or set(item) != {"nome", "justificativa"}:
            return False
        if not isinstance(item.get("nome"), str) or not item["nome"].strip():
            return False
        if not isinstance(item.get("justificativa"), str) or not item["justificativa"].strip():
            return False
    return True


def _campo_documento_valido(campo: str, valor) -> bool:
    if campo == "REQUISITOS_TR":
        return _requisitos_tr_validos(valor)
    return isinstance(valor, str) and bool(valor.strip())


def _json_schema_fase_preparatoria(
    exigir_amostra_tr: bool = True,
    incluir_pagamento_etapas: bool = False,
) -> dict:
    """Contrato JSON Schema estrito para a resposta integrada DFD/ETP/TR.

    Sem exigência de amostra, AMOSTRA_TR sai do contrato: o texto é fixo e não passa pela IA.
    """
    blocos = {}
    for nome in _FASE_PREPARATORIA_CAMPOS:
        campos = _campos_documento(nome, exigir_amostra_tr, incluir_pagamento_etapas)
        blocos[nome] = {
            "type": "object",
            "properties": {campo: _schema_campo_documento(campo) for campo in campos},
            "required": list(campos),
            "additionalProperties": False,
        }

    return {
        "type": "json_schema",
        "json_schema": {
            "name": "fase_preparatoria",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": blocos,
                "required": list(_FASE_PREPARATORIA_CAMPOS),
                "additionalProperties": False,
            },
        },
    }


def _json_schema_documento(
    nome: str,
    exigir_amostra_tr: bool = True,
    incluir_pagamento_etapas: bool = False,
) -> dict:
    if nome not in _FASE_PREPARATORIA_CAMPOS:
        raise ErroPermanente("Documento sem esquema JSON configurado.")
    campos = _campos_documento(nome, exigir_amostra_tr, incluir_pagamento_etapas)
    bloco = {
        "type": "object",
        "properties": {campo: _schema_campo_documento(campo, exigir_texto=True) for campo in campos},
        "required": list(campos),
        "additionalProperties": False,
    }
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "documento_" + nome.casefold(),
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {nome: bloco},
                "required": [nome],
                "additionalProperties": False,
            },
        },
    }


_JSON_ESTRUTURADO_SYSTEM_PROMPT = "\n\n".join([
    "Você é um assistente jurídico-administrativo especializado em contratações públicas brasileiras.",
    REGRAS_GERAIS_SYSTEM_PROMPT,
    "Esta é uma tarefa de redação ou extração sobre o texto fornecido. Não use ferramentas nem faça pesquisa. Responda exclusivamente com objeto JSON válido conforme o esquema solicitado, sem Markdown, cercas de código ou texto externo."
]).strip()


def _response_format_estrito(nome: str, schema: dict) -> dict:
    """Envelope response_format (json_schema estrito) no formato OpenAI-compatível."""
    return {"type": "json_schema", "json_schema": {"name": nome, "strict": True, "schema": schema}}


def _json_schema_correcao_documento(
    nome: str,
    exigir_amostra_tr: bool = True,
    incluir_pagamento_etapas: bool = False,
) -> dict:
    """Schema estrito com uma única propriedade por campo revisável."""
    if nome not in _FASE_PREPARATORIA_CAMPOS:
        raise ErroPermanente("Documento sem esquema de revisão configurado.")
    campos = list(_campos_documento(nome, exigir_amostra_tr, incluir_pagamento_etapas))
    return _response_format_estrito(
        "correcoes_documento_" + nome.casefold(),
        {
            "type": "object",
            "properties": {
                "correcoes": {
                    "type": "object",
                    "properties": {
                        campo: _schema_campo_documento(campo, nullable=True, exigir_texto=True)
                        for campo in campos
                    },
                    "required": campos,
                    "additionalProperties": False,
                }
            },
            "required": ["correcoes"],
            "additionalProperties": False,
        },
    )


def _json_schema_pagamento_etapas() -> dict:
    """Contrato JSON Schema estrito da revisão do pagamento por etapas."""
    return _response_format_estrito(
        "pagamento_etapas",
        {
            "type": "object",
            "properties": {"PAGAMENTO": {"type": "string"}},
            "required": ["PAGAMENTO"],
            "additionalProperties": False,
        },
    )


def _json_schema_itens_tr() -> dict:
    """Contrato JSON Schema estrito da extração de itens de um TR anterior.

    Os campos são texto (como aparecem no documento) ou null quando não informados; a soma é
    refeita em Python com aritmética decimal.
    """
    texto_ou_nulo = {"type": ["string", "null"]}
    item = {
        "type": "object",
        "properties": {
            "numero": texto_ou_nulo,
            "descricao": texto_ou_nulo,
            "quantidade": texto_ou_nulo,
            "valor_unitario": texto_ou_nulo,
            "valor_total": texto_ou_nulo,
        },
        "required": ["numero", "descricao", "quantidade", "valor_unitario", "valor_total"],
        "additionalProperties": False,
    }
    return _response_format_estrito(
        "itens_tr_anterior",
        {
            "type": "object",
            "properties": {
                "todos_itens_identificados": {"type": "boolean"},
                "itens": {"type": "array", "items": item},
            },
            "required": ["todos_itens_identificados", "itens"],
            "additionalProperties": False,
        },
    )


def _schema_objeto_estrito(propriedades: dict, obrigatorios: list[str], nome: str) -> dict:
    return _response_format_estrito(
        nome,
        {
            "type": "object",
            "properties": propriedades,
            "required": obrigatorios,
            "additionalProperties": False,
        },
    )


def _json_schema_auditoria_marcas() -> dict:
    item = _schema_objeto_estrito(
        {
            "numero": {"type": "string", "minLength": 1},
            "marca_identificada": {"type": "string"},
            "nome_revisado": {"type": "string", "minLength": 1},
            "motivo": {"type": "string", "minLength": 1},
        },
        ["numero", "marca_identificada", "nome_revisado", "motivo"],
        "item_auditoria_marca",
    )["json_schema"]["schema"]
    return _schema_objeto_estrito(
        {"itens": {"type": "array", "items": item}},
        ["itens"],
        "auditoria_marcas",
    )
