"""Локальный сброс пароля администратора без импорта и запуска Hub."""
from getpass import GetPassWarning, getpass
from pathlib import Path
import sys
import warnings

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / 'Common'))


def reset_password(password):
    from common_config import get_named_config_file, update_named_config
    from werkzeug.security import generate_password_hash

    if not isinstance(password, str) or not password.strip() or len(password) > 1024:
        raise ValueError('Password must contain 1 to 1024 characters and cannot be blank.')
    if not get_named_config_file('hub_accounts').is_file():
        raise ValueError('hub_accounts.json not found. No account was created.')
    password_hash = generate_password_hash(password)

    def replace_hash(data):
        users = data.get('users')
        admin = users.get('admin') if isinstance(users, dict) else None
        if not isinstance(admin, dict) or admin.get('is_admin') is not True:
            raise ValueError('The admin account is missing or is not an administrator.')
        admin['password_hash'] = password_hash

    update_named_config('hub_accounts', replace_hash)
    from auth_logging import write_auth_event
    write_auth_event("hub", "ADMIN_PASSWORD_RECOVERED", "success",
                     ip="local-console", target_id="admin", reason="local_recovery_tool")


def main():
    print('ADMIN PASSWORD RESET')
    print('The current password is not required. Input is hidden.')
    try:
        # При перенаправленном вводе не допускаем чтение пароля с выводом на экран.
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            password = getpass('New password: ')
            confirmation = getpass('Repeat password: ')
        if password != confirmation:
            raise ValueError('Passwords do not match. Nothing was changed.')
        reset_password(password)
    except (KeyboardInterrupt, EOFError):
        print('\nCancelled.')
        return 1
    except Exception as error:
        print(f'ERROR: {error}')
        return 1
    print('Admin password updated. Previous admin sessions are now invalid.')
    print('Other accounts and settings were not changed. Hub restart is not required.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
