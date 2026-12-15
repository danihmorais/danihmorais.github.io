import json
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

import config

INSTRUMENTO_TEXTO = {
    "CONTRATO": "Contrato Administrativo",
    "ATA": "Ata de Registro de Preços",
    "SEM_CONTRATO": "Dispensa de Licitação (Pequeno Valor)",
}

MODALIDADE_TEXTO = {
    "PREGAO_ELETRONICO": "Pregão Eletrônico",
    "DISPENSA_EMAIL": "Dispensa Eletrônica por E-mail",
    "DISPENSA_BLL": "Dispensa Eletrônica com Lances (BLL)",
    "PREGAO_PRESENCIAL": "Pregão Presencial",
}

CRITERIOS_TEXTO = {
    "ITEM": "Menor Preço por Item",
    "GLOBAL": "Menor Preço Global",
    "LOTE": "Menor Preço por Lote",
}

CHAVES_RAW = {
    "RAW_EXECUCAO",
    "RAW_MOTIVO_CRITERIO",
    "RAW_MOTIVO_MODALIDADE",
    "RAW_PAC",
    "RAW_JUSTIFICATIVA_ESTIMATIVA_VALOR",
    "LOTES_DADOS",
    "GESTORES_DADOS",
    "FISCAIS_DADOS",
}

LIMITE_EXCLUSIVIDADE_MEEPP = Decimal(config.LIMITE_EXCLUSIVIDADE_ME_EPP_CENTAVOS) / Decimal(100)
SIM_VALORES = {"sim", "s", "x", "true", "1"}

# Textos fixos da seção VISTORIA/AMOSTRA do TR quando cada condição não é exigida.
TEXTO_AMOSTRA_TR_NAO_EXIGIDA = "Não há exigência de amostra para esta contratação."
TEXTO_VISTORIA_TR_NAO_EXIGIDA = "Não há exigência de vistoria prévia para esta contratação."

# Linha em branco "real" nos blocos de várias linhas: o processador de DOCX descarta linhas vazias
# (quebras consecutivas viram uma só), mas mantém uma linha que contém apenas espaço não separável.
LINHA_EM_BRANCO = " "
LINHAS_ESPACO_ASSINATURA = 3


def _normalizar_sim_nao(valor) -> str:
    return str(valor).strip().casefold()


def _converter_para_sim(valor) -> bool:
    return _normalizar_sim_nao(valor) in SIM_VALORES


def amostra_exigida(dados_usuario: dict) -> bool:
    """True quando o usuário marcou que a contratação exige amostra."""
    return _converter_para_sim(dados_usuario.get("{{AMOST}}", "nao"))


def _pessoas(dados_usuario: dict, chave_dados: str, chave_nomes: str, chave_cargos: str) -> list[tuple[str, str]]:
    """Retorna [(nome, cargo)]. Prefere a lista estruturada (JSON); cai no split por vírgula."""
    bruto = dados_usuario.get(chave_dados)
    if isinstance(bruto, str) and bruto.strip():
        try:
            bruto = json.loads(bruto)
        except ValueError:
            bruto = None
    if isinstance(bruto, list):
        pessoas = []
        for item in bruto:
            if not isinstance(item, dict):
                continue
            nome = str(item.get("nome") or "").strip()
            cargo = str(item.get("cargo") or "").strip()
            if cargo == "[Não informado]":
                cargo = ""
            if nome:
                pessoas.append((nome, cargo))
        return pessoas
    nomes_str = str(dados_usuario.get(chave_nomes) or "")
    cargos_str = str(dados_usuario.get(chave_cargos) or "")
    if not nomes_str or nomes_str == "[Não informado]":
        return []
    nomes = [n.strip() for n in nomes_str.split(",") if n.strip()]
    cargos = [c.strip() for c in cargos_str.split(",")]
    return [
        (nome, cargos[i] if i < len(cargos) and cargos[i] != "[Não informado]" else "")
        for i, nome in enumerate(nomes)
    ]


def _formatar_lista_assinaturas(pessoas: list[tuple[str, str]]) -> list[str]:
    return [f"{nome} ({cargo})" if cargo else nome for nome, cargo in pessoas]


def _extrair_itens(dados_usuario: dict) -> list[dict]:
    itens = dados_usuario.get("{{ITENS}}", [])
    if isinstance(itens, str):
        if itens.startswith("__TABLE__"):
            itens = itens.replace("__TABLE__", "", 1)
        try:
            itens = json.loads(itens)
        except json.JSONDecodeError:
            return []
    if not isinstance(itens, list):
        return []
    return [item for item in itens if isinstance(item, dict)]


_CENTAVOS = Decimal("0.01")


def valor_decimal(valor) -> Decimal:
    """Converte quantidade/valor do item em Decimal; valores inválidos ou não finitos valem 0."""
    try:
        numero = Decimal(str(valor).strip())
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")
    return numero if numero.is_finite() else Decimal("0")


