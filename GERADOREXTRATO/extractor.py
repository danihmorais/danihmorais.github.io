"""Extração contextual de metadados de atas e contratos."""
from __future__ import annotations

import re
import unicodedata


NUMBER_RE = re.compile(r"(?<![\w.])(\d{1,4})\s*/\s*(\d{4})(?!\d)")
LABELED_NUMBER_RE = re.compile(
    r"(?:n\s*[º°o.]?|número|num(?:ero)?\.?)\s*[:.\-]?\s*"
    r"(\d{1,4}\s*/\s*\d{4})(?!\d)",
    re.I,
)
CNPJ_RE = re.compile(
    r"(?<!\d)(?:\d{2}\s*[./-]?\s*\d{3}\s*[./-]?\s*\d{3}\s*/\s*"
    r"\d{4}\s*[./-]?\s*\d{2}|\d{14})(?!\d)"
)
CURRENCY_RE = re.compile(
    r"(?<![\d.,])R\$\s*"
    r"([0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{2})|[0-9]+(?:,[0-9]{2}))(?![\d.,])",
    re.I,
)
PLAIN_VALUE_RE = re.compile(
    r"(?<![\d.,])(?:[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{2})|[0-9]+,[0-9]{2})(?![\d.,])"
)
MONTH_RE = re.compile(r"(?<!\d)(\d{1,3})\s*(?:\([^)]*\)\s*)?m[eê]s(?:es)?(?![a-z])", re.I)
YEAR_RE = re.compile(r"(?<!\d)(\d{1,2})\s*(?:\([^)]*\)\s*)?ano(?:s)?(?![a-z])", re.I)

MODALITIES = (
    ("Pregão Eletrônico", r"preg[aã]o\s+eletr[oô]nico"),
    ("Pregão Presencial", r"preg[aã]o\s+presencial"),
    ("Concorrência Eletrônica", r"concorr[eê]ncia\s+eletr[oô]nica"),
    ("Concorrência Presencial", r"concorr[eê]ncia\s+presencial"),
    ("Dispensa", r"dispensa(?:\s+de\s+licita[cç][aã]o)?"),
    ("Inexigibilidade", r"inexigibilidade"),
    ("Leilão", r"leil[aã]o(?:\s+eletr[oô]nico)?"),
    ("Concurso", r"concurso"),
)

REFERENCE_HEADING_RE = re.compile(r"^\s*(?:REFER[EÊ]NCIA|DOCUMENTO\s+DE\s+ORIGEM|LICITA[CÇ][AÃ]O\s+DE\s+ORIGEM)\s*:?\s*$", re.I)
SECTION_HEADING_RE = re.compile(r"^\s*\d{1,2}\s*[.\-]\s+(?:DO\s+OBJETO|OBJETO|DAS?\s+PARTES|DA\s+VIG[EÊ]NCIA|DO\s+VALOR)\b", re.I)
FIELD_LABEL_RE = re.compile(
    r"^\s*(?:PROCESSO|PROC\.?|PREG[AÃ]O|CONCORR[EÊ]NCIA|DISPENSA|INEXIGIBILIDADE|"
    r"LEIL[AÃ]O|ADES[AÃ]O|CONTRATANTE|CONTRATADA|CONTRATADO|ATA|CONTRATO)\b",
    re.I,
)
ROLE_RE = re.compile(
    r"^\s*(CONTRATADA|CONTRATADO|DETENTORA|FORNECEDOR(?:A)?)\s*[:\-]?\s*(.*)$",
    re.I,
)
OBJECT_LABEL_RE = re.compile(
    r"^\s*(?:OBJETO|OBJETO\s+DA\s+CONTRATA[CÇ][AÃ]O)\s*[:\-]\s*(.*)$",
    re.I,
)
STOP_OBJECT_RE = re.compile(
    r"^\s*(?:\d{1,2}\s*[.\-]\s+|\d{1,2}(?:\.\d{1,2})+\.?\s+|"
    r"PROCESSO\b|CONTRATANTE\b|CONTRATADA\b|CONTRATADO\b|"
    r"VALOR\b|VIG[EÊ]NCIA\b|PRAZO\b|ASSINATURA\b|"
    r"ATA\s+DE\s+REGISTRO\b)",
    re.I,
)


