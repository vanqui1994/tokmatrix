"""Tải video nhiều nền tảng cho tab "Tải Video (No-Logo)".

TikTok vẫn đi tikwm (bản không logo) trong server.py; yt-dlp là nguồn dự phòng cho TikTok và là nguồn chính
cho mọi nền tảng khác trong PLATFORMS. Chỉ nhận link https thuộc các host đã liệt kê (không cho yt-dlp tải URL bất kỳ).

YouTube chặn IP trung tâm dữ liệu: trên VPS (/opt/tokmatrix) link YouTube đi qua một tunnel NordVPN riêng, dùng một
config chưa gán cho tài khoản TikTok nào (một IP một tài khoản), giống Story Remake. TOKMATRIX_DL_PROXY=<url> ép dùng
proxy đó cho mọi nền tảng; TOKMATRIX_DL_PROXY=0 tắt tunnel.

Kuaishou không có trong yt-dlp: link được mở trong Chrome riêng đã đăng nhập Kuaishou bằng QR (service
tokmatrix-kuaishou-chrome, CDP TOKMATRIX_KUAISHOU_CDP mặc định 127.0.0.1:9340), lấy địa chỉ MP4 trang đang phát rồi tải.

Instagram, Douyin, Facebook thường đòi cookie trình duyệt: đặt file cookie Netscape (xuất bằng tiện ích
"Get cookies.txt LOCALLY") tại bkt_web/storage/download_cookies/<nền tảng>.txt, vd. instagram.txt, douyin.txt.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO = Path(__file__).resolve().parent.parent
ON_VPS = str(REPO) == "/opt/tokmatrix"
MAX_BYTES = 500 * 1024 * 1024
COOKIES_DIR = REPO / "bkt_web" / "storage" / "download_cookies"

# nền tảng → các host (khớp đúng host hoặc tên miền con)
PLATFORMS: Dict[str, Dict[str, Any]] = {
    "kuaishou": {"label": "Kuaishou", "hosts": ["kuaishou.com", "chenzhongtech.com", "gifshow.com", "kwai.com"]},
    "tiktok": {"label": "TikTok", "hosts": ["tiktok.com"]},
    "douyin": {"label": "Douyin", "hosts": ["douyin.com", "iesdouyin.com"]},
    "youtube": {"label": "YouTube", "hosts": ["youtube.com", "youtu.be", "youtube-nocookie.com"]},
    "instagram": {"label": "Instagram", "hosts": ["instagram.com", "instagr.am"]},
    "facebook": {"label": "Facebook", "hosts": ["facebook.com", "fb.watch", "fb.com"]},
    "x": {"label": "X (Twitter)", "hosts": ["x.com", "twitter.com"]},
    "threads": {"label": "Threads", "hosts": ["threads.net", "threads.com"]},
    "bilibili": {"label": "Bilibili", "hosts": ["bilibili.com", "b23.tv"]},
    "weibo": {"label": "Weibo", "hosts": ["weibo.com", "m.weibo.cn", "weibo.cn"]},
    "pinterest": {"label": "Pinterest", "hosts": ["pinterest.com", "pin.it"]},
    "reddit": {"label": "Reddit", "hosts": ["reddit.com", "redd.it"]},
    "vimeo": {"label": "Vimeo", "hosts": ["vimeo.com"]},
    "dailymotion": {"label": "Dailymotion", "hosts": ["dailymotion.com", "dai.ly"]},
    "snapchat": {"label": "Snapchat", "hosts": ["snapchat.com"]},
    "buondua": {"label": "Buondua", "hosts": ["buondua.com"]},
}
NEEDS_TUNNEL = {"youtube", "tiktok"}
KUAISHOU_CDP = os.environ.get("TOKMATRIX_KUAISHOU_CDP", "http://127.0.0.1:9340")
_kuaishou_lock = threading.Lock()  # một tab Kuaishou một lúc: tránh bị coi là bot

_tunnel_lock = threading.Lock()
_tunnel: Dict[str, Optional[str]] = {"url": None, "conf": None}
_bad_dl_confs: set = set()
_bad_dl_confs_ts: Dict[str, float] = {}  # conf -> expire_ts (45m TTL để không blacklist vĩnh viễn)
_BAD_DL_TTL_S = 2700.0
# Máy local (Xeon) tải thẳng mạng nhà; bị chặn (IP/vùng) thì đi VPN tải tới mốc này rồi mới thử thẳng lại.
_direct_blocked_until = 0.0
DIRECT_RETRY_S = int(os.environ.get("TOKMATRIX_DL_DIRECT_RETRY_S", "7200") or 7200)
# Thứ tự nước VPN tải, vd "Germany,United_Kingdom,France" (tên thư mục NordVPN_<nước>); trống = mọi nước trừ KR.
DL_COUNTRIES = [f"NordVPN_{c.strip()}" for c in os.environ.get("TOKMATRIX_DL_VPN_COUNTRIES", "").split(",") if c.strip()]
_EU_PIA_PREFIXES = ("de_", "fr_", "nl_", "be_", "ch_", "at_", "gb_", "uk_")


def _prioritize_pia_confs(confs: List[Path]) -> List[Path]:
    """Ưu tiên PIA châu Âu gần VPS và xen kẽ từng nước (de/fr/gb) để không retry trùng 1 nước nhiều lần."""
    def _interleave(group: List[Path]) -> List[Path]:
        by_cc: Dict[str, List[Path]] = {}
        for c in group:
            by_cc.setdefault(c.stem.lower().split("_", 1)[0], []).append(c)
        for lst in by_cc.values():
            random.shuffle(lst)
        ccs = list(by_cc)
        random.shuffle(ccs)
        out: List[Path] = []
        while ccs:
            nxt: List[str] = []
            for cc in ccs:
                out.append(by_cc[cc].pop())
                if by_cc[cc]:
                    nxt.append(cc)
            ccs = nxt
        return out

    near = [c for c in confs if c.stem.lower().startswith(_EU_PIA_PREFIXES)]
    far = [c for c in confs if not c.stem.lower().startswith(_EU_PIA_PREFIXES)]
    return _interleave(near) + _interleave(far)


def _tunnel_reaches_youtube(url: str) -> bool:
    """Tunnel tải dùng được khi gọi được YouTube qua nó (handshake WireGuard cần vài giây)."""
    import requests
    for _ in range(3):
        try:
            requests.head("https://www.youtube.com", timeout=10, proxies={"https": url.replace("socks5://", "socks5h://")})
            return True
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return False


def _open_or_rotate_dl_vpn(force_rotate: bool = False, bad: Optional[str] = None) -> Optional[str]:
    """Mở hoặc xoay sang 1 tunnel WireGuard VPN mới khi tải/quét YouTube bị chặn IP (hoạt động trên cả Mac & VPS).
    Mỗi lần xoay sang nước khác. bad = proxy vừa lỗi: luồng khác đã xoay rồi thì dùng luôn tunnel mới, không tắt nó."""
    global _direct_blocked_until
    if os.environ.get("TOKMATRIX_DL_PROXY") == "0":  # tải thẳng: không mở VPN tải, mỗi lần xoay tốn suất NordVPN (max 10)
        return None
    with _tunnel_lock:
        if force_rotate and not ON_VPS:
            _direct_blocked_until = time.time() + DIRECT_RETRY_S
        # bad khác tunnel hiện tại (kể cả None = vừa tải thẳng bị chặn) -> dùng luôn tunnel đang mở, không xoay
        if _tunnel.get("url") and (not force_rotate or _tunnel["url"] != bad):
            return _tunnel["url"]
        last_cc = str(_tunnel.get("conf") or "").split("/", 1)[0]
        try:
            from bkt_web import vpn_manager
        except ImportError:
            import vpn_manager
        dl_key = f"downloader_{os.getpid()}"
        now_ts = time.time()
        for k_exp in [k for k, exp in list(_bad_dl_confs_ts.items()) if exp <= now_ts]:
            _bad_dl_confs_ts.pop(k_exp, None)
            _bad_dl_confs.discard(k_exp)
        if force_rotate:
            if _tunnel.get("conf"):
                _bad_dl_confs.add(_tunnel["conf"])
                _bad_dl_confs_ts[_tunnel["conf"]] = now_ts + _BAD_DL_TTL_S
            _tunnel["url"] = None
            try:
                vpn_manager.stop_wireguard_proxy(dl_key)
            except Exception:
                pass
        db = REPO / "bkt_web" / "bkt_channels.db"
        used: set = set()
        if db.is_file():
            try:
                with sqlite3.connect(str(db)) as conn:
                    used = {r[0] for r in conn.execute("select vpn_config from channels where vpn_config!=''")}
            except Exception:
                pass
        base = REPO / "bkt_web" / "vpn_configs"
        by_cc: Dict[str, List[Path]] = {}
        for c in base.glob("NordVPN_*/**/*.conf"):
            rel = c.relative_to(base).as_posix()  # Windows: "\" -> "/" để tách tên nước
            # KR có trần tunnel riêng (TOKMATRIX_MAX_KR_TUNNELS) dành cho kênh KR đăng bài
            if rel not in used and rel not in _bad_dl_confs and not rel.startswith("NordVPN_South_Korea"):
                by_cc.setdefault(rel.split("/", 1)[0], []).append(c)
        if not by_cc and _bad_dl_confs:
            _bad_dl_confs.clear()
            _bad_dl_confs_ts.clear()
            for c in base.glob("NordVPN_*/**/*.conf"):
                rel = c.relative_to(base).as_posix()
                if rel not in used and not rel.startswith("NordVPN_South_Korea"):
                    by_cc.setdefault(rel.split("/", 1)[0], []).append(c)
        if DL_COUNTRIES:  # đúng thứ tự cấu hình; xoay sang nước kế tiếp sau nước vừa lỗi
            countries = [cc for cc in DL_COUNTRIES if cc in by_cc]
            i = countries.index(last_cc) + 1 if last_cc in countries else 0
        else:
            countries = sorted(by_cc)
            i = countries.index(last_cc) + 1 if last_cc in countries else (random.randrange(len(countries)) if countries else 0)
        countries = countries[i:] + countries[:i]
        free = [random.choice(by_cc[cc]) for cc in countries]  # mỗi nước một server ngẫu nhiên
        # Ưu tiên PIA (không giới hạn kết nối) trước Nord để tải video không chiếm slot đăng bài
        pia_free = _prioritize_pia_confs([
            c for c in sorted(base.glob("PIALive/*.conf"))
            if c.relative_to(base).as_posix() not in _bad_dl_confs and not c.stem.lower().startswith("kr")
        ])
        free = pia_free + free
        for conf in free[:6]:
            rel = conf.relative_to(base).as_posix()
            try:
                if ON_VPS:
                    t_info = vpn_manager.start_verified_wireguard_proxy(dl_key, rel)
                else:  # máy render chỉ tải video: kiểm tra YouTube qua tunnel, không cần kiểm tra TikTok như khi đăng
                    t_info = vpn_manager.start_wireguard_proxy(dl_key, rel)
                    if not _tunnel_reaches_youtube(t_info["socks5_url"]):
                        vpn_manager.stop_wireguard_proxy(dl_key)
                        raise RuntimeError("tunnel không gọi được YouTube")
                _tunnel["url"] = t_info["socks5_url"]
                _tunnel["conf"] = rel
                print(f"🛡️ [Downloader VPN] Đã mở VPN {rel} ({_tunnel['url']}) để tải YouTube!", flush=True)
                return _tunnel["url"]
            except Exception as e:  # noqa: BLE001
                _bad_dl_confs.add(rel)
                _bad_dl_confs_ts[rel] = time.time() + _BAD_DL_TTL_S
                print(f"[Downloader] tunnel {rel}: {e}", flush=True)
        return None


def detect_platform(url: str) -> Optional[str]:
    """Tên nền tảng của link https, None khi không phải nền tảng hỗ trợ."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        return None
    for name, spec in PLATFORMS.items():
        if any(host == h or host.endswith("." + h) for h in spec["hosts"]):
            return name
    return None


