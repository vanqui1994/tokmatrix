"""Nhận lệnh từ Telegram (cùng bot của notify.py) rồi chạy các chức năng kiểm tra acc & đăng video trên VPS.

    /gay <kênh>                 quét gậy tài khoản & bài viết (/api/moderation/penalties)
    /gayvideo <kênh> <video>    chi tiết gậy 1 video (getPenaltyDetails)
    /checkid <@username> [kênh] check trùng @username (TikTok + kênh trong DB)
    Gửi video (+ caption #kênh/@user hoặc chọn nút) → tải video và xếp đăng ngay vào kênh chỉ định
    <kênh> = số ID kênh (vd 209) hoặc @username của kênh

Chỉ nhận lệnh từ chat đã cấu hình ở notify (notify_telegram_chat_ids); chat lạ bị bỏ qua.
Gọi TikTok luôn qua VPN riêng của kênh (_ensure_channel_vpn), như giao diện web.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from bkt_web import notify, upload_tasks

logger = logging.getLogger("tele_commands")

OFFSET_KEY = "tg_cmd_offset"
FOLLOW_BOT_KEY = "notify.telegram_follow"
FOLLOW_OFFSET_KEY = "tg_fl_bot_offset"
POLL_S = 25
MAX_AGE_S = 600          # lệnh cũ hơn 10 phút (VPS tắt lúc nhắn) thì bỏ, không chạy bù
JOBS = threading.Semaphore(2)  # mỗi lệnh mở VPN của kênh: tối đa 2 lệnh cùng lúc
UPLOAD_JOBS = threading.Semaphore(2)
DL_JOBS = threading.Semaphore(4)
UPLOAD_DIR = Path(__file__).resolve().parent / "storage" / "tele_uploads"
DL_DIR = Path(__file__).resolve().parent / "storage" / "tele_downloads"
DL_PLATFORMS = {"youtube", "facebook", "instagram", "tiktok"}
SPLIT_PRESET_MINUTES = (1, 2, 3, 5, 10)
MIN_SPLIT_MINUTES = 0.1
MAX_SPLIT_MINUTES = 180.0
MAX_SPLIT_PARTS = 50
MAX_SPLIT_SOURCE_BYTES = 1800 * 1024 * 1024
SPLIT_MIN_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(?:p|ph|phut|phút|m|min|mins|minute|minutes)?\s*$",
    re.I,
)
PENDING_TTL_S = 24 * 3600
TG_DOWNLOAD_TIMEOUT = 300
MIN_FREE_DISK_BYTES = 500 * 1024 * 1024
VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
URL_RE = re.compile(
    r"(?:https?://[^\s<>]+|(?:^|(?<=\s))(?:(?:www|m|vt|vm|web)\.)?"
    r"(?:youtube\.com|youtu\.be|facebook\.com|fb\.watch|fb\.com|instagram\.com|instagr\.am|tiktok\.com)/[^\s<>]+)",
    re.I,
)

LINK_USER = re.compile(r"tiktok\.com/@([A-Za-z0-9._-]+)")
LINK_VIDEO = re.compile(r"tiktok\.com/@[A-Za-z0-9._-]+/(?:video|photo)/(\d{15,21})")
PAGE = 20
HIDDEN = ("THÙNG RÁC", "DIE", "HẠN CHẾ ALL 0VIEW")  # acc bỏ / chết / all 0 view: không liệt kê

HELP = (
    "<b>Lệnh TokMatrix</b>\n"
    "/acc [lọc] — danh sách acc (lọc theo nước DE/GB/KR, trạng thái hoặc tên), bấm acc để check gậy\n"
    "Dán link YouTube (Shorts/dài), Facebook, TikTok, Instagram — tự tải video 1080p (thêm <code>720p</code> để tải nhanh nhẹ hơn ~3×)\n"
    "Dán link kênh TikTok (@user) — kênh nội bộ tự check gậy; kênh ngoài hiện nút chọn 1 acc để Follow ngay\n"
    "/follow &lt;kênh&gt; &lt;link hoặc @user&gt; (hoặc /fl) — lấy 1 kênh Follow ngay kênh đích (1 tham số sẽ hiện nút chọn acc)\n"
    "/gay &lt;kênh&gt; — quét gậy tài khoản &amp; bài viết\n"
    "/gayvideo &lt;kênh&gt; &lt;video_id hoặc link&gt; — chi tiết gậy 1 video\n"
    "/checkid &lt;@username&gt; [kênh] — check trùng @username\n"
    "Gửi video — kèm caption <code>#ID</code> / <code>@username</code> / <code>/up &lt;kênh&gt; [caption]</code>, "
    "hoặc gửi video không ghi kênh để chọn nút, hoặc reply vào video với <code>#ID</code>\n"
    "&lt;kênh&gt; = ID kênh (vd 209) hoặc @username"
)

FOLLOW_HELP = (
    "<b>Bot Follow TikTok (@tok_follow_bot)</b>\n"
    "• <b>Dán thẳng</b> link kênh, link video, link rút gọn <code>vt/vm.tiktok.com</code>, hoặc <code>@username</code> → hiện nút chọn 1 acc để Follow ngay\n"
    "• <b>Gõ nhanh 1 dòng</b>: <code>209 @username</code> hoặc <code>209 https://www.tiktok.com/@username</code> → Follow thẳng không cần bấm nút\n"
    "• <b>Chia part YouTube</b>: dán <code>link YouTube</code> rồi chọn nút (1080p hoặc ⚡720p nhanh) / gõ số phút, hoặc 1 dòng <code>link YouTube 3</code> / <code>link YouTube 3 720p</code>\n"
    "• /follow &lt;kênh&gt; &lt;link hoặc @user&gt; (hoặc /fl ...)\n"
    "• /acc [lọc] — xem danh sách acc (vd <code>/acc DE</code>, <code>/acc GB</code>)\n"
    "• /logs [kênh] — xem 10 lượt Follow gần nhất"
)


def resolve_channel(arg: str) -> Optional[Dict[str, Any]]:
    """'209' / '#209' / '@user' / link kênh hoặc video TikTok → {id, username}; không thấy → None."""
    a = (arg or "").strip().lstrip("#")
    m = LINK_USER.search(a)
    if m:
        a = m.group(1)
    conn = notify._conn()
    try:
        if a.isdigit():
            row = conn.execute("SELECT id, username FROM channels WHERE id=?", (int(a),)).fetchone()
        else:
            row = conn.execute("SELECT id, username FROM channels WHERE lower(username)=lower(?) ORDER BY id DESC LIMIT 1",
                               (a.lstrip("@"),)).fetchone()
    finally:
        conn.close()
    return {"id": int(row[0]), "username": row[1] or ""} if row else None


COUNTRY = {"DE": "Germany", "GB": "United Kingdom", "KR": "South Korea", "FR": "France", "US": "United States",
           "JP": "Japan", "VN": "Vietnam", "IT": "Italy", "ES": "Spain", "NL": "Netherlands", "AT": "Austria",
           "CH": "Switzerland", "PL": "Poland", "BR": "Brazil", "MX": "Mexico", "ID": "Indonesia", "TH": "Thailand"}
SHADOW_AFTER_S = 2 * 3600
MAX_CARDS = 6


def _studio_items(cid: int) -> Dict[str, Dict[str, Any]]:
    """Video trong TikTok Studio của kênh (tối đa 90 bài mới nhất), qua VPN riêng của kênh: {item_id: item}."""
    from bkt_web import ninesnier_parity as np, tiktok_verified as tv
    ck, vpn = np._load_channel_cookie_header(cid), np._ensure_channel_vpn(cid)
    if not ck.get("ok") or not vpn.get("ok"):
        return {}
    r = tv.fetch(ck["channel"]["cookie_header"], int(vpn["socks_port"]), "videos", country=ck["channel"].get("country") or "")
    return {str(it.get("item_id")): it for it in ((r.get("data") or {}).get("item_list") or []) if it.get("item_id")}


def _channel_country(cid: int) -> str:
    conn = notify._conn()
    try:
        row = conn.execute("SELECT country FROM channels WHERE id=?", (cid,)).fetchone()
    finally:
        conn.close()
    return str((row[0] if row else "") or "").upper()


def _dup_channels(vid: str) -> int:
    """Số kênh KHÁC đã đăng cùng video nguồn (used_video_ledger)."""
    conn = notify._conn()
    try:
        row = conn.execute(
            "SELECT count(DISTINCT o.channel_id) FROM used_video_ledger l JOIN used_video_ledger o "
            "ON o.source_video_id = l.source_video_id AND o.source_video_id != '' AND o.channel_id != l.channel_id "
            "AND o.status = 'PUBLISHED' WHERE l.published_video_id = ?", (vid,)).fetchone()
    except Exception:  # noqa: BLE001 — DB chưa có bảng ledger
        return 0
    finally:
        conn.close()
    return int(row[0] or 0) if row else 0


def _n(v: Any) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return "?"


def card(ch: Dict[str, Any], vid: str, item: Optional[Dict[str, Any]], penalized: bool, country: str,
         now: Optional[float] = None) -> str:
    """Thẻ 1 video theo mẫu bot check: link + tiêu đề, tác giả + giờ đăng, cây trạng thái, số liệu."""
    it = item or {}
    user = ch.get("username") or ""
    title = notify.short(it.get("desc") or "(không đọc được tiêu đề)", 160)
    lines = [f'📹 <a href="https://www.tiktok.com/@{notify.esc(user)}/video/{vid}">{notify.esc(title)}</a>']
    ts = int(it.get("create_time") or 0)
    when = time.strftime("%d %B %Y, %H:%M:%S UTC", time.gmtime(ts)) if ts else ""
    lines += [f"👤 @{notify.esc(user)}" + (f" 📅 {when}" if when else ""), ""]
    age = (now or time.time()) - ts if ts else 0
    if not it:
        shadow = "❔ Không thấy trong Studio"
    elif it.get("in_review"):
        shadow = "⏳ Đang duyệt"
    # shortcut: shadowban = bài công khai >2h mà 0 view (TikTok không có cờ riêng); có API cờ thật thì đổi
    elif int(it.get("visibility") or 1) == 1 and age >= SHADOW_AFTER_S and int(it.get("play_count") or 0) == 0:
        shadow = "⚠️ Yes"
    else:
        shadow = "✅ No"
    dup = _dup_channels(vid)
    rows = [f"🌍 <b>Target Region:</b> {country or '?'} - {COUNTRY.get(country, country or '?')}",
            f"👻 <b>Shadow ban:</b> {shadow}",
            f"🔁 <b>Duplicate:</b> " + (f"⚠️ Yes (nguồn đã đăng ở {dup} kênh khác)" if dup else "No"),
            f"🎯 <b>FYP Eligibility:</b> " + ("❌ Not eligible (dính gậy)" if penalized else "✅ Eligible")]
    if it:
        rows.append(f"📊 👁 {_n(it.get('play_count'))} • ❤️ {_n(it.get('like_count'))} • 💬 {_n(it.get('comment_count'))}"
                    f" • 🔖 {_n(it.get('favorite_count'))} • 🔁 {_n(it.get('share_count'))}")
    lines += [("└ " if i == len(rows) - 1 else "├ ") + r for i, r in enumerate(rows)]
    return "\n".join(lines)


def _item_line(it: Any) -> str:
    if not isinstance(it, dict):
        return notify.esc(notify.short(it, 120))
    meta = it.get("post_metadata") if isinstance(it.get("post_metadata"), dict) else {}  # TikTok: {itemId, post_metadata}
    vid = it.get("itemId") or it.get("item_id") or it.get("video_id") or it.get("aweme_id") or it.get("id") or ""
    why = (it.get("reason") or it.get("policy_name") or it.get("violation_reason") or it.get("punish_reason")
           or it.get("title") or it.get("desc") or meta.get("title") or "")
    parts = (vid, meta.get("create_time"), notify.short(why, 70))
    return notify.esc(" · ".join(str(x) for x in parts if x) or notify.short(it, 160))


def cmd_gay(args: List[str]) -> str:
    from bkt_web import ninesnier_parity as np
    if not args:
        return "Cú pháp: /gay &lt;kênh&gt;"
    ch = resolve_channel(args[0])
    if not ch:
        return f"Không thấy kênh {notify.esc(args[0])}"
    r = np.scan_account_moderation_penalties(ch["id"])
    if not r.get("ok"):
        return f"❌ #{ch['id']} @{notify.esc(ch['username'])}: {notify.esc(notify.short(r.get('error'), 300))}"
    acc, posts = r.get("account_penalties") or [], r.get("posts_with_penalties") or []
    lines = [f"{'🚫' if acc or posts else '✅'} <b>#{ch['id']} @{notify.esc(r.get('username') or ch['username'])}</b>",
             f"Gậy tài khoản: <b>{len(acc)}</b> | Bài dính gậy: <b>{len(posts)}</b>",
             f"View 28 ngày: {int(r.get('views_30d') or 0):,} | IP: {notify.esc(r.get('exit_ip') or '?')}"]
    if r.get("status_code") not in (0, None):
        lines.append(f"TikTok status_code={notify.esc(r.get('status_code'))} (−1 = không đọc được API, cookie/VPN?)")
    lines += [f"• TK: {_item_line(x)}" for x in acc[:10]]
    pen_ids = {str(p.get("itemId") or p.get("item_id") or "") for p in posts if isinstance(p, dict)}
    items = _studio_items(ch["id"])
    country = _channel_country(ch["id"])
    ch = {**ch, "username": r.get("username") or ch["username"]}
    shown = list(items)[:MAX_CARDS]  # bài mới nhất trước
    for vid in shown:
        lines += ["", card(ch, vid, items[vid], vid in pen_ids, country)]
    older = [x for x in posts if isinstance(x, dict) and str(x.get("itemId") or x.get("item_id") or "") not in shown]
    if older:
        lines += ["", f"<b>Bài dính gậy cũ hơn ({len(older)}):</b>"] + [f"• {_item_line(x)}" for x in older[:10]]
    if posts:
        lines.append(f"Chi tiết 1 bài: /gayvideo {ch['id']} &lt;video_id&gt;")
    return "\n".join(lines)


def cmd_gayvideo(args: List[str]) -> str:
    from bkt_web import ninesnier_parity as np
    m = re.search(r"\d{15,21}", " ".join(args[1:]))
    if len(args) < 2 or not m:
        return "Cú pháp: /gayvideo &lt;kênh&gt; &lt;video_id hoặc link&gt;"
    ch = resolve_channel(args[0])
    if not ch:
        return f"Không thấy kênh {notify.esc(args[0])}"
    vid = m.group(0)
    r = np.get_tiktok_violation_detail(ch["id"], vid)
    if not r.get("ok"):
        return f"❌ #{ch['id']}: {notify.esc(notify.short(r.get('error'), 300))}"
    ch = {**ch, "username": r.get("username") or ch["username"]}
    out = [card(ch, vid, _studio_items(ch["id"]).get(vid), bool(r.get("has_violation")), _channel_country(ch["id"]))]
    if r.get("has_violation"):
        out += ["", f"🚫 {notify.esc(notify.short(r.get('reason'), 400))}",
                f"Mã gậy: {notify.esc(r.get('penalty_id') or '—')} | appeal_status: {notify.esc(r.get('appeal_status') or '—')}"
                f" | Có thể kháng nghị: {'có' if r.get('can_appeal') else 'không'}"]
    return "\n".join(out)


def cmd_checkid(args: List[str]) -> str:
    from bkt_web import ninesnier_parity as np
    if not args:
        return "Cú pháp: /checkid &lt;@username&gt; [kênh]"
    uid = args[0].strip().lstrip("@")
    ch = resolve_channel(args[1]) if len(args) > 1 else None
    if len(args) > 1 and not ch:
        return f"Không thấy kênh {notify.esc(args[1])}"
    mine = resolve_channel("@" + uid)
    r = np.check_tiktok_username_availability(uid, ch["id"] if ch else 0)
    if not r.get("ok"):
        return f"❌ @{notify.esc(uid)}: {notify.esc(notify.short(r.get('error'), 300))}"
    lines = [f"{'✅ còn trống' if r.get('available') else '⛔ đã có người dùng'}: <b>@{notify.esc(uid)}</b>"
             f" (nguồn: {notify.esc(r.get('source'))})"]
    if r.get("existing_followers"):
        lines.append(f"Kênh đang giữ tên có {int(r['existing_followers']):,} follower")
    if mine:
        lines.append(f"⚠️ Trùng kênh trong hệ thống: #{mine['id']} @{notify.esc(mine['username'])}")
    if r.get("recommended"):
        lines.append("Gợi ý: " + ", ".join("@" + notify.esc(x) for x in r["recommended"][:5]))
    return "\n".join(lines)


def cmd_follow(args: List[str]) -> str:
    import ssmatool_win_features as wf
    if len(args) < 2:
        return "Cú pháp: /follow &lt;kênh&gt; &lt;link hoặc @username&gt;"
    ch = resolve_channel(args[0])
    if not ch:
        return f"Không thấy kênh {notify.esc(args[0])}"
    parsed = wf.parse_tiktok_target_channel(args[1])
    tgt = parsed.get("username") or args[1].strip().lstrip("@")
    r = wf.follow_tiktok_target_single_sync(
        ch["id"],
        args[1],
        config={
            "single_target_only": True,
            "no_captcha_bypass": True,
            "headless": True,
            "watch_before_follow": False,
            "like_video": False,
            "save_video": False,
            "comment_video": False,
        },
    )
    st = str(r.get("status") or "")
    u = notify.esc(r.get("username") or ch["username"])
    t_esc = notify.esc(r.get("target_username") or tgt)
    detail = notify.esc(notify.short(r.get("error") or r.get("msg") or "", 280))
    if st == "FOLLOWED":
        return f"✅ <b>#{ch['id']} @{u}</b> đã Follow <b>@{t_esc}</b> thành công! (đã tải lại trang xác nhận)"
    if st == "ALREADY_FOLLOWING":
        return f"ℹ️ <b>#{ch['id']} @{u}</b> đã Follow <b>@{t_esc}</b> từ trước."
    if st == "CAPTCHA_REQUIRED":
        return f"🧩 <b>#{ch['id']} @{u}</b> gặp CAPTCHA khi Follow <b>@{t_esc}</b> — đã dừng ngay, vui lòng mở Chrome trên VNC xử lý tay."
    return f"❌ <b>#{ch['id']} @{u}</b> chưa Follow được <b>@{t_esc}</b> (<code>{notify.esc(st or 'ERROR')}</code>): {detail}"


def cmd_follow_logs(args: List[str]) -> str:
    import ssmatool_win_features as wf
    cid = 0
    if args:
        ch = resolve_channel(args[0])
        if not ch:
            return f"Không thấy kênh {notify.esc(args[0])}"
        cid = int(ch["id"])
    rows = wf.list_channel_follow_logs(channel_id=cid, limit=10)
    if not rows:
        return "Chưa có lịch sử Follow nào."
    icon = {"FOLLOWED": "✅", "ALREADY_FOLLOWING": "ℹ️", "CAPTCHA_REQUIRED": "🧩", "KR_ISOLATED": "⚠️"}
    lines = ["<b>10 lượt Follow gần nhất</b>" + (f" (kênh #{cid})" if cid else "")]
    for x in rows:
        st = str(x.get("status") or "")
        lines.append(
            f"{icon.get(st, '❌')} #{x['channel_id']} @{notify.esc(x.get('follower_username') or '?')} "
            f"→ <b>@{notify.esc(x.get('target_username') or '?')}</b> (<code>{notify.esc(st or '?')}</code>)"
        )
    return "\n".join(lines)


COMMANDS: Dict[str, Callable[[List[str]], str]] = {
    "gay": cmd_gay,
    "gayvideo": cmd_gayvideo,
    "checkid": cmd_checkid,
    "follow": cmd_follow,
    "fl": cmd_follow,
    "logs": cmd_follow_logs,
}
BADGE = {"BKT": "🎉", "HẠN CHẾ 0VIEW": "⚠️"}


def _drive_only_countries() -> Tuple[str, ...]:
    return tuple(
        c.strip().upper()
        for c in (os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES") or "").split(",")
        if c.strip()
    )


def acc_page(
    flt: str = "",
    page: int = 0,
    *,
    pick_prefix: str = "g:",
    page_prefix: str = "a:",
    header: Optional[str] = None,
    cancel_cb: Optional[str] = None,
    exclude_countries: Tuple[str, ...] = (),
) -> Dict[str, Any]:
    """Tin danh sách acc + bàn phím nút (mỗi nút = check gậy, chọn kênh đăng hoặc follow), PAGE acc/trang."""
    f = (flt or "").strip()[:20]
    conn = notify._conn()
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        if "country" in cols and "status" in cols:
            ex_c = tuple(c.upper() for c in exclude_countries if c)
            ex_sql = f" AND upper(COALESCE(country,'')) NOT IN ({','.join('?' * len(ex_c))})" if ex_c else ""
            rows = conn.execute(
                f"SELECT id, username, country, status FROM channels WHERE COALESCE(status,'') NOT IN ({','.join('?' * len(HIDDEN))})"
                f"{ex_sql} "
                "AND (?='' OR upper(COALESCE(country,''))=upper(?) OR COALESCE(status,'') LIKE '%'||?||'%' OR lower(COALESCE(username,'')) LIKE '%'||lower(?)||'%' "
                "OR CAST(id AS TEXT)=?) ORDER BY country, id",
                (*HIDDEN, *ex_c, f, f, f, f, f),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, username, '' AS country, '' AS status FROM channels "
                "WHERE (?='' OR lower(COALESCE(username,'')) LIKE '%'||lower(?)||'%' OR CAST(id AS TEXT)=?) ORDER BY id",
                (f, f, f),
            ).fetchall()
    finally:
        conn.close()
    pages = max(1, -(-len(rows) // PAGE))
    page = min(max(0, page), pages - 1)
    chunk = rows[page * PAGE:(page + 1) * PAGE]
    kb = [[{"text": f"{BADGE.get(st or '', '')}#{cid} {cc or '?'} @{(u or '')[:18]}", "callback_data": f"{pick_prefix}{cid}"}
           for cid, u, cc, st in chunk[i:i + 2]] for i in range(0, len(chunk), 2)]
    nav = ([{"text": "◀", "callback_data": f"{page_prefix}{page - 1}:{f}"}] if page else []) + \
          ([{"text": "▶", "callback_data": f"{page_prefix}{page + 1}:{f}"}] if page < pages - 1 else [])
    if nav:
        kb.append(nav)
    if cancel_cb:
        kb.append([{"text": "❌ Huỷ", "callback_data": cancel_cb}])
    text = header if header is not None else (
        f"<b>Acc hiện có: {len(rows)}</b>" + (f" (lọc: {notify.esc(f)})" if f else "") +
        f" — trang {page + 1}/{pages}\nBấm 1 acc để check gậy. 🎉 BKT · ⚠️ hạn chế 0 view"
    )
    return {"text": text, "reply_markup": json.dumps({"inline_keyboard": kb}, ensure_ascii=False)}


def _upload_picker(uid: str, flt: str = "", page: int = 0) -> Dict[str, Any]:
    return acc_page(
        flt,
        page,
        pick_prefix=f"u:{uid}:",
        page_prefix=f"up:{uid}:",
        header="📤 <b>Chọn kênh để đăng video này</b>\nBấm 1 acc để tải &amp; đăng ngay:",
        cancel_cb=f"uc:{uid}",
    )


def _follow_picker(uid: str, target_uname: str, flt: str = "", page: int = 0) -> Dict[str, Any]:
    res = acc_page(
        flt,
        page,
        pick_prefix=f"f:{uid}:",
        page_prefix=f"fp:{uid}:",
        header=(
            f"➕ <b>Follow kênh @{notify.esc(target_uname)}</b>"
            + (f" (lọc: {notify.esc(flt)})" if flt else "")
            + "\nBấm chọn 1 kênh của bạn để Follow ngay:"
        ),
        cancel_cb=f"fc:{uid}",
        exclude_countries=_drive_only_countries(),
    )
    kb = json.loads(res["reply_markup"])["inline_keyboard"]
    flt_row = [
        {"text": "🌐 Tất cả", "callback_data": f"fp:{uid}:0:"},
        {"text": "🇩🇪 DE", "callback_data": f"fp:{uid}:0:DE"},
        {"text": "🇬🇧 GB", "callback_data": f"fp:{uid}:0:GB"},
        {"text": "🇯🇵 JP", "callback_data": f"fp:{uid}:0:JP"},
    ]
    if kb and kb[-1] and kb[-1][0].get("callback_data") == f"fc:{uid}":
        kb.insert(-1, flt_row)
    else:
        kb.append(flt_row)
    res["reply_markup"] = json.dumps({"inline_keyboard": kb}, ensure_ascii=False)
    return res


def _extract_video(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(msg, dict):
        return None
    v = msg.get("video")
    if isinstance(v, dict) and v.get("file_id"):
        return {
            "file_id": str(v["file_id"]),
            "file_size": int(v.get("file_size") or 0),
            "file_name": str(v.get("file_name") or "video.mp4"),
            "mime_type": str(v.get("mime_type") or "video/mp4"),
        }
    doc = msg.get("document")
    if isinstance(doc, dict) and doc.get("file_id"):
        mime = str(doc.get("mime_type") or "").lower()
        fname = str(doc.get("file_name") or "")
        if mime.startswith("video/") or fname.lower().endswith(VIDEO_EXTS):
            return {
                "file_id": str(doc["file_id"]),
                "file_size": int(doc.get("file_size") or 0),
                "file_name": fname or "video.mp4",
                "mime_type": mime or "video/mp4",
            }
    return None


def _parse_upload_target(text: str) -> Tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    """Tách (kênh, caption_còn_lại, lỗi_html) từ caption/tin nhắn. Giữ nguyên xuống dòng và hashtag."""
    s = (text or "").strip()
    if not s:
        return None, "", None
    m_cmd = re.match(r"^/(?:up|upload)(?:@\S+)?(?:\s+(.*))?$", s, re.S | re.I)
    if m_cmd:
        body = (m_cmd.group(1) or "").strip()
        m_tok = re.match(r"^(\S+)(?:\s+(.*))?$", body, re.S)
        if not m_tok:
            return None, "", "Cú pháp: /up &lt;kênh&gt; [caption]"
        tok, rest = m_tok.group(1), (m_tok.group(2) or "").strip()
        ch = resolve_channel(tok)
        if not ch:
            return None, "", f"Không thấy kênh {notify.esc(tok)}"
        return ch, rest, None
    if s.isdigit():
        ch = resolve_channel(s)
        if not ch:
            return None, "", f"Không thấy kênh {notify.esc(s)}"
        return ch, "", None
    m_first = re.match(r"^(\S+)(?:\s+(.*))?$", s, re.S)
    if not m_first:
        return None, s, None
    tok, rest = m_first.group(1), (m_first.group(2) or "").strip()
    if re.fullmatch(r"#\d+", tok):
        ch = resolve_channel(tok)
        if not ch:
            return None, "", f"Không thấy kênh {notify.esc(tok)}"
        return ch, rest, None
    if tok.startswith("@") or LINK_USER.search(tok):
        ch = resolve_channel(tok)
        if ch:
            return ch, rest, None
    for m in re.finditer(r"(?<!\S)(#\d+)(?!\S)", s):
        ch = resolve_channel(m.group(1))
        if ch:
            b_nl, a_nl = s[:m.start()].rstrip(" \t"), s[m.end():].lstrip(" \t")
            if (not b_nl or b_nl.endswith("\n")) and (not a_nl or a_nl.startswith("\n")):
                cleaned = (b_nl + a_nl[1:] if b_nl and a_nl else (b_nl or a_nl)).strip()
            elif b_nl and a_nl and not b_nl.endswith("\n") and not a_nl.startswith("\n"):
                cleaned = f"{b_nl} {a_nl}".strip()
            else:
                cleaned = f"{b_nl}{a_nl}".strip()
            return ch, cleaned, None
    return None, s, None


def _save_state_pending(prefix: str, chat: str, data: Dict[str, Any], now: float) -> str:
    uid = uuid.uuid4().hex[:6]
    payload = json.dumps({"chat": chat, **data, "ts": int(now)}, ensure_ascii=False)
    conn = notify._conn()
    try:
        conn.execute(f"DELETE FROM notify_state WHERE key LIKE '{prefix}:%' AND updated_at<?", (int(now) - PENDING_TTL_S,))
        notify._state_set(conn, f"{prefix}:{uid}", payload)
        conn.commit()
    finally:
        conn.close()
    return uid


def _get_state_pending(prefix: str, uid: str, chat: str) -> Optional[Dict[str, Any]]:
    if not re.fullmatch(r"[0-9a-f]{6,12}", uid or ""):
        return None
    conn = notify._conn()
    try:
        raw = notify._state_get(conn, f"{prefix}:{uid}")
    finally:
        conn.close()
    if not raw:
        return None
    try:
        rec = json.loads(raw)
    except ValueError:
        return None
    return rec if isinstance(rec, dict) and str(rec.get("chat") or "") == str(chat) else None


def _pop_state_pending(prefix: str, uid: str, chat: str) -> Optional[Dict[str, Any]]:
    if not re.fullmatch(r"[0-9a-f]{6,12}", uid or ""):
        return None
    conn = notify._conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        raw = notify._state_get(conn, f"{prefix}:{uid}")
        if not raw:
            conn.commit()
            return None
        try:
            rec = json.loads(raw)
        except ValueError:
            rec = None
        if not isinstance(rec, dict) or str(rec.get("chat") or "") != str(chat):
            conn.commit()
            return None
        conn.execute("DELETE FROM notify_state WHERE key=?", (f"{prefix}:{uid}",))
        conn.commit()
        return rec
    finally:
        conn.close()


def _save_pending(chat: str, media: Dict[str, Any], caption: str, now: float) -> str:
    return _save_state_pending("tg_up", chat, {"media": media, "caption": caption}, now)


def _get_pending(uid: str, chat: str) -> Optional[Dict[str, Any]]:
    return _get_state_pending("tg_up", uid, chat)


def _pop_pending(uid: str, chat: str) -> Optional[Dict[str, Any]]:
    return _pop_state_pending("tg_up", uid, chat)


def _save_follow_pending(chat: str, target_uname: str, now: float) -> str:
    return _save_state_pending("tg_fl", chat, {"target": target_uname}, now)


def _get_follow_pending(uid: str, chat: str) -> Optional[Dict[str, Any]]:
    return _get_state_pending("tg_fl", uid, chat)


def _pop_follow_pending(uid: str, chat: str) -> Optional[Dict[str, Any]]:
    return _pop_state_pending("tg_fl", uid, chat)


def _save_split_pending(chat: str, url: str, now: float) -> str:
    return _save_state_pending("ys", chat, {"url": url}, now)


def _pop_split_pending(uid: str, chat: str) -> Optional[Dict[str, Any]]:
    return _pop_state_pending("ys", uid, chat)


def _pop_latest_split_pending(chat: str, now: float) -> Optional[Dict[str, Any]]:
    conn = notify._conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT key, value FROM notify_state WHERE key LIKE 'ys:%' AND updated_at>=? ORDER BY updated_at DESC, rowid DESC",
            (int(now) - PENDING_TTL_S,),
        ).fetchall()
        for key, raw in rows:
            try:
                rec = json.loads(raw)
            except Exception:
                continue
            if str(rec.get("chat")) == str(chat):
                conn.execute("DELETE FROM notify_state WHERE key=?", (key,))
                conn.commit()
                return rec
        conn.commit()
        return None
    finally:
        conn.close()


def _split_picker(uid: str, url: str) -> Dict[str, Any]:
    row_hd = [{"text": f"{m}p", "callback_data": f"ys:{uid}:{m}"} for m in SPLIT_PRESET_MINUTES]
    row_fast = [{"text": f"⚡{m}p", "callback_data": f"ys:{uid}:{m}:720"} for m in SPLIT_PRESET_MINUTES]
    return {
        "text": (
            f"✂️ <b>Chia part video YouTube</b>\n"
            f"🔗 {notify.esc(notify.short(url, 120))}\n"
            f"• Hàng 1: <b>1080p</b> · Hàng 2 (⚡): <b>720p nhanh</b> (nhẹ hơn ~3×)\n"
            f"Hoặc <b>gõ thẳng số phút</b> (vd: <code>1.5</code> hoặc <code>3 720p</code>):"
        ),
        "reply_markup": {"inline_keyboard": [row_hd, row_fast, [{"text": "❌ Huỷ", "callback_data": f"yc:{uid}"}]]},
    }


def _download_tg_video(token: str, media: Dict[str, Any], uid: str) -> Path:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    need_bytes = max(int(media.get("file_size") or 0) * 2, 50 * 1024 * 1024) + MIN_FREE_DISK_BYTES
    if shutil.disk_usage(str(UPLOAD_DIR)).free < need_bytes:
        raise RuntimeError("Đĩa VPS không đủ chỗ trống để tải video")
    try:
        res = notify._api(token, "getFile", {"file_id": media["file_id"]}, timeout=TG_DOWNLOAD_TIMEOUT)
    except notify.TelegramError as exc:
        if "file is too big" in str(exc).lower():
            raise RuntimeError(
                "File vượt giới hạn 20 MB của Telegram Bot API cloud. "
                "Chạy sudo bash deploy/setup_telegram_local_api.sh trên VPS để bật Local Bot API (hỗ trợ tới 2 GB)."
            ) from exc
        raise
    remote_path = str(((res.get("result") or {}).get("file_path")) or "")
    if not remote_path:
        raise RuntimeError("Telegram không trả về đường dẫn file")
    ext = Path(remote_path).suffix.lower() or Path(media.get("file_name") or "").suffix.lower() or ".mp4"
    ts_tag = int(time.time())
    part = UPLOAD_DIR / f"tg_{ts_tag}_{uid}.part"
    dest = UPLOAD_DIR / f"tg_{ts_tag}_{uid}.mp4"
    try:
        if remote_path.startswith("/") and Path(remote_path).is_file():
            shutil.copyfile(remote_path, part)
        else:
            file_url = f"{notify.API_BASE.rstrip('/')}/file/bot{token}/{urllib.parse.quote(remote_path.lstrip('/'), safe='/')}"
            try:
                with urllib.request.urlopen(file_url, timeout=TG_DOWNLOAD_TIMEOUT) as resp, open(part, "wb") as out:
                    shutil.copyfileobj(resp, out, 256 * 1024)
            except (urllib.error.URLError, OSError) as exc:
                raise RuntimeError(notify.sanitize(f"Tải file Telegram lỗi: {exc}")) from exc
        if not part.is_file() or part.stat().st_size == 0:
            raise RuntimeError("File video tải về bị rỗng")
        if ext == ".mp4" or (ext not in VIDEO_EXTS and media.get("mime_type") == "video/mp4"):
            part.replace(dest)
        else:
            proc = subprocess.run(
                ["ffmpeg", "-y", "-i", str(part), "-c", "copy", "-movflags", "+faststart", str(dest)],
                capture_output=True,
                text=True,
                timeout=180,
            )
            if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
                dest.unlink(missing_ok=True)
                err_tail = (proc.stderr or "")[-200:]
                raise RuntimeError(f"Chuyển container sang MP4 lỗi: {err_tail or 'ffmpeg failed'}")
            part.unlink(missing_ok=True)
        return dest
    except Exception:
        part.unlink(missing_ok=True)
        raise


def enqueue_telegram_video(token: str, channel_id: int, media: Dict[str, Any], caption: str, uid: str) -> str:
    """Tải video từ Telegram và xếp đăng ngay (hoặc đẩy Drive cho kênh KR)."""
    conn = notify._conn()
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        sel = ["id", "username"]
        for opt in ("country", "status", "cookie", "raise_config"):
            sel.append(opt if opt in cols else f"'' AS {opt}")
        row = conn.execute(f"SELECT {', '.join(sel)} FROM channels WHERE id=?", (int(channel_id),)).fetchone()
    finally:
        conn.close()

    if not row:
        return f"❌ Không thấy kênh #{channel_id}"
    cid, uname, country, status, cookie = int(row[0]), str(row[1] or ""), str(row[2] or "").strip().upper(), str(row[3] or ""), str(row[4] or "")
    if status == "THÙNG RÁC" or "DIE" in status.upper():
        return f"❌ Kênh #{cid} @{notify.esc(uname)} đang ở trạng thái {notify.esc(status)} — không đăng"
    drive_only_ccs = {c.strip().upper() for c in os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES", "").split(",") if c.strip()}
    is_drive_only = country == "KR" or bool(country and country in drive_only_ccs)
    try:
        redroid_preferred = bool(json.loads(row[5] or "{}").get("redroid_auto_publish"))
    except (ValueError, TypeError, AttributeError):
        redroid_preferred = False
    if not is_drive_only and not redroid_preferred and "cookie" in cols and not cookie:
        return f"❌ Kênh #{cid} @{notify.esc(uname)} chưa có cookie — cập nhật cookie trước khi đăng"

    dest = _download_tg_video(token, media, uid)
    size_mb = dest.stat().st_size / (1024 * 1024)
    now_ts = int(time.time())
    run_id = f"tg:{uid}"

    if is_drive_only or redroid_preferred:
        xr = {"safe_to_fallback": True}  # Manual Drive-only channels never need the remote uploader.
        if redroid_preferred or country == "KR":
            conn = notify._conn()
            try:
                existing = conn.execute("SELECT id FROM upload_tasks WHERE channel_id=? AND run_id IN (?,?)", (cid, run_id, f"xeon_fallback:{run_id}")).fetchone()
                if existing:
                    return f"⚠️ Video này đã có tác vụ #{existing[0]} — không gửi Redroid lần nữa."
                task_id = upload_tasks.insert(conn, cid, str(dest), caption, "", now_ts,
                                              status="NEEDS_CHECK", ai_generated=False, run_id=run_id, unique_run=True)
                conn.execute("UPDATE upload_tasks SET error_message=? WHERE id=?", ("Redroid upload intent — chưa xác định kết quả", task_id))
                conn.commit()
            finally:
                conn.close()
            xr = None
            try:
                from bkt_web import xeon_render
                xr = xeon_render.remote_redroid_upload(cid, dest, caption=caption, username=uname, uid=uid)
            except Exception as exc:  # noqa: BLE001
                logger.warning("tele_commands: gọi Xeon Redroid lỗi cho #%s: %s", cid, exc)

        safe_fallback = bool((xr or {}).get("safe_to_fallback"))
        if not safe_fallback:
            xr = xr or {}
            st = str(xr.get("status") or "NEEDS_CHECK")
            phone = str(xr.get("phone") or "?")
            ver = str(xr.get("verify_result") or "")
            err = str(xr.get("error") or "")
            db_status = "SUCCESS" if xr.get("ok") and st == "POSTED_CLEAN" else "NEEDS_CHECK"
            conn = notify._conn()
            try:
                ut_cols = {r[1] for r in conn.execute("PRAGMA table_info(upload_tasks)").fetchall()}
                task_id = upload_tasks.insert(
                    conn, cid, str(dest), caption, "", now_ts,
                    status=db_status, ai_generated=False, run_id=run_id, unique_run=True,
                )
                sets = ["status=?", "uploaded_at=?", "error_message=?"]
                vals: List[Any] = [db_status, int(xr.get("posted_at") or now_ts) if db_status == "SUCCESS" else 0,
                                   "" if db_status == "SUCCESS" else f"Redroid {phone} {st}: {err}"[:500]]
                if "verify_note" in ut_cols and ver:
                    sets.append("verify_note=?")
                    vals.append(f"Redroid {phone}: {ver}"[:300])
                vals.append(task_id)
                conn.execute(f"UPDATE upload_tasks SET {', '.join(sets)} WHERE id=?", tuple(vals))
                conn.commit()
            finally:
                conn.close()
            if db_status == "SUCCESS":
                dest.unlink(missing_ok=True)
                return (
                    f"✅ Đã đăng video ({size_mb:.1f} MB) lên TikTok qua Redroid <b>{notify.esc(phone)}</b> "
                    f"(#{cid} @{notify.esc(uname)}) • Hậu kiểm 65s: {notify.esc(ver or 'CLEAN')}"
                )
            if st == "PAUSED_VERIFY":
                return (
                    f"⚠️ Kênh <b>#{cid} @{notify.esc(uname)}</b> gặp CAPTCHA/xác minh trên Redroid "
                    f"<b>{notify.esc(phone)}</b> — máy đang giữ bật để xử lý qua scrcpy."
                )
            if st == "POSTED_RESTRICTED":
                return (
                    f"⚠️ Đã đăng trên Redroid <b>{notify.esc(phone)}</b> (#{cid} @{notify.esc(uname)}) "
                    f"nhưng hậu kiểm báo hạn chế: {notify.esc(ver)}"
                )
            return (
                f"❌ Đăng qua Redroid <b>{notify.esc(phone)}</b> (#{cid} @{notify.esc(uname)}) "
                f"chưa xong ({notify.esc(st)}): {notify.esc(notify.short(err, 250))}"
            )

        if country != "KR" and redroid_preferred:
            conn = notify._conn()
            try:
                ut_cols = {r[1] for r in conn.execute("PRAGMA table_info(upload_tasks)").fetchall()}
                conn.execute("UPDATE upload_tasks SET status='QUEUED', error_message='', run_id=? WHERE id=?", (f"xeon_fallback:{run_id}", task_id))
                if "verify_note" in ut_cols:
                    conn.execute("UPDATE upload_tasks SET verify_note='' WHERE id=?", (task_id,))
                conn.commit()
            finally:
                conn.close()
            return f"📥 Xeon chưa kết nối — giữ video ({size_mb:.1f} MB), xếp Scheduler VPS cho #{cid} @{notify.esc(uname)}."

        import ssmatool_win_features as wf
        ok = wf.push_video_to_drive(cid, str(dest), caption, "")
        if not ok:
            return f"❌ Đẩy video lên Drive thất bại cho kênh #{cid} @{notify.esc(uname)} ({country})"
        conn = notify._conn()
        try:
            task_id = upload_tasks.insert(
                conn, cid, str(dest), caption, "", now_ts,
                status="DRIVE", ai_generated=False, run_id=run_id, unique_run=True,
            )
            conn.execute("UPDATE upload_tasks SET status='DRIVE', uploaded_at=?, error_message='' WHERE id=?", (now_ts, task_id))
            conn.commit()
        finally:
            conn.close()
        why = str(xr.get("error") or "") if isinstance(xr, dict) else "Xeon chưa kết nối"
        return (
            f"☁️ Đã đẩy video ({size_mb:.1f} MB) lên Drive cho kênh <b>#{cid} @{notify.esc(uname)}</b> ({country})"
            + (f" ({notify.esc(notify.short(why, 120))} — chưa tự đăng Redroid)." if why else " — Redroid sẽ tự đăng.")
        )

    conn = notify._conn()
    try:
        task_id = upload_tasks.insert(
            conn, cid, str(dest), caption, "", now_ts,
            status="QUEUED", ai_generated=False, run_id=run_id, unique_run=True,
        )
        conn.commit()
        rest_ts = 0
        try:
            from bkt_web import account_pacing
            rest_ts = account_pacing.rest_until(cid, conn, now_ts)
        except Exception:
            rest_ts = 0
    finally:
        conn.close()

    msg = (
        f"✅ Đã nhận video ({size_mb:.1f} MB) → xếp đăng ngay vào kênh "
        f"<b>#{cid} @{notify.esc(uname)}</b> (task #{task_id}).\nĐăng xong bot sẽ tự báo kết quả."
    )
    if rest_ts > now_ts:
        msg += f"\n⚠️ Kênh đang nghỉ/ngâm tới <b>{notify._fmt_ts(rest_ts)}</b> — sẽ tự đăng ngay khi hết nghỉ."
    return msg


def _run_upload(token: str, chat: str, channel_id: int, media: Dict[str, Any], caption: str, uid: str) -> None:
    with UPLOAD_JOBS:
        try:
            text = enqueue_telegram_video(token, channel_id, media, caption, uid)
        except Exception as exc:  # noqa: BLE001
            logger.exception("tele_commands: upload video kênh #%s lỗi", channel_id)
            text = f"❌ Đăng video lên kênh #{channel_id} lỗi: {notify.esc(notify.short(exc, 300))}"
    _reply(token, chat, text)


def _extract_download_url(text: str) -> Optional[Tuple[str, str]]:
    """Tìm link video hợp lệ thuộc YouTube / Facebook / Instagram / TikTok; bỏ qua link trang chủ/kênh trống."""
    from bkt_web import multi_downloader

    for m in URL_RE.finditer(text or ""):
        raw = m.group(0).rstrip(".,!?;:)>]}\"'")
        if raw.lower().startswith("http://"):
            norm = "https://" + raw[7:]
        elif not raw.lower().startswith("https://"):
            norm = "https://" + raw
        else:
            norm = raw
        plat = multi_downloader.detect_platform(norm)
        if plat not in DL_PLATFORMS:
            continue
        p = urllib.parse.urlparse(norm)
        host = (p.hostname or "").lower()
        path = (p.path or "").rstrip("/")
        path_l = path.lower()
        if plat == "youtube":
            qs = urllib.parse.parse_qs(p.query or "")
            ok = (
                (host == "youtu.be" and len(path.lstrip("/")) >= 6)
                or (path_l == "/watch" and bool(qs.get("v")))
                or path_l.startswith(("/shorts/", "/live/", "/embed/"))
            )
            if ok:
                return norm, plat
        elif plat == "tiktok":
            ok = (
                host.startswith(("vt.", "vm."))
                or path_l.startswith(("/t/", "/v/", "/embed/"))
                or bool(re.search(r"/@[a-z0-9._-]+/video/\d+", path_l))
            )
            if ok:
                return norm, plat
        elif plat == "facebook":
            if (host == "fb.watch" and bool(path.lstrip("/"))) or (bool(path) and path != "/"):
                return norm, plat
        elif plat == "instagram":
            if (host == "instagr.am" and bool(path.lstrip("/"))) or path_l.startswith(("/reel/", "/reels/", "/p/", "/tv/", "/share/")):
                return norm, plat
    return None


def _probe_video_meta(path: Path) -> Dict[str, Any]:
    """Đọc width, height, duration, vcodec, acodec bằng ffprobe (trả rỗng nếu thiếu ffprobe)."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        if r.returncode != 0 or not r.stdout:
            return {"width": 0, "height": 0, "duration": 0, "vcodec": "", "acodec": ""}
        data = json.loads(r.stdout)
        v_s = next((s for s in (data.get("streams") or []) if s.get("codec_type") == "video"), {})
        a_s = next((s for s in (data.get("streams") or []) if s.get("codec_type") == "audio"), {})
        w, h = int(v_s.get("width") or 0), int(v_s.get("height") or 0)
        # Tôn trọng metadata xoay 90°/270° để Telegram không bị méo tỉ lệ video dọc
        rot = 0
        for sd in v_s.get("side_data_list") or []:
            if "rotation" in sd:
                rot = abs(int(float(sd["rotation"])))
        if not rot and isinstance(v_s.get("tags"), dict) and v_s["tags"].get("rotate"):
            rot = abs(int(float(v_s["tags"]["rotate"])))
        if rot in (90, 270) and w and h:
            w, h = h, w
        dur = int(float(v_s.get("duration") or (data.get("format") or {}).get("duration") or 0))
        return {
            "width": w, "height": h, "duration": dur,
            "vcodec": str(v_s.get("codec_name") or "").lower(),
            "acodec": str(a_s.get("codec_name") or "").lower(),
        }
    except Exception:
        return {"width": 0, "height": 0, "duration": 0, "vcodec": "", "acodec": ""}


