"""Права DriveLAN для отдельного аккаунта. Выдача настроенных корней не опрашивает диски."""

ACTIONS = ("upload", "delete", "modify")


def normalize_permissions(value):
    value = value if isinstance(value, dict) else {}
    roots = value.get("roots", [])
    return {**{key: value.get(key) is True for key in ACTIONS},
            "roots": list(dict.fromkeys(item for item in roots if isinstance(item, str)))
            if isinstance(roots, list) else []}


def configured_drive_choices():
    from common_config import load_named_config
    roots = load_named_config("drivelan").get("roots", [])
    choices = {}
    for root in roots if isinstance(roots, list) else []:
        if not isinstance(root, dict) or not str(root.get("path") or "").strip():
            continue
        key = str(root.get("id") or "").strip().lower()
        if key:
            choices[key] = {"id": key, "label": str(root.get("label") or key)}
    return list(choices.values())


def validate_permissions(value):
    if not isinstance(value, dict) or set(value) != {*ACTIONS, "roots"}:
        raise ValueError("Некорректные права DriveLAN")
    if any(type(value[key]) is not bool for key in ACTIONS):
        raise ValueError("Права DriveLAN должны быть переключателями")
    known = {root["id"] for root in configured_drive_choices()}
    if not isinstance(value["roots"], list) or any(
            not isinstance(key, str) or key not in known for key in value["roots"]):
        raise ValueError("Неизвестный диск DriveLAN")
    return normalize_permissions(value)
