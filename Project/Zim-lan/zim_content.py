"""Корневые и относительные адреса архива остаются внутри выбранной книги ZIM."""
from html import escape
from html.parser import HTMLParser
import posixpath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit


def local_url(value, entry_path, prefix):
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not parsed.path or value.startswith('//'):
        return value
    path = posixpath.normpath(posixpath.join(posixpath.dirname(entry_path), unquote(parsed.path)))
    while path.startswith('../'):
        path = path[3:]
    path = path.lstrip('/')
    if path in ('.', '..'):
        path = ''
    if parsed.path.endswith('/') and path:
        path += '/'
    return urlunsplit(('', '', prefix + quote(path, safe='/'), parsed.query, parsed.fragment))


def rewrite_css(css, entry_path, prefix):
    def url(match):
        value = match.group(2).strip()
        return 'url(' + match.group(1) + local_url(value, entry_path, prefix) + match.group(1) + ')'
    css = re.sub(r'url\(\s*([\x22\x27]?)(.*?)\1\s*\)', url, css, flags=re.I)
    return re.sub(r'(@import\s+)([\x22\x27])([^\x22\x27]+)\2',
        lambda m: m.group(1) + m.group(2) + local_url(m.group(3), entry_path, prefix) + m.group(2), css, flags=re.I)


class ArchiveHTML(HTMLParser):
    def __init__(self, entry_path, prefix):
        super().__init__(convert_charrefs=False)
        self.entry_path, self.prefix, self.parts = entry_path, prefix, []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        if tag == 'style':
            self.in_style = True
        rewritten = []
        for name, value in attrs:
            if value is not None:
                if name in {'href', 'src', 'poster', 'action', 'data'}:
                    value = local_url(value, self.entry_path, self.prefix)
                elif name == 'srcset' and 'data:' not in value:
                    value = ', '.join(' '.join([local_url(parts[0], self.entry_path, self.prefix), *parts[1:]])
                                      for candidate in value.split(',') if (parts := candidate.split()))
                elif name == 'style':
                    value = rewrite_css(value, self.entry_path, self.prefix)
            rewritten.append(name if value is None else name + '="' + escape(value, quote=True) + '"')
        self.parts.append('<' + tag + ((' ' + ' '.join(rewritten)) if rewritten else '') + '>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.parts[-1] = self.parts[-1][:-1] + '/>'

    def handle_endtag(self, tag):
        if tag == 'style':
            self.in_style = False
        self.parts.append('</' + tag + '>')

    def handle_data(self, data):
        self.parts.append(rewrite_css(data, self.entry_path, self.prefix) if self.in_style else data)

    def handle_entityref(self, name): self.parts.append('&' + name + ';')
    def handle_charref(self, name): self.parts.append('&#' + name + ';')
    def handle_comment(self, data): self.parts.append('<!--' + data + '-->')
    def handle_decl(self, decl): self.parts.append('<!' + decl + '>')


def rewrite_html(content, entry_path, prefix):
    parser = ArchiveHTML(entry_path, prefix)
    parser.feed(content.decode('utf-8', errors='replace'))
    parser.close()
    return ''.join(parser.parts).encode('utf-8')
