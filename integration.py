"""Exercise a newly started standalone Oxia. This never contacts a user database."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

BASE = Path(__file__).resolve().parent
CLIENT = str(BASE / 'oxia-blood')
OXIA = os.environ.get('OXIA_BIN') or shutil.which('oxia')
if not OXIA:
    raise SystemExit('Set OXIA_BIN to your Oxia executable')


def run(shards):
    with tempfile.TemporaryDirectory(prefix='oxia-blood-') as folder:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        address = f'127.0.0.1:{port}'
        server = subprocess.Popen([
            OXIA, 'standalone', '--public-addr', address, '--metrics-addr', '127.0.0.1:0',
            '--data-dir', folder + '/db', '--wal-dir', folder + '/wal',
            '--log-level', 'error', '--shards', str(shards)])
        env = dict(os.environ, OXIA_ADDR=address, OXIA_NAMESPACE='default', OXIA_LEADERS='')

        def call(*args, code=0):
            assert server.poll() is None
            r = subprocess.run([CLIENT, *args], env=env, timeout=12, capture_output=True, text=True)
            assert r.returncode == code, (args[:2], r.returncode, r.stdout[:160], r.stderr[:400])
            return json.loads(r.stdout) if not code else r.stderr

        def official(*args):
            return subprocess.check_output([OXIA, 'client', '-a', address, *args], text=True, timeout=10)

        try:
            for _ in range(100):
                assert server.poll() is None
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(.05)
            routes = call('routes')
            print('Shard discovery', routes)
            assert len(routes) == shards
            key = '/blood/test'
            call('get', key, code=3)
            first = call('create', key, 'hello')
            if shards == 1:
                assert first['id'] == 0, first
            call('create', key, 'again', code=4)
            record = call('get', key)
            assert record['text'] == 'hello' and first == record['version'], record
            assert call('ensure', key, 'hello') == first
            call('ensure', key, 'different', code=4)
            new = call('cas', key, str(first['id']), 'updated')
            call('ensure', key, 'updated', code=4)
            call('cas', key, str(first['id']), 'wrong', code=4)
            call('delete', key, str(first['id']), code=4)
            assert new['id'] != first['id'] and call('get', key)['text'] == 'updated'
            assert official('get', key).strip() == 'updated'
            assert call('list', '/blood/a', '/blood/z') == [key]
            call('delete', key, str(new['id']))
            call('get', key, code=3)
            print('PASS conditional writes, stale version rejection, list and delete')

            payload = base64.b64encode(bytes(range(256)) * 16).decode()
            call('put64', key, payload)
            r = call('get', key)
            assert r['text'] is None and r['base64'] == payload
            call('put', key, '')
            assert call('get', key)['text'] == ''
            call('delete', key)
            print('PASS arbitrary bytes and empty values')

            def compete(i):
                result = subprocess.run([CLIENT, 'create', '/jobs/42', str(i)],
                                        env=env, timeout=12, capture_output=True, text=True)
                assert result.returncode in (0, 4), result.stderr
                return result.returncode
            with ThreadPoolExecutor(max_workers=8) as pool:
                outcomes = list(pool.map(compete, range(8)))
            assert outcomes.count(0) == 1 and outcomes.count(4) == 7, outcomes
            winner = call('get', '/jobs/42')
            assert winner['text'] == str(outcomes.index(0))
            assert winner['version']['modifications'] == 0
            print('PASS eight concurrent create calls, one winner, seven conflicts')

            with ThreadPoolExecutor(max_workers=8) as pool:
                acknowledged = list(pool.map(
                    lambda _: call('ensure', '/jobs/43', 'fixed'), range(8)))
            assert all(r == acknowledged[0] for r in acknowledged)
            assert call('get', '/jobs/43')['version']['modifications'] == 0
            call('ensure', '/jobs/43', 'conflict', code=4)
            print('PASS eight identical ensure calls return the same unmodified version')

            keys = ['/mix/a', '/mix/abc', '/mix/abcd', '/mix/éλ', '/mix/元',
                    *('/mix/' + 'k' * n for n in [12, 24, 34, 60, 92, 124, 237, 1025])]
            for i, k in enumerate(keys):
                v = f'roundtrip-{i}'
                if i % 2 == 0:
                    call('put', k, v)
                    assert official('get', k).strip() == v, k
                else:
                    official('put', k, v)
                    assert call('get', k)['text'] == v, k
            listed = call('list', '/mix/a', '/mix/龍')
            assert sorted(keys) == listed, listed
            print('PASS cross-client reads and writes, Unicode, long keys and merged listing')
        finally:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == '__main__':
    run(1)
    run(4)
