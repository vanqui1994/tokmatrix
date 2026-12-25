"""Caption đăng TikTok cho mọi thể loại video Compare Studio (thay publishing-kit.mjs).

publishing-kit.mjs chỉ biết mẫu "A vs B" và chỉ đọc spec.json, nên video Tâm Linh ra
tiêu đề "Đừng nhầm lẫn giữa FOLKLORE-… và Side B" và hashtag #sideb. Module này:

- nhận diện thể loại bằng compare_native.detect_video_type;
- đọc tiêu đề / câu mở / lời thoại theo nơi mỗi thể loại thật sự lưu (bảng 3.1 của
  docs/PLAN_render_to_tiktok_publish.md), dựa trên video_detail đã chuẩn hoá sẵn;
- ghép 3 tiêu đề, mô tả, hashtag theo thể loại × ngôn ngữ; giữ dưới 2200 ký tự.

Kết quả giữ đúng các khoá giao diện đang đọc (titles[].title, description, hashtags[],
hashtagString) và thêm caption / type / lang / aiGenerated.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional

try:
    from bkt_web import compare_native as cn
except ImportError:  # chạy trực tiếp trong bkt_web/
    import compare_native as cn

LANGS = ("vi", "en", "de", "fr", "ja", "ko")
MAX_CAPTION = 2200
MAX_HASHTAGS = 8

# Hashtag riêng của thể loại (bảng 3.3 trong plan).
TYPE_HASHTAGS: Dict[str, Dict[str, List[str]]] = {
    "compare": {"vi": ["sosanh", "kienthuc", "phanbiet"], "en": ["comparison", "learnontiktok"], "de": ["vergleich", "wissen"],
                "fr": ["comparaison", "savoir"], "ja": ["比較", "豆知識"], "ko": ["비교", "상식"]},
    "survival": {"vi": ["sinhton", "khoahoc", "neuthi"], "en": ["survival", "whatif"], "de": ["überleben", "wasWäreWenn"],
                 "fr": ["survie", "etsi"], "ja": ["サバイバル", "もしも"], "ko": ["생존", "만약에"]},
    "tierlist": {"vi": ["tierlist", "xephang"], "en": ["tierlist", "ranking"], "de": ["tierlist", "ranking"],
                 "fr": ["tierlist", "classement"], "ja": ["ティアリスト", "ランキング"], "ko": ["티어리스트", "순위"]},
    "vox": {"vi": ["giaithich", "phongsu"], "en": ["explained", "documentary"], "de": ["erklärt", "doku"],
            "fr": ["expliqué", "documentaire"], "ja": ["解説", "ドキュメンタリー"], "ko": ["해설", "다큐"]},
    "newspaper": {"vi": ["lichsu", "vuandieutra"], "en": ["history", "truestory"], "de": ["geschichte", "wahregeschichte"],
                  "fr": ["histoire", "faitdivers"], "ja": ["歴史", "実話"], "ko": ["역사", "실화"]},
    "chalk": {"vi": ["diachinhtri", "bando"], "en": ["geopolitics", "maps"], "de": ["geopolitik", "karten"],
              "fr": ["géopolitique", "cartes"], "ja": ["地政学", "地図"], "ko": ["지정학", "지도"]},
    "wildlife": {"vi": ["dongvat", "thiennhien"], "en": ["wildlife", "animals"], "de": ["tiere", "natur"],
                 "fr": ["animaux", "nature"], "ja": ["動物", "自然"], "ko": ["동물", "자연"]},
    "kinetic": {"vi": ["tamly", "tuduy"], "en": ["psychology", "mindset"], "de": ["psychologie", "mindset"],
                "fr": ["psychologie", "mindset"], "ja": ["心理学", "思考"], "ko": ["심리학", "사고방식"]},
    "science": {"vi": ["khoahoc", "vutru"], "en": ["science", "space"], "de": ["wissenschaft", "weltraum"],
                "fr": ["science", "espace"], "ja": ["科学", "宇宙"], "ko": ["과학", "우주"]},
    "mystery": {"vi": ["bian", "vuan", "chuacoloigiai"], "en": ["mystery", "unsolved"], "de": ["mysterium", "ungelöst"],
                "fr": ["mystère", "énigme"], "ja": ["ミステリー", "未解決"], "ko": ["미스터리", "미제사건"]},
    "folklore": {"vi": ["tamlinh", "chuyenma", "dangian"], "en": ["folklore", "ghoststory", "creepy"], "de": ["sagen", "gruselig"],
                 "fr": ["légende", "frisson"], "ja": ["怪談", "民俗"], "ko": ["괴담", "민담"]},
}
LANG_HASHTAGS = {"vi": ["xuhuong", "fyp"], "en": ["fyp", "foryou"], "de": ["fürdich", "fyp"],
                 "fr": ["pourtoi", "fyp"], "ja": ["おすすめ", "fyp"], "ko": ["추천", "fyp"]}

# Mẫu tiêu đề thứ 3 (dạng câu hỏi) và mẫu so sánh, theo ngôn ngữ.
QUESTION_TEMPLATE = {
    "vi": "{title}: bạn đã biết điều này chưa?", "en": "{title}: did you know this?",
    "de": "{title}: Wusstest du das?", "fr": "{title} : le saviez-vous ?",
    "ja": "{title}、知っていましたか？", "ko": "{title}, 알고 계셨나요?",
}
COMPARE_TEMPLATE = {
    "vi": "{left} vs {right}: khác nhau ở đâu?", "en": "{left} vs {right}: what's the real difference?",
    "de": "{left} vs. {right}: Was ist der Unterschied?", "fr": "{left} vs {right} : quelle différence ?",
    "ja": "{left}と{right}の違いとは？", "ko": "{left} vs {right}, 차이점은?",
}
TITLE_LABELS = {"hook": "Câu mở gây tò mò", "direct": "Tiêu đề thẳng", "question": "Dạng câu hỏi"}

# Câu hỏi CTA cuối caption kích thích bình luận/tranh luận (tăng trọng số thuật toán TikTok FYP).
COMPARE_CTA_TEMPLATE: Dict[str, str] = {
    "vi": "Theo bạn {left} hay {right} vượt trội hơn? Để lại ý kiến bên dưới nhé! 👇",
    "en": "Team {left} or Team {right}? Drop your pick in the comments! 👇",
    "de": "Team {left} oder Team {right}? Schreib deine Meinung in die Kommentare! 👇",
    "fr": "Team {left} ou Team {right} ? Donnez votre avis en commentaire ! 👇",
    "ja": "{left}と{right}、あなたはどっち派？コメントで教えて！👇",
    "ko": "{left} vs {right}, 여러분의 선택은? 댓글로 알려주세요! 👇",
}

CTA_BY_KIND: Dict[str, Dict[str, str]] = {
    "compare": {
        "vi": "Bạn chọn bên nào? Bình luận ngay bên dưới nhé! 👇",
        "en": "Which side wins for you? Tell us in the comments! 👇",
        "de": "Welche Seite gewinnt für dich? Schreib es in die Kommentare! 👇",
        "fr": "Quel camp choisissez-vous ? Dites-le en commentaire ! 👇",
        "ja": "あなたはどちらを選びますか？コメントで教えて！👇",
        "ko": "여러분은 어느 쪽인가요? 댓글로 남겨주세요! 👇",
    },
    "survival": {
        "vi": "Nếu rơi vào tình huống này, bạn sẽ làm gì đầu tiên? 👇",
        "en": "Would you survive this? What would be your first move? 👇",
        "de": "Würdest du das überleben? Was wäre dein erster Schritt? 👇",
        "fr": "Survivriez-vous à ça ? Que feriez-vous en premier ? 👇",
        "ja": "あなたなら生き残れる？最初に何をするかコメントで教えて！👇",
        "ko": "여러분이라면 살아남을 수 있을까요? 댓글로 알려주세요! 👇",
    },
    "tierlist": {
        "vi": "Bạn có đồng ý với bảng xếp hạng này không? Ai xứng đáng hạng S? 👇",
        "en": "Do you agree with this ranking, or what belongs in S-tier? 👇",
        "de": "Stimmst du dem Ranking zu oder wer gehört in S-Tier? 👇",
        "fr": "D'accord avec ce classement ? Qui mérite le rang S ? 👇",
        "ja": "このランキングに賛成？Sランクは誰だと思いますか？👇",
        "ko": "이 순위에 동의하시나요? 여러분의 S티어는 무엇인가요? 👇",
    },
    "mystery": {
        "vi": "Theo bạn sự thật đằng sau vụ việc này là gì? 👇",
        "en": "What do you think really happened here? Share your theory! 👇",
        "de": "Was glaubst du, ist hier wirklich passiert? Schreib deine Theorie! 👇",
        "fr": "Selon vous, que s'est-il vraiment passé ? Votre théorie en commentaire ! 👇",
        "ja": "真相は何だと思いますか？あなたの考察をコメントへ！👇",
        "ko": "진실은 무엇일까요? 여러분의 추리를 댓글로 남겨주세요! 👇",
    },
    "folklore": {
        "vi": "Nơi bạn sống có truyền thuyết nào tương tự không? Kể nghe với! 👇",
        "en": "Have you ever heard a legend like this? Tell us below! 👇",
        "de": "Kennst du eine ähnliche Legende? Erzähl sie in den Kommentaren! 👇",
        "fr": "Connaissez-vous une légende similaire ? Racontez-la en commentaire ! 👇",
        "ja": "あなたの地元にも似た言い伝えはありますか？コメントで教えて！👇",
        "ko": "비슷한 전설이나 괴담을 들어본 적 있나요? 댓글로 들려주세요! 👇",
    },
}

DEFAULT_CTA_BY_LANG: Dict[str, str] = {
    "vi": "Bạn nghĩ sao về điều này? Để lại bình luận bên dưới nhé! 👇",
    "en": "What do you think about this? Let us know in the comments! 👇",
    "de": "Was hältst du davon? Schreib es in die Kommentare! 👇",
    "fr": "Qu'en pensez-vous ? Dites-le-nous en commentaire ! 👇",
    "ja": "これについてどう思いますか？コメントで教えてください！👇",
    "ko": "이에 대해 어떻게 생각하시나요? 댓글로 의견을 남겨주세요! 👇",
}

# Các engine đồ hoạ 2D / bản đồ / bảng dữ liệu / chữ động: KHÔNG phải ảnh/video chân thực giả lập người/sự kiện thật.
GRAPHIC_2D_ENGINES = {
    "compare", "chalk", "science", "kinetic", "tierlist", "vox", "newspaper", "vector", "memechart",
}
REALISTIC_AI_SOURCES = {"antigravity", "ai", "imagen", "flux", "midjourney"}

_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "what", "why", "how", "who", "when", "where",
    "into", "over", "under", "between", "about", "most", "more", "real", "true", "story", "facts",
    "der", "die", "das", "und", "mit", "von", "für", "wie", "warum", "was", "ein", "eine", "dem", "den",
    "les", "des", "une", "dans", "pour", "avec", "sur", "plus", "comment", "pourquoi",
    "cua", "nhung", "trong", "ngoai", "giua", "nhu", "the", "nao", "tai", "sao", "khi", "voi", "cac",
}


def _clean(text: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()


def _shorten(text: str, limit: int) -> str:
    text = _clean(text)
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0] if " " in text[: limit - 1] else text[: limit - 1]
    return cut.rstrip(" ,.;:—-") + "…"


def _humanize_slug(slug: str) -> str:
    words = [w for w in slug.split("-") if w and w not in LANGS]
    return " ".join(w.capitalize() for w in words)


def hashtag(word: str, lang: str) -> str:
    """#tag giữ chữ có dấu và chữ CJK; riêng tiếng Việt bỏ dấu như cách người dùng TikTok gõ."""
    text = str(word or "").strip().lstrip("#")
    if lang == "vi":
        text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
        text = text.lower()
    text = re.sub(r"[^\w]", "", text, flags=re.UNICODE).replace("_", "")
    return f"#{text}" if text else ""


