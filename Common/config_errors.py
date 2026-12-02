"""Сообщения об ошибках конфигурации не содержат сохранённых значений или учётных данных."""

class JsonStructureError(ValueError):
    pass

class ConfigReadError(RuntimeError):
    pass
