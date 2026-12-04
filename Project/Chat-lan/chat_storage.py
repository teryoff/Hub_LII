"""История чатов конкретного аккаунта. Черновики сохраняются после остановки или сбоя генерации."""
from contextlib import closing, contextmanager
import sqlite3
from time import time
from uuid import uuid4

from common_config import CONFIG_DIR
from chat_files import ChatFiles

DATABASE = CONFIG_DIR / 'chatlan_catalog' / 'chatlan_catalog.sqlite3'
PAGE_SIZE = 60


class ChatQuotaExceeded(ValueError):
    pass


class ChatStore:
    def __init__(self, path=DATABASE):
        self.path = path
        self.files = ChatFiles(path.parent.resolve() / 'files')
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '', updated REAL NOT NULL,
                    summary TEXT NOT NULL DEFAULT '', summarized_through INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS chats_owner ON chats(owner, updated DESC);
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                    role TEXT NOT NULL, content TEXT NOT NULL, state TEXT NOT NULL, model TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat, id);
                UPDATE messages SET state = 'stopped' WHERE state = 'streaming';
            ''')
            self.files.recover_deletions(db)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            yield db

    @staticmethod
    def get(db, owner, chat):
        return db.execute('SELECT * FROM chats WHERE owner=? AND id=?', (owner, chat)).fetchone()

    def chats(self, owner):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT id, title, model, updated FROM chats WHERE owner=? ORDER BY updated DESC, id', (owner,))]

    def page(self, owner, chat, before):
        with self.connect() as db:
            record = self.get(db, owner, chat)
            if record is None:
                return None
            rows = [dict(row) for row in db.execute('''SELECT id, role, content, state, model FROM messages
                WHERE chat=? AND id<? ORDER BY id DESC LIMIT ?''', (chat, before, PAGE_SIZE + 1))]
            return {'id': chat, 'title': record['title'], 'model': record['model'],
                    'messages': rows[:PAGE_SIZE][::-1], 'has_older': len(rows) > PAGE_SIZE}

    def delete(self, owner, chat):
        with self.connect() as db:
            row = self.get(db, owner, chat)
            if row is None:
                return False
            with self.files.staged_delete(chat, row['title']):
                db.execute('DELETE FROM chats WHERE owner=? AND id=?', (owner, chat))
                db.commit()
        return True

    def begin(self, owner, chat, model, message, attachments=()):
        created = []
        try:
            with self.connect() as db:
                # Сериализуем проверку квоты с записью, включая другие процессы.
                db.execute('BEGIN IMMEDIATE')
                used, count = db.execute('''SELECT COALESCE(SUM(length(CAST(m.content AS BLOB))), 0), COUNT(m.id)
                    FROM chats c LEFT JOIN messages m ON m.chat=c.id WHERE c.owner=?''', (owner,)).fetchone()
                # Сохраняемый текст уже включает содержимое вложений. Учитываем их копии и запас под ответ.
                attachment_bytes = sum(len(data) for _, data, _ in attachments)
                if (count >= 20000 or used + len(message.encode('utf-8')) + attachment_bytes + 256 * 1024 > 64 * 1024**2):
                    raise ChatQuotaExceeded('Исчерпана квота истории ChatLAN. Удали ненужный диалог.')
                if chat is None:
                    chat = uuid4().hex
                    title = ' '.join(message.strip().splitlines()[0].split())[:70]
                    db.execute('INSERT INTO chats(id, owner, title, model, updated) VALUES(?, ?, ?, ?, ?)',
                               (chat, owner, title, model, time()))
                else:
                    row = self.get(db, owner, chat)
                    if row is None:
                        return None
                    title = row['title']
                    db.execute('UPDATE chats SET model=?, updated=? WHERE id=?', (model, time(), chat))
                self.files.save(chat, title, attachments, created)
                db.execute('INSERT INTO messages(chat, role, content, state, model) VALUES(?, ?, ?, ?, ?)',
                           (chat, 'user', message, 'done', model))
                cursor = db.execute('INSERT INTO messages(chat, role, content, state, model) VALUES(?, ?, ?, ?, ?)',
                                    (chat, 'assistant', '', 'streaming', model))
                return chat, cursor.lastrowid
        except BaseException:
            for file in created:
                file.unlink(missing_ok=True)
            raise

    def context(self, chat, draft):
        with self.connect() as db:
            record = db.execute('SELECT summary, summarized_through FROM chats WHERE id=?', (chat,)).fetchone()
            recent = db.execute('''SELECT id, role, content FROM messages
                WHERE chat=? AND id<? AND content<>'' ORDER BY id DESC LIMIT 7''', (chat, draft)).fetchall()[::-1]
            return record['summary'], record['summarized_through'], [dict(row) for row in recent]

    def older(self, chat, after, before):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT id, role, content FROM messages
                WHERE chat=? AND id>? AND id<? AND content<>'' ORDER BY id LIMIT 4''', (chat, after, before))]

    def summarize(self, chat, through, summary):
        with self.connect() as db:
            db.execute('UPDATE chats SET summary=?, summarized_through=? WHERE id=?', (summary, through, chat))

    def save_answer(self, draft, content, state):
        with self.connect() as db:
            db.execute('UPDATE messages SET content=?, state=? WHERE id=?', (content, state, draft))
