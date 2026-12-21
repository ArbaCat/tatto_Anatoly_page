"""Build the English and German pages, en/index.html and de/index.html, from the Slovak index.html.

index.html is the only page anyone edits. This script copies it once per language and swaps every
Slovak text for its translation:
  - page texts: data/translations.json, one entry per text: {"sk": ..., "en": ..., "de": ...};
    "keep" lists texts that stay the same in every language (names, places);
  - portfolio captions: the optional "en" / "de" fields of each work in data/works.json (edited in
    Pages CMS); a field left empty shows the Slovak text.
A text is matched whole: the text between two tags (a <br> may be part of it), or a whole attribute
value (alt, aria-label, title, the meta descriptions, the data-* captions of the works). Besides the
texts, the copies get their own lang, canonical address, og:url and og:locale, paths one folder up
("../assets/..."), the WhatsApp message in their language and their own entry marked in the language
switch. A Slovak text without a translation stays Slovak in the copy and is reported as a warning;
so is a translation whose Slovak text is no longer on the page (usually: the Slovak was reworded).

Usage (from the repository root):  python3 scripts/build_i18n.py
Python 3.8+, nothing to install. GitHub runs it after every change (.github/workflows/works.yml).
"""
import html, json, os, pathlib, re, sys, urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = ROOT / 'index.html'
STRINGS = ROOT / 'data' / 'translations.json'
WORKS = ROOT / 'data' / 'works.json'
SITE = 'https://anatolytattoo.sk/'
LANGS = {'en': 'en_GB', 'de': 'de_DE'}  # language -> og:locale
WORK_FIELDS = ('title', 'category', 'description', 'alt')
TEXT_ATTRS = {'alt', 'aria-label', 'title', 'placeholder', 'data-title', 'data-category', 'data-description'}
META_TEXTS = {'description', 'og:title', 'og:description', 'og:image:alt'}
URL_SAFE = "!'()*-._~"  # what encodeURIComponent leaves as is, like the WhatsApp links in index.html

TOKEN = re.compile(r'<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>|<[^>]*>|[^<]+', re.S | re.I)
TAG = re.compile(r'<([a-zA-Z][\w-]*)(.*?)(\s*/?>)$', re.S)
ATTR = re.compile(r'(\s+)([^\s=/>]+)(?:="([^"]*)")?')
BR = re.compile(r'\s*<br\s*/?>\s*', re.I)
LETTER = re.compile(r'[^\W\d_]')
GITHUB = bool(os.environ.get('GITHUB_ACTIONS'))


def fail(message):
    sys.exit(f'build_i18n: {message}')


def warn(message):
    print(f'::warning::{message}' if GITHUB else f'  warning: {message}')


def norm(text):
    """One line, single spaces, <br> written one way: the form texts are compared in."""
    return BR.sub('<br>', ' '.join(str(text).split()))


def load_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        fail(f'cannot read {path.relative_to(ROOT)}: {error}')


def page_table(strings, lang):
    """Slovak -> translation for the page texts; entries without this language are left out."""
    table = {}
    for number, entry in enumerate(strings.get('texts', []), 1):
        if not isinstance(entry, dict) or not isinstance(entry.get('sk'), str):
            fail(f'data/translations.json: entry {number} needs an "sk" text')
        if isinstance(entry.get(lang), str) and entry[lang].strip():
            table[norm(entry['sk'])] = norm(entry[lang])
    return table


def works_table(works, lang):
    """Slovak -> translation for the portfolio captions, the Slovak itself where none was entered."""
    def text(value):
        return norm(value) if isinstance(value, str) else ''
    table = {}
    for work in works if isinstance(works, list) else []:
        if not isinstance(work, dict):
            continue
        own = work.get(lang) if isinstance(work.get(lang), dict) else {}
        for field in WORK_FIELDS:
            sk, translated = text(work.get(field)), text(own.get(field))
            if field == 'alt' and not sk:  # no photo description: the title stands in, as in build_works.py
                sk, translated = text(work.get('title')), text(own.get('title'))
            if sk and (translated or sk not in table):  # one work's translation serves all with that text
                table[sk] = translated or sk
    return table


class Translator:
    def __init__(self, page, works, keep):
        self.page, self.works, self.keep = page, works, keep
        self.used, self.missing = set(), []

    def __call__(self, text):
        """The translation of a whole text, or None to keep it as it is."""
        key = norm(text)
        if not LETTER.search(key) or key in self.keep:
            return None
        if key in self.page:
            self.used.add(key)
            return self.page[key]
        if key in self.works:
            return self.works[key]
        head, colon, tail = key.partition(': ')  # "Zobraziť detail: <title of the first work>"
        if colon and head in self.page and (tail in self.works or tail in self.keep):
            self.used.add(head)
            return f'{self.page[head]}: {self.works.get(tail, tail)}'
        if key not in self.missing:
            self.missing.append(key)
        return None


def relative(url):
    """A path from the site root, as seen from en/ or de/."""
    if not url or url.startswith(('#', '/', 'http:', 'https:', 'mailto:', 'tel:', 'data:')):
        return None
    return '../' if url in ('.', './') else '../' + url


