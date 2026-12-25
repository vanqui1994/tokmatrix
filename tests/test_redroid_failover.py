"""Conservative upload failover: no live DB, transport, downloader or browser."""
import ast
import contextlib
import datetime
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from unittest import mock

import pytest

import ssmatool_win_features as wf
from bkt_web import account_pacing, daily_schedule, multi_downloader, xeon_render as xr
from bkt_web.routes import media_routes
import test_reup_source_guard as reup_fixture


@pytest.mark.parametrize('failure, safe', [('connect', True), ('headers', False), ('send', False), ('response', False)])
def test_transport_only_connect_failure_is_safe(tmp_path, failure, safe):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'processed')
    conn = mock.MagicMock()
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = b'{"ok":true,"status":"POSTED_CLEAN"}'
    getattr(conn, {'connect': 'connect', 'headers': 'endheaders', 'send': 'send', 'response': 'getresponse'}[failure]).side_effect = TimeoutError('offline')
    with mock.patch.dict(os.environ, {'TOKMATRIX_XEON_RENDER_URL': 'http://xeon.invalid', 'TOKMATRIX_XEON_TOKEN': 'test'}), mock.patch.object(xr.http.client, 'HTTPConnection', return_value=conn) as connection:
        result = xr.remote_redroid_upload(331, video)
    assert isinstance(result, dict)
    assert result['safe_to_fallback'] is safe
    assert bool(result.get('post_uncertain')) is (not safe)
    assert connection.call_args.kwargs['timeout'] == 5
    if safe:
        conn.putrequest.assert_not_called()
    else:
        conn.sock.settimeout.assert_called_once_with(900)


@pytest.mark.parametrize('token, status', [('', 200), ('test', 401), ('test', 403)])
def test_transport_config_and_auth_never_fallback(tmp_path, token, status):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'processed')
    conn = mock.MagicMock()
    conn.getresponse.return_value.status = status
    conn.getresponse.return_value.read.return_value = b'{"error":"authentication required"}'
    with mock.patch.dict(os.environ, {'TOKMATRIX_XEON_RENDER_URL': 'http://xeon.invalid', 'TOKMATRIX_XEON_TOKEN': token}), mock.patch.object(xr.http.client, 'HTTPConnection', return_value=conn):
        result = xr.remote_redroid_upload(331, video)
    assert isinstance(result, dict) and not result['safe_to_fallback']
    if not token:
        conn.connect.assert_not_called()


