import sys
import uuid
from pathlib import Path

from flask import Flask
from flask import jsonify
from flask import render_template
from flask import request
from flask import send_file


sys.path.append(
    str(
        Path(__file__).resolve().parents[2] /
        "Common"
    )
)

from common_config import get_service_port
from service_links import install_service_links
from service_auth import install_service_auth
from common_config import get_service_title
from common_config import LYDKA_CONFIG_DEFAULT as DEFAULT_CONFIG
from lydka_config import load_account_config, update_account_config, history_owner
from wheel_history import WheelHistory
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_service_started


app = Flask(__name__)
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
spin_history = WheelHistory()

SERVICE_ID = "lydkalan"
install_service_links(app)
install_service_auth(app, SERVICE_ID)

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

DEFAULT_COLORS = [
    "#c5891f",
    "#e01818",
    "#12d6bf",
    "#f6f0df",
    "#6f45d8",
    "#2596ff",
    "#36c55f",
    "#f05a28",
    "#e14aaa",
    "#9b7a38",
    "#d8bf45",
    "#495057",
]

def new_id():
    return uuid.uuid4().hex


def color_for_index(index):
    return DEFAULT_COLORS[
        index % len(DEFAULT_COLORS)
    ]


def clean_color(value, index=0):
    color = str(
        value or ""
    ).strip()

    if len(color) == 7 and color.startswith("#"):
        try:
            int(
                color[1:],
                16
            )
            return color.lower()
        except ValueError:
            pass

    return color_for_index(
        index
    )


def clean_weight(value):
    if value in (
        None,
        "",
    ):
        return None

    try:
        number = float(
            str(value).replace(
                ",",
                "."
            )
        )
    except ValueError:
        return None

    if number <= 0:
        return None

    return min(
        number,
        100
    )


def normalize_choice(raw_choice, index=0):
    if not isinstance(
        raw_choice,
        dict
    ):
        return None

    label = str(
        raw_choice.get(
            "label",
            ""
        )
    ).strip()

    if not label:
        return None

    return {
        "id": raw_choice.get("id") or new_id(),
        "label": label[:80],
        "color": clean_color(
            raw_choice.get("color"),
            index
        ),
        "weight": clean_weight(
            raw_choice.get("weight")
        ),
    }


def load_config():
    return load_account_config(DEFAULT_CONFIG)


def update_config(callback):
    return update_account_config(callback, DEFAULT_CONFIG)


def get_wheel(data, wheel_id):
    for wheel in data["wheels"]:
        if wheel["id"] == wheel_id:
            return wheel
    return None


def state_response(data):
    data = {**data, "wheels": spin_history.snapshot(history_owner(), data["wheels"])}
    active_wheel = get_wheel(
        data,
        data["active_wheel_id"]
    ) or data["wheels"][0]

    return {
        "active_wheel_id": active_wheel["id"],
        "active_wheel": active_wheel,
        "wheels": data["wheels"],
    }


@app.route("/favicon.ico")
def favicon():
    return send_file(
        "static/icons/ludka.ico"
    )


@app.route("/")
def index():
    return render_template(
        "index.html",
        page_title=get_service_title(
            SERVICE_ID,
            "LYDKA-LAN"
        )
    )


@app.route("/api/state")
def api_state():
    return jsonify(
        state_response(
            load_config()
        )
    )


