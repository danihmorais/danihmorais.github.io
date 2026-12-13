from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from montador_variaveis import calcular_valor_estimado_decimal


def _calcular_valor_estimado_aproximado(
    dados_usuario: dict,
    documentos_anteriores: list[dict] | None = None,
    total_anterior_ia: Decimal | None = None,
) -> str:
    """
    Calcula a soma exata dos itens da contratação atual.
    Valores de documentos anteriores nunca são usados como base da estimativa atual.
    """
    try:
        total = calcular_valor_estimado_decimal(dados_usuario)
    except (ArithmeticError, TypeError, ValueError):
        return ""

    if not total.is_finite() or total <= 0:
        return ""

    total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    centavos = int((total * 100).to_integral_value(rounding=ROUND_HALF_UP))
    inteiro, fracao = divmod(centavos, 100)
    inteiro_formatado = f"{inteiro:,}".replace(",", ".")
    return f"R$ {inteiro_formatado},{fracao:02d}"
