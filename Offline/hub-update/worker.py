"""Отдельный системный процесс установки и восстановления обновлений Hub."""

import argparse
import fcntl
import os
import secrets
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from update_files import Repository, atomic_copy, digest, plan, replace_files, sync_directory, target
from update_runtime import HubService, prepare_environment, verify_offline
from update_state import ROOT, State, UpdateError, get, local_version, log, put, repository, set_worker_ready, version_number


class Worker:
    def __init__(self, root):
        self.root = root
        self.state = State(root)
        self.repo = Repository(self.state.path / 'git')

    def write_log(self, message):
        with self.state.transaction(write=True) as db:
            log(db, message)
            set_worker_ready(db)

    def complete(self, outcome, message, *, installed=None):
        with self.state.transaction(write=True) as db:
            put(db, 'job', None)
            put(db, 'result', outcome)
            if installed:
                put(db, 'installed', installed)
                put(db, 'checked', None)
                put(db, 'installed_source', installed['repository'])
            if outcome in {'installed', 'rolled_back'}:
                put(db, 'transaction', None)
            log(db, message)

    def check(self, job):
        url = repository(self.root)
        if url != job['repository']:
            raise UpdateError('Источник изменился. Запустите проверку ещё раз')
        self.write_log('Проверяем ' + url)
        candidate = self.repo.fetch(url)
        marker = local_version(self.root)
        with self.state.transaction() as db:
            installed = get(db, 'installed')
        prior, certainty = self.repo.baseline(candidate, installed, marker)
        with TemporaryDirectory(prefix='check-', dir=self.state.path) as temp:
            release, files = plan(self.root, self.repo, candidate, prior, Path(temp))
        allowed = version_number(release) >= version_number(marker)
        checked = {'id': job['id'], 'repository': url, 'sha': candidate, 'prior': prior,
                   'certainty': certainty, 'version': release, 'current_version': marker,
                   'allowed': allowed and bool(files or prior != candidate), 'files': files}
        with self.state.transaction(write=True) as db:
            put(db, 'checked', checked)
        self.complete('checked', (f'Доступна {release}, файлов в плане: {len(files)}' if allowed else
                                  f'{release} старее установленной {marker}. Установка отключена'))

    def backup(self, files, directory):
        directory.mkdir(mode=0o700)
        backup_files = []
        for item in files:
            name, before = item['path'], item['before']
            source = target(self.root, name)
            if digest(source) != before:
                raise UpdateError(f'Файл изменился после проверки: {name}')
            if before is not None:
                atomic_copy(source, directory / name)
                if digest(directory / name) != before:
                    raise UpdateError(f'Не удалось проверить резервную копию: {name}')
            backup_files.append({'path': name, 'after': before})
        sync_directory(directory)
        sync_directory(directory.parent)
        return backup_files

    def apply(self, job):
        with self.state.transaction() as db:
            checked = get(db, 'checked')
            old_profile = get(db, 'profile')
        if not checked or job['plan'] != checked['id'] or not checked['allowed']:
            raise UpdateError('План обновления устарел')
        if checked['repository'] != repository(self.root) or checked['current_version'] != local_version(self.root):
            raise UpdateError('Источник или версия изменились. Проверьте обновления ещё раз')
        sha = checked['sha']
        service = HubService(job['port'])
        with TemporaryDirectory(prefix='apply-', dir=self.state.path) as temp:
            stage = Path(temp)
            release, files = plan(self.root, self.repo, sha, checked['prior'], stage)
            if files != checked['files'] or release != checked['version']:
                raise UpdateError('Набор файлов изменился. Проверьте обновления ещё раз')
            changed = {item['path'] for item in files}
            verify_offline(self.root, stage, changed)
            environment = prepare_environment(self.root, stage, changed, sha, job['python'],
                                              (old_profile or {}).get('environment'), self.write_log)
            if repository(self.root) != checked['repository']:
                raise UpdateError('Источник изменился во время подготовки')
            self.write_log('Сохраняем резервную копию заменяемых файлов')
            backup_name = 'backup-' + job['id']
            backup = self.state.path / backup_name
            rollback = self.backup(files, backup)
            new_profile = {'environment': environment, 'sha': sha, 'token': secrets.token_hex(32)}
            transaction = {'job': job['id'], 'backup': backup_name, 'files': rollback, 'profile': old_profile,
                           'version': checked['current_version'], 'port': job['port'], 'phase': 'stopping'}
            with self.state.transaction(write=True) as db:
                put(db, 'transaction', transaction)
            self.write_log('Останавливаем Hub и устанавливаем подтверждённый SHA ' + sha)
            service.stop()
            # После остановки проверяем, что состав замены всё ещё совпадает с резервной копией.
            if any(digest(target(self.root, item['path'])) != item['before'] for item in files):
                service.start()
                with self.state.transaction(write=True) as db:
                    put(db, 'transaction', None)
                raise UpdateError('Файлы изменились перед установкой. Проверьте обновления ещё раз')
            with self.state.transaction(write=True) as db:
                put(db, 'transaction', dict(transaction, phase='replacing'))
            replace_files(self.root, files, stage)
            with self.state.transaction(write=True) as db:
                put(db, 'profile', new_profile)
                put(db, 'transaction', dict(transaction, phase='testing'))
            self.write_log('Проверяем запуск новой версии')
            service.start()
            service.wait(release, new_profile['token'])
        self.repo.run('update-ref', 'refs/update/installed', sha)
        self.complete('installed', f'{release} установлена, Hub ответил на проверку запуска',
                      installed={'version': release, 'sha': sha, 'repository': checked['repository']})
        return any(name.startswith('Offline/hub-update/') for name in changed)

    def rollback(self, transaction):
        restore_files = transaction['phase'] not in {'stopping', 'rollback_restart'}
        with self.state.transaction(write=True) as db:
            if get(db, 'result') == 'rollback_failed':
                return
            rollback_phase = 'rollback' if restore_files else 'rollback_restart'
            put(db, 'transaction', dict(transaction, phase=rollback_phase))
            log(db, 'Восстанавливаем сохранённые файлы после прерванного обновления')
        service = HubService(transaction['port'])
        profile = dict(transaction['profile'] or {}, token=secrets.token_hex(32))
        try:
            backup = self.state.path / transaction['backup']
            if any(item['after'] is not None and digest(backup / item['path']) != item['after']
                   for item in transaction['files']):
                raise UpdateError('Резервная копия повреждена')
            service.stop()
            if restore_files:
                replace_files(self.root, transaction['files'], backup)
            with self.state.transaction(write=True) as db:
                put(db, 'profile', profile)
                put(db, 'transaction', dict(transaction, phase='testing' if restore_files else 'stopping'))
            service.start()
            service.wait(transaction['version'], profile['token'])
        except (OSError, UpdateError) as error:
            self.complete('rollback_failed', f'Откат требует проверки администратора. Копия {transaction["backup"]}. {error}')
        else:
            self.complete('rolled_back', f'Восстановлена версия {transaction["version"]}')

    def once(self):
        with self.state.transaction(write=True) as db:
            set_worker_ready(db)
            if get(db, 'first_source') is None:
                try:
                    put(db, 'first_source', repository(self.root))
                except UpdateError:
                    pass
            recovery = get(db, 'transaction')
            if recovery and get(db, 'result') == 'rollback_failed':
                return False
            job = get(db, 'job')
            if job:
                put(db, 'job', dict(job, phase='running'))
        if recovery:
            self.rollback(recovery)
            return False
        if not job:
            return False
        try:
            if job['type'] == 'check':
                self.check(job)
            elif job['type'] == 'install':
                return self.apply(job)
        except Exception as error:
            self.write_log(str(error) if isinstance(error, UpdateError) else f'Обновление прервано: {type(error).__name__}')
            with self.state.transaction() as db:
                recovery = get(db, 'transaction')
            if recovery:
                self.rollback(recovery)
            elif job['type'] == 'check':
                self.complete('check_failed', 'Не удалось проверить репозиторий')
            else:
                self.complete('failed', 'Обновление остановлено до замены файлов')
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retry-rollback', action='store_true', help='повторить прерванный откат через системную службу')
    args = parser.parse_args()
    if os.getuid() == 0:
        raise SystemExit('Запускайте процесс обновления от обычного пользователя Hub')
    worker = Worker(ROOT)
    if args.retry_rollback:
        with worker.state.transaction(write=True) as db:
            if not get(db, 'transaction') or get(db, 'result') != 'rollback_failed':
                raise SystemExit('Нет отката, ожидающего повторного запуска')
            put(db, 'result', None)
            log(db, 'Администратор запросил повторный откат из Linux')
        return
    with worker.state.transaction():
        pass
    with (worker.state.path / 'worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            if worker.once():
                os.execv(sys.executable, [sys.executable, '-B', __file__])
            time.sleep(2)


if __name__ == '__main__':
    main()
