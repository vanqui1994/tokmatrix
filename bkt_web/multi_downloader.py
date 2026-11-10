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
    "instagram": {"label": "Instagram", "hosts": ["instagram.com"]},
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
NEEDS_TUNNEL = {"youtube"}
KUAISHOU_CDP = os.environ.get("TOKMATRIX_KUAISHOU_CDP", "http://127.0.0.1:9340")
_kuaishou_lock = threading.Lock()  # một tab Kuaishou một lúc: tránh bị coi là bot

_tunnel_lock = threading.Lock()
_tunnel: Dict[str, Optional[str]] = {"url": None, "conf": None}
_bad_dl_confs: set = set()


def _open_or_rotate_dl_vpn(force_rotate: bool = False, bad: Optional[str] = None) -> Optional[str]:
    """Mở hoặc xoay sang 1 tunnel WireGuard VPN mới khi tải/quét YouTube bị chặn IP (hoạt động trên cả Mac & VPS).
    Mỗi lần xoay sang nước khác. bad = proxy vừa lỗi: luồng khác đã xoay rồi thì dùng luôn tunnel mới, không tắt nó."""
    if os.environ.get("TOKMATRIX_DL_PROXY") == "0":  # tải thẳng: không mở VPN tải, mỗi lần xoay tốn suất NordVPN (max 10)
        return None
    with _tunnel_lock:
        if _tunnel.get("url") and (not force_rotate or (bad and _tunnel["url"] != bad)):
            return _tunnel["url"]
        last_cc = str(_tunnel.get("conf") or "").split("/", 1)[0]
        try:
            from bkt_web import vpn_manager
        except ImportError:
            import vpn_manager
        dl_key = f"downloader_{os.getpid()}"
        if force_rotate:
            if _tunnel.get("conf"):
                _bad_dl_confs.add(_tunnel["conf"])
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
            rel = str(c.relative_to(base))
            # KR có trần tunnel riêng (TOKMATRIX_MAX_KR_TUNNELS) dành cho kênh KR đăng bài
            if rel not in used and rel not in _bad_dl_confs and not rel.startswith("NordVPN_South_Korea"):
                by_cc.setdefault(rel.split("/", 1)[0], []).append(c)
        countries = sorted(by_cc)
        if countries:
            i = countries.index(last_cc) + 1 if last_cc in countries else random.randrange(len(countries))
            countries = countries[i:] + countries[:i]
        free = [random.choice(by_cc[cc]) for cc in countries]  # mỗi nước một server ngẫu nhiên
        for conf in free[:6]:
            rel = str(conf.relative_to(base))
            try:
                t_info = vpn_manager.start_verified_wireguard_proxy(dl_key, rel)
                _tunnel["url"] = t_info["socks5_url"]
                _tunnel["conf"] = rel
                print(f"🛡️ [Downloader VPN] Đã mở VPN {rel} ({_tunnel['url']}) để tải YouTube!", flush=True)
                return _tunnel["url"]
            except Exception as e:  # noqa: BLE001
                _bad_dl_confs.add(rel)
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
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which(name)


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
        return None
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


def download_ytdlp(url: str, platform: str, out_dir: Path) -> Dict[str, Any]:
    """Tải một video bằng yt-dlp vào out_dir; trả thông tin cho bảng downloaded_videos. Lỗi → RuntimeError."""
    out_dir.mkdir(parents=True, exist_ok=True)
    has_ff = _has_working_ffmpeg()
    fmt = (
        "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][language=ko]/"
        "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8][format_note*=original]/"
        "bv*[protocol*=m3u8][vcodec^=avc1][height>=1080][height<=1920]+ba[protocol*=m3u8]/"
        "bv*[vcodec^=avc1][height>=1080][height<=1920]+ba[ext=m4a]/"
        "bv*[ext=mp4][height<=1920]+ba[ext=m4a]/b[ext=mp4][height<=1920]/bv*[height<=1920]+ba/b"
        if has_ff
        else "b[ext=mp4][height<=1920]/b[ext=mp4]/18/b"
    )
    base_cmd = [_ytdlp_bin(), "--no-playlist", "--no-progress", "--no-warnings", "--restrict-filenames",
                "--force-overwrites", "--max-filesize", str(MAX_BYTES), "--concurrent-fragments", "8",
                "--extractor-args", "youtube:player_client=default",
                "-f", fmt,
                "-o", str(out_dir / f"{platform}_%(id).80s.%(ext)s"),
                "--print", "after_move:%()j", "--no-simulate"]
    if has_ff:
        base_cmd += ["--merge-output-format", "mp4", "--remux-video", "mp4"]
    cookies = cookie_file(platform)
    if cookies:
        base_cmd += ["--cookies", str(cookies)]
    proxy = _proxy(platform)
    r = None
    lines: List[str] = []
    tries = 4 if platform == "youtube" else 1  # mỗi lần thử lại một nước VPN khác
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
        if re.search(r"not available|Private video|been removed|copyright|members-only|confirm your age", r.stderr or "", re.I):
            break  # lỗi của video, đổi VPN không cứu được
        if attempt < tries - 1:
            print(f"⚠️ [Downloader] Tải YouTube lỗi/chặn IP ({url}) — Đổi VPN nước khác (lần {attempt + 1})...", flush=True)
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
    return {
        "provider": "yt-dlp",
        "id": str(info.get("id") or path.stem),
        "title": info.get("title") or info.get("description") or path.stem,
        "author": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "duration": int(info.get("duration") or 0),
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
            ["ffmpeg", "-y", "-i", str(path), "-c:v", "copy", "-c:a", "aac", str(mp4_out)],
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
        "author": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "duration": int(info.get("duration") or 0),
        "cover": info.get("thumbnail") or "",
        "path": path,
    }


def download_video_engine(
    url: str,
    platform: str,
    out_dir: Path,
    prefer_engine: str = "youtube-dl",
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
    if pref == "yt-dlp" or platform == "youtube":
        engines = [download_ytdlp, download_youtubedl]
    else:
        engines = [download_youtubedl, download_ytdlp]

    errs: List[str] = []
    for eng_fn in engines:
        try:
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
    if pref == "yt-dlp" or platform == "youtube":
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

    for vpn_try in range(3 if platform == "youtube" else 1):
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
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                rows: List[Dict[str, Any]] = []
                for line in (res.stdout or "").splitlines():
                    if line.startswith("{"):
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            pass
                if rows:
                    return rows
            except Exception as e:
                print(f"[Downloader] scan_playlist_flat ({Path(bin_path).name}) lỗi {target_url}: {e}")
        if vpn_try < 2 and platform == "youtube":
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
