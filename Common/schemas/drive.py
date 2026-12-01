from .fields import obj, text, boolean, integer, array, complete

ROOT = obj({
    'id': text(required=True, nonempty=True),
    'path': text(required=True, nonempty=True),
    'label': text(),
})
PIN = obj({
    'rootId': text(required=True, nonempty=True),
    'path': text(required=True, nonempty=True, predicate=lambda value:
                 bool(value.replace('\\','/').strip('/').strip()) and
                 ':' not in value and '\x00' not in value and '..' not in value.replace('\\','/').split('/')),
    'name': text(), 'kind': text(), 'isDir': boolean(), 'extension': text(),
})
PINS = array(PIN, max_items=100)
PERSONAL = obj({'taskbar_pins': array(PIN, default=[], max_items=100)})
DOCUMENT = obj({
    'roots': array(ROOT, unique=lambda item:item['id'].strip().casefold()),
    'default_root': text(), 'discover_host_drives': boolean(),
    'read_only': boolean(), 'trash_folder': text(), 'skip_trash': boolean(default=True),
    **{key:integer(minimum=1) for key in ('max_upload_mb','max_preview_mb','preview_text_kb','max_text_edit_kb')},
    'download_zip_threshold_mb': integer(minimum=0),
})


def prepare(data, path):
    value = complete(data, DOCUMENT, path)
    # Discard settings for the removed command runner on old installations.
    value.pop('terminal', None)
    return value
