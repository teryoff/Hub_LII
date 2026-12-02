"""Настройки Hub используют общий каталог данных, схему и механизм записи."""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[2] / 'Common'))
from common_config import JsonStructureError, SETTINGS_DEFAULT, SETTINGS_FILE, load_json, patch_json

def load_settings():
    return load_json(SETTINGS_FILE, SETTINGS_DEFAULT)

def save_settings(candidate):
    if not isinstance(candidate, dict):
        raise ValueError('Settings payload must be a JSON object')
    ui = candidate.get('ui')
    if isinstance(ui, dict) and 'favicon_interval_ms' in ui:
        raise JsonStructureError('ui.favicon_interval_ms can only be changed in settings.json')
    return patch_json(SETTINGS_FILE, candidate, SETTINGS_DEFAULT)