def _mp4_has_faststart(path: Path) -> bool:
    """True nếu box `moov` đứng trước `mdat` (đã faststart, phát mượt ngay không cần remux lại)."""
    try:
        with open(path, "rb") as f:
            for _ in range(64):
                hdr = f.read(8)
                if len(hdr) < 8:
                    return False
                size, box = struct.unpack(">I4s", hdr)
                if box == b"moov":
                    return True
                if box == b"mdat":
                    return False
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        return False
                    size = struct.unpack(">Q", ext)[0]
                    if size < 16:
                        return False
                    f.seek(size - 16, 1)
                elif size == 0:
                    return False
                elif size < 8:
                    return False
                else:
                    f.seek(size - 8, 1)
    except OSError:
        return False
    return False


def _ensure_tg_playable_mp4(src: Path, work_dir: Path) -> Tuple[Path, Dict[str, Any]]:
    """Đảm bảo file MP4 là H.264 + AAC + faststart để phát mượt ngay trên Telegram iOS/Android."""
    meta = _probe_video_meta(src)
    vcodec, acodec = meta["vcodec"], meta["acodec"]
    is_h264_aac = vcodec == "h264" and acodec in ("aac", "")
    if is_h264_aac and _mp4_has_faststart(src):
        return src, meta
    out = work_dir / f"{src.stem}_tg.mp4"
    can_copy = not vcodec or is_h264_aac
    if can_copy:
        cmd = ["ffmpeg", "-y", "-i", str(src), "-c", "copy", "-movflags", "+faststart", str(out)]
    else:
        # VP9/AV1/HEVC hoặc Opus dễ bị màn hình đen trên Telegram mobile -> chuyển sang H.264/AAC giữ nguyên độ phân giải
        cmd = [
            "ffmpeg", "-y", "-i", str(src),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out),
        ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode == 0 and out.is_file() and out.stat().st_size > 0:
            if can_copy and meta["width"]:
                return out, meta
            new_meta = _probe_video_meta(out)
            return out, (new_meta if new_meta["width"] else meta)
    except Exception:
        pass
    out.unlink(missing_ok=True)
    return src, meta


