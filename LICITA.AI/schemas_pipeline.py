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
        "JUSTIFICATIVA_MODALIDADE",
        "MERCADO",
        "SOLUCAO",
        "JUSTIFICATIVA_CRITERIOS",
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


# Fonte única de requisitos de extensão: o prompt e a validação do backend consomem
# estas mesmas metas para evitar divergência entre o que se solicita e o que se aceita.
ESPEC_CAMPOS = {
    "DFD": {
        "JUSTIFICATIVA": {
            "min_paragrafos": 6,
            "min_palavras_paragrafo": 90,
            "roteiro": [
                "contexto institucional e atribuições da secretaria demandante",
                "problema concreto e necessidade administrativa ligados ao objeto",
                "público atendido e serviços públicos afetados",
                "consequências administrativas e operacionais da não contratação",
                "alinhamento ao planejamento, ao PAC e ao art. 18 da Lei nº 14.133/2021, conforme os dados",
                "interesse público, economicidade e continuidade administrativa",
            ],
        },
        "ESTIMATIVA_QUANTIDADES": {
            "min_paragrafos": 2,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "necessidade que origina as quantidades e unidades solicitadas",
                "memória de cálculo, fontes, período de referência e premissas efetivamente disponíveis",
            ],
        },
        "RESULTADOS_ESPERADOS": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "entregas ou resultados diretamente relacionados ao objeto",
                "efeitos esperados sobre a prestação do serviço público e os usuários",
                "critérios qualitativos ou indicadores verificáveis, sem inventar metas numéricas",
            ],
        },
    },
    "ETP": {
        "SUBCONTRATACAO_ETP": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": ["decisão sobre subcontratação, fundamento técnico, riscos e proporcionalidade"],
        },
        "ME_EPP_ETP": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "enquadramento jurídico à luz da LC nº 123/2006 e do valor/objeto informado",
                "análise de exclusividade, cota reservada ou ampla concorrência conforme os dados",
                "efeitos da decisão sobre competitividade, parcelamento e participação empresarial",
            ],
        },
        "JUSTIFICATIVA_PAC": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": ["situação do objeto no planejamento, providência adotada e motivação baseada nos dados"],
        },
        "JUSTIFICATIVA_MODALIDADE": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": [
                "identificação inequívoca da modalidade ou forma de seleção escolhida pelo usuário",
                "motivação informada pelo usuário e vantagens positivas pertinentes à forma selecionada e ao objeto",
                "fundamentação jurídica e administrativa sem presumir fatos, enquadramentos ou requisitos não informados",
            ],
        },
        "MERCADO": {
            "min_paragrafos": 7,
            "min_palavras_paragrafo": 100,
            "roteiro": [
                "delimitação da necessidade e dos requisitos funcionais da solução",
                "alternativa de atendimento por aquisição, locação, serviço ou outra forma pertinente",
                "pluralidade de soluções e práticas usuais de mercado compatíveis com o objeto",
                "vantagens e limitações técnicas das alternativas consideradas",
                "impactos operacionais, logísticos, de manutenção e de ciclo de vida",
                "riscos, dependências e condições que afetam a escolha",
                "justificativa comparativa da solução mais adequada, distinguindo fatos de premissas gerais",
            ],
        },
        "JUSTIFICATIVA_CRITERIOS": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": [
                "identificação inequívoca do critério de julgamento escolhido pelo usuário",
                "motivação informada pelo usuário e vantagens positivas pertinentes ao critério e ao objeto",
                "coerência com os itens e, quando aplicável, com os lotes efetivamente cadastrados",
            ],
        },
        "SOLUCAO": {
            "min_paragrafos": 6,
            "min_palavras_paragrafo": 100,
            "roteiro": [
                "descrição integrada da solução e sua aderência à necessidade",
                "componentes, entregas e condições essenciais do ciclo de vida",
                "implantação, fornecimento ou prestação e articulação operacional",
                "suporte, manutenção, assistência e garantias quando pertinentes",
                "compatibilidade, continuidade, riscos e medidas de mitigação",
                "justificativa da escolha em relação às alternativas de mercado",
            ],
        },
        "CRITERIOS_SUSTENTABILIDADE": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "impactos ambientais relevantes associados ao objeto",
                "durabilidade, eficiência no uso de recursos e logística reversa quando aplicáveis",
                "descarte, destinação final e meios proporcionais de verificação",
            ],
        },
        "PROVIDENCIAS_CONT": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "providências prévias à contratação e organização dos responsáveis",
                "capacitação, gestão e fiscalização necessárias à execução",
                "controles, recebimento, tratamento de ocorrências e mitigação de riscos",
            ],
        },
        "CORRELATAS_INTER": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": ["relações com contratações, estruturas ou serviços existentes e seus efeitos na execução"],
        },
        "JUSTIFICATIVA_ESTIMATIVA": {
            "min_paragrafos": 2,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "metodologia e fontes utilizadas para formar a estimativa",
                "premissas, limitações e tratamento dos dados, sem reproduzir preços unitários ou subtotais",
            ],
        },
        "GARANTIAS_ETP": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "necessidade de garantia contratual ou motivação para sua dispensa",
                "garantia de proposta, quando cabível, e efeitos sobre a competitividade",
                "assistência técnica, garantia do produto/serviço e riscos cobertos",
            ],
        },
        "VISTORIA_ETP": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": ["necessidade ou dispensa da vistoria, nexo com o objeto e proporcionalidade"],
        },
        "AMOSTRA_ETP": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 70,
            "roteiro": ["necessidade ou dispensa da amostra, riscos avaliados e critérios objetivos"],
        },
        "PARCELAMENTO": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "viabilidade técnica de divisão do objeto e autonomia das parcelas",
                "efeitos sobre competitividade, economia de escala e gestão contratual",
                "motivação da adjudicação por item, lote ou global à luz dos dados",
            ],
        },
        "CONCLUSAO": {
            "min_paragrafos": 3,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "síntese da necessidade, adequação da solução e atendimento dos requisitos",
                "viabilidade técnica, econômica e administrativa e riscos remanescentes",
                "providências pendentes e conclusão motivada sobre o prosseguimento",
            ],
        },
    },
    "TR": {
        "OBRIGACOES_CONTRATADA": {
            "min_itens": 10,
            "max_itens": 30,
            "min_palavras_item": 25,
            "max_palavras_item": 40,
            "roteiro": [
                "deveres específicos do objeto e das entregas",
                "padrões de qualidade e documentação que possam ser conferidos",
                "comunicação de ocorrências, correção de falhas e cooperação com a fiscalização",
                "critérios objetivos de comprovação do cumprimento de cada obrigação",
            ],
        },
        "GARANTIAS_TR": {
            "min_paragrafos": 2,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "prazo, abrangência e condições da garantia efetivamente prevista",
                "acionamento, atendimento, correção e responsabilidades durante a garantia",
            ],
        },
        "EXECUCAO": {
            "min_paragrafos": 5,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "forma de início da execução e emissão das ordens pertinentes",
                "sequência operacional das entregas ou atividades",
                "prazos e condições informados para execução e atendimento",
                "recebimento, conferência, fiscalização e critérios de aceite",
                "tratamento de desconformidades, correção e registro das ocorrências",
            ],
        },
        "LOCAL": {
            "min_paragrafos": 1,
            "min_palavras_paragrafo": 60,
            "roteiro": ["local e condições de entrega/execução, sem criar endereço ou horário não informado"],
        },
        "AMOSTRA_TR": {
            "min_paragrafos": 4,
            "min_palavras_paragrafo": 80,
            "roteiro": [
                "momento, prazo e forma de apresentação conforme os dados",
                "responsáveis, local e procedimento de avaliação",
                "critérios técnicos objetivos de aprovação ou rejeição",
                "registro do resultado, consequências e convocação subsequente",
            ],
        },
    },
}


