"""Detached JSON reads without repeatedly walking validated trees in Python."""
import json


def detached(value, sections, encoded, name):
    # Entries belong to home_documents' process cache and its lock. The source
    # trees are copy-on-write; identity changes invalidate only this document.
    entry = encoded.get(name)
    if entry is None or entry[0] is not value:
        entry = (value, {})
        encoded[name] = entry
    payloads = entry[1]

    def copy_section(key):
        if key not in payloads:
            payloads[key] = json.dumps(value if key is None else value[key],
                ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        # Every caller owns a fresh mutable tree, including nested values.
        return json.loads(payloads[key])

    if not sections:
        return copy_section(None)
    return {key: copy_section(key) for key in sections}