def _topic_hashtags(title: str, left: str, right: str, lang: str, limit: int = 2) -> List[str]:
    """Trích 1–2 hashtag từ khoá chủ đề của riêng video để tránh trùng bộ hashtag giữa mọi bài."""
    out: List[str] = []
    seen = set()
    if left and right:
        for side in (left, right):
            tag = hashtag(side, lang).lower()
            if tag and len(tag) >= 4 and tag not in seen:
                seen.add(tag)
                out.append(tag)
        if out:
            return out[:limit]

    words = re.findall(r"[\w]+", (title or ""), flags=re.UNICODE)
    for w in words:
        clean_w = w.strip("_")
        if len(clean_w) < 4 or clean_w.isdigit():
            continue
        tag = hashtag(clean_w, lang).lower()
        bare = tag.lstrip("#")
        if not bare or bare in _STOPWORDS or len(bare) < 4 or bare in LANGS:
            continue
        if tag not in seen:
            seen.add(tag)
            out.append(tag)
            if len(out) >= limit:
                break
    return out


def cta_question_for(kind: str, lang: str, left: str = "", right: str = "") -> str:
    """Câu hỏi kêu gọi bình luận ở cuối caption theo thể loại và ngôn ngữ."""
    lang_key = lang if lang in LANGS else "en"
    if kind == "compare" and left and right:
        tpl = COMPARE_CTA_TEMPLATE.get(lang_key) or COMPARE_CTA_TEMPLATE["en"]
        return tpl.format(left=left, right=right)
    by_lang = CTA_BY_KIND.get(kind) or {}
    return by_lang.get(lang_key) or DEFAULT_CTA_BY_LANG.get(lang_key) or DEFAULT_CTA_BY_LANG["en"]


