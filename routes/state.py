"""Per-conference isolated server state (Option 2: multi-conference parallel use).

Every browser session selects its own conference (session['selected_conference']
with conf_schema + conf_key). All server-side state below is namespaced by
conf_schema so two systems can process / view / upload DIFFERENT conferences
at the same time without overwriting each other:

  processing_data : {(conf_schema, delegate_id): entry}
  processing jobs : {conf_schema: {'status': {...}, 'thread': Thread|None, 'is_processing': bool}}
  upload jobs     : {conf_schema: {'thread': ..., 'status': {...}}}

On-disk images are namespaced too: storage/<conf_key>/preview|good|original/.
Legacy flat storage/<preview|good|original>/ files are still read as a
fallback (attributed to the requesting conference) but all NEW writes go to
the per-conference folders.

This module imports nothing from routes/* so it can be safely imported
anywhere without circular imports.
"""
import os

# ---------------------------------------------------------------------------
# In-memory photo store: (conf_schema, delegate_id) -> entry dict.
# Entry dicts also carry 'conf_schema' and 'conf_key' for convenience.
# ---------------------------------------------------------------------------
processing_data = {}


def data_key(conf_schema, delegate_id):
    return (conf_schema, int(delegate_id))


def get_entry(conf_schema, delegate_id):
    if not conf_schema:
        return None
    try:
        return processing_data.get(data_key(conf_schema, delegate_id))
    except (TypeError, ValueError):
        return None


def set_entry(conf_schema, delegate_id, entry):
    entry = entry or {}
    entry['conf_schema'] = conf_schema
    processing_data[data_key(conf_schema, delegate_id)] = entry
    return entry


def scoped_entries(conf_schema):
    """All entry dicts belonging to one conference."""
    if not conf_schema:
        return []
    return [e for (s, _d), e in list(processing_data.items()) if s == conf_schema]


def clear_conference_data(conf_schema):
    """Drop in-memory entries of ONE conference only (never touches others)."""
    if not conf_schema:
        return
    for k in [k for k in list(processing_data.keys()) if k[0] == conf_schema]:
        processing_data.pop(k, None)


# ---------------------------------------------------------------------------
# Processing jobs (one worker thread + counters per conference)
# ---------------------------------------------------------------------------
STATUS_DEFAULTS = {
    'total': 0,
    'processed': 0,
    'good': 0,              # already passport-like, skipped crop
    'auto_updated': 0,      # auto cropped to 354x455
    'manual_updated': 0,    # manually cropped to 354x455 via Crop button
    'failed': 0,            # crop failed / face not detected / uncrop
    'auto_approved': 0,     # legacy alias of auto_updated
    'needs_review': 0,
    'no_face': 0,
    'multiple_faces': 0,
    'low_confidence': 0,
    'errors': 0,
    'rejected': 0,
}

_processing_jobs = {}


def reset_status(status=None):
    st = dict(STATUS_DEFAULTS)
    if status is not None:
        status.clear()
        status.update(st)
        return status
    return st


def get_processing_job(conf_schema):
    """Return (creating) the processing job dict for a conference."""
    job = _processing_jobs.get(conf_schema)
    if job is None:
        job = {'status': reset_status(), 'thread': None, 'is_processing': False}
        _processing_jobs[conf_schema] = job
    return job


def recount_processing_status(conf_schema):
    """Recompute good/auto/manual/failed counters from scoped entries."""
    job = get_processing_job(conf_schema)
    st = job['status']
    entries = scoped_entries(conf_schema)
    st['good'] = sum(1 for d in entries if d.get('status') == 'GOOD')
    st['auto_updated'] = sum(1 for d in entries
                             if d.get('status') in ('AUTO_UPDATED', 'OK'))
    st['manual_updated'] = sum(1 for d in entries if d.get('status') == 'MANUAL_UPDATED')
    st['failed'] = sum(1 for d in entries if d.get('status') == 'FAILED')
    return st


# ---------------------------------------------------------------------------
# Upload jobs (one worker thread + progress per conference)
# ---------------------------------------------------------------------------
UPLOAD_STATUS_DEFAULTS = {
    'total': 0,
    'processed': 0,
    'uploaded': 0,
    'failed': 0,
    'skipped': 0,
    'is_running': False,
    'last_error': '',
    'started_at': '',
    'finished_at': '',
}

_upload_jobs = {}


def get_upload_job(conf_schema):
    job = _upload_jobs.get(conf_schema)
    if job is None:
        job = {'thread': None, 'status': dict(UPLOAD_STATUS_DEFAULTS)}
        _upload_jobs[conf_schema] = job
    return job


