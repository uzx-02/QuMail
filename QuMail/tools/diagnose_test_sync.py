"""Read-only Windows test mailbox diagnostics. Run as python -m tools.diagnose_test_sync."""
import argparse
import hashlib
import hmac
import logging
import os
from pathlib import Path
import re
import secrets
import time


def compare(account):
    """Check change tracking with the existing test grant. Never request message content."""
    import requests
    from transport import imap_receiver as im

    with requests.Session() as session:
        token = im.get_gmail_token(account, interactive=False)

        def read(endpoint, **params):
            result = timed('REST ' + endpoint, session.get,
                           'https://gmail.googleapis.com/gmail/v1/users/me/' + endpoint,
                           headers={'Authorization': 'Bearer ' + token}, params=params,
                           allow_redirects=False, timeout=15)
            result.raise_for_status()
            return result.json()

        cursor = read('profile', fields='historyId')['historyId']
        for _ in range(2):
            result = read('messages', labelIds='INBOX', maxResults=50, fields='messages/id')
            print('ID count', len(result.get('messages', [])))
        for _ in range(3):
            result = read('history', startHistoryId=cursor, fields='history/id,historyId,nextPageToken')
            print('history_records', len(result.get('history', [])), 'more', bool(result.get('nextPageToken')))

    with im._connect_imap(account) as client:
        for _ in range(2):
            timed('IMAP NOOP', client.noop)


def timed(label, call, *args, **kwargs):
    start = time.monotonic()
    result = call(*args, **kwargs)
    print(label, 'ms', round((time.monotonic()-start)*1000))
    return result


def measure(account, profile, key, transfer=False):
    from core.private_cache import load
    from transport import imap_receiver as im

    rows = {row['id']: (row.get('indicator') or {}).get('headline') == 'Signature Mismatch'
            for row in load(profile, account) if row['id'].startswith('imap-')}
    if not rows:
        raise ValueError("No test snapshot")
    start = time.monotonic()
    failed = {}
    with im._connect_imap(account) as client:
        print('connect_ms', round((time.monotonic()-start)*1000))
        listing = timed('LIST', client.list)
        for folder, limit in [('inbox', 50), ('sent', 20), ('spam', 10), ('starred', 10)]:
            begin = time.monotonic()
            mailbox = 'INBOX' if folder == 'inbox' else im._find_folder(client, folder, listing)
            if not mailbox or timed(folder+' EXAMINE', client.select, mailbox, readonly=True)[0] != 'OK':
                continue
            epoch = client.response('UIDVALIDITY')[1][0]
            status, result = timed(folder+' SEARCH', client.uid, 'SEARCH', None, 'ALL')
            if status != 'OK' or not epoch or not epoch.isdigit():
                raise ValueError("Missing epoch or incomplete search")
            prefix = 'imap-' if folder == 'inbox' else 'imap-' + folder + '-'
            ids = [uid for uid in result[0].decode().split()[-limit:] if prefix+uid in rows]
            selected = timed(folder+' HEADERS', im._eligible, client, ids)
            expected = {uid for uid in selected if rows[prefix+uid]}
            sizes = {}
            if selected:
                status, parts = timed(folder+' SIZE', client.uid, 'FETCH', ','.join(sorted(selected)), '(UID RFC822.SIZE)')
                if status != 'OK':
                    raise ValueError("Size query failed")
                for part in parts:
                    uid = re.search(rb'\bUID (\d+)', part)
                    size = re.search(rb'RFC822\.SIZE (\d+)', part)
                    if uid and size:
                        sizes[uid[1].decode()] = int(size[1])
                if set(sizes) != selected:
                    raise ValueError("Incomplete sizes")
            print(folder, 'metadata_ms', round((time.monotonic()-begin)*1000),
                  'matched', len(selected), 'total_bytes', sum(sizes.values()))
            for uid in sorted(expected):
                tag = hmac.new(key, repr((account, mailbox, epoch, uid)).encode(), hashlib.sha256).hexdigest()[:12]
                failed[tag] = sizes[uid]
                print(folder, 'alert', tag, 'mime_bytes', sizes[uid])
            if transfer and expected:
                before = time.monotonic()
                status, parts = client.uid('FETCH', ','.join(sorted(expected)), '(UID FLAGS BODY.PEEK[])')
                elapsed = time.monotonic()-before
                if status != 'OK':
                    raise ValueError("Transfer failed")
                lengths = [len(p[1]) for p in parts if isinstance(p, tuple)]
                del parts
                if sorted(lengths) != sorted(sizes[u] for u in expected):
                    raise ValueError("Transfer size mismatch")
                print(folder, 'repeat_bytes', sum(lengths), 'body_ms', round(elapsed*1000))
    print('all_ms', round((time.monotonic()-start)*1000), 'alert_bytes', sum(failed.values()))
    return failed


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--measure-transfer', action='store_true')
    parser.add_argument('--compare', action='store_true')
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    profile = Path(os.environ['LOCALAPPDATA']) / 'QuMail-Test'
    os.environ['QUMAIL_DATA_DIR'] = str(profile)
    key = secrets.token_bytes(32)
    try:
        if args.compare:
            compare(os.environ['QM_DIAG_ACCOUNT'])
            raise SystemExit(0)
        first = measure(os.environ['QM_DIAG_ACCOUNT'], profile, key)
        second = measure(os.environ['QM_DIAG_ACCOUNT'], profile, key, args.measure_transfer)
        print('identical_alerts_and_sizes', first == second, 'count', len(second))
    except Exception as exc:
        print('diagnostic stopped:', type(exc).__name__)
        raise SystemExit(1)
