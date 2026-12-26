"""Keep list filters (status, page, search...) out of the page address.

List pages receive their values by POST. The values are kept in the browser's
session and the browser is sent to the plain address (/photos, /logs), so a
reload shows the same list. An old link that still has ?status=... works too:
it is cleaned the same way.
"""
from flask import redirect, request, session, url_for

PAGES = {
    'photos.photos_list': ('status', 'view', 'page', 'per_page', 'q'),
    'logs.logs_list': ('page', 'per_page', 'q'),
}
NUMBERS = ('page', 'per_page')


def _key(endpoint):
    return 'values:' + endpoint


def page_values():
    """Values for the list page being shown."""
    return session.get(_key(request.endpoint), {})


def forget_page_values():
    """Start every list afresh, e.g. after another conference is chosen."""
    for endpoint in PAGES:
        session.pop(_key(endpoint), None)


def clean_address():
    """before_request hook: store sent values, then go to the plain address."""
    names = PAGES.get(request.endpoint)
    if not names or not (request.method == 'POST' or request.args):
        if request.method == 'GET' and request.endpoint and len(request.path) > 1 and request.path.endswith('/'):
            query = request.query_string.decode()
            return redirect(request.script_root + request.path.rstrip('/') + ('?' + query if query else ''))
        return None
    sent = request.form if request.method == 'POST' else request.args
    values = {n: sent[n].strip()[:200] for n in names if sent.get(n, '').strip()}
    for n in NUMBERS:
        if n in values and not (values[n].isdecimal() and 0 < int(values[n]) < 10**6):
            del values[n]
    session[_key(request.endpoint)] = values
    return redirect(url_for(request.endpoint), 303)