# ---------------------------------------------------------------------------
# Storage directories: storage/<conf_key>/preview|good|original (+ legacy flat)
# ---------------------------------------------------------------------------
STORAGE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'storage'))


def _safe_conf_key(conf_key):
    """Sanitize conf_key for use as a folder name (fallback: 'default')."""
    import re
    key = (conf_key or '').strip()
    key = re.sub(r'[^A-Za-z0-9_\-]', '', key)
    return key or 'default'


def conf_dirs(conf_key):
    """Return (preview_dir, good_dir, original_dir) for a conference, creating them."""
    key = _safe_conf_key(conf_key)
    preview = os.path.join(STORAGE_ROOT, key, 'preview')
    good = os.path.join(STORAGE_ROOT, key, 'good')
    original = os.path.join(STORAGE_ROOT, key, 'original')
    os.makedirs(preview, exist_ok=True)
    os.makedirs(good, exist_ok=True)
    os.makedirs(original, exist_ok=True)
    return preview, good, original


def legacy_dirs():
    """Legacy flat storage dirs (read fallback only)."""
    return (os.path.join(STORAGE_ROOT, 'preview'),
            os.path.join(STORAGE_ROOT, 'good'),
            os.path.join(STORAGE_ROOT, 'original'))


# ---------------------------------------------------------------------------
# Which photo a file on disk was made from. Photos are also changed and deleted
# by other apps, so a file is only trusted while its note still names the photo
# in the database:
#   preview/<id>.manual   hand crop waiting for upload
#   preview/<id>.auto     any other crop
#   original/<id>.source  downloaded original
# A note holds one photo name per line (an upload adds the new name).
# ---------------------------------------------------------------------------
def _note(conf_key, delegate_id, kind):
    folder = conf_dirs(conf_key)[2 if kind == 'source' else 0]
    return os.path.join(folder, f"{int(delegate_id)}.{kind}")


def _noted_names(conf_key, delegate_id, kind):
    try:
        with open(_note(conf_key, delegate_id, kind), encoding='utf-8') as f:
            return f.read().split('\n')
    except OSError:
        return None


def _write_note(conf_key, delegate_id, kind, names):
    with open(_note(conf_key, delegate_id, kind), 'w', encoding='utf-8') as f:
        f.write('\n'.join(name or '' for name in names))


def _drop_note(conf_key, delegate_id, kind):
    try:
        os.remove(_note(conf_key, delegate_id, kind))
    except OSError:
        pass


def mark_crop(conf_key, delegate_id, *names, by_hand=False):
    kind, other = ('manual', 'auto') if by_hand else ('auto', 'manual')
    _write_note(conf_key, delegate_id, kind, names)
    _drop_note(conf_key, delegate_id, other)


def forget_crop(conf_key, delegate_id):
    _drop_note(conf_key, delegate_id, 'manual')
    _drop_note(conf_key, delegate_id, 'auto')


def _has_crop(conf_key, delegate_id):
    return os.path.exists(os.path.join(conf_dirs(conf_key)[0], f"{int(delegate_id)}.jpg"))


def is_manual_crop(conf_key, delegate_id, name):
    """True when a hand crop of this very photo is waiting for upload."""
    return (name or '') in (_noted_names(conf_key, delegate_id, 'manual') or ()) and _has_crop(conf_key, delegate_id)


def is_crop_of(conf_key, delegate_id, name):
    """True when the crop on disk was made from this very photo."""
    if is_manual_crop(conf_key, delegate_id, name):
        return True
    return bool(name) and name in (_noted_names(conf_key, delegate_id, 'auto') or ()) and _has_crop(conf_key, delegate_id)


def is_crop_outdated(conf_key, delegate_id, name):
    """True when the crop on disk is known to be of another photo. Crops from
    before the notes existed are unknown, not outdated."""
    noted = [_noted_names(conf_key, delegate_id, kind) for kind in ('manual', 'auto')]
    return any(n is not None for n in noted) and not is_crop_of(conf_key, delegate_id, name)


def mark_original(conf_key, delegate_id, *names, path=None):
    """Note the photo an original belongs to; with path, drop its older copies."""
    if path:
        folder = os.path.dirname(path)
        for fname in os.listdir(folder):
            if fname.startswith(f"{int(delegate_id)}_original") and fname != os.path.basename(path):
                try:
                    os.remove(os.path.join(folder, fname))
                except OSError:
                    pass
    _write_note(conf_key, delegate_id, 'source', names)


def is_original_of(conf_key, delegate_id, name, done=False):
    """True when the original on disk may be shown for this photo. Without a
    note only a Done row is trusted: its name is that of the uploaded crop."""
    noted = _noted_names(conf_key, delegate_id, 'source')
    return done if noted is None else (name or '') in noted
