"""Определяем настроенные точки запуска Python без вмешательства в их процессы."""
import os
from pathlib import Path

import psutil


def startup_script(process):
    try:
        args = process.cmdline()
        if not args or not Path(args[0]).name.lower().startswith(('python', 'pypy')):
            return None
        arguments = iter(args[1:])
        for argument in arguments:
            if argument.startswith(('-c', '-m')):
                return None
            if argument in ('-W', '-X'):
                next(arguments, None)
                continue
            if argument == '--':
                argument = next(arguments, '')
            elif argument.startswith('-'):
                continue
            if not argument:
                return None
            path = Path(argument)
            if not path.is_absolute():
                path = Path(process.cwd()) / path
            return os.path.normcase(os.path.normpath(str(path.resolve())))
    except (psutil.Error, OSError, ValueError):
        return None
    return None