@pytest.fixture
def dispatch(tmp_path):
    db = tmp_path / 'fixture.db'
    source = 'https://www.youtube.com/@fixture/shorts'
    reup_fixture.ReupStrictOneToOneSourceGuardTest()._make_db(db, 331, {'yt_url': source, 'redroid_auto_publish': True, 'transform_style': 'vlog_pop'})
    with contextlib.closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE channels SET country='JP',username='fixture.jp',vpn_config='NordLive/jp1.conf'")
        conn.execute('ALTER TABLE upload_tasks ADD COLUMN error_message TEXT')
        conn.execute('ALTER TABLE upload_tasks ADD COLUMN run_id TEXT')
        account_pacing.ensure_auto_upload_schema(conn)
    original = tmp_path / 'source.mp4'
    original.write_bytes(b'original fixture')
    rendered = b'processed transformed fixture'

    def transform(src, dest, *_args, **_kwargs):
        Path(dest).write_bytes(rendered)
        return {'duration': 30}

    logs = []
    from bkt_web import vlog_edit
    with contextlib.ExitStack() as stack:
        for name, value in [('DB_PATH', db), ('WORKSPACE_DIR', tmp_path), ('RAW_UPLOAD', True), ('DRIVE_ONLY_COUNTRIES', {'KR', 'JP'})]:
            stack.enter_context(mock.patch.object(wf, name, value))
        stack.enter_context(mock.patch.dict(os.environ, {'ALLOW_MAC_LOCAL_REUP': '1', 'TOKMATRIX_DL_PROXY': '0', 'TOKMATRIX_XEON_RENDER_URL': ''}))
        stack.enter_context(mock.patch.object(wf.time, 'sleep'))
        stack.enter_context(mock.patch.object(wf, 'gv_add_channel'))
        stack.enter_context(mock.patch.object(wf, '_probe_video_duration_sec', return_value=30))
        stack.enter_context(mock.patch.object(wf, '_has_audible_audio', return_value=True))
        stack.enter_context(mock.patch.object(wf, 'inspect_and_sanitize_video_metadata', return_value={'ok': False}))
        stack.enter_context(mock.patch.object(wf, 'is_video_already_published_guard', return_value={'is_duplicate': False}))
        stack.enter_context(mock.patch.object(multi_downloader, 'ensure_h264_aac_mp4'))
        stack.enter_context(mock.patch.object(media_routes, 'scan_tiktok_profile_videos', return_value=[{'id': 'fixture1234', 'url': 'https://www.youtube.com/shorts/fixture1234', 'title': 'Fixture clip', 'duration': 30}]))
        download = stack.enter_context(mock.patch.object(media_routes, 'download_single_video', return_value={'local_path': str(original)}))
        stack.enter_context(mock.patch('bkt_web.ninesnier_parity.fetch_youtube_channel_avatar_and_info', return_value={}))
        stack.enter_context(mock.patch('bkt_web.ninesnier_parity._yt_search_via_ytdlp', return_value=[]))
        remote = stack.enter_context(mock.patch.object(xr, 'remote_redroid_upload'))
        direct = stack.enter_context(mock.patch.object(wf, 'run_direct_channel_upload'))
        drive = stack.enter_context(mock.patch.object(wf, 'push_video_to_drive', return_value=True))
        make = stack.enter_context(mock.patch.object(vlog_edit, 'make', side_effect=transform))
        ledger = stack.enter_context(mock.patch.object(wf, 'record_published_video_in_ledger'))
        def run(**kwargs):
            options = dict(videos_per_channel=1, run_warmup=False, check_tiktok_existence=False, avoid_duplicate_videos=False, respect_auto_pause=True, log_cb=logs.append)
            options.update(kwargs)
            return wf.auto_reup_channel_to_accounts_sync(source, [331], **options)
        yield {'db': db, 'run': run, 'remote': remote, 'direct': direct, 'drive': drive, 'make': make, 'ledger': ledger, 'download': download, 'rendered': rendered, 'logs': logs}


def rows(dispatch):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn:
        return conn.execute('SELECT status,video_path FROM upload_tasks').fetchall()


def test_presend_nonkr_failure_queues_transformed_file_once(dispatch):
    dispatch['remote'].return_value = {'ok': False, 'safe_to_fallback': True, 'status': 'UNAVAILABLE'}
    dispatch['run']()
    task_rows = rows(dispatch)
    assert [row[0] for row in task_rows] == ['QUEUED'], dispatch['logs']
    video = Path(task_rows[0][1])
    assert video.read_bytes() == dispatch['rendered']
    assert Path(f'{video}.antidup_v2').exists()
    dispatch['make'].assert_called_once()
    dispatch['remote'].assert_called_once()
    dispatch['direct'].assert_not_called()
    dispatch['drive'].assert_not_called()
    dispatch['ledger'].assert_not_called()


@pytest.mark.parametrize('result', [None, {'post_uncertain': True}, {'status': 'PAUSED_VERIFY'}, {'status_code': 401}, {'status': 'CONFIG_ERROR'}, {'status': 'PENDING'}, {'ok': True, 'status': 'POSTED_RESTRICTED'}])
def test_uncertainty_or_gate_stops_and_keeps_file(dispatch, result):
    dispatch['remote'].return_value = result
    dispatch['run']()
    assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK']
    assert Path(rows(dispatch)[0][1]).exists()
    dispatch['direct'].assert_not_called()
    dispatch['drive'].assert_not_called()
    dispatch['ledger'].assert_not_called()
    dispatch['remote'].assert_called_once()


