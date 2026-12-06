"""Подготавливает окружение TestModule и запускает приложение."""
import os
from pathlib import Path
import subprocess
import sys


def main():
    project = Path(__file__).resolve().parent
    environment = project / '.venv'
    if Path(sys.prefix).resolve() == environment:
        from app import main as serve
        serve()
        return

    interpreter = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    ready = environment / '.ready'
    if not interpreter.is_file() or not ready.is_file():
        subprocess.run([sys.executable, '-m', 'venv', str(environment)], check=True)
        subprocess.run([str(interpreter), '-m', 'pip', '--disable-pip-version-check',
                        '--no-input', 'install', '-r', str(project / 'requirements.txt')], check=True)
        ready.touch()
    os.execv(interpreter, [str(interpreter), '-B', str(Path(__file__).resolve()), *sys.argv[1:]])


if __name__ == '__main__':
    main()
