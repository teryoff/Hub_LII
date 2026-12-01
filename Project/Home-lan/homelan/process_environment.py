"""The same isolated component environment for deployment probes and startup."""
import os
from pathlib import Path
import re


def component_environment(overrides=None, *, executable=None):
    environment = dict(os.environ)
    environment.pop('NODE_OPTIONS', None)
    environment.pop('NODE_PATH', None)
    environment.update({key:value for key,value in (overrides or {}).items() if key == 'ZIGBEE2MQTT_DATA'})
    if executable and Path(executable).name == 'ld-musl-x86_64.so.1':
        # Alpine's ICU libraries load their data separately from the ELF files.
        # Use this component's portable copy, never an unrelated host ICU version.
        data = Path(executable).parent.parent / 'usr/share/icu'
        candidates = sorted(data.glob('*/icudt*l.dat'))
        if not candidates:
            # Existing slots retain their verified package manifest. Supply the
            # repaired data beside the offline archive without rewriting a slot.
            data = Path(__file__).resolve().parents[1] / 'components'
            libraries = Path(executable).parent.parent / 'usr/lib'
            candidates = [path for path in sorted(data.glob('icudt*l.dat'))
                          if (match := re.fullmatch(r'icudt(\d+)l\.dat', path.name))
                          and (libraries / ('libicuuc.so.' + match[1])).is_file()]
        if len(candidates) == 1:
            environment['ICU_DATA'] = str(candidates[0].parent)
            environment['NODE_ICU_DATA'] = str(candidates[0].parent)
    return environment