def _download_tiktok_hd_tikwm(url: str, work_dir: Path, max_bytes: int) -> Optional[Dict[str, Any]]:
    """Ưu tiên TikWM hd=1 (hdplay 1080p không logo -> play) cho link TikTok."""
    import requests
    try:
        r = requests.get("https://www.tikwm.com/api/", params={"url": url, "hd": 1}, timeout=15)
        if r.status_code != 200:
            return None
        d = r.json()
        if d.get("code") != 0 or not isinstance(d.get("data"), dict):
            return None
        data = d["data"]
        vid_id = re.sub(r"[^0-9A-Za-z_-]", "", str(data.get("id") or int(time.time())))[:40]
        for media_url in (data.get("hdplay"), data.get("play")):
            if not media_url or not str(media_url).startswith("http"):
                continue
            dst = work_dir / f"tiktok_{vid_id}_tikwm.mp4"
            with requests.get(str(media_url), stream=True, timeout=60, headers={"User-Agent": "Mozilla/5.0"}) as resp:
                if resp.status_code != 200:
                    continue
                total = 0
                ok_mp4 = True
                with open(dst, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=256 * 1024):
                        if not chunk:
                            continue
                        if total == 0 and b"ftyp" not in chunk[:16]:
                            ok_mp4 = False
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            ok_mp4 = False
                            break
                        f.write(chunk)
            if ok_mp4 and dst.is_file() and dst.stat().st_size > 0:
                return {
                    "provider": "tikwm",
                    "id": vid_id,
                    "title": str(data.get("title") or f"TikTok {vid_id}"),
                    "duration": int(data.get("duration") or 0),
                    "path": dst,
                }
            dst.unlink(missing_ok=True)
    except Exception:
        return None
    return None


