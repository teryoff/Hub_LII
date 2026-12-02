"""Загружаем только модуль прав конкретного сервиса без его основного приложения."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parents[2]
_OWNERS = {
    'hub': 'Hub-lan/modules/permissions.py',
    'drivelan': 'Project/Drive-lan/permissions.py',
    'infolan': 'Project/Info-lan/permissions.py',
    'sharelan': 'Project/Share-lan/permissions.py',
    'homelan': 'Project/Home-lan/permissions.py',
    'wholan': 'Project/Who-lan/permissions.py',
    'camlan': 'Project/Cam-lan/permissions.py',
}

for _service, _relative in _OWNERS.items():
    _name = f'{__name__}.{_service}'
    _spec = spec_from_file_location(_name, _ROOT / _relative)
    _module = module_from_spec(_spec)
    sys.modules[_name] = _module
    try:
        _spec.loader.exec_module(_module)
    except BaseException:
        sys.modules.pop(_name, None)
        raise
    globals()[_service] = _module
