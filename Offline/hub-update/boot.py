"""Выбирает проверенное окружение для управляемого запуска Hub."""

from update_state import ROOT, State, get, profile_python


if __name__ == '__main__':
    state = State(ROOT)
    if (state.path / 'state.sqlite3').is_file():
        with state.transaction() as db:
            profile = get(db, 'profile')
            transaction = get(db, 'transaction') or {}
        if transaction.get('phase') in {'replacing', 'rollback', 'rollback_restart'}:
            raise SystemExit('Дождитесь восстановления файлов службой hub-lii-update.')
        if profile:
            print(profile_python(ROOT, profile))
