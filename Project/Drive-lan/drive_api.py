import os
import shutil
import tempfile
from threading import BoundedSemaphore
from pathlib import Path

from flask import Blueprint
from flask import Response
from flask import current_app
from flask import jsonify
from flask import request
from flask import send_file
from flask import url_for
from flask import g

from drive_core import DEFAULT_CONFIG
from drive_core import DriveError
from drive_core import natural_sort_key
from drive_core import positive_int
from drive_search import stream_search
from drive_streaming import send_preview_file
from drive_trash import move_to_trash, remove_permanently
from embedded_audio_artwork import artwork_signature_mime, read_embedded_artwork


PREVIEW_KINDS = frozenset({"image", "video", "audio", "pdf", "html", "text"})


def api_error(message, status=400):
    return jsonify({"ok": False, "error": message}), status


def decode_text(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig", True

    for encoding in ("utf-8", "cp1251"):
        try:
            return raw.decode(encoding), encoding, True
        except UnicodeDecodeError:
            continue

    return raw.decode("utf-8", errors="replace"), "utf-8", False


def text_preview_payload(storage, target):
    size = target.stat().st_size
    preview_limit = positive_int(
        storage.config.get("preview_text_kb"),
        DEFAULT_CONFIG["preview_text_kb"],
    ) * 1024
    edit_limit = positive_int(
        storage.config.get("max_text_edit_kb"),
        DEFAULT_CONFIG["max_text_edit_kb"],
    ) * 1024
    read_limit = size if size <= edit_limit else min(preview_limit, edit_limit)
    with target.open("rb") as source:
        raw = source.read(read_limit)
    text, encoding, decoded_cleanly = decode_text(raw)

    return {
        "text": text,
        "encoding": encoding,
        "truncated": size > len(raw),
        "editable": not storage.read_only and size <= edit_limit and decoded_cleanly,
    }


def ensure_preview_size(storage, target):
    max_megabytes = positive_int(
        storage.config.get("max_preview_mb"),
        DEFAULT_CONFIG["max_preview_mb"],
    )
    max_bytes = max_megabytes * 1024 * 1024
    file_size = target.stat().st_size
    if file_size > max_bytes:
        actual_megabytes = file_size / (1024 * 1024)
        raise DriveError(
            f"Предпросмотр запрещен: файл {actual_megabytes:.1f} МБ, лимит {max_megabytes} МБ",
            413,
        )


def create_drive_api(storage):
    api = Blueprint("drive_api", __name__, url_prefix="/api")
    archive_slots = BoundedSemaphore(1)

    @api.errorhandler(DriveError)
    def handle_drive_error(error):
        return api_error(str(error), error.status)

    @api.get("/status")
    def status():
        roots = storage.configured_roots()
        return jsonify({"ok": True, "roots": len(roots), "read_only": storage.read_only})

    @api.get("/roots")
    def roots():
        available_roots = storage.configured_roots()
        return jsonify(
            {
                "ok": True,
                "roots": [
                    {
                        "id": root["id"],
                        "label": root["label"],
                        "permissions": storage.permissions_for(root),
                    }
                    for root in available_roots
                ],
                "default_root": next((root["id"] for root in available_roots
                                      if root["id"] == str(storage.config.get("default_root") or "").lower()),
                                     available_roots[0]["id"] if available_roots else ""),
                "is_admin": g.account["is_admin"],
                "read_only": storage.read_only,
            }
        )

    @api.get("/taskbar-pins")
    def taskbar_pins():
        return jsonify(
            {
                "ok": True,
                "configured": True,
                "pins": storage.taskbar_pins(),
            }
        )

    @api.put("/taskbar-pins")
    def update_taskbar_pins():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("pins"), list):
            return api_error("Pins array is required")
        pins = storage.set_taskbar_pins(data["pins"])
        return jsonify({"ok": True, "pins": pins})

    @api.get("/list")
    def list_folder():
        root = storage.get_root(request.args.get("root"))
        current = storage.safe_target(root, request.args.get("path"), must_exist=True)

        if not current.is_dir():
            raise DriveError("Path is not a folder")

        if request.args.get("count") == "1":
            try:
                count = 0
                with os.scandir(current) as children:
                    for child in children:
                        try:
                            if not child.is_symlink() and not child.is_junction():
                                count += 1
                        except OSError:
                            continue
            except OSError as error:
                raise DriveError(f"Cannot read folder: {error}", 403) from error
            return jsonify({"ok": True, "count": count})

        try:
            children = list(current.iterdir())
        except OSError as error:
            raise DriveError(f"Cannot read folder: {error}", 403) from error

        entries = []
        skipped = 0

        for child in children:
            try:
                if storage.is_link_like(child):
                    skipped += 1
                    continue
                entries.append(storage.entry_data(root, child))
            except OSError:
                skipped += 1

        entries.sort(key=lambda item: (not item["is_dir"], natural_sort_key(item["name"])))

        return jsonify(
            {
                "ok": True,
                "root": {"id": root["id"], "label": root["label"]},
                "path": storage.relative_path(root, current),
                "entries": entries,
                "skipped": skipped,
            }
        )

    @api.get("/search")
    def search():
        term = request.args.get("q", "").strip()
        if not term or len(term) > 255:
            raise DriveError("Введите имя или часть имени файла длиной до 255 символов")
        requested = request.args.get("root")
        roots = [storage.get_root(requested)] if requested else storage.configured_roots()
        return Response(stream_search(storage, roots, term.casefold()), mimetype="application/x-ndjson",
                        headers={"X-Accel-Buffering": "no"})

    @api.get("/disk-usage")
    def disk_usage():
        root = storage.get_root(request.args.get("root"))
        usage = shutil.disk_usage(root["path"])
        return jsonify(
            {
                "ok": True,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
            }
        )

    @api.post("/mkdir")
    def mkdir():
        storage.ensure_writable()
        data = request.get_json(silent=True) or {}
        root = storage.get_root(data.get("root"))
        parent = storage.safe_target(root, data.get("path"), must_exist=True)
        name = storage.safe_name(data.get("name"))

        if not parent.is_dir():
            raise DriveError("Path is not a folder")

        target = storage.safe_target(root, storage.relative_path(root, parent / name), allow_root=False)

        if target.exists():
            raise DriveError("Folder already exists", 409)

        target.mkdir()
        return jsonify({"ok": True, "entry": storage.entry_data(root, target)})

    @api.post("/create-file")
    def create_file():
        storage.ensure_writable()
        data = request.get_json(silent=True) or {}
        root = storage.get_root(data.get("root"))
        parent = storage.safe_target(root, data.get("path"), must_exist=True)
        name = storage.safe_name(data.get("name"))

        if not parent.is_dir():
            raise DriveError("Path is not a folder")

        target = storage.safe_target(root, storage.relative_path(root, parent / name), allow_root=False)
        if target.exists():
            raise DriveError("File already exists", 409)

        target.touch(exist_ok=False)
        return jsonify({"ok": True, "entry": storage.entry_data(root, target)})

    @api.post("/upload")
    def upload():
        storage.ensure_writable()
        root = storage.get_root(request.form.get("root"))
        destination = storage.safe_target(root, request.form.get("path"), must_exist=True)

        if not destination.is_dir():
            raise DriveError("Path is not a folder")

        saved = []

        for upload_file in request.files.getlist("files"):
            if not upload_file or not upload_file.filename:
                continue

            name = storage.safe_name(upload_file.filename)
            while True:
                target = storage.unique_path(destination / name)
                try:
                    output = target.open('xb')
                except FileExistsError:
                    continue
                break
            try:
                with output:
                    upload_file.save(output)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            saved.append(storage.entry_data(root, target))

        if not saved:
            raise DriveError("No files received")

        return jsonify({"ok": True, "entries": saved})

    @api.post("/rename")
    def rename():
        storage.ensure_writable()
        data = request.get_json(silent=True) or {}
        root = storage.get_root(data.get("root"))
        target = storage.safe_target(root, data.get("path"), must_exist=True, allow_root=False)
        name = storage.safe_name(data.get("name"))
        renamed = storage.safe_target(root, storage.relative_path(root, target.parent / name), allow_root=False)

        if renamed.exists():
            raise DriveError("Name already exists", 409)

        target.rename(renamed)
        return jsonify({"ok": True, "entry": storage.entry_data(root, renamed)})

    @api.get("/delete-policy")
    def delete_policy():
        return jsonify({"skip_trash": storage.skip_trash})

    @api.post("/delete")
    def delete():
        storage.ensure_writable()
        data = request.get_json(silent=True) or {}
        skip_trash = storage.skip_trash
        if data.get("skip_trash", False) is not skip_trash:
            raise DriveError("Режим удаления изменился. Подтвердите действие ещё раз.", 409)
        root = storage.get_root(data.get("root"))
        target = storage.safe_target(root, data.get("path"), must_exist=True, allow_root=False, reject_links=True)

        if skip_trash:
            remove_permanently(target)
        else:
            move_to_trash(target, storage.config.get("trash_folder", ""))

        return jsonify(ok=True, disposition="permanent" if skip_trash else "trash")

    @api.get("/preview")
    def preview():
        root = storage.get_root(request.args.get("root"))
        target = storage.safe_target(root, request.args.get("path"), must_exist=True, allow_root=False)

        if target.is_dir():
            raise DriveError("Folders do not have file previews")

        ensure_preview_size(storage, target)
        source_kind = storage.file_kind(target)
        if source_kind not in PREVIEW_KINDS:
            raise DriveError("Предпросмотр этого формата запрещен; файл можно только скачать", 415)
        kind = source_kind
        payload = {"ok": True, "entry": storage.entry_data(root, target), "kind": kind}

        if kind in {"image", "video", "audio", "pdf", "html"}:
            payload["file_url"] = url_for("drive_api.serve_file", root=root["id"], path=storage.relative_path(root, target))
        if kind in {"text", "html"}:
            payload.update(text_preview_payload(storage, target))
            payload["editable"] = payload["editable"] and storage.permissions_for(root)["modify"]

        return jsonify(payload)

    @api.post("/text")
    def save_text():
        storage.ensure_writable()
        data = request.get_json(silent=True) or {}
        root = storage.get_root(data.get("root"))
        target = storage.safe_target(root, data.get("path"), must_exist=True, allow_root=False)

        if target.is_dir() or storage.file_kind(target) not in {"text", "html"}:
            raise DriveError("Only text and HTML files can be edited", 415)

        text = data.get("text")
        if not isinstance(text, str):
            raise DriveError("Text content is required")

        encoding = str(data.get("encoding") or "utf-8").lower()
        if encoding not in {"utf-8", "utf-8-sig", "cp1251"}:
            raise DriveError("Unsupported text encoding", 415)

        max_bytes = positive_int(
            storage.config.get("max_text_edit_kb"),
            DEFAULT_CONFIG["max_text_edit_kb"],
        ) * 1024
        if target.stat().st_size > max_bytes:
            raise DriveError("File is too large to edit", 413)

        try:
            content = text.encode(encoding)
        except UnicodeEncodeError as error:
            raise DriveError(f"Text cannot be saved as {encoding}", 422) from error

        if len(content) > max_bytes:
            raise DriveError("Edited text exceeds the configured size limit", 413)

        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary.write(content)
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary_path = Path(temporary.name)
            try:
                shutil.copymode(target, temporary_path)
            except OSError:
                pass
            os.replace(temporary_path, target)
            temporary_path = None
        except OSError as error:
            raise DriveError(f"Cannot save file: {error}", 500) from error
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        return jsonify(
            {
                "ok": True,
                "entry": storage.entry_data(root, target),
                "encoding": encoding,
            }
        )

    @api.get("/file")
    def serve_file():
        root = storage.get_root(request.args.get("root"))
        target = storage.safe_target(root, request.args.get("path"), must_exist=True, allow_root=False)

        if target.is_dir():
            raise DriveError("Folders cannot be opened as files")

        kind = storage.file_kind(target)
        if kind not in PREVIEW_KINDS:
            raise DriveError("Открытие этого формата запрещено; файл можно только скачать", 415)
        ensure_preview_size(storage, target)
        return send_preview_file(target, kind)

    @api.get("/audio-cover")
    def audio_cover():
        root = storage.get_root(request.args.get("root"))
        target = storage.safe_target(root, request.args.get("path"), must_exist=True, allow_root=False)
        if not target.is_file() or storage.file_kind(target) != "audio":
            raise DriveError("Обложка доступна только для аудиофайлов", 415)
        ensure_preview_size(storage, target)

        artwork = read_embedded_artwork(target)
        mime = artwork_signature_mime(artwork[0]) if artwork else None
        if mime:
            response = Response(artwork[0], mimetype=mime)
        else:
            placeholder = Path(current_app.static_folder) / "icons/icon/music-placeholder.png"
            response = send_file(placeholder, conditional=False, etag=False)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @api.get("/download")
    def download():
        root = storage.get_root(request.args.get("root"))
        target = storage.safe_target(root, request.args.get("path"), must_exist=True, allow_root=False)
        threshold = positive_int(
            storage.config.get("download_zip_threshold_mb"),
            DEFAULT_CONFIG["download_zip_threshold_mb"],
        ) * 1024 * 1024

        if target.is_dir() or target.stat().st_size > threshold:
            if not archive_slots.acquire(blocking=False):
                raise DriveError('Другой архив ещё готовится или скачивается', 503)
            archive = None
            def cleanup():
                try:
                    if archive is not None:
                        archive.close()
                finally:
                    archive_slots.release()
            try:
                archive = storage.build_archive(target)
                size = archive.tell()
                archive.seek(0)
                response = send_file(archive, as_attachment=True, download_name=f"{target.name}.zip", conditional=False)
                response.content_length = size
                response.make_conditional(request, accept_ranges=True, complete_length=size)
                response.direct_passthrough = False
                response.call_on_close(cleanup)
            except BaseException:
                cleanup()
                raise
            return response

        return send_file(target, as_attachment=True, download_name=target.name)

    return api