def label(platform: str) -> str:
    return PLATFORMS.get(platform, {}).get("label", platform)


def cookie_file(platform: str) -> Optional[Path]:
    path = COOKIES_DIR / f"{platform}.txt"
    return path if path.is_file() and path.stat().st_size > 0 else None


def _find_cli_bin(name: str) -> Optional[str]:
    candidates = [
        Path(sys.executable).resolve().parent / name,
        REPO / ".venv" / "bin" / name,
        REPO / "venv" / "bin" / name,
    ]
    if sys.platform != "win32":
        candidates.extend([Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name])
    for c in candidates:
        if c.is_file():
            return str(c)
    # Windows venv: Scripts\yt-dlp.exe (which tự thêm .exe theo PATHEXT)
    return shutil.which(name, path=str(Path(sys.executable).resolve().parent)) or shutil.which(name)


def _ytdlp_bin() -> str:
    found = _find_cli_bin("yt-dlp")
    if not found:
        raise RuntimeError("Chưa cài yt-dlp")
    return found


def _youtubedl_bin() -> str:
    found = _find_cli_bin("youtube-dl")
    if not found:
        raise RuntimeError("Chưa cài youtube-dl (https://github.com/ytdl-org/youtube-dl)")
    return found


def _port_open(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    try:
        socket.create_connection((u.hostname or "127.0.0.1", u.port or 1080), timeout=2).close()
        return True
    except OSError:
        return False


def _proxy(platform: str) -> Optional[str]:
    forced = os.environ.get("TOKMATRIX_DL_PROXY", "")
    if forced == "0":
        return None
    # Reup đặt biến này (dùng chung cả tiến trình) theo tunnel của một kênh; tunnel đó tắt thì cổng chết -> dùng tunnel riêng.
    if forced and _port_open(forced):
        return forced
    if not (ON_VPS and platform in NEEDS_TUNNEL):
        url = _tunnel.get("url")
        if platform in NEEDS_TUNNEL and time.time() < _direct_blocked_until and url and _port_open(url):
            return url  # vừa bị chặn khi tải thẳng: các video sau đi luôn VPN tải tới hết hạn chờ
        return None
    if Path("/usr/local/bin/wireproxy").is_file():
        os.environ.setdefault("TOKMATRIX_WIREPROXY_PATH", "/usr/local/bin/wireproxy")
    url = _open_or_rotate_dl_vpn()
    if not url:
        raise RuntimeError("Không mở được tunnel NordVPN cho YouTube")
    return url


def _has_working_ffmpeg() -> bool:
    ff = _find_cli_bin("ffmpeg")
    if not ff:
        return False
    try:
        return subprocess.run([ff, "-version"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


# Ưu tiên đúng 1080p (cả ngang 1920×1080 lẫn dọc 1080×1920) -> 720p (1280×720 / 720×1280) -> best <=1080p;
# ưu tiên H.264 (avc1) + AAC (m4a) để phát mượt ngay trên Telegram iOS/Android.
FMT_1080_OR_720 = "/".join([
    "bv*[height=1080][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[width=1080][height<=1920][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[height=1080][vcodec^=avc1]+ba",
    "bv*[width=1080][height<=1920][vcodec^=avc1]+ba",
    "bv*[height=1080]+ba",
    "bv*[width=1080][height<=1920]+ba",
    "b[height=1080]",
    "b[width=1080][height<=1920]",
    "bv*[height=720][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[width=720][height<=1280][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[height=720][vcodec^=avc1]+ba",
    "bv*[width=720][height<=1280][vcodec^=avc1]+ba",
    "bv*[height=720]+ba",
    "bv*[width=720][height<=1280]+ba",
    "b[height=720]",
    "b[width=720][height<=1280]",
    "bv*[width<=1920][height<=1920][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[width<=1920][height<=1920]+ba",
    "b[width<=1920][height<=1920]",
    "b",
])

# Bản 720p nhẹ hơn 1080p ~3x -> tải & gửi Telegram nhanh hơn nhiều cho video dài.
FMT_720_FAST = "/".join([
    "bv*[height=720][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[width=720][height<=1280][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[height=720][vcodec^=avc1]+ba",
    "bv*[width=720][height<=1280][vcodec^=avc1]+ba",
    "bv*[height=720]+ba",
    "bv*[width=720][height<=1280]+ba",
    "b[height=720]",
    "b[width=720][height<=1280]",
    "bv*[width<=1280][height<=1280][vcodec^=avc1]+ba[ext=m4a]",
    "bv*[width<=1280][height<=1280]+ba",
    "b[width<=1280][height<=1280]",
    "b",
])


_YTDLP_FMT_DEFAULT = (
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][language=ko]/"
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][format_note*=original]/"
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8]/"
    "bv*[vcodec^=avc1][height>=1080][height<=1920]+ba[ext=m4a]/"
    "bv*[ext=mp4][height<=1920]+ba[ext=m4a]/b[ext=mp4][height<=1920]/bv*[height<=1920]+ba/b"
)
_YTDLP_FMT_GB = (
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][language^=en]/"
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][format_note*=original]/"
    "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][format_note!*=dubbed]/"
    "bv*[vcodec^=avc1][height>=1080][height<=1920]+ba[ext=m4a][language^=en]/"
    "bv*[vcodec^=avc1][height>=1080][height<=1920]+ba[ext=m4a][format_note*=original]/"
    "bv*[vcodec^=avc1][height>=1080][height<=1920]+ba[ext=m4a]/"
    "bv*[ext=mp4][height<=1920]+ba[ext=m4a][language^=en]/"
    "bv*[ext=mp4][height<=1920]+ba[ext=m4a]/b[ext=mp4][height<=1920]/bv*[height<=1920]+ba/b"
)