def _extract_dl_quality(text: str) -> str:
    m = URL_RE.search(text or "")
    rem = ((text[:m.start()] + " " + text[m.end():]) if m else (text or "")).lower().split()
    return "720" if any(t in ("720", "720p", "fast", "nhanh") for t in rem) else "1080"


def download_media_for_telegram(url: str, platform: str, work_dir: Path, quality: str = "1080") -> Dict[str, Any]:
    """Tải video YouTube (Shorts/dài), Facebook, TikTok, Instagram ưu tiên 1080p (hoặc 720p nhanh khi yêu cầu)."""
    from bkt_web import multi_downloader

    work_dir.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(str(work_dir)).free < MIN_FREE_DISK_BYTES:
        raise RuntimeError("Đĩa VPS không đủ chỗ trống để tải video")

    is_cloud_api = "api.telegram.org" in (notify.API_BASE or "").lower()
    max_bytes = 49 * 1024 * 1024 if is_cloud_api else 1800 * 1024 * 1024
    fmt = multi_downloader.FMT_720_FAST if quality == "720" else multi_downloader.FMT_1080_OR_720

    got: Optional[Dict[str, Any]] = None
    if platform == "tiktok":
        tikwm_got = _download_tiktok_hd_tikwm(url, work_dir, max_bytes)
        tikwm_short = 0
        if tikwm_got:
            tm = _probe_video_meta(Path(tikwm_got["path"]))
            tikwm_short = min(tm["width"], tm["height"]) if (tm["width"] and tm["height"]) else 1080
        if tikwm_got and (quality == "720" or tikwm_short >= 720):
            got = tikwm_got
        else:
            try:
                ydl_got = multi_downloader.download_ytdlp(
                    url, platform, work_dir, fmt=fmt, max_bytes=max_bytes, retry_vpn=True
                )
                ym = _probe_video_meta(Path(ydl_got["path"]))
                ydl_short = min(ym["width"], ym["height"]) if (ym["width"] and ym["height"]) else 0
                got = ydl_got if (not tikwm_got or ydl_short >= tikwm_short) else tikwm_got
            except Exception:
                if tikwm_got:
                    got = tikwm_got
                else:
                    raise
    else:
        got = multi_downloader.download_ytdlp(
            url, platform, work_dir, fmt=fmt, max_bytes=max_bytes, retry_vpn=True
        )

    final_path, meta = _ensure_tg_playable_mp4(Path(got["path"]), work_dir)
    size_bytes = final_path.stat().st_size
    if size_bytes > max_bytes:
        limit_mb = max_bytes // (1024 * 1024)
        raise RuntimeError(f"Video sau khi tải nặng {size_bytes / (1024 * 1024):.1f} MB, vượt giới hạn gửi {limit_mb} MB của Telegram Bot API")
    w = meta["width"] or int(got.get("width") or 0)
    h = meta["height"] or int(got.get("height") or 0)
    dur = meta["duration"] or int(got.get("duration") or 0)
    short_side = min(w, h) if (w and h) else (h or w)
    quality = f"{short_side}p" if short_side else "?"
    return {
        "path": final_path,
        "title": str(got.get("title") or final_path.stem),
        "platform": platform,
        "platform_label": multi_downloader.label(platform),
        "width": w,
        "height": h,
        "duration": dur,
        "size_mb": size_bytes / (1024 * 1024),
        "quality": quality,
    }


