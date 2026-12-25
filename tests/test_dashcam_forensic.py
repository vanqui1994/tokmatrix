import json
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from bkt_web import dashcam_forensic as df
from bkt_web import xeon_render


def test_clean_title_and_stvo_rule_selection():
    assert df._clean_title("Da kracht er volle Pulle in die Ampel! 🫤 | RLP Dashcam | #shorts") == "Da kracht er volle Pulle in die Ampel!"
    assert "§ 38 StVO" in df._pick_stvo_rule("RTW mit Blaulicht kommt von rechts")[0]
    assert "§ 8 StVO" in df._pick_stvo_rule("Radfahrer schneidet im Kreisverkehr")[0]
    assert "§ 37 StVO" in df._pick_stvo_rule("Er fährt bei Rot über die Ampel")[0]
    assert "§ 4 StVO" in df._pick_stvo_rule("Zu wenig Abstand auf der Autobahn")[0]
    assert "§ 1 StVO" in df._pick_stvo_rule("Ungewöhnliche Szene auf der Landstraße")[0]


def test_build_case_copy_scopes_scene_and_skips_noise():
    tr = (
        "[2] Von rechts nähert sich ein Rettungswagen mit Blaulicht.\n"
        "[5] Der Hintermann schläft komplett und kracht in die Ampel.\n"
        "[10] Stellung gebracht Arbeitslose unter dem Motto nicht verg.\n"
        "[12] *CENSORED* piece of shit.\n"
        "[16] Zum Glück sind die Einsatzkräfte direkt vor Ort.\n"
        "[23] Hier im Kreisverkehr schneidet ein Radler die Vorfahrt."
    )
    cp = df.build_case_copy("Da kracht er in die Ampel | RLP Dashcam #shorts", tr, 1, scene=(0.25, 20.9), t_climax=12.5, dur=34.7)
    assert "Rettungswagen" in cp["setup_say"]
    assert "Ampel" in cp["replay_say"]
    assert "Einsatzkräfte" in cp["after_say"]
    joined = cp["setup_say"] + cp["replay_say"] + cp["after_say"]
    assert "CENSORED" not in joined
    assert "Arbeitslose" not in joined
    assert "Radler" not in joined  # Scene 2 cue phải bị loại khỏi Scene 1
    assert "§ 38 StVO" in cp["rule_badge"]


def test_detect_clean_crop_ignores_top_title_box(tmp_path):
    # Giả lập Shorts RLP Dashcam có khung tiêu đề viền cam gắt ở y=260..420 (14%..22%) và dải video thật y=654..1264
    img = np.full((1920, 1080, 3), 20, dtype=np.uint8)
    img[260:420, 120:960, :] = (245, 160, 20)  # title box sắc cạnh dễ đánh lừa detector cũ
    rng = np.random.default_rng(42)
    img[654:1264, :, :] = rng.integers(80, 220, size=(610, 1080, 3), dtype=np.uint8)

    def fake_run(cmd, timeout=600):
        out_p = Path(cmd[-1])
        Image.fromarray(img).save(out_p)
        return ""

    with mock.patch.object(df, "probe_video", return_value=(1080, 1920, 35.0)), \
            mock.patch.object(df, "_run", side_effect=fake_run):
        cx, cy, cw, ch = df.detect_clean_crop("dummy.mp4", tmp_path, t_start=8.0, t_end=14.0)
    # Phải bỏ qua title box (y=260..420) và bám đúng dải video y=654..1264, cắt sạch badge trên & logo RLP đáy
    assert 720 <= cy <= 748
    assert cy + ch <= 1170
    assert cw >= 1000


def test_map_crop_point_and_rect_stay_inside_box():
    wide = (22, 732, 1016, 434)
    zbox = df._zoom_box(wide, 0.35, 0.68, factor=1.9)
    assert abs((zbox[2] / zbox[3]) - (1000 / 600)) < 0.05  # khớp đúng tỉ lệ 5:3 của ô ZOOM
    wide_box = (40, 310, 1000, 430)
    x1, y1, x2, y2 = df._map_crop_rect(wide, zbox, wide_box)
    assert 40 <= x1 < x2 <= 1040
    assert 310 <= y1 < y2 <= 740
    px, py = df._map_crop_point(wide, df.CARD_BOX, 0.35, 0.68)
    assert df.CARD_BOX[0] <= px <= df.CARD_BOX[0] + df.CARD_BOX[2]
    assert df.CARD_BOX[1] <= py <= df.CARD_BOX[1] + df.CARD_BOX[3]


