"""Независимые копии JSON без повторного обхода проверенных структур в Python."""
import json


def detached(value, sections, encoded, name):
    # Записи принадлежат кешу процесса home_documents и защищены его блокировкой.
    # При записи структура копируется. Смена объекта сбрасывает кеш только этого документа.
    entry = encoded.get(name)
    if entry is None or entry[0] is not value:
        entry = (value, {})
        encoded[name] = entry
    payloads = entry[1]

    def copy_section(key):
        if key not in payloads:
            payloads[key] = json.dumps(value if key is None else value[key],
                ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        # Каждый вызов возвращает свою изменяемую копию, включая вложенные значения.
        return json.loads(payloads[key])

    if not sections:
        return copy_section(None)
    return {key: copy_section(key) for key in sections}