def test_android_clean_success_remains_success(dispatch):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        conn.execute('ALTER TABLE channels ADD COLUMN video_count INT')
    dispatch['remote'].return_value = {'ok': True, 'status': 'POSTED_CLEAN', 'posted_at': 123}
    dispatch['run']()
    assert [row[0] for row in rows(dispatch)] == ['SUCCESS']
    assert not Path(rows(dispatch)[0][1]).exists()
    dispatch['ledger'].assert_called_once()
    dispatch['direct'].assert_not_called()


def test_kr_connect_failure_never_queues_vps(dispatch):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        conn.execute("UPDATE channels SET country='KR'")
    dispatch['remote'].return_value = {'ok': False, 'safe_to_fallback': True}
    dispatch['run']()
    assert not any(status in ('QUEUED', 'UPLOADING') for status, _ in rows(dispatch))
    dispatch['direct'].assert_not_called()


def test_failed_transform_never_posts_or_queues_original(dispatch):
    dispatch['make'].side_effect = RuntimeError('render failed')
    dispatch['run']()
    assert rows(dispatch) == []
    dispatch['remote'].assert_not_called()
    dispatch['direct'].assert_not_called()


@pytest.mark.parametrize('blocked', ['pause', 'rest'])
def test_pause_rest_prevent_remote_dispatch(dispatch, blocked):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        if blocked == 'pause':
            account_pacing.set_channel_auto_upload(331, False, conn)
        else:
            conn.execute('INSERT INTO channel_rest(channel_id,until,created_at) VALUES (331,?,?)', (int(time.time()) + 3600, int(time.time())))
    dispatch['run']()
    dispatch['remote'].assert_not_called()
    dispatch['direct'].assert_not_called()


def load_server_function(name, **namespace):
    """Execute actual function AST without importing server (which migrates a DB)."""
    path = Path(wf.__file__).parent / 'bkt_web' / 'server.py'
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace[name]


def test_scheduler_selects_only_authorized_nonkr_redroid_queue():
    conn = sqlite3.connect(':memory:')
    conn.executescript('''CREATE TABLE channels(id INT, country TEXT, status TEXT, raise_config TEXT);
        CREATE TABLE upload_tasks(id INT,channel_id INT,video_path TEXT,caption TEXT,hashtags TEXT,attempt_count INT,
        ai_generated INT,schedule_time INT,run_id TEXT,status TEXT,clicked_post_at INT,next_retry_at INT);
        CREATE TABLE auto_upload_pause(channel_id INT,paused INT);''')
    for cid, country, config in [(1, 'JP', {'redroid_auto_publish': True}), (2, 'KR', {'redroid_auto_publish': True}), (3, 'JP', {}), (4, 'DE', {}), (5, 'JP', {'redroid_auto_publish': True}), (6, 'DE', {'redroid_auto_publish': True})]:
        conn.execute('INSERT INTO channels VALUES (?,?,?,?)', (cid, country, '', json.dumps(config)))
        conn.execute("INSERT INTO upload_tasks VALUES (?,?,'clip','','',0,0,100,?,'QUEUED',0,0)", (cid, cid, 'xeon_fallback:1' if cid == 1 else ''))
    select = load_server_function('_select_due_upload_candidates', _DRIVE_CC=',KR,,JP,')
    assert [r[1] for r in select(conn, 100)] == [1, 4]
    conn.execute('INSERT INTO auto_upload_pause VALUES (1,1)')
    assert [r[1] for r in select(conn, 100)] == [4]
    conn.close()


def test_jp_legacy_fixed_slots_are_tokyo_no_early_native_schedule():
    conn = sqlite3.connect(':memory:')
    slots = ['07:45', '10:45', '13:00', '17:15', '19:45', '23:00']
    conn.execute('CREATE TABLE channels(id INT, country TEXT, raise_config TEXT)')
    conn.execute('INSERT INTO channels VALUES (331,\'JP\',?)', (json.dumps({'daily_slots_jst': slots}),))
    fixed = daily_schedule.read(331, conn)
    assert fixed is not None and str(fixed[0]) == 'Asia/Tokyo'
    for clock in slots:
        before = int(datetime.datetime.fromisoformat(f'2026-12-09T{clock}:00+09:00').timestamp()) - 60
        assert daily_schedule.align(fixed, before) == before + 60
    conn.close()