def normalize_text(value: str) -> str:
    value = (value or "").replace("º", "\ue000").replace("ª", "\ue001")
    value = unicodedata.normalize("NFKC", value)
    value = value.replace("\ue000", "º").replace("\ue001", "ª")
    value = value.replace("\xa0", " ").replace("\u200b", "")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"(?<=\d)\s*/\s*(?=\d)", "/", value)
    value = re.sub(r"(?<![\d.])(\d{1,4})/(\d{3})[ \t]+(\d)(?!\d)", r"\1/\2\3", value)
    return "\n".join(line.rstrip() for line in value.splitlines()).strip()


def compact(value: str) -> str:
    return re.sub(r"\s+", " ", normalize_text(value))


def _lines(value: str) -> list[str]:
    return [line.strip() for line in normalize_text(value).splitlines()]


def _front_matter(value: str, limit: int = 90) -> list[str]:
    selected = []
    for line in _lines(value):
        if REFERENCE_HEADING_RE.match(line):
            break
        if SECTION_HEADING_RE.match(line):
            break
        selected.append(line)
        if len(selected) >= limit:
            break
    return selected


def format_number(prefix: str, year: str) -> str:
    digits = str(int(prefix))
    return f"{int(digits):02d}/{year}" if len(digits) <= 2 else f"{digits}/{year}"


def number(value: str | None) -> str | None:
    text = normalize_text(value or "")
    match = NUMBER_RE.search(text)
    if not match or not 1900 <= int(match.group(2)) <= 2200:
        return None
    return format_number(match.group(1), match.group(2))


def _number_after_label(value: str) -> str | None:
    match = LABELED_NUMBER_RE.search(normalize_text(value))
    if match:
        return number(match.group(1))
    return None


def _number_near(value: str, allow_unlabeled: bool = True) -> str | None:
    text = normalize_text(value)
    labeled = _number_after_label(text)
    if labeled:
        return labeled
    if allow_unlabeled:
        match = NUMBER_RE.search(text)
        if match:
            return number(match.group())
    return None


def process(text: str) -> str | None:
    lines = _front_matter(text)
    process_re = re.compile(
        r"^\s*(?:PROCESSO(?:\s+ADMINISTRATIVO)?|PROC\.?)\s*"
        r"(?:N\s*[º°o.]?|NÚMERO|NUM(?:ERO)?\.?)?\s*[:.\-]?\s*(.*)$",
        re.I,
    )
    for index, line in enumerate(lines):
        match = process_re.match(line)
        if not match:
            continue
        candidate = number(match.group(1))
        if candidate:
            return candidate
        if index + 1 < len(lines) and not FIELD_LABEL_RE.match(lines[index + 1]):
            candidate = number(lines[index + 1])
            if candidate:
                return candidate
    return None


def _modality_match(line: str):
    for label, pattern in MODALITIES:
        match = re.search(pattern, line, re.I)
        if match:
            return label, match
    return None, None


def modality(text: str):
    lines = _front_matter(text)
    for index, line in enumerate(lines):
        label, match = _modality_match(line)
        if not match:
            continue
        number_value = _number_near(line[match.end():])
        if not number_value and index + 1 < len(lines):
            next_line = lines[index + 1]
            if not FIELD_LABEL_RE.match(next_line):
                number_value = _number_near(next_line)
        return label, number_value
    return None, None


def modality_number(text: str, detected: str | None):
    if not detected:
        return None
    label, number_value = modality(text)
    return number_value if label == detected else None


def instrument_info(text: str):
    lines = _front_matter(text)
    for index, line in enumerate(lines):
        match = re.match(r"^\s*(?:TERMO\s+DE\s+)?(CONTRATO|ATA)\b(.*)$", line, re.I)
        if not match:
            continue
        instrument = match.group(1).capitalize()
        number_value = _number_near(match.group(2))
        if number_value:
            return instrument, number_value

        for next_index in range(index + 1, min(index + 4, len(lines))):
            candidate = lines[next_index]
            if REFERENCE_HEADING_RE.match(candidate):
                break
            if re.match(r"^\s*(?:PROCESSO|PROC\.?|PREG[AÃ]O|CONCORR[EÊ]NCIA|DISPENSA|"
                        r"INEXIGIBILIDADE|ADES[AÃ]O|CONTRATANTE|CONTRATADA|CONTRATADO)\b",
                        candidate, re.I):
                continue
            repeated = re.match(r"^\s*(?:TERMO\s+DE\s+)?(?:CONTRATO|ATA)\b(.*)$", candidate, re.I)
            if repeated:
                number_value = _number_near(repeated.group(1))
                if number_value:
                    return instrument, number_value
            number_value = _number_after_label(candidate)
            if number_value:
                return instrument, number_value
        return instrument, None
    return None, None