def total_linha_item(item: dict) -> Decimal:
    """Total do item em centavos (ROUND_HALF_UP), igual ao exibido na tabela de itens."""
    return (valor_decimal(item.get("qtd", 0)) * valor_decimal(item.get("valor", 0))).quantize(
        _CENTAVOS, rounding=ROUND_HALF_UP
    )


def arredondar_valor_estimado_decimal(valor) -> Decimal:
    """Arredonda uma estimativa global para cima, em incrementos compatíveis com sua ordem de grandeza."""
    numero = valor if isinstance(valor, Decimal) else valor_decimal(valor)
    if not numero.is_finite() or numero <= 0:
        return Decimal("0")

    expoente = numero.adjusted()
    passo = max(Decimal("5"), Decimal("10") ** (expoente - 2))
    return (numero / passo).to_integral_value(rounding=ROUND_CEILING) * passo


def formatar_moeda(valor) -> str:
    """Formata como R$ 1.234,56, arredondando em centavos com ROUND_HALF_UP."""
    numero = valor if isinstance(valor, Decimal) else valor_decimal(valor)
    texto = f"{numero.quantize(_CENTAVOS, rounding=ROUND_HALF_UP):,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def calcular_valor_estimado_decimal(dados_usuario: dict) -> Decimal:
    return sum((total_linha_item(item) for item in _extrair_itens(dados_usuario)), Decimal("0"))


def calcular_valor_estimado(dados_usuario: dict) -> float:
    return float(calcular_valor_estimado_decimal(dados_usuario))


def validar_consistencia_dados(dados_usuario: dict) -> None:
    if not _converter_para_sim(dados_usuario.get("{{ME_EPP}}", "NAO")):
        return
    total_contratacao = calcular_valor_estimado_decimal(dados_usuario)
    if total_contratacao > LIMITE_EXCLUSIVIDADE_MEEPP:
        raise ValueError(
            f"A exclusividade para ME/EPP não pode ser aplicada a todos os itens porque o valor estimado total da contratação supera {formatar_moeda(LIMITE_EXCLUSIVIDADE_MEEPP)}."
        )


