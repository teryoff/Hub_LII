from .fields import obj, text, boolean, array

NOTE = obj({
    'id': text(required=True, nonempty=True),
    'title': text(default=''), 'content': text(default=''),
    'created': text(default=''), 'updated': text(default=''),
    'shared': boolean(default=False),
})
DOCUMENT = obj({'notes': array(NOTE, default=[], unique=lambda item:item['id'])})