def _valid_cnpj(value: str) -> bool:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 14 or len(set(digits)) == 1:
        return False
    weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    remainder = sum(int(a) * b for a, b in zip(digits[:12], weights)) % 11
    check1 = 0 if remainder < 2 else 11 - remainder
    weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    remainder = sum(int(a) * b for a, b in zip(digits[:13], weights)) % 11
    check2 = 0 if remainder < 2 else 11 - remainder
    return digits[12:] == f"{check1}{check2}"


def cnpj_candidates(text: str):
    return [match.group() for match in CNPJ_RE.finditer(normalize_text(text)) if _valid_cnpj(match.group())]


def cnpj(value: str | None) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 14:
        return (value or "").strip()
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def _contractor_block(text: str) -> tuple[str | None, str]:
    normalized = normalize_text(text)
    lines = normalized.splitlines()
    for index, line in enumerate(lines):
        match = ROLE_RE.match(line)
        if not match:
            continue
        name = match.group(2).strip()
        if not name or CNPJ_RE.fullmatch(name):
            for candidate in lines[index + 1:index + 4]:
                candidate = candidate.strip()
                if candidate and not re.match(r"^(?:CNPJ|CPF|CEP)\b", candidate, re.I):
                    name = candidate
                    break
        block = "\n".join(lines[index:index + 10])
        next_role = re.search(
            r"^\s*(?:CONTRATANTE|CONTRATADA|CONTRATADO|DETENTORA|FORNECEDOR(?:A)?)\s*:",
            block[len(line):],
            re.I | re.M,
        )
        if next_role:
            block = block[:len(line) + next_role.start()]
        return (name or None), block
    return None, ""


def contractor(text: str):
    return _contractor_block(text)[0]


def cnpj_after_contractor(text: str):
    _, block = _contractor_block(text)
    candidates = cnpj_candidates(block)
    return candidates[0] if candidates else None


def obj(text: str):
    lines = _lines(text)
    for index, line in enumerate(lines):
        match = OBJECT_LABEL_RE.match(line)
        if not match:
            continue
        parts = [match.group(1).strip()] if match.group(1).strip() else []
        for candidate in lines[index + 1:index + 16]:
            if not candidate:
                if parts:
                    break
                continue
            if STOP_OBJECT_RE.match(candidate):
                break
            parts.append(candidate)
        result = re.sub(r"\s+", " ", " ".join(parts)).strip(" :;.-")
        if result:
            return result

    for index, line in enumerate(lines):
        if re.match(r"^\s*\d{1,2}\s*[.\-]\s+DO\s+OBJETO\s*$", line, re.I):
            parts = []
            for candidate in lines[index + 1:index + 16]:
                if not candidate:
                    if parts:
                        break
                    continue
                if STOP_OBJECT_RE.match(candidate):
                    break
                parts.append(candidate)
            result = re.sub(r"\s+", " ", " ".join(parts)).strip(" :;.-")
            if result:
                return result
    return None


def value(text: str):
    normalized = compact(text)
    label_re = re.compile(
        r"(?:valor\s+(?:total|global|contratado|da\s+contrata[cç][aã]o|registrado)|"
        r"pre[cç]o\s+total|total\s+(?:do|da)\s+(?:proponente|fornecedor|ata))",
        re.I,
    )
    matches = list(label_re.finditer(normalized))
    for match in reversed(matches):
        window = normalized[match.end():match.end() + 320]
        currencies = list(CURRENCY_RE.finditer(window))
        if currencies:
            return f"R$ {currencies[0].group(1)}"
        plain = PLAIN_VALUE_RE.search(window)
        if plain:
            return f"R$ {plain.group()}"
    return None


def months(text: str):
    normalized = compact(text)
    anchors = list(re.finditer(r"vig[eê]ncia|validade\s+do\s+instrumento\s+contratual", normalized, re.I))
    for anchor in anchors:
        window = normalized[anchor.end():anchor.end() + 420]
        month_match = MONTH_RE.search(window)
        if month_match:
            count = int(month_match.group(1))
            if 1 <= count <= 120:
                return count
        year_match = YEAR_RE.search(window)
        if year_match:
            count = int(year_match.group(1)) * 12
            if 1 <= count <= 120:
                return count
    return None