def _default_ytdlp_fmt(has_ff: bool, country: str = "") -> str:
    if not has_ff:
        return "b[ext=mp4][height<=1920]/b[ext=mp4]/18/b"
    if str(country or "").strip().upper() in ("GB", "UK"):
        return _YTDLP_FMT_GB
    return _YTDLP_FMT_DEFAULT


def _clean_facebook_caption(description: str, title: str, author: str = "") -> str:
    """Bỏ khung '76K views · 162 reactions | ... | Page', 'Page on Reels' và tên file xuất camera thô."""
    _raw_cam = re.compile(r"^\d{8}[_\s-]\d{6}\b|\bDOC\s+file\d+\s+part\d+\b", flags=re.I)
    desc = (description or "").strip()
    if desc and not _raw_cam.search(desc):
        return desc
    t = (title or "").strip()
    t = re.sub(r"^[\d.,KMB万]+\s*views?(?:\s*·\s*[\d.,KMB万]+\s*reactions?)?\s*\|\s*", "", t, flags=re.I)
    if author and t.endswith(f"| {author}"):
        t = t[: -len(f"| {author}")].strip()
    else:
        t = re.sub(r"\s*\|\s*[^|]{1,50}$", "", t).strip()
    if re.fullmatch(r".+\s+on\s+Reels", t, flags=re.I) or t.lower() in ("facebook", "reels", "reel") or _raw_cam.search(t):
        return ""
    return t