@pytest.mark.parametrize('country, redroid, allowed', [('JP', True, False), ('JP', False, False), ('KR', True, False)])
def test_direct_guard_preserves_manual_drive_and_kr(dispatch, country, redroid, allowed):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        conn.execute('UPDATE channels SET country=?,raise_config=?', (country, json.dumps({'redroid_auto_publish': redroid})))
    # The fixture replaces the direct call for integration safety; call the original definition AST here.
    direct = ast.parse(Path(wf.__file__).read_text())
    node = next(n for n in direct.body if isinstance(n, ast.FunctionDef) and n.name == 'run_direct_channel_upload')
    scope = dict(wf.__dict__)
    scope.update(HAS_BKT_WEB=True, _is_auto_upload_paused_for_channel=lambda *_a: True)
    exec(compile(ast.Module(body=[node], type_ignores=[]), wf.__file__, 'exec'), scope)
    result = scope['run_direct_channel_upload'](331, 'not-opened.mp4', '', respect_auto_pause=True)
    assert bool(result.get('auto_paused')) is allowed


def test_android_attempt_intent_survives_interruption(dispatch):
    class Interrupted(BaseException):
        pass
    def interrupted(**_kwargs):
        assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK']
        raise Interrupted()
    dispatch['remote'].side_effect = interrupted
    with pytest.raises(Interrupted):
        dispatch['run']()
    assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK']
    assert Path(rows(dispatch)[0][1]).exists()


def test_transport_tls_misconfiguration_never_fallback(tmp_path):
    import ssl
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'processed')
    conn = mock.MagicMock()
    conn.connect.side_effect = ssl.SSLCertVerificationError('untrusted certificate')
    with mock.patch.dict(os.environ, {'TOKMATRIX_XEON_RENDER_URL': 'https://xeon.invalid', 'TOKMATRIX_XEON_TOKEN': 'test'}), mock.patch.object(xr.http.client, 'HTTPSConnection', return_value=conn):
        result = xr.remote_redroid_upload(331, video)
    assert result['safe_to_fallback'] is False
    conn.putrequest.assert_not_called()


@pytest.mark.parametrize('result', [{'ok': False, 'post_uncertain': True}, {'status': 'PAUSED_VERIFY'}, {'status_code': 403}, {'status': 'CONFIG_ERROR'}])
def test_telegram_remote_uncertainty_does_not_become_drive_retry(tmp_path, result):
    from bkt_web import notify, tele_commands
    db = tmp_path / 'tg.db'
    conn = sqlite3.connect(db)
    conn.executescript('''CREATE TABLE channels(id INT,username TEXT,country TEXT,status TEXT,cookie TEXT,raise_config TEXT);
        INSERT INTO channels VALUES(331,'fixture','JP','','cookie','{"redroid_auto_publish":true}');
        CREATE TABLE upload_tasks(id INTEGER PRIMARY KEY,channel_id INT,video_path TEXT,caption TEXT,hashtags TEXT,
          schedule_time INT,status TEXT,created_at INT,ai_generated INT,run_id TEXT,uploaded_at INT,error_message TEXT);''')
    conn.close()
    video = tmp_path / 'tg.mp4'
    video.write_bytes(b'user video')
    with mock.patch.object(notify, '_conn', side_effect=lambda: sqlite3.connect(db)), mock.patch.object(tele_commands, '_download_tg_video', return_value=video), mock.patch.object(xr, 'remote_redroid_upload', return_value=result), mock.patch.object(wf, 'push_video_to_drive') as drive, mock.patch.dict(os.environ, {'TOKMATRIX_DRIVE_ONLY_COUNTRIES': 'KR,JP'}):
        tele_commands.enqueue_telegram_video('test', 331, {}, 'caption', 'fixture')
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT status FROM upload_tasks').fetchall() == [('NEEDS_CHECK',)]
    assert video.exists()
    drive.assert_not_called()