def whatsapp(url, t):
    parts = urllib.parse.urlsplit(url)
    message = urllib.parse.parse_qs(parts.query).get('text', [''])[0]
    translated = t(message)
    if translated is None:
        return None
    return f'{parts.scheme}://{parts.netloc}{parts.path}?text={urllib.parse.quote(translated, safe=URL_SAFE)}'


def attribute(tag, name, value, attrs, lang, t):
    """The new value of one attribute, or None to keep it."""
    if tag == 'html' and name == 'lang':
        return lang
    if name in TEXT_ATTRS:
        return t(value)
    if tag == 'meta' and name == 'content':
        kind = attrs.get('name') or attrs.get('property')
        if kind in META_TEXTS:
            return t(value)
        if kind == 'og:locale':
            return LANGS[lang]
        if kind == 'og:url':
            return f'{SITE}{lang}/'
        return None
    if tag == 'link' and name == 'href' and attrs.get('rel') == 'canonical':
        return f'{SITE}{lang}/'
    if name == 'href' and value.startswith('https://wa.me/'):
        return whatsapp(value, t)
    if name in ('href', 'src'):
        return relative(value)
    if name == 'srcset':
        candidates = [part.strip() for part in value.split(',')]
        return ', '.join(relative(part) or part for part in candidates)
    return None


def translate_tag(token, lang, t):
    found = TAG.match(token)
    if not found:  # <!doctype html>, closing tags
        return token
    tag, attrs, end = found.group(1).lower(), found.group(2), found.group(3)
    values = {a.group(2).lower(): html.unescape(a.group(3)) for a in ATTR.finditer(attrs) if a.group(3) is not None}

    def one(a):
        if a.group(3) is None:
            return a.group(0)
        new = attribute(tag, a.group(2).lower(), html.unescape(a.group(3)), values, lang, t)
        return a.group(0) if new is None else f'{a.group(1)}{a.group(2)}="{html.escape(new)}"'

    attrs = ATTR.sub(one, attrs)
    if tag == 'a' and 'hreflang' in values:  # language switch: mark this page's own language
        attrs = re.sub(r'\s+aria-current="[^"]*"', '', attrs)
        if values['hreflang'] == lang:
            attrs += ' aria-current="page"'
    return f'<{found.group(1)}{attrs}{end}'


def translate_run(raw, t):
    """Text between tags, <br> included; the whitespace around it stays."""
    if not raw.strip():
        return raw
    translated = t(html.unescape(BR.sub('<br>', raw)))
    if translated is None:
        return raw
    lead, trail = raw[:len(raw) - len(raw.lstrip())], raw[len(raw.rstrip()):]
    return lead + '<br>'.join(html.escape(part, quote=False) for part in translated.split('<br>')) + trail


def translate_block(token, lang, t):
    """<script> and <style> keep their content, except the texts app.js shows (#ui-text)."""
    found = re.match(r'(<[^>]*>)(.*)(</\w+\s*>)$', token, re.S)
    opening, body, closing = found.groups()
    if 'id="ui-text"' in opening:
        texts = json.loads(body)
        texts = {key: (t(value) or value) if isinstance(value, str) else value for key, value in texts.items()}
        body = json.dumps(texts, ensure_ascii=False).replace('</', '<\\/')
    return translate_tag(opening, lang, t) + body + closing


def build(source, lang, t):
    out, run = [], []

    def flush():
        if run:
            out.append(translate_run(''.join(run), t))
            run.clear()

    for found in TOKEN.finditer(source):
        token = found.group(0)
        if token.startswith('<!--'):  # comments explain index.html; the copies go without them
            continue
        if found.group(1):
            flush()
            out.append(translate_block(token, lang, t))
        elif BR.fullmatch(token):
            run.append(token)
        elif token.startswith('<'):
            flush()
            out.append(translate_tag(token, lang, t))
        else:
            run.append(token)
    flush()
    page = ''.join(out)
    page = re.sub(r'\n[ \t]*(?=\n)', '', page)  # empty lines, mostly where a comment was
    notice = ('<!-- Built from index.html by scripts/build_i18n.py: change index.html and '
              'data/translations.json (or the works in Pages CMS), never this file. -->\n')
    return re.sub(r'^(<!doctype[^>]*>\n?)', lambda m: m[1] + notice, page, count=1, flags=re.I)


def main():
    source = INDEX.read_text(encoding='utf-8')
    strings, works = load_json(STRINGS), load_json(WORKS)
    keep = {norm(text) for text in strings.get('keep', []) if isinstance(text, str)}
    for lang in LANGS:
        t = Translator(page_table(strings, lang), works_table(works, lang), keep)
        page = build(source, lang, t)
        path = ROOT / lang / 'index.html'
        path.parent.mkdir(exist_ok=True)
        if not path.exists() or path.read_text(encoding='utf-8') != page:
            path.write_text(page, encoding='utf-8')
            print(f'  wrote {path.relative_to(ROOT)}')
        for text in t.missing:
            warn(f'{lang}: no translation, stays Slovak: "{text}"')
        for text in sorted(set(t.page) - t.used):
            warn(f'{lang}: "{text}" is translated but no longer on the page')
        print(f'{lang}: {len(t.used)} texts translated, {len(t.missing)} missing')


if __name__ == '__main__':
    main()