def ensure_h264_aac_mp4(path: Path) -> Path:
    """Chuyển AV1/VP9/HEVC (vd Facebook Reels 1080p DASH av01) sang H.264 + AAC để Android Redroid/Telegram phát & đăng mượt."""
    if not path.is_file():
        return path
    ffprobe = _find_cli_bin("ffprobe")
    ffmpeg = _find_cli_bin("ffmpeg")
    if not ffmpeg:
        return path
    vcodec, acodec = "", ""
    if ffprobe:
        try:
            pr = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", str(path)],
                capture_output=True, text=True, timeout=20,
            )
            if pr.returncode == 0 and pr.stdout:
                streams = json.loads(pr.stdout).get("streams") or []
                vcodec = str(next((s.get("codec_name") for s in streams if s.get("codec_type") == "video"), "") or "").lower()
                acodec = str(next((s.get("codec_name") for s in streams if s.get("codec_type") == "audio"), "") or "").lower()
        except Exception:
            pass
    if vcodec == "h264" and acodec in ("aac", ""):
        return path
    tmp_out = path.with_name(f".{path.stem}_h264.mp4")
    try:
        r = subprocess.run(
            [
                ffmpeg, "-y", "-i", str(path),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(tmp_out),
            ],
            capture_output=True, text=True, timeout=600,
        )
        if r.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 10_000:
            tmp_out.replace(path)
    finally:
        tmp_out.unlink(missing_ok=True)
    return path


