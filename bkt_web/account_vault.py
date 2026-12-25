"""Tab "Tài khoản & OTP": xem ID, Pass TikTok, Mail, 2FA và lấy mã Mail OTP / mã 2FA trực tiếp trên web.

Gộp dữ liệu từ `channels` (+ bổ sung từ `TikTokAccounts`, `tiktok_staged_accounts`, `fb_email_store` và `note`),
tái sử dụng `SecretStore`, `browser_engine.get_2fa` và các mail client trong `mail_otp`.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, HTTPException

try:
    from bkt_web import account_pacing, browser_engine, paths
    from bkt_web.db_utils import connect_db
    from bkt_web.security import SecretStore
except ImportError:
    import account_pacing  # type: ignore
    import browser_engine  # type: ignore
    import paths  # type: ignore
    from db_utils import connect_db  # type: ignore
    from security import SecretStore  # type: ignore

router = APIRouter(tags=["account_vault"])

_ZERO_VIEW_MARKS = ("HẠN CHẾ 0VIEW", "HẠN CHẾ ALL 0VIEW")
_DEAD_STATUSES = ("THÙNG RÁC", "DIE")


def _is_zero_view(status: str) -> bool:
    s = str(status or "").strip().upper()
    return s in _ZERO_VIEW_MARKS or "0VIEW" in s or "0 VIEW" in s


def _is_trash(status: str) -> bool:
    return "THÙNG RÁC" in str(status or "").strip().upper()


def _is_dead(status: str) -> bool:
    s = str(status or "").strip().upper()
    return s in _DEAD_STATUSES or "DIE" in s or "SUSPEND" in s or "THÙNG RÁC" in s

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_TWOFA_NOTE_RE = re.compile(r"2FA\s*[:=]\s*([A-Z2-7 ]{12,64})", re.I)
_NOTE_ORIG_USER_RE = re.compile(r"^\s*@?([A-Za-z0-9._]{3,36})(?=\s|$|\||\[|\(|\))")
_IGNORE_NOTE_PREFIXES = {"reup", "kenh", "acc", "bio"}
_COOKIE_ID_RE = re.compile(r"(?:^|[;\s])(uid_tt|uid_tt_ss|sessionid|sessionid_ss)=([^;\s]+)")
_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
_OTP_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_OTP_FALLBACK_RE = re.compile(r"(?<!\d)(\d{5,8})(?!\d)")

_STORE_CACHE: Optional[SecretStore] = None


def _secret_store() -> SecretStore:
    global _STORE_CACHE
    if _STORE_CACHE is None or _STORE_CACHE.key_path != paths.SECRET_KEY_PATH:
        _STORE_CACHE = SecretStore(paths.SECRET_KEY_PATH)
    return _STORE_CACHE


def _decrypt(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    try:
        return _secret_store().decrypt(s)
    except Exception:
        # Không trả chuỗi mã hoá vỡ ra UI nếu lệch key
        return "" if s.startswith("enc:v1:") else s


def _norm_2fa(raw: str) -> str:
    s = re.sub(r"\s+", "", str(raw or "")).upper()
    return s if len(s) >= 12 and re.fullmatch(r"[A-Z2-7=]+", s) else ""


def _mail_provider(email: str, refresh_token: str = "") -> str:
    low = (email or "").strip().lower()
    if not low or "@" not in low:
        return ""
    if low.endswith("@mailforspam.com"):
        return "mailforspam"
    if low.endswith("@5phut.online"):
        return "5phut"
    if refresh_token:
        return "oauth2"
    return "manual"


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return bool(row)


def _table_cols(conn: sqlite3.Connection, name: str) -> set:
    if not _table_exists(conn, name):
        return set()
    return {r[1] for r in conn.execute(f"PRAGMA table_info({name})").fetchall()}


def _orig_user_from_note(note: str) -> str:
    m = _NOTE_ORIG_USER_RE.match(str(note or ""))
    if not m:
        return ""
    cand = m.group(1).strip().lstrip("@").lower()
    return "" if not cand or cand in _IGNORE_NOTE_PREFIXES else cand


def _extract_cookie_ids(raw_cookie: Any, encrypted: bool = True) -> Tuple[str, str]:
    if not raw_cookie:
        return "", ""
    s = _decrypt(raw_cookie) if encrypted else str(raw_cookie).strip()
    if not s:
        return "", ""
    uid = ""
    sid = ""
    if s.startswith("["):
        try:
            for item in json.loads(s):
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "")
                if name in ("uid_tt", "uid_tt_ss") and not uid:
                    uid = str(item.get("value") or "").strip()
                elif name in ("sessionid", "sessionid_ss") and not sid:
                    sid = str(item.get("value") or "").strip()
        except ValueError:
            pass
    if not uid or not sid:
        for m in _COOKIE_ID_RE.finditer(s):
            k, v = m.group(1), m.group(2).strip()
            if k.startswith("uid_tt") and not uid:
                uid = v
            elif k.startswith("sessionid") and not sid:
                sid = v
    return uid, sid


def _load_aux_maps(conn: sqlite3.Connection) -> Dict[str, Dict[Any, Dict[str, Any]]]:
    conn.row_factory = sqlite3.Row
    ta_by_u: Dict[str, Dict[str, Any]] = {}
    ta_by_uid: Dict[str, Dict[str, Any]] = {}
    ta_by_sid: Dict[str, Dict[str, Any]] = {}
    ta_cols = _table_cols(conn, "TikTokAccounts")
    if ta_cols:
        sel_ck = "COALESCE(Cookie,'')" if "Cookie" in ta_cols else "''"
        for r in conn.execute(
            f"SELECT Id, Uid, Pass, TwoFA, Mail, PassMail, Country, TrangThai, GhiChu, {sel_ck} AS Cookie "
            f"FROM TikTokAccounts"
        ).fetchall():
            d = dict(r)
            u = str(d.get("Uid") or "").strip().lstrip("@").lower()
            if u:
                ta_by_u[u] = d
            uid, sid = _extract_cookie_ids(d.get("Cookie"))
            if uid:
                ta_by_uid[uid] = d
            if sid:
                ta_by_sid[sid] = d

    sa_by_ch: Dict[int, Dict[str, Any]] = {}
    sa_by_u: Dict[str, Dict[str, Any]] = {}
    sa_by_uid: Dict[str, Dict[str, Any]] = {}
    sa_by_sid: Dict[str, Dict[str, Any]] = {}
    sa_cols = _table_cols(conn, "tiktok_staged_accounts")
    if sa_cols:
        sel_ck = "COALESCE(cookie,'')" if "cookie" in sa_cols else "''"
        sel_sid = "COALESCE(session_id,'')" if "session_id" in sa_cols else "''"
        for r in conn.execute(
            f"SELECT id, username, password, email, pass_mail, refresh_token, client_id, code2fa, "
            f"country, stage_status, approved_channel_id, {sel_ck} AS cookie, {sel_sid} AS session_id "
            f"FROM tiktok_staged_accounts ORDER BY id DESC"
        ).fetchall():
            d = dict(r)
            if d.get("approved_channel_id"):
                sa_by_ch.setdefault(int(d["approved_channel_id"]), d)
            u = str(d.get("username") or "").strip().lstrip("@").lower()
            if u:
                sa_by_u.setdefault(u, d)
            uid, sid = _extract_cookie_ids(d.get("cookie"))
            if not sid and d.get("session_id"):
                sid = _decrypt(d.get("session_id"))
            if uid:
                sa_by_uid.setdefault(uid, d)
            if sid:
                sa_by_sid.setdefault(sid, d)

    es_by_mail: Dict[str, Dict[str, Any]] = {}
    if _table_exists(conn, "fb_email_store"):
        for r in conn.execute("SELECT email, pass_mail, refresh_token, client_id FROM fb_email_store").fetchall():
            d = dict(r)
            em = str(d.get("email") or "").strip().lower()
            if em:
                es_by_mail[em] = d

    return {
        "ta_by_u": ta_by_u,
        "ta_by_uid": ta_by_uid,
        "ta_by_sid": ta_by_sid,
        "sa_by_ch": sa_by_ch,
        "sa_by_u": sa_by_u,
        "sa_by_uid": sa_by_uid,
        "sa_by_sid": sa_by_sid,
        "es_by_mail": es_by_mail,
    }


def _resolve_records(conn: sqlite3.Connection, source: str = "channels") -> List[Dict[str, Any]]:
    """Trả danh sách record nội bộ (gồm cả refresh_token/client_id để server gọi API mail)."""
    conn.row_factory = sqlite3.Row
    aux = _load_aux_maps(conn)
    ta_by_u, ta_by_uid, ta_by_sid = aux["ta_by_u"], aux["ta_by_uid"], aux["ta_by_sid"]
    sa_by_ch, sa_by_u, sa_by_uid, sa_by_sid = aux["sa_by_ch"], aux["sa_by_u"], aux["sa_by_uid"], aux["sa_by_sid"]
    es_by_mail = aux["es_by_mail"]
    out: List[Dict[str, Any]] = []
    seen_users: set = set()
    seen_uids: set = set()

    def _finish_mail(email: str, pass_mail: str, rt: str, cid: str) -> Tuple[str, str, str, str]:
        em = (email or "").strip()
        es = es_by_mail.get(em.lower()) or {}
        eff_pm = pass_mail or _decrypt(es.get("pass_mail"))
        eff_rt = rt or _decrypt(es.get("refresh_token"))
        eff_cid = cid or str(es.get("client_id") or "").strip()
        return em, eff_pm, eff_rt, eff_cid

    if source in ("channels", "all") and _table_exists(conn, "channels"):
        # Đồng bộ phân loại Acc sống ổn / Acc bị Shadowban từ đúng nguồn của tab Channels
        try:
            hmap = account_pacing.channel_health_map(conn=conn)
        except Exception:
            hmap = {}
        cols = _table_cols(conn, "channels")
        sel_rt = "COALESCE(mail_refresh_token,'')" if "mail_refresh_token" in cols else "''"
        sel_cid = "COALESCE(mail_client_id,'')" if "mail_client_id" in cols else "''"
        sel_ck = "COALESCE(cookie,'')" if "cookie" in cols else "''"
        rows = conn.execute(
            f"SELECT id, COALESCE(username,'') AS username, COALESCE(country,'') AS country, "
            f"COALESCE(status,'') AS status, COALESCE(password,'') AS password, "
            f"COALESCE(raise_config,'') AS raise_config, COALESCE(note,'') AS note, "
            f"{sel_rt} AS mail_refresh_token, {sel_cid} AS mail_client_id, {sel_ck} AS cookie "
            f"FROM channels ORDER BY id ASC"
        ).fetchall()
        for r in rows:
            cid = int(r["id"])
            uname = str(r["username"] or "").strip()
            ulow = uname.lstrip("@").lower()
            note = str(r["note"] or "")
            orig_u = _orig_user_from_note(note)
            uid, sid = _extract_cookie_ids(r["cookie"])

            ta = (
                ta_by_u.get(ulow)
                or (ta_by_u.get(orig_u) if orig_u else None)
                or (ta_by_uid.get(uid) if uid else None)
                or (ta_by_sid.get(sid) if sid else None)
                or {}
            )
            sa = (
                sa_by_ch.get(cid)
                or sa_by_u.get(ulow)
                or (sa_by_u.get(orig_u) if orig_u else None)
                or (sa_by_uid.get(uid) if uid else None)
                or (sa_by_sid.get(sid) if sid else None)
                or {}
            )
            for cand_u in (
                ulow,
                orig_u,
                str(ta.get("Uid") or "").strip().lstrip("@").lower(),
                str(sa.get("username") or "").strip().lstrip("@").lower(),
            ):
                if cand_u:
                    seen_users.add(cand_u)
            if uid:
                seen_uids.add(uid)

            rc: Dict[str, Any] = {}
            try:
                if str(r["raise_config"]).startswith("{"):
                    rc = json.loads(r["raise_config"])
            except ValueError:
                pass
            m_em = _EMAIL_RE.search(note)
            m_2fa = _TWOFA_NOTE_RE.search(note)

            pw = _decrypt(r["password"]) or _decrypt(ta.get("Pass")) or _decrypt(sa.get("password"))
            raw_em = str(rc.get("email") or ta.get("Mail") or sa.get("email") or (m_em.group(0) if m_em else "")).strip()
            raw_pm = _decrypt(ta.get("PassMail")) or _decrypt(sa.get("pass_mail"))
            raw_rt = _decrypt(r["mail_refresh_token"]) or _decrypt(sa.get("refresh_token"))
            raw_mcid = str(r["mail_client_id"] or sa.get("client_id") or "").strip()
            em, pm, rt, mcid = _finish_mail(raw_em, raw_pm, raw_rt, raw_mcid)

            twofa = _norm_2fa(
                _decrypt(ta.get("TwoFA"))
                or _decrypt(sa.get("code2fa"))
                or str(rc.get("code2fa") or rc.get("twofa") or "")
                or (m_2fa.group(1) if m_2fa else "")
            )
            prov = _mail_provider(em, rt)
            st_str = str(r["status"] or "")
            if _is_trash(st_str):
                continue
            h = hmap.get(cid) or {}
            h_state = str(h.get("health_state") or ("dead" if _is_dead(st_str) else "healthy"))
            is_sb = bool(h.get("is_shadowbanned"))
            is_healthy = bool(h.get("is_healthy")) if h else (h_state == "healthy")
            is_dead = h_state == "dead"
            if h_state == "shadowban_soaking":
                h_reason = str(h.get("rest_reason") or "Đang ngâm VPN 24h")
            elif h_state == "shadowban":
                cnt = int(h.get("consecutive_shadowbans") or h.get("flop_videos") or 1)
                h_reason = f"Cờ Shadowban ({cnt} bài)"
            else:
                h_reason = ""
            out.append({
                "key": f"channels:{cid}",
                "source": "channels",
                "id": cid,
                "username": uname,
                "original_username": orig_u if (orig_u and orig_u != ulow) else "",
                "country": str(r["country"] or "").upper(),
                "status": st_str,
                "health_state": h_state,
                "health_reason": h_reason,
                "rest_until": int(h.get("rest_until") or 0),
                "is_healthy": is_healthy,
                "is_shadowbanned": is_sb,
                "is_zero_view": is_sb,
                "is_dead": is_dead,
                "password": pw,
                "email": em,
                "pass_mail": pm,
                "mail_provider": prov,
                "can_get_mail": prov in ("mailforspam", "5phut", "oauth2"),
                "twofa": twofa,
                "has_2fa": bool(twofa),
                "totp_code": (browser_engine.get_2fa(twofa) or "") if twofa else "",
                "_refresh_token": rt,
                "_client_id": mcid,
            })

    if source in ("staged", "all") and _table_exists(conn, "tiktok_staged_accounts"):
        sa_cols = _table_cols(conn, "tiktok_staged_accounts")
        sel_ck = "COALESCE(cookie,'')" if "cookie" in sa_cols else "''"
        for r in conn.execute(
            f"SELECT id, COALESCE(username,'') AS username, COALESCE(country,'') AS country, "
            f"COALESCE(stage_status,'') AS status, COALESCE(password,'') AS password, "
            f"COALESCE(email,'') AS email, COALESCE(pass_mail,'') AS pass_mail, "
            f"COALESCE(refresh_token,'') AS refresh_token, COALESCE(client_id,'') AS client_id, "
            f"COALESCE(code2fa,'') AS code2fa, approved_channel_id, {sel_ck} AS cookie "
            f"FROM tiktok_staged_accounts ORDER BY id DESC"
        ).fetchall():
            uname = str(r["username"] or "").strip()
            ulow = uname.lstrip("@").lower()
            uid, _ = _extract_cookie_ids(r["cookie"])
            if source == "all" and ((ulow and ulow in seen_users) or (uid and uid in seen_uids)):
                continue
            if ulow:
                seen_users.add(ulow)
            if uid:
                seen_uids.add(uid)
            em, pm, rt, mcid = _finish_mail(
                str(r["email"] or ""), _decrypt(r["pass_mail"]), _decrypt(r["refresh_token"]), str(r["client_id"] or "")
            )
            twofa = _norm_2fa(_decrypt(r["code2fa"]))
            prov = _mail_provider(em, rt)
            sid = int(r["id"])
            st_str = str(r["status"] or "")
            if _is_trash(st_str):
                continue
            is_dead = _is_dead(st_str)
            is_sb = _is_zero_view(st_str) and not is_dead
            is_healthy = not is_sb and not is_dead
            out.append({
                "key": f"staged:{sid}",
                "source": "staged",
                "id": sid,
                "username": uname,
                "original_username": "",
                "country": str(r["country"] or "").upper(),
                "status": st_str,
                "health_state": "dead" if is_dead else ("shadowban" if is_sb else "healthy"),
                "health_reason": "",
                "rest_until": 0,
                "is_healthy": is_healthy,
                "is_shadowbanned": is_sb,
                "is_zero_view": is_sb,
                "is_dead": is_dead,
                "password": _decrypt(r["password"]),
                "email": em,
                "pass_mail": pm,
                "mail_provider": prov,
                "can_get_mail": prov in ("mailforspam", "5phut", "oauth2"),
                "twofa": twofa,
                "has_2fa": bool(twofa),
                "totp_code": (browser_engine.get_2fa(twofa) or "") if twofa else "",
                "_refresh_token": rt,
                "_client_id": mcid,
            })

    if source in ("tiktok_accounts", "all") and _table_exists(conn, "TikTokAccounts"):
        ta_cols = _table_cols(conn, "TikTokAccounts")
        sel_ck = "COALESCE(Cookie,'')" if "Cookie" in ta_cols else "''"
        for r in conn.execute(
            f"SELECT Id, COALESCE(Uid,'') AS Uid, COALESCE(Country,'') AS Country, "
            f"COALESCE(TrangThai,'') AS TrangThai, COALESCE(Pass,'') AS Pass, "
            f"COALESCE(TwoFA,'') AS TwoFA, COALESCE(Mail,'') AS Mail, COALESCE(PassMail,'') AS PassMail, "
            f"{sel_ck} AS Cookie "
            f"FROM TikTokAccounts ORDER BY Id DESC"
        ).fetchall():
            uname = str(r["Uid"] or "").strip()
            ulow = uname.lstrip("@").lower()
            uid, _ = _extract_cookie_ids(r["Cookie"])
            if source == "all" and ((ulow and ulow in seen_users) or (uid and uid in seen_uids)):
                continue
            em, pm, rt, mcid = _finish_mail(str(r["Mail"] or ""), _decrypt(r["PassMail"]), "", "")
            twofa = _norm_2fa(_decrypt(r["TwoFA"]))
            prov = _mail_provider(em, rt)
            tid = int(r["Id"])
            st_str = str(r["TrangThai"] or "")
            if _is_trash(st_str):
                continue
            is_dead = _is_dead(st_str)
            is_sb = _is_zero_view(st_str) and not is_dead
            is_healthy = not is_sb and not is_dead
            out.append({
                "key": f"tiktok_accounts:{tid}",
                "source": "tiktok_accounts",
                "id": tid,
                "username": uname,
                "original_username": "",
                "country": str(r["Country"] or "").upper(),
                "status": st_str,
                "health_state": "dead" if is_dead else ("shadowban" if is_sb else "healthy"),
                "health_reason": "",
                "rest_until": 0,
                "is_healthy": is_healthy,
                "is_shadowbanned": is_sb,
                "is_zero_view": is_sb,
                "is_dead": is_dead,
                "password": _decrypt(r["Pass"]),
                "email": em,
                "pass_mail": pm,
                "mail_provider": prov,
                "can_get_mail": prov in ("mailforspam", "5phut", "oauth2"),
                "twofa": twofa,
                "has_2fa": bool(twofa),
                "totp_code": (browser_engine.get_2fa(twofa) or "") if twofa else "",
                "_refresh_token": rt,
                "_client_id": mcid,
            })

    return out


def _public_row(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def _find_record(conn: sqlite3.Connection, source: str, rec_id: int) -> Optional[Dict[str, Any]]:
    src = source if source in ("channels", "staged", "tiktok_accounts") else "channels"
    for rec in _resolve_records(conn, source=src):
        if int(rec["id"]) == int(rec_id):
            return rec
    return None


@router.get("/api/account-vault")
def api_account_vault(source: str = "channels"):
    src = source if source in ("channels", "staged", "tiktok_accounts", "all") else "channels"
    conn = connect_db(paths.DB_PATH)
    try:
        recs = _resolve_records(conn, source=src)
    finally:
        conn.close()
    rows = [_public_row(r) for r in recs]
    countries = sorted({r["country"] for r in rows if r["country"]})
    sb_cnt = sum(1 for r in rows if r["is_shadowbanned"])
    counts = {
        "total": len(rows),
        "healthy": sum(1 for r in rows if r["is_healthy"]),
        "shadowban": sb_cnt,
        "zero_view": sb_cnt,
        "dead": sum(1 for r in rows if r["is_dead"]),
        "with_pass": sum(1 for r in rows if r["password"]),
        "with_mail": sum(1 for r in rows if r["email"]),
        "can_get_mail": sum(1 for r in rows if r["can_get_mail"]),
        "with_2fa": sum(1 for r in rows if r["has_2fa"]),
    }
    return {
        "source": src,
        "server_time": int(time.time()),
        "rows": rows,
        "countries": countries,
        "counts": counts,
    }


def _load_txt_credential_maps(txt_paths: List[Path], ch_pw_counts: Dict[str, int]) -> Dict[str, Dict[str, Dict[str, str]]]:
    by_u: Dict[str, Dict[str, str]] = {}
    by_uid: Dict[str, Dict[str, str]] = {}
    by_sid: Dict[str, Dict[str, str]] = {}
    pw_identities: Dict[str, Dict[Tuple[str, str], Dict[str, str]]] = {}

    for p in txt_paths:
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            parts = [part.strip() for part in line.strip().split("|")]
            if len(parts) < 6 or "@" not in parts[2]:
                continue
            u = parts[0].lstrip("@").lower()
            pw = parts[1]
            em = parts[2]
            pm = parts[3]
            rt = parts[4] if len(parts[4]) > 40 else ""
            mcid = parts[5] if _UUID_RE.fullmatch(parts[5]) else ""
            ck = parts[6] if len(parts) > 6 else ""
            rec = {
                "username": u,
                "password": pw,
                "email": em,
                "pass_mail": pm,
                "refresh_token": rt,
                "client_id": mcid,
                "source": p.name,
            }
            if u:
                by_u.setdefault(u, rec)
            uid, sid = _extract_cookie_ids(ck, encrypted=False)
            if uid:
                by_uid.setdefault(uid, rec)
            if sid:
                by_sid.setdefault(sid, rec)
            if pw:
                pw_identities.setdefault(pw, {})[(u, em.lower())] = rec

    by_unique_pw: Dict[str, Dict[str, str]] = {}
    for pw, id_map in pw_identities.items():
        if len(id_map) == 1 and ch_pw_counts.get(pw, 0) == 1:
            by_unique_pw[pw] = next(iter(id_map.values()))
    return {"by_u": by_u, "by_uid": by_uid, "by_sid": by_sid, "by_unique_pw": by_unique_pw}


def sync_channels_credentials(
    conn: Optional[sqlite3.Connection] = None,
    txt_paths: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """Đồng bộ đầy đủ thông tin đăng nhập (Pass, Mail, OAuth2, 2FA) cho mọi kênh active từ DB phụ và file tài khoản."""
    own_conn = conn is None
    if conn is None:
        conn = connect_db(paths.DB_PATH)
    try:
        conn.row_factory = sqlite3.Row
        ch_cols = _table_cols(conn, "channels")
        if not ch_cols:
            return {
                "ok": True, "synced_channels": 0, "updated_channels": 0,
                "updated_passwords": 0, "updated_emails": 0, "updated_tokens": 0,
                "updated_2fa": 0, "upserted_mail_store": 0, "message": "Không có bảng channels",
            }

        aux = _load_aux_maps(conn)
        ta_by_u, ta_by_uid, ta_by_sid = aux["ta_by_u"], aux["ta_by_uid"], aux["ta_by_sid"]
        sa_by_ch, sa_by_u, sa_by_uid, sa_by_sid = aux["sa_by_ch"], aux["sa_by_u"], aux["sa_by_uid"], aux["sa_by_sid"]
        es_by_mail = aux["es_by_mail"]
        es_cols = _table_cols(conn, "fb_email_store")

        if txt_paths is None:
            db_dir = Path(paths.DB_PATH).resolve().parent
            txt_paths = [
                p for p in (
                    db_dir / "quy.txt",
                    db_dir / "37 uk.txt",
                    db_dir.parent / "40uk a Qui.txt",
                    db_dir.parent / "2kr42_nvqui_17-11-2026.txt",
                    db_dir.parent / "3jp13_nvqui_12-11-2026.txt",
                )
                if p.is_file()
            ]

        sel_rt = "COALESCE(mail_refresh_token,'')" if "mail_refresh_token" in ch_cols else "''"
        sel_cid = "COALESCE(mail_client_id,'')" if "mail_client_id" in ch_cols else "''"
        sel_ck = "COALESCE(cookie,'')" if "cookie" in ch_cols else "''"
        all_rows = conn.execute(
            f"SELECT id, COALESCE(username,'') AS username, COALESCE(status,'') AS status, "
            f"COALESCE(password,'') AS password, COALESCE(raise_config,'') AS raise_config, "
            f"COALESCE(note,'') AS note, {sel_rt} AS mail_refresh_token, "
            f"{sel_cid} AS mail_client_id, {sel_ck} AS cookie "
            f"FROM channels ORDER BY id ASC"
        ).fetchall()

        ch_pw_counts: Dict[str, int] = {}
        for r in all_rows:
            pw_cur = _decrypt(r["password"])
            if pw_cur:
                ch_pw_counts[pw_cur] = ch_pw_counts.get(pw_cur, 0) + 1

        txt_maps = _load_txt_credential_maps(txt_paths, ch_pw_counts)
        store = _secret_store()
        has_rt_col = "mail_refresh_token" in ch_cols
        has_cid_col = "mail_client_id" in ch_cols

        synced_channels = 0
        updated_channels = 0
        updated_passwords = 0
        updated_emails = 0
        updated_tokens = 0
        updated_2fa = 0
        upserted_mail_store = 0
        now_ts = int(time.time())

        for r in all_rows:
            if _is_trash(str(r["status"] or "")):
                continue
            synced_channels += 1
            cid = int(r["id"])
            ulow = str(r["username"] or "").strip().lstrip("@").lower()
            note = str(r["note"] or "")
            orig_u = _orig_user_from_note(note)
            uid, sid = _extract_cookie_ids(r["cookie"])

            cur_pw = _decrypt(r["password"])
            ta = (
                ta_by_u.get(ulow)
                or (ta_by_u.get(orig_u) if orig_u else None)
                or (ta_by_uid.get(uid) if uid else None)
                or (ta_by_sid.get(sid) if sid else None)
                or {}
            )
            sa = (
                sa_by_ch.get(cid)
                or sa_by_u.get(ulow)
                or (sa_by_u.get(orig_u) if orig_u else None)
                or (sa_by_uid.get(uid) if uid else None)
                or (sa_by_sid.get(sid) if sid else None)
                or {}
            )
            tx = (
                txt_maps["by_u"].get(ulow)
                or (txt_maps["by_u"].get(orig_u) if orig_u else None)
                or (txt_maps["by_uid"].get(uid) if uid else None)
                or (txt_maps["by_sid"].get(sid) if sid else None)
                or (txt_maps["by_unique_pw"].get(cur_pw) if cur_pw else None)
                or {}
            )

            raw_rc = str(r["raise_config"] or "").strip()
            rc: Dict[str, Any] = {}
            if raw_rc.startswith("{"):
                try:
                    rc = json.loads(raw_rc)
                except ValueError:
                    rc = {}
            m_em = _EMAIL_RE.search(note)
            m_2fa = _TWOFA_NOTE_RE.search(note)

            cand_pw = _decrypt(ta.get("Pass")) or _decrypt(sa.get("password")) or str(tx.get("password") or "")
            cur_em = str(rc.get("email") or "").strip()
            cand_em = str(ta.get("Mail") or sa.get("email") or tx.get("email") or (m_em.group(0) if m_em else "")).strip()
            eff_em = cur_em or cand_em

            es = es_by_mail.get(eff_em.lower()) or {}
            cand_pm = _decrypt(ta.get("PassMail")) or _decrypt(sa.get("pass_mail")) or str(tx.get("pass_mail") or "")
            cur_rt = _decrypt(r["mail_refresh_token"])
            cand_rt = _decrypt(sa.get("refresh_token")) or str(tx.get("refresh_token") or "") or _decrypt(es.get("refresh_token"))
            cur_mcid = str(r["mail_client_id"] or "").strip()
            cand_mcid = str(sa.get("client_id") or tx.get("client_id") or es.get("client_id") or "").strip()

            cur_2fa = _norm_2fa(str(rc.get("code2fa") or rc.get("twofa") or "") or (m_2fa.group(1) if m_2fa else ""))
            cand_2fa = _norm_2fa(_decrypt(ta.get("TwoFA")) or _decrypt(sa.get("code2fa")))

            sets: List[str] = []
            params: List[Any] = []
            rc_changed = False

            if not cur_pw and cand_pw:
                sets.append("password=?")
                params.append(store.encrypt(cand_pw))
                updated_passwords += 1
            if not cur_em and cand_em:
                rc["email"] = cand_em
                rc_changed = True
                updated_emails += 1
            if not cur_2fa and cand_2fa:
                rc["code2fa"] = cand_2fa
                rc_changed = True
                updated_2fa += 1
            if rc_changed:
                sets.append("raise_config=?")
                params.append(json.dumps(rc, ensure_ascii=False))
            if has_rt_col and not cur_rt and cand_rt:
                sets.append("mail_refresh_token=?")
                params.append(store.encrypt(cand_rt))
                updated_tokens += 1
            if has_cid_col and not cur_mcid and cand_mcid:
                sets.append("mail_client_id=?")
                params.append(cand_mcid)

            if sets:
                params.append(cid)
                conn.execute(f"UPDATE channels SET {', '.join(sets)} WHERE id=?", params)
                updated_channels += 1

            # Đồng bộ fb_email_store để giữ pass_mail + refresh_token + client_id (không ghi đè giá trị có sẵn)
            if es_cols and eff_em and (cand_pm or cand_rt or cand_mcid):
                existing = conn.execute(
                    "SELECT id, COALESCE(pass_mail,'') AS pass_mail, COALESCE(refresh_token,'') AS refresh_token, "
                    "COALESCE(client_id,'') AS client_id FROM fb_email_store WHERE LOWER(email)=LOWER(?) LIMIT 1",
                    (eff_em,),
                ).fetchone()
                if existing:
                    es_sets: List[str] = []
                    es_params: List[Any] = []
                    if not _decrypt(existing["pass_mail"]) and cand_pm:
                        es_sets.append("pass_mail=?")
                        es_params.append(store.encrypt(cand_pm))
                    if not _decrypt(existing["refresh_token"]) and cand_rt:
                        es_sets.append("refresh_token=?")
                        es_params.append(store.encrypt(cand_rt))
                    if not str(existing["client_id"] or "").strip() and cand_mcid:
                        es_sets.append("client_id=?")
                        es_params.append(cand_mcid)
                    if es_sets:
                        es_params.append(int(existing["id"]))
                        conn.execute(f"UPDATE fb_email_store SET {', '.join(es_sets)} WHERE id=?", es_params)
                        upserted_mail_store += 1
                else:
                    ins_cols = ["email", "pass_mail", "refresh_token", "client_id"]
                    ins_vals: List[Any] = [
                        eff_em,
                        store.encrypt(cand_pm) if cand_pm else "",
                        store.encrypt(cand_rt) if cand_rt else "",
                        cand_mcid,
                    ]
                    if "source" in es_cols:
                        ins_cols.append("source")
                        ins_vals.append(str(tx.get("source") or "account_vault_sync"))
                    if "status" in es_cols:
                        ins_cols.append("status")
                        ins_vals.append("Used")
                    if "used_for" in es_cols:
                        ins_cols.append("used_for")
                        ins_vals.append(f"channel:{cid}")
                    if "created_at" in es_cols:
                        ins_cols.append("created_at")
                        ins_vals.append(now_ts)
                    ph = ",".join("?" * len(ins_cols))
                    conn.execute(
                        f"INSERT INTO fb_email_store ({', '.join(ins_cols)}) VALUES ({ph})",
                        ins_vals,
                    )
                    es_by_mail[eff_em.lower()] = {
                        "email": eff_em,
                        "pass_mail": ins_vals[1],
                        "refresh_token": ins_vals[2],
                        "client_id": cand_mcid,
                    }
                    upserted_mail_store += 1

        conn.commit()
        return {
            "ok": True,
            "synced_channels": synced_channels,
            "updated_channels": updated_channels,
            "updated_passwords": updated_passwords,
            "updated_emails": updated_emails,
            "updated_tokens": updated_tokens,
            "updated_2fa": updated_2fa,
            "upserted_mail_store": upserted_mail_store,
            "message": (
                f"Đã đồng bộ {synced_channels} kênh từ Channels "
                f"(bổ sung {updated_passwords} Pass, {updated_emails} Mail, {updated_tokens} OAuth2, {updated_2fa} 2FA)"
            ),
        }
    finally:
        if own_conn:
            conn.close()


@router.post("/api/account-vault/sync")
def api_account_vault_sync():
    return sync_channels_credentials()


@router.post("/api/account-vault/status")
def api_account_vault_status(payload: Dict[str, Any] = Body(...)):
    """Chuyển trạng thái 2 chiều giữa Acc sống ổn <-> Acc bị Shadowban (đồng bộ với tab Channels qua channel_rest)."""
    raw_target = str(payload.get("target") or "").strip().lower()
    if raw_target not in ("healthy", "shadowban", "zero_view"):
        raise HTTPException(status_code=400, detail="target phải là 'healthy' hoặc 'shadowban'")
    target = "shadowban" if raw_target in ("shadowban", "zero_view") else "healthy"

    raw_items = payload.get("items") or []
    if not raw_items and payload.get("id") is not None:
        raw_items = [{"source": payload.get("source") or "channels", "id": payload["id"]}]
    by_src: Dict[str, List[int]] = {"channels": [], "staged": [], "tiktok_accounts": []}
    for it in raw_items:
        if not isinstance(it, dict) or it.get("id") is None:
            continue
        src = str(it.get("source") or "channels")
        if src in by_src:
            try:
                by_src[src].append(int(it["id"]))
            except (TypeError, ValueError):
                pass
    if not sum(len(v) for v in by_src.values()):
        raise HTTPException(status_code=400, detail="Chưa chọn tài khoản nào")

    updated = 0
    existing_ch: List[int] = []
    cleared_zv_ch: List[int] = []
    conn = connect_db(paths.DB_PATH)
    try:
        ch_ids = sorted(set(by_src["channels"]))
        if ch_ids and _table_exists(conn, "channels"):
            ph = ",".join("?" * len(ch_ids))
            rows_ch = conn.execute(f"SELECT id, COALESCE(status,'') FROM channels WHERE id IN ({ph})", ch_ids).fetchall()
            existing_ch = [int(r[0]) for r in rows_ch]
            if target == "healthy":
                cleared_zv_ch = [int(r[0]) for r in rows_ch if _is_zero_view(str(r[1]))]
                if cleared_zv_ch:
                    ph_z = ",".join("?" * len(cleared_zv_ch))
                    conn.execute(f"UPDATE channels SET status='CHƯA BKT' WHERE id IN ({ph_z})", cleared_zv_ch)

        st_ids = sorted(set(by_src["staged"]))
        if st_ids and _table_exists(conn, "tiktok_staged_accounts"):
            ph = ",".join("?" * len(st_ids))
            new_st = "0VIEW" if target == "shadowban" else "LIVE"
            updated += conn.execute(f"UPDATE tiktok_staged_accounts SET stage_status=? WHERE id IN ({ph})", (new_st, *st_ids)).rowcount

        ta_ids = sorted(set(by_src["tiktok_accounts"]))
        if ta_ids and _table_exists(conn, "TikTokAccounts"):
            ph = ",".join("?" * len(ta_ids))
            new_st = "0VIEW" if target == "shadowban" else "LIVE"
            updated += conn.execute(f"UPDATE TikTokAccounts SET TrangThai=? WHERE Id IN ({ph})", (new_st, *ta_ids)).rowcount

        conn.commit()
    finally:
        conn.close()

    # Đồng bộ trực tiếp với channel_rest + snapshot sức khoẻ của tab Channels (Acc sống ổn <-> Acc bị Shadowban)
    if existing_ch:
        if target == "shadowban":
            account_pacing.set_rest(existing_ch, days=1.0, reason="ngâm đúng VPN 24h (chuyển từ Tài khoản & OTP)")
        else:
            account_pacing.release(existing_ch, reslot=True)
            if cleared_zv_ch:
                try:
                    account_pacing.set_pacing(cleared_zv_ch, "auto")
                except Exception:
                    pass
        updated += len(existing_ch)
        try:
            account_pacing.export_health_snapshot()
        except Exception:
            pass

    lbl = "Acc bị Shadowban" if target == "shadowban" else "Acc sống ổn"
    return {"ok": True, "updated": updated, "target": target, "message": f"Đã chuyển {updated} tài khoản sang {lbl}"}


@router.post("/api/account-vault/totp")
def api_account_vault_totp(payload: Dict[str, Any] = Body(...)):
    secret = _norm_2fa(str(payload.get("secret") or ""))
    if not secret and payload.get("id") is not None:
        conn = connect_db(paths.DB_PATH)
        try:
            rec = _find_record(conn, str(payload.get("source") or "channels"), int(payload["id"]))
            secret = rec["twofa"] if rec else ""
        finally:
            conn.close()
    if not secret:
        raise HTTPException(status_code=400, detail="Tài khoản chưa có mã 2FA hợp lệ")
    code = browser_engine.get_2fa(secret)
    if not code:
        raise HTTPException(status_code=400, detail="Không sinh được mã 2FA từ secret hiện có")
    rem = 30 - (int(time.time()) % 30)
    return {"ok": True, "code": code, "remaining": rem, "period": 30}


async def _fetch_mail_otp(rec: Dict[str, Any]) -> Dict[str, Any]:
    email = (rec.get("email") or "").strip()
    prov = rec.get("mail_provider") or ""
    if not email:
        return {"ok": False, "message": "Tài khoản chưa có địa chỉ email"}
    try:
        from bkt_web.mail_otp import (
            FivePhutMailClient,
            MailForSpamClient,
            MicrosoftImapOAuth2Client,
        )
    except ImportError:
        from mail_otp import (  # type: ignore
            FivePhutMailClient,
            MailForSpamClient,
            MicrosoftImapOAuth2Client,
        )

    if prov == "mailforspam":
        res = await MailForSpamClient().try_get_otp({"email": email}, max_attempts=1, delay_sec=0)
        if res.get("success") and res.get("otp"):
            return {
                "ok": True, "code": str(res["otp"]), "email": email,
                "subject": str(res.get("subject") or ""), "method": "mailforspam",
            }
        return {"ok": False, "email": email, "message": str(res.get("message") or f"Chưa có mã OTP trong {email}")}

    if prov == "5phut":
        res = await FivePhutMailClient().try_get_otp({"email": email}, max_attempts=1, delay_sec=0)
        if res.get("success") and res.get("otp"):
            return {
                "ok": True, "code": str(res["otp"]), "email": email,
                "subject": str(res.get("subject") or ""), "method": "5phut",
            }
        return {"ok": False, "email": email, "message": str(res.get("message") or f"Chưa có mã OTP trong {email}")}

    if prov == "oauth2":
        client = MicrosoftImapOAuth2Client(
            email=email,
            refresh_token=rec.get("_refresh_token") or "",
            client_id=rec.get("_client_id") or "9e5f94bc-e8a4-4e73-b8be-63364c29d753",
            pass_mail=rec.get("pass_mail") or "",
        )
        # 1) Thử API nhanh dongvanfb cho TikTok, rồi fallback quét mọi thư
        for ftype in ("tiktok", "all"):
            fast = await client.try_get_otp_fast_api(filter_type=ftype)
            if fast and fast.get("success") and fast.get("otp"):
                return {
                    "ok": True, "code": str(fast["otp"]), "email": email,
                    "subject": str(fast.get("subject") or ""), "from": str(fast.get("from") or ""),
                    "date": str(fast.get("date") or ""), "method": str(fast.get("method") or "oauth2"),
                }
        # 2) Fallback IMAP XOAUTH2 trực tiếp 1 lượt
        acc_tok = await client.get_access_token()
        if acc_tok:
            msgs = await asyncio.to_thread(client._sync_read_imap, acc_tok)
            msgs.sort(key=lambda m: int(m.get("timestamp") or 0), reverse=True)
            for prefer_tiktok in (True, False):
                for m in msgs:
                    hdr = f"{m.get('from', '')} {m.get('subject', '')}".lower()
                    if prefer_tiktok and not any(k in hdr for k in ("tiktok", "bytedance")):
                        continue
                    blob = f"{m.get('subject', '')} {re.sub(r'<[^>]+>', ' ', str(m.get('body') or ''))}"
                    mm = _OTP_RE.search(blob) or _OTP_FALLBACK_RE.search(blob)
                    if mm:
                        return {
                            "ok": True, "code": mm.group(1), "email": email,
                            "subject": str(m.get("subject") or ""), "from": str(m.get("from") or ""),
                            "method": "imap_xoauth2",
                        }
        return {"ok": False, "email": email, "message": f"Chưa thấy mã OTP mới trong hộp thư {email}"}

    return {"ok": False, "email": email, "message": f"Mail {email} chưa có OAuth2 refresh_token hoặc không thuộc MailForSpam/5phut"}


@router.post("/api/account-vault/mail-code")
async def api_account_vault_mail_code(payload: Dict[str, Any] = Body(...)):
    if payload.get("id") is None:
        raise HTTPException(status_code=400, detail="Thiếu id tài khoản")
    conn = connect_db(paths.DB_PATH)
    try:
        rec = _find_record(conn, str(payload.get("source") or "channels"), int(payload["id"]))
    finally:
        conn.close()
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    return await _fetch_mail_otp(rec)