def test_remote_needs_check_is_not_verified_from_vps(tmp_path):
    from bkt_web import needs_check_verifier as verifier
    db = tmp_path / 'verify.db'
    with contextlib.closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript('''CREATE TABLE channels(id INT,username TEXT,country TEXT);
        INSERT INTO channels VALUES(331,'fixture','JP');
        CREATE TABLE upload_tasks(id INT,channel_id INT,status TEXT,error_message TEXT,clicked_post_at INT,
            verify_attempts INT,next_verify_at INT,verify_note TEXT);
        INSERT INTO upload_tasks VALUES(1,331,'NEEDS_CHECK','Redroid pending outcome',100,0,0,'');''')
    with mock.patch.object(verifier, 'fetch_guest_fallback', return_value=[]) as guest, mock.patch.object(verifier, '_cached_channel_videos', return_value=[]), mock.patch.object(verifier, 'get_setting', return_value='true'):
        verifier.verify_once(1, db)
    guest.assert_not_called()
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT status,verify_attempts FROM upload_tasks').fetchone() == ('NEEDS_CHECK', 0)


def test_safe_vps_handoff_clears_android_markers_for_later_vps_verification(dispatch):
    from bkt_web import needs_check_verifier as verifier
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        for col in ['clicked_post_at INT DEFAULT 0', 'verify_attempts INT DEFAULT 0', 'next_verify_at INT DEFAULT 0', "verify_note TEXT DEFAULT ''"]:
            conn.execute(f'ALTER TABLE upload_tasks ADD COLUMN {col}')
    dispatch['remote'].return_value = {'ok': False, 'safe_to_fallback': True, 'status': 'UNAVAILABLE'}
    dispatch['run']()
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        tid, st, err, note, rid = conn.execute('SELECT id,status,error_message,verify_note,run_id FROM upload_tasks').fetchone()
        assert (st, err, note) == ('QUEUED', '', '')
        assert rid == f'xeon_fallback:{tid}'
        conn.execute("UPDATE upload_tasks SET status='NEEDS_CHECK', clicked_post_at=100, error_message='VPS timeout' WHERE id=?", (tid,))
    with mock.patch.object(verifier, 'fetch_guest_fallback', return_value=[]) as guest, mock.patch.object(verifier, '_cached_channel_videos', return_value=[]), mock.patch.object(verifier, 'get_setting', return_value='true'):
        verifier.verify_once(tid, dispatch['db'])
    guest.assert_called_once()


@pytest.mark.parametrize('invalid_url', ['http://xeon.invalid:invalid', 'http://[bad-ipv6'])
def test_invalid_xeon_url_is_configuration_not_availability(tmp_path, invalid_url):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'processed')
    with mock.patch.dict(os.environ, {'TOKMATRIX_XEON_RENDER_URL': invalid_url, 'TOKMATRIX_XEON_TOKEN': 'test'}):
        result = xr.remote_redroid_upload(331, video)
    assert result['status'] == 'CONFIG_ERROR'
    assert result['safe_to_fallback'] is False


def scheduler_tick(db, now, *, inflight=False):
    """Actual scheduler loop, one tick; executor submissions are inert, not uploads."""
    ap = mock.Mock(wraps=account_pacing)
    ap.is_global_auto_upload_paused.return_value = False
    submitted = []
    pool = mock.MagicMock()
    pool.submit.side_effect = lambda fn, *args: submitted.append((fn, args))
    stop = mock.Mock()
    stop.wait.side_effect = [False, True]
    scope = dict(os=os, time=time, threading=threading, sqlite3=sqlite3, datetime=datetime,
        account_pacing=ap, daily_schedule=daily_schedule, SCHEDULER_STOP=stop,
        upload_hold_active=lambda: False, connect_db=lambda _p: sqlite3.connect(db), DB_PATH=db,
        _xeon_prerender_room=lambda: 0, _due_daily_redroid_slot_channel=lambda *_a: 0,
        _POST_SOAK_FEED_INFLIGHT={331} if inflight else set(), _XEON_PRERENDER_INFLIGHT=set(),
        _pick_post_soak_feed_channel=lambda *_a: 0, UPLOAD_LOCK=threading.Lock(),
        _execute_single_upload_task=mock.Mock(), _execute_post_soak_antidup_feed=mock.Mock(), _execute_xeon_prerender=mock.Mock())
    scope['_select_due_upload_candidates'] = load_server_function('_select_due_upload_candidates', _DRIVE_CC=',KR,,JP,')
    run = load_server_function('run_upload_scheduler', **scope)
    with mock.patch('concurrent.futures.ThreadPoolExecutor', return_value=pool), mock.patch.object(time, 'time', return_value=now):
        run()
    return submitted


