"""Compare declared art directions and independently extracted canvas structure."""
import itertools
import json
import sys
from pathlib import Path
from html.parser import HTMLParser

FIELDS = 'family focus path title labels art source'.split()


class Direction(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.capture = False
        self.raw = ''
        self.depth = 0
        self.shape = []
        self.feed(html)
        self.record = json.loads(self.raw)
        for key in FIELDS + ['idea']:
            if not isinstance(self.record.get(key), str) or not self.record[key].strip():
                raise ValueError('Missing direction field ' + key)
        signatures = self.record.get('signature')
        if not isinstance(signatures, list) or len(set(signatures)) < 2:
            raise ValueError('Describe two visible Aiz traits')
        if not self.shape:
            raise ValueError('Missing canvas content')

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and attrs.get('id') == 'aiz-direction':
            self.capture = True
        if not self.depth:
            if 'infographic-canvas' in (attrs.get('class') or '').split():
                self.depth = 1
            return
        if self.depth == 1:
            kind = 'block' if tag in ('section','div','article','aside') else tag
            if not self.shape or self.shape[-1] != kind:
                self.shape.append(kind)
        if tag not in 'img br hr input area link meta source track embed wbr col base param'.split():
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == 'script':
            self.capture = False
        if self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.capture:
            self.raw += data


def compare(a, b):
    changes = [k for k in FIELDS if a.record[k].strip().lower() != b.record[k].strip().lower()]
    issues = []
    if len(changes) < 3 or not set(changes).intersection(FIELDS[:3]):
        issues.append('too few structural differences')
    if a.shape == b.shape and len(a.shape) > 1:
        issues.append('repeated page skeleton')
    if a.shape == b.shape == ['block'] and len(changes) < 5:
        issues.append('same wrapper, inspect composition')
    return changes, issues


if __name__ == '__main__':
    if len(sys.argv) < 3:
        sys.exit('Provide at least two variant HTML files')
    docs = [(p.name, Direction(p.read_text(encoding='utf-8'))) for p in map(Path, sys.argv[1:])]
    failed = False
    for (x,a),(y,b) in itertools.combinations(docs,2):
        changed, issues = compare(a,b)
        print(x,y,len(changed),', '.join(issues) or 'distinct')
        failed |= bool(issues)
    sys.exit(int(failed))
