"""Read-only TikTok Studio endpoints verified in tiktok_monitor; never publish or mutate."""

from __future__ import annotations

import json
import time
from typing import Any

from curl_cffi import requests

STUDIO = {
    "aid": "1988", "app_name": "tiktok_creator_center",
    "device_platform": "web_pc", "channel": "tiktok_web",
    "app_language": "en", "locale": "en",
}
# Múi giờ gửi kèm phải khớp nước của acc (IP VPN cùng nước): IP Đức + Asia/Saigon là dấu hiệu bất thường, và analytics
# theo ngày sẽ lệch ngày. Nước không có trong bảng → UTC.
COUNTRY_TZ = {
    "DE": "Europe/Berlin", "AT": "Europe/Vienna", "CH": "Europe/Zurich", "LU": "Europe/Luxembourg", "GB": "Europe/London",
    "UK": "Europe/London", "FR": "Europe/Paris", "NL": "Europe/Amsterdam", "BE": "Europe/Brussels", "IT": "Europe/Rome",
    "ES": "Europe/Madrid", "PL": "Europe/Warsaw", "BG": "Europe/Sofia", "US": "America/New_York", "CA": "America/Toronto",
    "KR": "Asia/Seoul", "JP": "Asia/Tokyo", "VN": "Asia/Ho_Chi_Minh", "AU": "Australia/Sydney",
}