def test_gemini_vision_planner_clamps_to_single_scene(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKMATRIX_TRANSFORM_LLM", "gemini")
    fake_ans = {
        "scene_idx": 0, "climax_at": 11.5, "replay_start": 10.3, "replay_end": 12.5,
        "setup_start": 4.5, "after_end": 28.0,  # cố tình vượt qua scene_end=21.2
        "focus_box_start": [24, 10, 72, 20],  # cố tình chấm cao lên trời y=10..20% -> phải kẹp xuống >= 46%
        "focus_box_end": [18, 55, 62, 92],
        "radar_xy": [38, 74],
        "headline": "CRASH BEI RTW-EINSATZ",
        "setup_say": "Ein RTW mit Blaulicht nähert sich von rechts.",
        "replay_say": "Der Hintermann bremst zu spät und kracht ins Heck.",
        "after_say": "Die Einsatzkräfte sind direkt vor Ort.",
        "rule_badge": "§ 38 StVO • BLAULICHT",
        "rule_l1": "Bei Blaulicht sofort freie Bahn schaffen.",
        "rule_l2": "Unaufmerksamkeit endet im Unfall!",
    }
    scenes = [(0.0, 21.2), (21.2, 34.7)]
    crops = [(22, 732, 1016, 434), (22, 732, 1016, 434)]
    with mock.patch("bkt_web.chatgpt_web._reachable", return_value=True), \
            mock.patch.object(df, "_build_vision_grid", return_value=tmp_path / "g.jpg"), \
            mock.patch("bkt_web.transform_script.ask_gemini", return_value=fake_ans):
        plan = df._plan_case_with_gemini("dummy.mp4", scenes, crops, "Title", "", 1, tmp_path)
    assert plan is not None and plan["planner"] == "gemini"
    assert plan["scene"] == (0.25, 20.95)
    assert plan["after_e"] <= 20.95  # không bao giờ vượt sang scene 2
    assert plan["ay0"] >= 0.46  # không bao giờ zoom lên bầu trời/tán cây
    assert plan["ax0"] == 0.48 and plan["ax1"] == 0.40  # pan theo chuyển động từ phải sang trái
    assert plan["radar_xy"] == (0.38, 0.74)


def test_analyze_source_case_anchors_zoom_when_gemini_picks_quiet_timestamp(tmp_path):
    fake_cv = {
        "t_climax": 11.75, "ax": 0.56, "ay": 0.71, "ax0": 0.55, "ay0": 0.71, "ax1": 0.58, "ay1": 0.70,
        "radar_xy": (0.55, 0.71), "zoom_factor": 1.65, "conf": 0.82, "sub_cuts": [12.75],
        "timeline_scores": [(6.0, 0.08), (6.5, 0.10), (11.5, 0.95), (11.75, 1.0)],
    }
    fake_gem = {
        "scene_idx": 0, "scene": (0.25, 20.95), "crop": (22, 732, 1014, 434),
        "t_climax": 6.4, "replay_start": 5.2, "replay_end": 7.4,  # Gemini bị VTT dẫn sang đoạn tĩnh 6.4s
        "ax": 0.33, "ay": 0.61, "ax0": 0.33, "ay0": 0.61, "ax1": 0.33, "ay1": 0.61,
        "radar_xy": (0.33, 0.61), "setup_s0": 2.0, "after_e": 18.0, "zoom_factor": 1.9, "show_radar": True,
        "copy": {"headline": "UNGEBREMST IN DIE AMPEL", "setup_say": "A.", "replay_say": "B.", "after_say": "C.",
                 "rule_badge": "§ 38 StVO", "rule_l1": "L1", "rule_l2": "L2"},
        "planner": "gemini",
    }
    with mock.patch.object(df, "probe_video", return_value=(1080, 1920, 34.7)), \
            mock.patch.object(df, "detect_scenes", return_value=[(0.0, 21.2)]), \
            mock.patch.object(df, "detect_clean_crop", return_value=(22, 732, 1014, 434)), \
            mock.patch.object(df, "detect_climax_detail", return_value=fake_cv), \
            mock.patch.object(df, "_plan_case_with_gemini", return_value=fake_gem):
        got = df.analyze_source_case("dummy.mp4", "Title", "", 1, tmp_path)
    assert got["planner"] == "gemini+cv_anchor"
    assert got["t_climax"] == 11.75  # neo về đỉnh vật lý CV thay vì 6.4s tĩnh
    assert got["copy"]["headline"] == "UNGEBREMST IN DIE AMPEL"  # vẫn giữ lời đọc/tiêu đề sạch của Gemini


def test_build_case_copy_skips_english_autotranslated_title():
    cp = df.build_case_copy("Car is a TOTAL LOSS! | RLP Dashcam #shorts", "", 1)
    assert "TOTAL LOSS" not in cp["headline"]
    assert "TOTAL LOSS" not in cp["setup_say"]
    assert "KRITISCHE SZENE" in cp["headline"]


def test_xeon_remote_render_forwards_style_and_extra_urls(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKMATRIX_XEON_RENDER_URL", "http://127.0.0.1:18790")
    monkeypatch.setenv("TOKMATRIX_XEON_TOKEN", "secret-tok")
    captured = {}

    class FakeResp:
        headers = {"Content-Length": str(60_000)}
        def __init__(self):
            self._data = b"0" * 60_000
            self._pos = 0
        def read(self, n=-1):
            if self._pos >= len(self._data):
                return b""
            if n < 0:
                out, self._pos = self._data[self._pos:], len(self._data)
                return out
            out = self._data[self._pos:self._pos + n]
            self._pos += len(out)
            return out
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=1800):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResp()

    out_p = tmp_path / "out.mp4"
    with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
        got = xeon_render.remote_render(
            "https://www.youtube.com/shorts/aaa", "DASHCAM_DE", "DE", "T1", 1, 62.0, out_p,
            channel_id=264, transform=True, style="dashcam_forensic",
            extra_urls=["https://www.youtube.com/shorts/bbb"], extra_titles=["T2"],
        )
    assert got == out_p and out_p.is_file()
    assert captured["body"]["style"] == "dashcam_forensic"
    assert captured["body"]["extra_urls"] == ["https://www.youtube.com/shorts/bbb"]
    assert captured["body"]["extra_titles"] == ["T2"]


def test_gb_english_localization_highway_code_and_overlays(tmp_path):
    assert df._lang_of("GB") == "en"
    assert df._lang_of("DE") == "de"
    assert "RULE 185" in df._pick_stvo_rule("Cyclist cut off on UK roundabout", lang="en")[0]
    assert "RULE 175" in df._pick_stvo_rule("Driver runs a red light at junction", lang="en")[0]
    assert "RULE 219" in df._pick_stvo_rule("Ambulance with blue lights approaching", lang="en")[0]
    cp = df.build_case_copy("Driver cuts off cyclist at UK roundabout! | UK Dashcam #shorts", "", 1, lang="en")
    assert "CYCLIST" in cp["headline"] and "CLOSE CALL" not in cp["headline"]  # tiếng Anh KHÔNG bị lọc mất khi lang='en'
    assert "Case 1:" in cp["setup_say"] and "Fall " not in cp["setup_say"]
    assert "RULE 185" in cp["rule_badge"]
    # Kiểm tra render thực các PNG HUD bản EN không lỗi font/layout
    crop = (20, 720, 1020, 440)
    zbox = df._zoom_box(crop, 0.5, 0.65, factor=1.9)
    df._ov_cold_open(tmp_path / "c1.png", False, cp["headline"], lang="en")
    df._ov_cold_open(tmp_path / "c2.png", True, cp["headline"], lang="en")
    df._ov_setup(tmp_path / "s1.png", 1, cp["headline"], crop, 0.5, 0.65, True, lang="en")
    df._ov_dual_replay(tmp_path / "r3.png", 1, 3, crop, zbox, lang="en")
    df._ov_rule_card(tmp_path / "af.png", 1, cp["rule_badge"], cp["rule_l1"], cp["rule_l2"], lang="en")
    df._ov_transition_hook(tmp_path / "tr.png", False, "NEXT CLOSE CALL", lang="en")
    dummy_fr = tmp_path / "fr.jpg"
    Image.new("RGB", (1080, 1920), (40, 50, 60)).save(dummy_fr)
    df._make_outro_card(tmp_path / "out.jpg", dummy_fr, zbox, None, None, lang="en")
    assert all((tmp_path / f).stat().st_size > 5000 for f in ("c1.png", "c2.png", "s1.png", "r3.png", "af.png", "tr.png", "out.jpg"))