@pytest.mark.parametrize('when, blocked', [('2026-12-09T10:44:00+09:00', True), ('2026-12-09T10:45:00+09:00', False), ('2026-12-09T13:00:00+09:00', False)])
def test_actual_scheduler_fixed_jp_handoff_not_early(dispatch, when, blocked):
    now = int(datetime.datetime.fromisoformat(when).timestamp())
    due = int(datetime.datetime.fromisoformat('2026-12-09T10:45:00+09:00').timestamp())
    video = Path(dispatch['db']).parent / 'already-processed.mp4'
    video.write_bytes(b'processed')
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        config = {'redroid_auto_publish': True, 'daily_slots_jst': ['07:45','10:45','13:00','17:15','19:45','23:00'], 'min_upload_gap_hours': 2}
        conn.execute('UPDATE channels SET raise_config=?', (json.dumps(config),))
        for column in ['attempt_count INT DEFAULT 0', 'clicked_post_at INT DEFAULT 0', 'next_retry_at INT DEFAULT 0', 'started_at INT DEFAULT 0']:
            conn.execute(f'ALTER TABLE upload_tasks ADD COLUMN {column}')
        account_pacing.set_pacing([331], 'turbo_6', conn=conn)
        conn.execute('UPDATE channel_pacing_prefs SET min_gap_hours=2')
        conn.execute("INSERT INTO upload_tasks(channel_id,video_path,schedule_time,status,run_id) VALUES(331,?,?,'QUEUED','xeon_fallback:1')", (str(video), due))
    submitted = scheduler_tick(dispatch['db'], now)
    assert bool(submitted) is (not blocked)
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn:
        assert conn.execute('SELECT status FROM upload_tasks').fetchone()[0] == ('QUEUED' if blocked else 'UPLOADING')


def test_gate_halts_rest_of_prepared_batch(dispatch):
    dispatch['remote'].return_value = {'status': 'PAUSED_VERIFY'}
    second = {'id': 'second12345', 'url': 'https://www.youtube.com/shorts/second12345', 'title': 'Second fixture', 'duration': 30}
    with mock.patch.object(media_routes, 'scan_tiktok_profile_videos', return_value=[{'id': 'fixture1234', 'url': 'https://www.youtube.com/shorts/fixture1234', 'title': 'First fixture', 'duration': 30}, second]):
        dispatch['run'](videos_per_channel=2)
    dispatch['remote'].assert_called_once()
    assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK', 'NEEDS_CHECK']
    assert all(Path(path).exists() for _, path in rows(dispatch))


def test_pause_after_render_keeps_prepared_queue(dispatch):
    original_transform = dispatch['make'].side_effect
    def transform_then_pause(*args, **kwargs):
        out = original_transform(*args, **kwargs)
        with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
            account_pacing.set_channel_auto_upload(331, False, conn)
        return out
    dispatch['make'].side_effect = transform_then_pause
    dispatch['run']()
    dispatch['remote'].assert_not_called()
    assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK']
    assert Path(rows(dispatch)[0][1]).exists()


