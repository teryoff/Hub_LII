"""Personal notes and read-only publication; each note stays in its owner's file."""
from flask import abort, g, request
from common_config import (
    NOTELAN_CONFIG_DEFAULT, load_named_config, get_user_config_file, load_user_config, update_user_config,
)


def current_account():
    account = getattr(g, "account", None)
    if not isinstance(account, dict) or not account.get("user_id"):
        abort(401)
    return account


def load_own_config():
    account = current_account()
    return load_user_config(account["user_id"], "notelan", NOTELAN_CONFIG_DEFAULT)


def update_own_config(callback):
    account = current_account()
    if request.args.get("owner", account["user_id"]) != account["user_id"]:
        abort(404)
    return update_user_config(account["user_id"], "notelan", callback, NOTELAN_CONFIG_DEFAULT)


def note_view(note, owner):
    # Never trust owner_id/can_edit fields stored inside a note or submitted by a client.
    return {
        **{key: note.get(key, "") for key in ("id", "title", "content", "created", "updated")},
        "owner_id": owner["user_id"],
        "owner_name": owner.get("username", ""),
        "can_edit": owner["user_id"] == current_account()["user_id"],
        "shared": note.get("shared") is True,
    }


def shared_owners():
    account = current_account()
    users = load_named_config("hub_accounts").get("users", {})
    for user_id, user in users.items():
        if user_id == account["user_id"] or not isinstance(user, dict):
            continue
        services = user.get("allowed_services", [])
        if user.get("is_admin") is not True and (not isinstance(services, list) or "notelan" not in services):
            continue
        if not isinstance(user.get("username"), str) or not user.get("password_hash"):
            continue
        yield {"user_id": user_id, "username": user["username"]}


def existing_owner_notes(owner):
    # Do not create files for other accounts just to search for published notes.
    try:
        path = get_user_config_file(owner["user_id"], "notelan")
        if not path.is_file():
            return []
        config = load_user_config(owner["user_id"], "notelan", NOTELAN_CONFIG_DEFAULT)
        return config["notes"]
    except (OSError, ValueError, RuntimeError):
        # A broken or unavailable foreign file must not block the user's own notes.
        return []


def visible_notes():
    account = current_account()
    result = [note_view(note, account) for note in load_own_config()["notes"] if isinstance(note, dict)]
    for owner in shared_owners():
        result.extend(note_view(note, owner) for note in existing_owner_notes(owner)
                      if isinstance(note, dict) and note.get("shared") is True)
    return result


def read_visible_note(note_id):
    account = current_account()
    owner_id = request.args.get("owner", account["user_id"])
    if owner_id == account["user_id"]:
        owner, notes = account, load_own_config()["notes"]
    else:
        owner = next((owner for owner in shared_owners() if owner["user_id"] == owner_id), None)
        if owner is None:
            abort(404)
        notes = existing_owner_notes(owner)
    note = next((note for note in notes if isinstance(note, dict) and note.get("id") == note_id), None)
    if note is None or (owner_id != account["user_id"] and note.get("shared") is not True):
        abort(404)
    return note_view(note, owner)
