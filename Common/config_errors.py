"""Configuration errors never include stored values or credentials."""

class JsonStructureError(ValueError):
    pass

class ConfigReadError(RuntimeError):
    pass
