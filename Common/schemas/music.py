"""Схемы настроек музыки и отметок «Нравится»."""
from config_defaults import SERVICE_DEFAULTS, MUSICLAN_USER_CONFIG_DEFAULT
from .fields import Field, array, boolean, integer, obj, text, with_defaults

BAND_FREQUENCIES = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
EQUALIZER = with_defaults(obj({
    'enabled': boolean(),
    'preamp_db': Field((int, float), minimum=-12, maximum=6),
    'bands': obj({str(hz): Field((int, float), minimum=-12, maximum=12) for hz in BAND_FREQUENCIES}),
}), MUSICLAN_USER_CONFIG_DEFAULT['equalizer'])

CONFIG = with_defaults(obj({
    **{key: text() for key in ('music_folder', 'albums_folder', 'artists_folder',
                              'playlists_folder', 'podcasts_books_folder')},
    'extra_folders': array(text(nonempty=True)),
}), SERVICE_DEFAULTS['musiclan'])
SHORTCUT = obj({
    'type': text(required=True, values={'folder', 'album', 'artist', 'playlist'}),
    'id': text(required=True, nonempty=True),
    'name': text(default=''),
})
LIKES = with_defaults(obj({
    'schema_version': integer(values={2}),
    'tracks': array(text(nonempty=True), unique=lambda value: value),
    'shortcuts': array(SHORTCUT, unique=lambda value: (value['type'], value['id'].casefold())),
}), MUSICLAN_USER_CONFIG_DEFAULT['likes'])

PERSONAL = with_defaults(obj({
    'likes': LIKES,
    'blacklist': array(text(nonempty=True)),
    'equalizer': EQUALIZER,
}), MUSICLAN_USER_CONFIG_DEFAULT)