def is_realistic_ai_video(slug: str, kind: Optional[str] = None) -> bool:
    """Chỉ bật cờ AIGC cho video có hình ảnh/cảnh AI chân thực (mystery, folklore, wildlife, survival).

    Các video đồ hoạ 2D, bản đồ, bảng so sánh, biểu đồ, chữ động (`compare`, `chalk`, `science`,
    `kinetic`, `tierlist`, `vox`, `newspaper`) là motion graphics nên không cần bật nhãn AIGC.
    """
    try:
        d = cn._video_dir(slug)
        detected_kind = kind or cn.detect_video_type_for_slug(slug)
        images_meta = cn.read_json(d / "images.json") or {}
        items = images_meta.get("items") if isinstance(images_meta, dict) else {}
        has_realistic_scene_images = False
        if isinstance(items, dict):
            for key, item in items.items():
                if not isinstance(item, dict):
                    continue
                src = str(item.get("source") or "").strip().lower()
                # Sticker cắt nền trong vox/tierlist là icon minh hoạ, không phải cảnh AI chân thực
                if src in REALISTIC_AI_SOURCES and not str(key).startswith("sticker"):
                    has_realistic_scene_images = True
                    break
        if detected_kind in GRAPHIC_2D_ENGINES and not has_realistic_scene_images:
            return False
        return True
    except Exception:
        return False


