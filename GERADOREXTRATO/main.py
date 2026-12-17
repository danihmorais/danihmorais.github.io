"""Entrada da API e integração da extração contextual."""
import io

import main_original
from extractor import (
    cnpj as _cnpj,
    cnpj_after_contractor as _cnpj_after_contractor,
    cnpj_candidates as _cnpj_candidates,
    contractor as _contractor,
    instrument_info as _instrument_info,
    modality as _modality,
    modality_number as _modality_number,
    months as _months,
    number as _number,
    obj as _obj,
    process as _process,
    value as _value,
)

main_original.number = _number
main_original.cnpj = _cnpj
main_original._cnpj_candidates = _cnpj_candidates
main_original.process = _process
main_original.modality = _modality
main_original.modality_number = _modality_number
main_original.instrument_info = _instrument_info
main_original.obj = _obj
main_original.contractor = _contractor
main_original.cnpj_after_contractor = _cnpj_after_contractor
main_original.value = _value
main_original.months = _months


def _extract_from_document(data, filename):
    reader = main_original.PdfReader(io.BytesIO(data))
    raw, raw_pages = main_original.raw_text(reader)
    body, body_pages = main_original.body_text(reader)
    searchable = raw if main_original.spaces(raw) else body
    if not main_original.spaces(searchable):
        raise ValueError("Não foi possível extrair texto do PDF. O arquivo pode ser escaneado como imagem.")

    signature_date, signature_datetime = main_original.signature_dates(reader, raw_pages)
    if not signature_date:
        signature_date, signature_datetime = main_original.signature_dates(reader, body_pages)

    detected_modality, detected_modality_number = _modality(searchable)
    detected_instrument, instrument_number = _instrument_info(searchable)
    contractor_name = _contractor(searchable)
    contractor_cnpj = _cnpj_after_contractor(searchable)

    result = {
        "filename": filename,
        "process_number": _process(searchable),
        "modality_number": _modality_number(searchable, detected_modality) or detected_modality_number,
        "detected_modality": detected_modality,
        "modality": detected_modality,
        "detected_instrument": detected_instrument,
        "instrument": detected_instrument,
        "instrument_number": instrument_number,
        "object": _obj(searchable),
        "contractor": contractor_name,
        "cnpj": _cnpj(contractor_cnpj) if contractor_cnpj else None,
        "value": _value(searchable),
        "signature_date": signature_date,
        "signature_datetime": signature_datetime,
        "vigencia_meses": _months(searchable),
        "error": None,
    }
    missing = [
        label
        for label, key in (
            ("assinatura digital", "signature_date"),
            ("nº do processo", "process_number"),
            ("nº da modalidade", "modality_number"),
            ("modalidade", "modality"),
            ("instrumento", "instrument"),
            ("nº do instrumento", "instrument_number"),
            ("objeto", "object"),
            ("contratada", "contractor"),
            ("CNPJ", "cnpj"),
            ("valor", "value"),
            ("vigência em meses", "vigencia_meses"),
        )
        if not result[key]
    ]
    if missing:
        result["error"] = "Não localizado automaticamente: " + ", ".join(missing) + "."
    return result


main_original.extract = _extract_from_document

_original_generate = main_original.generate


class _FirstUpperModality(str):
    def __new__(cls, value):
        instance = super().__new__(cls, value)
        instance._first = True
        return instance

    def __str__(self):
        if self._first:
            self._first = False
            return super().__str__().upper()
        return super().__str__()


def _generate_with_first_modality_upper(meta):
    for item in meta.get("documents") or []:
        if item.get("modality"):
            item["modality"] = _FirstUpperModality(item["modality"])
    return _original_generate(meta)


main_original.generate = _generate_with_first_modality_upper

app = main_original.app