def timezone_for(country: str) -> tuple[str, int]:
    """(tz_name, độ lệch UTC hiện tại tính bằng giây) theo nước của acc; có tính giờ mùa hè."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    name = COUNTRY_TZ.get((country or "").strip().upper(), "UTC")
    offset = datetime.now(ZoneInfo(name)).utcoffset()
    return name, int(offset.total_seconds()) if offset else 0
WALLET = {"aid": "1988", "device_platform": "web"}
VIDEO_METRICS = (
    "video_info", "video_total_duration_realtime", "video_per_duration_realtime",
    "video_finish_rate_realtime", "video_retention_rate_realtime",
    "video_traffic_source_percent_realtime", "video_new_follower_realtime",
    "video_viewer_age_percent_realtime", "video_viewer_gender_percent_realtime",
    "video_viewer_location_percent_realtime", "video_viewer_follower_percent_realtime",
    "video_viewer_nonfollower_percent_realtime", "item_search_terms", "video_rewards_data",
)
INSIGHT_TYPES = (100, 101, 102, 103, 108, 110, 121, 122, 123, 124, 125, 126, 127,
                 140, 141, 142, 143, 144, 145, 146, 160, 161, 162, 163, 164, 165, 166)


def fetch(cookie: str, socks_port: int, section: str, video_id: str = "", date_range: int = 1,
          country: str = "", days: int = 0) -> dict[str, Any]:
    # không VPN riêng thì không gọi: cookie acc đi qua IP VPS là lộ IP/đổi IP với TikTok
    if not cookie or not socks_port or int(socks_port) <= 0:
        return {"ok": False, "error": "Thiếu phiên kênh hoặc VPN riêng"}
    if cookie.lstrip().startswith("[") or "\t" in cookie or "\n" in cookie:
        from bkt_web import vpn_manager
        ck_items = vpn_manager.build_persistent_cookie_list(cookie)
        if ck_items:
            cookie = "; ".join(f"{c['name']}={c['value']}" for c in ck_items if c.get("name") and c.get("value"))
    tz_name, tz_seconds = timezone_for(country)
    studio = {**STUDIO, "tz_name": tz_name}
    session = requests.Session(impersonate="chrome120")
    proxy = f"socks5h://127.0.0.1:{int(socks_port)}"
    session.proxies = {"http": proxy, "https": proxy}
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": cookie, "Referer": "https://www.tiktok.com/tiktokstudio/analytics",
        "Origin": "https://www.tiktok.com", "Accept": "application/json",
    })

    def get(path: str, params: dict[str, str] | None = None, host: str = "www.tiktok.com",
            top_level: bool = False) -> dict | None:
        for attempt in range(2):
            try:
                response = session.get(f"https://{host}{path}", params=params or studio,
                                       timeout=8, allow_redirects=False)
                if response.status_code != 200 or "json" not in response.headers.get("content-type", ""):
                    return None
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("status_code") != 0:
                    return None
                if top_level:  # m10n_center trả dữ liệu ở cấp gốc, không bọc trong "data"
                    # chỉ có mã trạng thái, không có số liệu -> coi là rỗng, không hiển thị 0 như số thật
                    return payload if set(payload) - {"status_code", "status_msg", "extra", "log_pb"} else None
                if not isinstance(payload.get("data"), dict):
                    return None
                return payload["data"]
            except (ValueError, requests.RequestsError):
                if attempt == 0:  # thử lại qua đúng VPN đó, không bao giờ bỏ proxy
                    continue
                return None
        return None

    try:
        if section == "wallet":
            balance = get("/webcast/wallet_api/get_total_balance", WALLET)
            wallet = get("/webcast/wallet_api_tiktok/wallet/info/", WALLET)
            onboarding = get("/webcast/api/money/payout_onboarding/v2/onboarding_detail/",
                             WALLET, "webcast.tiktok.com")
            exchange = get("/webcast/wallet_api_tiktok/exchange_info", WALLET)
            settlement = get("/webcast/wallet_api_tiktok/get_abs_status", WALLET)
            if not any(v is not None for v in (balance, wallet, onboarding, exchange, settlement)):
                return {"ok": False, "error": "TikTok không trả dữ liệu ví hợp lệ"}
            money = (balance or {}).get("balance") or {}
            return {"ok": True, "data": {
                "balance": {k: money[k] for k in ("amount", "code", "decimal_place", "symbol") if k in money} if balance else None,
                "has_income_before": balance.get("has_income_before") if balance else None,
                "diamond": wallet.get("diamond") if wallet else None,
                "frozen_diamond": wallet.get("frozen_diamond") if wallet else None,
                "kyc_status": onboarding.get("kyc_status") if onboarding else None,
                "pi_bind_status": onboarding.get("pi_bind_status") if onboarding else None,
                "user_tax_status": onboarding.get("user_tax_status") if onboarding else None,
                "exchange": exchange.get("exchange") if exchange else None,
                "settlement": {k: settlement[k] for k in ("is_abs_on", "is_eligible", "is_agreed") if k in settlement} if settlement else None,
            }}
        if section == "video":
            if not video_id.isdecimal() or len(video_id) > 25:
                return {"ok": False, "error": "video_id không hợp lệ"}
            params = {**studio, "type_requests": json.dumps([
                {"insigh_type": metric, "aweme_id": video_id} for metric in VIDEO_METRICS
            ]), "tz_offset": str(-tz_seconds)}
            data = get("/aweme/v2/data/insight/", params, top_level=True)  # "insigh_type" là đúng chính tả TikTok (đã thử)
        elif section == "analytics":
            if date_range not in (1, 2, 3, 4):
                return {"ok": False, "error": "date_range phải là 1, 2, 3 hoặc 4"}
            params = {**studio, "type_requests": json.dumps([
                {"insight_type": metric, "data_date_range": date_range} for metric in INSIGHT_TYPES
            ]), "time_offset": str(tz_seconds), "is_dark_mode": "false"}
            data = get("/tiktok/v1/analytics/insights/", params, top_level=True)
        elif section == "rewards":
            data = get("/tiktok/v1/creator/m10n_center/reward_analytics", top_level=True) or {}
            v3_ov = get("/tiktok/v1/creator/incentives/analytics/dashboard_overview", top_level=True)
            v3_rpm = get("/tiktok/v1/creator/incentives/analytics/rpm_suggestions", top_level=True)
            v3_add = get("/tiktok/v1/creator/incentives/analytics/additional_rewards_dashboard", top_level=True)
            if isinstance(data, dict):
                if isinstance(v3_ov, dict):
                    data["v3_overview"] = v3_ov
                if isinstance(v3_rpm, dict):
                    data["v3_rpm_suggestions"] = v3_rpm
                if isinstance(v3_add, dict):
                    data["v3_additional_rewards"] = v3_add
            if not data:
                data = None
        elif section == "programs":
            data = get("/tiktok/v1/creator/m10n_center/all_programs", top_level=True)
        elif section == "videos":
            items: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            cursor = 0
            window_days = max(0, min(int(days or 0), 365))
            cutoff_ts = int(time.time()) - window_days * 86400 if window_days > 0 else 0
            max_pages = 30 if window_days > 0 else 3
            got_valid_page = False
            for _ in range(max_pages):
                try:
                    r_v = session.post(
                        "https://www.tiktok.com/tiktok/creator/manage/item_list/v1/",
                        params=studio,
                        json={"cursor": cursor, "size": 30, "query": {"sort_orders": [{"field_name": "create_time", "order": 2}]}},
                        timeout=8,
                    )
                    if r_v.status_code != 200 or "json" not in r_v.headers.get("content-type", ""):
                        break
                    pj = r_v.json() or {}
                    if not isinstance(pj, dict) or pj.get("status_code") not in (None, 0) or not isinstance(pj.get("item_list"), list):
                        break
                    got_valid_page = True
                    batch = pj.get("item_list") or []
                    added = 0
                    unpinned_cts: list[int] = []
                    for b in batch:
                        if not isinstance(b, dict):
                            continue
                        bid = str(b.get("item_id") or b.get("id") or "")
                        if bid and bid in seen_ids:
                            continue
                        if bid:
                            seen_ids.add(bid)
                        items.append(b)
                        added += 1
                        ct_val = int(b.get("create_time") or 0)
                        if ct_val > 0 and not b.get("is_pinned"):
                            unpinned_cts.append(ct_val)
                    if cutoff_ts > 0 and unpinned_cts and min(unpinned_cts) < cutoff_ts:
                        break
                    next_cursor = int(pj.get("cursor") or (cursor + len(batch)))
                    if not pj.get("has_more") or not batch or (added == 0 and next_cursor <= cursor):
                        break
                    cursor = next_cursor if next_cursor > cursor else cursor + len(batch)
                except (ValueError, TypeError, requests.RequestsError):
                    break
            if not got_valid_page:
                data = None
            else:
                if cutoff_ts > 0:
                    items = [b for b in items if int(b.get("create_time") or 0) >= cutoff_ts]
                data = {"item_list": items}
        elif section == "region":
            web_params = {"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc", "channel": "tiktok_web", "app_language": "en"}
            reg_status = get("/tiktok/region/change/status/get/v1", web_params, top_level=True) or {}
            app_ctx: dict[str, Any] = {}
            pass_info: dict[str, Any] = {}
            try:
                r_ctx = session.get("https://www.tiktok.com/node-webapp/api/common-app-context", params=web_params, timeout=8)
                if r_ctx.status_code == 200 and "json" in r_ctx.headers.get("content-type", ""):
                    app_ctx = r_ctx.json() or {}
            except (ValueError, requests.RequestsError):
                pass
            try:
                r_ps = session.get("https://www.tiktok.com/passport/web/account/info/", params={"aid": "1459", "app_language": "en"}, timeout=8)
                if r_ps.status_code == 200 and "json" in r_ps.headers.get("content-type", ""):
                    pass_info = (r_ps.json() or {}).get("data") or {}
            except (ValueError, requests.RequestsError):
                pass
            data = {
                "region_change_status": reg_status,
                "common_app_context": app_ctx,
                "passport_account_info": pass_info,
            }
        else:
            return {"ok": False, "error": "Loại dữ liệu không được hỗ trợ"}
        return {"ok": True, "data": data} if data is not None else {
            "ok": False, "error": "TikTok không trả dữ liệu hợp lệ cho mục này",
        }
    finally:
        session.close()
