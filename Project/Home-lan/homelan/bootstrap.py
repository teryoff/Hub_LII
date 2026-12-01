"""First real Linux startup prepares the bundled runtime; import does nothing."""
import os
from pathlib import Path
import platform
import sys

from common_config import load_named_config
from config_errors import ConfigReadError, JsonStructureError
from .models import HomeError
from . import update_files as files
from .restored_slot import read_marker

BASE = Path(__file__).resolve().parents[1]
DEFAULT_MQTT_PORT = 1883


def prepare_on_start():
    """Called before services spawn, under homelan-runtime-owner. Return UI error."""
    if sys.platform != 'linux':
        return ''
    try:
        root = BASE / 'runtime/linux-x64'
        from .network_backup import restore_missing
        restore_missing(root, BASE / 'components')
        config = load_named_config('homelan')
        from .coordinator import apply_pending
        apply_pending(config)
        config = load_named_config('homelan')
        marker = root / 'bootstrap.json'
        pending = None
        if marker.exists():
            files.local(marker)
            pending = read_marker(root)
            if pending.get('complete'):
                return ''  # Never reset settings, rerun probes or regenerate keys.
            from .coordinator import retarget_preparation
            pending = retarget_preparation(root, pending, config['installation'])
        if pending is None and not config['installation']['coordinator']:
            return ''  # Wait for an explicit coordinator address from the setup window.
        if pending is None:
            # Explicit external/managed settings, even disabled ones, belong to
            # the administrator. Only an unconfigured integration is bootstrapped.
            if config['integrations']['zigbee']['host'] or config['integrations']['zigbee']['enabled'] or config['updates']['root'] or any(
                row['mode'] == 'managed' or row['executable'] for row in config['supervisor'].values()
            ):
                return ''
            if any(load_named_config('homelan_secrets')['mqtt'].values()) and not config['installation']['requested']:
                return ''
        if platform.machine().lower() not in {'x86_64', 'amd64'}:
            raise ValueError('Готовые компоненты HomeLAN рассчитаны на Linux x86_64')
        from deployment.install_bundle import install, DEFAULT_COORDINATOR
        coordinator = pending['coordinator'] if pending else config['installation']['coordinator'] or DEFAULT_COORDINATOR
        port = pending['port'] if pending else (config['integrations']['zigbee']['port']
            if config['installation']['requested'] else DEFAULT_MQTT_PORT)
        print('HomeLAN: подготовка встроенных компонентов Zigbee при первом запуске…', flush=True)
        # Preparation precedes all Home workers; private vendor configs and keys
        # are created with the same restrictive mask as explicit CLI setup.
        previous_mask = os.umask(0o077)
        try:
            options = {'preserve_credentials': True} if config['installation']['requested'] else {}
            options['coordinator_port'] = pending.get('coordinator_port', 6638) if pending else config['installation']['coordinator_port']
            install(root, BASE / 'components', coordinator, port, runtime_locked=True, **options)
        finally:
            os.umask(previous_mask)
        return ''
    except (ConfigReadError, JsonStructureError):
        raise  # Preserve normal Common CONFIG_INVALID handling.
    except (ValueError, HomeError) as error:
        return 'Подготовка Zigbee не завершена: ' + str(error)
    except PermissionError:
        return 'Подготовка Zigbee: нет прав чтения/записи. Проверьте владельца и права Config и Project/Home-lan/runtime у пользователя службы Hub.'
    except ModuleNotFoundError as error:
        return 'Подготовка Zigbee: отсутствует Python-зависимость ' + str(error.name) + '. Запустите проект через start.sh для восстановления venv.'
    except OSError as error:
        return 'Подготовка Zigbee: ошибка файлов или запуска (код ' + str(error.errno) + '): ' + str(error.strerror) + '.'
    except Exception:
        return 'Подготовка Zigbee не завершена: ошибка файлов или компонентов. Данные сохранены; перезапустите HomeLAN после устранения причины.'
