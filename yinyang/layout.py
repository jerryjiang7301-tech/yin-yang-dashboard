"""Portable layout codes; derived from the desktop project's export pattern."""
import base64
import binascii
import json

PREFIX = 'YYD1:'
MAX_LENGTH = 10000
ALLOWED = frozenset(('Past', 'Present', 'Future'))


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate field')
        obj[key] = value
    return obj


def encode_layout(layout):
    clean = validate_layout(layout)
    raw = json.dumps({'version': 1, 'areas': clean}, separators=(',', ':'), sort_keys=True).encode()
    return PREFIX + base64.urlsafe_b64encode(raw).decode('ascii')


def decode_layout(code):
    code = ''.join(code.split())
    if not code.startswith(PREFIX) or len(code) > MAX_LENGTH:
        raise ValueError('invalid layout code')
    try:
        raw = base64.b64decode(code[len(PREFIX):], altchars=b'-_', validate=True)
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise ValueError('invalid layout code') from exc
    if not isinstance(payload, dict) or set(payload) != {'version', 'areas'} or type(payload['version']) is not int or payload['version'] != 1:
        raise ValueError('unsupported layout version')
    return validate_layout(payload['areas'])


def validate_layout(layout):
    if not isinstance(layout, dict) or len(layout) > 100:
        raise ValueError('invalid layout')
    clean = {}
    for industry, area in layout.items():
        if not isinstance(industry, str) or not industry.strip() or len(industry) > 80 or not isinstance(area, str) or area not in ALLOWED:
            raise ValueError('invalid area')
        clean[industry] = area
    return clean