def _first(*values: Any) -> str:
    for v in values:
        s = _clean(v)
        if s:
            return s
    return ""


def _title_for(kind: str, slug: str, meta: Dict[str, Any], spec: Dict[str, Any], detail: Dict[str, Any]) -> Dict[str, str]:
    """Tiêu đề + nhãn trái/phải (compare) theo nơi mỗi thể loại lưu dữ liệu."""
    g = cn.g
    name = _clean(g(meta, "name"))
    if name.lower() == slug.lower():
        name = ""  # chalk/newspaper cũ ghi slug vào meta.name
    if kind == "compare":
        left = _first(g(spec, "labelLeft"))
        right = _first(g(spec, "labelRight"))
        if not (left and right) and "-vs-" in slug:
            a, b = slug.split("-vs-", 1)
            left = left or _humanize_slug(a)
            right = right or _humanize_slug(b)
        return {"title": f"{left} vs {right}" if left and right else _first(g(spec, "title"), name, _humanize_slug(slug)),
                "left": left, "right": right}
    by_kind = {
        "survival": (g(spec, "survivalConfig", "title"), g(meta, "survivalConfig", "title"), name),
        "tierlist": (g(spec, "topicTitle"), g(spec, "tierListConfig", "topicTitle"), g(meta, "tierListConfig", "topicTitle"), g(spec, "headline"), name),
        "vox": (g(meta, "voxConfig", "topicTitle"), g(spec, "voxConfig", "topicTitle"), g(spec, "title"), name),
        "newspaper": (g(meta, "newspaperConfig", "topicTitle"), g(meta, "newspaperConfig", "headline"), name, g(spec, "title")),
        "chalk": (g(spec, "topicTitle"), g(spec, "chalkConfig", "topicTitle"), g(meta, "chalkConfig", "topicTitle"), g(spec, "headline"), name),
        "wildlife": (g(meta, "wildlifeConfig", "topicTitle"), g(spec, "wildlifeConfig", "topicTitle"), g(spec, "title"), name),
        "kinetic": (g(meta, "kineticConfig", "headline"), g(meta, "kineticConfig", "topicTitle"), name, g(spec, "title")),
        "science": (name, g(spec, "title"), g(spec, "scienceConfig", "title")),
        "mystery": (g(meta, "mysteryConfig", "topicTitle"), g(spec, "mysteryConfig", "topicTitle"), g(spec, "title"), name),
        "folklore": (g(meta, "folkloreConfig", "topicTitle"), g(spec, "folkloreConfig", "topicTitle"), g(spec, "title"), name),
    }
    title = _first(*by_kind.get(kind, ()), g(spec, "title"), name)
    if kind == "wildlife":
        latin = _first(g(meta, "wildlifeConfig", "latinName"), g(spec, "wildlifeConfig", "latinName"))
        if latin and latin.lower() not in title.lower():
            title = f"{title} ({latin})"
    return {"title": title or _humanize_slug(slug), "left": "", "right": ""}


