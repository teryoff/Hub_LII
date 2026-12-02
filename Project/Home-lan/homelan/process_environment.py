"""Общее изолированное окружение компонентов для проверки и запуска."""
import os
from pathlib import Path
import re


def component_environment(overrides=None, *, executable=None):
    environment = dict(os.environ)
    environment.pop('NODE_OPTIONS', None)
    environment.pop('NODE_PATH', None)
    environment.update({key:value for key,value in (overrides or {}).items() if key == 'ZIGBEE2MQTT_DATA'})
    if executable and Path(executable).name == 'ld-musl-x86_64.so.1':
        # Библиотеки ICU в Alpine загружают данные отдельно от файлов ELF.
        # Используем переносимые данные ICU компонента нужной версии.
        data = Path(executable).parent.parent / 'usr/share/icu'
        candidates = sorted(data.glob('*/icudt*l.dat'))
        if not candidates:
            # Существующие слоты сохраняют свои проверенные манифесты. Исправленные данные
            # кладём рядом с офлайн-архивом без перезаписи слота.
            data = Path(__file__).resolve().parents[1] / 'components'
            libraries = Path(executable).parent.parent / 'usr/lib'
            candidates = [path for path in sorted(data.glob('icudt*l.dat'))
                          if (match := re.fullmatch(r'icudt(\d+)l\.dat', path.name))
                          and (libraries / ('libicuuc.so.' + match[1])).is_file()]
        if len(candidates) == 1:
            environment['ICU_DATA'] = str(candidates[0].parent)
            environment['NODE_ICU_DATA'] = str(candidates[0].parent)
    return environment
