"""Render trên máy Xeon cho VPS (docs/PLAN_xeon_render_worker.md).

Xeon: python -m bkt_web.xeon_render serve
  Nhận POST /render {url, topic_group, country, title, seed, min_total, channel_id}, tự tải nguồn (mạng nhà, bị chặn mới
  mở VPN tải), gọi make_transformed (Gemini trên Xeon + QSV), trả MP4. Xeon không đụng acc TikTok nào.
  Xeon mở reverse tunnel `ssh -N -R 127.0.0.1:18790:127.0.0.1:8790 <vps>` nên VPS gọi được tới Xeon.
VPS: remote_render(...) khi đặt TOKMATRIX_XEON_RENDER_URL (vd http://127.0.0.1:18790); lỗi → None, caller dùng luồng cũ.
Cả hai phía cùng TOKMATRIX_XEON_TOKEN (header X-Xeon-Token).
"""
from __future__ import annotations

import base64
import errno
import hmac
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

PORT = int(os.environ.get("TOKMATRIX_XEON_PORT", "8790") or 8790)
TIMEOUT_S = 1800
BUSY_RETRY_S = 20
REDROID_LOCK_DIR = Path(os.environ.get("TOKMATRIX_REDROID_LOCK_DIR", "D:/redroid_manager/logs"))
REDROID_DIR = Path(os.environ.get("TOKMATRIX_REDROID_DIR", "D:/redroid_manager"))
_ACTIVE = 0
_ACTIVE_LOCK = threading.Lock()
_REDROID_UPLOAD_LOCK = threading.Lock()


def active_redroid_phones() -> int:
    """Đếm số máy ảo Android đang chạy nuôi (qua file warmup_<name>.lock, bỏ qua _auto_batch)."""
    try:
        if not REDROID_LOCK_DIR.is_dir():
            return 0
        locks = list(REDROID_LOCK_DIR.glob("warmup_*.lock"))
    except OSError:
        return 0
    now = time.time()
    n = 0
    for lf in locks:
        if lf.name.startswith("warmup__"):
            continue
        try:
            if now - float(json.loads(lf.read_text(encoding="utf-8")).get("ts", 0)) < 5400:
                n += 1
        except Exception:
            pass
    return n


def current_slots(hour: Optional[int] = None) -> int:
    """Số video render cùng lúc: TOKMATRIX_XEON_SLOTS; trong khung TOKMATRIX_XEON_NIGHT="19-8:5" (giờ máy Xeon,
    khung qua nửa đêm được) thì dùng số đêm; tự nhường 1–2 slot khi có máy ảo Android đang bật nuôi."""
    base = int(os.environ.get("TOKMATRIX_XEON_SLOTS", "2") or 2)
    spec = os.environ.get("TOKMATRIX_XEON_NIGHT", "").strip()
    limit = base
    if spec:
        try:
            hours, night = spec.split(":")
            start, end = (int(x) for x in hours.split("-"))
            night_n = int(night)
            h = time.localtime().tm_hour if hour is None else hour
            in_night = start <= h < end if start < end else (h >= start or h < end)
            limit = night_n if in_night else base
        except ValueError:
            limit = base  # cấu hình hỏng: giữ số ban ngày, không dừng render
    phones = active_redroid_phones()
    yield_slots = 2 if phones >= 3 else (1 if phones >= 1 else 0)
    return max(1, limit - yield_slots)


def _try_take_slot() -> bool:
    global _ACTIVE
    with _ACTIVE_LOCK:
        if _ACTIVE >= current_slots():
            return False
        _ACTIVE += 1
        return True


def _free_slot() -> None:
    global _ACTIVE
    with _ACTIVE_LOCK:
        _ACTIVE -= 1


def _token() -> str:
    return os.environ.get("TOKMATRIX_XEON_TOKEN", "").strip()


def xeon_disabled() -> bool:
    return os.environ.get("TOKMATRIX_XEON_DISABLED", "").strip().lower() in ("1", "true", "yes")