def _lang_for(slug: str, meta: Dict[str, Any], spec: Dict[str, Any], detail: Dict[str, Any]) -> str:
    g = cn.g
    for value in (detail.get("lang"), g(spec, "lang"), g(meta, "lang"),
                  *(g(meta, key, "lang") for key in ("folkloreConfig", "mysteryConfig", "wildlifeConfig", "survivalConfig", "voxConfig"))):
        if isinstance(value, str) and value[:2] in LANGS:
            return value[:2]
    tail = slug.rsplit("-", 1)[-1]
    return tail if tail in LANGS else "en"


async def build_publish_kit(slug: str) -> Dict[str, Any]:
    """Caption, 3 tiêu đề, mô tả, câu hỏi CTA và hashtag cho một video — mọi thể loại, 6 ngôn ngữ."""
    d = cn._video_dir(slug)
    meta = cn.read_json(d / "meta.json") or {}
    spec_raw = cn.read_json(d / "spec.json") or {}
    detail = await cn.video_detail(slug)
    spec = detail.get("spec") if isinstance(detail.get("spec"), dict) else spec_raw
    kind = detail.get("type") or cn.detect_video_type_for_slug(slug)
    lang = _lang_for(slug, meta, spec or {}, detail)

    names = _title_for(kind, slug, meta, spec or {}, detail)
    title = names["title"]
    script = [x for x in detail.get("script") or [] if isinstance(x, dict)]
    lines = [_clean(x.get("spoken") or x.get("caption")) for x in script]
    lines = [re.sub(r"\[\[(.*?)\]\]|\*(.*?)\*", lambda m: m.group(1) or m.group(2) or "", l) for l in lines if l]
    if not lines:
        # newspaper/kinetic cũ không lưu lời thoại: dùng tiêu đề báo / câu chốt từng nhịp.
        lines = [_clean(x.get("title")) for x in script
                 if _clean(x.get("title")) and not re.fullmatch(r"(Nhịp|Hồi|Cảnh|Tư liệu|Giao thức) \d+", _clean(x.get("title")))]
    # Câu mở: không dùng BRIEF "message" của compare — đó là ghi chú nội bộ, có thể khác ngôn ngữ video.
    hook = _first(
        cn.g(meta, "folkloreConfig", "hook") if kind == "folklore" else None,
        cn.g(script, 0, "hook") if kind == "tierlist" else None,
        (detail.get("message") if kind == "science" else None),
        lines[0] if lines else None,
        title,
    )
    if _clean(hook).lower() == _clean(title).lower() and len(lines) > 1:
        hook = lines[1]

    direct = COMPARE_TEMPLATE[lang].format(left=names["left"], right=names["right"]) if kind == "compare" and names["left"] else title
    titles = [
        {"type": "hook", "label": TITLE_LABELS["hook"], "title": _shorten(hook, 150)},
        {"type": "direct", "label": TITLE_LABELS["direct"], "title": _shorten(direct, 150)},
        {"type": "question", "label": TITLE_LABELS["question"], "title": _shorten(QUESTION_TEMPLATE[lang].format(title=title), 150)},
    ]

    topic_tags = _topic_hashtags(title, names["left"], names["right"], lang, limit=2)
    tags: List[str] = list(topic_tags)
    tags += [hashtag(t, lang) for t in TYPE_HASHTAGS.get(kind, {}).get(lang, [])]
    tags += [hashtag(t, lang) for t in LANG_HASHTAGS.get(lang, ["fyp"])]
    seen, hashtags = set(), []
    for t in tags:
        if t and len(t) > 1 and t.lower() not in seen:
            seen.add(t.lower())
            hashtags.append(t)
    hashtags = hashtags[:MAX_HASHTAGS]
    hashtag_string = " ".join(hashtags)

    body_lines = [l for l in lines if l and l != hook][:2]
    description = _shorten(" ".join(body_lines), 260)
    cta_question = cta_question_for(kind, lang, names["left"], names["right"])
    budget = MAX_CAPTION - len(hashtag_string) - 1  # publisher ghép "caption hashtags"
    parts = [titles[0]["title"]]
    if description:
        parts.append(description)
    if cta_question and cta_question.lower() not in " ".join(parts).lower():
        parts.append(cta_question)
    caption = "\n\n".join(parts)
    if len(caption) > budget:
        caption = _shorten(caption, budget)

    return {
        "slug": slug,
        "type": kind,
        "lang": lang,
        "title": title,
        "labelLeft": names["left"],
        "labelRight": names["right"],
        "titles": titles,
        "description": description,
        "ctaQuestion": cta_question,
        "caption": caption,
        "hashtags": hashtags,
        "topicHashtags": topic_tags,
        "hashtagString": hashtag_string,
        "aiGenerated": is_realistic_ai_video(slug, kind),
        "rootDuration": detail.get("duration"),
        "chapters": [],
    }
