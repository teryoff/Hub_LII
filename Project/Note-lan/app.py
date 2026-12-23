import sys
import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4

from flask import Flask
from flask import abort
from flask import jsonify
from flask import render_template
from flask import request
from flask import send_file

PROJECT_ROOT = Path(__file__).resolve().parents[2]

sys.path.append(
    str(
        PROJECT_ROOT / "Common"
    )
)

from common_config import get_service_port
from service_links import install_service_links
from common_config import get_service_title
from service_auth import install_service_auth
from account_access_rules import action_allowed
from note_storage import (
    load_own_config, update_own_config, visible_notes, read_visible_note,
    note_view, current_account,
)
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_service_started

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024**2
# Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
try:
    from pathlib import Path as _ThemePath
    _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
    if _theme_file.is_file():
        from runpy import run_path as _theme_run
        _theme_run(str(_theme_file))['install'](app)
except Exception as _theme_error:
    app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
# Конец подключения необязательной темы.
SERVICE_ID = "notelan"
install_service_auth(app, SERVICE_ID)
install_service_links(app)

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

NOTELAN_CONFIG_NAME = "notelan"
RICH_CONTENT_PREFIX = "<!--NOTELAN_RICH_V1-->"
MARKDOWN_CONTENT_PREFIX = "<!--NOTELAN_MARKDOWN_V1-->\n"


def now_text():

    return datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def load_config():
    return load_own_config()


def update_config(callback):
    return update_own_config(callback)


def service_port():
    return get_service_port(
        SERVICE_ID
    )


def clean_title(title):

    title = str(
        title or ""
    ).strip()

    if not title:
        return "UNTITLED"

    return title[:120]


class NoteTextExtractor(HTMLParser):

    def __init__(self):
        super().__init__(
            convert_charrefs=True
        )
        self.parts = []

    def handle_data(self, data):
        self.parts.append(
            data
        )

    def handle_starttag(self, tag, attrs):
        if tag in {
            "br",
            "p",
            "div",
            "li",
            "blockquote",
            "pre",
            "h1",
            "h2",
            "h3"
        }:
            self.parts.append(
                " "
            )


def note_plain_text(content):

    value = str(
        content or ""
    ).removeprefix(MARKDOWN_CONTENT_PREFIX)

    if not value.startswith(
        RICH_CONTENT_PREFIX
    ):
        value = re.sub(
            r"\[color=#[0-9a-fA-F]{6}\]([\s\S]*?)\[/color\]",
            r"\1",
            value
        )
        value = re.sub(
            r"\[([^\]\n]+)\]\((https?://[^)\n]+)\)",
            r"\1",
            value
        )
        value = re.sub(
            r"\*\*([^*\n]+)\*\*",
            r"\1",
            value
        )
        value = re.sub(
            r"(?:==|~~)([^\n]+?)(?:==|~~)",
            r"\1",
            value
        )
        return value

    parser = NoteTextExtractor()
    parser.feed(
        value[len(RICH_CONTENT_PREFIX):]
    )
    parser.close()

    return " ".join(
        "".join(
            parser.parts
        ).split()
    )


def note_preview(content):

    return note_plain_text(
        content
    ).replace(
        "\n",
        " "
    )[:160]


def note_summary(note):

    content = note.get(
        "content",
        ""
    )
    plain_text = note_plain_text(
        content
    )

    return {
        "owner_id": note["owner_id"],
        "owner_name": note["owner_name"],
        "shared": note["shared"],
        "can_edit": note["can_edit"],
        "id": note.get(
            "id",
            ""
        ),
        "title": note.get(
            "title",
            "UNTITLED"
        ),
        "created": note.get(
            "created",
            ""
        ),
        "updated": note.get(
            "updated",
            ""
        ),
        "size": len(
            plain_text
        ),
        "preview": note_preview(
            content
        )
    }


def find_note(notes, note_id):

    for note in notes:
        if note.get(
            "id"
        ) == note_id:
            return note

    return None


