"""Literal substring search with Russian/US QWERTY keyboard alternatives."""

_EN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,."
_RU = "ёйцукенгшщзхъфывапролджэячсмитьбю"
_TO_RU = str.maketrans(_EN + '~{}:"<>', _RU + 'ёхъжэбю')
_TO_EN = str.maketrans(_RU, _EN)


def search_terms(query):
    folded = query.casefold()
    return tuple(dict.fromkeys((folded, folded.translate(_TO_RU), folded.translate(_TO_EN)))) if folded else ()


def matches_search(text, terms):
    if not terms:
        return True
    folded = text.casefold()
    return any(term in folded for term in terms)
