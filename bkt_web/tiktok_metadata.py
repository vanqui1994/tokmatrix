"""Đọc metadata nội bộ của video TikTok (categoryType, diversificationId, penaltyContext).

Bảng mã và luật phân loại lấy từ tài liệu tham chiếu `tiktok.md` — đó là ánh xạ
tham khảo, TikTok không công bố chính thức. Vì vậy:
  * trường TikTok không trả thì để None, KHÔNG gán giá trị "sạch" mặc định;
  * thiếu penaltyContext (hoặc thiếu mã bắt buộc) → action NO_PENALTY_DATA, không bao giờ QUALIFIED_NORMAL;
  * đủ điều kiện TikTok Shop chỉ khi video sạch và ec_global_verdict == 1.

Đầu vào là JSON của danh sách video (response `api/post/item_list`, chuỗi `itemList`,
một item) hoặc HTML view-source của trang TikTok (`__UNIVERSAL_DATA_FOR_REHYDRATION__`,
`SIGI_STATE`).
"""

from __future__ import annotations

import json
import re
from typing import Any

CATEGORY_TYPES = {
    0: ("DEFAULT_UNDEFINED", "Mặc định / Chưa phân loại"),
    100: ("ANIMATION_COMICS", "Hoạt hình & Truyện tranh"),
    101: ("PERFORMANCE", "Biểu diễn nghệ thuật"),
    102: ("BEAUTY_CARE", "Chăm sóc sắc đẹp"),
    103: ("GAME", "Trò chơi điện tử"),
    104: ("COMEDY", "Hài hước & Giải trí"),
    105: ("DAILY_LIFE", "Đời sống thường ngày"),
    106: ("FAMILY", "Gia đình & Con cái"),
    107: ("EMOTIONAL_RELATIONSHIP", "Mối quan hệ tình cảm"),
    108: ("DRAMA", "Phim ngắn / Tình huống"),
    109: ("DRESS_UP", "Thời trang & Phối đồ"),
    110: ("DUBBING", "Lồng tiếng & POV"),
    111: ("FOOD", "Ẩm thực & Nấu ăn"),
    112: ("SPORTS", "Thể thao"),
    113: ("ANIMALS", "Động vật & Thú cưng"),
    114: ("SOCIETY", "Đời sống xã hội"),
    115: ("CAR", "Xe cộ"),
    116: ("EDUCATION", "Giáo dục & Kiến thức"),
    117: ("FITNESS_HEALTH", "Thể hình & Sức khỏe"),
    118: ("TECHNOLOGY", "Công nghệ & Thiết bị"),
    119: ("SINGING_DANCING", "Ca hát & Nhảy múa"),
    120: ("ALL_GENERAL", "Toàn bộ / Tổng hợp"),
}

SUB_NICHE_CODES = {
    10001: "Dance Challenge", 10005: "Lip-sync / Cover",
    10023: "Daily Vlog", 10032: "ASMR Cleaning", 10035: "Storytelling",
    10043: "Itinerary", 10048: "Camping / Survival", 10055: "Check-in",
    10072: "Drama ngắn", 10075: "Couple / Tâm sự tình yêu", 10078: "Tình bạn",
    10082: "Cooking Tutorial", 10088: "Mukbang", 10102: "Food Review",
    10115: "Game Highlight", 10122: "Thủ thuật phần mềm", 10135: "Unboxing",
}

SUB_NICHE_RANGES = (
    (1, 99, "Danh mục thô cấp hệ thống"),
    (10000, 10020, "Âm nhạc & Trào lưu biểu diễn"),
    (10021, 10040, "Đời sống & Vlogs"),
    (10041, 10060, "Du lịch & Ngoài trời"),
    (10061, 10080, "Tình cảm & Kịch bản"),
    (10081, 10110, "Ẩm thực & Nấu nướng"),
    (10111, 10150, "Gaming & Thiết bị"),
)

ACTIONS = {
    "QUALIFIED_NORMAL": "Sạch, phân phối bình thường",
    "DISCARD_UNAVAILABLE": "Video không còn công khai",
    "FLAG_REUP_SUPPRESSED": "Cờ reup / trùng lặp",
    "FLAG_AUDIO_COPYRIGHT": "Cờ bản quyền âm thanh",
    "FLAG_FYP_SHADOWBAN": "Chặn phân phối FYP",
    "FLAG_POLICY_VIOLATION": "Vi phạm / hạn chế khác",
    "PENDING_REVIEW": "Đang chờ quét kiểm duyệt",
    "NO_PENALTY_DATA": "TikTok không trả penaltyContext",
}

PENALTY_KEYS = ("status", "tns_status", "video_status", "reviewed", "ec_global_verdict",
                "arb_content_safety_status", "display_penalty_type", "display_ui_type", "display_policy")

_SCRIPT = re.compile(r'<script[^>]*id="(__UNIVERSAL_DATA_FOR_REHYDRATION__|SIGI_STATE)"[^>]*>(.*?)</script>', re.S)


def _int(value):
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def category_value(item: dict):
    """item_list web trả `CategoryType` (C hoa); tài liệu ghi `categoryType`."""
    return item.get("CategoryType", item.get("categoryType")) if isinstance(item, dict) else None


def category_label(value) -> dict | None:
    code = _int(value)
    if code is None:
        return None
    ident, name = CATEGORY_TYPES.get(code, ("UNKNOWN", f"Mã chưa có trong bảng ({code})"))
    return {"id": code, "identifier": ident, "name": name}


def sub_niche_label(value) -> dict | None:
    code = _int(value)
    if code is None:
        return None
    group = next((name for lo, hi, name in SUB_NICHE_RANGES if lo <= code <= hi), "Ngoài dải đã biết")
    return {"id": code, "group": group, "name": SUB_NICHE_CODES.get(code)}


def evaluate(item: dict) -> dict:
    """Phán quyết theo rule engine của tiktok.md, chỉ dựa trên mã TikTok thực sự trả."""
    raw = item.get("penaltyContext") if isinstance(item, dict) else None
    penalty = raw if isinstance(raw, dict) else {}
    codes = {k: penalty.get(k) for k in PENALTY_KEYS if k in penalty}
    tns = _int(penalty.get("tns_status"))
    arb = _int(penalty.get("arb_content_safety_status"))
    video_status = _int(penalty.get("video_status"))
    display = penalty.get("display_penalty_type")
    display = None if display is None or display == "" else str(display).strip()
    ec = _int(penalty.get("ec_global_verdict"))

    flags = {
        "is_active": None if video_status is None else video_status == 10,
        "is_reup": None if arb is None else arb in (301, 302),
        "is_muted": (arb is not None and 200 <= arb <= 204) or display == "1" or video_status in (7, 8),
        "is_shadowbanned": display == "3",
        "is_restricted": tns is not None and 201 <= tns <= 205,
        "is_severe": tns is not None and 301 <= tns <= 305,
        "is_pending": tns in (101, 103),
    }
    # Item guest thật (10/2026): khoảng một nửa không có arb_content_safety_status → thiếu arb = không có cờ
    # bản quyền/reup; tns_status và display_penalty_type thì bắt buộc mới được kết luận sạch.
    known = tns is not None and display is not None
    is_clean = (known and tns == 102 and arb in (None, 102) and display == "0"
                and flags["is_active"] is not False)

    if not penalty:
        action = "NO_PENALTY_DATA"
    elif flags["is_active"] is False:
        action = "DISCARD_UNAVAILABLE"
    elif flags["is_reup"]:
        action = "FLAG_REUP_SUPPRESSED"
    elif flags["is_muted"]:
        action = "FLAG_AUDIO_COPYRIGHT"
    elif flags["is_shadowbanned"]:
        action = "FLAG_FYP_SHADOWBAN"
    elif flags["is_severe"] or flags["is_restricted"] or (display not in (None, "0")):
        action = "FLAG_POLICY_VIOLATION"
    elif flags["is_pending"]:
        action = "PENDING_REVIEW"
    elif is_clean:
        action = "QUALIFIED_NORMAL"
    elif known:
        action = "FLAG_POLICY_VIOLATION"  # có đủ mã nhưng không phải mã sạch
    else:
        action = "NO_PENALTY_DATA"  # thiếu mã bắt buộc → không kết luận sạch

    return {
        "action": action,
        "action_label": ACTIONS[action],
        "is_clean": is_clean,
        "is_shop_eligible": bool(is_clean and ec == 1),
        "flags": flags,
        "penalty": codes,
        "category": category_label(category_value(item)),
        "sub_niche": sub_niche_label(item.get("diversificationId")),
        "index_enabled": item.get("indexEnabled") if isinstance(item.get("indexEnabled"), bool) else None,
    }


def _items_from(data) -> list[dict]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("itemList", "item_list", "aweme_list", "items"):
        if isinstance(data.get(key), list):
            return _items_from(data[key])
    if isinstance(data.get("data"), (dict, list)):
        found = _items_from(data["data"])
        if found:
            return found
    scope = data.get("__DEFAULT_SCOPE__")
    if isinstance(scope, dict):
        detail = scope.get("webapp.video-detail") or scope.get("webapp.reflow.video.detail") or {}
        struct = (detail.get("itemInfo") or {}).get("itemStruct")
        if isinstance(struct, dict):
            return [struct]
        for value in scope.values():
            found = _items_from(value) if isinstance(value, dict) else []
            if found:
                return found
    if isinstance(data.get("ItemModule"), dict):  # SIGI_STATE (giao diện cũ)
        return [x for x in data["ItemModule"].values() if isinstance(x, dict)]
    struct = (data.get("itemInfo") or {}).get("itemStruct") if isinstance(data.get("itemInfo"), dict) else None
    if isinstance(struct, dict):
        return [struct]
    if data.get("id") and ("desc" in data or "penaltyContext" in data or category_value(data) is not None):
        return [data]
    return []