def montar_variaveis_fixas(dados_usuario: dict) -> dict:
    validar_consistencia_dados(dados_usuario)
    resultado = {}

    for chave, valor in dados_usuario.items():
        chave_limpa = chave.strip("{}")
        if chave_limpa in CHAVES_RAW or chave in CHAVES_RAW:
            continue
        resultado[chave] = valor
    
    exige_amostra = amostra_exigida(dados_usuario)
    texto_amostra = config.TEXTOS.get("amostra_tr", "") if exige_amostra else ""
    resultado["{{AMOSTRA}}"] = texto_amostra
    # Sem amostra, o item do TR é texto fixo (a IA nem é consultada para ele). Com amostra, este valor
    # é só o texto-base: a redação detalhada da IA o substitui em gerar_zip.
    resultado["{{AMOSTRA_TR}}"] = texto_amostra if exige_amostra else TEXTO_AMOSTRA_TR_NAO_EXIGIDA

    vistoria_opt = dados_usuario.get("{{VIST}}", "nao")
    texto_vistoria = config.TEXTOS.get("vistoria_tr", "") if _converter_para_sim(vistoria_opt) else ""
    resultado["{{VISTORIA}}"] = texto_vistoria
    resultado["{{VISTORIA_TR}}"] = (
        texto_vistoria if _converter_para_sim(vistoria_opt) else TEXTO_VISTORIA_TR_NAO_EXIGIDA
    )

    instrumento_raw = dados_usuario.get("{{INSTRUMENTO}}", "CONTRATO")
    resultado["{{INSTRUMENTO}}"] = INSTRUMENTO_TEXTO.get(instrumento_raw, instrumento_raw)

    modalidade_raw = dados_usuario.get("{{MODALIDADE}}", "PREGAO_ELETRONICO")
    resultado["{{MODALIDADE_NOME}}"] = MODALIDADE_TEXTO.get(modalidade_raw, modalidade_raw)
    resultado["{{MODALIDADE}}"] = MODALIDADE_TEXTO.get(modalidade_raw, modalidade_raw)

    criterio_raw = dados_usuario.get("{{CRITERIOS}}", "ITEM")
    resultado["{{CRITERIOS_NOME}}"] = CRITERIOS_TEXTO.get(criterio_raw, criterio_raw)
    resultado["{{CRITERIOS}}"] = CRITERIOS_TEXTO.get(criterio_raw, criterio_raw)

    prorroga = dados_usuario.get("{{PRORROGA}}", "NÃO")
    
    if instrumento_raw == "ATA":
        if _converter_para_sim(prorroga):
            clausula_prorroga = config.TEXTOS.get("clausula_ata", "")
            texto_prorroga = "podendo ser prorrogada por igual período, nos termos do art. 84 da Lei Federal nº 14.133/2021"
            texto_prorroga_sn = "Sim"
        else:
            clausula_prorroga = ""
            texto_prorroga = "e será improrrogável"
            texto_prorroga_sn = "Não"
    else:
        if _converter_para_sim(prorroga):
            clausula_prorroga = config.TEXTOS.get("clausula_padrao", "")
            referencia_decreto = f", e art. 68 do {config.DECRETO_MUNICIPAL}" if config.DECRETO_MUNICIPAL else ""
            texto_prorroga = f"podendo ser prorrogado por igual período, nos termos dos arts. 106 e 107 da Lei Federal nº 14.133/2021{referencia_decreto}"
            texto_prorroga_sn = "Sim"
        else:
            clausula_prorroga = ""
            texto_prorroga = "e será improrrogável"
            texto_prorroga_sn = "Não"
        
    resultado["{{PRORROGA_CLAUS}}"] = clausula_prorroga
    resultado["{{PRORROGA}}"] = texto_prorroga
    resultado["{{PRORROGA_SN}}"] = texto_prorroga_sn

    meepp = dados_usuario.get("{{ME_EPP}}", "NAO")
    if _converter_para_sim(meepp):
        texto_meepp = config.TEXTOS.get("meepp_exclusivo", "")
    else:
        texto_meepp = config.TEXTOS.get("meepp_nao_exclusivo", "")
    resultado["{{ME_EPP_TR}}"] = texto_meepp

    resultado["{{ME_EPP}}"] = (
        "Exclusiva para ME/EPP" if _converter_para_sim(meepp)
        else "Não exclusiva para ME/EPP"
    )

    gestores = _pessoas(dados_usuario, "GESTORES_DADOS", "{{GESTOR}}", "{{GESTOR_CARGO}}")
    fiscais = _pessoas(dados_usuario, "FISCAIS_DADOS", "{{FISCAL}}", "{{FISCAL_CARGO}}")

    # Cada bloco abre com linhas em branco (espaço para assinar acima do traço) e os blocos se
    # encadeiam, de modo que o espaço de um bloco separa o anterior do seguinte.
    assinaturas_blocos = []
    for papel, pessoas in (("Gestor do Contrato", gestores), ("Fiscal do Contrato", fiscais)):
        for nome, cargo in pessoas:
            linhas = [LINHA_EM_BRANCO] * LINHAS_ESPACO_ASSINATURA + ["____________________________", nome]
            if cargo:
                linhas.append(cargo)
            linhas.append(papel)
            assinaturas_blocos.append("\n".join(linhas))

    resultado["{{ASSINATURAS}}"] = "\n".join(assinaturas_blocos) if assinaturas_blocos else ""
    # O total exibido deve fechar com a soma das linhas da tabela de itens (centavos exatos,
    # sem ruído de ponto flutuante do navegador). Sem itens valorizados, preserva o informado.
    total_itens = calcular_valor_estimado_decimal(dados_usuario)
    if total_itens > 0:
        resultado["{{VALOR_ESTIMADO}}"] = formatar_moeda(total_itens)
    resultado["{{GESTORES}}"] = "; ".join(_formatar_lista_assinaturas(gestores)) or "[Não informado]"
    resultado["{{FISCAIS}}"] = "; ".join(_formatar_lista_assinaturas(fiscais)) or "[Não informado]"
    resultado["{{MUNICIPIO}}"] = config.MUNICIPIO_NOME
    resultado["{{MUNICIPIO_UF}}"] = config.MUNICIPIO_DISPLAY
    resultado["{{PREFEITURA}}"] = str(config.CAMPOS_MUNICIPAIS.get("nome_completo") or f"Prefeitura Municipal de {config.MUNICIPIO_NOME}")
    resultado["{{ENDERECO_PREFEITURA}}"] = str(config.CAMPOS_MUNICIPAIS.get("endereco_prefeitura") or "")
    resultado["{{TELEFONE}}"] = str(config.CAMPOS_MUNICIPAIS.get("telefone") or "")
    resultado["{{EMAIL_LICITACAO}}"] = str(config.CAMPOS_MUNICIPAIS.get("email_licitacao") or "")
    resultado["{{DECRETO}}"] = config.DECRETO_MUNICIPAL
    resultado["{{LIMITE_ME_EPP}}"] = config.LIMITE_ME_EPP_TEXTO

    return resultado


def filtrar_chaves_docx(dados: dict) -> dict:
    resultado = {}
    for chave, valor in dados.items():
        if not isinstance(chave, str):
            continue
        nome = chave.strip().strip("{}").strip()
        if not nome:
            continue
        resultado[f"{{{{{nome}}}}}"] = valor
    return resultado