def _source_subs(url: str, lang: str, work: Path) -> str:
    """Phụ đề nguồn (thủ công hoặc tự động bản gốc) qua mạng nhà; không có / bị chặn → "" (vẫn dựng, chỉ thiếu lời gốc)."""
    import subprocess
    from bkt_web import multi_downloader, transform_script
    d = work / "subs"
    try:
        subprocess.run([multi_downloader._ytdlp_bin(), "--skip-download", "--no-playlist", "--no-warnings",
                        "--write-subs", "--write-auto-subs", "--sub-format", "vtt", "--sub-langs", f"{lang}.*,.*-orig",
                        "-o", str(d / "s.%(ext)s"), "--", url], capture_output=True, timeout=300)
        files = sorted(d.glob("*.vtt"), key=lambda f: ("-orig" not in f.name, f.name))  # ưu tiên bản gốc
        return transform_script.read_vtt(str(files[0])) if files else ""
    except Exception as e:  # noqa: BLE001 — phụ đề chỉ để kịch bản sát nội dung hơn
        print(f"[xeon_render] không lấy được phụ đề {url}: {e}", flush=True)
        return ""


def render_job(job: Dict[str, Any], work: Path) -> Path:
    """Tải nguồn rồi edit chuyển hoá; trả file MP4 trong work. Lỗi → exception."""
    from bkt_web import multi_downloader, transform_script
    url = str(job.get("url") or "").strip()
    platform = multi_downloader.detect_platform(url)
    if not platform:
        raise ValueError(f"link nguồn không hợp lệ: {url[:120]}")
    country = str(job.get("country") or "")
    out = work / "out.mp4"
    if os.environ.get("TOKMATRIX_RAW_UPLOAD", "").strip().lower() in ("1", "true", "yes") or job.get("raw") is True:
        dl = multi_downloader.download_video_engine(url, platform, work / "src", prefer_engine="yt-dlp", country=country)
        shutil.move(str(dl["path"]), str(out))
        return out
    min_total = float(job.get("min_total") or 0)
    if min_total >= 61:
        min_total = max(min_total, 62.0)
    if job.get("transform") is False:
        dl = multi_downloader.download_video_engine(url, platform, work / "src", prefer_engine="yt-dlp", country=country)
        src = dl["path"]
        repo = str(Path(__file__).resolve().parent.parent)
        if repo not in sys.path:
            sys.path.insert(0, repo)
        import ssmatool_win_features as wf
        dur_s = wf._probe_video_duration_sec(Path(src))
        spd = 0.90 if (dur_s and dur_s < 60.0) else 0.91
        out_dur = wf._concat_videos_to_min_duration([Path(src)], out, anti_dup_edit=True, speed_factor=spd)
        if out_dur <= 0:
            raise RuntimeError("render chia 2 khung thất bại trên Xeon")
        if min_total and out_dur < min_total:
            out.unlink(missing_ok=True)
            raise ValueError(f"video dựng {out_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
        return out
    # Công thức Forensic Breakdown cho kênh Dashcam (tự nối 2 video kèm Hook chuyển tiếp khi < 60s cho BKT)
    if str(job.get("style") or "").strip().lower() == "dashcam_forensic":
        from bkt_web import dashcam_forensic
        lang = transform_script.LANG.get(country.upper(), "de")
        with ThreadPoolExecutor(1) as ex:
            subs1 = ex.submit(_source_subs, url, lang, work / "s1")
            dl1 = multi_downloader.download_video_engine(url, platform, work / "src1", prefer_engine="yt-dlp", country=country)
            tr1 = subs1.result()
        sources = [{"path": str(dl1["path"]), "title": str(job.get("title") or dl1.get("title") or ""), "transcript": tr1}]
        _, _, d1 = dashcam_forensic.probe_video(str(dl1["path"]))
        extra_urls = [str(u).strip() for u in (job.get("extra_urls") or []) if str(u).strip()]
        extra_titles = [str(t) for t in (job.get("extra_titles") or [])]
        # Video đơn < 55s mà kênh yêu cầu >= 60s -> tải thêm clip 2 để nối kèm hook chuyển tiếp
        if min_total >= 60.0 and d1 < 55.0 and extra_urls:
            for idx_e, u2 in enumerate(extra_urls):
                p2 = multi_downloader.detect_platform(u2)
                if not p2:
                    continue
                try:
                    with ThreadPoolExecutor(1) as ex2:
                        subs2 = ex2.submit(_source_subs, u2, lang, work / f"s2_{idx_e}")
                        dl2 = multi_downloader.download_video_engine(u2, p2, work / f"src2_{idx_e}", prefer_engine="yt-dlp", country=country)
                        tr2 = subs2.result()
                    t2 = extra_titles[idx_e] if idx_e < len(extra_titles) else str(dl2.get("title") or "")
                    sources.append({"path": str(dl2["path"]), "title": t2, "transcript": tr2})
                    break
                except Exception as e2:  # noqa: BLE001
                    print(f"[xeon_render] không tải được clip nối {u2}: {e2}", flush=True)
        dashcam_forensic.make_forensic(
            sources, str(out), country=country or "DE",
            channel_id=int(job["channel_id"]) if job.get("channel_id") is not None else 0,
            min_total=min_total, seed=int(job.get("seed") or 1),
        )
        return out

    # Công thức 1-Minute Kitchen Card (Phương án C: nối 2 món ~63-67s, Warm Cookbook Editorial + Gemini Vision)
    if str(job.get("style") or "").strip().lower() == "cooking_card":
        from bkt_web import cooking_card
        lang = transform_script.LANG.get(country.upper(), "en")
        with ThreadPoolExecutor(1) as ex:
            subs1 = ex.submit(_source_subs, url, lang, work / "c1")
            dl1 = multi_downloader.download_video_engine(url, platform, work / "csrc1", prefer_engine="yt-dlp", country=country)
            tr1 = subs1.result()
        sources = [{
            "path": str(dl1["path"]),
            "title": str(job.get("title") or dl1.get("title") or ""),
            "description": str(dl1.get("description") or ""),
            "transcript": tr1,
        }]
        extra_urls = [str(u).strip() for u in (job.get("extra_urls") or []) if str(u).strip()]
        extra_titles = [str(t) for t in (job.get("extra_titles") or [])]
        for idx_e, u2 in enumerate(extra_urls):
            p2 = multi_downloader.detect_platform(u2)
            if not p2:
                continue
            try:
                with ThreadPoolExecutor(1) as ex2:
                    subs2 = ex2.submit(_source_subs, u2, lang, work / f"c2_{idx_e}")
                    dl2 = multi_downloader.download_video_engine(u2, p2, work / f"csrc2_{idx_e}", prefer_engine="yt-dlp", country=country)
                    tr2 = subs2.result()
                t2 = extra_titles[idx_e] if idx_e < len(extra_titles) else str(dl2.get("title") or "")
                sources.append({
                    "path": str(dl2["path"]),
                    "title": t2,
                    "description": str(dl2.get("description") or ""),
                    "transcript": tr2,
                })
                break
            except Exception as e2:  # noqa: BLE001
                print(f"[xeon_render] không tải được món 2 {u2}: {e2}", flush=True)
        cooking_card.make_cooking_card(
            sources, str(out), country=country or "GB",
            channel_id=int(job["channel_id"]) if job.get("channel_id") is not None else 0,
            min_total=max(min_total, 62.0 if len(sources) >= 2 else min_total),
            seed=int(job.get("seed") or 1),
        )
        return out

    # Công thức Police Dossier (Bodycam Tactical Monitor + 10 màu/acc, tự nối 2 vụ khi BKT >=60s)
    if str(job.get("style") or "").strip().lower() == "police_dossier":
        from bkt_web import police_dossier
        lang = transform_script.LANG.get(country.upper(), "de")
        with ThreadPoolExecutor(1) as ex:
            subs1 = ex.submit(_source_subs, url, lang, work / "p1")
            dl1 = multi_downloader.download_video_engine(url, platform, work / "psrc1", prefer_engine="yt-dlp", country=country)
            tr1 = subs1.result()
        sources = [{"path": str(dl1["path"]), "title": str(job.get("title") or dl1.get("title") or ""), "transcript": tr1}]
        _, _, d1 = police_dossier.df.probe_video(str(dl1["path"]))
        extra_urls = [str(u).strip() for u in (job.get("extra_urls") or []) if str(u).strip()]
        extra_titles = [str(t) for t in (job.get("extra_titles") or [])]
        if min_total >= 60.0 and d1 < 55.0 and extra_urls:
            for idx_e, u2 in enumerate(extra_urls):
                p2 = multi_downloader.detect_platform(u2)
                if not p2:
                    continue
                try:
                    with ThreadPoolExecutor(1) as ex2:
                        subs2 = ex2.submit(_source_subs, u2, lang, work / f"p2_{idx_e}")
                        dl2 = multi_downloader.download_video_engine(u2, p2, work / f"psrc2_{idx_e}", prefer_engine="yt-dlp", country=country)
                        tr2 = subs2.result()
                    t2 = extra_titles[idx_e] if idx_e < len(extra_titles) else str(dl2.get("title") or "")
                    sources.append({"path": str(dl2["path"]), "title": t2, "transcript": tr2})
                    break
                except Exception as e2:  # noqa: BLE001
                    print(f"[xeon_render] không tải được vụ nối {u2}: {e2}", flush=True)
        police_dossier.make_police_dossier(
            sources, str(out), country=country or "DE",
            channel_id=int(job["channel_id"]) if job.get("channel_id") is not None else 0,
            min_total=min_total, seed=int(job.get("seed") or 1),
        )
        return out

    # Công thức Doku Editorial Magazine / Auto Motorsport Telemetry / DIY Craft Studio / KBO Baseball (10 màu/acc)
    st_low = str(job.get("style") or "").strip().lower()
    if st_low in ("doku_brief", "auto_telemetry", "diy_craft", "baseball_kr"):
        lang = transform_script.LANG.get(country.upper(), "ko" if st_low == "baseball_kr" else "de")
        with ThreadPoolExecutor(1) as ex:
            subs1 = ex.submit(_source_subs, url, lang, work / "t1") if st_low != "diy_craft" else None
            dl1 = multi_downloader.download_video_engine(url, platform, work / "tsrc1", prefer_engine="yt-dlp", country=country)
            tr1 = subs1.result() if subs1 is not None else ""
        src_item = [{"path": str(dl1["path"]), "title": str(job.get("title") or dl1.get("title") or ""), "transcript": tr1}]
        cid_val = int(job["channel_id"]) if job.get("channel_id") is not None else 0
        sd_val = int(job.get("seed") or 1)
        if st_low == "doku_brief":
            from bkt_web import doku_brief
            doku_brief.make_doku_brief(src_item, str(out), country=country or "DE", topic_group=str(job.get("topic_group") or "DOKU_DE"), channel_id=cid_val, min_total=min_total, seed=sd_val)
        elif st_low == "auto_telemetry":
            from bkt_web import auto_telemetry
            auto_telemetry.make_auto_telemetry(src_item, str(out), country=country or "DE", channel_id=cid_val, min_total=min_total, seed=sd_val)
        elif st_low == "baseball_kr":
            from bkt_web import baseball_kr
            vtt_k = next(iter(sorted((work / "t1" / "subs").glob("*.vtt"), key=lambda f: ("-orig" not in f.name, f.name))), None)
            baseball_kr.make_baseball_kr(src_item, str(out), country=country or "KR", channel_id=cid_val, min_total=min_total, seed=sd_val, vtt_path=str(vtt_k) if vtt_k else None)
        else:
            from bkt_web import diy_craft
            diy_craft.make_diy_craft(src_item, str(out), country=country or "DE", channel_id=cid_val, min_total=min_total, seed=sd_val)
        return out

    # phụ đề tải song song với video (yt-dlp trên Xeon mất ~2–3 phút cho riêng phụ đề); đóng executor trước khi xoá tmp
    with ThreadPoolExecutor(1) as ex:
        subs = ex.submit(_source_subs, url, transform_script.LANG.get(country.upper(), "en"), work)
        dl = multi_downloader.download_video_engine(url, platform, work / "src", prefer_engine="yt-dlp", country=country)
        src = dl["path"]
        transcript = subs.result()
    if st_low == "vlog_pop" or transform_script.genre_for(str(job.get("topic_group") or "")) == "vlog":  # giữ lời thoại gốc, phụ đề bong bóng CJK
        from bkt_web import vlog_edit
        vtt = next(iter(sorted((work / "subs").glob("*.vtt"), key=lambda f: ("-orig" not in f.name, f.name))), None)
        vlog_edit.make(str(src), str(out), country, str(job.get("title") or ""), vtt_path=str(vtt) if vtt else None,
                       transcript=transcript, work=work / "plan", min_total=min_total,
                       channel_id=int(job["channel_id"]) if job.get("channel_id") is not None else 0)
        return out
    errors = []
    # Chỉ dựng công thức mới (ghost): lỗi thì thử lại 1 lần với seed khác, vẫn lỗi thì báo VPS bỏ video — không chia 2 khung
    for attempt in range(2):
        try:
            transform_script.make_transformed(
                str(src), str(out), str(job.get("topic_group") or ""), country, str(job.get("title") or ""),
                seed=int(job.get("seed") or 1) + attempt * 7919, min_total=float(job.get("min_total") or 0),
                channel_id=int(job["channel_id"]) if job.get("channel_id") is not None else None,
                transcript=transcript, extend_s=(5, 10), layout="ghost", author=str(dl.get("author") or ""))
            return out
        except Exception as e:  # noqa: BLE001
            errors.append(str(e)[:200])
            out.unlink(missing_ok=True)
    raise RuntimeError("edit chuyển hoá lỗi 2 lần: " + " | ".join(errors))


def find_redroid_phone(channel_id: int, username: str = "") -> Optional[str]:
    """Tìm tên container Redroid gắn với kênh trong /var/lib/redroid_phones/phones.json."""
    raw = ""
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["wsl.exe", "-d", "Ubuntu", "-u", "root", "--", "cat", "/var/lib/redroid_phones/phones.json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
            )
            if proc.returncode == 0:
                raw = proc.stdout
        except (OSError, subprocess.SubprocessError):
            return None
    else:
        p_json = Path("/var/lib/redroid_phones/phones.json")
        if p_json.is_file():
            raw = p_json.read_text(encoding="utf-8", errors="replace")
    if not raw.strip():
        return None
    try:
        items = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(items, list):
        return None
    uname = username.lstrip("@").strip().lower()
    cid_pat = re.compile(rf"(?<!\d)#{int(channel_id)}(?!\d)")
    for item in items:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        if int(item.get("channel_id") or 0) == int(channel_id):
            return str(item["name"])
        label = f"{item.get('account_label') or ''} {item.get('note') or ''} {item.get('username') or ''}"
        if cid_pat.search(label):
            return str(item["name"])
        if uname and f"@{uname}" in label.lower():
            return str(item["name"])
    return None


def _run_redroid_upload(channel_id: int, mp4_path: Path, txt_path: Path, phone: str, job_id: str) -> Dict[str, Any]:
    """Chạy đăng ngay 1 video trên máy Redroid qua kr_upload_sched.upload_one_item (không đụng upload_queue.json)."""
    with _REDROID_UPLOAD_LOCK:
        upload_tmp = REDROID_DIR / "upload_tmp"
        upload_tmp.mkdir(parents=True, exist_ok=True)
        job_json = upload_tmp / f"{job_id}.json"
        payload = {
            "id": job_id,
            "phone": phone,
            "channel_id": int(channel_id),
            "mp4": str(mp4_path),
            "txt": str(txt_path),
            "filename": mp4_path.name,
            "drive_remote": "",
            "due_str": "now",
        }
        job_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        runner = (
            "import json, sys; from pathlib import Path; "
            "import kr_upload_sched as k; "
            "it = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')); "
            "print(json.dumps({'ran': k.upload_one_item(it)}, ensure_ascii=False))"
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", runner, str(job_json)],
                cwd=str(REDROID_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
            )
        finally:
            job_json.unlink(missing_ok=True)
        parsed: Dict[str, Any] = {}
        for ln in reversed((proc.stdout or "").splitlines()):
            s = ln.strip()
            if s.startswith("{"):
                try:
                    parsed = json.loads(s)
                    break
                except ValueError:
                    pass
        ran = parsed.get("ran") if isinstance(parsed, dict) else None
        if proc.returncode != 0 or not isinstance(ran, dict):
            detail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"kr_upload_sched lỗi (exit={proc.returncode}): {detail or 'không có kết quả'}")
        return {
            "ok": True,
            "phone": phone,
            "job_id": job_id,
            "status": str(ran.get("status") or ""),
            "verify_result": str(ran.get("verify_result") or ""),
            "error": str(ran.get("error") or ""),
            "posted_at": int(ran.get("posted_at") or 0),
            "post_uncertain": bool(ran.get("post_uncertain")),
        }


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[xeon_render] {self.address_string()} {fmt % args}", flush=True)

    def _fail(self, code: int, msg: str):
        body = json.dumps({"ok": False, "error": msg}, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":  # kèm cấu hình tiến trình đang dùng thật (biến môi trường lúc khởi động)
            pia_dir = Path(__file__).resolve().parent / "vpn_configs" / "PIALive"
            pia_n = len(list(pia_dir.glob("*.conf"))) if pia_dir.is_dir() else 0
            return self._ok_json({"ok": True, "slots": current_slots(), "active": _ACTIVE,
                                  "redroid_active": active_redroid_phones(),
                                  "raw_upload": os.environ.get("TOKMATRIX_RAW_UPLOAD", "").strip().lower() in ("1", "true", "yes"),
                                  "pia_confs": pia_n,
                                  "night": os.environ.get("TOKMATRIX_XEON_NIGHT", ""),
                                  "dl_vpn": os.environ.get("TOKMATRIX_DL_VPN_COUNTRIES", ""),
                                  "gemini_daily": os.environ.get("TOKMATRIX_GEMINI_WEB_DAILY", "150"),
                                  "encoder": os.environ.get("TOKMATRIX_RENDER_ENCODER", "x264")})
        self._fail(404, "not found")

    def _ok_json(self, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        tok = _token()
        if not tok or not hmac.compare_digest(self.headers.get("X-Xeon-Token", ""), tok):
            return self._fail(401, "sai token")
        if self.path == "/redroid-upload":
            return self._redroid_upload()
        if self.path != "/render":
            return self._fail(404, "not found")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return self._fail(400, "Thiếu JSON")
            if n > 65536:
                return self._fail(413, "JSON quá lớn")
            job = json.loads(self.rfile.read(n))
        except (ValueError, json.JSONDecodeError):
            return self._fail(400, "JSON hỏng")
        if not isinstance(job, dict):
            return self._fail(400, "JSON phải là object")
        tag = f"ch{job.get('channel_id')} {job.get('country')} {job.get('topic_group')} {job.get('url')}"
        # đủ việc thì trả "bận" ngay: VPS tự dựng video này song song, không xếp hàng chờ Xeon (Xeon giữ mát)
        if not _try_take_slot():  # giờ đêm hạ số luồng: video đang chạy vẫn làm xong, chỉ không nhận thêm
            print(f"[xeon_render] {time.strftime('%H:%M:%S')} BẬN ({_ACTIVE}/{current_slots()}) {tag}", flush=True)
            return self._fail(503, "Xeon đang đủ việc")
        try:
            self._render(job, tag)
        finally:
            _free_slot()

    def _redroid_upload(self):
        try:
            channel_id = int(self.headers.get("X-Channel-Id") or 0)
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._fail(400, "Header X-Channel-Id hoặc Content-Length không hợp lệ")
        if channel_id <= 0 or n <= 0 or n > 2 * 1024 * 1024 * 1024:
            return self._fail(400, "Thiếu channel_id hoặc kích thước video không hợp lệ")
        username = (self.headers.get("X-Username") or "").strip()
        phone = find_redroid_phone(channel_id, username)
        if not phone:
            return self._fail(404, f"Không tìm thấy máy Redroid cho kênh #{channel_id}")
        job_id = re.sub(r"[^A-Za-z0-9_-]", "", self.headers.get("X-Job-Id") or "")[:40] or f"tg_{int(time.time())}"
        cap_b64 = (self.headers.get("X-Caption-B64") or "").strip()
        try:
            caption = base64.b64decode(cap_b64.encode("ascii")).decode("utf-8") if cap_b64 else ""
        except Exception:
            caption = ""
        raw_name = Path(self.headers.get("X-Filename") or f"{job_id}.mp4").name
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", raw_name) or f"{job_id}.mp4"
        if not safe_name.lower().endswith(".mp4"):
            safe_name = f"{Path(safe_name).stem}.mp4"
        upload_tmp = REDROID_DIR / "upload_tmp"
        upload_tmp.mkdir(parents=True, exist_ok=True)
        part_path = upload_tmp / f"{safe_name}.part"
        mp4_path = upload_tmp / safe_name
        txt_path = mp4_path.with_suffix(".txt")
        try:
            remaining = n
            with open(part_path, "wb") as out_f:
                while remaining > 0:
                    chunk = self.rfile.read(min(256 * 1024, remaining))
                    if not chunk:
                        raise ValueError("Dữ liệu video gửi lên bị ngắt giữa chừng")
                    out_f.write(chunk)
                    remaining -= len(chunk)
            part_path.replace(mp4_path)
            txt_path.write_text(caption, encoding="utf-8")
            print(f"[xeon_render] {time.strftime('%H:%M:%S')} REDROID UPLOAD ch{channel_id} -> {phone} ({mp4_path.name})", flush=True)
            res = _run_redroid_upload(channel_id, mp4_path, txt_path, phone, job_id)
            return self._ok_json(res)
        except Exception as exc:  # noqa: BLE001
            part_path.unlink(missing_ok=True)
            mp4_path.unlink(missing_ok=True)
            txt_path.unlink(missing_ok=True)
            print(f"[xeon_render] {time.strftime('%H:%M:%S')} REDROID LỖI ch{channel_id}: {exc}", flush=True)
            return self._fail(500, str(exc)[:500])

    def _render(self, job, tag):
        print(f"[xeon_render] {time.strftime('%H:%M:%S')} NHẬN {tag}", flush=True)
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix="xeon_") as tmp:
            try:
                out = render_job(job, Path(tmp))
            except Exception as e:  # noqa: BLE001 — lỗi gì cũng trả về để VPS dùng luồng dự phòng
                print(f"[xeon_render] {time.strftime('%H:%M:%S')} LỖI sau {time.time() - t0:.0f}s {tag}: {e}", flush=True)
                return self._fail(500, str(e)[:500])
            print(f"[xeon_render] {time.strftime('%H:%M:%S')} XONG {time.time() - t0:.0f}s "
                  f"{out.stat().st_size // 1048576} MB {tag}", flush=True)
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(out.stat().st_size))
            self.end_headers()
            with open(out, "rb") as f:
                shutil.copyfileobj(f, self.wfile)


def serve() -> None:
    if not _token():
        sys.exit("Thiếu TOKMATRIX_XEON_TOKEN")
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # vpn_manager (VPN tải) import thẳng db_utils, security
    if sys.platform == "win32":  # Below Normal: ffmpeg/yt-dlp con thừa hưởng, Windows + Chrome Gemini vẫn mượt khi render
        import ctypes
        import subprocess
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
        # Dọn wireproxy.exe mồ côi từ lần chạy trước bị tắt ngang kẻo chiếm hết trần 10 thiết bị NordVPN
        subprocess.run(["taskkill", "/F", "/IM", "wireproxy.exe"], capture_output=True)
    # lúc khởi động chưa có việc nào: dọn thư mục tạm của lần chạy trước bị tắt ngang (nếu không, đếm "đang render" sai)
    for old in Path(tempfile.gettempdir()).glob("xeon_*"):
        shutil.rmtree(old, ignore_errors=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)  # chỉ nghe localhost: VPS tới qua reverse tunnel
    print(f"[xeon_render] nghe 127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()


def remote_render(url: str, topic_group: str, country: str, title: str, seed: int, min_total: float,
                  out_path: Path, channel_id: Optional[int] = None, transform: bool = True,
                  style: str = "", extra_urls: Optional[list] = None, extra_titles: Optional[list] = None, luma_hdr_k: Optional[float] = None, max_duration_s: float = 0.0) -> Optional[Path]:
    """Gọi Xeon render một video (transform=False: chỉ chia 2 khung). Trả out_path khi thành công; chưa cấu hình /
    Xeon tắt / lỗi → None."""
    if xeon_disabled():
        return None
    base = os.environ.get("TOKMATRIX_XEON_RENDER_URL", "").strip().rstrip("/")
    if not base or not _token():
        return None
    job: Dict[str, Any] = {
        "url": url, "topic_group": topic_group, "country": country, "title": title, "seed": seed,
        "min_total": min_total, "channel_id": channel_id, "transform": transform,
    }
    if style:
        job["style"] = style
    if extra_urls:
        job["extra_urls"] = list(extra_urls)
    if extra_titles:
        job["extra_titles"] = list(extra_titles)
    if luma_hdr_k is not None:
        job["luma_hdr_k"] = float(luma_hdr_k)
    if max_duration_s and max_duration_s > 0:
        job["max_duration_s"] = float(max_duration_s)
    req = urllib.request.Request(f"{base}/render", data=json.dumps(job).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "X-Xeon-Token": _token()})
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    part = Path(f"{out_path}.part")
    # Xeon đủ việc (503): chờ tới lượt thay vì VPS tự dựng (VPS tải YouTube hay bị chặn). 0 = không chờ.
    wait_until = time.time() + float(os.environ.get("TOKMATRIX_XEON_WAIT_BUSY_S", "0") or 0)
    try:
        while True:
            try:
                r = urllib.request.urlopen(req, timeout=TIMEOUT_S)
                break
            except urllib.error.HTTPError as e:
                if e.code != 503 or time.time() >= wait_until:
                    raise
                time.sleep(BUSY_RETRY_S)
        with r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        expected = r.headers.get("Content-Length")
        if expected is not None and part.stat().st_size != int(expected):
            raise ValueError("file tải chưa đủ Content-Length")
        if part.stat().st_size < 50_000:  # file hỏng/rỗng thì không dùng
            raise ValueError(f"file quá nhỏ ({part.stat().st_size} B)")
        part.replace(out_path)
        return out_path
    except Exception as e:  # noqa: BLE001 — Xeon lỗi thì VPS tự dựng
        detail = ""
        if hasattr(e, "read"):
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
        print(f"[xeon_render] Xeon không render được {url}: {e} {detail}", flush=True)
        part.unlink(missing_ok=True)
        return None


def remote_redroid_upload(
    channel_id: int,
    video_path: Path,
    caption: str = "",
    username: str = "",
    uid: str = "",
) -> Dict[str, Any]:
    """Only a failed explicit connect proves no upload request was sent."""
    if xeon_disabled():
        return {
            "ok": False,
            "status": "DISABLED",
            "safe_to_fallback": True,
            "post_uncertain": False,
            "error": "TOKMATRIX_XEON_DISABLED=1",
        }
    base = os.environ.get("TOKMATRIX_XEON_RENDER_URL", "").strip().rstrip("/")
    tok = _token()
    if not base or not tok:
        return {"ok": False, "status": "CONFIG_ERROR", "safe_to_fallback": False, "error": "Thiếu cấu hình Xeon URL/token"}
    vp = Path(video_path)
    if not vp.is_file():
        return {"ok": False, "status": "CONFIG_ERROR", "safe_to_fallback": False, "error": "Không tìm thấy MP4"}
    try:
        parsed = urllib.parse.urlsplit(base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Xeon URL không hợp lệ")
        req_path = f"{parsed.path.rstrip('/')}/redroid-upload"
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(parsed.netloc, timeout=5)
    except (ValueError, http.client.InvalidURL) as exc:
        return {"ok": False, "status": "CONFIG_ERROR", "safe_to_fallback": False, "error": str(exc)}
    job_id = f"tg_ch{int(channel_id)}_{uid or int(time.time())}"
    cap_b64 = base64.b64encode((caption or "").encode("utf-8")).decode("ascii")
    headers = {
        "X-Xeon-Token": tok,
        "Content-Type": "video/mp4",
        "Content-Length": str(vp.stat().st_size),
        "X-Channel-Id": str(int(channel_id)),
        "X-Username": username or "",
        "X-Caption-B64": cap_b64,
        "X-Filename": vp.name,
        "X-Job-Id": job_id,
    }
    request_started = False
    try:
        conn.connect()
        conn.sock.settimeout(900)
        request_started = True  # Headers may reach Xeon from this point; never fail over after this.
        conn.putrequest("POST", req_path)
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders()
        with open(vp, "rb") as f:
            while True:
                chunk = f.read(256 * 1024)
                if not chunk:
                    break
                conn.send(chunk)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if resp.status >= 400:
            return {"ok": False, "status_code": resp.status, "safe_to_fallback": False, "error": str(data.get("error") or f"HTTP {resp.status}")}
        data["safe_to_fallback"] = False
        if not data.get("status"):
            data.update(ok=False, post_uncertain=True, error="Xeon trả kết quả chưa xác định")
        return data
    except (OSError, http.client.HTTPException) as exc:
        print(f"[xeon_render] Xeon Redroid upload lỗi ch{channel_id}: {exc}", flush=True)
        unavailable = isinstance(exc, (ConnectionRefusedError, TimeoutError)) or getattr(exc, "errno", None) in (
            errno.ECONNREFUSED, errno.ETIMEDOUT, errno.ENETUNREACH, errno.EHOSTUNREACH,
        )
        safe = not request_started and unavailable
        return {"ok": False, "status": "UNAVAILABLE" if safe else "NEEDS_CHECK",
                "safe_to_fallback": safe, "post_uncertain": request_started, "error": str(exc)}
    finally:
        conn.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve()
    else:
        print(__doc__)