def _instrucoes_densidade_documento(nome: str, campos: tuple[str, ...] | list[str] | None = None) -> str:
    """Gera as instruções de extensão diretamente da fonte usada pelo validador."""
    especificacoes = ESPEC_CAMPOS.get(nome, {})
    ativos = set(campos) if campos is not None else set(especificacoes)
    instrucoes = []
    for campo, especificacao in especificacoes.items():
        if campo not in ativos:
            continue
        roteiro = "; ".join(especificacao.get("roteiro", []))
        if "min_itens" in especificacao:
            instrucoes.append(
                f"{campo}: de {especificacao['min_itens']} a {especificacao['max_itens']} itens, "
                f"cada um com {especificacao['min_palavras_item']} a {especificacao['max_palavras_item']} palavras. "
                f"Roteiro: {roteiro}."
            )
        else:
            instrucoes.append(
                f"{campo}: no mínimo {especificacao['min_paragrafos']} parágrafo(s), "
                f"cada parágrafo com pelo menos {especificacao['min_palavras_paragrafo']} palavras, "
                f"separados por uma linha em branco. Roteiro, na ordem indicada: {roteiro}."
            )
    return "\n".join(instrucoes)




_FASE_PREPARATORIA_SYSTEM_PROMPT = "\n\n".join([
    "Você é um especialista sênior em planejamento de contratações públicas brasileiras. Use a pesquisa web e a consulta de habilitação já incorporadas ao contexto, sem repetir a pesquisa web nesta etapa. ",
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


def _json_schema_expansao_documento(nome: str, campos: list[str] | tuple[str, ...]) -> dict:
    """Schema estrito restrito aos campos que precisam ser aprofundados."""
    permitidos = set(_campos_documento(nome))
    campos = list(dict.fromkeys(campos))
    if nome not in _FASE_PREPARATORIA_CAMPOS or not campos or any(campo not in permitidos for campo in campos):
        raise ErroPermanente("Campos inválidos para expansão documental.")
    return _response_format_estrito(
        "expansao_" + nome.casefold(),
        {
            "type": "object",
            "properties": {
                campo: _schema_campo_documento(campo, exigir_texto=True)
                for campo in campos
            },
            "required": campos,
            "additionalProperties": False,
        },
    )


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