def download_ytdlp(
    url: str,
    platform: str,
    out_dir: Path,
    *,
    fmt: Optional[str] = None,
    max_bytes: int = MAX_BYTES,
    retry_vpn: bool = False,
    country: str = "",
) -> Dict[str, Any]:
    """Tải một video bằng yt-dlp vào out_dir; trả thông tin cho bảng downloaded_videos. Lỗi → RuntimeError."""
    out_dir.mkdir(parents=True, exist_ok=True)
    has_ff = _has_working_ffmpeg()
    eff_fmt = fmt or _default_ytdlp_fmt(has_ff, country)
    base_cmd = [_ytdlp_bin(), "--no-playlist", "--no-progress", "--no-warnings", "--restrict-filenames",
                "--force-overwrites", "--max-filesize", str(int(max_bytes)),
                "--concurrent-fragments", "16", "--http-chunk-size", "10M",
                "--extractor-args", "youtube:player_client=default",
                "-f", eff_fmt,
                "-o", str(out_dir / f"{platform}_%(id).80s.%(ext)s"),
                "--print", "after_move:%()j", "--no-simulate"]
    if has_ff:
        base_cmd += [
            "--merge-output-format", "mp4", "--remux-video", "mp4",
            "--postprocessor-args", "Merger+ffmpeg:-movflags +faststart",
        ]
    cookies = cookie_file(platform)
    if cookies:
        base_cmd += ["--cookies", str(cookies)]
    proxy = _proxy(platform)
    r = None
    lines: List[str] = []
    tries = 4 if platform == "youtube" else (2 if (retry_vpn and ON_VPS) else 1)  # YouTube xoay tối đa 4 nước; FB/IG/TT thử VPN 1 lần nếu IP VPS bị chặn
    for attempt in range(tries):
        cmd = list(base_cmd)
        if proxy:
            cmd += ["--proxy", proxy]
        cmd += ["--", url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            if attempt < tries - 1:
                proxy = _open_or_rotate_dl_vpn(force_rotate=True, bad=proxy)
                if proxy:
                    continue
            raise RuntimeError("yt-dlp quá 15 phút")
        lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
        if r.returncode == 0 and lines:
            break
        # chỉ lỗi vĩnh viễn mới dừng; "This video is not available" thường là chặn vùng/loại nội dung -> vẫn thử VPN
        if re.search(r"Private video|been removed|no longer available|terminated|copyright|members-only|confirm your age|login required",
                     r.stderr or "", re.I):
            break  # lỗi của video/login, đổi VPN không cứu được
        if attempt < tries - 1:
            print(f"⚠️ [Downloader] Tải {platform} lỗi/chặn IP ({url}) — Đổi VPN nước khác (lần {attempt + 1})...", flush=True)
            proxy = _open_or_rotate_dl_vpn(force_rotate=True, bad=proxy)
            if not proxy:
                break
    if not r or r.returncode != 0 or not lines:
        err = [l for l in ((r.stderr if r else "") or "").splitlines() if "ERROR" in l] or ((r.stderr if r else "") or "").splitlines()[-1:] or ["yt-dlp lỗi"]
        raise RuntimeError(err[-1].replace("ERROR: ", "")[:300])
    info = json.loads(lines[-1])
    path = Path(info.get("filepath") or info.get("_filename") or "")
    if not path.is_file():
        raise RuntimeError("yt-dlp không tạo ra file")
    if path.suffix.lower() != ".mp4":
        raise RuntimeError(f"File tải về không phải MP4 ({path.suffix})")
    vcodec_l = str(info.get("vcodec") or "").lower()
    if has_ff and not vcodec_l.startswith(("avc1", "h264")):
        ensure_h264_aac_mp4(path)
    author_str = info.get("uploader") or info.get("channel") or info.get("uploader_id") or ""
    desc_str = info.get("description") or ""
    title_str = (
        _clean_facebook_caption(desc_str, info.get("title") or "", author_str)
        if platform == "facebook"
        else (info.get("title") or desc_str or path.stem)
    )
    return {
        "provider": "yt-dlp",
        "id": str(info.get("id") or path.stem),
        "title": title_str,
        "description": desc_str,
        "author": author_str,
        "duration": int(info.get("duration") or 0),
        "width": int(info.get("width") or 0),
        "height": int(info.get("height") or 0),
        "cover": info.get("thumbnail") or "",
        "path": path,
    }


def download_youtubedl(url: str, platform: str, out_dir: Path) -> Dict[str, Any]:
    """Tải một video bằng youtube-dl (https://github.com/ytdl-org/youtube-dl) vào out_dir; trả thông tin cho bảng downloaded_videos."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cookies = cookie_file(platform)
    proxy = _proxy(platform)
    out_tmpl = str(out_dir / f"{platform}_%(id)s.%(ext)s")

    info: Optional[Dict[str, Any]] = None
    # 1. Ưu tiên gọi trực tiếp thư viện Python youtube_dl (ytdl-org/youtube-dl)
    try:
        import youtube_dl  # type: ignore

        ydl_opts: Dict[str, Any] = {
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "restrictfilenames": True,
            "socket_timeout": 30,
            "max_filesize": MAX_BYTES,
            "format": "bestvideo[ext=mp4][height<=1920]+bestaudio[ext=m4a]/best[ext=mp4][height<=1920]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "outtmpl": out_tmpl,
        }
        if cookies:
            ydl_opts["cookiefile"] = str(cookies)
        if proxy:
            ydl_opts["proxy"] = proxy
        with youtube_dl.YoutubeDL(ydl_opts) as ydl:
            extracted = ydl.extract_info(url, download=True)
            if isinstance(extracted, dict):
                if "entries" in extracted and extracted["entries"]:
                    extracted = extracted["entries"][0]
                info = dict(extracted)
                info["_filename"] = ydl.prepare_filename(extracted)
    except Exception as py_err:
        # 2. Dự phòng gọi binary CLI youtube-dl
        cmd = [
            _youtubedl_bin(),
            "--no-playlist",
            "--no-warnings",
            "--restrict-filenames",
            "--max-filesize",
            str(MAX_BYTES),
            "-f",
            "bestvideo[ext=mp4][height<=1920]+bestaudio[ext=m4a]/best[ext=mp4][height<=1920]/best[ext=mp4]/best",
            "--merge-output-format",
            "mp4",
            "-o",
            out_tmpl,
            "--print-json",
        ]
        if cookies:
            cmd += ["--cookies", str(cookies)]
        if proxy:
            cmd += ["--proxy", proxy]
        cmd += ["--", url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            raise RuntimeError("youtube-dl quá 10 phút") from py_err
        lines = [l for l in (r.stdout or "").splitlines() if l.startswith("{")]
        if r.returncode != 0 or not lines:
            err = (
                [l for l in (r.stderr or "").splitlines() if "ERROR" in l]
                or (r.stderr or "").splitlines()[-1:]
                or [str(py_err) or "youtube-dl lỗi"]
            )
            raise RuntimeError(err[-1].replace("ERROR: ", "")[:300]) from py_err
        info = json.loads(lines[-1])

    if not info:
        raise RuntimeError("youtube-dl không trả về metadata video")

    vid_id = str(info.get("id") or "").strip()
    raw_fn = str(info.get("filepath") or info.get("_filename") or "")
    path = Path(raw_fn) if raw_fn else out_dir / f"{platform}_{vid_id}.mp4"
    if not path.is_file():
        mp4_cand = path.with_suffix(".mp4")
        if mp4_cand.is_file():
            path = mp4_cand
        else:
            matches = sorted(out_dir.glob(f"{platform}_{vid_id}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if matches:
                path = matches[0]
    if not path.is_file():
        raise RuntimeError("youtube-dl không tạo ra file trên ổ cứng")

    if path.suffix.lower() != ".mp4":
        mp4_out = path.with_suffix(".mp4")
        remux = subprocess.run(
            [_find_cli_bin("ffmpeg") or "ffmpeg", "-y", "-i", str(path), "-c:v", "copy", "-c:a", "aac", str(mp4_out)],
            capture_output=True,
            timeout=180,
        )
        if remux.returncode == 0 and mp4_out.is_file():
            try:
                path.unlink()
            except OSError:
                pass
            path = mp4_out
        else:
            raise RuntimeError(f"File tải về từ youtube-dl không phải MP4 ({path.suffix})")

    return {
        "provider": "youtube-dl",
        "id": str(info.get("id") or path.stem),
        "title": info.get("title") or info.get("description") or path.stem,
        "description": info.get("description") or "",
        "author": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "duration": int(info.get("duration") or 0),
        "cover": info.get("thumbnail") or "",
        "path": path,
    }


def download_tikwm(url: str, platform: str, out_dir: Path) -> Dict[str, Any]:
    """Tải video TikTok bản HD không watermark qua tikwm.com API (nhanh, không dính chặn webpage)."""
    if platform != "tiktok":
        raise ValueError("tikwm chỉ hỗ trợ tiktok")
    import urllib.parse
    import urllib.request

    out_dir.mkdir(parents=True, exist_ok=True)
    api = "https://www.tikwm.com/api/?" + urllib.parse.urlencode({"url": url, "hd": 1})
    req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        payload = json.loads(r.read().decode("utf-8", errors="replace"))
    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        raise RuntimeError(f"tikwm error: {payload.get('msg') or payload.get('code')}")
    data = payload["data"]
    dl_url = str(data.get("hdplay") or data.get("play") or "").strip()
    if not dl_url:
        raise RuntimeError("tikwm không có link hdplay/play")
    vid = str(data.get("id") or int(time.time()))
    out_p = out_dir / f"{vid}.mp4"
    dl_req = urllib.request.Request(dl_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.tikwm.com/"})
    with urllib.request.urlopen(dl_req, timeout=180) as resp, open(out_p, "wb") as f:
        shutil.copyfileobj(resp, f)
    if not out_p.is_file() or out_p.stat().st_size < 50_000:
        out_p.unlink(missing_ok=True)
        raise RuntimeError("tikwm tải file quá nhỏ/rỗng")
    author = data.get("author") or {}
    return {
        "id": vid,
        "title": str(data.get("title") or "").strip(),
        "description": str(data.get("title") or "").strip(),
        "author": str(author.get("unique_id") or author.get("nickname") or ""),
        "duration": int(data.get("duration") or 0),
        "cover": str(data.get("cover") or ""),
        "path": out_p,
    }



def download_video_engine(
    url: str,
    platform: str,
    out_dir: Path,
    prefer_engine: str = "youtube-dl",
    *,
    country: str = "",
) -> Dict[str, Any]:
    """
    Tải video kết hợp youtube-dl (https://github.com/ytdl-org/youtube-dl) và yt-dlp:
    - prefer_engine='youtube-dl' hoặc 'auto': Ưu tiên youtube-dl, nếu nền tảng đổi chữ ký player thì tự động fallback sang yt-dlp.
    - prefer_engine='youtube-dl-strict': Chỉ dùng youtube-dl.
    - prefer_engine='yt-dlp': Ưu tiên yt-dlp, nếu lỗi thì fallback sang youtube-dl.
    """
    pref = (prefer_engine or "youtube-dl").strip().lower()
    if pref == "youtube-dl-strict":
        return download_youtubedl(url, platform, out_dir)
    if platform == "tiktok":
        engines = [download_tikwm, download_ytdlp, download_youtubedl]
    elif pref == "yt-dlp" or platform in ("youtube", "facebook"):
        engines = [download_ytdlp, download_youtubedl]
    else:
        engines = [download_youtubedl, download_ytdlp]

    errs: List[str] = []
    for eng_fn in engines:
        try:
            if eng_fn is download_ytdlp:
                return eng_fn(url, platform, out_dir, country=country)
            return eng_fn(url, platform, out_dir)
        except Exception as e:
            errs.append(f"{eng_fn.__name__}: {e}")
            print(f"[Downloader] {eng_fn.__name__} fallback cho {url}: {e}")
    raise RuntimeError(" | ".join(errs) or "Không thể tải video bằng youtube-dl / yt-dlp")


def scan_playlist_flat(
    target_url: str,
    platform: str = "youtube",
    limit: int = 20,
    prefer_engine: str = "auto",
) -> List[Dict[str, Any]]:
    """Quét danh sách video kênh/playlist bằng youtube-dl (ytdl-org/youtube-dl) + yt-dlp."""
    cookies = cookie_file(platform)
    proxy = _proxy(platform)
    pref = (prefer_engine or "auto").strip().lower()

    bins: List[str] = []
    if pref == "yt-dlp" or platform in ("youtube", "tiktok"):
        try:
            bins.append(_ytdlp_bin())
        except Exception:
            pass
    elif pref in ("youtube-dl", "youtube-dl-strict"):
        try:
            bins.append(_youtubedl_bin())
        except Exception:
            pass
        if pref != "youtube-dl-strict":
            try:
                bins.append(_ytdlp_bin())
            except Exception:
                pass
    else:
        for getter in (_ytdlp_bin, _youtubedl_bin):
            try:
                bins.append(getter())
            except Exception:
                pass

    for vpn_try in range(3 if platform in ("youtube", "tiktok") else 1):
        for bin_path in bins:
            try:
                cmd = [
                    bin_path,
                    "--flat-playlist",
                    "--dump-json",
                    "--no-warnings",
                    "--socket-timeout",
                    "10",
                    "--playlist-end",
                    str(max(1, limit)),
                ]
                if cookies:
                    cmd += ["--cookies", str(cookies)]
                if proxy:
                    cmd += ["--proxy", proxy]
                cmd += ["--", target_url]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=max(30, min(90, limit // 4)))
                rows: List[Dict[str, Any]] = []
                for line in (res.stdout or "").splitlines():
                    if line.startswith("{"):
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            pass
                if rows:
                    return rows
                err_l = (res.stderr or "").lower()
                if any(m in err_l for m in (
                    "does not have a shorts tab",
                    "does not have a videos tab",
                    "this channel does not exist",
                    "channel is not available",
                    "has been terminated",
                    "http error 404",
                    "404: not found",
                )):
                    return []
            except Exception as e:
                print(f"[Downloader] scan_playlist_flat ({Path(bin_path).name}) lỗi {target_url}: {e}")
        if vpn_try < 2 and platform in ("youtube", "tiktok"):
            print(f"⚠️ [Downloader] Quét kênh YouTube bị chặn ({target_url}) — Đang mở VPN để tiếp tục...", flush=True)
            proxy = _open_or_rotate_dl_vpn(force_rotate=True, bad=proxy)
            if not proxy:
                break
    return []


def _ks_photos(obj: Any, out: Optional[list] = None, depth: int = 0) -> list:
    """Các video trong JSON của /rest/v/* (profile/feed, photo detail…): dict có id + photoUrls/manifest."""
    out = [] if out is None else out
    if depth > 12:
        return out
    if isinstance(obj, dict):
        if obj.get("id") and (obj.get("photoUrls") or obj.get("manifest") or obj.get("photoUrl")):
            out.append(obj)
        for v in obj.values():
            _ks_photos(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _ks_photos(v, out, depth + 1)
    return out


def _ks_play_url(ph: Dict[str, Any]) -> str:
    for u in ph.get("photoUrls") or []:  # H.264 trước (H.265 nhiều máy không phát được)
        if isinstance(u, dict) and u.get("url"):
            return u["url"]
    if ph.get("photoUrl"):
        return ph["photoUrl"]
    for aset in ((ph.get("manifest") or {}).get("adaptationSet") or []):
        for rep in aset.get("representation") or []:
            if rep.get("url"):
                return rep["url"]
    return ""


def _ks_item(ph: Dict[str, Any], author: str = "") -> Dict[str, Any]:
    dur = int(float(ph.get("duration") or 0))
    return {"id": str(ph["id"]), "title": (ph.get("caption") or "").replace("\xa0", " ").strip()[:200],
            "duration": dur // 1000 if dur > 1000 else dur, "cover": ph.get("coverUrl") or "",
            "play_url": _ks_play_url(ph), "author": author, "url": f"https://www.kuaishou.com/short-video/{ph['id']}",
            "posted": int(float(ph.get("timestamp") or 0) / 1000)}


_KS_SCROLL = """()=>{if(!document.body)return; [...document.querySelectorAll('*')].filter(e=>e.scrollHeight>e.clientHeight+50&&
 ['auto','scroll'].includes(getComputedStyle(e).overflowY)).forEach(e=>e.scrollTop=e.scrollHeight);
 window.scrollTo(0,document.body.scrollHeight)}"""  # trang chưa dựng xong body: bỏ lượt cuộn này


def is_kuaishou_profile(url: str) -> bool:
    return detect_platform(url) == "kuaishou" and "/profile/" in urllib.parse.urlparse(url).path


def kuaishou_profile_url(url: str) -> Optional[str]:
    """Link profile Kuaishou ở mọi dạng → https://www.kuaishou.com/profile/<id>; None nếu không phải profile.

    Nhận: www.kuaishou.com/profile/<id>, link chia sẻ của app v.kuaishou.com/<mã> (302 → c.kuaishou.com/fw/user/<id>),
    và chính link fw/user. Link chia sẻ một video (fw/photo, short-video) không phải profile."""
    import requests
    url = (url or "").strip()
    if detect_platform(url) != "kuaishou":
        return None
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host == "v.kuaishou.com":
        try:
            r = requests.get(url, allow_redirects=False, timeout=20,
                             headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"})
            url = r.headers.get("location") or url
        except requests.RequestException:
            return None
    m = __import__("re").search(r"/(?:profile|fw/user)/([0-9A-Za-z_-]{3,40})", urllib.parse.urlparse(url).path)
    return f"https://www.kuaishou.com/profile/{m.group(1)}" if m else None


FIRST_LOAD_TICKS = 40  # × 1,5 s: chờ danh sách video của profile tải lần đầu


async def _ks_capture(url: str, want: int, target: str = "") -> Dict[str, Any]:
    """Mở link trong Chrome Kuaishou, để trang tự gọi /rest/v/* (có chữ ký), cuộn tới khi đủ `want` video."""
    import asyncio
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(KUAISHOU_CDP)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"Chrome Kuaishou chưa mở ({KUAISHOU_CDP}): {e}")
        page = await browser.contexts[0].new_page()
        photos: Dict[str, Dict[str, Any]] = {}
        state = {"end": False, "author": "", "rest": 0}

        async def on_response(r):
            if not ("/rest/v/" in r.url or "/graphql" in r.url) or "/log/" in r.url:
                return
            try:
                data = await r.json()
            except Exception:  # noqa: BLE001
                return
            state["rest"] += 1
            if isinstance(data, dict) and "feeds" in data and str(data.get("pcursor")) == "no_more":
                state["end"] = True
            for f in (data.get("feeds") or []) if isinstance(data, dict) else []:
                if isinstance(f, dict) and (f.get("author") or {}).get("name"):
                    state["author"] = f["author"]["name"]
            for ph in _ks_photos(data):
                photos.setdefault(str(ph["id"]), ph)
        page.on("response", lambda r: asyncio.ensure_future(on_response(r)))
        try:
            try:
                await page.goto(url, wait_until="commit", timeout=45000)
            except Exception as e:  # noqa: BLE001 — trang tự chuyển hướng hay làm goto báo ERR_ABORTED
                print(f"[Kuaishou] goto {url}: {e}", flush=True)
            idle = 0
            for _ in range(80):
                await page.wait_for_timeout(1500)
                before = len(photos)
                if target:  # một video: chờ tới khi có đúng video đó (không cuộn)
                    for ph in _ks_photos(await page.evaluate("window.__APOLLO_STATE__ || null")):
                        photos.setdefault(str(ph["id"]), ph)
                    if target in photos or _ > 28:  # ~45 s rồi bỏ: trang video lẻ của Kuaishou có lúc tải mãi từ VPS
                        break
                    continue
                if len(photos) >= want or state["end"]:
                    break
                try:
                    await page.evaluate(_KS_SCROLL)  # profile cuộn trong DIV.wb-content, không phải window
                except Exception as e:  # noqa: BLE001 — trang đang chuyển hướng/dựng lại: thử lượt sau
                    print(f"[Kuaishou] cuộn: {str(e)[:120]}", flush=True)
                # 06/10: profile tải chậm (danh sách video về sau > 12 s) bị bỏ cuộc trước khi có video nào → "không có video".
                # Chỉ đếm "không có video mới" sau khi đã có video; lần tải đầu chờ tối đa FIRST_LOAD_TICKS (~60 s).
                if photos:
                    idle = idle + 1 if len(photos) == before else 0
                    if idle >= 8:  # ~12 s không có video mới
                        break
                elif _ >= FIRST_LOAD_TICKS:
                    break
            # trang một video: video đó nằm trong __APOLLO_STATE__ (SSR); graphql sau đó chỉ là video gợi ý
            for ph in _ks_photos(await page.evaluate("window.__APOLLO_STATE__ || null")):
                photos.setdefault(str(ph["id"]), ph)
            m = __import__("re").search(r"/short-video/([0-9A-Za-z_-]+)", page.url)
            if m and m.group(1) not in photos:
                src = await page.evaluate("[...document.querySelectorAll('video')].map(v=>v.currentSrc||v.src).filter(s=>s.startsWith('http'))")
                if src:
                    photos[m.group(1)] = {"id": m.group(1), "photoUrl": src[0],
                                          "caption": (await page.title()).replace(" - 快手", "")}
            if not photos and ("passport" in page.url or "login" in page.url):
                raise RuntimeError("Kuaishou đòi đăng nhập: quét QR lại trong Chrome Kuaishou (noVNC)")
            return {"photos": list(photos.values()), "author": state["author"], "page": page.url}
        finally:
            await page.close()


def kuaishou_ready() -> bool:
    import urllib.request
    try:
        urllib.request.urlopen(f"{KUAISHOU_CDP}/json/version", timeout=2).read()
        return True
    except Exception:  # noqa: BLE001
        return False


def _run(coro):
    import asyncio
    with _kuaishou_lock:
        return asyncio.run(coro)


def resolve_kuaishou(url: str) -> Dict[str, Any]:
    """Một video Kuaishou → {play_url, title, …}."""
    m = __import__("re").search(r"/(?:short-video|photo|fw/photo)/([0-9A-Za-z_-]+)", url)
    got = _run(_ks_capture(url, 1, m.group(1) if m else ""))
    if not m:  # link rút gọn v.kuaishou.com: mã video nằm ở trang đích
        m = __import__("re").search(r"/(?:short-video|photo|fw/photo)/([0-9A-Za-z_-]+)", got["page"])
    pid = m.group(1) if m else ""
    photos = got["photos"]
    ph = next((x for x in photos if str(x["id"]) == pid), None if pid else (photos[0] if photos else None))
    if not ph or not _ks_play_url(ph):
        raise RuntimeError("Kuaishou tải trang video chậm hoặc video không còn: thử lại, hoặc dán link profile của kênh")
    return _ks_item(ph, got["author"])


def kuaishou_profile(url: str, limit: int = 20) -> list:
    """Profile Kuaishou → tối đa `limit` video mới nhất [{url, play_url, title, …}]."""
    got = _run(_ks_capture(url, limit))
    items = [_ks_item(ph, got["author"]) for ph in got["photos"]]
    items = [i for i in items if i["play_url"]][:limit]
    if not items:
        raise RuntimeError("Profile Kuaishou không có video nào tải được (chưa đăng nhập, hoặc profile riêng tư)")
    return items