def sorted_notes(notes):

    return sorted(
        notes,
        key=lambda note: note.get(
            "updated",
            ""
        ),
        reverse=True
    )


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/note.ico"
    )


@app.route("/")
def index():

    return render_template(
        "index.html",
        can_publish=action_allowed(current_account(), 'note_publish'),
        page_title=get_service_title(
            SERVICE_ID,
            "NOTELAN"
        )
    )


@app.route("/api/notes")
def api_notes():

    notes = sorted_notes(
        visible_notes()
    )

    return jsonify(
        {
            "count": len(
                notes
            ),
            "notes": [
                note_summary(
                    note
                )
                for note in notes
            ]
        }
    )


@app.route("/api/notes/<note_id>")
def api_note(note_id):
    return jsonify(read_visible_note(note_id))


def check_note_size(notes, content, *, excluding=None):
    size = len(content.encode('utf-8', errors='surrogatepass'))
    if size > 1024**2:
        abort(413, description='Записка превышает 1 МиБ')
    total = sum(len(item.get('content', '').encode('utf-8', errors='surrogatepass'))
                for item in notes if item is not excluding)
    if total + size > 16 * 1024**2 or excluding is None and len(notes) >= 5000:
        abort(413, description='Исчерпан лимит личных записок')


@app.route("/api/notes", methods=["POST"])
def api_create_note():

    payload = request.get_json(
        silent=True
    ) or {}

    if not isinstance(payload, dict):
        return jsonify(error="bad request"), 400

    title = clean_title(
        payload.get(
            "title"
        )
    )
    content = str(
        payload.get(
            "content",
            ""
        )
    )
    created = now_text()

    note = {
        "id": uuid4().hex,
        "title": title,
        "content": content,
        "owner_id": current_account()["user_id"],
        "shared": False,
        "created": created,
        "updated": created
    }

    def add(config):
        check_note_size(config['notes'], content)
        config["notes"].append(note)

    update_config(add)

    return jsonify(
        note_view(note, current_account())
    ), 201


@app.route("/api/notes/<note_id>", methods=["PUT"])
def api_update_note(note_id):

    payload = request.get_json(
        silent=True
    ) or {}

    if not isinstance(payload, dict) or ("shared" in payload and type(payload["shared"]) is not bool):
        return jsonify(error="shared must be boolean"), 400

    state = {"found": False}

    def update_note(config):
        note = find_note(config["notes"], note_id)
        if note is None:
            return
        state["found"] = True
        if "shared" in payload:
            if payload["shared"] is True and note.get("shared") is not True and not action_allowed(current_account(), 'note_publish'):
                abort(403, description='Нет права публиковать записки')
            note["shared"] = payload["shared"]
        note["owner_id"] = current_account()["user_id"]
        note["title"] = clean_title(
            payload.get("title", note.get("title"))
        )
        content = str(
            payload.get("content", note.get("content", ""))
        )
        if content != note.get("content", ""):
            check_note_size(config['notes'], content, excluding=note)
        note["content"] = content
        note["updated"] = now_text()

    config = update_config(update_note)
    if not state["found"]:
        return jsonify(
            {
                "error": "note not found"
            }
        ), 404

    note = find_note(config["notes"], note_id)

    return jsonify(
        note_view(note, current_account())
    )


@app.route("/api/notes/<note_id>", methods=["DELETE"])
def api_delete_note(note_id):

    state = {"found": False, "title": ""}

    def delete_note(config):
        note = find_note(config["notes"], note_id)
        if note is None:
            return
        state["found"] = True
        state["title"] = note.get("title", "")
        config["notes"] = [
            item
            for item in config["notes"]
            if item.get("id") != note_id
        ]

    update_config(delete_note)
    if not state["found"]:
        return jsonify(
            {
                "error": "note not found"
            }
        ), 404

    return jsonify(
        {
            "ok": True
        }
    )


@app.errorhandler(404)
def page_not_found(error):

    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "PAGE NOT FOUND"
        ),
    ), 404


if __name__ == "__main__":
    port = service_port()
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