def test_non_drive_redroid_never_enters_early_prerender(dispatch):
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        config = {'yt_url': 'fixture', 'redroid_auto_publish': True, 'edit_preset': 'keep_content_antidup'}
        conn.execute("UPDATE channels SET country='DE',raise_config=?", (json.dumps(config),))
        ap = mock.Mock()
        ap.is_global_auto_upload_paused.return_value = False
        ap.paused_auto_upload_channels.return_value = set()
        ap.next_allowed.return_value = 0
        pick = load_server_function('_pick_post_soak_feed_channel', account_pacing=ap, os=os, json=json,
            threading=threading, _DRIVE_CC=',KR,,JP,', _POST_SOAK_FEED_INFLIGHT=set(),
            _POST_SOAK_FEED_COOLDOWN={}, POST_SOAK_FEED_GAP_S=18000)
        assert pick(conn, int(time.time()), set(), threading.Lock(), ahead=True) == 0


def test_manual_drive_only_nonredroid_remains_drive(tmp_path):
    from bkt_web import notify, tele_commands
    db = tmp_path / 'manual.db'
    with contextlib.closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript('''CREATE TABLE channels(id INT,username TEXT,country TEXT,status TEXT,cookie TEXT,raise_config TEXT);
            INSERT INTO channels VALUES(10,'manual','JP','','','{}');
            CREATE TABLE upload_tasks(id INTEGER PRIMARY KEY,channel_id INT,video_path TEXT,caption TEXT,hashtags TEXT,
            schedule_time INT,status TEXT,created_at INT,ai_generated INT,run_id TEXT,uploaded_at INT,error_message TEXT);''')
    video = tmp_path / 'manual.mp4'
    video.write_bytes(b'manual upload')
    with mock.patch.object(notify, '_conn', side_effect=lambda: sqlite3.connect(db)), mock.patch.object(tele_commands, '_download_tg_video', return_value=video), mock.patch.object(xr, 'remote_redroid_upload', return_value={'status':'CONFIG_ERROR'}) as remote, mock.patch.object(wf, 'push_video_to_drive', return_value=True) as drive, mock.patch.dict(os.environ, {'TOKMATRIX_DRIVE_ONLY_COUNTRIES': 'KR,JP'}):
        tele_commands.enqueue_telegram_video('test', 10, {}, 'caption', 'manual')
    remote.assert_not_called()
    drive.assert_called_once()
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute('SELECT status FROM upload_tasks').fetchone() == ('DRIVE',)


def test_unresolved_redroid_attempt_blocks_future_feed(dispatch):
    dispatch['remote'].return_value = {'status': 'PAUSED_VERIFY'}
    dispatch['run']()
    dispatch['remote'].reset_mock()
    dispatch['download'].reset_mock()
    dispatch['run']()
    dispatch['remote'].assert_not_called()
    dispatch['download'].assert_not_called()
    assert len(rows(dispatch)) == 1


def test_required_transform_cannot_be_disabled_by_raw_or_mutate_flag(dispatch):
    dispatch['run'](anti_reup_mutate=False)
    assert rows(dispatch) == []
    dispatch['remote'].assert_not_called()
    dispatch['direct'].assert_not_called()


def test_rest_added_during_render_prevents_dispatch(dispatch):
    original_transform = dispatch['make'].side_effect
    def transform_then_rest(*args, **kwargs):
        out = original_transform(*args, **kwargs)
        with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
            conn.execute('INSERT INTO channel_rest(channel_id,until,created_at) VALUES(331,?,?)', (int(time.time())+3600, int(time.time())))
        return out
    dispatch['make'].side_effect = transform_then_rest
    dispatch['run']()
    dispatch['remote'].assert_not_called()
    assert [row[0] for row in rows(dispatch)] == ['NEEDS_CHECK']
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn:
        assert 'PREPARED_NOT_SENT_REST' in conn.execute('SELECT error_message FROM upload_tasks').fetchone()[0]