@app.route(
    "/api/wheels",
    methods=["POST"]
)
def api_add_wheel():
    payload = request.get_json(
        silent=True
    ) or {}
    name = str(
        payload.get(
            "name",
            ""
        )
    ).strip()[:60] or "NEW WHEEL"

    def add_wheel(data):
        wheel = {
            "id": new_id(),
            "name": name,
            "choices": [],
        }
        data["wheels"].append(wheel)
        data["active_wheel_id"] = wheel["id"]

    data = update_config(add_wheel)

    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>",
    methods=["PATCH"]
)
def api_update_wheel(wheel_id):
    payload = request.get_json(
        silent=True
    ) or {}
    state = {"found": False}

    def update_wheel(data):
        wheel = get_wheel(data, wheel_id)
        if wheel is None:
            return
        state["found"] = True
        name = str(payload.get("name", wheel["name"])).strip()[:60]
        if name:
            wheel["name"] = name

    data = update_config(update_wheel)
    if not state["found"]:
        return jsonify({"success": False}), 404
    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>",
    methods=["DELETE"]
)
def api_delete_wheel(wheel_id):
    state = {"found": False, "last": False}

    def delete_wheel(data):
        if get_wheel(data, wheel_id) is None:
            return
        state["found"] = True
        if len(data["wheels"]) <= 1:
            state["last"] = True
            return
        data["wheels"] = [
            wheel
            for wheel in data["wheels"]
            if wheel["id"] != wheel_id
        ]
        if data["active_wheel_id"] == wheel_id:
            data["active_wheel_id"] = data["wheels"][0]["id"]

    data = update_config(delete_wheel)
    if not state["found"]:
        return jsonify({"success": False}), 404
    if state["last"]:
        return jsonify({
            "success": False,
            "message": "LAST WHEEL"
        }), 400
    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>/activate",
    methods=["POST"]
)
def api_activate_wheel(wheel_id):
    state = {"found": False}

    def activate_wheel(data):
        if get_wheel(data, wheel_id) is None:
            return
        state["found"] = True
        data["active_wheel_id"] = wheel_id

    data = update_config(activate_wheel)
    if not state["found"]:
        return jsonify({"success": False}), 404
    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>/choices",
    methods=["POST"]
)
def api_add_choice(wheel_id):
    payload = request.get_json(silent=True) or {}
    state = {"found": False, "empty": False}

    def add_choice(data):
        wheel = get_wheel(data, wheel_id)
        if wheel is None:
            return
        state["found"] = True
        choice = normalize_choice(payload, len(wheel["choices"]))
        if choice is None:
            state["empty"] = True
            return
        wheel["choices"].append(choice)

    data = update_config(add_choice)
    if not state["found"]:
        return jsonify({"success": False}), 404
    if state["empty"]:
        return jsonify({
            "success": False,
            "message": "EMPTY CHOICE"
        }), 400

    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>/choices/<choice_id>",
    methods=["PATCH"]
)
def api_update_choice(wheel_id, choice_id):
    payload = request.get_json(
        silent=True
    ) or {}
    state = {"found": False}

    def update_choice(data):
        wheel = get_wheel(data, wheel_id)
        if wheel is None:
            return
        for index, choice in enumerate(wheel["choices"]):
            if choice.get("id") != choice_id:
                continue
            state["found"] = True
            if "label" in payload:
                label = str(payload.get("label", "")).strip()
                if label:
                    choice["label"] = label[:80]
            if "color" in payload:
                choice["color"] = clean_color(payload.get("color"), index)
            if "weight" in payload:
                choice["weight"] = clean_weight(payload.get("weight"))
            break

    data = update_config(update_choice)
    if not state["found"]:
        return jsonify({"success": False}), 404
    return jsonify({
        "success": True,
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>/choices/<choice_id>",
    methods=["DELETE"]
)
def api_delete_choice(wheel_id, choice_id):
    state = {"wheel_found": False, "deleted": False}

    def delete_choice(data):
        wheel = get_wheel(data, wheel_id)
        if wheel is None:
            return
        state["wheel_found"] = True
        before = len(wheel["choices"])
        wheel["choices"] = [
            choice
            for choice in wheel["choices"]
            if choice.get("id") != choice_id
        ]
        state["deleted"] = len(wheel["choices"]) != before

    data = update_config(delete_choice)
    if not state["wheel_found"]:
        return jsonify({"success": False}), 404

    return jsonify({
        "success": state["deleted"],
        "state": state_response(data),
    })


@app.route(
    "/api/wheels/<wheel_id>/history",
    methods=["POST"]
)
def api_add_history(wheel_id):
    payload = request.get_json(
        silent=True
    ) or {}
    label = str(
        payload.get(
            "label",
            ""
        )
    ).strip()

    if not label:
        return jsonify({
            "success": False
        }), 400

    if get_wheel(load_config(), wheel_id) is None:
        return jsonify({"success": False}), 404
    spin_count = spin_history.record(history_owner(), wheel_id, label[:80])

    return jsonify({
        "success": True,
        "spin_count": spin_count,
    })


@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404


if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
