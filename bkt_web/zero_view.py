"""Tab "Acc 0 view": tìm acc có video liên tục 0 view, đánh dấu HẠN CHẾ 0VIEW + 1 bài/ngày, hoặc gỡ.

Số liệu lấy từ channel_videos (nút "Quét video tất cả kênh"). Hạn chế đăng = chế độ nhịp `warmup_1` của
account_pacing (bộ lập lịch tôn trọng, lần quét acc không ghi đè); trạng thái chỉ để nhìn thấy trên giao diện.
"""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Dict, List

from fastapi import APIRouter, Body, HTTPException

try:
    from bkt_web import account_pacing
    from bkt_web.db_utils import connect_db
    from bkt_web.paths import DB_PATH
except ImportError:
    import account_pacing
    from db_utils import connect_db
    from paths import DB_PATH

router = APIRouter(tags=["zero_view"])
MARK = "HẠN CHẾ 0VIEW"          # có video từng được view rồi tụt về 0
MARK_ALL = "HẠN CHẾ ALL 0VIEW"  # chưa từng có view nào
MARKS = (MARK, MARK_ALL)
UNMARK_STATUS = "CHƯA BKT"
SKIP = ("THÙNG RÁC", "DIE")


def audit(conn, now: float, min_videos: int = 4, ratio: float = 0.8, age_hours: float = 24) -> List[Dict[str, Any]]:
    """Mọi acc còn sống có video cũ hơn age_hours, kèm cờ match (đủ tiêu chí 0 view) và marked (đang hạn chế)."""
    try:
        rows = conn.execute(
            """SELECT c.id, COALESCE(c.username,''), COALESCE(c.country,''), COALESCE(c.status,''),
                      COALESCE(c.follower_count,0), COALESCE(c.raise_config,''),
                      COUNT(v.video_id), SUM(v.view_count = 0), MAX(v.view_count), SUM(v.view_count), MAX(v.create_time),
                      (SELECT v2.view_count FROM channel_videos v2 WHERE v2.channel_id = c.id AND v2.create_time < ?
                       ORDER BY v2.create_time LIMIT 1)
               FROM channels c JOIN channel_videos v ON v.channel_id = c.id
               WHERE COALESCE(c.status,'') NOT IN (?, ?) AND v.create_time < ?
               GROUP BY c.id""",
            (int(now - age_hours * 3600), *SKIP, int(now - age_hours * 3600)),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for cid, user, cc, st, fl, rc, n, zero, mx, tot, last, first in rows:
        try:
            topic = (json.loads(rc).get("topic_group") or "").split(",")[0] if rc.startswith("{") else ""
        except ValueError:
            topic = ""
        n, zero = int(n or 0), int(zero or 0)
        bkt = "BKT" in st.replace("CHƯA BKT", "")
        match = n >= min_videos and zero / n >= ratio and int(fl) < 100 and not bkt
        out.append({"id": cid, "username": user, "country": cc, "topic": topic, "status": st, "followers": int(fl),
                    "videos": n, "zero": zero, "zero_pct": round(100 * zero / n) if n else 0, "max_views": int(mx or 0),
                    "total_views": int(tot or 0), "last_video_at": int(last or 0), "first_views": int(first or 0),
                    "all_zero": n > 0 and zero == n, "match": match, "marked": st in MARKS})
    return out


@router.get("/api/zero-view")
def api_zero_view(min_videos: int = 4, ratio: float = 0.8, age_hours: float = 24):
    conn = connect_db(DB_PATH)
    try:
        rows = audit(conn, time.time(), max(1, min_videos), min(1.0, max(0.0, ratio)), max(0.0, age_hours))
        try:
            last_scan = conn.execute("SELECT MAX(last_checked) FROM channels").fetchone()[0]
        except sqlite3.OperationalError:
            last_scan = 0
    finally:
        conn.close()
    keep = [r for r in rows if r["match"] or r["marked"]]
    return {
        "rows": keep,
        "counts": {"marked": sum(r["marked"] for r in rows), "new": sum(r["match"] and not r["marked"] for r in rows),
                   "all_zero": sum(r["marked"] and r["all_zero"] for r in rows),
                   "recovered": sum(r["marked"] and not r["match"] for r in rows), "checked": len(rows)},
        "last_scan": last_scan or 0,
    }


def _ids(payload: dict) -> List[int]:
    ids = [int(i) for i in (payload.get("ids") or []) if str(i).isdigit()]
    if not ids:
        raise HTTPException(status_code=400, detail="Chưa chọn acc nào")
    return ids


@router.post("/api/zero-view/mark")
def api_zero_view_mark(payload: dict = Body(default={})):
    ids = _ids(payload)
    account_pacing.set_pacing(ids, "warmup_1")
    conn = connect_db(DB_PATH)
    try:
        ph = ",".join("?" * len(ids))
        # chưa từng có view nào (mọi video đều 0) → MARK_ALL, còn lại → MARK
        all_zero = {r[0] for r in conn.execute(
            f"SELECT channel_id FROM channel_videos WHERE channel_id IN ({ph}) GROUP BY channel_id "
            "HAVING MAX(view_count) = 0", ids)}
        n = 0
        for cid in ids:
            n += conn.execute("UPDATE channels SET status=? WHERE id=? AND COALESCE(status,'') NOT IN (?, ?)",
                              (MARK_ALL if cid in all_zero else MARK, cid, *SKIP)).rowcount
        conn.commit()
    finally:
        conn.close()
    return {"message": f"Đã hạn chế {n} acc (1 bài/ngày), trong đó {len(all_zero & set(ids))} acc chưa từng có view",
            "count": n}


@router.post("/api/zero-view/unmark")
def api_zero_view_unmark(payload: dict = Body(default={})):
    ids = _ids(payload)
    account_pacing.set_pacing(ids, "auto")
    conn = connect_db(DB_PATH)
    try:
        ph = ",".join("?" * len(ids))
        n = conn.execute(f"UPDATE channels SET status=? WHERE id IN ({ph}) AND status IN (?, ?)",
                         (UNMARK_STATUS, *ids, *MARKS)).rowcount
        conn.commit()
    finally:
        conn.close()
    return {"message": f"Đã gỡ hạn chế {n} acc (nhịp đăng tự động)", "count": n}


# --- Menu "Bóp view" (tách các acc 0 / cận 0 view 30 ngày sang danh sách fix tay, tạm dừng auto-upload) ---

def _ensure_throttled_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS manual_fix_accounts (
            channel_id INTEGER PRIMARY KEY,
            moved_at INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '',
            fix_note TEXT NOT NULL DEFAULT ''
        )
    """)


def _load_vault_cred_map(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    try:
        try:
            from bkt_web import account_vault
        except ImportError:
            import account_vault  # type: ignore
        return {int(r["id"]): account_vault._public_row(r) for r in account_vault._resolve_records(conn, source="channels")}
    except Exception:
        return {}


def _decrypt_cookie(raw_val: Any) -> str:
    s = str(raw_val or "").strip()
    if not s:
        return ""
    try:
        try:
            from bkt_web import account_vault
        except ImportError:
            import account_vault  # type: ignore
        return account_vault._decrypt(s)
    except Exception:
        return "" if s.startswith("enc:v1:") else s


def _build_bop_view_rows(conn: sqlite3.Connection, now: float, max_views_30d: int = 20) -> Dict[str, Any]:
    _ensure_throttled_schema(conn)
    cutoff_30d = int(now) - 30 * 86400
    cutoff_7d = int(now) - 7 * 86400

    moved_map = {
        int(r[0]): {"moved_at": int(r[1] or 0), "reason": str(r[2] or ""), "fix_note": str(r[3] or "")}
        for r in conn.execute("SELECT channel_id, moved_at, reason, fix_note FROM manual_fix_accounts").fetchall()
    }
    paused_ids = account_pacing.paused_auto_upload_channels(conn)
    vault_map = _load_vault_cred_map(conn)

    ch_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
    sel_vm = "COALESCE(views_month,0)" if "views_month" in ch_cols else "0"
    sel_sess = "COALESCE(session_state,'')" if "session_state" in ch_cols else "''"
    sel_vpn = "COALESCE(vpn_config,'')" if "vpn_config" in ch_cols else "''"
    sel_vloc = "COALESCE(vpn_location,'')" if "vpn_location" in ch_cols else "''"
    sel_prof = "COALESCE(profile_dir,'')" if "profile_dir" in ch_cols else "''"
    sel_proxy = "COALESCE(proxy,'')" if "proxy" in ch_cols else "''"
    sel_ck = "COALESCE(cookie,'')" if "cookie" in ch_cols else "''"
    sel_lk = "COALESCE(like_count,0)" if "like_count" in ch_cols else "0"
    sel_vc = "COALESCE(video_count,0)" if "video_count" in ch_cols else "0"
    sel_vw = "COALESCE(view_count,0)" if "view_count" in ch_cols else "0"
    sel_lc = "COALESCE(last_checked,0)" if "last_checked" in ch_cols else "0"
    sel_note = "COALESCE(note,'')" if "note" in ch_cols else "''"

    # Pre-aggregate 30d video stats & 7d upload counts
    v30_map: Dict[int, Dict[str, int]] = {}
    try:
        for cid_v, cnt, zcnt, mx, sm, last_t in conn.execute(
            "SELECT channel_id, COUNT(*), SUM(CASE WHEN COALESCE(view_count,0)=0 THEN 1 ELSE 0 END), "
            "MAX(COALESCE(view_count,0)), SUM(COALESCE(view_count,0)), MAX(COALESCE(create_time,0)) "
            "FROM channel_videos WHERE COALESCE(create_time,0) >= ? GROUP BY channel_id",
            (cutoff_30d,),
        ).fetchall():
            v30_map[int(cid_v)] = {
                "vids_30d": int(cnt or 0), "zero_30d": int(zcnt or 0),
                "max_30d": int(mx or 0), "sum_30d": int(sm or 0), "last_vid": int(last_t or 0),
            }
    except sqlite3.OperationalError:
        pass

    up7_map: Dict[int, int] = {}
    try:
        for cid_u, cnt_u in conn.execute(
            "SELECT channel_id, COUNT(*) FROM upload_tasks WHERE status='SUCCESS' "
            "AND COALESCE(uploaded_at, created_at, 0) >= ? GROUP BY channel_id",
            (cutoff_7d,),
        ).fetchall():
            up7_map[int(cid_u)] = int(cnt_u or 0)
    except sqlite3.OperationalError:
        pass

    rows = conn.execute(
        f"SELECT id, COALESCE(username,''), UPPER(COALESCE(country,'')), COALESCE(status,''), "
        f"COALESCE(follower_count,0), {sel_lk}, {sel_vc}, {sel_vw}, {sel_vm}, {sel_lc}, "
        f"{sel_sess}, {sel_vpn}, {sel_vloc}, {sel_prof}, {sel_proxy}, COALESCE(raise_config,''), {sel_note}, {sel_ck} "
        f"FROM channels ORDER BY id ASC"
    ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        cid = int(r[0])
        st = str(r[3] or "")
        st_up = st.upper()
        if "THÙNG RÁC" in st_up or "DIE" in st_up:
            continue
        in_menu = cid in moved_map
        vm = int(r[8] or 0)
        vinfo = v30_map.get(cid, {})
        vids_30d = int(vinfo.get("vids_30d") or 0)
        up_7d = int(up7_map.get(cid, 0))
        posted_30d = vids_30d > 0 or up_7d > 0
        is_bkt = "BKT" in st_up.replace("CHƯA BKT", "")
        is_candidate = (not is_bkt) and posted_30d and vm <= max_views_30d
        if not in_menu and not is_candidate:
            continue

        rc: Dict[str, Any] = {}
        try:
            if str(r[15]).startswith("{"):
                rc = json.loads(r[15])
        except ValueError:
            pass
        v = vault_map.get(cid, {})
        mv = moved_map.get(cid, {})
        out.append({
            "id": cid,
            "username": str(r[1] or ""),
            "original_username": str(v.get("original_username") or rc.get("orig_username") or ""),
            "country": str(r[2] or ""),
            "status": st,
            "session_state": str(r[10] or ""),
            "in_menu": in_menu,
            "auto_paused": cid in paused_ids,
            "moved_at": int(mv.get("moved_at") or 0),
            "reason": str(mv.get("reason") or ("0 view 30 ngày" if vm == 0 else f"Cận 0 view ({vm} view/30d)")),
            "fix_note": str(mv.get("fix_note") or ""),
            "followers": int(r[4] or 0),
            "likes": int(r[5] or 0),
            "video_count": int(r[6] or 0),
            "total_views": int(r[7] or 0),
            "views_30d": vm,
            "vids_30d": vids_30d,
            "zero_30d": int(vinfo.get("zero_30d") or 0),
            "max_30d": int(vinfo.get("max_30d") or 0),
            "up_7d": up_7d,
            "last_video_at": int(vinfo.get("last_vid") or 0),
            "last_checked": int(r[9] or 0),
            "vpn_config": str(r[11] or ""),
            "vpn_location": str(r[12] or ""),
            "profile_dir": str(r[13] or ""),
            "proxy": str(r[14] or ""),
            "source_channel": str(rc.get("source_channel") or rc.get("yt_handle") or ""),
            "yt_url": str(rc.get("yt_url") or ""),
            "topic_group": str(rc.get("topic_group") or ""),
            "note": str(r[16] or ""),
            "has_cookie": bool(str(r[17] or "").strip()),
            "password": str(v.get("password") or ""),
            "email": str(v.get("email") or rc.get("email") or ""),
            "pass_mail": str(v.get("pass_mail") or ""),
            "mail_provider": str(v.get("mail_provider") or ""),
            "can_get_mail": bool(v.get("can_get_mail")),
            "twofa": str(v.get("twofa") or ""),
            "has_2fa": bool(v.get("has_2fa")),
            "totp_code": str(v.get("totp_code") or ""),
        })

    in_rows = [x for x in out if x["in_menu"]]
    cand_rows = [x for x in out if not x["in_menu"]]
    return {
        "rows": out,
        "countries": sorted({x["country"] for x in out if x["country"]}),
        "counts": {
            "in_menu": len(in_rows),
            "exact_zero": sum(1 for x in in_rows if x["views_30d"] == 0),
            "near_zero": sum(1 for x in in_rows if x["views_30d"] > 0),
            "paused": sum(1 for x in in_rows if x["auto_paused"]),
            "candidates": len(cand_rows),
            "with_mail": sum(1 for x in in_rows if x["can_get_mail"]),
            "with_pass": sum(1 for x in in_rows if x["password"]),
        },
        "server_time": int(now),
    }


@router.get("/api/bop-view")
def api_bop_view(max_views_30d: int = 20):
    conn = connect_db(DB_PATH)
    try:
        return _build_bop_view_rows(conn, time.time(), max_views_30d=max(0, int(max_views_30d)))
    finally:
        conn.close()


@router.get("/api/bop-view/{channel_id}/cookie")
def api_bop_view_cookie(channel_id: int):
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT username, COALESCE(cookie,'') FROM channels WHERE id=?", (int(channel_id),)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
    ck = _decrypt_cookie(row[1])
    if not ck:
        raise HTTPException(status_code=404, detail="Kênh chưa có cookie")
    return {"ok": True, "channel_id": int(channel_id), "username": str(row[0] or ""), "cookie": ck}


@router.post("/api/bop-view/move")
def api_bop_view_move(payload: dict = Body(default={})):
    """Chuyển các acc sang menu Bóp view (tự dừng auto-upload + huỷ task QUEUED/PENDING để nhường slot VPN)."""
    ids = _ids(payload)
    reason = str(payload.get("reason") or "").strip()[:200]
    pause_auto = bool(payload.get("pause_auto", True))
    now_ts = int(time.time())
    conn = connect_db(DB_PATH)
    moved = 0
    cancelled_tasks = 0
    try:
        _ensure_throttled_schema(conn)
        ph = ",".join("?" * len(ids))
        valid_rows = conn.execute(
            f"SELECT id, COALESCE(views_month,0) FROM channels WHERE id IN ({ph}) "
            f"AND UPPER(COALESCE(status,'')) NOT LIKE '%THÙNG RÁC%' AND UPPER(COALESCE(status,'')) NOT LIKE '%DIE%'",
            ids,
        ).fetchall()
        valid_ids = [int(r[0]) for r in valid_rows]
        with conn:
            for cid, vm in valid_rows:
                eff_reason = reason or ("0 view 30 ngày" if int(vm or 0) == 0 else f"Cận 0 view ({int(vm)} view/30d)")
                conn.execute(
                    "INSERT INTO manual_fix_accounts(channel_id, moved_at, reason) VALUES (?,?,?) "
                    "ON CONFLICT(channel_id) DO UPDATE SET moved_at=excluded.moved_at, reason=excluded.reason",
                    (int(cid), now_ts, eff_reason),
                )
                moved += 1
            if pause_auto and valid_ids:
                account_pacing.ensure_auto_upload_schema(conn)
                for cid in valid_ids:
                    conn.execute(
                        "INSERT INTO auto_upload_pause(channel_id, paused, updated_at) VALUES (?,1,?) "
                        "ON CONFLICT(channel_id) DO UPDATE SET paused=1, updated_at=excluded.updated_at",
                        (cid, now_ts),
                    )
                try:
                    ph_v = ",".join("?" * len(valid_ids))
                    cancelled_tasks = conn.execute(
                        f"UPDATE upload_tasks SET status='CANCELLED', error_message='Chuyển sang Bóp view (fix tay)' "
                        f"WHERE channel_id IN ({ph_v}) AND status IN ('QUEUED','PENDING')",
                        valid_ids,
                    ).rowcount
                except sqlite3.OperationalError:
                    cancelled_tasks = 0
    finally:
        conn.close()
    return {
        "ok": True,
        "count": moved,
        "cancelled_tasks": cancelled_tasks,
        "message": f"Đã chuyển {moved} acc sang Bóp view" + (" & tạm dừng auto-upload" if pause_auto else ""),
    }


@router.post("/api/bop-view/restore")
def api_bop_view_restore(payload: dict = Body(default={})):
    """Gỡ acc khỏi menu Bóp view sau khi đã fix tay xong và bật lại auto-upload."""
    ids = _ids(payload)
    resume_auto = bool(payload.get("resume_auto", True))
    conn = connect_db(DB_PATH)
    restored = 0
    try:
        _ensure_throttled_schema(conn)
        ph = ",".join("?" * len(ids))
        with conn:
            restored = conn.execute(f"DELETE FROM manual_fix_accounts WHERE channel_id IN ({ph})", ids).rowcount
            if resume_auto:
                account_pacing.ensure_auto_upload_schema(conn)
                conn.execute(f"DELETE FROM auto_upload_pause WHERE channel_id IN ({ph})", ids)
                conn.execute(
                    f"UPDATE channels SET status=? WHERE id IN ({ph}) AND status IN (?, ?)",
                    (UNMARK_STATUS, *ids, *MARKS),
                )
    finally:
        conn.close()
    if resume_auto:
        try:
            account_pacing.set_pacing(ids, "auto")
        except Exception:
            pass
    return {
        "ok": True,
        "count": restored,
        "message": f"Đã đưa {restored} acc quay lại dàn chính" + (" & bật lại auto-upload" if resume_auto else ""),
    }


@router.post("/api/bop-view/note")
def api_bop_view_note(payload: dict = Body(default={})):
    cid = payload.get("channel_id")
    if cid is None or not str(cid).isdigit():
        raise HTTPException(status_code=400, detail="Thiếu channel_id")
    fix_note = str(payload.get("fix_note") or "").strip()[:500]
    conn = connect_db(DB_PATH)
    try:
        _ensure_throttled_schema(conn)
        with conn:
            conn.execute(
                "INSERT INTO manual_fix_accounts(channel_id, moved_at, fix_note) VALUES (?,?,?) "
                "ON CONFLICT(channel_id) DO UPDATE SET fix_note=excluded.fix_note",
                (int(cid), int(time.time()), fix_note),
            )
    finally:
        conn.close()
    return {"ok": True, "channel_id": int(cid), "fix_note": fix_note}
