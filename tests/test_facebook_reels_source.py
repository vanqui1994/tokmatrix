from bkt_web import multi_downloader as md
from bkt_web.routes import media_routes as mr


def test_facebook_caption_and_reels_parser():
    assert md._clean_facebook_caption("イケメン先輩 #2ch", "76K views · 162 reactions | ... | スッキリ", "スッキリ") == "イケメン先輩 #2ch"
    assert md._clean_facebook_caption("", "116K views · 371 reactions | 動かなかったクルマがバイクへ突進した結果... | Alano Mallais", "Alano Mallais") == "動かなかったクルマがバイクへ突進した結果..."
    assert md._clean_facebook_caption("", "85K views · 589 reactions | オタク二郎 on Reels", "オタク二郎") == ""
    assert md._clean_facebook_caption(
        "20260911 092743 20260901 224010 GX030330 DOC file038 part0002 18 7s speed",
        "20260911 092743 20260901 224010 GX030330 DOC file038 part0002",
        "Alano Mallais",
    ) == ""

    import ssmatool_win_features as wf
    jp_hooks = [wf._pick_jp_fallback_hook(vid) for vid in ("1471439718448454", "1658922909296487", "2306401576787673", "1422153289993196")]
    assert len(set(jp_hooks)) >= 3, f"Expected varied JP fallback hooks, got {jp_hooks}"

    assert mr.normalize_facebook_reels_page_url("https://www.facebook.com/profile.php?id=61582598735195") == "https://www.facebook.com/profile.php?id=61582598735195&sk=reels_tab"
    assert mr.normalize_facebook_reels_page_url("https://www.facebook.com/caubedendangngu/reels/") == "https://www.facebook.com/caubedendangngu/reels/"

    sample_html = (
        '<script type="application/json">'
        '{"aggregated_fb_shorts":{"edges":[{"profile_reel_node":{"node":{'
        '"creation_time":1796612441,'
        '"message":{"text":"衝撃の結末ww"},'
        '"short_form_video_context":{'
        '"video":{"id":"1471439718448454","playable_duration_in_ms":94814,"owner":{"id":"61587496625490"}},'
        '"playback_video":{"id":"1471439718448454","length_in_second":94.814,"thumbnailImage":{"uri":"https://example.com/t.jpg"}}'
        '}}}}]}}'
        '</script>'
    )
    items = mr._extract_facebook_reels_from_html(sample_html, author_hint="caubedendangngu", limit=5)
    assert len(items) == 1
    assert items[0]["id"] == "1471439718448454"
    assert items[0]["url"] == "https://www.facebook.com/reel/1471439718448454"
    assert items[0]["title"] == "衝撃の結末ww"
    assert items[0]["duration"] == 95
    assert items[0]["platform"] == "facebook"

    pi = mr._find_fb_reels_page_info({
        "node": {
            "id": "YXBwX2NvbGxlY3Rpb246MTIz",
            "aggregated_fb_shorts": {"page_info": {"end_cursor": "CUR_1", "has_next_page": True}},
        }
    })
    assert pi == {"coll_id": "YXBwX2NvbGxlY3Rpb246MTIz", "end_cursor": "CUR_1", "has_next": True}


def test_due_daily_redroid_slot_channel():
    import datetime
    import json
    import sqlite3
    import threading
    from zoneinfo import ZoneInfo
    from bkt_web import server

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, status TEXT, raise_config TEXT)")
    con.execute("CREATE TABLE upload_tasks (id INTEGER PRIMARY KEY, channel_id INTEGER, status TEXT, created_at INTEGER, uploaded_at INTEGER)")
    con.execute("CREATE TABLE auto_upload_pause (channel_id INTEGER PRIMARY KEY, paused INTEGER, updated_at INTEGER)")
    con.execute("CREATE TABLE channel_rest (channel_id INTEGER PRIMARY KEY, until INTEGER, reason TEXT, created_at INTEGER, vpn_config TEXT, last_soaked_at INTEGER, soak_count INTEGER)")

    rc = json.dumps({"redroid_auto_publish": True, "daily_slots_jst": ["07:15", "19:15", "22:30"]})
    con.execute("INSERT INTO channels VALUES (329, 'CHƯA BKT', ?)", (rc,))

    tz_jp = ZoneInfo("Asia/Tokyo")
    t_1920 = int(datetime.datetime(2026, 12, 7, 19, 20, tzinfo=tz_jp).timestamp())
    lk = threading.Lock()
    assert server._due_daily_redroid_slot_channel(con, t_1920, set(), lk) == 329

    # Sau khi đã đăng lúc 19:18 JST -> cùng khung 19:15 không đăng lặp lại
    t_1918 = int(datetime.datetime(2026, 12, 7, 19, 18, tzinfo=tz_jp).timestamp())
    con.execute("INSERT INTO upload_tasks VALUES (1, 329, 'SUCCESS', ?, ?)", (t_1918, t_1918))
    assert server._due_daily_redroid_slot_channel(con, t_1920, set(), lk) == 0

    # Đến ca 22:35 JST -> lại được chọn đúng lịch
    t_2235 = int(datetime.datetime(2026, 12, 7, 22, 35, tzinfo=tz_jp).timestamp())
    assert server._due_daily_redroid_slot_channel(con, t_2235, set(), lk) == 329



if __name__ == "__main__":
    test_facebook_caption_and_reels_parser()
    test_due_daily_redroid_slot_channel()
    print("OK")
