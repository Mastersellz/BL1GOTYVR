"""Reversible, hash-pinned compatibility projection; never used by runtime code."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def project(path,source):
    review=json.loads((ROOT/'tests/world-center-review.json').read_text(encoding='utf-8'))
    entry=review['files'].get(path)
    if not entry:return source
    digest=hashlib.sha256(source.encode()).hexdigest()
    if digest==entry['beforeSha256']:return source
    if digest!=entry['afterSha256']:raise AssertionError('Unreviewed world-center source: '+path)
    for hunk in entry['hunks']:
        if source.count(hunk['after'])!=1:raise AssertionError('Ambiguous reviewed hunk: '+path)
        source=source.replace(hunk['after'],hunk['before'],1)
    if hashlib.sha256(source.encode()).hexdigest()!=entry['beforeSha256']:
        raise AssertionError('World-center projection lost baseline: '+path)
    return source