def extract_items(text: str) -> list[dict]:
    """Lấy danh sách item từ JSON dán vào hoặc HTML view-source; ValueError nếu không đọc được."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Chưa có nội dung")
    if text[0] in "[{":
        try:
            items = _items_from(json.loads(text))
        except ValueError as exc:
            raise ValueError(f"JSON không hợp lệ: {exc}") from exc
    else:
        items = []
        for _name, body in _SCRIPT.findall(text):
            try:
                items = _items_from(json.loads(body))
            except ValueError:
                continue
            if items:
                break
    if not items:
        raise ValueError("Không tìm thấy danh sách video (itemList / itemStruct) trong nội dung")
    return items


def analyze_channel_strategy(rows: list[dict]) -> dict:
    """Tổng hợp chiến lược Xây Kênh từ danh sách video đã qua evaluate() hoặc từ bảng channel_videos.

    Tận dụng 3 khối dữ liệu nội bộ của TikTok:
      1. categoryType (100–120, 0 = DEFAULT_UNDEFINED): đo độ thuần ngách (Niche Purity) & ngách kéo view cao nhất.
      2. diversificationId (1–99, 10000–10150): xác định ngách con AI (Sub-niche cluster) để giữ đúng tệp FYP.
      3. penaltyContext (tns_status, arb_content_safety_status, video_status, display_penalty_type, ec_global_verdict):
         bắt mạch chính xác nguyên nhân bóp tương tác (Chặn FYP display=3 vs. Reup arb=301/302 vs. Bản quyền nhạc arb=200–204
         vs. Vi phạm T&S tns=2xx/3xx vs. Đang chờ duyệt tns=101/103) và điều kiện gắn giỏ hàng TikTok Shop (ec=1).
    """
    total = len(rows)
    action_counts: dict[str, int] = {}
    cat_stats: dict[int, dict] = {}
    sub_stats: dict[int, dict] = {}
    classified_count = 0
    unclassified_count = 0
    shop_eligible_count = 0
    shop_rejected_count = 0
    manual_reviewed_count = 0
    sensitive_overlay_count = 0
    feature_restricted_count = 0

    for r in rows:
        act = str(r.get("action") or r.get("meta_action") or "NO_PENALTY_DATA")
        action_counts[act] = action_counts.get(act, 0) + 1
        views = _int(r.get("view_count")) or 0

        # Trích xuất category_id
        cat_obj = r.get("category")
        cat_id = _int(cat_obj.get("id") if isinstance(cat_obj, dict) else r.get("category_type"))
        if cat_id is not None:
            if cat_id == 0:
                unclassified_count += 1
            else:
                classified_count += 1
                info = category_label(cat_id) or {"id": cat_id, "identifier": "UNKNOWN", "name": f"Mã {cat_id}"}
                st = cat_stats.setdefault(cat_id, {
                    "id": cat_id,
                    "identifier": info["identifier"],
                    "name": info["name"],
                    "count": 0,
                    "total_views": 0,
                    "clean_count": 0,
                })
                st["count"] += 1
                st["total_views"] += views
                if act == "QUALIFIED_NORMAL":
                    st["clean_count"] += 1

        # Trích xuất sub_niche (diversificationId)
        sub_obj = r.get("sub_niche")
        sub_id = _int(sub_obj.get("id") if isinstance(sub_obj, dict) else r.get("diversification_id"))
        if sub_id is not None and sub_id > 0:
            s_info = sub_niche_label(sub_id) or {"id": sub_id, "group": "Ngoài dải đã biết", "name": None}
            sst = sub_stats.setdefault(sub_id, {
                "id": sub_id,
                "group": s_info["group"],
                "name": s_info["name"] or s_info["group"],
                "count": 0,
                "total_views": 0,
            })
            sst["count"] += 1
            sst["total_views"] += views

        # Trích xuất chi tiết penaltyContext
        pen = r.get("penalty") if isinstance(r.get("penalty"), dict) else (
            r.get("penalty_context") if isinstance(r.get("penalty_context"), dict) else {}
        )
        ec = _int(pen.get("ec_global_verdict"))
        rev = _int(pen.get("reviewed"))
        disp = str(pen.get("display_penalty_type", "")).strip()
        is_clean = bool(r.get("is_clean")) if "is_clean" in r else (act == "QUALIFIED_NORMAL")
        is_shop = bool(r.get("is_shop_eligible")) if "is_shop_eligible" in r else bool(is_clean and ec == 1)

        if is_shop:
            shop_eligible_count += 1
        if ec == 2:
            shop_rejected_count += 1
        if rev == 1:
            manual_reviewed_count += 1
        if disp == "2":
            sensitive_overlay_count += 1
        elif disp == "4":
            feature_restricted_count += 1

    cat_total = classified_count + unclassified_count
    cat_list = []
    for st in cat_stats.values():
        st["avg_views"] = int(round(st["total_views"] / max(1, st["count"])))
        st["share_pct"] = int(round(st["count"] * 100.0 / max(1, cat_total)))
        cat_list.append(st)
    cat_list.sort(key=lambda x: (x["count"], x["total_views"]), reverse=True)

    sub_list = []
    for sst in sub_stats.values():
        sst["avg_views"] = int(round(sst["total_views"] / max(1, sst["count"])))
        sst["share_pct"] = int(round(sst["count"] * 100.0 / max(1, total)))
        sub_list.append(sst)
    sub_list.sort(key=lambda x: (x["count"], x["total_views"]), reverse=True)

    dominant_cat = cat_list[0] if cat_list else None
    winning_cat = max(cat_list, key=lambda x: (x["avg_views"], x["count"])) if cat_list else None
    dominant_sub = sub_list[0] if sub_list else None

    if cat_total == 0:
        niche_status = "NO_DATA"
        niche_purity_pct = 0
    elif unclassified_count > classified_count:
        niche_status = "UNCLASSIFIED"
        niche_purity_pct = dominant_cat["share_pct"] if dominant_cat else 0
    else:
        niche_purity_pct = dominant_cat["share_pct"] if dominant_cat else 0
        if niche_purity_pct >= 70:
            niche_status = "FOCUSED"
        elif niche_purity_pct >= 50:
            niche_status = "MODERATE"
        else:
            niche_status = "DRIFTING"

    fyp_sb = action_counts.get("FLAG_FYP_SHADOWBAN", 0)
    reup_cnt = action_counts.get("FLAG_REUP_SUPPRESSED", 0)
    audio_cnt = action_counts.get("FLAG_AUDIO_COPYRIGHT", 0)
    policy_cnt = action_counts.get("FLAG_POLICY_VIOLATION", 0)
    pending_cnt = action_counts.get("PENDING_REVIEW", 0)
    clean_cnt = action_counts.get("QUALIFIED_NORMAL", 0)
    unavailable_cnt = action_counts.get("DISCARD_UNAVAILABLE", 0)
    known_penalty_total = total - action_counts.get("NO_PENALTY_DATA", 0)

    playbook: list[dict] = []
    if fyp_sb > 0:
        playbook.append({
            "priority": "critical",
            "code": "SOAK_24H",
            "title": f"🚫 Chặn FYP (display_penalty_type=3 trên {fyp_sb} bài) → Ngâm đúng VPN 24h",
            "detail": (
                "Video bị chặn phân phối lên luồng For You / Explore (chỉ xem được tại Profile). "
                "Cần đưa kênh vào chế độ Ngâm đúng VPN 24h ngay và ghim nhịp Hồi phục 1 bài/ngày trong 48h sau ngâm."
            ),
            "auto_action": "rest_24h",
        })
    if reup_cnt > 0:
        playbook.append({
            "priority": "danger",
            "code": "FIX_REUP_HASH",
            "title": f"♻️ Bắt Reup / Trùng Hash (arb=301/302 trên {reup_cnt} bài) → Biến đổi sâu Video",
            "detail": (
                "Arbitration Engine phát hiện trùng hash video hoặc chất lượng thấp (gây 0 view). "
                "Lưu ý: Ngâm VPN KHÔNG xoá được cờ trùng hash video — cần bật Remake biến đổi sâu (cắt cúp, đổi tốc độ, lồng tiếng mới) và ẩn/xoá bài bị cờ."
            ),
            "auto_action": "clean_reup",
        })
    if audio_cnt > 0:
        playbook.append({
            "priority": "warning",
            "code": "FIX_AUDIO_MUTE",
            "title": f"🔇 Cờ Bản quyền Âm thanh (arb=200–204 / display=1 trên {audio_cnt} bài)",
            "detail": (
                "Track âm thanh bị tắt tiếng hoặc đang tách tiếng (video_status=7/8). "
                "Không cần ngâm VPN; hãy đổi sang nhạc thương mại TikTok hoặc giọng TTS gốc."
            ),
            "auto_action": "replace_audio",
        })
    if policy_cnt > 0:
        playbook.append({
            "priority": "danger",
            "code": "REMOVE_VIOLATION",
            "title": f"🚨 Vi phạm Chính sách T&S (tns=201–305 / display=2,4 trên {policy_cnt} bài)",
            "detail": (
                "Video bị giới hạn độ tuổi 18+, đặt màn che nhạy cảm (display=2), khóa tương tác Duet/Share (display=4) hoặc vi phạm nặng. "
                "Cần gỡ ngay bài vi phạm để tránh cộng dồn điểm phạt làm DIE kênh, và hạ nhịp xuống 1 bài/ngày."
            ),
            "auto_action": "pacing_warmup_1",
        })
    if pending_cnt > 0:
        playbook.append({
            "priority": "info",
            "code": "WAIT_TNS_QUEUE",
            "title": f"⏳ Đang chờ quét sâu T&S (tns=101/103 trên {pending_cnt} bài) → Không đăng dồn",
            "detail": "Video đang nằm trong hàng đợi kiểm duyệt sâu (Queue). Tạm hoãn đăng bài mới ít nhất 6 giờ cho tới khi bài chuyển sang tns=102.",
            "auto_action": "pause_queue",
        })

    if niche_status == "UNCLASSIFIED":
        playbook.append({
            "priority": "warning",
            "code": "FIX_CATEGORY_0",
            "title": f"🏷️ AI chưa nhận diện được Ngách ({unclassified_count}/{cat_total} bài bị categoryType=0)",
            "detail": "Hệ thống gắn nhãn DEFAULT_UNDEFINED (0). Hãy bổ sung từ khoá ngách rõ ràng + 3–5 hashtag chuyên ngành vào Caption và phụ đề 3 giây đầu.",
            "auto_action": "optimize_caption",
        })
    elif niche_status == "DRIFTING" and dominant_cat:
        playbook.append({
            "priority": "warning",
            "code": "CONSOLIDATE_NICHE",
            "title": f"🌀 Loãng ngách ({niche_purity_pct}%) → Gom nội dung về '{dominant_cat['name']}'",
            "detail": (
                f"Kênh đang đăng phân tán {len(cat_list)} danh mục khác nhau khiến AI không định hình được tệp khán giả. "
                f"Hãy tập trung ≥70% bài đăng vào '{dominant_cat['name']}' (categoryType={dominant_cat['id']})."
            ),
            "auto_action": "focus_niche",
        })
    elif niche_status == "FOCUSED" and dominant_cat:
        sub_txt = f" · ngách con '{dominant_sub['name']}' (#{dominant_sub['id']})" if dominant_sub else ""
        playbook.append({
            "priority": "success",
            "code": "SCALE_NICHE",
            "title": f"🎯 Chuẩn tệp AI ({niche_purity_pct}% '{dominant_cat['name']}'{sub_txt})",
            "detail": f"Thuật toán đã định danh rõ tệp khán giả cho kênh (TB {dominant_cat['avg_views']} view/bài). Tiếp tục nhân bản kịch bản trong ngách này.",
            "auto_action": "keep_niche",
        })

    if (
        winning_cat
        and dominant_cat
        and winning_cat["id"] != dominant_cat["id"]
        and winning_cat["avg_views"] >= max(500, int(dominant_cat["avg_views"] * 1.5))
    ):
        ratio = round(winning_cat["avg_views"] / max(1, dominant_cat["avg_views"]), 1)
        playbook.append({
            "priority": "info",
            "code": "PIVOT_WINNING_NICHE",
            "title": f"💡 Ngách '{winning_cat['name']}' (#{winning_cat['id']}) kéo view gấp {ratio}x ngách chính",
            "detail": (
                f"Bài thuộc '{winning_cat['name']}' đạt TB {winning_cat['avg_views']} view/bài (so với {dominant_cat['avg_views']} view/bài của '{dominant_cat['name']}'). "
                "Khuyến nghị chuyển dịch trọng tâm kịch bản sang ngách đang cắn đề xuất này."
            ),
            "auto_action": "pivot_niche",
        })

    if shop_rejected_count > 0:
        playbook.append({
            "priority": "danger",
            "code": "SHOP_SUSPENDED",
            "title": f"🛒❌ Bị từ chối/đình chỉ Giỏ hàng (ec_global_verdict=2 trên {shop_rejected_count} bài)",
            "detail": "Tạm ngừng gắn link sản phẩm mới trong 7 ngày; đăng đều video tự nhiên đạt chuẩn sạch (tns=102, arb=102) để gỡ điểm hạn chế thương mại.",
            "auto_action": "pause_shop",
        })
    elif shop_eligible_count > 0:
        playbook.append({
            "priority": "success",
            "code": "SHOP_READY",
            "title": f"🛒 Đủ chuẩn gắn Giỏ hàng / Affiliate ({shop_eligible_count}/{max(1, known_penalty_total)} bài đạt ec=1)",
            "detail": "Video đạt chuẩn Sạch (tns=102, arb=102, display=0) và ec_global_verdict=1 — sẵn sàng khai thác TikTok Shop / Affiliate.",
            "auto_action": "enable_shop",
        })

    return {
        "niche_status": niche_status,
        "niche_purity_pct": niche_purity_pct,
        "classified_count": classified_count,
        "unclassified_count": unclassified_count,
        "dominant_category": dominant_cat,
        "winning_category": winning_cat,
        "dominant_sub_niche": dominant_sub,
        "categories_breakdown": cat_list,
        "sub_niches_breakdown": sub_list[:10],
        "penalty_breakdown": {
            "known_total": known_penalty_total,
            "qualified_normal": clean_cnt,
            "fyp_shadowban": fyp_sb,
            "reup_suppressed": reup_cnt,
            "audio_copyright": audio_cnt,
            "policy_violation": policy_cnt,
            "pending_review": pending_cnt,
            "discard_unavailable": unavailable_cnt,
            "shop_eligible_count": shop_eligible_count,
            "shop_rejected_count": shop_rejected_count,
            "manual_reviewed_count": manual_reviewed_count,
            "sensitive_overlay_count": sensitive_overlay_count,
            "feature_restricted_count": feature_restricted_count,
        },
        "playbook": playbook,
    }


def summarize(items: list[dict]) -> dict:
    rows = []
    authors: dict[str, int] = {}
    for item in items:
        verdict = evaluate(item)
        stats = item.get("stats") or item.get("statsV2") or {}
        author_obj = item.get("author") if isinstance(item.get("author"), dict) else {}
        author_uid = str(author_obj.get("uniqueId") or author_obj.get("unique_id") or "").strip().lstrip("@")
        if author_uid:
            authors[author_uid] = authors.get(author_uid, 0) + 1
        rows.append({
            "video_id": str(item.get("id") or item.get("aweme_id") or ""),
            "author": author_uid,
            "desc": item.get("desc") or "",
            "create_time": _int(item.get("createTime") or item.get("create_time")),
            "view_count": _int(stats.get("playCount")),
            "like_count": _int(stats.get("diggCount")),
            "comment_count": _int(stats.get("commentCount")),
            "share_count": _int(stats.get("shareCount")),
            **verdict,
        })
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["action"]] = counts.get(row["action"], 0) + 1
    dominant_author = max(authors.items(), key=lambda kv: kv[1])[0] if authors else ""
    return {
        "total": len(rows),
        "author": dominant_author,
        "authors": authors,
        "actions": counts,
        "strategy": analyze_channel_strategy(rows),
        "videos": rows,
    }


GENERIC_HASHTAGS = {
    "fyp", "foryou", "foryoupage", "fy", "viral", "trending", "tiktok", "xuhuong",
    "trend", "fypシ", "parati", "pourtoi", "fürdich", "furdich", "추천", "おすすめ",
}

# Từ khóa & Hashtag chuẩn theo categoryType (đa ngôn ngữ DE/KR/JP/EN/FR/VN) — 0 tốn API
NICHE_LEXICON: dict[int, dict[str, Any]] = {
    100: {
        "keywords": ["anime", "manga", "manhwa", "webtoon", "otaku", "animation", "cartoon", "comic", "cosplay", "hoathinh", "애니", "웹툰", "アニメ", "漫画"],
        "hashtags": {
            "DE": ["#anime", "#manga", "#animedeutschland", "#zeichentrick", "#otaku"],
            "KR": ["#애니", "#웹툰", "#만화", "#애니메이션", "#오타쿠"],
            "JP": ["#アニメ", "#漫画", "#アニメ好き", "#イラスト", "#考察"],
            "US": ["#anime", "#manga", "#animation", "#webtoon", "#animeedit"],
            "VN": ["#anime", "#manga", "#hoathinh", "#reviewanime", "#otaku"],
        },
    },
    101: {
        "keywords": ["performance", "talent", "magic", "stage", "show", "acrobat", "circus", "bieudien", "공연", "마술", "パフォーマンス"],
        "hashtags": {
            "DE": ["#talent", "#bühne", "#kunst", "#show", "#unterhaltung"],
            "KR": ["#공연", "#장기자랑", "#무대", "#아티스트", "#퍼포먼스"],
            "JP": ["#パフォーマンス", "#大道芸", "#マジック", "#ステージ", "#才能"],
            "US": ["#talent", "#performance", "#stageshow", "#amazingtalent", "#entertainment"],
            "VN": ["#bieudien", "#tainang", "#nghethuat", "#sanKhau", "#giaitri"],
        },
    },
    102: {
        "keywords": ["beauty", "makeup", "skincare", "cosmetic", "skin", "glow", "lipstick", "hautpflege", "schminken", "뷰티", "화장품", "스킨케어", "美容", "メイク", "lamdep", "mypham"],
        "hashtags": {
            "DE": ["#hautpflege", "#schminktipps", "#beautyhacks", "#kosmetik", "#glowup"],
            "KR": ["#뷰티", "#스킨케어", "#메이크업", "#화장품추천", "#꿀피부"],
            "JP": ["#美容", "#スキンケア", "#メイク", "#コスメ紹介", "#自分磨き"],
            "US": ["#skincare", "#beautytips", "#makeuphacks", "#glowingskin", "#beautyroutine"],
            "VN": ["#lamdep", "#skincare", "#makeup", "#chamsocda", "#mypham"],
        },
    },
    103: {
        "keywords": ["game", "gaming", "gamer", "esports", "gameplay", "streamer", "ps5", "xbox", "minecraft", "roblox", "valorant", "lol", "게임", "롤", "ゲーム", "実況"],
        "hashtags": {
            "DE": ["#gaming", "#zocken", "#gamer", "#gameplay", "#gamingclips"],
            "KR": ["#게임", "#게임추천", "#하이라이트", "#게이머", "#명장면"],
            "JP": ["#ゲーム", "#ゲーム実況", "#ゲーマー", "#神プレイ", "#攻略"],
            "US": ["#gaming", "#gamer", "#gameplay", "#gamingclips", "#esports"],
            "VN": ["#game", "#gaming", "#highlightgame", "#gamehay", "#streamer"],
        },
    },
    104: {
        "keywords": ["comedy", "funny", "humor", "joke", "prank", "meme", "laugh", "lustig", "witz", "스킷", "개그", "유머", "お笑い", "コント", "面白い", "haihuoc", "troll"],
        "hashtags": {
            "DE": ["#lustig", "#humor", "#witzig", "#comedy", "#alltagshumor"],
            "KR": ["#유머", "#개그", "#웃긴영상", "#공감", "#상황극"],
            "JP": ["#お笑い", "#コント", "#面白い", "#爆笑", "#あるある"],
            "US": ["#comedy", "#funny", "#humor", "#skit", "#relatable"],
            "VN": ["#haihuoc", "#giaitri", "#tieupham", "#vuinhon", "#troll"],
        },
    },
    105: {
        "keywords": ["vlog", "dailylife", "lifestyle", "routine", "morningroutine", "alltag", "일상", "브이로그", "日常", "ルーティン", "doisong", "nhatky"],
        "hashtags": {
            "DE": ["#alltag", "#vlog", "#lebensstil", "#tagesablauf", "#meinleben"],
            "KR": ["#일상", "#브이로그", "#데일리", "#일상공유", "#루틴"],
            "JP": ["#日常", "#暮らし", "#ルーティン", "#vlog", "#ライフスタイル"],
            "US": ["#dailylife", "#vlog", "#lifestyle", "#dayinmylife", "#routine"],
            "VN": ["#vlog", "#doisong", "#nhatky", "#lifestyle", "#motngay"],
        },
    },
    106: {
        "keywords": ["family", "parenting", "mom", "dad", "baby", "kids", "familie", "eltern", "kinder", "가족", "육아", "부모님", "家族", "子育て", "育児", "giadinh", "mevabe"],
        "hashtags": {
            "DE": ["#familie", "#familienleben", "#eltern", "#kinder", "#mamaalltag"],
            "KR": ["#가족", "#육아", "#육아일기", "#부모님", "#아이와함께"],
            "JP": ["#家族", "#子育て", "#育児", "#親子", "#暮らしの記録"],
            "US": ["#family", "#parenting", "#familytime", "#momlife", "#kids"],
            "VN": ["#giadinh", "#mevabe", "#chamcon", "#hanhphuc", "#nhacua"],
        },
    },
    107: {
        "keywords": ["love", "relationship", "couple", "dating", "crush", "heartbreak", "liebe", "beziehung", "paar", "연애", "커플", "사랑", "恋愛", "カップル", "tinhyeu", "tamsu"],
        "hashtags": {
            "DE": ["#liebe", "#beziehung", "#paar", "#gefühle", "#herzensmensch"],
            "KR": ["#연애", "#커플", "#사랑", "#연애상담", "#공감글"],
            "JP": ["#恋愛", "#カップル", "#恋バナ", "#好きな人", "#人間関係"],
            "US": ["#relationship", "#couple", "#love", "#datingadvice", "#emotional"],
            "VN": ["#tinhyeu", "#tamsu", "#capdoi", "#henho", "#camxuc"],
        },
    },
    108: {
        "keywords": ["drama", "shortfilm", "storytime", "movie", "series", "episode", "kurzfilm", "geschichte", "드라마", "단편영화", "썰", "ドラマ", "短編映画", "phimngan", "kichban"],
        "hashtags": {
            "DE": ["#geschichte", "#kurzfilm", "#spannung", "#storytime", "#schicksal"],
            "KR": ["#드라마", "#썰풀이", "#실화", "#반전", "#사연"],
            "JP": ["#ショートドラマ", "#物語", "#感動", "#実話", "#人間ドラマ"],
            "US": ["#shortdrama", "#storytime", "#miniseries", "#plottwist", "#shortfilm"],
            "VN": ["#phimngan", "#drama", "#cauchuyen", "#tinhhuong", "#kichtinh"],
        },
    },
    109: {
        "keywords": ["fashion", "ootd", "outfit", "style", "clothing", "streetwear", "mode", "패션", "코디", "룩북", "ファッション", "コーデ", "thoitrang", "phoido"],
        "hashtags": {
            "DE": ["#mode", "#ootd", "#outfitinspiration", "#stil", "#modetrends"],
            "KR": ["#패션", "#데일리룩", "#오오티디", "#코디추천", "#스타일"],
            "JP": ["#ファッション", "#コーデ", "#着回し", "#今日のコーデ", "#トレンド"],
            "US": ["#fashion", "#ootd", "#outfitideas", "#styleinspo", "#streetwear"],
            "VN": ["#thoitrang", "#phoido", "#ootd", "#macdep", "#style"],
        },
    },
    110: {
        "keywords": ["dubbing", "pov", "voiceover", "lipsync", "acting", "roleplay", "synchron", "더빙", "성우", "アフレコ", "声劇", "longtieng"],
        "hashtags": {
            "DE": ["#pov", "#schauspiel", "#stimme", "#synchron", "#rolle"],
            "KR": ["#더빙", "#성우", "#상황극", "#연기", "#목소리"],
            "JP": ["#アフレコ", "#声真似", "#演技", "#pov", "#セリフ"],
            "US": ["#pov", "#voiceover", "#acting", "#dubbing", "#roleplay"],
            "VN": ["#longtieng", "#pov", "#dienxuat", "#nhaigiong", "#voice"],
        },
    },
    111: {
        "keywords": ["food", "cooking", "recipe", "mukbang", "foodie", "kitchen", "baking", "essen", "kochen", "rezept", "맛집", "요리", "먹방", "레시피", "料理", "グルメ", "レシピ", "amthuc", "nauan"],
        "hashtags": {
            "DE": ["#rezept", "#kochen", "#essen", "#lecker", "#schnellerezepte"],
            "KR": ["#요리", "#레시피", "#집밥", "#먹방", "#맛집추천"],
            "JP": ["#料理", "#レシピ", "#簡単レシピ", "#おうちごはん", "#グルメ"],
            "US": ["#food", "#cooking", "#recipe", "#easyrecipe", "#foodie"],
            "VN": ["#amthuc", "#nauan", "#congthuc", "#monngon", "#reviewdoan"],
        },
    },
    112: {
        "keywords": ["sport", "sports", "football", "soccer", "basketball", "tennis", "boxing", "fußball", "스포츠", "축구", "운동경기", "スポーツ", "サッカー", "thethao", "bongda"],
        "hashtags": {
            "DE": ["#sport", "#fußball", "#athlet", "#training", "#wettkampf"],
            "KR": ["#스포츠", "#축구", "#운동", "#명승부", "#하이라이트"],
            "JP": ["#スポーツ", "#サッカー", "#野球", "#アスリート", "#名場面"],
            "US": ["#sports", "#football", "#basketball", "#athlete", "#highlights"],
            "VN": ["#thethao", "#bongda", "#vodao", "#thehinh", "#trandau"],
        },
    },
    113: {
        "keywords": ["animal", "animals", "pet", "dog", "cat", "puppy", "kitten", "wildlife", "tiere", "hund", "katze", "동물", "강아지", "고양이", "반려동물", "動物", "犬", "猫", "ペット", "dongvat", "thucung"],
        "hashtags": {
            "DE": ["#tiere", "#tierwelt", "#natur", "#hunde", "#katzen"],
            "KR": ["#동물", "#반려동물", "#강아지", "#고양이", "#힐링영상"],
            "JP": ["#動物", "#ペット", "#犬のいる暮らし", "#猫のいる暮らし", "#癒し"],
            "US": ["#animals", "#pets", "#wildlife", "#cuteanimals", "#nature"],
            "VN": ["#dongvat", "#thucung", "#chomeo", "#thegioidongvat", "#dangyeu"],
        },
    },
    114: {
        "keywords": ["news", "society", "history", "politics", "economy", "world", "culture", "nachrichten", "gesellschaft", "geschichte", "뉴스", "시사", "사회", "역사", "ニュース", "社会", "歴史", "tintuc", "xahoi", "lichsu"],
        "hashtags": {
            "DE": ["#nachrichten", "#gesellschaft", "#aktuell", "#weltgeschehen", "#hintergrund"],
            "KR": ["#뉴스", "#시사", "#사회이슈", "#상식", "#세상이야기"],
            "JP": ["#ニュース", "#社会", "#時事", "#解説", "#世界の話題"],
            "US": ["#news", "#society", "#worldnews", "#currentevents", "#culture"],
            "VN": ["#tintuc", "#xahoi", "#thoisu", "#khampha", "#lichsu"],
        },
    },
    115: {
        "keywords": ["car", "cars", "auto", "automotive", "motorcycle", "driving", "supercar", "fahrzeug", "자동차", "차량", "드라이브", "車", "バイク", "ドライブ", "xeco", "oto"],
        "hashtags": {
            "DE": ["#auto", "#autos", "#fahrzeug", "#automobil", "#fahrbericht"],
            "KR": ["#자동차", "#차스타그램", "#드라이브", "#신차", "#오토바이"],
            "JP": ["#車", "#愛車", "#ドライブ", "#カスタムカー", "#バイク"],
            "US": ["#cars", "#automotive", "#supercars", "#cartok", "#driving"],
            "VN": ["#xeco", "#oto", "#xemay", "#reviewxe", "#meoxe"],
        },
    },
    116: {
        "keywords": [
            "education", "knowledge", "facts", "science", "learn", "study", "psychology", "didyouknow",
            "wissen", "fakten", "bildung", "lernen", "wissenschaft", "psychologie", "erklärung",
            "지식", "교육", "상식", "과학", "공부", "심리학", "팩트",
            "知識", "雑学", "勉強", "科学", "心理学", "豆知識",
            "kienthuc", "giaoduc", "khoahoc", "suthat", "baihoc",
        ],
        "hashtags": {
            "DE": ["#wissen", "#fakten", "#bildung", "#allgemeinwissen", "#lernen"],
            "KR": ["#지식", "#상식", "#교양", "#과학", "#알아두면좋은정보"],
            "JP": ["#雑学", "#豆知識", "#学び", "#科学", "#教養"],
            "US": ["#education", "#facts", "#didyouknow", "#science", "#knowledge"],
            "VN": ["#kienthuc", "#giaoduc", "#khoahoc", "#suthatthuvi", "#hocmoi"],
        },
    },
    117: {
        "keywords": ["fitness", "health", "gym", "workout", "yoga", "nutrition", "wellness", "gesundheit", "ernährung", "건강", "운동", "헬스", "다이어트", "健康", "筋トレ", "ダイエット", "suckhoe", "thehinh"],
        "hashtags": {
            "DE": ["#gesundheit", "#fitness", "#ernährung", "#wohlbefinden", "#gesundleben"],
            "KR": ["#건강", "#운동", "#헬스", "#건강정보", "#생활습관"],
            "JP": ["#健康", "#フィットネス", "#筋トレ", "#ストレッチ", "#健康習慣"],
            "US": ["#health", "#fitness", "#wellness", "#workout", "#healthylifestyle"],
            "VN": ["#suckhoe", "#thehinh", "#gym", "#songkhoe", "#dinhduong"],
        },
    },
    118: {
        "keywords": ["tech", "technology", "ai", "smartphone", "gadget", "pc", "iphone", "android", "software", "technik", "기술", "테크", "IT", "스마트폰", "テクノロジー", "ガジェット", "スマホ", "congnghe", "thuthuat"],
        "hashtags": {
            "DE": ["#technik", "#technologie", "#digital", "#gadgets", "#zukunft"],
            "KR": ["#테크", "#IT정보", "#스마트폰", "#가젯", "#인공지능"],
            "JP": ["#テクノロジー", "#ガジェット", "#便利機能", "#スマホ", "#最新技術"],
            "US": ["#tech", "#technology", "#gadgets", "#techtips", "#innovation"],
            "VN": ["#congnghe", "#thuthuat", "#reviewcongnghe", "#ai", "#meohay"],
        },
    },
    119: {
        "keywords": ["music", "singing", "dance", "dancing", "song", "cover", "choreography", "musik", "tanzen", "노래", "댄스", "음악", "커버", "音楽", "ダンス", "歌ってみた", "cahat", "nhaymua"],
        "hashtags": {
            "DE": ["#musik", "#tanzen", "#gesang", "#rhythmus", "#melodie"],
            "KR": ["#음악", "#노래", "#댄스", "#커버곡", "#안무"],
            "JP": ["#音楽", "#ダンス", "#歌ってみた", "#踊ってみた", "#リズム"],
            "US": ["#music", "#dance", "#singing", "#cover", "#choreography"],
            "VN": ["#amnhac", "#cahat", "#nhaymua", "#cover", "#vudao"],
        },
    },
}


def validate_caption_for_niche(
    caption: str,
    target_category_id: int | None = None,
    country: str = "DE",
    duration_sec: int = 65,
) -> dict[str, Any]:
    """Kiểm tra Caption & Hashtag trước khi đăng (Offline 100%, 0 gọi API ngoài):
    - Dự đoán categoryType từ từ khoá & hashtag đa ngôn ngữ.
    - Phát hiện lệch ngách (Niche Drift) so với target_category_id của kênh.
    - Phát hiện rủi ro T&S / Spam Hashtag / Thiếu chuẩn BKT 60s.
    - Gợi ý bộ Hashtag bản địa chuẩn ngách để gắn 1-Click.
    """
    import re

    text = (caption or "").strip()
    lower = text.lower()
    raw_tags = re.findall(r"#([\w\u00C0-\u024F\u1E00-\u1EFF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+)", text)
    tags_lower = [t.lower() for t in raw_tags]
    unique_tags = list(dict.fromkeys(tags_lower))

    generic_used = [t for t in unique_tags if t in GENERIC_HASHTAGS]
    niche_tags_used = [t for t in unique_tags if t not in GENERIC_HASHTAGS]

    # Tính điểm khớp từng categoryType
    scores: dict[int, int] = {}
    matched_terms: dict[int, list[str]] = {}
    for cid, lex in NICHE_LEXICON.items():
        sc = 0
        hits: list[str] = []
        for kw in lex["keywords"]:
            kw_l = kw.lower()
            if f"#{kw_l}" in lower or kw_l in unique_tags:
                sc += 3
                hits.append(f"#{kw}")
            elif kw_l in lower:
                sc += 2
                hits.append(kw)
        for c_tags in lex["hashtags"].values():
            for h in c_tags:
                hl = h.lstrip("#").lower()
                if hl in unique_tags and f"#{hl}" not in [x.lower() for x in hits]:
                    sc += 3
                    hits.append(h)
        if sc > 0:
            scores[cid] = sc
            matched_terms[cid] = hits[:6]

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    inferred_primary = category_label(ranked[0][0]) if ranked else category_label(0)
    target_cat = category_label(target_category_id) if target_category_id else None

    warnings: list[dict[str, str]] = []
    passed: list[str] = []
    score = 100

    # 1. Kiểm tra độ dài mô tả
    plain_words = re.sub(r"#\S+", "", text).strip().split()
    if len(plain_words) < 4:
        score -= 20
        warnings.append({
            "level": "warning",
            "title": "Mô tả quá ngắn (< 4 từ ngoài hashtag)",
            "fix": "Viết ít nhất 1–2 câu mô tả chứa từ khoá ngách ở 80 ký tự đầu để AI của TikTok phân loại tránh bị categoryType=0.",
        })
    else:
        passed.append(f"Độ dài câu dẫn tốt ({len(plain_words)} từ khoá ngữ cảnh)")

    # 2. Kiểm tra số lượng & chất lượng Hashtag
    if len(raw_tags) == 0:
        score -= 25
        warnings.append({
            "level": "danger",
            "title": "Không có Hashtag định danh ngách",
            "fix": "Thêm 3–5 hashtag chuyên ngành theo ngôn ngữ bản địa để thuật toán gắn đúng diversificationId.",
        })
    elif len(raw_tags) > 8:
        score -= 15
        warnings.append({
            "level": "warning",
            "title": f"Dư thừa Hashtag ({len(raw_tags)} tag > ngưỡng tối ưu 3–6 tag)",
            "fix": "Quá nhiều hashtag làm loãng trọng số phân loại AI và dễ bị gắn cờ spam hiển thị.",
        })
    elif len(niche_tags_used) == 0 and len(generic_used) > 0:
        score -= 22
        warnings.append({
            "level": "danger",
            "title": "Chỉ toàn Hashtag chung (#fyp, #viral) — Không có Hashtag ngách",
            "fix": "Các tag #fyp/#viral không giúp AI nhận diện chủ đề (dễ rơi vào categoryType=0 DEFAULT_UNDEFINED). Hãy thêm ít nhất 3 hashtag ngách.",
        })
    else:
        passed.append(f"Cấu trúc Hashtag chuẩn ({len(niche_tags_used)} tag ngách, {len(generic_used)} tag xu hướng)")

    if len(raw_tags) != len(unique_tags):
        score -= 10
        warnings.append({
            "level": "warning",
            "title": "Có Hashtag bị lặp lại trong cùng Caption",
            "fix": "Xoá các hashtag trùng lặp để tránh bị bộ lọc spam đánh giá thấp.",
        })

    # 3. Kiểm tra độ khớp Ngách AI (Niche Alignment)
    niche_alignment = "UNKNOWN"
    if target_cat and target_cat["id"] != 0:
        tid = int(target_cat["id"])
        target_score = scores.get(tid, 0)
        top_id = ranked[0][0] if ranked else 0
        if target_score >= 3 and (top_id == tid or target_score >= scores.get(top_id, 0) * 0.7):
            niche_alignment = "MATCH"
            passed.append(f"Khớp ngách mục tiêu '{target_cat['name']}' (#{tid}) — Tín hiệu: {', '.join(matched_terms.get(tid, []))}")
        elif ranked and top_id != tid and target_score == 0:
            niche_alignment = "DRIFT"
            score -= 28
            top_lbl = category_label(top_id)
            warnings.append({
                "level": "danger",
                "title": f"Lệch ngách AI: Caption nghiêng về '{top_lbl['name']}' (#{top_id}) thay vì '{target_cat['name']}' (#{tid})",
                "fix": f"Đăng bài lệch ngách sẽ làm tụt độ thuần ngách của kênh. Hãy thay bằng bộ từ khoá/hashtag thuộc '{target_cat['name']}'.",
            })
        else:
            niche_alignment = "WEAK"
            score -= 15
            warnings.append({
                "level": "warning",
                "title": f"Chưa đủ từ khoá đặc trưng của ngách '{target_cat['name']}' (#{tid})",
                "fix": "Bấm nút 'Chèn Hashtag Chuẩn Ngách' bên dưới để bổ sung tín hiệu phân loại cho AI.",
            })
    elif ranked:
        niche_alignment = "INFERRED"
        passed.append(f"AI nhận diện rõ ngách '{inferred_primary['name']}' (#{inferred_primary['id']})")
    else:
        niche_alignment = "UNCLASSIFIED_RISK"
        score -= 18
        warnings.append({
            "level": "warning",
            "title": "Nguy cơ bị phân loại categoryType=0 (Chưa phân loại)",
            "fix": "Không tìm thấy từ khoá thuộc 20 danh mục core của TikTok. Hãy bổ sung từ khoá chủ đề rõ ràng.",
        })

    # 4. Kiểm tra từ khoá nhạy cảm T&S / Spam / Link ngoài
    spam_triggers: list[str] = []
    if re.search(r"(https?://|www\.|t\.me/|bit\.ly/|linktr\.ee)", lower):
        spam_triggers.append("external_url")
        score -= 25
        warnings.append({
            "level": "danger",
            "title": "Chứa đường dẫn ngoài (External URL) trong Caption",
            "fix": "Đường dẫn ngoài trong mô tả dễ kích hoạt cờ hạn chế phân phối (display_penalty_type=3) hoặc tns_status=2xx.",
        })
    for pat, label in (
        (r"\b(follow for follow|f4f|like4like|l4l)\b", "engagement_bait"),
        (r"\b(free money|easy cash|guaranteed income|100% free)\b", "financial_spam"),
        (r"\b(link in bio|check bio|click bio)\b", "bio_redirect"),
    ):
        if re.search(pat, lower):
            spam_triggers.append(label)
            score -= 18
            warnings.append({
                "level": "danger",
                "title": f"Chứa cụm từ nhạy cảm dễ bị T&S bóp tương tác ({label})",
                "fix": "Xoá các cụm từ kêu gọi chéo / dẫn link bio lộ liễu để tránh bị đánh dấu spam hiển thị.",
            })

    # 5. Kiểm tra thời lượng chuẩn BKT (Creativity Program >= 60s)
    if 0 < int(duration_sec or 0) < 60:
        warnings.append({
            "level": "info",
            "title": f"Thời lượng {duration_sec}s < 60s (Chưa đủ chuẩn tính tiền RPM BKT)",
            "fix": "Chương trình Sáng tạo (Creator Rewards / BKT) yêu cầu video dài từ 60–62 giây trở lên để ghi nhận doanh thu.",
        })
    elif int(duration_sec or 0) >= 60:
        passed.append(f"Thời lượng {duration_sec}s đạt chuẩn bật kiếm tiền BKT (≥60s)")

    cc = (country or "DE").strip().upper()
    if cc not in ("DE", "KR", "JP", "US", "VN"):
        cc = "DE" if cc in ("AT", "CH") else ("US" if cc in ("GB", "CA", "AU") else "DE")

    rec_cat_id = int(target_cat["id"]) if (target_cat and target_cat["id"] in NICHE_LEXICON) else (ranked[0][0] if ranked else 116)
    rec_lex = NICHE_LEXICON.get(rec_cat_id, NICHE_LEXICON[116])
    rec_tags = rec_lex["hashtags"].get(cc) or rec_lex["hashtags"]["US"]

    score = max(5, min(100, score))
    verdict = "READY" if score >= 80 else ("NEEDS_TWEAK" if score >= 55 else "DANGER")
    return {
        "score": score,
        "verdict": verdict,
        "niche_alignment": niche_alignment,
        "niche_drift_risk": niche_alignment == "DRIFT",
        "inferred_category": inferred_primary,
        "detected_primary": {
            "category_id": inferred_primary["id"],
            "identifier": inferred_primary["identifier"],
            "name": inferred_primary["name"],
        },
        "target_category": target_cat,
        "hashtag_count": len(raw_tags),
        "niche_hashtag_count": len(niche_tags_used),
        "generic_hashtag_count": len(generic_used),
        "spam_triggers": spam_triggers,
        "matched_signals": [
            {"category": category_label(cid), "score": sc, "terms": matched_terms.get(cid, [])}
            for cid, sc in ranked[:3]
        ],
        "recommended_hashtags": rec_tags,
        "suggested_hashtags": rec_tags,
        "recommended_country": cc,
        "warnings": warnings,
        "passed": passed,
    }


HOOK_TEMPLATES: dict[str, list[dict[str, str]]] = {
    "DE": [
        {
            "angle": "CURIOSITY_GAP",
            "badge": "🧠 Kích thích tò mò (3s đầu)",
            "tpl": "Kaum jemand weiß das über {topic} – Fakt #3 verändert deinen Blick komplett! Schau bis zum Ende.",
            "why": "Tăng tỉ lệ dừng ngón tay (Thumb-stop rate) trong 3 giây đầu tại thị trường Đức.",
        },
        {
            "angle": "MISTAKE_WARNING",
            "badge": "🔥 Cảnh báo sai lầm (Né mất mát)",
            "tpl": "90% machen diesen Fehler bei {topic}, ohne es zu merken! Machst du das etwa auch noch?",
            "why": "Tâm lý sợ bỏ lỡ / sợ sai giúp tăng mạnh tỉ lệ Share & Save.",
        },
        {
            "angle": "RETENTION_62S",
            "badge": "⏱️ Giữ chân 62s ăn trọn RPM BKT",
            "tpl": "Die Wahrheit über {topic} in 60 Sekunden erklärt – was bei Sekunde 52 passiert, erwartet niemand!",
            "why": "Neo tâm lý chờ tới giây 52+ để vượt ngưỡng Qualified View (≥5s & xem hết bài ≥60s) của Creator Rewards.",
        },
        {
            "angle": "CONTRARIAN_DEBATE",
            "badge": "⚖️ Tranh luận ngược đời (Kéo Comment)",
            "tpl": "Unpopuläre Meinung zu {topic}: Warum fast alle falsch liegen! Stimmst du zu oder siehst du das anders?",
            "why": "Câu hỏi mở kích thích bình luận tranh luận dưới bài — tín hiệu trọng số cao nhất để đẩy FYP.",
        },
        {
            "angle": "RANKING_TIER",
            "badge": "📊 Xếp hạng cấp độ (Tăng Completion)",
            "tpl": "Top 3 unglaubliche Fakten über {topic}: Nummer 1 kennen selbst Experten kaum!",
            "why": "Cấu trúc đếm ngược 3 → 1 giữ biểu đồ Retention đi ngang đến cuối video.",
        },
        {
            "angle": "SHOP_SOFT_CTA",
            "badge": "🛒 Chuyển đổi mềm (Chuẩn sạch ec=1)",
            "tpl": "Mein ehrlicher Alltagstest zu {topic}: Lohnt es sich wirklich? Hier ist mein Fazit nach 7 Tagen.",
            "why": "Review trải nghiệm thực tế không chứa từ khoá spam thương mại, giữ an toàn ec_global_verdict = 1.",
        },
    ],
    "KR": [
        {
            "angle": "CURIOSITY_GAP",
            "badge": "🧠 Kích thích tò mò (3s đầu)",
            "tpl": "{topic}에 대해 99%가 모르는 충격적인 사실 3가지! 마지막 세 번째는 진짜 소름 돋네요.",
            "why": "Đánh trúng tâm lý tò mò nhanh của người xem Hàn Quốc.",
        },
        {
            "angle": "MISTAKE_WARNING",
            "badge": "🔥 Cảnh báo sai lầm (Né mất mát)",
            "tpl": "아직도 {topic} 이렇게 하세요? 한국인들이 가장 많이 하는 실수 TOP 3 정리했습니다!",
            "why": "Tăng mạnh lượt Lưu (Bookmark) để xem lại.",
        },
        {
            "angle": "RETENTION_62S",
            "badge": "⏱️ Giữ chân 62s ăn trọn RPM BKT",
            "tpl": "딱 1분 만에 끝내는 {topic} 핵심 요약! 50초에 나오는 반전 결과를 절대 놓치지 마세요.",
            "why": "Giữ người xem vượt mốc 50s cho video BKT ≥60s.",
        },
        {
            "angle": "CONTRARIAN_DEBATE",
            "badge": "⚖️ Tranh luận ngược đời (Kéo Comment)",
            "tpl": "{topic} 솔직히 다들 어떻게 생각하시나요? 댓글에서 의견이 완전히 갈리고 있습니다!",
            "why": "Kéo bình luận tranh luận đẩy điểm thuật toán.",
        },
        {
            "angle": "RANKING_TIER",
            "badge": "📊 Xếp hạng cấp độ (Tăng Completion)",
            "tpl": "전문가만 아는 {topic} 현실 티어표 공개! 1위는 정말 예상 밖이네요.",
            "why": "Giữ chân người xem chờ kết quả Top 1.",
        },
        {
            "angle": "SHOP_SOFT_CTA",
            "badge": "🛒 Chuyển đổi mềm (Chuẩn sạch ec=1)",
            "tpl": "일주일 동안 직접 써본 {topic} 솔직 후기! 장단점 그대로 말씀드립니다.",
            "why": "An toàn kiểm duyệt thương mại điện tử TikTok Shop.",
        },
    ],
    "JP": [
        {
            "angle": "CURIOSITY_GAP",
            "badge": "🧠 Kích thích tò mò (3s đầu)",
            "tpl": "実はあまり知られていない{topic}の衝撃の事実3選。最後の1つは知っておかないと損します！",
            "why": "Tối ưu tỉ lệ giữ chân 3 giây đầu cho tệp người xem Nhật Bản.",
        },
        {
            "angle": "MISTAKE_WARNING",
            "badge": "🔥 Cảnh báo sai lầm (Né mất mát)",
            "tpl": "{topic}で絶対にやってはいけないNG行動3つ！無意識にやっていませんか？",
            "why": "Văn phong cảnh báo lịch sự cực kỳ hiệu quả tại Nhật (tăng Save/Bookmark).",
        },
        {
            "angle": "RETENTION_62S",
            "badge": "⏱️ Giữ chân 62s ăn trọn RPM BKT",
            "tpl": "60秒でわかる{topic}の真実。50秒あたりの展開が一番重要なので最後まで見てください！",
            "why": "Kéo thời lượng xem trung bình vượt 50 giây để ăn RPM cao tại Nhật.",
        },
        {
            "angle": "CONTRARIAN_DEBATE",
            "badge": "⚖️ Tranh luận ngược đời (Kéo Comment)",
            "tpl": "{topic}について皆さんはどう思いますか？ぜひコメント欄で本音を教えてください！",
            "why": "Kích thích bình luận tự nhiên dưới video.",
        },
        {
            "angle": "RANKING_TIER",
            "badge": "📊 Xếp hạng cấp độ (Tăng Completion)",
            "tpl": "{topic}の意外なランキングTOP3！第1位はまさかの結果でした。",
            "why": "Cấu trúc Ranking TOP 3 cực kỳ phổ biến trên TikTok Nhật.",
        },
        {
            "angle": "SHOP_SOFT_CTA",
            "badge": "🛒 Chuyển đổi mềm (Chuẩn sạch ec=1)",
            "tpl": "{topic}を7日間ガチ検証してみた結果…リアルな感想を正直にレビューします。",
            "why": "Chuẩn sạch kiểm duyệt ec_global_verdict = 1.",
        },
    ],
    "US": [
        {
            "angle": "CURIOSITY_GAP",
            "badge": "🧠 Kích thích tò mò (3s đầu)",
            "tpl": "Almost nobody knows this hidden truth about {topic} — #3 will completely change how you see it!",
            "why": "High 3-second thumb-stop hook for English-speaking FYP.",
        },
        {
            "angle": "MISTAKE_WARNING",
            "badge": "🔥 Cảnh báo sai lầm (Né mất mát)",
            "tpl": "90% of people make this exact mistake with {topic} without realizing it. Are you doing this too?",
            "why": "Loss-aversion trigger that boosts shares and saves.",
        },
        {
            "angle": "RETENTION_62S",
            "badge": "⏱️ Giữ chân 62s ăn trọn RPM BKT",
            "tpl": "The full truth about {topic} explained in 60 seconds — wait for the twist at 0:52!",
            "why": "Anchors viewer retention past 50s for Creator Rewards qualified views.",
        },
        {
            "angle": "CONTRARIAN_DEBATE",
            "badge": "⚖️ Tranh luận ngược đời (Kéo Comment)",
            "tpl": "Unpopular opinion about {topic}: why most experts got it wrong. Do you agree or disagree?",
            "why": "Drives comment velocity to trigger second-wave FYP distribution.",
        },
        {
            "angle": "RANKING_TIER",
            "badge": "📊 Xếp hạng cấp độ (Tăng Completion)",
            "tpl": "Ranking the top 3 mind-blowing facts about {topic} — #1 is almost unbelievable!",
            "why": "Countdown structure keeps completion rate high.",
        },
        {
            "angle": "SHOP_SOFT_CTA",
            "badge": "🛒 Chuyển đổi mềm (Chuẩn sạch ec=1)",
            "tpl": "I tested {topic} for 7 days straight so you don't have to — here is my honest verdict.",
            "why": "Clean native review hook that passes ec_global_verdict = 1.",
        },
    ],
    "VN": [
        {
            "angle": "CURIOSITY_GAP",
            "badge": "🧠 Kích thích tò mò (3s đầu)",
            "tpl": "99% mọi người chưa biết sự thật ẩn giấu về {topic} — điều số 3 thực sự gây bất ngờ!",
            "why": "Giữ chân người xem lướt qua trong 3 giây đầu tiên.",
        },
        {
            "angle": "MISTAKE_WARNING",
            "badge": "🔥 Cảnh báo sai lầm (Né mất mát)",
            "tpl": "Đừng lặp lại sai lầm phổ biến này khi tìm hiểu về {topic} nếu không muốn tốn thời gian!",
            "why": "Tăng tỉ lệ Lưu video (Bookmark) và Chia sẻ.",
        },
        {
            "angle": "RETENTION_62S",
            "badge": "⏱️ Giữ chân 62s ăn trọn RPM BKT",
            "tpl": "Giải mã toàn bộ về {topic} trong 60 giây — khoảnh khắc ở giây thứ 52 mới là mấu chốt!",
            "why": "Kéo thời lượng xem vượt mốc 50s cho video bật kiếm tiền.",
        },
        {
            "angle": "CONTRARIAN_DEBATE",
            "badge": "⚖️ Tranh luận ngược đời (Kéo Comment)",
            "tpl": "Góc nhìn ngược đám đông về {topic}: Bạn đồng tình hay phản đối quan điểm này?",
            "why": "Kích thích bình luận đẩy tương tác tự nhiên.",
        },
        {
            "angle": "RANKING_TIER",
            "badge": "📊 Xếp hạng cấp độ (Tăng Completion)",
            "tpl": "Top 3 sự thật thú vị nhất về {topic}: Vị trí số 1 hiếm ai ngờ tới!",
            "why": "Cấu trúc đếm ngược giữ chân tới cuối video.",
        },
        {
            "angle": "SHOP_SOFT_CTA",
            "badge": "🛒 Chuyển đổi mềm (Chuẩn sạch ec=1)",
            "tpl": "Trải nghiệm thực tế 7 ngày với {topic}: Ưu nhược điểm thật sự có đáng như lời đồn?",
            "why": "An toàn gắn giỏ hàng TikTok Shop (ec_global_verdict = 1).",
        },
    ],
}


def caption_shingles(text: str) -> set[str]:
    """Tách văn bản thành tập từ khoá chuẩn hoá + bigram để đo độ trùng lặp Caption giữa các kênh (0 API)."""
    import re
    cleaned = re.sub(r"#\S+", " ", (text or "").lower())
    tokens = [
        t for t in re.findall(r"[\w\u00C0-\u024F\u1E00-\u1EFF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+", cleaned)
        if len(t) >= 2
    ]
    if not tokens:
        return set()
    shingles = set(tokens)
    for i in range(len(tokens) - 1):
        shingles.add(f"{tokens[i]}_{tokens[i + 1]}")
    return shingles


def jaccard_similarity(text_a: str, text_b: str) -> float:
    sa = caption_shingles(text_a)
    sb = caption_shingles(text_b)
    if not sa or not sb:
        return 0.0
    return round(len(sa & sb) / float(len(sa | sb)), 3)


def mutate_viral_hooks(
    topic: str,
    target_category_id: int | None = None,
    country: str = "DE",
    duration_sec: int = 65,
) -> dict[str, Any]:
    """Tạo 6 biến thể Hook & Caption tâm lý học đa ngôn ngữ (DE/KR/JP/US/VN) + xoay vòng Hashtag chống trùng lặp giữa các kênh (0 API)."""
    import re

    raw = (topic or "").strip()
    clean_topic = re.sub(r"#\S+", "", raw).strip(" -–—:.,!?")
    if not clean_topic:
        clean_topic = {
            "DE": "dieses spannende Thema im Alltag",
            "KR": "일상 속 놀라운 지식",
            "JP": "日常の意外な雑学",
            "US": "this fascinating everyday topic",
            "VN": "chủ đề thú vị này",
        }.get((country or "DE").upper(), "dieses spannende Thema")

    cc = (country or "DE").strip().upper()
    if cc not in HOOK_TEMPLATES:
        cc = "DE" if cc in ("AT", "CH") else ("US" if cc in ("GB", "CA", "AU") else "DE")

    # Tự động nhận diện category nếu chưa truyền
    base_eval = validate_caption_for_niche(raw, target_category_id=target_category_id, country=cc, duration_sec=duration_sec)
    cat_id = int(target_category_id) if (target_category_id and int(target_category_id) in NICHE_LEXICON) else int(base_eval["inferred_category"]["id"] or 116)
    if cat_id not in NICHE_LEXICON:
        cat_id = 116
    cat_info = category_label(cat_id)
    lex = NICHE_LEXICON[cat_id]
    base_tags = list(lex["hashtags"].get(cc) or lex["hashtags"]["US"])
    kw_pool = [f"#{k}" for k in lex["keywords"][:8] if k.isalpha() and len(k) >= 3]
    all_tag_pool = list(dict.fromkeys(base_tags + kw_pool))

    templates = HOOK_TEMPLATES[cc]
    variants: list[dict[str, Any]] = []
    for idx, item in enumerate(templates):
        # Xoay vòng bộ 4 hashtag cho từng biến thể để 6 kênh đăng cùng chủ đề không bị trùng fingerprint hashtag
        rotated_tags: list[str] = []
        if all_tag_pool:
            for offset in range(min(4, len(all_tag_pool))):
                rotated_tags.append(all_tag_pool[(idx + offset) % len(all_tag_pool)])
        body_text = item["tpl"].format(topic=clean_topic)
        full_caption = f"{body_text} {' '.join(rotated_tags)}".strip()
        sim_to_raw = jaccard_similarity(raw, body_text) if raw else 0.0
        variants.append({
            "index": idx + 1,
            "angle": item["angle"],
            "badge": item["badge"],
            "why": item["why"],
            "caption": full_caption,
            "hashtags": rotated_tags,
            "uniqueness_pct": max(55, int(round((1.0 - sim_to_raw) * 100))),
        })

    return {
        "topic": clean_topic,
        "country": cc,
        "category": cat_info,
        "duration_sec": duration_sec,
        "variants": variants,
    }


def _infer_resolution_tier(gear: dict, width: int, height: int) -> str | None:
    """Nhận diện mức độ phân giải ('360p', '540p', '720p', '1080p') từ VideoExtra, GearName hoặc kích thước khung hình."""
    extra_raw = gear.get("VideoExtra")
    if isinstance(extra_raw, str) and extra_raw.strip():
        try:
            extra_obj = json.loads(extra_raw)
            if isinstance(extra_obj, dict):
                defn = str(extra_obj.get("definition") or "").strip().lower()
                if defn in ("360p", "480p", "540p", "720p", "1080p"):
                    return "360p" if defn == "480p" else defn
        except Exception:
            pass
    gear_name = str(gear.get("GearName") or "").lower()
    for tier, token in (("1080p", "1080"), ("720p", "720"), ("540p", "540"), ("360p", "360"), ("360p", "480")):
        if token in gear_name:
            return tier
    short_side = min(width, height) if (width > 0 and height > 0) else 0
    if short_side >= 1000:
        return "1080p"
    if short_side >= 700:
        return "720p"
    if short_side >= 500:
        return "540p"
    if 0 < short_side <= 480:
        return "360p"
    return None


def parse_video_detail_item(item: dict, fallback_country: str = "") -> dict:
    """Trích xuất báo cáo chi tiết cho 1 video từ itemStruct của TikTok (tiêu đề, views/likes/comments,
    quốc gia, thời gian tạo, thời lượng, nguồn đăng, dung lượng & kích thước 360p/540p/720p/1080p,
    Shadowban, Trùng lặp, Ngách AI & penaltyContext)."""
    from datetime import datetime

    verdict = evaluate(item)
    vid = str(item.get("id") or item.get("aweme_id") or "").strip()
    desc = str(item.get("desc") or "").strip()
    author_obj = item.get("author") if isinstance(item.get("author"), dict) else {}
    author_uid = str(author_obj.get("uniqueId") or author_obj.get("unique_id") or "").strip().lstrip("@")
    author_nick = str(author_obj.get("nickname") or "").strip()

    stats = item.get("stats") or item.get("statsV2") or item.get("statistics") or {}
    views = _int(stats.get("playCount") or stats.get("play_count")) or 0
    likes = _int(stats.get("diggCount") or stats.get("digg_count")) or 0
    comments = _int(stats.get("commentCount") or stats.get("comment_count")) or 0
    shares = _int(stats.get("shareCount") or stats.get("share_count")) or 0
    collects = _int(stats.get("collectCount") or stats.get("collect_count")) or 0

    ctime = _int(item.get("createTime") or item.get("create_time")) or 0
    create_time_str = datetime.fromtimestamp(ctime).strftime("%Y-%m-%d %H:%M:%S") if ctime > 0 else "—"

    country = str(
        item.get("locationCreated")
        or item.get("region")
        or (author_obj.get("region") if isinstance(author_obj, dict) else "")
        or fallback_country
        or "—"
    ).strip().upper()

    v_obj = item.get("video") if isinstance(item.get("video"), dict) else {}
    duration = _int(v_obj.get("duration") or item.get("duration")) or 0
    vq_score = str(v_obj.get("VQScore") or "").strip()
    codec_main = str(v_obj.get("codecType") or "").strip()
    cover_url = str(v_obj.get("cover") or v_obj.get("originCover") or "").strip()

    # Bóc tách từng mức độ phân giải từ video.bitrateInfo
    tiers: dict[str, str] = {}
    streams: list[dict] = []
    bitrate_list = v_obj.get("bitrateInfo") if isinstance(v_obj.get("bitrateInfo"), list) else []
    for gear in bitrate_list:
        if not isinstance(gear, dict):
            continue
        play_addr = gear.get("PlayAddr") if isinstance(gear.get("PlayAddr"), dict) else {}
        data_size = _int(play_addr.get("DataSize") or gear.get("DataSize")) or 0
        w = _int(play_addr.get("Width") or gear.get("Width")) or 0
        h = _int(play_addr.get("Height") or gear.get("Height")) or 0
        tier = _infer_resolution_tier(gear, w, h)
        size_mb = round(data_size / (1024.0 * 1024.0), 1) if data_size > 0 else 0.0
        dim_str = f"{w}x{h}" if (w > 0 and h > 0) else ""
        label = f"{size_mb}MB {dim_str}".strip() if size_mb > 0 else dim_str
        codec = str(gear.get("CodecType") or "").strip()
        bitrate = _int(gear.get("Bitrate")) or 0
        if tier and label and tier not in tiers:
            tiers[tier] = label
        streams.append({
            "tier": tier or str(gear.get("GearName") or "stream"),
            "gear_name": str(gear.get("GearName") or ""),
            "size_mb": size_mb,
            "width": w,
            "height": h,
            "codec": codec,
            "bitrate": bitrate,
            "label": label or "—",
        })

    # Fallback nếu video chỉ có kích thước gốc ở cấp ngoài cùng
    if not tiers:
        top_w = _int(v_obj.get("width")) or 0
        top_h = _int(v_obj.get("height")) or 0
        top_size = _int(v_obj.get("size")) or 0
        top_def = str(v_obj.get("definition") or v_obj.get("ratio") or "").strip().lower()
        tier = top_def if top_def in ("360p", "540p", "720p", "1080p") else _infer_resolution_tier({}, top_w, top_h)
        if tier and (top_size > 0 or (top_w > 0 and top_h > 0)):
            mb = round(top_size / (1024.0 * 1024.0), 1) if top_size > 0 else 0.0
            dim = f"{top_w}x{top_h}" if (top_w > 0 and top_h > 0) else ""
            tiers[tier] = f"{mb}MB {dim}".strip() if mb > 0 else dim

    resolutions = {
        "360p": tiers.get("360p") or "—",
        "540p": tiers.get("540p") or "—",
        "720p": tiers.get("720p") or "—",
        "1080p": tiers.get("1080p") or "—",
    }

    # Đánh giá Shadowban & Trùng lặp rõ ràng
    flags = verdict["flags"]
    pen = verdict["penalty"]
    idx_enabled = verdict["index_enabled"]

    if flags.get("is_shadowbanned"):
        shadowban = {"flagged": True, "label": "🚫 Có (Chặn FYP · display_penalty_type=3)"}
    elif idx_enabled is False:
        shadowban = {"flagged": True, "label": "🚫 Có (De-index · indexEnabled=false)"}
    elif flags.get("is_severe") or flags.get("is_restricted"):
        shadowban = {"flagged": True, "label": f"⚠️ Bị hạn chế T&S (tns={pen.get('tns_status')})"}
    elif flags.get("is_pending") or item.get("isReviewing"):
        shadowban = {"flagged": True, "label": "⏳ Đang chờ duyệt"}
    else:
        shadowban = {"flagged": False, "label": "✅ Không"}

    if flags.get("is_reup") or item.get("isOriginal") is False:
        duplicate = {"flagged": True, "label": f"🚫 Bị cờ Reup / Trùng lặp (arb={pen.get('arb_content_safety_status') or 301})"}
    elif flags.get("is_muted"):
        duplicate = {"flagged": True, "label": f"🔇 Bản quyền âm thanh (arb={pen.get('arb_content_safety_status')})"}
    else:
        duplicate = {"flagged": False, "label": "✅ An toàn"}

    upload_source = "Web"
    res_line = f"360p: {resolutions['360p']} | 720p: {resolutions['720p']} | 1080p: {resolutions['1080p']}"
    if resolutions["540p"] != "—" and resolutions["720p"] == "—" and resolutions["1080p"] == "—":
        res_line = f"360p: {resolutions['360p']} | 540p: {resolutions['540p']} | 720p: {resolutions['720p']} | 1080p: {resolutions['1080p']}"

    telegram_text = "\n".join([
        f"📝 Tiêu đề: {desc or '(Không có tiêu đề)'}",
        f"👁️ Views: {views:,} | ❤️ Likes: {likes:,} | 💬 Comments: {comments:,}",
        f"🌍 Quốc gia: {country}",
        f"📅 Thời gian tạo: {create_time_str}",
        f"⏱️ {duration}s · ⬆️🌐 {upload_source}",
        f"📐 {res_line}",
        f"🚫 Shadowban: {shadowban['label']}",
        f"🔁 Trùng lặp: {duplicate['label']}",
    ])

    return {
        "video_id": vid,
        "author": author_uid,
        "author_nickname": author_nick,
        "desc": desc,
        "cover_url": cover_url,
        "views": views,
        "likes": likes,
        "comments": comments,
        "shares": shares,
        "collects": collects,
        "country": country,
        "create_time": ctime,
        "create_time_str": create_time_str,
        "duration": duration,
        "upload_source": upload_source,
        "vq_score": vq_score,
        "codec": codec_main,
        "resolutions": resolutions,
        "resolution_line": res_line,
        "streams": streams,
        "shadowban": shadowban,
        "duplicate": duplicate,
        "telegram_text": telegram_text,
        **verdict,
    }


def fetch_single_video_item(
    video_id: str,
    username: str = "",
    socks_port: int | None = None,
) -> dict | None:
    """Lấy itemStruct đầy đủ của 1 video duy nhất khi người dùng bấm nút Get Chi Tiết (~0.6s qua curl_cffi)."""
    from curl_cffi import requests as cffi_requests

    vid = str(video_id or "").strip()
    if not vid.isdigit():
        return None
    clean_u = str(username or "").strip().lstrip("@")
    proxies = None
    if socks_port:
        p_url = f"socks5h://127.0.0.1:{int(socks_port)}"
        proxies = {"http": p_url, "https": p_url}

    urls = [f"https://m.tiktok.com/v/{vid}.html"]
    if clean_u:
        urls.append(f"https://www.tiktok.com/@{clean_u}/video/{vid}")

    for url in urls:
        try:
            resp = cffi_requests.get(
                url,
                impersonate="chrome120",
                proxies=proxies,
                timeout=12,
                allow_redirects=True,
            )
            if resp.status_code != 200 or not resp.text:
                continue
            items = extract_items(resp.text)
            for it in items:
                if isinstance(it, dict) and str(it.get("id") or it.get("aweme_id") or "") == vid:
                    return it
            if items and isinstance(items[0], dict):
                return items[0]
        except Exception:
            continue
    return None