def test_lower_publisher_kr_guard_is_not_environment_dependent(tmp_path):
    import asyncio
    from bkt_web import tiktok_publisher as publisher
    db = tmp_path / 'kr.db'
    with contextlib.closing(sqlite3.connect(db)) as conn, conn:
        conn.execute('CREATE TABLE channels(id INT,username TEXT,cookie TEXT,country TEXT,vpn_config TEXT,vpn_location TEXT,profile_dir TEXT)')
        conn.execute('INSERT INTO channels VALUES(1,\'kr\',\'cookie\',\'KR\',\'NordLive/kr1.conf\',\'KR\',?)', (str(tmp_path),))
    with mock.patch.dict(os.environ, {'TOKMATRIX_DRIVE_ONLY_COUNTRIES': ''}), mock.patch.object(publisher, 'SecretStore') as store:
        store.return_value.decrypt.return_value = 'cookie'
        result = asyncio.run(publisher.publish_tiktok_video(1, str(tmp_path/'not-opened.mp4'), '', db_path=str(db), allow_reupload=True))
    assert result.get('no_retry') is True and 'KR' in result['error']
    store.assert_not_called()


@pytest.mark.parametrize('missing', ['cookie', 'profile', 'vpn', 'country', None])
def test_fallback_worker_requires_existing_session_and_same_vpn(dispatch, missing):
    import asyncio
    from bkt_web import tiktok_publisher as publisher
    root = Path(dispatch['db']).parent
    profile = root / 'resident-profile'
    profile.mkdir()
    video = root / 'processed.mp4'
    video.write_bytes(b'processed video')
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn, conn:
        conn.execute('ALTER TABLE channels ADD COLUMN cookie TEXT')
        conn.execute('ALTER TABLE channels ADD COLUMN profile_dir TEXT')
        conn.execute('UPDATE channels SET cookie=?, profile_dir=?, vpn_config=?', ('' if missing == 'cookie' else 'authorized cookie', str(root/'missing') if missing == 'profile' else str(profile), '' if missing == 'vpn' else 'NordLive/jp1.conf'))
        for column in ['attempt_count INT DEFAULT 0', 'clicked_post_at INT DEFAULT 0', 'next_retry_at INT DEFAULT 0']:
            conn.execute(f'ALTER TABLE upload_tasks ADD COLUMN {column}')
        conn.execute("INSERT INTO upload_tasks(channel_id,video_path,schedule_time,status,run_id) VALUES(331,?,0,'UPLOADING','xeon_fallback:tg:proof')", (str(video),))
        task = (1,331,str(video),'','',0,0,0,'xeon_fallback:tg:proof')
    ap = mock.Mock()
    ap.is_channel_inactive.return_value = False
    ap.is_channel_auto_upload_paused.return_value = False
    execute = load_server_function('_execute_single_upload_task', asyncio=asyncio, os=os, time=time, threading=threading,
        datetime=datetime, Path=Path, account_pacing=ap, DB_PATH=dispatch['db'], BASE_DIR=root,
        connect_db=lambda _p: sqlite3.connect(dispatch['db']), upload_live_status={'logs': []},
        _WARMED_UP_TODAY_BY_CHANNEL={}, DEFERRED_PROFILE_BUSY='busy')
    publish = mock.AsyncMock(return_value={'deferred': True})
    with mock.patch.object(publisher, 'publish_tiktok_video', publish), mock.patch.object(publisher.vpn_manager, 'vpn_region_for', side_effect=lambda country, config: 'DE' if config and missing == 'country' else 'JP'), mock.patch.dict(os.environ, {'TOKMATRIX_SCHEDULER_PRE_WARMUP': '0'}):
        execute(task, {331}, threading.Lock())
    with contextlib.closing(sqlite3.connect(dispatch['db'])) as conn:
        status, marker = conn.execute('SELECT status,run_id FROM upload_tasks').fetchone()
    assert marker == 'xeon_fallback:tg:proof'
    assert video.exists()
    if missing:
        publish.assert_not_called()
        assert status == 'NEEDS_CHECK'
    else:
        publish.assert_awaited_once()
        assert publish.call_args.kwargs['use_profile'] is True
        assert status == 'QUEUED'  # Retry keeps immutable proof even when publisher changes error text.
