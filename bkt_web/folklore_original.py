"""Tự động nghiên cứu chủ đề và sản xuất video 2D Dark-Folklore / Yin-Yang Curio Shop nguyên bản (độ dài > 60s: 75s–105s).

Không cần phụ thuộc video nguồn có sẵn:
- Kho 30 chủ đề nghiên cứu sâu về Truyền thuyết Dân gian Việt Nam & Á Đông, Cấm kỵ Cổ xưa, Tiệm Tạp Hóa Âm Dương và Bí ẩn Âm giới.
- Mỗi kịch bản được cấu trúc thành 18–22 phân đoạn (Hồi 1: Hook & Điềm báo -> Hồi 2: Nguồn gốc cổ tịch -> Hồi 3: Câu chuyện nhân chứng & Đối thoại -> Hồi 4: Cách hóa giải & Lời răn cổ nhân), đảm bảo thời lượng lồng tiếng luôn đạt **75s – 105s (> 60s)**.
- Kết hợp đa giọng đọc TTS (Narrator trầm ấm + Giọng nhân vật đối thoại) + Âm nền mưa đêm / chuông chùa / cổ cầm trầm kết hợp sân khấu 2D có chuyển động nhân vật chi tiết (`bkt_web/dark_folklore_stage.py`).
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

try:
    from bkt_web import faithful_remake
    from bkt_web.services import gemini
except ImportError:
    import faithful_remake  # type: ignore
    from services import gemini  # type: ignore


ORIGINAL_TOPICS: List[Dict[str, Any]] = [
    {
        "id": "orig001",
        "title_vi": "Truyền thuyết Chó Đội Nón Mê chống gậy đi bằng hai chân lúc nửa đêm",
        "title_en": "The Midnight Legend of the Conical-Hat Dog Walking on Two Legs",
        "title_card_main": "THE HAT-WEARING DOG",
        "title_card_sub": "VIETNAMESE NOCTURNAL FOLKLORE • MA CHO DOI NON",
        "archetype": "than_trung",
        "curio_mode": False,
        "summary": "In rural Vietnam, when an old black dog with white eyebrows lives past ten years in a house with neglected ancestral altars, folklore says it puts on a tattered conical hat and walks upright on two legs with a bamboo cane under the full moon.",
    },
    {
        "id": "orig002",
        "title_vi": "Linh Miêu Quỷ Nhập Tràng: Vì sao nhà có tang phải canh mèo đen nhảy qua quan tài?",
        "title_en": "The Black Cat Corpse-Rising Taboo: Why Mourners Guard the Coffin at Night",
        "title_card_main": "QUY NHAP TRang",
        "title_card_sub": "THE BLACK CAT COFFIN TABOO • ANCIENT FUNERAL LORE",
        "archetype": "than_trung",
        "curio_mode": False,
        "summary": "Ancient Vietnamese funeral lore warns that if a black cat leaps across an unsealed coffin at midnight, its static yin-yang charge jolts the corpse upright into a wandering revenant until an elder places a broom or jade talisman in its hands.",
    },
    {
        "id": "orig003",
        "title_vi": "7 Cấm Kỵ Đêm Rằm Tháng Bảy mà Tiệm Tạp Hóa Âm Dương khuyên tuyệt đối không phạm",
        "title_en": "Seven Forbidden Ghost Month Taboos from the Yin-Yang Curio Shop",
        "title_card_main": "SEVEN GHOST TABOOS",
        "title_card_sub": "YIN-YANG CURIO SHOP • SEVENTH LUNAR MONTH",
        "archetype": "crimson_bride",
        "curio_mode": True,
        "summary": "The Fox-Masked Shopkeeper of the Yin-Yang Curio Shop explains why ancients forbade hanging wind chimes by the bed, whistling after midnight, picking up stray coins on crossroads, or answering a voice calling your name from behind during the Seventh Lunar Month.",
    },
    {
        "id": "orig004",
        "title_vi": "Bí ẩn Ngọc Hàm Thiền: Vì sao người xưa đặt ve sầu bằng ngọc vào miệng người khuất?",
        "title_en": "The Jade Cicada Ritual: Why Ancients Placed Jade on the Tongue of the Dead",
        "title_card_main": "THE JADE CICADA",
        "title_card_sub": "ANCIENT BURIAL SECRETS • YIN-YANG CURIO SHOP",
        "archetype": "curse_jar",
        "curio_mode": True,
        "summary": "Archaeological tombs across East Asia reveal carved jade cicadas placed on the tongues of emperors and nobles—a ritual designed to seal the nine bodily apertures, preserve pure qi, and guide the soul across the underground river toward rebirth.",
    },
    {
        "id": "orig005",
        "title_vi": "Truyền thuyết Quỷ Một Giò (Độc Cước Sơn Tinh) nơi rừng sâu sương mù",
        "title_en": "The One-Legged Mountain Demon That Mimics Human Voices in the Mist",
        "title_card_main": "THE ONE-LEGGED SPIRIT",
        "title_card_sub": "HIGHLAND FOREST FOLKLORE • QUY MOT GIO",
        "archetype": "xuong_cuong",
        "curio_mode": False,
        "summary": "Deep in the misty limestone mountains, woodcutters speak of a one-legged forest spirit that hops through bamboo groves in the rain, knocking on stilt-house doors and calling travelers by name to lure them off the trail.",
    },
    {
        "id": "orig006",
        "title_vi": "Lễ Hồi Hồn Đêm Thứ 7 (Thất Đầu): Vì sao người nhà phải rắc tro bếp trước bậc thềm?",
        "title_en": "The Seventh-Night Returning Soul: Why Families Scatter Hearth Ash by the Door",
        "title_card_main": "THE SEVENTH NIGHT",
        "title_card_sub": "RETURNING SOUL RITUAL • ANCIENT FUNERAL LORE",
        "archetype": "than_trung",
        "curio_mode": False,
        "summary": "According to folk belief, seven days after passing, the departed soul returns home one final time at midnight, guided by Underworld wardens, leaving faint footprints in sifted hearth ash scattered across the threshold.",
    },
    {
        "id": "orig007",
        "title_vi": "Cấm kỵ Điểm Nhãn Hình Nhân Giấy: Vì sao thợ mã không bao giờ vẽ con ngươi cho người giấy?",
        "title_en": "The Paper Effigy Taboo: Why Artisans Never Paint Pupils on Funeral Dolls",
        "title_card_main": "PAPER EFFIGY EYES",
        "title_card_sub": "YIN-YANG CURIO SHOP • FORBIDDEN CRAFT LORE",
        "archetype": "haunted_doll",
        "curio_mode": True,
        "summary": "Master paper-effigy craftsmen follow one unbreakable rule: never dot the pupils of paper servants before they are burned, lest stray wandering spirits enter the hollow paper shell and walk into the house of the living.",
    },
    {
        "id": "orig008",
        "title_vi": "Bát Canh Mạnh Bà và Cầu Nại Hà: Điều gì xảy ra nếu một linh hồn từ chối uống?",
        "title_en": "Meng Po's Soup of Oblivion: What Happens When a Soul Refuses to Drink",
        "title_card_main": "BRIDGE OF SIGHS",
        "title_card_sub": "UNDERWORLD LORE • MENG PO AND THE RIVER OF OBLIVION",
        "archetype": "reapers",
        "curio_mode": False,
        "summary": "At the end of the Yellow Springs road stands the Bridge of Sighs, where Lady Meng Po brews the Five-Flavor Soup of Oblivion from earthly tears—and souls who refuse to forget must leap into the icy River of Forgetfulness for a thousand years.",
    },
    {
        "id": "orig009",
        "title_vi": "Truyền thuyết Ma Da Kéo Chân và nghi thức thả bè chuối trên những khúc sông dữ",
        "title_en": "The Drowned River Puller: Why Boatmen Float Banana-Trunk Rafts at Dusk",
        "title_card_main": "THE RIVER PULLER",
        "title_card_sub": "MEKONG WATERWAY FOLKLORE • MA DA",
        "archetype": "water_demon",
        "curio_mode": False,
        "summary": "Along deep river bends, old ferrymen warn against swimming at dusk when water spirits seek a replacement to break their curse, and explain the ancient custom of floating candle-lit banana rafts to appease the river depths.",
    },
    {
        "id": "orig010",
        "title_vi": "Bí mật Tiếng Bi Chai Kêu Trên Mái Nhà lúc 2 giờ sáng theo lý giải dân gian",
        "title_en": "The 2 AM Marble Dropping Sound Above Your Ceiling: Folk Lore vs Reality",
        "title_card_main": "MIDNIGHT MARBLES",
        "title_card_sub": "YIN-YANG CURIO SHOP • NOCTURNAL MYSTERIES",
        "archetype": "haunted_doll",
        "curio_mode": True,
        "summary": "Why do people around the world hear the eerie click-clack of glass marbles rolling across the ceiling at 2 AM even on the top floor? We explore both the ancient spirit folklore and the hidden structural physics behind it.",
    },
    {
        "id": "orig011",
        "title_vi": "Hồ Ly Chín Đuôi Hồ Tây: Truyền thuyết ngàn năm dưới làn sương mù kinh thành",
        "title_en": "The Nine-Tailed Fox Spirit Beneath West Lake's Midnight Mist",
        "title_card_main": "NINE-TAILED FOX",
        "title_card_sub": "ANCIENT CITADEL LEGENDS • WEST LAKE MYTHOLOGY",
        "archetype": "crimson_bride",
        "curio_mode": False,
        "summary": "Recorded in the Lĩnh Nam Chích Quái chronicles, a nine-tailed white fox spirit dwelled in a cavern beside West Lake for a millennium, taking human form to test scholars and villagers until the Dragon King flooded its lair.",
    },
    {
        "id": "orig012",
        "title_vi": "Cấm kỵ Đũa Cắm Đứng Giữa Bát Cơm và nghi thức Cơm Cúng Cháo Thí",
        "title_en": "Why Standing Chopsticks Upright in Rice Summons Hungry Ghosts",
        "title_card_main": "UPRIGHT CHOPSTICKS",
        "title_card_sub": "YIN-YANG CURIO SHOP • DINING TABOOS EXPLAINED",
        "archetype": "reapers",
        "curio_mode": True,
        "summary": "From childhood, every Asian household forbids sticking chopsticks vertically into a bowl of rice—because that exact offering belongs exclusively to the Last Meal placed before a coffin and wanders into the realm of Hungry Ghosts.",
    },
    {
        "id": "orig013",
        "title_vi": "Truyền thuyết Quỷ Đập Cửa Đêm Mưa và quy tắc hỏi 3 lần trước khi mở then cài",
        "title_en": "The Midnight Door Knocker: Why Ancients Always Asked Three Times Before Opening",
        "title_card_main": "THREE KNOCKS AT NIGHT",
        "title_card_sub": "VILLAGE NIGHT WATCH LORE • FORBIDDEN THRESHOLDS",
        "archetype": "than_trung",
        "curio_mode": False,
        "summary": "When three slow knocks echo on a wooden door during a midnight rainstorm and no footsteps are heard outside, village elders warn never to unlatch the bolt—because a living guest knocks urgently, while a wandering shade knocks in threes.",
    },
    {
        "id": "orig014",
        "title_vi": "Bí ẩn Chuông Gió Treo Đầu Giường và Sợi Chỉ Đỏ Cổ Tay trong Tiệm Tạp Hóa Âm Dương",
        "title_en": "The Red Wrist Thread and Why Wind Chimes Must Never Hang Above a Bed",
        "title_card_main": "BELLS AND RED THREAD",
        "title_card_sub": "YIN-YANG CURIO SHOP • TALISMAN LORE",
        "archetype": "curse_jar",
        "curio_mode": True,
        "summary": "Metallic wind chimes ring at the frequency of a soul-summoning bell used by ritual masters to guide lost spirits home, while a braided red thread around the wrist shields the pulse point from nocturnal yin energy.",
    },
    {
        "id": "orig015",
        "title_vi": "Truyền thuyết Phiên Chợ Âm Dương họp mỗi năm một lần vào đêm mùng 4 Tết",
        "title_en": "The Once-a-Year Yin-Yang Midnight Market Where the Living Meet the Departed",
        "title_card_main": "THE YIN-YANG MARKET",
        "title_card_sub": "FOURTH NIGHT OF LUNAR NEW YEAR • SACRED FOLKLORE",
        "archetype": "reapers",
        "curio_mode": False,
        "summary": "Once every year from midnight until dawn, a silent lantern-lit market gathers beside an ancient banyan tree where no one bargains, no voices are raised, and bowls of water test whether the coins paid belong to the living or the dead.",
    },
    {
        "id": "orig016",
        "title_vi": "Vì sao người xưa dùng Gương Đồng Bát Quái treo trước hiên nhà?",
        "title_en": "The Eight-Trigram Bronze Mirror: How Ancient Builders Deflected Dark Energy",
        "title_card_main": "THE BRONZE MIRROR",
        "title_card_sub": "YIN-YANG CURIO SHOP • ARCHITECTURAL TALISMANS",
        "archetype": "curse_jar",
        "curio_mode": True,
        "summary": "Across centuries-old alleyways, octagonal bronze mirrors engraved with the Eight Trigrams hang above lintels facing sharp roof corners or T-junctions—acting as spiritual shields that bend and scatter sha-qi before it crosses the threshold.",
    },
    {
        "id": "orig017",
        "title_vi": "Truyền thuyết Hoa Bỉ Ngạn Đỏ bên bờ Hoàng Tuyền: Hoa nở không thấy lá, lá mọc không thấy hoa",
        "title_en": "The Crimson Spider Lily of the Underworld: A Flower That Never Meets Its Leaves",
        "title_card_main": "CRIMSON SPIDER LILY",
        "title_card_sub": "FLOWERS OF THE YELLOW SPRINGS • BI NGAN LORE",
        "archetype": "crimson_bride",
        "curio_mode": False,
        "summary": "Blooming in blood-red carpets along the path to the Underworld, the Red Spider Lily carries a tragic curse: its petals and leaves never exist at the same time, symbolizing souls separated across lifetimes of reincarnation.",
    },
    {
        "id": "orig018",
        "title_vi": "Cấm kỵ Nhặt Tiền Rơi Ở Ngã Tư Đường vào lúc chạng vạng tối",
        "title_en": "Why You Must Never Pick Up Coins Wrapped in Red Paper at a Crossroads",
        "title_card_main": "CROSSROADS OFFERING",
        "title_card_sub": "YIN-YANG CURIO SHOP • ROADSIDE TABOOS",
        "archetype": "curse_jar",
        "curio_mode": True,
        "summary": "In folk tradition, coins, hair, or jade trinkets wrapped in red envelopes and left at a four-way intersection at dusk are misfortune-transfer offerings—and picking them up willingly accepts the debt attached to them.",
    },
    {
        "id": "orig019",
        "title_vi": "Truyền thuyết Đò Đêm Qua Bến Sông Sương và người lái đò không có bóng dưới trăng",
        "title_en": "The Shadowless Ferryman Who Rows Across the Misty River at 3 AM",
        "title_card_main": "THE NIGHT FERRYMAN",
        "title_card_sub": "RIVER CROSSING LEGENDS • MIDNIGHT BOAT LORE",
        "archetype": "ox_horse",
        "curio_mode": False,
        "summary": "Travelers stranded at river piers after midnight tell of a wooden sampan gliding silently against the current without a splash—rowed by an old ferryman in a bamboo hat who casts no shadow beneath the crescent moon.",
    },
    {
        "id": "orig020",
        "title_vi": "Bí ẩn Chiếc Lược Gỗ Đào và cấm kỵ chải tóc trước gương lúc 12 giờ đêm",
        "title_en": "The Peach-Wood Comb and Why Ancients Forbade Combing Hair in a Mirror at Midnight",
        "title_card_main": "THE MIDNIGHT MIRROR",
        "title_card_sub": "YIN-YANG CURIO SHOP • REFLECTION TABOOS",
        "archetype": "painted_skin",
        "curio_mode": True,
        "summary": "When candle flames flicker at the stroke of midnight, combing hair before a silvered mirror was believed to part the veil between reflections—which is why brides and elders carried combs carved from lightning-struck peach wood.",
    },
    {
        "id": "orig021",
        "title_vi": "Truyền thuyết Búp Bê Kumanthong & Cấm kỵ Đồ Cổ Vô Chủ",
        "title_en": "The Forgotten Shrine Doll: Why Antique Collectors Fear Unclaimed Heirlooms",
        "title_card_main": "UNCLAIMED HEIRLOOMS",
        "title_card_sub": "SOUTHEAST ASIAN FOLKLORE • CURSED ANTIQUES",
        "archetype": "haunted_doll",
        "curio_mode": False,
        "summary": "When an ancient wooden figurine or porcelain doll is found sealed inside a hollow temple pillar or river jar, folklorists warn that breaking its cinnabar cord releases the vow bound within it centuries ago.",
    },
    {
        "id": "orig022",
        "title_vi": "Nghi thức Cải Táng Bốc Mộ Đêm Đông và ánh lửa Ma Trơi xanh biếc trên cánh đồng",
        "title_en": "The Midnight Exhumation Ritual and the Science Behind Ghostly Blue Graveyard Flames",
        "title_card_main": "THE SECOND BURIAL",
        "title_card_sub": "YIN-YANG CURIO SHOP • SACRED EXHUMATION RITES",
        "archetype": "than_trung",
        "curio_mode": True,
        "summary": "Three years after burial, Vietnamese families gather by torchlight before dawn to wash ancestral bones in fragrant five-spice water and transfer them into a golden terracotta casket—while pale blue phosphorescent flames dance across the damp field.",
    },
    {
        "id": "orig023",
        "title_vi": "Truyền thuyết Hắc Bạch Vô Thường: Vì sao một vị khóc thương, một vị mỉm cười?",
        "title_en": "Black and White Impermanence: Why One Reaper Weeps While the Other Smiles",
        "title_card_main": "THE TWO WARDENS",
        "title_card_sub": "UNDERWORLD MYTHOLOGY • XIE BI'AN AND FAN WUJIU",
        "archetype": "reapers",
        "curio_mode": False,
        "summary": "Before becoming the twin wardens of the Underworld, Xie Bi'an and Fan Wujiu were sworn brothers whose tragic loyalty under a stormy bridge earned them eternal office—one rewarding the virtuous with a smile, the other chains for the wicked.",
    },
    {
        "id": "orig024",
        "title_vi": "Bí ẩn Giường Kê Dưới Xà Ngang (Xà Đè Giường) và ác mộng Bóng Đè lúc nửa đêm",
        "title_en": "Why Ancient Carpenters Never Placed a Bed Beneath an Overhead Roof Beam",
        "title_card_main": "THE OVERHEAD BEAM",
        "title_card_sub": "YIN-YANG CURIO SHOP • SLEEP PARALYSIS FOLKLORE",
        "archetype": "than_trung",
        "curio_mode": True,
        "summary": "Traditional feng-shui and folk medicine both warn against sleeping directly under a heavy wooden ceiling beam—a layout said to compress airflow, trigger chest-crushing sleep paralysis, and invite nocturnal shadow terrors.",
    },
    {
        "id": "orig025",
        "title_vi": "Truyền thuyết Cây Đa Cổ Thụ đầu làng và tục chào hỏi khi đi qua gốc cây lúc nửa đêm",
        "title_en": "The Ancient Village Banyan Tree: Why Travelers Bow Before Passing Its Roots at Night",
        "title_card_main": "THE SACRED BANYAN",
        "title_card_sub": "VILLAGE GUARDIAN LORE • ANCIENT TREE SPIRITS",
        "archetype": "tree_spirit",
        "curio_mode": False,
        "summary": "At the entrance of every old Vietnamese village stands a centuries-old banyan tree hung with lime-pots and incense bowls—where night travelers tip their hats in silent respect before crossing its curtain of hanging aerial roots.",
    },
    {
        "id": "orig026",
        "title_vi": "Vì sao người xưa kiêng phơi quần áo qua đêm ngoài hiên vào tháng cô hồn?",
        "title_en": "Why Ancients Never Left Clothes Hanging Outside Under the Night Dew",
        "title_card_main": "CLOTHES IN THE DEW",
        "title_card_sub": "YIN-YANG CURIO SHOP • MIDNIGHT HOUSEHOLD TABOOS",
        "archetype": "pocong",
        "curio_mode": True,
        "summary": "Garments left swaying on bamboo poles after midnight resemble human silhouettes in the moonlight—a taboo ancients avoided both to keep wandering shades from borrowing human warmth and to prevent poisonous night insects from nesting in the fabric.",
    },
    {
        "id": "orig027",
        "title_vi": "Truyền thuyết Ngưu Đầu Mã Diện và tấm Gương Nghiệp Chướng (Nghiệt Kính Đài) nơi Điện Diêm Vương",
        "title_en": "The Mirror of Karma in the Ten Courts of the Underworld",
        "title_card_main": "MIRROR OF KARMA",
        "title_card_sub": "TEN COURTS OF YAMA • OX-HEAD AND HORSE-FACE",
        "archetype": "ox_horse",
        "curio_mode": False,
        "summary": "Escorted by the towering Ox-Head and Horse-Face guardians into the First Court of King Qinguang, every soul must stand before the towering Terrace of the Karmic Mirror—where no lie survives and every hidden deed replays in living light.",
    },
    {
        "id": "orig028",
        "title_vi": "Bí mật Đồng Xu Ngậm Miệng (Tiền Hàm Khẩu) và nắm gạo nếp trong tang lễ cổ truyền",
        "title_en": "The Mouth-Coin Offering: Why Ancients Placed Silver and Glutinous Rice with the Departed",
        "title_card_main": "THE FERRYMAN'S COIN",
        "title_card_sub": "YIN-YANG CURIO SHOP • ANCIENT PASSAGE RITES",
        "archetype": "curse_jar",
        "curio_mode": True,
        "summary": "Across both Eastern and Mediterranean antiquity, mourners placed a silver coin and three pinches of grain with the departed—not out of superstition, but as passage fare for the Underworld ferryman and sustenance along the dark road.",
    },
    {
        "id": "orig029",
        "title_vi": "Truyền thuyết Tiếng Gọi Tên Đêm Khuya nơi rừng vắng: Tuyệt đối không được thưa 'Ơi!'",
        "title_en": "Why You Must Never Answer 'Yes' When Something Calls Your Name in the Dark",
        "title_card_main": "THE VOICE IN THE DARK",
        "title_card_sub": "FORBIDDEN MIDNIGHT TABOOS • SOUL-CALLING LORE",
        "archetype": "funeral_butterfly",
        "curio_mode": False,
        "summary": "In Vietnamese folk belief, every living person carries three spiritual flames on their head and shoulders—and turning your head or answering 'Yes!' to a disembodied voice calling your name at 3 AM extinguishes the guardian flame on your shoulder.",
    },
    {
        "id": "orig030",
        "title_vi": "Bí ẩn Tiếng Gõ Mõ Đêm Khuya và Cấm Kỵ Huýt Sáo Trong Nhà sau 11 giờ đêm",
        "title_en": "Why Whistling Indoors After Midnight Was Forbidden Across Ancient Asia",
        "title_card_main": "THE MIDNIGHT WHISTLE",
        "title_card_sub": "YIN-YANG CURIO SHOP • SOUND AND SPIRIT LORE",
        "archetype": "long_tongue",
        "curio_mode": True,
        "summary": "From Vietnam to Japan, elders strictly forbade children from whistling indoors after nightfall—believing that high-pitched notes pierced the quiet boundary between worlds and echoed the signal of night-prowling bandits and spirits.",
    },
]

try:
    from .folklore_topics_400 import COUNTRY_TOPICS_400 as COUNTRY_TOPICS
except ImportError:
    from folklore_topics_400 import COUNTRY_TOPICS_400 as COUNTRY_TOPICS


def get_topic(topic_id: str) -> Dict[str, Any]:
    for t in ORIGINAL_TOPICS:
        if t["id"] == topic_id:
            return t
    for c_list in COUNTRY_TOPICS.values():
        for t in c_list:
            if t["id"] == topic_id:
                return t
    return ORIGINAL_TOPICS[0]


def _fallback_script(topic: Dict[str, Any]) -> Dict[str, Any]:
    """Kịch bản 18 phân đoạn chuẩn (> 75s) dự phòng theo đúng ngôn ngữ bản địa (UK/EN, DE, KO, JA) khi offline hoặc hết quota."""
    curio = bool(topic.get("curio_mode"))
    lang = str(topic.get("lang") or "en").lower()
    title_en = topic["title_en"]
    summary = topic["summary"]

    if lang == "de":
        if curio:
            scenes = [
                ("curio_counter", f"{title_en} — Vergessene Geheimnisse aus dem alten Kuriokabinett.", []),
                ("curio_host_incense", "Willkommen zurück im Kuriokabinett, wo jedes Relikt auf diesen Holzregalen eine uralte Warnung unserer Vorfahren bewahrt.", ["uralte Warnung unserer Vorfahren"]),
                ("curio_host_staff", f"In alten Chroniken heißt es über {topic['title_card_main']}: Wer die nächtlichen Zeichen ignoriert, öffnet dem Unheil selbst die Tür.", ["nächtlichen Zeichen ignoriert"]),
                ("curio_grave_ritual", "In den abgelegenen Dörfern wussten die Alten, dass zwischen Mitternacht und drei Uhr morgens die Grenze zur Anderswelt hauchdünn wird.", ["Grenze zur Anderswelt"]),
                ("curio_host_altar", "In dieser stillen Stunde durfte kein unbedachtes Wort gesprochen und kein altes Hausgesetz gebrochen werden.", ["kein altes Hausgesetz gebrochen"]),
                ("curio_water_burial", "Alte Pfarrbücher berichten von Reisenden, die diese Warnung verlachten und im dichten Nebel von einem eisigen Schatten verfolgt wurden.", ["eisigen Schatten verfolgt"]),
                ("curio_host_urn", "Im Gebälk der alten Fachwerkhäuser zündete man ein stilles Licht an, um die Ruhe der Nacht zu prüfen.", ["Ruhe der Nacht zu prüfen"]),
                ("curio_host_incense", "Wenn die Kerzenflamme plötzlich ohne jeden Luftzug flackerte, wusste die Familie, dass etwas Unbekanntes vor der Schwelle stand.", ["vor der Schwelle stand"]),
                ("curio_grave_ritual", "Doch warum gaben unsere Großeltern diese strengen Regeln über Jahrhunderte hinweg an ihre Enkel weiter?", []),
                ("curio_host_staff", "Erstens diente jedes alte Tabu als geistiger Schutzschild, der Achtsamkeit, Ehrfurcht und Besonnenheit in der Dunkelheit lehrte.", ["geistiger Schutzschild"]),
                ("curio_water_burial", "Zweitens schützten viele nächtliche Verbote die Familie vor ganz realen Gefahren in Wald, Moor und dunklen Gassen.", ["realen Gefahren in Wald"]),
                ("curio_host_altar", "Drittens verband das Bewahren der alten Bräuche die Generationen und hielt das Haus in stürmischen Winternächten zusammen.", ["verband das Bewahren"]),
                ("curio_host_urn", "Solange der Herd warm gehalten, die Schwelle geachtet und ein gegebenes Wort nicht gebrochen wurde, konnte kein Schatten eintreten.", ["kein Schatten eintreten"]),
                ("curio_grave_ritual", "Noch heute flüstern Großmütter in stillen Dörfern genau diese Regel, bevor sie am Abend die schweren Holzläden schließen.", ["schweren Holzläden schließen"]),
                ("curio_water_burial", "Sie erinnern uns daran, dass alte Bräuche nicht aus blinder Furcht überdauern, sondern aus tiefem Respekt vor dem Unsichtbaren.", ["tiefem Respekt vor dem Unsichtbaren"]),
                ("curio_host_incense", "Bevor du heute Nacht dein Licht löschst, lausche einen Moment in die Stille vor deinem Fenster und denke an das Wissen der Alten.", ["Wissen der Alten"]),
                ("curio_host_staff", "Achte die stillen Stunden der Nacht, bewahre ein reines Herz, und die Dunkelheit wird friedlich an deiner Tür vorüberziehen.", ["friedlich an deiner Tür"]),
                ("curio_host_altar", "Hast du diese alte Warnung auch schon von deinen Großeltern gehört? Schreibe deine Geschichte, bevor die Kerze erlischt.", []),
            ]
        else:
            scenes_fk = [
                ("mourning_house", "In den stillen Tälern und dunklen Wäldern verriegelten die Menschen früher vor Mitternacht jede Tür.", ""),
                ("village_pier", f"Denn sobald der kalte Nebel vom Wasser aufsteigt, erwacht die uralte Sage von {topic['title_card_main']}.", ""),
                ("title_reveal", f"{title_en} — eine Überlieferung, die seit Jahrhunderten von Generation zu Generation geflüstert wird.", ""),
                ("memorial_altar", "Über Generationen hinweg ließen Familien eine kleine Öllampe brennen, wenn der Nachtwind durch die alten Bäume heulte.", ""),
                ("dialogue_pier", "Was immer du heute Nacht draußen hörst: Öffne niemals den Riegel und antworte keiner Stimme im Nebel!", "VILLAGE ELDER"),
                ("dialogue_pier", "Großvater, ich habe gerade eine dunkle Gestalt regungslos am Hoftor im Regen stehen sehen!", "YOUNGER BROTHER"),
                ("stilt_room", "Im Inneren des alten Holzhauses flackerte das Licht heftig, als drei langsame, schwere Schritte auf den nassen Steinen erklangen.", ""),
                ("room_closeup", "Durch den schmalen Spalt des Fensterladens starrten zwei glühende Augen lautlos unter dem tropfenden Dach hervor.", ""),
                ("shadow_interrogate", "Nach alten deutschen Sagenchroniken bricht dieses Wesen niemals Türen mit Gewalt auf — es wartet, bis ein Unvorsichtiger es einlädt.", ""),
                ("river_boat", "Alte Fährleute, die im Morgengrauen über das dunkle Wasser ruderten, schworen, seinen Schatten im Nebel gesehen zu haben.", ""),
                ("dialogue_pier", "Halte das Ruder fest und schau nur auf die Laterne am Bug — blicke niemals hinab in das schwarze Wasser!", "OLD FISHERMAN"),
                ("entity_reveal", "Aus dem wallenden Nebel erhob sich die dunkle Silhouette, beladen mit den Warnungen einer längst vergangenen Zeit.", ""),
                ("soul_cage", "Um das Dorf zu schützen, zeichneten die Alten Schutzzeichen über die Schwelle und legten kaltes Eisen unter das Gebälk.", ""),
                ("mourning_house", "Sie lehrten, dass die Gestalt nur jenen schaden konnte, die ihren Eid brachen oder die Ruhe der Nacht missachteten.", ""),
                ("memorial_altar", "Als die Familie schweigend zusammenrückte und das Herdfeuer hütete, legte sich der Sturm vor dem Haus wieder.", ""),
                ("city_storm", "Selbst heute, wo alte Dörfer modernen Straßen gewichen sind, berichten Zeugen in stürmischen Nächten von denselben Zeichen.", ""),
                ("stilt_room", "Ein plötzlicher Kältehauch, Schritte vor einer verschlossenen Tür und ein Flüstern, das der Mitternachtswind davonträgt.", ""),
                ("village_pier", "Wenn du also nach Mitternacht jemanden deinen Namen aus der Dunkelheit rufen hörst: Halte inne und dreh dich niemals um.", ""),
            ]
    elif lang == "ko":
        if curio:
            scenes = [
                ("curio_counter", f"{title_en} — 음양잡화점에 기록된 선조들의 오래된 금기 이야기입니다.", []),
                ("curio_host_incense", "오늘 밤도 음양잡화점에 오신 것을 환영합니다. 이 오래된 나무 선반 위의 물건들은 모두 잊혀진 경고를 담고 있습니다.", ["오래된 나무 선반"]),
                ("curio_host_staff", f"옛 문헌과 구전 설화에 따르면 {topic['title_card_main']}에는 밤의 경계를 지키는 깊은 비밀이 숨겨져 있습니다.", ["밤의 경계를 지키는"]),
                ("curio_grave_ritual", "예로부터 우리 선조들은 밤 열한 시부터 새벽 세 시까지를 음기가 가장 깊어지는 시간으로 여겼습니다.", ["음기가 가장 깊어지는"]),
                ("curio_host_altar", "모두가 잠든 이 고요한 시간에는 산 자의 집과 저승길 사이의 경계가 종이 한 장처럼 얇아진다고 믿었습니다.", ["산 자의 집과 저승길"]),
                ("curio_water_burial", "오래된 야담집에는 이 금기를 가볍게 여기고 어겼다가 밤길에서 서늘한 기운을 마주한 사람들의 기록이 전해집니다.", ["서늘한 기운을 마주한"]),
                ("curio_host_urn", "집안 어른들은 밤마다 향불과 등잔불의 흔들림을 보며 집 안팎의 기운이 평온한지 살폈습니다.", ["등잔불의 흔들림"]),
                ("curio_host_incense", "바람 한 점 없는 방 안에서 갑자기 불꽃이 크게 흔들리면 문밖에 초대받지 않은 손님이 멈춰 섰다는 신호였습니다.", ["초대받지 않은 손님"]),
                ("curio_grave_ritual", "그렇다면 우리 조상들은 왜 단순한 미신이라 넘기지 않고 이 엄격한 규칙을 대대로 물려주었을까요?", []),
                ("curio_host_staff", "첫째, 옛 금기는 어둠 속에서마음을 다잡고 생명을 존중하게 만드는 심리적 방패 역할을 했습니다.", ["심리적 방패 역할"]),
                ("curio_water_burial", "둘째, 밤 시간의 금기들은 야생 짐승이나 화재, 밤길의 위험으로부터 가족을 지키는 실질적인 지혜였습니다.", ["가족을 지키는 실질적인 지혜"]),
                ("curio_host_altar", "셋째, 절기와 의식을 함께 지키는 과정이 가족과 마을 공동체를 하나로 묶어 주었습니다.", ["공동체를 하나로"]),
                ("curio_host_urn", "집안의 문턱을 깨끗이 하고 약속과 예의를 지키는 집에는 그 어떤 어두운 그림자도 발을 들일 수 없었습니다.", ["어두운 그림자도"]),
                ("curio_grave_ritual", "지금도 조용한 시골 마을에서는 할머니들이 나무 문고리를 잠그며 손주들에게 이 이야기를 들려주곤 합니다.", ["나무 문고리를 잠그며"]),
                ("curio_water_burial", "수백 년을 이어온 전통은 맹목적인 두려움이 아니라 보이지 않는 세계에 대한 깊은 경외심에서 비롯된 것입니다.", ["보이지 않는 세계"]),
                ("curio_host_incense", "오늘 밤 불을 끄기 전, 창밖의 고요한 밤공기에 귀를 기울이며 옛 어른들의 지혜를 한 번쯤 떠올려 보시기 바랍니다.", ["옛 어른들의 지혜"]),
                ("curio_host_staff", "밤의 고요함을 존중하고 바른 마음을 지킨다면 어둠은 언제나 당신의 문 앞을 조용히 지나갈 것입니다.", ["바른 마음을 지킨다면"]),
                ("curio_host_altar", "여러분도 어릴 적 할머니께 이 금기에 대해 들어본 적이 있나요? 향불이 다 타기 전에 여러분의 이야기를 남겨 주세요.", []),
            ]
        else:
            scenes_fk = [
                ("mourning_house", "깊은 산골 마을이 어둠에 잠기면 옛 어른들은 자정이 되기 전에 반드시 대문 빗장을 걸어 잠갔습니다.", ""),
                ("village_pier", f"강가에서 차가운 밤안개가 피어오를 때면 {topic['title_card_main']}의 오래된 전설이 어둠 속에서 깨어나기 때문입니다.", ""),
                ("title_reveal", f"{title_en} — 수백 년 동안 입에서 입으로 전해 내려온 한국의 기이한 밤 이야기입니다.", ""),
                ("memorial_altar", "거센 밤바람이 대나무 숲을 흔드는 날이면 가족들은 마루 끝에 작은 등불을 켜 두고 밤을 지새웠습니다.", ""),
                ("dialogue_pier", "오늘 밤 문밖에서 무슨 소리가 들리더라도 절대 빗장을 열지 말고, 한 번 부르는 소리에 대답하지 마라!", "VILLAGE ELDER"),
                ("dialogue_pier", "할아버지, 방금 빗속 대문 옆에 검은 그림자가 미동도 없이 서 있는 걸 봤어요!", "YOUNGER BROTHER"),
                ("stilt_room", "오래된 한옥 방안의 등잔불이 거세게 흔들리더니, 젖은 돌계단 위로 무거운 발자국 소리 세 번이 울려 퍼졌습니다.", ""),
                ("room_closeup", "창호지 문틈 너머로 처마 밑 어둠 속에서 붉게 빛나는 두 눈이 조용히 안을 들여다보고 있었습니다.", ""),
                ("shadow_interrogate", "옛 기록에 따르면 이 존재는 스스로 문을 부수고 들어오지 못하며, 사람이 스스로 문을 열어주기를 기다린다고 합니다.", ""),
                ("river_boat", "새벽안개를 헤치며 나룻배를 젓던 늙은 사공들도 검은 물결 위로 스쳐 가는 그 그림자를 보았다고 증언했습니다.", ""),
                ("dialogue_pier", "노를 단단히 잡고 뱃머리의 등불만 바라보게. 절대 검은 물속을 내려다보면 안 돼!", "OLD FISHERMAN"),
                ("entity_reveal", "자욱한 안개 속에서 솟아오른 거대한 검은 실루엣은 잊혀진 시대의 한과 엄중한 경고를 품고 있었습니다.", ""),
                ("soul_cage", "마을을 지키기 위해 옛 스님들과 어른들은 붉은 경면주사로 부적을 써서 대문과 서낭당을 봉인했습니다.", ""),
                ("mourning_house", "맹세를 어기거나 망자를 모욕하지 않고 바른 마음으로 살아가는 이에게는 그 어떤 원혼도 해를 끼치지 못했습니다.", ""),
                ("memorial_altar", "가족들이 경건한 마음으로 향을 피우고 문턱 앞에 맑은 정화수 한 그릇을 올리자 밤공기가 다시 차분해졌습니다.", ""),
                ("city_storm", "초가집과 한옥이 현대적인 도시의 골목길로 바뀐 지금도 비바람 치는 밤이면 똑같은 목격담이 이어집니다.", ""),
                ("stilt_room", "갑자기 서늘해지는 공기, 잠긴 문밖을 서성이는 발소리, 그리고 자정의 바람을 타고 들려오는 나지막한 속삭임.", ""),
                ("village_pier", "그러니 깊은 밤 어둠 속에서 누군가 당신의 이름을 부르더라도, 잠시 숨을 고르고 절대 뒤를 돌아보지 마십시오.", ""),
            ]
    elif lang == "ja":
        if curio:
            scenes = [
                ("curio_counter", f"{title_en}——陰陽雑貨店に眠る、古来より伝わる禁忌の記録です。", []),
                ("curio_host_incense", "今夜も陰陽雑貨店へようこそ。この古い木の棚に並ぶ品々には、すべて先人たちが残した戒めが宿っています。", ["先人たちが残した戒め"]),
                ("curio_host_staff", f"古い文献や 민間の伝承において、{topic['title_card_main']}には夜と昼の境界を守る深い意味が記されています。", ["夜と昼の境界を守る"]),
                ("curio_grave_ritual", "かつて日本の村々では、夜の十一時から丑三つ時にかけて、陰の気が最も深まると恐れられていました。", ["丑三つ時にかけて"]),
                ("curio_host_altar", "誰もが寝静まるこの時間帯には、現世と常世を隔てる境界が障子紙のように薄くなると信じられていたのです。", ["現世と常世を隔てる"]),
                ("curio_water_burial", "江戸や明治の随筆には、この禁忌を軽んじて破った者が、夜道で説明のつかない寒気に見舞われたと記されています。", ["説明のつかない寒気"]),
                ("curio_host_urn", "古い屋敷では、仏壇に灯した線香の煙の立ち方を見て、夜の空気に異変がないかを静かに確かめました。", ["線香の煙の立ち方"]),
                ("curio_host_incense", "風もないのに煙が急に渦を巻いたなら、それは敷居の外に招かれざる客が立ち止まっている合図とされました。", ["招かれざる客"]),
                ("curio_grave_ritual", "ではなぜ、私たちの祖先はこれを単なる迷信として捨て去らず、何百年もの間、子や孫へと語り継いだのでしょうか。", []),
                ("curio_host_staff", "第一に、古来の禁忌は暗闇の中で心を律し、死者や自然への畏敬を忘れないための心の盾でありました。", ["死者や自然への畏敬"]),
                ("curio_water_burial", "第二に、夜の戒めの多くは、火の元の不始末や夜の獣、足元の危険から家族を守る実践的な生活の知恵でした。", ["実践的な生活の知恵"]),
                ("curio_host_altar", "第三に、節目の作法を共に守ることが、家族や村の絆を結び、先祖を敬う心を繋いできたのです。", ["家族や村の絆を結び"]),
                ("curio_host_urn", "囲炉裏の火を守り、敷居を清め、人との約束を違えぬ家には、いかなる影も入り込むことはできませんでした。", ["いかなる影も入り込む"]),
                ("curio_grave_ritual", "今でも静かな田舎町では、雨戸を閉める前に祖母が孫へとこの同じ言い伝えを静かに語り聞かせています。", ["雨戸を閉める前に"]),
                ("curio_water_burial", "幾世代も受け継がれてきた作法は、単なる恐怖ではなく、目に見えぬ世界への深い敬意から生まれたものです。", ["目に見えぬ世界への深い敬意"]),
                ("curio_host_incense", "今夜、明かりを消す前に、窓の外の静寂に少しだけ耳を澄ませ、古人の知恵を思い出してみてください。", ["古人の知恵を思い出して"]),
                ("curio_host_staff", "夜の静けさを敬い、真っ直ぐな心を保っていれば、闇はいつもあなたの戸口を静かに通り過ぎていくでしょう。", ["真っ直ぐな心を保って"]),
                ("curio_host_altar", "あなたの故郷にも、昔から伝わる夜の禁忌はありますか？線香の火が消える前に、ぜひ物語を聞かせてください。", []),
            ]
        else:
            scenes_fk = [
                ("mourning_house", "かつて深い山あいの村々では、夜が更ける前に必ず重い木の雨戸を閉ざす習わしがありました。", ""),
                ("village_pier", f"川面から冷たい夜霧が立ち昇る刻限になると、{topic['title_card_main']}の古い伝承が闇の中で目を覚ますからです。", ""),
                ("title_reveal", f"{title_en}——幾世代にもわたり、人々の間でひそやかに語り継がれてきた怪異の物語です。", ""),
                ("memorial_altar", "夜風が竹林を揺らす晩には、家の者は仏壇の傍らに小さな行灯を灯し、静かに夜を守りました。", ""),
                ("dialogue_pier", "今夜、外でどんな声が聞こえても決して戸を開けてはならぬ。一度だけ名を呼ばれても返事をするでないぞ！", "VILLAGE ELDER"),
                ("dialogue_pier", "おじいさん、今、雨の門のすぐ横に黒い影がじっと立っているのが見えたよ！", "YOUNGER BROTHER"),
                ("stilt_room", "古い日本家屋の座敷で行灯の火が激しく揺らぎ、濡れた石畳の上に重く遅い足音が三度響きました。", ""),
                ("room_closeup", "雨戸のわずかな隙間から、滴る軒下の暗闇の中で赤く光る二つの目がじっとこちらを見つめていました。", ""),
                ("shadow_interrogate", "古い怪談集によれば、その怪異は力で戸を破ることはせず、人が自ら招き入れてしまう隙を待っているといいます。", ""),
                ("river_boat", "夜明け前の霧の中を漕ぎ出す老船頭たちも、黒い水面に映るその異様な影を見たと語り残しています。", ""),
                ("dialogue_pier", "櫂をしっかり握り、舟先の提灯だけを見つめろ。決して暗い水面を覗き込んではならん！", "OLD FISHERMAN"),
                ("entity_reveal", "渦巻く霧の中から立ち上がった巨大な黒い影は、忘れ去られた時代の哀しみと戒めを背負っていました。", ""),
                ("soul_cage", "村を厄災から守るため、古の高僧や長老たちは朱の護符を記し、辻や村境に結界を張りました。", ""),
                ("mourning_house", "誓いを破らず、死者を敬い、清らかな心で暮らす者には、いかなる怪異も手出しはできないと教えられています。", ""),
                ("memorial_altar", "家族が静かに手を合わせ、香を焚いて敷居に清めの塩と水を供えると、夜の空気は再び穏やかさを取り戻しました。", ""),
                ("city_storm", "古い木造の村が現代の街並みへと変わった今でも、嵐の夜には同じような体験談が後を絶ちません。", ""),
                ("stilt_room", "不意に下がる室温、閉ざされた扉の外を歩く足音、そして深夜の風に乗って届くかすかな囁き声。", ""),
                ("village_pier", "もし真夜中の暗闇から誰かに名前を呼ばれても、三つ数えるまで立ち止まり、決して後ろを振り返らないでください。", ""),
            ]
    else:
        if curio:
            scenes = [
                ("curio_counter", f"{title_en}: Ancient Secrets from the Yin-Yang Curio Shop.", []),
                ("curio_host_incense", "Welcome back to the Yin-Yang Curio Shop, where every relic on these wooden shelves holds a forgotten warning from our ancestors.", ["forgotten warning from our ancestors"]),
                ("curio_host_staff", summary, ["ancient ritual", "midnight"]),
                ("curio_grave_ritual", "In ancient villages, elders observed that the hours between eleven at night and three in the morning mark the deepest tide of Yin energy.", ["deepest tide of Yin energy"]),
                ("curio_host_altar", "During this silent window, the boundary separating the hearth of the living from the wandering road of the departed grows paper-thin.", ["boundary separating the hearth"]),
                ("curio_water_burial", "Chronicles recorded by rural scholars describe how travelers who ignored these ancestral warnings felt an unexplained chill follow them across the river pier.", ["unexplained chill follow them"]),
                ("curio_host_urn", "Inside the family ancestral hall, three sticks of sandalwood incense were lit not merely for prayer, but to measure the stillness of the night air.", ["measure the stillness"]),
                ("curio_host_incense", "If the rising smoke suddenly twisted into a spiral without a breeze, the household knew an uninvited guest had paused outside the threshold.", ["uninvited guest had paused"]),
                ("curio_grave_ritual", "Wait—why did our ancestors pass down such strict rules instead of dismissing them as mere village tales?", []),
                ("curio_host_staff", "First, every ancient taboo served as a psychological shield, teaching vigilance, respect for the dead, and calm discipline in the dark.", ["psychological shield"]),
                ("curio_water_burial", "Second, many midnight prohibitions protected families from real nocturnal hazards—from venomous creatures in the damp grass to carbon monoxide and night bandits.", ["real nocturnal hazards"]),
                ("curio_host_altar", "Third, honoring the rituals of remembrance bound generations together, ensuring no ancestor was ever left forgotten in the cold mist.", ["bound generations together"]),
                ("curio_host_urn", "When a family kept their hearth warm, their threshold swept clean, and their promises unbroken, no shadow could cross their doorway.", ["no shadow could cross"]),
                ("curio_grave_ritual", "Even today, in quiet countryside lanes, grandmothers still whisper this exact rule to their grandchildren before bolting the wooden shutters.", ["whisper this exact rule"]),
                ("curio_water_burial", "They remind us that some traditions endure for a thousand years not out of blind fear, but out of deep reverence for the unseen world.", ["deep reverence for the unseen"]),
                ("curio_host_incense", "Before you extinguish your lamp tonight, listen closely to the stillness outside your window and remember the wisdom of the ancients.", ["wisdom of the ancients"]),
                ("curio_host_staff", "Respect the quiet hours of the night, keep your heart upright, and the shadows will always pass harmlessly by your door.", ["keep your heart upright"]),
                ("curio_host_altar", "Have you ever heard your elders warn about this taboo in your hometown? Leave your story before the incense burns down.", ["Leave your story"]),
            ]
        else:
            scenes_fk = [
                ("mourning_house", "In the quiet villages of the old countryside, elders always bolted their wooden doors before the third watch of the night.", ""),
                ("village_pier", f"Because when the cold mist rises from the water, the legend of {topic['title_card_main'].title()} awakens in the dark.", ""),
                ("title_reveal", summary, ""),
                ("memorial_altar", "For generations, families kept a dim oil lamp burning beside the hearth whenever the night wind howled through the trees.", ""),
                ("dialogue_pier", "Whatever you hear outside tonight, do not unlatch the door and never answer a voice that calls your name only once.", "VILLAGE ELDER"),
                ("dialogue_pier", "Grandfather, I just saw a shadow standing motionless beside the courtyard gate under the rain!", "YOUNGER BROTHER"),
                ("stilt_room", "Inside the old house, the oil lamp flickered violently as three slow, heavy footsteps echoed across the wet stones outside.", ""),
                ("room_closeup", "Through the narrow gap of the window shutter, two glowing red eyes stared silently out from beneath the dripping eaves.", ""),
                ("shadow_interrogate", "According to centuries-old folklore chronicles, this entity does not break down doors by force—it waits for a careless mortal to invite it in.", ""),
                ("river_boat", "Old river ferrymen who rowed along the misty waterways at dawn swore they saw its reflection gliding across the black water.", ""),
                ("dialogue_pier", "Hold the oar steady and look only at the lantern on our bow—do not look down into the ripples!", "OLD FISHERMAN"),
                ("entity_reveal", "Rising from the swirling fog, the dark silhouette towered above the reeds, carrying the sorrow and warnings of a forgotten era.", ""),
                ("soul_cage", "To protect the village, elders placed protective wards and sealed the crossroads before the new moon.", ""),
                ("mourning_house", "They taught that the entity could only harm those who broke their oaths, disrespected the dead, or walked alone with malice in their hearts.", ""),
                ("memorial_altar", "When the family gathered in silence and kept the threshold pure, the air outside grew calm again.", ""),
                ("city_storm", "Even as ancient villages gave way to modern streets and concrete alleys, witnesses still report the same eerie signs on stormy nights.", ""),
                ("stilt_room", "A sudden drop in temperature, the sound of footsteps pacing outside a locked door, and a whisper carried on the midnight wind.", ""),
                ("village_pier", "So if you ever hear someone calling your name from the darkness after midnight, pause, count to three, and never look back.", ""),
            ]

    if curio:
        segs = []
        for i, (sc, txt, hls) in enumerate(scenes):
            segs.append({
                "i": i,
                "vi": topic["title_vi"],
                "text": txt,
                "speaker": "",
                "highlights": hls,
                "plaque": i in (8, 17),
                "scene": sc,
            })
        return {
            "title": title_en,
            "archetype": topic.get("archetype") or "haunted_doll",
            "curio_mode": True,
            "segments": segs,
        }

    segs_fk = []
    for i, (sc, txt, spk) in enumerate(scenes_fk):
        segs_fk.append({
            "i": i,
            "vi": topic["title_vi"],
            "text": txt,
            "speaker": spk,
            "scene": sc,
        })
    return {
        "title": title_en,
        "archetype": topic.get("archetype") or "haunted_doll",
        "curio_mode": False,
        "title_window": [5.5, 9.5],
        "title_card_main": topic["title_card_main"],
        "title_card_sub": topic["title_card_sub"],
        "segments": segs_fk,
    }


def generate_original_script(topic: Dict[str, Any], lang: str = "en") -> Dict[str, Any]:
    """Dùng Gemini tự nghiên cứu chuyên sâu chủ đề và viết kịch bản 18–22 phân đoạn (đảm bảo thời lượng > 60s, khoảng 75s–100s)."""
    lang_name = faithful_remake.LANG_NAMES.get(lang, "English")
    curio = bool(topic.get("curio_mode"))

    if curio:
        prompt = (
            f"You are the master storyteller of 'The Yin-Yang Curio Shop' (Tiệm Tạp Hóa Âm Dương), writing a deep, gripping "
            f"long-form animated video script in {lang_name} that MUST last 75 to 95 seconds (> 60 seconds total).\n"
            f"Topic (Vietnamese): {topic['title_vi']}\n"
            f"Topic (English): {topic['title_en']}\n"
            f"Core Lore Summary: {topic['summary']}\n\n"
            "Write EXACTLY 18 to 20 segments following this 4-act structure:\n"
            "- Segment 0: Hook title on the shopkeeper's scroll (`scene: \"curio_counter\"`, 12–18 words).\n"
            "- Segments 1–5: The ancient taboo / ritual in detail, historical & folklore origins (18–28 words per segment).\n"
            "- Segments 6–12: Specific eerie scenarios, signs, and stories of what happens when the rule is broken (18–28 words per segment).\n"
            "- Segments 13–17: How the ancients resolved/warded it off, hidden practical wisdom, and closing moral question (18–28 words per segment).\n\n"
            "Return strict JSON:\n"
            "{\n"
            '  "title": "<Compelling hook title, <= 80 chars>",\n'
            '  "segments": [\n'
            "    {\n"
            '      "i": 0,\n'
            '      "text": "<18-28 word atmospheric narration in target language>",\n'
            '      "highlights": ["<exact 3-7 word substring of text to highlight in crimson>"],\n'
            '      "plaque": false,\n'
            '      "scene": "<curio_counter | curio_host_incense | curio_host_staff | curio_grave_ritual | curio_water_burial | curio_host_altar | curio_host_urn>"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "Rules:\n"
            "1. Total word count across all segments MUST be 340 to 440 words so TTS narration lasts > 70 seconds.\n"
            "2. Segment 0 MUST use `scene: \"curio_counter\"`. Set `plaque: true` on 2 section-transition segments.\n"
            "3. Every non-plaque segment 1..N-1 MUST include 1 exact substring in `highlights`."
        )
    else:
        prompt = (
            f"You are a master folklore documentary narrator (style: @bachquytoanthu / @khuatmatkytruyen), writing a deep, atmospheric "
            f"2D dark-folklore video script in {lang_name} that MUST last 75 to 95 seconds (> 60 seconds total).\n"
            f"Topic (Vietnamese): {topic['title_vi']}\n"
            f"Topic (English): {topic['title_en']}\n"
            f"Core Lore Summary: {topic['summary']}\n\n"
            "Write EXACTLY 18 to 20 segments following this 4-act structure:\n"
            "- Segments 0–2: Chilling nocturnal hook & title reveal (`mourning_house`, `village_pier`, `title_reveal`).\n"
            "- Segments 3–7: Deep folklore origin, ancient chronicles, and warning signs (`memorial_altar`, `stilt_room`, `room_closeup`).\n"
            "- Segments 8–13: A tense midnight witness encounter including 2–3 spoken character dialogue lines (`speaker: \"VILLAGE ELDER\"`, `\"YOUNGER BROTHER\"`, `\"OLD MONK\"`, or `\"OLD FISHERMAN\"`) and entity appearance (`dialogue_pier`, `river_boat`, `shadow_interrogate`, `entity_reveal`).\n"
            "- Segments 14–18: Ancient ritual protection/resolution and final midnight warning (`soul_cage`, `memorial_altar`, `city_storm`, `mourning_house`).\n\n"
            "Return strict JSON:\n"
            "{\n"
            '  "title": "<Compelling hook title, <= 80 chars>",\n'
            '  "segments": [\n'
            "    {\n"
            '      "i": 0,\n'
            '      "text": "<18-28 word atmospheric narration or character dialogue>",\n'
            '      "speaker": "<empty string for narrator, or ALL-CAPS role like VILLAGE ELDER / OLD MONK for dialogue>",\n'
            '      "scene": "<mourning_house | memorial_altar | shadow_interrogate | soul_cage | title_reveal | dialogue_pier | river_boat | village_pier | entity_reveal | entity_attack | stilt_room | room_closeup | city_storm>"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "Rules:\n"
            "1. Total word count across all segments MUST be 340 to 440 words so TTS narration lasts > 70 seconds.\n"
            "2. Include 2 or 3 character dialogue lines (`speaker` non-empty) so the secondary voice actor brings the story to life."
        )

    try:
        data = gemini.generate_json(prompt, timeout=180, rounds=2)
        raw_segs = data.get("segments") or []
        if len(raw_segs) < 14:
            return _fallback_script(topic)
        segments: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw_segs):
            if not isinstance(item, dict):
                continue
            txt = str(item.get("text") or "").strip()
            if not txt:
                continue
            sc = str(item.get("scene") or "").strip()
            if curio:
                if idx == 0 or not sc.startswith("curio_"):
                    sc = "curio_counter" if idx == 0 else "curio_host_incense"
                segments.append({
                    "i": len(segments),
                    "vi": topic["title_vi"],
                    "text": txt,
                    "speaker": "",
                    "highlights": [str(x).strip() for x in (item.get("highlights") or []) if str(x).strip()],
                    "plaque": bool(item.get("plaque")) and idx > 0,
                    "scene": sc,
                })
            else:
                segments.append({
                    "i": len(segments),
                    "vi": topic["title_vi"],
                    "text": txt,
                    "speaker": str(item.get("speaker") or "").strip().upper(),
                    "scene": sc or "mourning_house",
                })
        if len(segments) < 14:
            return _fallback_script(topic)
        if curio:
            return {
                "title": str(data.get("title") or topic["title_en"]).strip()[:90],
                "archetype": topic.get("archetype") or "haunted_doll",
                "curio_mode": True,
                "lang": lang,
                "segments": segments,
            }
        return {
            "title": str(data.get("title") or topic["title_en"]).strip()[:90],
            "archetype": topic.get("archetype") or "haunted_doll",
            "curio_mode": False,
            "lang": lang,
            "title_window": [5.5, 9.5],
            "title_card_main": topic["title_card_main"],
            "title_card_sub": topic["title_card_sub"],
            "segments": segments,
        }
    except Exception:
        fb = _fallback_script(topic)
        fb["lang"] = lang
        return fb


def build_original_folklore_video(
    topic_id: str,
    out_mp4: Path,
    work: Path,
    lang: str = "en",
) -> Dict[str, Any]:
    """Tự nghiên cứu chủ đề, viết kịch bản > 60s, lồng tiếng đa giọng và xuất video 2D hoàn chỉnh."""
    topic = get_topic(topic_id)
    work.mkdir(parents=True, exist_ok=True)
    script_cache = work / f"orig_script_{topic_id}_{lang}.json"
    if script_cache.is_file():
        script = json.loads(script_cache.read_text(encoding="utf-8"))
        script["lang"] = lang
    else:
        script = generate_original_script(topic, lang=lang)
        script["lang"] = lang
        script_cache.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

    tts_dir = work / "tts_orig"
    tts_dir.mkdir(parents=True, exist_ok=True)
    segments = script["segments"]

    async def _gen_all_tts():
        sem = asyncio.Semaphore(4)
        tasks = []
        for s in segments:
            mp3 = tts_dir / f"seg_{s['i']:03d}.mp3"
            if not (mp3.is_file() and mp3.stat().st_size > 200):
                tasks.append(faithful_remake._tts_one(s["i"], s["text"], s.get("speaker", ""), lang, mp3, sem))
        if tasks:
            await asyncio.gather(*tasks)

    asyncio.run(_gen_all_tts())

    sr = 24000
    pcm_clips: List[np.ndarray] = []
    cursor_t = 0.35
    for s in segments:
        mp3 = tts_dir / f"seg_{s['i']:03d}.mp3"
        pcm = np.zeros(int(sr * 3.5), dtype=np.float32)
        if mp3.is_file():
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(mp3), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                capture_output=True,
                check=False,
            ).stdout
            arr = np.frombuffer(raw, dtype=np.float32)
            if arr.size > 0:
                non_silent = np.where(np.abs(arr) > 0.008)[0]
                if non_silent.size > 10:
                    arr = arr[max(0, int(non_silent[0]) - 500) : min(arr.size, int(non_silent[-1]) + 800)]
                pcm = arr
        dur_s = max(3.6, pcm.size / sr + 0.55)
        s["start"] = round(cursor_t, 3)
        s["end"] = round(cursor_t + dur_s - 0.14, 3)
        cursor_t += dur_s
        pcm_clips.append(pcm)

    # Đảm bảo video luôn > 65s (nếu tổng giọng ngắn hơn 65s thì giãn nhịp nghỉ tự nhiên giữa các phân đoạn)
    if cursor_t < 66.0 and len(segments) > 1:
        extra_per_seg = (68.0 - cursor_t) / len(segments)
        cursor_t = 0.35
        for s, pcm in zip(segments, pcm_clips):
            dur_s = max(3.6, pcm.size / sr + 0.55) + extra_per_seg
            s["start"] = round(cursor_t, 3)
            s["end"] = round(cursor_t + dur_s - 0.14, 3)
            cursor_t += dur_s

    if not script.get("curio_mode") and len(segments) >= 3:
        script["title_window"] = [float(segments[1]["start"]) + 0.2, float(segments[2]["end"]) - 0.2]

    total_dur = round(cursor_t + 0.8, 2)
    script["duration"] = total_dur
    script_cache.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

    total_samples = int(total_dur * sr) + sr
    voice_track = np.zeros(total_samples, dtype=np.float32)
    for s, pcm in zip(segments, pcm_clips):
        pos = int(float(s["start"]) * sr)
        end_pos = min(total_samples, pos + pcm.size)
        if end_pos > pos:
            voice_track[pos:end_pos] += pcm[: end_pos - pos]

    peak = float(np.max(np.abs(voice_track))) if voice_track.size else 0.0
    if peak > 0.01:
        voice_track = voice_track / peak * 0.88

    # Tạo âm nền Dark Folklore (tiếng mưa đêm rả rích + drone trầm 55Hz/82.4Hz + tiếng chuông đồng tại điểm chuyển hồi)
    rng = np.random.default_rng(42)
    white = rng.standard_normal(total_samples).astype(np.float32)
    kernel = np.ones(18, dtype=np.float32) / 18.0
    rain_bed = np.convolve(white, kernel, mode="same") * 0.016

    t_arr = np.arange(total_samples, dtype=np.float32) / sr
    drone = (
        0.025 * np.sin(2 * np.pi * 55.0 * t_arr)
        + 0.015 * np.sin(2 * np.pi * 82.4 * t_arr)
        + 0.010 * np.sin(2 * np.pi * 110.0 * t_arr) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.20 * t_arr))
    ).astype(np.float32)

    # Tiếng chuông chùa ngân nhẹ ở đầu video và mỗi 22 giây
    chime = np.zeros(total_samples, dtype=np.float32)
    for bell_t in np.arange(0.5, total_dur - 3.0, 22.0):
        b_idx = int(bell_t * sr)
        b_len = min(int(3.5 * sr), total_samples - b_idx)
        if b_len > 0:
            bt = np.arange(b_len, dtype=np.float32) / sr
            bell_wave = np.exp(-bt * 1.4) * (0.032 * np.sin(2 * np.pi * 432.0 * bt) + 0.016 * np.sin(2 * np.pi * 864.0 * bt))
            chime[b_idx : b_idx + b_len] += bell_wave.astype(np.float32)

    mixed = np.clip(voice_track + rain_bed + drone + chime, -0.98, 0.98)[: int(total_dur * sr)]
    audio_path = work / "orig_audio.m4a"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "f32le", "-ac", "1", "-ar", str(sr), "-i", "-",
            "-c:a", "aac", "-b:a", "160k", str(audio_path),
        ],
        input=mixed.tobytes(),
        check=True,
    )

    faithful_remake.render_faithful_video(None, script, audio_path, out_mp4, work)
    return script