def _run_download(token: str, chat: str, url: str, platform: str, quality: str = "1080") -> None:
    work_dir = DL_DIR / f"dl_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    with DL_JOBS:
        try:
            res = download_media_for_telegram(url, platform, work_dir, quality=quality)
            dim = f" ({res['width']}×{res['height']})" if (res["width"] and res["height"]) else ""
            cap = (
                f"🎬 <b>{notify.esc(notify.short(res['title'], 240))}</b>\n"
                f"📐 {notify.esc(res['quality'])}{dim} · {res['size_mb']:.1f} MB · {notify.esc(res['platform_label'])}"
            )
            notify.send_video(
                token, chat, res["path"],
                caption=cap, width=res["width"], height=res["height"], duration=res["duration"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("tele_commands: tải video %s (%s) lỗi", platform, url)
            err_s = str(exc)
            hint = ""
            if platform in ("instagram", "facebook") and re.search(r"login|cookie|sign in|403|private", err_s, re.I):
                hint = f"\n💡 Nếu bài yêu cầu đăng nhập, đặt cookie Netscape vào <code>bkt_web/storage/download_cookies/{platform}.txt</code>."
            _reply(token, chat, f"❌ Tải video {notify.esc(platform)} lỗi: {notify.esc(notify.short(err_s, 300))}{hint}")
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


def parse_split_minutes(text: str) -> Optional[float]:
    m = SPLIT_MIN_RE.match(text or "")
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    if not math.isfinite(val) or not (MIN_SPLIT_MINUTES <= val <= MAX_SPLIT_MINUTES):
        return None
    return val


def parse_split_spec(text: str) -> Optional[Tuple[float, str]]:
    """Tách số phút và chất lượng tuỳ chọn ('720' hoặc mặc định '1080'), vd '3 720p', '2.5 fast', '5'."""
    tokens = (text or "").strip().split()
    if not tokens:
        return None
    quality = "1080"
    rest: List[str] = []
    q_seen = False
    for tok in tokens:
        low = tok.lower()
        if not q_seen and low in ("720", "720p", "fast", "nhanh"):
            quality, q_seen = "720", True
        elif not q_seen and low in ("1080", "1080p", "hd"):
            quality, q_seen = "1080", True
        else:
            rest.append(tok)
    mins = parse_split_minutes(" ".join(rest))
    return (mins, quality) if mins is not None else None


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    h, rem = divmod(s, 3600)
    m, s2 = divmod(rem, 60)
    return f"{h}:{m:02d}:{s2:02d}" if h else f"{m:02d}:{s2:02d}"


def _fmt_minutes(minutes: float) -> str:
    return str(int(minutes)) if float(minutes).is_integer() else f"{minutes:g}"


def plan_split_ranges(
    total_sec: float,
    part_sec: float,
    min_tail_sec: float = 5.0,
    max_parts: int = MAX_SPLIT_PARTS,
) -> List[Tuple[float, float]]:
    if total_sec <= 0 or part_sec <= 0:
        raise ValueError("Thời lượng video hoặc độ dài mỗi part không hợp lệ")
    if total_sec <= part_sec:
        return [(0.0, float(total_sec))]
    ranges: List[Tuple[float, float]] = []
    cur = 0.0
    while cur < total_sec:
        end = min(total_sec, cur + part_sec)
        if ranges and (end - cur) < min_tail_sec:
            ranges[-1] = (ranges[-1][0], float(total_sec))
            break
        ranges.append((round(cur, 3), round(end, 3)))
        cur = end
    if len(ranges) > max_parts:
        raise ValueError(
            f"Video dài {_fmt_mmss(total_sec)} sẽ chia thành {len(ranges)} part (tối đa {max_parts} part) — hãy tăng số phút mỗi part."
        )
    return ranges


def _cut_single_part(
    src: Path,
    out: Path,
    start: float,
    end: float,
    idx: int,
    total: int,
    meta: Dict[str, Any],
    can_copy: bool,
    max_part_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    dur_arg = f"{max(0.5, end - start):.3f}"
    if can_copy:
        cmd = [
            "ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", str(src), "-t", dur_arg,
            "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(out),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", str(src), "-t", dur_arg,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out),
        ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0 or not out.is_file() or out.stat().st_size <= 0:
        err = (proc.stderr or "").strip().splitlines()
        tail = err[-1] if err else f"exit {proc.returncode}"
        raise RuntimeError(f"Cắt Part {idx}/{total} thất bại: {tail[:200]}")
    sz = out.stat().st_size
    if max_part_bytes and sz > max_part_bytes:
        raise RuntimeError(
            f"Part {idx}/{total} nặng {sz / (1024 * 1024):.1f} MB, vượt giới hạn gửi {max_part_bytes // (1024 * 1024)} MB của Telegram — hãy giảm số phút mỗi part."
        )
    pm = _probe_video_meta(out)
    return {
        "index": idx,
        "total": total,
        "start": start,
        "end": end,
        "path": out,
        "width": pm["width"] or meta["width"],
        "height": pm["height"] or meta["height"],
        "duration": pm["duration"] or max(1, int(round(end - start))),
        "size_bytes": sz,
    }


def split_video_into_parts(
    src: Path,
    work_dir: Path,
    part_sec: float,
    *,
    min_tail_sec: float = 5.0,
    max_part_bytes: Optional[int] = None,
) -> List[Dict[str, Any]]:
    meta = _probe_video_meta(src)
    total_dur = float(meta["duration"] or 0)
    if total_dur <= 0:
        raise RuntimeError("Không đọc được thời lượng video để chia part")
    ranges = plan_split_ranges(total_dur, float(part_sec), min_tail_sec=min_tail_sec)
    work_dir.mkdir(parents=True, exist_ok=True)
    # shortcut: stream-copy cuts on nearest keyframe (fast, lossless); upgrade to re-encode if exact-frame cut is ever needed.
    can_copy = not meta["vcodec"] or (meta["vcodec"] == "h264" and meta["acodec"] in ("aac", ""))
    total = len(ranges)
    return [
        _cut_single_part(
            src, work_dir / f"part_{idx:02d}_of_{total:02d}.mp4",
            start, end, idx, total, meta, can_copy, max_part_bytes=max_part_bytes,
        )
        for idx, (start, end) in enumerate(ranges, 1)
    ]


def _run_yt_split(token: str, chat: str, url: str, minutes: float, quality: str = "1080") -> None:
    from bkt_web import multi_downloader

    work_dir = DL_DIR / f"split_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    with DL_JOBS:
        try:
            work_dir.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(str(work_dir)).free < MIN_FREE_DISK_BYTES:
                raise RuntimeError("Đĩa VPS không đủ chỗ trống để tải và chia video")

            is_cloud_api = "api.telegram.org" in (notify.API_BASE or "").lower()
            max_part_bytes = 49 * 1024 * 1024 if is_cloud_api else 1800 * 1024 * 1024
            fmt = multi_downloader.FMT_720_FAST if quality == "720" else multi_downloader.FMT_1080_OR_720
            got = multi_downloader.download_ytdlp(
                url, "youtube", work_dir, fmt=fmt,
                max_bytes=MAX_SPLIT_SOURCE_BYTES, retry_vpn=True,
            )
            src = Path(got["path"])
            meta = _probe_video_meta(src)
            title = str(got.get("title") or src.stem)
            w = meta["width"] or int(got.get("width") or 0)
            h = meta["height"] or int(got.get("height") or 0)
            total_dur = float(meta["duration"] or int(got.get("duration") or 0))
            if total_dur <= 0:
                raise RuntimeError("Không đọc được thời lượng video để chia part")
            short_side = min(w, h) if (w and h) else (h or w)
            qual_label = f"{short_side}p" if short_side else "?"

            ranges = plan_split_ranges(total_dur, float(minutes) * 60.0)
            parts_dir = work_dir / "parts"
            parts_dir.mkdir(parents=True, exist_ok=True)
            can_copy = not meta["vcodec"] or (meta["vcodec"] == "h264" and meta["acodec"] in ("aac", ""))
            total = len(ranges)
            min_s = _fmt_minutes(minutes)
            _reply(
                token, chat,
                f"✂️ Đã tải xong <b>{notify.esc(notify.short(title, 180))}</b> "
                f"({_fmt_mmss(total_dur)}, {notify.esc(qual_label)}). Đang cắt &amp; gửi lần lượt <b>{total} part</b> ({min_s} phút/part)…",
            )
            for idx, (start, end) in enumerate(ranges, 1):
                out = parts_dir / f"part_{idx:02d}_of_{total:02d}.mp4"
                try:
                    part = _cut_single_part(src, out, start, end, idx, total, meta, can_copy, max_part_bytes=max_part_bytes)
                    dim = f" ({part['width']}×{part['height']})" if (part["width"] and part["height"]) else ""
                    cap = (
                        f"🎬 <b>Part {part['index']}/{part['total']}</b> · {_fmt_mmss(part['start'])}–{_fmt_mmss(part['end'])}\n"
                        f"{notify.esc(notify.short(title, 200))}\n"
                        f"📐 {notify.esc(qual_label)}{dim} · {part['size_bytes'] / (1024 * 1024):.1f} MB"
                    )
                    notify.send_video(
                        token, chat, part["path"],
                        caption=cap, width=part["width"], height=part["height"], duration=part["duration"],
                    )
                finally:
                    out.unlink(missing_ok=True)
                if idx < total:
                    time.sleep(0.5)
            if total > 1:
                _reply(token, chat, f"✅ Đã gửi đủ <b>{total}/{total} part</b> ({min_s} phút/part).")
        except Exception as exc:  # noqa: BLE001
            logger.exception("tele_commands: chia part YouTube (%s) lỗi", url)
            _reply(token, chat, f"❌ Chia part YouTube lỗi: {notify.esc(notify.short(exc, 300))}")
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


def _send(token: str, chat: str, payload: Dict[str, Any], edit_id: Optional[int] = None) -> None:
    try:
        notify._api(token, "editMessageText" if edit_id else "sendMessage",
                    {"chat_id": chat, "parse_mode": "HTML", **({"message_id": edit_id} if edit_id else {}), **payload})
    except notify.TelegramError as exc:
        logger.warning("tele_commands: gửi danh sách lỗi: %s", exc)


def _reply(token: str, chat: str, text: str) -> None:
    try:
        notify.send_message(token, chat, notify.sanitize(text))
    except notify.TelegramError as exc:
        logger.warning("tele_commands: trả lời lỗi: %s", exc)


def _run(token: str, chat: str, name: str, args: List[str]) -> None:
    with JOBS:
        try:
            text = COMMANDS[name](args)
        except Exception as exc:  # noqa: BLE001 — lỗi gì cũng báo lại cho người ra lệnh
            logger.exception("tele_commands: /%s lỗi", name)
            text = f"❌ /{name} lỗi: {notify.esc(notify.short(exc, 300))}"
    _reply(token, chat, text)


def handle_update(upd: Dict[str, Any], cfg: Dict[str, Any], now: float, spawn=None) -> Optional[str]:
    """Xử lý 1 update; trả tên lệnh đã nhận (để test) hoặc None."""
    cb = upd.get("callback_query") or {}
    msg = upd.get("message") or cb.get("message") or {}
    chat = str((msg.get("chat") or {}).get("id") or "")
    if not chat:
        return None
    if chat not in cfg["chats"]:  # chỉ chat đã cấu hình được ra lệnh / bấm nút
        logger.warning("tele_commands: bỏ lệnh từ chat lạ %s", chat)
        return None
    spawn = spawn or (lambda f, *a: threading.Thread(target=f, args=a, daemon=True).start())
    if cb:
        try:
            notify._api(cfg["token"], "answerCallbackQuery", {"callback_query_id": cb.get("id", "")})
        except notify.TelegramError:
            pass  # nút quá cũ: vẫn xử lý
        kind, _, rest = str(cb.get("data") or "").partition(":")
        if kind == "a":  # chuyển trang danh sách
            page, _, flt = rest.partition(":")
            _send(cfg["token"], chat, acc_page(flt, int(page) if page.isdigit() else 0), edit_id=msg.get("message_id"))
            return "acc"
        if kind == "up":
            uid, _, tail = rest.partition(":")
            page_s, _, flt = tail.partition(":")
            if not _get_pending(uid, chat):
                _send(cfg["token"], chat, {"text": "Phiên chọn kênh đã hết hạn hoặc đã xử lý."}, edit_id=msg.get("message_id"))
                return None
            _send(cfg["token"], chat, _upload_picker(uid, flt, int(page_s) if page_s.isdigit() else 0), edit_id=msg.get("message_id"))
            return "upload_page"
        if kind == "uc":
            _pop_pending(rest, chat)
            _send(cfg["token"], chat, {"text": "❌ Đã huỷ đăng video."}, edit_id=msg.get("message_id"))
            return "upload_cancel"
        if kind == "u":
            uid, _, cid_s = rest.partition(":")
            if cid_s.isdigit():
                rec = _pop_pending(uid, chat)
                if not rec:
                    _send(cfg["token"], chat, {"text": "Phiên này đã được xử lý hoặc hết hạn."}, edit_id=msg.get("message_id"))
                    return None
                ch = resolve_channel(cid_s)
                label = f"#{cid_s}" + (f" @{notify.esc(ch['username'])}" if ch else "")
                _send(cfg["token"], chat, {"text": f"⏳ Đang tải video &amp; xếp đăng vào kênh {label}…"}, edit_id=msg.get("message_id"))
                spawn(_run_upload, cfg["token"], chat, int(cid_s), rec["media"], rec["caption"], uid)
                return "upload"
            return None
        if kind == "fp":
            uid, _, tail = rest.partition(":")
            page_s, _, flt = tail.partition(":")
            rec = _get_follow_pending(uid, chat)
            if not rec:
                _send(cfg["token"], chat, {"text": "Phiên chọn kênh Follow đã hết hạn hoặc đã xử lý."}, edit_id=msg.get("message_id"))
                return None
            _send(cfg["token"], chat, _follow_picker(uid, rec["target"], flt, int(page_s) if page_s.isdigit() else 0), edit_id=msg.get("message_id"))
            return "follow_page"
        if kind == "fc":
            _pop_follow_pending(rest, chat)
            _send(cfg["token"], chat, {"text": "❌ Đã huỷ Follow."}, edit_id=msg.get("message_id"))
            return "follow_cancel"
        if kind == "yc":
            _pop_split_pending(rest, chat)
            _send(cfg["token"], chat, {"text": "❌ Đã huỷ chia part YouTube."}, edit_id=msg.get("message_id"))
            return "yt_split_cancel"
        if kind == "ys":
            uid, _, tail = rest.partition(":")
            min_s, _, q_s = tail.partition(":")
            mins = parse_split_minutes(min_s)
            quality = "720" if q_s == "720" else "1080"
            if mins is None:
                return None
            rec = _pop_split_pending(uid, chat)
            if not rec:
                _send(cfg["token"], chat, {"text": "Phiên chia part này đã được xử lý hoặc hết hạn."}, edit_id=msg.get("message_id"))
                return None
            q_lbl = " · ⚡720p nhanh" if quality == "720" else ""
            _send(
                cfg["token"], chat,
                {"text": f"⏳ Đang tải YouTube &amp; chia mỗi <b>{_fmt_minutes(mins)} phút</b>{q_lbl}…"},
                edit_id=msg.get("message_id"),
            )
            if quality == "720":
                spawn(_run_yt_split, cfg["token"], chat, rec["url"], mins, "720")
            else:
                spawn(_run_yt_split, cfg["token"], chat, rec["url"], mins)
            return "yt_split"
        if kind == "f":
            uid, _, cid_s = rest.partition(":")
            if cid_s.isdigit():
                rec = _pop_follow_pending(uid, chat)
                if not rec:
                    _send(cfg["token"], chat, {"text": "Phiên này đã được xử lý hoặc hết hạn."}, edit_id=msg.get("message_id"))
                    return None
                ch = resolve_channel(cid_s)
                label = f"#{cid_s}" + (f" @{notify.esc(ch['username'])}" if ch else "")
                tgt_u = str(rec.get("target") or "")
                _send(cfg["token"], chat, {"text": f"⏳ Đang lấy kênh {label} đi Follow <b>@{notify.esc(tgt_u)}</b>…"}, edit_id=msg.get("message_id"))
                spawn(_run, cfg["token"], chat, "follow", [cid_s, "@" + tgt_u])
                return "follow"
            return None
        if kind == "g" and rest.isdigit():
            name, args = "gay", [rest]
        else:
            return None
    else:
        if now - int(msg.get("date") or 0) > MAX_AGE_S:
            return None
        media = _extract_video(msg)
        if media:
            ch, cap, err = _parse_upload_target(msg.get("caption") or "")
            if err:
                _reply(cfg["token"], chat, err)
                return "upload_err"
            if ch:
                uid = uuid.uuid4().hex[:6]
                _reply(cfg["token"], chat, f"⏳ Đang tải video &amp; xếp đăng vào kênh #{ch['id']} @{notify.esc(ch['username'])}…")
                spawn(_run_upload, cfg["token"], chat, ch["id"], media, cap, uid)
                return "upload"
            uid = _save_pending(chat, media, cap, now)
            _send(cfg["token"], chat, _upload_picker(uid, "", 0))
            return "upload_pick"

        text = (msg.get("text") or "").strip()
        reply_msg = msg.get("reply_to_message") or {}
        reply_media = _extract_video(reply_msg)
        if reply_media and text:
            ch, cap, err = _parse_upload_target(text)
            if err:
                _reply(cfg["token"], chat, err)
                return "upload_err"
            if ch:
                final_cap = cap if cap else str(reply_msg.get("caption") or "")
                uid = uuid.uuid4().hex[:6]
                _reply(cfg["token"], chat, f"⏳ Đang tải video &amp; xếp đăng vào kênh #{ch['id']} @{notify.esc(ch['username'])}…")
                spawn(_run_upload, cfg["token"], chat, ch["id"], reply_media, final_cap, uid)
                return "upload"

        mv, mu = LINK_VIDEO.search(text), LINK_USER.search(text)
        if not text.startswith("/"):
            dl = _extract_download_url(text)
            if dl:
                dl_url, dl_plat = dl
                dl_q = _extract_dl_quality(text)
                from bkt_web import multi_downloader
                q_msg = "⚡720p nhanh" if dl_q == "720" else "ưu tiên 1080p → 720p"
                _reply(cfg["token"], chat, f"⏳ Đang tải video {notify.esc(multi_downloader.label(dl_plat))} ({q_msg})…")
                if dl_q == "720":
                    spawn(_run_download, cfg["token"], chat, dl_url, dl_plat, "720")
                else:
                    spawn(_run_download, cfg["token"], chat, dl_url, dl_plat)
                return "dl"
            if not mu:
                return None
            if mv:
                name, args = "gayvideo", [mu.group(0), mv.group(1)]
            elif resolve_channel(mu.group(0)):
                name, args = "gay", [mu.group(0)]  # kênh nội bộ → check gậy
            else:
                tgt_u = mu.group(1)
                uid = _save_follow_pending(chat, tgt_u, now)
                _send(cfg["token"], chat, _follow_picker(uid, tgt_u))
                return "follow_pick"
        else:
            parts = text.split()
            name, args = parts[0][1:].split("@")[0].lower(), parts[1:]  # /gay@TenBot trong group
            if name == "acc":
                _send(cfg["token"], chat, acc_page(" ".join(args)))
                return "acc"
            if name in ("follow", "fl"):
                if not args:
                    _reply(cfg["token"], chat, "Cú pháp: /follow &lt;kênh&gt; &lt;link hoặc @user&gt; (hoặc dán thẳng link kênh TikTok vào chat)")
                    return "follow_err"
                if len(args) == 1:
                    import ssmatool_win_features as wf
                    parsed = wf.parse_tiktok_target_channel(args[0])
                    tgt_u = parsed.get("username") or ""
                    if not tgt_u:
                        _reply(cfg["token"], chat, f"❌ Không đọc được link hoặc @username TikTok đích hợp lệ: {notify.esc(args[0])}")
                        return "follow_err"
                    uid = _save_follow_pending(chat, tgt_u, now)
                    _send(cfg["token"], chat, _follow_picker(uid, tgt_u))
                    return "follow_pick"
                args = args[:2]
            if name in ("dl", "tai"):
                arg_text = " ".join(args)
                dl = _extract_download_url(arg_text)
                if not dl:
                    _reply(cfg["token"], chat, "Cú pháp: /dl &lt;link YouTube / Facebook / TikTok / Instagram&gt; [720p]")
                    return "dl_err"
                dl_url, dl_plat = dl
                dl_q = _extract_dl_quality(arg_text)
                from bkt_web import multi_downloader
                q_msg = "⚡720p nhanh" if dl_q == "720" else "ưu tiên 1080p → 720p"
                _reply(cfg["token"], chat, f"⏳ Đang tải video {notify.esc(multi_downloader.label(dl_plat))} ({q_msg})…")
                if dl_q == "720":
                    spawn(_run_download, cfg["token"], chat, dl_url, dl_plat, "720")
                else:
                    spawn(_run_download, cfg["token"], chat, dl_url, dl_plat)
                return "dl"
            if name == "gayvideo" and len(args) == 1 and LINK_VIDEO.search(args[0]):  # chỉ dán link video
                args = [LINK_USER.search(args[0]).group(0), args[0]]
            if name not in COMMANDS:
                _reply(cfg["token"], chat, HELP)
                return "help"
    _reply(cfg["token"], chat, f"⏳ Đang chạy /{name} {notify.esc(' '.join(args))}…")
    spawn(_run, cfg["token"], chat, name, args)
    return name


def poll_once() -> int:
    cfg = notify.config()
    if not cfg["token"] or not cfg["chats"]:
        notify.STOP.wait(60)
        return 0
    conn = notify._conn()
    try:
        offset = notify._state_get(conn, OFFSET_KEY)
        if not offset:  # lần đầu: bỏ qua tin cũ, chỉ nhận lệnh từ giờ
            last = notify._api(cfg["token"], "getUpdates", {"offset": -1})["result"]
            offset = str(last[-1]["update_id"] + 1) if last else "0"
            notify._state_set(conn, OFFSET_KEY, offset)
            conn.commit()
        updates = notify._api(cfg["token"], "getUpdates", {"offset": offset, "timeout": POLL_S,
                                                            "allowed_updates": '["message", "callback_query"]'},
                              timeout=POLL_S + 15)["result"]
        for u in updates:
            notify._state_set(conn, OFFSET_KEY, str(u["update_id"] + 1))  # lưu trước: lệnh lỗi không chạy lại mãi
            conn.commit()
            handle_update(u, cfg, time.time())
        return len(updates)
    finally:
        conn.close()


def follow_bot_config() -> Dict[str, Any]:
    from bkt_web import key_vault
    base = notify.config()
    tok = key_vault.get_key(FOLLOW_BOT_KEY) or os.environ.get("TOKMATRIX_TELEGRAM_FOLLOW_TOKEN", "")
    return {"token": tok, "chats": base["chats"]}


def _route_yt_split_text(text: str, cfg: Dict[str, Any], chat: str, now: float, spawn: Callable[..., Any]) -> Optional[str]:
    dl = _extract_download_url(text)
    if not dl or dl[1] != "youtube":
        return None
    yt_url = dl[0]
    m_url = URL_RE.search(text)
    rem = (text[:m_url.start()] + " " + text[m_url.end():]).strip() if m_url else ""
    if not rem:
        uid = _save_split_pending(chat, yt_url, now)
        _send(cfg["token"], chat, _split_picker(uid, yt_url))
        return "yt_split_pick"
    spec = parse_split_spec(rem)
    if spec is None:
        _reply(cfg["token"], chat, "❌ Số phút không hợp lệ (nhập từ 0.1 đến 180 phút, vd: <code>3</code> hoặc <code>3 720p</code>).")
        return "yt_split_err"
    mins, quality = spec
    q_lbl = " · ⚡720p nhanh" if quality == "720" else ""
    _reply(cfg["token"], chat, f"⏳ Đang tải YouTube &amp; chia mỗi <b>{_fmt_minutes(mins)} phút</b>{q_lbl}…")
    if quality == "720":
        spawn(_run_yt_split, cfg["token"], chat, yt_url, mins, "720")
    else:
        spawn(_run_yt_split, cfg["token"], chat, yt_url, mins)
    return "yt_split"


def handle_follow_bot_update(upd: Dict[str, Any], cfg: Dict[str, Any], now: float, spawn=None) -> Optional[str]:
    """Xử lý 1 update cho bot chuyên Follow (@tok_follow_bot); trả tên hành động hoặc None."""
    cb = upd.get("callback_query") or {}
    msg = upd.get("message") or cb.get("message") or {}
    chat = str((msg.get("chat") or {}).get("id") or "")
    if not chat:
        return None
    if chat not in cfg["chats"]:
        logger.warning("tele_commands(follow-bot): bỏ lệnh từ chat lạ %s", chat)
        return None
    if cb:
        return handle_update(upd, cfg, now, spawn=spawn)
    if now - int(msg.get("date") or 0) > MAX_AGE_S:
        return None
    text = (msg.get("text") or "").strip()
    if not text:
        return None
    spawn = spawn or (lambda f, *a: threading.Thread(target=f, args=a, daemon=True).start())

    if text.startswith("/"):
        parts = text.split()
        name, args = parts[0][1:].split("@")[0].lower(), parts[1:]
        if name in ("start", "help"):
            _reply(cfg["token"], chat, FOLLOW_HELP)
            return "help"
        if name == "acc":
            _send(cfg["token"], chat, acc_page(" ".join(args), exclude_countries=_drive_only_countries()))
            return "acc"
        if name == "logs":
            _reply(cfg["token"], chat, "⏳ Đang đọc lịch sử Follow…")
            spawn(_run, cfg["token"], chat, "logs", args)
            return "logs"
        if name in ("follow", "fl"):
            return handle_update(upd, cfg, now, spawn=spawn)
        if name in ("split", "cut"):
            routed = _route_yt_split_text(" ".join(args), cfg, chat, now, spawn)
            if routed:
                return routed
            _reply(cfg["token"], chat, "Dùng: <code>/split &lt;link YouTube&gt; [số phút]</code> (vd <code>/split https://youtu.be/xxx 3</code>).")
            return "yt_split_err"
        _reply(cfg["token"], chat, FOLLOW_HELP)
        return "help"

    routed_yt = _route_yt_split_text(text, cfg, chat, now, spawn)
    if routed_yt:
        return routed_yt

    spec_only = parse_split_spec(text)
    if spec_only is not None:
        rec = _pop_latest_split_pending(chat, now)
        if rec and rec.get("url"):
            mins_only, quality = spec_only
            q_lbl = " · ⚡720p nhanh" if quality == "720" else ""
            _reply(cfg["token"], chat, f"⏳ Đang tải YouTube &amp; chia mỗi <b>{_fmt_minutes(mins_only)} phút</b>{q_lbl}…")
            if quality == "720":
                spawn(_run_yt_split, cfg["token"], chat, rec["url"], mins_only, "720")
            else:
                spawn(_run_yt_split, cfg["token"], chat, rec["url"], mins_only)
            return "yt_split"

    import ssmatool_win_features as wf
    parts = text.split()
    if len(parts) == 2 and not URL_RE.match(parts[0]):
        ch = resolve_channel(parts[0])
        parsed_2 = wf.parse_tiktok_target_channel(parts[1])
        if ch and parsed_2.get("username"):
            _reply(
                cfg["token"],
                chat,
                f"⏳ Đang lấy #{ch['id']} @{notify.esc(ch['username'])} đi Follow <b>@{notify.esc(parsed_2['username'])}</b>…",
            )
            spawn(_run, cfg["token"], chat, "follow", [str(ch["id"]), parts[1]])
            return "follow"

    m_url = URL_RE.search(text)
    candidate = m_url.group(0).rstrip(".,!?;:)>]}\"'") if m_url else text
    parsed = wf.parse_tiktok_target_channel(candidate)
    if not parsed.get("username"):
        m_at = re.search(r"@([A-Za-z0-9._-]+)", text)
        if m_at:
            parsed = wf.parse_tiktok_target_channel(m_at.group(1))
    tgt_u = parsed.get("username") or ""
    if tgt_u:
        uid = _save_follow_pending(chat, tgt_u, now)
        _send(cfg["token"], chat, _follow_picker(uid, tgt_u))
        return "follow_pick"

    _reply(cfg["token"], chat, "Dán link kênh / link video TikTok hoặc @username để chọn acc Follow ngay (gõ /help xem hướng dẫn).")
    return "follow_err"


def poll_follow_bot_once() -> int:
    cfg = follow_bot_config()
    if not cfg["token"] or not cfg["chats"]:
        notify.STOP.wait(60)
        return 0
    conn = notify._conn()
    try:
        offset = notify._state_get(conn, FOLLOW_OFFSET_KEY)
        if not offset:
            last = notify._api(cfg["token"], "getUpdates", {"offset": -1})["result"]
            if last:
                last_msg = last[-1].get("message") or (last[-1].get("callback_query") or {}).get("message") or {}
                age = time.time() - int(last_msg.get("date") or 0)
                offset = str(last[-1]["update_id"]) if age <= MAX_AGE_S else str(last[-1]["update_id"] + 1)
            else:
                offset = "0"
            notify._state_set(conn, FOLLOW_OFFSET_KEY, offset)
            conn.commit()
        updates = notify._api(
            cfg["token"],
            "getUpdates",
            {"offset": offset, "timeout": POLL_S, "allowed_updates": '["message", "callback_query"]'},
            timeout=POLL_S + 15,
        )["result"]
        for u in updates:
            notify._state_set(conn, FOLLOW_OFFSET_KEY, str(u["update_id"] + 1))
            conn.commit()
            handle_follow_bot_update(u, cfg, time.time())
        return len(updates)
    finally:
        conn.close()
