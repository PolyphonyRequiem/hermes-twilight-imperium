"""Native Hermes entrypoint. Only the operator selects the trusted index."""
import json
import os
import sqlite3
from pathlib import Path

from .ti4 import FILTERS, query


def lookup(args, *, exact):
    allowed = {'id'} if exact else {'text', 'limit', *FILTERS} - {'id'}
    if not isinstance(args, dict) or not args.keys() <= allowed:
        return '{"error":"Unknown argument"}'
    args = args.copy()
    limit = args.pop('limit', 1 if exact else 3)
    if (type(limit) is not int or not 1 <= limit <= 5 or not args or
            any(not isinstance(v, str) or not v.strip() or len(v) > 512 for v in args.values())):
        return '{"error":"Supply search terms or exact filters; maximum five results"}'
    root = os.environ.get('TI4_DATA')
    if not root or not Path(root).is_absolute():
        return '{"error":"Operator must configure absolute TI4_DATA"}'
    try:
        hits = query(root, limit=limit, **args)
        for hit in hits:
            hit['record'].pop('path', None)
        return json.dumps({'evidence': hits}, ensure_ascii=False)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return '{"error":"Invalid query or unavailable/stale index; check terms and run verify"}'


def search(args, **kwargs):
    return lookup(args, exact=False)


def evidence(args, **kwargs):
    return lookup(args, exact=True)


def register(ctx):
    fields = {key: {'type': 'string', 'maxLength': 512} for key in FILTERS}
    identifier = fields.pop('id')
    fields.update(text={'type': 'string', 'description': '1–32 words. AND except kind=faq: ranked alternatives, not necessarily applicable.', 'maxLength': 512},
                  limit={'type': 'integer', 'minimum': 1, 'maximum': 5})
    for name, handler, properties, description in (
        ('ti4_search', search, fields, 'Search TI4 evidence. For EVERY interaction also search kind=faq by distinctive term, check full Q&A and cite exact scope.'),
        ('ti4_evidence', evidence, {'id': identifier}, 'Retrieve a single TI4 citation by exact evidence ID from ti4_search.'),
    ):
        parameters = {'type': 'object', 'properties': properties, 'additionalProperties': False, 'minProperties': 1}
        if handler is evidence:
            parameters['required'] = ['id']
        ctx.register_tool(name=name, toolset='ti4', handler=handler,
                          schema={'name': name, 'description': description, 'parameters': parameters})
    ctx.register_skill('ti4-rules', Path(__file__).parent / 'skills' / 'ti4-rules' / 'SKILL.md')
