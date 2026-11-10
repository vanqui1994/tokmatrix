import socket
import unittest
from unittest import mock

from bkt_web import multi_downloader as md


class StaleDlProxyTest(unittest.TestCase):
    def test_dead_forced_proxy_is_skipped_live_one_used(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        live = f"socks5://127.0.0.1:{srv.getsockname()[1]}"
        dead_sock = socket.socket()
        dead_sock.bind(("127.0.0.1", 0))
        dead = f"socks5://127.0.0.1:{dead_sock.getsockname()[1]}"
        dead_sock.close()
        try:
            with mock.patch.object(md, "ON_VPS", False):
                with mock.patch.dict("os.environ", {"TOKMATRIX_DL_PROXY": live}):
                    self.assertEqual(md._proxy("youtube"), live)
                with mock.patch.dict("os.environ", {"TOKMATRIX_DL_PROXY": dead}):
                    self.assertIsNone(md._proxy("youtube"))
        finally:
            srv.close()

    def test_rotation_changes_country_and_skips_kr(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "bkt_web" / "vpn_configs"
            for cc in ("NordVPN_Germany", "NordVPN_France", "NordVPN_Japan", "NordVPN_South_Korea_Seoul"):
                (base / cc).mkdir(parents=True)
                for n in range(3):
                    (base / cc / f"s{n}.conf").write_text("x")
            started = []

            def fake_start(key, rel):
                started.append(rel)
                return {"socks5_url": f"socks5://127.0.0.1:{1000 + len(started)}"}

            with mock.patch.object(md, "REPO", Path(tmp)), \
                    mock.patch.dict(md._tunnel, {"url": None, "conf": None}), \
                    mock.patch.object(md, "_bad_dl_confs", set()), \
                    mock.patch("bkt_web.vpn_manager.start_verified_wireguard_proxy", fake_start), \
                    mock.patch("bkt_web.vpn_manager.stop_wireguard_proxy", lambda k: None):
                first = md._open_or_rotate_dl_vpn()
                for _ in range(3):
                    md._open_or_rotate_dl_vpn(force_rotate=True, bad=md._tunnel["url"])
                ccs = [r.split("/")[0] for r in started]
                self.assertEqual(len(set(ccs[:3])), 3)
                self.assertNotIn("NordVPN_South_Korea_Seoul", ccs)
                # luồng khác đã xoay (proxy lỗi khác tunnel hiện tại) -> không xoay nữa
                n = len(started)
                self.assertEqual(md._open_or_rotate_dl_vpn(force_rotate=True, bad=first), md._tunnel["url"])
                self.assertEqual(len(started), n)

    def test_direct_mode_never_opens_dl_vpn(self):
        with mock.patch.dict("os.environ", {"TOKMATRIX_DL_PROXY": "0"}), \
                mock.patch("bkt_web.vpn_manager.start_verified_wireguard_proxy", side_effect=AssertionError):
            self.assertIsNone(md._open_or_rotate_dl_vpn(force_rotate=True))

    def test_engine_error_keeps_every_engine_message(self):
        def boom1(*a):
            raise RuntimeError("socks refused")

        def boom2(*a):
            raise RuntimeError("Chưa cài youtube-dl")

        with mock.patch.object(md, "download_ytdlp", boom1), mock.patch.object(md, "download_youtubedl", boom2):
            with self.assertRaises(RuntimeError) as cm:
                md.download_video_engine("u", "youtube", md.Path("/tmp"))
        self.assertIn("socks refused", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
