"""Select preference storage by the authenticated account, never request data."""
from flask import abort, g
from copy import deepcopy
from common_config import (
    MUSICLAN_USER_CONFIG_DEFAULT, load_user_config, update_user_config,
)


def account():
    current = getattr(g, 'account', None)
    if not isinstance(current, dict) or not current.get('user_id'):
        abort(401)
    return current


def personal(callback=None):
    identity = account()['user_id']
    if callback is None:
        return load_user_config(identity, 'musiclan', MUSICLAN_USER_CONFIG_DEFAULT)
    return update_user_config(identity, 'musiclan', callback, MUSICLAN_USER_CONFIG_DEFAULT)


def likes_transaction(callback=None):
    if callback is None:
        return personal()['likes']
    def change(data):
        result = callback(data['likes'])
        if result is not None:
            data['likes'] = result
    return personal(change)['likes']


def blacklist():
    return personal()['blacklist']


def set_track_liked(track_id, track_file, liked):
    def change_entries(tracks, hidden):
        if liked:
            if track_id not in tracks:
                tracks.append(track_id)
            if track_file in hidden:
                hidden.remove(track_file)
        else:
            if track_id in tracks:
                tracks.remove(track_id)
    def change(data):
        change_entries(data['likes']['tracks'], data['blacklist'])
    personal(change)


def set_track_disliked(track_id, track_file):
    def change(data):
        data['likes']['tracks'] = [item for item in data['likes']['tracks'] if item != track_id]
        if track_file not in data['blacklist']:
            data['blacklist'].append(track_file)
    personal(change)


def equalizer():
    return personal()['equalizer']


def update_equalizer(changes):
    def change(data):
        for key, value in changes.items():
            if key == 'bands':
                data['equalizer']['bands'].update(deepcopy(value))
            else:
                data['equalizer'][key] = deepcopy(value)
    return personal(change)['equalizer']


