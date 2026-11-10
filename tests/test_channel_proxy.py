import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import server, vpn_manager


class FakeProc:
    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


class ChannelProxyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "channels.db"
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, country TEXT, vpn_config TEXT DEFAULT '', "
                     "vpn_location TEXT DEFAULT '', nord_host TEXT DEFAULT '')")
        conn.executemany("INSERT INTO channels(id, country, vpn_config) VALUES (?, ?, ?)",
                         [(1, "GB", "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf"), (2, "GB", "")])
        conn.commit()
        conn.close()
        for module in (server, vpn_manager):
            patch = mock.patch.object(module, "DB_PATH", self.db)
            patch.start()
            self.addCleanup(patch.stop)
        # ensure_channel_proxy kiểm tra tunnel gọi được TikTok trước khi dùng
        patch = mock.patch.object(vpn_manager, "tunnel_reaches", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)
        for d in (vpn_manager.ACTIVE_TUNNELS, vpn_manager._TUNNEL_ALIAS, vpn_manager._TUNNEL_HOLDERS):
            patch = mock.patch.dict(d, clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def fake_start(self, channel_id, conf, idle_ttl=None):
        return {"socks_port": 1080 + channel_id, "socks5_url": f"socks5://127.0.0.1:{1080 + channel_id}",
                "location": conf}

    def test_uses_the_channels_own_config_not_shared_nord(self):
        with mock.patch.object(vpn_manager, "start_wireguard_proxy", side_effect=self.fake_start) as start, \
                mock.patch.object(server.nord_api, "start_dynamic_nord_tunnel") as nord:
            result = server.ensure_channel_proxy(1, country="GB", nord_host="uk6083.nordvpn.com")
        self.assertTrue(result["ok"])
        start.assert_called_once_with(1, "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf",
                                      idle_ttl=server.CHANNEL_PROXY_IDLE_TTL)
        nord.assert_not_called()

    def test_tunnel_failure_is_an_error_never_a_shared_fallback(self):
        with mock.patch.object(vpn_manager, "start_wireguard_proxy", side_effect=RuntimeError("down")), \
                mock.patch.object(server.nord_api, "start_dynamic_nord_tunnel") as nord:
            result = server.ensure_channel_proxy(1, country="GB")
        self.assertFalse(result["ok"])
        nord.assert_not_called()

    def test_channel_without_config_gets_an_unused_one(self):
        catalog = {"GB": [{"rel_path": "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf", "label": "uk1"},
                          {"rel_path": "NordVPN_United_Kingdom/Standard_P2P/London/uk2.conf", "label": "uk2"}]}
        with mock.patch.object(vpn_manager, "get_vpn_catalog", return_value=catalog), \
                mock.patch.object(vpn_manager, "is_vpn_config_alive", return_value=True), \
                mock.patch.object(vpn_manager, "start_wireguard_proxy", side_effect=self.fake_start):
            result = server.ensure_channel_proxy(2, country="GB")
        self.assertTrue(result["ok"])
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT vpn_config FROM channels WHERE id=2").fetchone()[0],
                         "NordVPN_United_Kingdom/Standard_P2P/London/uk2.conf")
        conn.close()

    def test_no_free_config_left_is_an_error(self):
        catalog = {"GB": [{"rel_path": "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf", "label": "uk1"}]}
        with mock.patch.object(vpn_manager, "get_vpn_catalog", return_value=catalog), \
                mock.patch.object(vpn_manager, "is_vpn_config_alive", return_value=True):
            result = server.ensure_channel_proxy(2, country="GB")
        self.assertFalse(result["ok"])

    def test_idle_scan_tunnels_are_reaped_but_publish_tunnels_are_not(self):
        now = time.time()
        vpn_manager.ACTIVE_TUNNELS.update({
            1: {"proc": FakeProc(), "expires_at": now - 1},
            2: {"proc": FakeProc(), "expires_at": now + 600},
            3: {"proc": FakeProc()},
        })
        self.assertEqual(vpn_manager.reap_idle_tunnels(now), 1)
        self.assertEqual(sorted(vpn_manager.ACTIVE_TUNNELS), [2, 3])

    def test_publish_reusing_a_scan_tunnel_clears_its_expiry(self):
        vpn_manager.ACTIVE_TUNNELS[1] = {"proc": FakeProc(), "conf_rel_path": "a.conf", "socks_port": 5,
                                         "expires_at": time.time() + 600}
        with mock.patch.object(vpn_manager, "is_port_listening", return_value=True):
            vpn_manager.start_wireguard_proxy(1, "a.conf")
        self.assertNotIn("expires_at", vpn_manager.ACTIVE_TUNNELS[1])

    def test_shared_tunnel_keeps_publish_alive_and_releases_after_last_holder(self):
        key = vpn_manager._shared_key("a.conf")
        vpn_manager.ACTIVE_TUNNELS[key] = {"proc": FakeProc(), "conf_rel_path": "a.conf", "socks_port": 5,
                                           "expires_at": time.time() + 600}
        with mock.patch.object(vpn_manager, "is_port_listening", return_value=True):
            # Kênh 1 chỉ quét (idle_ttl=300), sau đó kênh 2 đăng bài (idle_ttl=None) trên cùng file .conf
            vpn_manager.start_wireguard_proxy(1, "a.conf", idle_ttl=300)
            vpn_manager.start_wireguard_proxy(2, "a.conf", idle_ttl=None)
            self.assertNotIn("expires_at", vpn_manager.ACTIVE_TUNNELS[key])
            # Kênh 1 quét lại giữa lúc kênh 2 đang đăng bài → không được gắn lại expires_at
            vpn_manager.start_wireguard_proxy(1, "a.conf", idle_ttl=300)
            self.assertNotIn("expires_at", vpn_manager.ACTIVE_TUNNELS[key])
            # Kênh 3 cùng đăng bài → khi kênh 2 xong chưa tắt tunnel, khi kênh 3 xong mới tắt hẳn
            vpn_manager.start_wireguard_proxy(3, "a.conf", idle_ttl=None)
            vpn_manager.stop_wireguard_proxy(2)
            self.assertIn(key, vpn_manager.ACTIVE_TUNNELS)
            vpn_manager.stop_wireguard_proxy(3)
            self.assertNotIn(key, vpn_manager.ACTIVE_TUNNELS)

    def test_consolidate_shared_vpns_shares_one_live_config_per_country(self):
        catalog = {
            "GB": [
                {"rel_path": "NordLive/uk2599.nordvpn.com.conf", "label": "GB • NordLive #2599"},
                {"rel_path": "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf", "label": "uk1"},
            ]
        }
        with mock.patch.object(vpn_manager, "get_vpn_catalog", return_value=catalog), \
                mock.patch.object(vpn_manager, "is_vpn_config_alive", return_value=True):
            res = vpn_manager.consolidate_shared_vpns()
        self.assertEqual(res["total_channels"], 2)
        conn = sqlite3.connect(self.db)
        rows = conn.execute("SELECT vpn_config FROM channels ORDER BY id").fetchall()
        conn.close()
        self.assertEqual([r[0] for r in rows], [
            "NordLive/uk2599.nordvpn.com.conf",
            "NordLive/uk2599.nordvpn.com.conf",
        ])

    def test_scan_worker_groups_by_region_and_reuses_session(self):
        conn = sqlite3.connect(self.db)
        conn.execute("DROP TABLE channels")
        conn.execute(
            "CREATE TABLE channels ("
            "id INTEGER PRIMARY KEY, cookie TEXT DEFAULT '', note TEXT DEFAULT '', "
            "country TEXT DEFAULT '', nord_host TEXT DEFAULT '', username TEXT DEFAULT '', "
            "vpn_config TEXT DEFAULT '', status TEXT DEFAULT '', earned REAL DEFAULT 0, "
            "balance REAL DEFAULT 0, currency TEXT DEFAULT '#', rpm REAL DEFAULT 0, "
            "kyc TEXT DEFAULT 'No', nickname TEXT DEFAULT '', last_checked INTEGER DEFAULT 0, "
            "video_count INTEGER DEFAULT 0, follower_count INTEGER DEFAULT 0, "
            "like_count INTEGER DEFAULT 0, view_count INTEGER DEFAULT 0, "
            "session_state TEXT DEFAULT '', session_checked_at INTEGER DEFAULT 0)"
        )
        conn.executemany(
            "INSERT INTO channels(id, cookie, note, country, vpn_config) VALUES (?, ?, ?, ?, ?)",
            [
                (1, "sessionid=a", "gb1", "GB", "NordLive/uk2599.nordvpn.com.conf"),
                (2, "sessionid=b", "kr1", "KR", "NordLive/kr99.nordvpn.com.conf"),
                (3, "sessionid=c", "gb2", "GB", "NordVPN_United_Kingdom/Standard_P2P/London/uk1.conf"),
            ],
        )
        conn.commit()
        conn.close()

        used_configs = []
        used_sessions = []

        def fake_proxy(ch_id, country="", vpn_config="", nord_host=""):
            used_configs.append((ch_id, country, vpn_config))
            port = 11001 if country == "GB" else 11002
            return {"ok": True, "socks_port": port, "socks5_url": f"socks5://127.0.0.1:{port}"}

        def fake_check(cookie_str, note="", socks_port=None, session=None):
            used_sessions.append((note, socks_port, session))
            return {**server._blank_check_result("GB"), "status": "KO ĐỦ ĐK"}

        with mock.patch.object(server, "ensure_channel_proxy", side_effect=fake_proxy), \
                mock.patch.object(server, "check_single_cookie_live", side_effect=fake_check), \
                mock.patch.object(server, "apply_check_result"):
            server._run_scan_worker_inner()

        # Both GB channels (id 1 and id 3) must use the shared NordLive GB config
        gb_configs = {cfg for (_cid, cc, cfg) in used_configs if cc == "GB"}
        self.assertEqual(gb_configs, {"NordLive/uk2599.nordvpn.com.conf"})
        self.assertEqual(len(used_sessions), 3)
        for _note, _port, sess in used_sessions:
            self.assertIsNotNone(sess)

    def test_failover_regional_vpn_rotates_dead_config(self):
        conn = sqlite3.connect(self.db)
        conn.execute("DELETE FROM channels")
        conn.executemany(
            "INSERT INTO channels(id, country, nord_host, vpn_config) VALUES (?, ?, ?, ?)",
            [
                (1, "GB", "", "NordLive/uk_dead.nordvpn.com.conf"),
                (2, "GB", "", "NordLive/uk_dead.nordvpn.com.conf"),
            ],
        )
        conn.commit()
        conn.close()

        catalog = {
            "GB": [
                {"rel_path": "NordLive/uk_dead.nordvpn.com.conf", "label": "dead"},
                {"rel_path": "NordLive/uk_live.nordvpn.com.conf", "label": "live"},
            ]
        }
        with mock.patch.object(vpn_manager, "get_vpn_catalog", return_value=catalog), \
                mock.patch.object(vpn_manager, "is_vpn_config_alive", side_effect=lambda p, **k: not vpn_manager.is_config_cooled_down(p)):
            new_conf = vpn_manager.failover_regional_vpn("NordLive/uk_dead.nordvpn.com.conf", "GB")
        self.assertEqual(new_conf["rel_path"], "NordLive/uk_live.nordvpn.com.conf")
        self.assertTrue(vpn_manager.is_config_cooled_down("NordLive/uk_dead.nordvpn.com.conf"))
        conn = sqlite3.connect(self.db)
        rows = [r[0] for r in conn.execute("SELECT vpn_config FROM channels ORDER BY id").fetchall()]
        conn.close()
        self.assertEqual(rows, ["NordLive/uk_live.nordvpn.com.conf", "NordLive/uk_live.nordvpn.com.conf"])


if __name__ == "__main__":
    unittest.main()

