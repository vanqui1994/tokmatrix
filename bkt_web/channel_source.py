"""Tự tìm + đổi kênh nguồn cho TỪNG kênh TikTok (nút "Đổi nguồn" ở trang Kênh TikTok).

Đây là lối đổi nguồn có chủ đích duy nhất trên giao diện; các luồng khác giữ nguồn cố định 1-1
(`ninesnier_parity.fixed_source`). Ứng viên = kho `cs_candidates` cùng nước + chủ đề, gộp với tìm YouTube theo từ khoá
của chủ đề. Nguồn đang/đã dùng ở kênh khác không bao giờ được chọn; kiểm tra lại trong transaction ngay trước khi ghi.
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any, Dict, List, Set

from fastapi import APIRouter, Body, HTTPException

from bkt_web import account_pacing, ninesnier_parity as np, paths
from bkt_web.db_utils import connect_db

router = APIRouter(tags=["channel_source"])

MIN_AUTO_VIEWS = 1000   # view TB tối thiểu để tự chọn
MAX_ROWS = 20
LANG = {"DE": "de", "AT": "de", "CH": "de", "KR": "ko", "JP": "ja", "GB": "en", "UK": "en", "US": "en"}
# Từ khoá tìm YouTube theo chủ đề (phần đầu của topic_group) và ngôn ngữ acc.
KEYWORDS: Dict[str, Dict[str, List[str]]] = {
    "POLICE": {"de": ["Polizei Einsatz Bodycam", "Polizeikontrolle Verfolgungsjagd", "Autobahnpolizei Kontrolle", "Blaulicht Einsatz Shorts", "Polizei Festnahme"], "en": ["uk police interceptors", "police chase uk", "police bodycam arrest", "traffic police stop uk"], "ko": ["경찰 출동 영상"], "ja": ["警察 密着 24時"]},
    "COPS": {"de": ["Polizei Streife Kontrolle", "Bundespolizei Einsatz", "Zoll Kontrolle"], "en": ["cops bodycam", "traffic cops uk", "police traffic stop"], "ko": ["경찰 바디캠"], "ja": ["警察 取り締まり"]},
    "COURT": {"de": ["Gerichtsverhandlung Urteil", "Richter Gericht Fall", "Anwalt erklärt Fall"], "en": ["courtroom judge verdict", "judge court moments", "sentencing reaction court"], "ko": ["법정 재판 사건"], "ja": ["裁判 判決 事件"]},
    "DOKU": {"de": ["Doku Reportage deutsch", "Wissen Doku kurz", "Geschichte Fakten erklärt", "Reportage Alltag Beruf"], "en": ["short documentary facts", "documentary uk", "history facts explained"], "ko": ["다큐멘터리 짧은"], "ja": ["ドキュメンタリー 短編"]},
    "NEWS": {"de": ["Nachrichten kurz erklärt"], "en": ["news explained short"], "ko": ["뉴스 짧은 요약"], "ja": ["ニュース 解説 短い"]},
    "AUTO": {"de": ["Auto Test deutsch", "Autowerkstatt Reparatur", "Gebrauchtwagen Kauf Tipps", "KFZ Mechaniker"], "en": ["car review uk", "mechanic car repair", "used car inspection"], "ko": ["자동차 리뷰"], "ja": ["車 レビュー 整備"]},
    "DASHCAM": {"de": ["Dashcam Deutschland", "Dashcam Autobahn", "Drängler Autobahn Dashcam"], "en": ["dashcam uk", "uk bad drivers", "road rage uk dashcam"], "ko": ["블랙박스 사고 영상"], "ja": ["ドラレコ 事故 映像"]},
    "STORY": {"de": ["Reddit Geschichten deutsch", "wahre Geschichten erzählt", "Bin ich das Arschloch Reddit"], "en": ["reddit stories", "true story narrated", "aita reddit story"], "ko": ["실화 사연 이야기"], "ja": ["実話 スカッとする話"]},
    "RESTORATION": {"de": ["Restauration alt neu"], "en": ["restoration old tools", "antique restoration"], "ko": ["복원 영상"], "ja": ["レストア 修復"]},
    "DIY": {"de": ["Heimwerken DIY Holz"], "en": ["diy woodworking project"], "ko": ["목공 만들기"], "ja": ["DIY 木工"]},
    "UFC": {"de": ["MMA Kampf Knockout deutsch"], "en": ["mma knockout moments", "ufc fighter moments"], "ko": ["격투기 명장면"], "ja": ["格闘技 名場面"]},
    "ROBOT": {"de": ["Roboter Technik Zukunft"], "en": ["humanoid robot", "robot technology"], "ko": ["로봇 기술"], "ja": ["ロボット 技術"]},
    "PRESS": {"de": ["Hydraulikpresse"], "en": ["hydraulic press"], "ko": ["유압 프레스"], "ja": ["油圧プレス 実験"]},
    "HOOF": {"de": ["Hufschmied Hufpflege"], "en": ["hoof trimming farrier"], "ko": ["말굽 관리"], "ja": ["削蹄 牛 馬"]},
    "MACHINES": {"de": ["Maschinen Fabrik Produktion"], "en": ["heavy machines factory process"], "ko": ["공장 기계 제조 과정"], "ja": ["工場 機械 製造"]},
    "LUXURY": {"de": ["Luxus Villa Yacht"], "en": ["luxury mansion yacht tour"], "ko": ["럭셔리 저택 투어"], "ja": ["豪邸 ルームツアー"]},
    "WILDLIFE": {"de": ["Wildtiere Natur"], "en": ["wildlife animals nature"], "ko": ["야생 동물"], "ja": ["野生動物"]},
    "BEAD": {"de": ["Perlen ASMR basteln"], "en": ["bead making asmr", "bead bracelet asmr"], "ko": ["비즈 공예 asmr"], "ja": ["ビーズ asmr"]},
    "COOKING": {"de": ["einfache Rezepte kochen"], "en": ["easy recipe cooking"], "ko": ["간단 요리 레시피"], "ja": ["簡単 レシピ 料理"]},
    "EAT": {"de": ["Streetfood Essen Test"], "en": ["street food"], "ko": ["먹방 길거리 음식"], "ja": ["大食い グルメ"]},
    "VLOG": {"de": ["Alltag Vlog deutsch"], "en": ["daily vlog uk"], "ko": ["일상 브이로그"], "ja": ["日常 vlog"]},
    "COMEDY": {"de": ["Comedy Sketch deutsch"], "en": ["comedy sketch"], "ko": ["코미디 상황극"], "ja": ["コント お笑い"]},
    "MOVIE": {"de": ["Filme zusammengefasst"], "en": ["movie recap"], "ko": ["영화 리뷰 요약"], "ja": ["映画 解説"]},
    "GAME": {"de": ["Gaming Highlights deutsch"], "en": ["gaming moments"], "ko": ["게임 하이라이트"], "ja": ["ゲーム 名場面"]},
}
# Từ nhận diện chủ đề trong tên kênh / tiêu đề video. Nhãn topic_group trong kho không đáng tin (kho POLICE_DE có cả kênh
# đố vui thiếu nhi), nên tự chọn phải thấy các từ này.
TERMS: Dict[str, str] = {
    "POLICE": r"poli[zc]e?i?|blaulicht|bodycam|streife|verfolgungsjagd|fahndung|verkehrskontrolle|festnahme|cops?\b|officers?\b|arrest|경찰|체포|警察|逮捕|パトカー",
    "COURT": r"gericht|richter|urteil|anwalt|prozess|court|judge|lawyer|verdict|sentenc|trial|법정|재판|판사|변호사|裁判|判決|弁護士",
    "DOKU": r"doku|reportage|wissen|geschichte|erklärt|warum|fakt|documentar|history|facts?\b|explained|why\b|다큐|역사|ドキュメンタリー|歴史",
    "NEWS": r"nachricht|news|aktuell|tagesschau|politik|bundes|reporter|breaking|government|minister|뉴스|속보|ニュース|速報",
    "AUTO": r"\bautos?\b|\bkfz|werkstatt|motor|\bps\b|bmw|mercedes|audi|porsche|volkswagen|\bvw\b|\bcars?\b|engine|mechanic|garage|supercar|자동차|엔진|整備|エンジン|車",
    "DASHCAM": r"dash ?cam|autobahn|unfall|verkehr|drängler|crash|bad driv|drivers?\b|road rage|블랙박스|교통사고|ドラレコ|事故|煽り",
    "STORY": r"reddit|stor(?:y|ies|ytime)\b|geschichte|aita|erzähl|사연|실화|이야기|実話|スカッと|話",
    "RESTORATION": r"restor|restaur|rust|rost|antique|antik|vintage|복원|レストア|修復",
    "DIY": r"\bdiy|heimwerk|holz|wood|selber ?mach|basteln|build|craft|목공|만들기|木工|作り方",
    "UFC": r"\bufc|\bmma\b|knockout|\bko\b|fighter|boxing|boxen|kampfsport|격투기|복싱|格闘|ボクシング",
    "ROBOT": r"robot|humanoid|android|optimus|boston dynamics|로봇|ロボット",
    "PRESS": r"hydrauli|\bpress\b|presse\b|crush|유압|프레스|プレス",
    "HOOF": r"\bhoo(?:f|ves)|farrier|\bhuf|hufschmied|horse ?shoe|말굽|削蹄|蹄",
    "MACHINES": r"machine|maschine|factory|fabrik|excavator|bagger|manufactur|industr|공장|기계|工場|機械",
    "LUXURY": r"luxu|luxury|villa|yacht|mansion|penthouse|millionaire|billionaire|럭셔리|저택|豪邸|高級",
    "WILDLIFE": r"wild|animal|\btiere?\b|natur|lion|bear|shark|safari|löwe|야생|동물|動物|野生",
    "BEAD": r"\bbead|perlen|bracelet|비즈|ビーズ",
    "COOKING": r"recipe|rezept|cook|koch|bak(?:e|ing)|backen|요리|레시피|料理|レシピ",
    "EAT": r"food|essen|eating|mukbang|restaurant|lecker|먹방|맛집|음식|大食い|グルメ|食べ",
    "VLOG": r"vlog|alltag|day in|routine|브이로그|일상|ルーティン|日常",
    "COMEDY": r"comedy|sketch|funny|lustig|humor|prank|witz|코미디|개그|웃긴|コント|お笑い",
    "MOVIE": r"\bfilm|movie|cinema|kino|recap|영화|映画",
    "GAME": r"\bgam(?:e|es|er|ing)\b|gameplay|minecraft|fortnite|roblox|playstation|xbox|게임|ゲーム",
}
TERMS["COPS"] = TERMS["POLICE"]

# Kiểu dựng đi kèm chủ đề; chỉ áp dụng khi người dùng đổi hẳn chủ đề. Acc KR giữ kiểu riêng (luma_hdr…).
STYLE = {"POLICE": "police_dossier", "AUTO": "auto_telemetry", "DOKU": "doku_brief", "NEWS": "doku_brief",
         "DASHCAM": "dashcam_forensic", "DIY": "diy_craft", "RESTORATION": "diy_craft",
         "COOKING": "cooking_card", "EAT": "cooking_card", "VLOG": "vlog_pop", "COMEDY": "vlog_pop"}

_JOBS: Dict[int, Dict[str, Any]] = {}
_LOCK = threading.Lock()
_SEARCH_SLOTS = threading.Semaphore(2)  # mỗi lượt chạy nhiều yt-dlp cùng lúc


def _config(raw: Any) -> Dict[str, Any]:
    try:
        val = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFC", urllib.parse.unquote(str(text or ""))).strip().lower()


def source_keys(*values: Any) -> Set[str]:
    """Các khoá nhận diện nguồn (@handle, id UC…) trong URL / handle, không phân biệt hoa thường và /shorts."""
    keys: Set[str] = set()
    for val in values:
        for item in val if isinstance(val, (list, tuple)) else [val]:
            raw = urllib.parse.unquote(str(item or ""))
            keys.update(re.findall(r"\bUC[A-Za-z0-9_-]{22}", raw))
            keys.update("@" + _norm(h).rstrip(".") for h in re.findall(r"@([^\s/?#,;@]+)", raw))
    return keys


def _config_keys(rc: Dict[str, Any], previous: bool = True) -> Set[str]:
    vals = [rc.get(k) for k in ("yt_url", "source_channel", "yt_handle", "yt_channel_id", "backup_yt_url", "backup_yt_urls")]
    if previous:
        vals += [rc.get("prev_yt_url"), rc.get("prev_source_channel")]
    return source_keys(*vals)


def used_keys(conn, cid: int) -> Set[str]:
    """Nguồn đang dùng ở mọi kênh, cộng nguồn liền trước của kênh KHÁC (video cũ của nó có thể còn trên TikTok).
    Nguồn liền trước của chính kênh `cid` vẫn chọn tay được để quay lại."""
    out: Set[str] = set()
    for ch_id, raw in conn.execute("SELECT id, raise_config FROM channels"):
        out |= _config_keys(_config(raw), previous=ch_id != cid)
    return out


def _channel(conn, cid: int) -> Dict[str, Any]:
    row = conn.execute("SELECT id, COALESCE(username,''), UPPER(COALESCE(country,'')), COALESCE(note,''), "
                       "COALESCE(raise_config,''), COALESCE(status,'') FROM channels WHERE id=?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404, "Không tìm thấy kênh")
    if account_pacing.is_trash_status(row[5]):
        raise HTTPException(409, "Kênh đang ở Thùng rác")
    rc = _config(row[4])
    if str(rc.get("transform_style") or "") == "xavier_meme":
        raise HTTPException(409, "Kênh Xavier dùng nguồn ghép riêng, không đổi được bằng nút này")
    return {"id": row[0], "username": row[1], "country": "GB" if row[2] == "UK" else row[2], "note": row[3], "rc": rc}


def topic_base(topic: str) -> str:
    return str(topic or "").split(",")[0].strip().upper().split("_")[0]


def keywords_for(topic: str, country: str) -> List[str]:
    return list(KEYWORDS.get(topic_base(topic), {}).get(LANG.get(country, "en"), []))


def topics_for(country: str, current: str = "") -> List[str]:
    out = [f"{'BEAD_ASMR' if b == 'BEAD' else b}_{country}" for b in KEYWORDS]
    return ([current] if current and current not in out else []) + out


def topic_ok(row: Dict[str, Any], topic: str, keywords: List[str], custom: bool) -> bool:
    """Tên kênh hoặc ít nhất 1/3 (tối thiểu 2) tiêu đề video mẫu nhắc tới chủ đề; từ khoá riêng thì theo từ khoá đó."""
    if custom:
        words = {w for k in keywords for w in re.findall(r"\w+", k.lower()) if len(w) >= (2 if re.search(r"[^\x00-\u024f]", w) else 4)}
        pattern = "|".join(re.escape(w) for w in sorted(words))
    else:
        pattern = TERMS.get(topic_base(topic), "")
    if not pattern:
        return False
    titles = [str(s.get("title") or "") for s in _samples(row)]
    hits = sum(bool(re.search(pattern, t, re.I)) for t in titles)
    if re.search(pattern, str(row.get("name") or ""), re.I):
        return True
    return hits >= max(2, len(titles) / 3)


def _samples(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        items = json.loads(row.get("sample_videos_json") or "[]")
    except (TypeError, ValueError):
        return []
    return [s for s in items if isinstance(s, dict)] if isinstance(items, list) else []


def pool_rows(country: str, topic: str) -> List[Dict[str, Any]]:
    """Kho cùng nước + nhãn chủ đề, cộng các kênh từng tìm được (chưa có nhãn) mà tên/tiêu đề đúng chủ đề."""
    label = topic.split(",")[0]
    out = []
    for r in np.list_cs_candidates(limit=5000):
        cc = str(r.get("country") or "").upper()
        if cc not in ("", country):
            continue
        if (cc and label in str(r.get("topic_group") or "").split(",")) or topic_ok(r, topic, [], False):
            out.append(r)
    return out


def recheck_tiktok(rows: List[Dict[str, Any]], limit: int = 16) -> None:
    """Dò lại TikTok thật cho nguồn lấy từ kho (nhãn cũ có thể sai: trước đây dò lỗi mạng cũng ghi 'chưa có'). Sửa rows và DB."""
    todo = [r for r in rows if not r.get("from_search") and r.get("tiktok_status") != "MATCHED_ON_TIKTOK"][:limit]
    if not todo:
        return
    with ThreadPoolExecutor(max_workers=8) as ex:
        probes = list(ex.map(lambda r: np._probe_tiktok_handle_match(str(r.get("handle") or "")), todo))
    with closing(connect_db(paths.DB_PATH)) as conn, conn:
        for r, pr in zip(todo, probes):
            status = "MATCHED_ON_TIKTOK" if pr.get("matched") else "UNCLAIMED_GOLDMINE" if pr.get("checked") else "UNCHECKED"
            r.update(tiktok_status=status, tiktok_handle=pr.get("tiktok_handle") or "")
            conn.execute("UPDATE cs_candidates SET tiktok_status=?, tiktok_handle=?, tiktok_followers=? WHERE yt_channel_id=?",
                         (status, r["tiktok_handle"], int(pr.get("followers") or 0), r["yt_channel_id"]))


def suggest(cid: int, topic: str = "") -> Dict[str, Any]:
    """Gợi ý nhanh từ kho (chỉ dò lại TikTok): nguồn chưa dùng, đúng chủ đề và đúng ngôn ngữ."""
    with closing(connect_db(paths.DB_PATH)) as conn:
        ch = _channel(conn, cid)
        used = used_keys(conn, cid)
    topic = topic or np.fixed_topic(ch["rc"])
    if not topic:
        return {"topic": "", "candidates": []}
    rc = ch["rc"]
    own = source_keys(rc.get("prev_yt_url"), rc.get("prev_source_channel"))
    bad = {"Có thể lệch chủ đề", "Có thể khác ngôn ngữ"}
    pool = {str(r["yt_channel_id"]): r for r in pool_rows(ch["country"], topic)}
    top = [pool[r["yt_channel_id"]] for r in rank(list(pool.values()), ch["country"], used, own, topic, limit=None)
           if not bad & set(r["warnings"])][:MAX_ROWS]
    recheck_tiktok(top, MAX_ROWS)
    return {"topic": topic, "candidates": rank(top, ch["country"], used, own, topic)}


def language_ok(row: Dict[str, Any], country: str) -> bool:
    """Tên + tiêu đề video mẫu có đúng ngôn ngữ của acc không (ước lượng, chỉ để xếp hạng và tự chọn)."""
    text = " ".join([str(row.get("name") or "")] + [str(s.get("title") or "") for s in _samples(row)]).lower()
    lang = LANG.get(country, "en")
    if lang == "ko":
        return len(re.findall(r"[가-힣]", text)) >= 5
    if lang == "ja":
        return len(re.findall(r"[ぁ-ゟ゠-ヿ]", text)) >= 5
    if re.search(r"[\u0400-\u04ff\u0600-\u06ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", str(row.get("name") or "")):
        return False  # YouTube tự dịch tiêu đề sang tiếng Anh/Đức, nhưng tên kênh giữ nguyên chữ gốc
    letters = [c for c in text if c.isalpha()]
    if not letters or sum(ord(c) > 0x24F for c in letters) > len(letters) * 0.15:
        return False
    words = re.findall(r"[a-zäöüß]+", text)
    de = sum(w in _DE_WORDS or bool(re.search("[äöüß]", w)) for w in words)
    en = sum(w in _EN_WORDS for w in words)
    return de >= 2 and de > en if lang == "de" else en >= 2 and en >= de


_DE_WORDS = set("der die das und ist nicht mit ein eine einen auf für von zu im den dem wird sich auch bei nach wie was wenn aus "
                "sind hat ich wir er sie so kein keine polizei deutsch deutschland".split())
_EN_WORDS = set("the and is of to in on for with this that you my his her was are how what when from at by it he she they not his "
                "police uk".split())


def rank(rows: List[Dict[str, Any]], country: str, used: Set[str], own_previous: Set[str] = frozenset(),
         topic: str = "", keywords: List[str] = (), custom: bool = False,
         limit: Any = MAX_ROWS) -> List[Dict[str, Any]]:
    """Bỏ nguồn đã dùng; nguồn đạt đủ điều kiện tự chọn lên đầu, rồi tới view trung bình."""
    out, seen = [], set()
    for r in rows:
        ycid = str(r.get("yt_channel_id") or "")
        keys = source_keys(r.get("url"), r.get("handle"), ycid)
        if not ycid or not str(r.get("url") or "").startswith("http") or ycid in seen or keys & used:
            continue
        seen.add(ycid)
        lang_ok = language_ok(r, country)
        status = str(r.get("tiktok_status") or "UNCHECKED")
        views = int(r.get("avg_views") or 0)
        shorts = float(r.get("shorts_ratio") or 0)
        warn = ["Nguồn trước của kênh này"] if keys & own_previous else []
        if status == "MATCHED_ON_TIKTOK":
            warn.append("Đã có trên TikTok")
        elif status != "UNCLAIMED_GOLDMINE":
            warn.append("Chưa dò TikTok")
        if not lang_ok:
            warn.append("Có thể khác ngôn ngữ")
        if shorts < 0.5:
            warn.append("Ít Shorts")
        if views < MIN_AUTO_VIEWS:
            warn.append("View thấp")
        if not topic_ok(r, topic, list(keywords), custom):
            warn.append("Có thể lệch chủ đề")
        samples = _samples(r)[:3]
        out.append({"yt_channel_id": ycid, "url": r["url"], "name": r.get("name") or ycid, "handle": r.get("handle") or "",
                    "avatar": r.get("avatar") or "", "subscribers": int(r.get("subscribers") or 0), "avg_views": views,
                    "shorts_ratio": shorts, "tiktok_status": status, "tiktok_handle": r.get("tiktok_handle") or "",
                    "from_search": bool(r.get("from_search")), "samples": samples, "warnings": warn, "auto_ok": not warn})
    out.sort(key=lambda r: (len(r["warnings"]), -r["avg_views"]))
    return out[:limit]


def find(cid: int, topic: str = "", keyword: str = "", step=lambda _m: None) -> Dict[str, Any]:
    with closing(connect_db(paths.DB_PATH)) as conn:
        ch = _channel(conn, cid)
    cc = ch["country"]
    topic = topic or np.fixed_topic(ch["rc"])
    words = [w.strip() for w in re.split(r"[\n,;]+", keyword) if w.strip()][:3] or keywords_for(topic, cc)[:2]
    if not words:
        raise ValueError("Kênh chưa có chủ đề có sẵn từ khoá: hãy chọn chủ đề hoặc nhập từ khoá")
    custom = bool(keyword.strip())
    rows: List[Dict[str, Any]] = []
    if topic and not keyword.strip():
        step("Đang xem kho nguồn có sẵn…")
        rows += pool_rows(cc, topic)
    errors = []
    for i, kw in enumerate(words, 1):
        step(f"Đang tìm YouTube ({i}/{len(words)}): {kw}")
        res = np.search_youtube_niche_channels(kw, max_results=15)
        if not res.get("ok"):
            errors.append(str(res.get("error") or "lỗi tìm kiếm"))
        rows += [{**c, "from_search": True} for c in res.get("candidates") or []]
    if errors and not rows:
        raise ValueError(errors[0])
    with closing(connect_db(paths.DB_PATH)) as conn:
        used = used_keys(conn, cid)
    # Cùng một kênh có thể nằm cả ở kho lẫn kết quả tìm: số liệu vừa tìm được đè lên bản trong kho
    merged: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        merged.setdefault(str(r.get("yt_channel_id") or ""), {}).update({k: v for k, v in r.items() if v not in (None, "")})
    rows = [r for r in merged.values() if not source_keys(r.get("url"), r.get("handle"), r.get("yt_channel_id")) & used]
    bare = [str(r["id"]) for r in sorted(rows, key=lambda r: -int(r.get("avg_views") or 0)) if r.get("id") and not _samples(r)][:12]
    if bare:
        step("Đang lấy tiêu đề video để đối chiếu chủ đề…")
        previews = np.fetch_cs_candidate_previews(bare)
        for r in rows:
            if previews.get(str(r.get("id"))):
                r["sample_videos_json"] = json.dumps(previews[str(r["id"])], ensure_ascii=False)
    step("Đang dò lại TikTok…")
    recheck_tiktok([r for r in rows if topic_ok(r, topic, words, custom) and language_ok(r, cc)])
    return {"topic": topic, "keywords": words, "candidates": rank(
        rows, cc, used, source_keys(ch["rc"].get("prev_yt_url"), ch["rc"].get("prev_source_channel")), topic, words, custom), "errors": errors}


def assign(cid: int, yt_channel_id: str, topic: str = "") -> Dict[str, Any]:
    """Đổi nguồn của đúng một kênh. Nguồn cũ được trả về kho và ghi vào prev_*."""
    now = int(time.time())
    with closing(connect_db(paths.DB_PATH)) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            ch = _channel(conn, cid)
            cur = conn.execute("SELECT * FROM cs_candidates WHERE yt_channel_id=?", (yt_channel_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(404, "Nguồn này không còn trong kho, hãy tìm lại")
            cand = dict(zip([d[0] for d in cur.description], row))
            handle, url = str(cand["handle"] or ""), str(cand["url"] or "")
            if source_keys(url, handle, yt_channel_id) & used_keys(conn, cid):
                raise HTTPException(409, "Nguồn này đang hoặc vừa được một kênh sử dụng, hãy chọn nguồn khác")
            rc, cc = ch["rc"], ch["country"]
            old_topic = np.fixed_topic(rc)
            topic = topic or old_topic or str(cand.get("topic_group") or "")
            if not topic:
                raise HTTPException(400, "Kênh chưa có chủ đề, hãy chọn chủ đề")
            old_source = np.fixed_source(rc)
            if old_source:  # kênh đang trống nguồn thì giữ prev_* cũ
                rc.update(prev_yt_url=str(rc.get("yt_url") or ""), prev_source_channel=str(rc.get("source_channel") or ""),
                          prev_topic_group=str(rc.get("topic_group") or ""))
            rc.update({
                "source_channel": handle or url, "source_platform": "youtube_shorts", "yt_channel_id": yt_channel_id,
                "yt_url": url, "yt_name": cand["name"], "yt_handle": handle, "yt_avatar_url": cand.get("avatar") or "",
                "avatar_local_path": "", "subscribers": int(cand["subscribers"] or 0), "category": cand.get("category") or "",
                "topic_group": topic, "country": cc, "assigned_at": now,
            })
            for key in ("backup_yt_url", "backup_yt_urls"):
                rc.pop(key, None)
            if topic_base(topic) != topic_base(old_topic):
                rc.pop("niche", None)
                if cc != "KR":
                    rc.pop("transform_style", None)
                    if topic_base(topic) in STYLE:
                        rc["transform_style"] = STYLE[topic_base(topic)]
            slug = re.sub(r"[^A-Za-z0-9_]", "_", (handle or yt_channel_id).lstrip("@"))[:28]
            name = re.sub(r"[()]", " ", str(cand["name"] or "")).strip()
            kept = re.sub(r"\s*\(Reup @[^)]*\)", "", ch["note"]).strip()
            tag_handle = handle or "@" + slug
            folder = paths.DB_PATH.parent / "uploads" / f"{cc}_ch{cid}_{slug}"
            folder.mkdir(parents=True, exist_ok=True)
            conn.execute("UPDATE channels SET raise_config=?, note=?, upload_folder=? WHERE id=?",
                         (json.dumps(rc, ensure_ascii=False), f"{kept} (Reup {tag_handle} • {topic} • YT: {name})".strip(), str(folder), cid))
            conn.execute("UPDATE cs_candidates SET assigned_channel_id=0, assigned_username='' WHERE assigned_channel_id=?", (cid,))
            conn.execute("UPDATE cs_candidates SET assigned_channel_id=?, assigned_username=?, assigned_at=?, "
                         "country=CASE WHEN COALESCE(country,'')='' THEN ? ELSE country END, "
                         "topic_group=CASE WHEN COALESCE(topic_group,'')='' THEN ? ELSE topic_group END WHERE yt_channel_id=?",
                         (cid, ch["username"], now, cc, topic, yt_channel_id))
            conn.execute("UPDATE gv_channels SET source='youtube', url=?, name=?, avatar=?, pending_dir=? WHERE id=?",
                         (url, f"{name} ({handle})", cand.get("avatar") or "", str(folder), f"gv_yt_{cid}"))
            queued = conn.execute("SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? AND status IN ('QUEUED','PENDING')", (cid,)).fetchone()[0]
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return {"channel_id": cid, "old_source": old_source, "url": url, "name": cand["name"], "handle": handle, "topic": topic,
            "old_topic": old_topic, "queued_old": queued}


def _run(cid: int, job: Dict[str, Any], topic: str, keyword: str, apply: bool) -> None:
    try:
        with _SEARCH_SLOTS:
            res = find(cid, topic, keyword, lambda m: job.update(step=m))
        job.update(res)
        if apply:
            for cand in [c for c in res["candidates"] if c["auto_ok"]][:3]:
                try:
                    job["assigned"] = assign(cid, cand["yt_channel_id"], res["topic"])
                    break
                except HTTPException as exc:
                    if exc.status_code != 409:
                        raise
            else:
                job["message"] = "Không có nguồn nào đủ điều kiện để tự đổi — nguồn cũ được giữ nguyên. Bạn có thể tự chọn bên dưới."
        job["state"] = "done"
    except HTTPException as exc:
        job.update(state="error", message=str(exc.detail))
    except Exception as exc:  # noqa: BLE001 — báo lỗi lên giao diện
        job.update(state="error", message=str(exc) or type(exc).__name__)


@router.get("/api/channels/{cid}/source")
def get_source(cid: int):
    with closing(connect_db(paths.DB_PATH)) as conn:
        ch = _channel(conn, cid)
    rc, cc = ch["rc"], ch["country"]
    topic = np.fixed_topic(rc)
    topics = topics_for(cc, topic)
    return {"channel_id": cid, "username": ch["username"], "country": cc, "topic": topic, "topics": topics,
            "keywords": {t: keywords_for(t, cc) for t in topics},
            "source": np.fixed_source(rc), "name": rc.get("yt_name") or "", "assigned_at": rc.get("assigned_at") or 0,
            "previous": rc.get("prev_yt_url") or rc.get("prev_source_channel") or "", "job": _JOBS.get(cid)}


@router.get("/api/channel-sources")
def list_sources():
    """Nguồn + chủ đề đang gán của mọi kênh (cột Nguồn ở trang Tài khoản & OTP)."""
    with closing(connect_db(paths.DB_PATH)) as conn:
        rows = conn.execute("SELECT id, COALESCE(raise_config,'') FROM channels").fetchall()
    out = {}
    for cid, raw in rows:
        rc = _config(raw)
        out[str(cid)] = {"source": np.fixed_source(rc), "name": rc.get("yt_name") or "", "topic": np.fixed_topic(rc)}
    return {"sources": out}


@router.get("/api/channels/{cid}/source/suggest")
def get_suggest(cid: int, topic: str = ""):
    return suggest(cid, topic.strip().upper())


@router.post("/api/channels/{cid}/source/find")
def start_find(cid: int, payload: dict = Body(default={})):
    topic, keyword = str(payload.get("topic") or "").strip().upper(), str(payload.get("keyword") or "").strip()[:200]
    with closing(connect_db(paths.DB_PATH)) as conn:
        ch = _channel(conn, cid)
    if topic and topic not in topics_for(ch["country"], np.fixed_topic(ch["rc"])):
        raise HTTPException(400, "Chủ đề không hợp lệ")
    with _LOCK:
        if (_JOBS.get(cid) or {}).get("state") == "running":
            raise HTTPException(409, "Kênh này đang tìm nguồn")
        job = _JOBS[cid] = {"state": "running", "step": "Đang chờ tới lượt…", "started_at": int(time.time())}
    threading.Thread(target=_run, args=(cid, job, topic, keyword, bool(payload.get("apply"))), daemon=True).start()
    return job


@router.post("/api/channels/{cid}/source")
def set_source(cid: int, payload: dict = Body(default={})):
    topic = str(payload.get("topic") or "").strip().upper()
    with closing(connect_db(paths.DB_PATH)) as conn:
        ch = _channel(conn, cid)
    if topic and topic not in topics_for(ch["country"], np.fixed_topic(ch["rc"])):
        raise HTTPException(400, "Chủ đề không hợp lệ")
    res = assign(cid, str(payload.get("yt_channel_id") or ""), topic)
    _JOBS.pop(cid, None)
    return res
