import os
import re
import sys
import time
import asyncio
import json
import subprocess
from pathlib import Path
from typing import Callable, Optional, Dict, Any
from urllib.parse import urlparse
from playwright.async_api import async_playwright

try:
    from bkt_web.db_utils import connect_db
    from bkt_web.security import SecretStore
    from bkt_web import profile_factory, vpn_manager
except ImportError:
    from db_utils import connect_db
    from security import SecretStore
    import profile_factory
    import vpn_manager

# Ngôn ngữ giao diện khai báo theo quốc gia của kênh. Một tài khoản Đức mở
# TikTok bằng locale en-US là mâu thuẫn với múi giờ và IP của chính nó.
COUNTRY_LOCALES = {
    "DE": "de-DE", "GB": "en-GB", "UK": "en-GB", "US": "en-US",
    "JP": "ja-JP", "KR": "ko-KR", "FR": "fr-FR", "BG": "bg-BG",
    "LU": "fr-LU", "VN": "vi-VN",
}


# Gợi ý thời lượng trên trang tải lên của TikTok Studio khi acc chỉ được đăng video 1 phút (vd "동영상 길이: 1분").
ONE_MINUTE_LIMIT = re.compile(r"(?:길이|length|duration|länge|dauer|長さ)\W{0,3}1\s*(?:분|min|分)", re.IGNORECASE)


def resolve_headless(explicit: Optional[bool] = None) -> bool:
    """Quyết định có chạy ẩn hay không.

    Mặc định luôn chạy ngầm (headless=True) trên macOS và Linux không có DISPLAY
    để không bật cửa sổ trình duyệt lên màn hình người dùng. Đặt
    TOKMATRIX_PUBLISH_HEADLESS=0 nếu muốn ép hiện hình để debug.
    """
    if explicit is not None:
        return explicit
    forced = os.environ.get("TOKMATRIX_PUBLISH_HEADLESS", "").strip().lower()
    if forced in {"1", "true", "yes"}:
        return True
    if forced in {"0", "false", "no"}:
        return False
    if sys.platform.startswith("linux"):
        # Không có DISPLAY thì mở hiện hình sẽ ném lỗi ngay khi khởi chạy.
        return not bool(os.environ.get("DISPLAY"))
    return True

_DEFAULT_GPM_CHROMIUM = str(
    Path.home() / "Library/Application Support/GPMLoginGlobal/Browsers/G-Chromium.app/Contents/MacOS/Google Chrome for Testing"
)
CHROME_EXEC_PATH = os.environ.get(
    "TOKMATRIX_CHROME_PATH",
    _DEFAULT_GPM_CHROMIUM
    if os.path.exists(_DEFAULT_GPM_CHROMIUM)
    else getattr(vpn_manager, "CHROME_EXEC_PATH", "/usr/bin/google-chrome"),
)
UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=creator_center"

POST_SUCCESS_MARKERS = (
    "uploaded successfully",
    "video has been uploaded",
    "video published",
    "đã đăng",
    "đang được xử lý",
    "being processed",
    # Japanese (ja-JP — xác nhận từ ảnh chụp post_03s_760_246: "✓ 動画が公開されました")
    "動画が公開されました",
    "動画を公開しました",
    "動画が投稿されました",
    "動画を投稿しました",
    # Korean (ko-KR)
    "동영상이 게시되었습니다",
    "동영상이 업로드되었습니다",
    "콘텐츠가 게시되었습니다",
    "동영상이 예약되었습니다",
    "예약되었습니다",
    "video scheduled",
    # German (de-DE)
    "video wurde veröffentlicht",
    "dein video wurde veröffentlicht",
    "erfolgreich hochgeladen",
    # French (fr-FR)
    "vidéo publiée",
    "vidéo a été publiée",
    # Spanish (es)
    "video publicado",
    "vídeo publicado",
)



def _post_is_confirmed(url: str, body_text: str = "") -> bool:
    """Chỉ nhận redirect TikTok Studio hoặc thông báo thành công rõ ràng.

    Rời ``/upload`` không đủ để kết luận: phiên hết hạn cũng có thể chuyển sang
    login/home. Task 68 đã xác nhận bằng cả redirect ``/tiktokstudio/content``
    và toast ``Video published``.
    """
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower().rstrip("/")
    trusted_tiktok = host == "tiktok.com" or host.endswith(".tiktok.com")
    if trusted_tiktok and (
        path.startswith("/tiktokstudio/content")
        or path.startswith("/creator-center/content")
    ):
        return True
    if not trusted_tiktok:
        return False
    text = (body_text or "").lower()
    return any(marker in text for marker in POST_SUCCESS_MARKERS)

# Công tắc khai báo nội dung AI trong phần "Hiển thị thêm" của TikTok Studio, theo các
# ngôn ngữ giao diện kênh có thể dùng (khớp COUNTRY_LOCALES).
AI_TOGGLE_LABELS = (
    "ai-generated content", "ai generated content", "ai-generated", "nội dung do ai tạo", "do ai tạo",
    "ki-generierte inhalte", "ki-generiert", "contenu généré par l'ia", "généré par l'ia",
    "ai生成コンテンツ", "ai によって生成", "ai 생성 콘텐츠", "ai로 생성",
)
SHOW_MORE_LABELS = ("show more", "more options", "hiển thị thêm", "xem thêm", "mehr anzeigen", "afficher plus", "もっと見る", "더보기", "더 보기")
AI_CONFIRM_LABELS = ("turn on", "bật", "einschalten", "activer", "オンにする", "켜기")


async def _enable_ai_label(page, log) -> None:
    """Bật "AI-generated content". Không tìm thấy công tắc thì ném lỗi — không đăng khi chưa khai báo."""
    await page.evaluate(
        r"""(labels) => {
            const els = Array.from(document.querySelectorAll('button, [role="button"], div, span'));
            const el = els.find(e => labels.includes((e.textContent || '').trim().toLowerCase()));
            if (el) el.click();
        }""",
        list(SHOW_MORE_LABELS),
    )
    await page.wait_for_timeout(1200)
    state = await page.evaluate(
        r"""(labels) => {
            const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const nodes = Array.from(document.querySelectorAll('span, div, label, p'))
                .filter(n => n.children.length <= 2 && labels.some(l => norm(n.textContent).startsWith(l)));
            for (const n of nodes) {
                let box = n;
                for (let i = 0; i < 6 && box; i++, box = box.parentElement) {
                    const sw = box.querySelector('[role="switch"], input[type="checkbox"], [class*="switch" i], [class*="Switch"]');
                    if (sw) {
                        const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true
                            || /checked|active|\bon\b/i.test(sw.className || '');
                        if (!on) sw.click();
                        return on ? 'already-on' : 'clicked';
                    }
                }
            }
            return 'not-found';
        }""",
        list(AI_TOGGLE_LABELS),
    )
    if state == "not-found":
        raise RuntimeError("Không tìm thấy công tắc 'AI-generated content' trên TikTok Studio — không đăng khi chưa khai báo nội dung AI")
    if state == "clicked":
        await page.wait_for_timeout(800)
        # Một số phiên bản hỏi xác nhận khi bật nhãn AI.
        await page.evaluate(
            r"""(labels) => {
                const btn = Array.from(document.querySelectorAll('button, [role="button"]'))
                    .find(b => labels.includes((b.textContent || '').trim().toLowerCase()));
                if (btn) btn.click();
            }""",
            list(AI_CONFIRM_LABELS),
        )
        await page.wait_for_timeout(600)
    log("🏷️ Đã bật nhãn 'AI-generated content' (nội dung do AI tạo)." if state == "clicked"
        else "🏷️ Nhãn 'AI-generated content' đã bật sẵn.", "info")

# Hộp thoại TikTok Studio bật lên sau khi chọn file (kiểm tra nội dung tự động, tính năng mới,
# bản nháp…) phủ lên cả trang: mọi cú click sau đó hết giờ chờ. Chỉ đóng TRƯỚC khi bấm Đăng,
# ưu tiên nút từ chối/để sau để không vô tình bật tính năng hay bỏ bản đang soạn.
MODAL_SELECTOR = '.TUXModal[role="dialog"], [role="dialog"].common-modal, [role="dialog"][aria-modal="true"]'
# Thứ tự quan trọng: nút từ chối/huỷ của mọi ngôn ngữ trước, nút xác nhận chung ("ok", "확인") sau cùng.
# Acc Nhật/Hàn (27/09) nhận hộp thoại "Bật kiểm tra nội dung tự động?" bằng tiếng của acc; trước đây chỉ
# có nhãn Anh/Việt/Đức nên rơi xuống phím Esc — TikTok không đóng hộp thoại này bằng Esc → click hết giờ.
MODAL_DISMISS_LABELS = (
    "not now", "cancel", "maybe later", "skip",
    "để sau", "không phải bây giờ", "hủy", "huỷ", "bỏ qua",
    "nicht jetzt", "abbrechen", "später",
    "キャンセル", "後で", "今はしない", "スキップ",
    "취소", "나중에", "지금은 안 함", "건너뛰기",
    "annuler", "plus tard", "pas maintenant", "cancelar", "más tarde", "ahora no",
    "got it", "đã hiểu", "verstanden", "了解", "알겠습니다",
    "close", "đóng", "schließen", "閉じる", "닫기", "fermer", "cerrar",
    "done", "ok", "확인",
)
# Nút phụ (từ chối) của hộp thoại TUX, không phụ thuộc ngôn ngữ — dùng khi không khớp nhãn nào.
MODAL_SECONDARY_BUTTON = 'button[class*="TUXButton--secondary"], button[class*="secondary" i]'


async def _click_labelled(scope, labels) -> Optional[str]:
    """Bấm nút đầu tiên có chữ đúng bằng một nhãn (không phân biệt hoa thường) và đang hiện."""
    for label in labels:
        buttons = scope.get_by_role("button", name=label, exact=False)
        try:
            count = await buttons.count()
        except Exception:
            count = 0
        for index in range(count):
            candidate = buttons.nth(index)
            try:
                name = ((await candidate.inner_text()) or "").strip().lower()
                if name == label and await candidate.is_visible():
                    await candidate.click(timeout=5000)
                    return name
            except Exception:
                continue
    return None


# Chữ Hàn/Nhật/Trung gõ từng phím vào trình soạn của TikTok bị rơi/đảo (27/09: mất "아킬레우스가",
# câu tiếng Nhật bị cụt, hashtag nhảy lên đầu). Đoạn CJK được chèn nguyên cụm (insert_text = một sự kiện
# nhập, không qua bộ gõ); chữ Latin/hashtag vẫn gõ từng phím như cũ để TikTok nhận hashtag.
_CJK = "ᄀ-ᇿ　-ヿ㄰-㆏㐀-鿿가-힯豈-﫿＀-￯"
_NON_ASCII_RUN = re.compile(r"[^\x00-\x7f]+(?:[ \t]*[^\x00-\x7f0-9.,!?%]+)*")


def caption_chunks(text: str):
    """[(cách nhập, đoạn)]: "insert" cho cụm non-ASCII/CJK/emoji, "type" cho ASCII thuần."""
    chunks, pos = [], 0
    text = (text or "").replace("\xa0", " ").replace("\ufe0f", "").replace("\u200d", "")
    for match in _NON_ASCII_RUN.finditer(text):
        if match.start() > pos:
            chunks.append(("type", text[pos:match.start()]))
        chunks.append(("insert", match.group(0)))
        pos = match.end()
    if pos < len(text):
        chunks.append(("type", text[pos:]))
    return chunks


async def _type_caption(page, text: str) -> None:
    for how, chunk in caption_chunks(text):
        if how == "insert":
            await page.keyboard.insert_text(chunk)
            await page.wait_for_timeout(160)
        else:
            await page.keyboard.type(chunk, delay=35)
            if "#" in chunk:
                await page.wait_for_timeout(90)


async def _click_first_visible(locator, description: str) -> Optional[str]:
    """Bấm phần tử đầu tiên đang hiện của locator; trả mô tả nếu bấm được."""
    try:
        count = min(await locator.count(), 6)
    except Exception:
        return None
    for index in range(count):
        candidate = locator.nth(index)
        try:
            if await candidate.is_visible():
                await candidate.click(timeout=5000)
                return description
        except Exception:
            continue
    return None


# Hướng dẫn "New editing features added" (react-joyride) và banner cookie cũng phủ lên trang.
TOUR_SELECTOR = ".react-joyride__overlay, .react-joyride__tooltip, .react-joyride__spotlight, .__floater__open"
TOUR_LABELS = ("got it", "skip", "đã hiểu", "bỏ qua", "verstanden", "überspringen", "close", "đóng",
               "スキップ", "閉じる", "건너뛰기", "닫기", "ok", "확인", "了解", "알겠습니다")
# Nút của tooltip react-joyride theo thuộc tính, không phụ thuộc ngôn ngữ.
TOUR_BUTTON = ('.react-joyride__tooltip button[data-action="skip"], .react-joyride__tooltip button[data-action="close"], '
               '.react-joyride__tooltip button[data-action="primary"], .react-joyride__tooltip button, .__floater__open button')
COOKIE_DECLINE_LABELS = ("decline optional cookies", "từ chối cookie tùy chọn", "từ chối cookie không bắt buộc", "optionale cookies ablehnen", "reject all")


async def _dismiss_blocking_modals(page, log, rounds: int = 4) -> int:
    closed = 0
    for _ in range(rounds):
        acted = False
        modal = page.locator(MODAL_SELECTOR).first
        try:
            visible = await modal.count() and await modal.is_visible()
        except Exception:
            visible = False
        if visible:
            text = " | ".join(line.strip() for line in (await modal.inner_text()).splitlines() if line.strip())[:200]
            how = await _click_labelled(modal, MODAL_DISMISS_LABELS)
            how = f'nút "{how}"' if how else None
            if not how:
                how = await _click_first_visible(modal.locator(MODAL_SECONDARY_BUTTON), "nút phụ (từ chối)")
            if not how:
                close = modal.locator('[aria-label="Close" i], [aria-label="Đóng"], [aria-label="Schließen"], [aria-label="閉じる"], [aria-label="닫기"], button[class*="close" i]')
                if await close.count() and await close.first.is_visible():
                    await close.first.click(timeout=5000)
                    how = "nút ×"
                else:
                    await page.keyboard.press("Escape")
                    how = "phím Esc"
            log(f"Đã đóng hộp thoại TikTok ({how}): {text}", "warning")
            acted = True
        tour = page.locator(TOUR_SELECTOR)
        tour_visible = False
        try:
            for index in range(min(await tour.count(), 6)):
                if await tour.nth(index).is_visible():
                    tour_visible = True
                    break
        except Exception:
            tour_visible = False
        if tour_visible:
            box = page.locator(".react-joyride__tooltip, .__floater__open").first
            text = ""
            try:
                if await box.count():
                    text = " | ".join(line.strip() for line in (await box.inner_text()).splitlines() if line.strip())[:160]
            except Exception:
                pass
            how = await _click_labelled(page, TOUR_LABELS)
            how = f'nút "{how}"' if how else await _click_first_visible(page.locator(TOUR_BUTTON), "nút của hướng dẫn")
            if not how:
                await page.keyboard.press("Escape")
                how = "phím Esc"
            log(f"Đã tắt hướng dẫn TikTok ({how}): {text}", "warning")
            acted = True
        how = await _click_labelled(page, COOKIE_DECLINE_LABELS)  # get_by_role xuyên được shadow DOM của banner
        if how:
            log(f'Đã từ chối cookie tuỳ chọn trên banner TikTok (nút "{how}")', "info")
            acted = True
        if not acted:
            break
        closed += 1
        await page.wait_for_timeout(900)
    return closed

async def _debug_shot(page, db_path, task_id, channel_id, log, tag: str = "error") -> None:
    """Ảnh chụp toàn trang lúc lỗi, để biết TikTok đang hiện gì (storage/publish_debug)."""
    try:
        if page is None:
            return
        shot = Path(db_path).resolve().parent / "storage" / "publish_debug" / f"{tag}_{task_id or 'manual'}_{channel_id}_{int(time.time())}.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.wait_for(page.screenshot(path=str(shot), full_page=False, timeout=5000), timeout=6.0)
        log(f"Ảnh chụp ({tag}): {shot}", "info")
    except Exception:
        pass


AI_LABEL_MODES = ("off", "auto", "on")


def ai_label_mode() -> str:
    """Nhãn "AI-generated content" trên TikTok, TOKMATRIX_TIKTOK_AI_LABEL = off | auto | on.

    off (mặc định, production — yêu cầu của chủ kênh 25/09): không bao giờ bật nhãn.
    auto: bật khi task có cờ ai_generated (giá trị cũ "1/true/yes" = auto).
    on:   bật cho mọi video.
    Cờ ai_generated của task vẫn được giữ để thống kê. Giá trị lạ → off.
    """
    value = os.environ.get("TOKMATRIX_TIKTOK_AI_LABEL", "off").strip().lower()
    if value in ("1", "true", "yes"):
        return "auto"
    return value if value in AI_LABEL_MODES else "off"


def ai_label_enabled() -> bool:
    return ai_label_mode() != "off"


def should_label_ai(ai_generated: bool) -> bool:
    mode = ai_label_mode()
    return mode == "on" or (mode == "auto" and bool(ai_generated))


FILE_INPUT_SELECTORS = ('input[type="file"][accept*="video"]', 'input[type="file"]')
CAPTION_SELECTORS = (
    'div[contenteditable="true"]',
    '.notranslate.public-DraftEditor-content',
    'textarea[placeholder*="caption"]',
    'div[placeholder*="caption"]',
)


async def _query_file_input_once(page):
    """Tìm <input type="file"> (thường ẩn display:none trên TikTok Studio) ở trang chính hoặc các iframe còn sống."""
    for sel in FILE_INPUT_SELECTORS:
        try:
            handle = await page.query_selector(sel)
            if handle:
                return handle
        except Exception:
            pass
    for frame in list(getattr(page, "frames", ()) or ()):
        try:
            if getattr(frame, "is_detached", lambda: False)():
                continue
        except Exception:
            continue
        for sel in FILE_INPUT_SELECTORS:
            try:
                handle = await frame.query_selector(sel)
                if handle:
                    return handle
            except Exception:
                # Iframe phụ (analytics/captcha/tnc) trên TikTok Studio có thể tự gỡ (Frame was detached)
                # ngay khi đang duyệt page.frames; bỏ qua frame đã đóng thay vì làm gãy phiên đăng.
                break
    return None


async def _find_file_input(
    page,
    log: Callable[[str, str], None],
    timeout_ms: int = 35000,
    reload_on_stall: bool = True,
):
    """Chờ và lấy <input type="file"> trên TikTok Studio.

    Lưu ý: <input type="file"> của TikTok Studio nằm ẩn (display:none) dưới nút "Select video" / "動画を選択".
    Nếu gọi page.wait_for_selector('input[type="file"]') mặc định (state='visible') sẽ luôn timeout 15s rồi mới
    rơi vào nhánh quét page.frames. Dùng state='attached' và bọc try/except cho từng frame để không bao giờ
    văng lỗi `Frame.query_selector: Frame was detached`. Nếu qua VPN micro-frontend treo ở spinner quá nửa thời
    gian chờ thì tự reload lại trang upload một lần.
    """
    handle = await _query_file_input_once(page)
    if handle:
        return handle

    loop = asyncio.get_running_loop()
    start = loop.time()
    deadline = start + max(1.0, timeout_ms / 1000.0)
    stall_reload_at = start + max(8.0, (timeout_ms / 1000.0) * 0.5)
    reloaded = False
    step = 0

    while loop.time() < deadline:
        step += 1
        remaining_ms = max(300, int((deadline - loop.time()) * 1000))
        wait_slice = min(1500, remaining_ms)
        try:
            await page.wait_for_selector(
                ", ".join(FILE_INPUT_SELECTORS),
                state="attached",
                timeout=wait_slice,
            )
        except Exception:
            pass

        handle = await _query_file_input_once(page)
        if handle:
            return handle

        if step % 3 == 0:
            try:
                await _dismiss_blocking_modals(page, log)
            except Exception:
                pass

        if reload_on_stall and not reloaded and loop.time() >= stall_reload_at:
            reloaded = True
            log("⏳ Giao diện TikTok Studio tải chậm qua VPN — làm mới lại trang upload...", "warning")
            try:
                await page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=35000)
                await page.wait_for_timeout(2000)
                await _dismiss_blocking_modals(page, log)
            except Exception as exc:
                log(f"Cảnh báo: làm mới trang upload không thành công ({exc})", "warning")
            handle = await _query_file_input_once(page)
            if handle:
                return handle

    return await _query_file_input_once(page)


async def _find_caption_editor(page, log: Callable[[str, str], None], timeout_ms: int = 15000):
    """Tìm ô nhập caption (hỗ trợ chờ thêm khi TikTok Studio chuyển màn hình chậm sau khi chọn file)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(1.0, timeout_ms / 1000.0)
    while True:
        for sel in CAPTION_SELECTORS:
            try:
                el = await page.query_selector(sel)
                if el:
                    return el
            except Exception:
                pass
        for frame in list(getattr(page, "frames", ()) or ()):
            try:
                if getattr(frame, "is_detached", lambda: False)():
                    continue
            except Exception:
                continue
            for sel in CAPTION_SELECTORS:
                try:
                    el = await frame.query_selector(sel)
                    if el:
                        return el
                except Exception:
                    break
        if loop.time() >= deadline:
            return None
        try:
            await _dismiss_blocking_modals(page, log)
        except Exception:
            pass
        await page.wait_for_timeout(1000)


POST_BUTTON_NAMES = ("Post", "Đăng", "Veröffentlichen", "Posten", "Planen", "Schedule", "Lên lịch", "Publier", "Publicar", "投稿", "게시", "예약", "예약하기")


async def _set_native_tiktok_schedule(page, schedule_ts: int, timezone_id: str, log) -> bool:
    """Bật chế độ 'Zeitplan / Schedule' gốc trên TikTok Studio và chọn đúng ngày/giờ theo múi giờ kênh."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz_str = timezone_id or "Europe/Berlin"
    tz = ZoneInfo(tz_str)
    min_valid_ts = ((int(time.time()) // 300) + 5) * 300
    rounded_ts = max(min_valid_ts, (int(schedule_ts) // 300) * 300)
    now_tz = datetime.now(tz)
    dt = datetime.fromtimestamp(rounded_ts, tz)
    mm = (dt.minute // 5) * 5
    hh = dt.hour

    try:
        await page.evaluate(
            """() => {
                const rad = document.querySelector('[data-e2e="schedule_container"] input[value="schedule"], input[type="radio"][value="schedule"]');
                if (!rad) return;
                const fk = Object.keys(rad).find(k => k.startsWith('__reactFiber'));
                let cur = fk ? rad[fk] : null;
                for (let i = 0; i < 15 && cur; i++) {
                    const mp = cur.memoizedProps || {};
                    if (typeof mp.onChange === 'function' && (!mp.value || typeof mp.value !== 'object' || !('isSwitchOn' in mp.value))) {
                        try { mp.onChange({target: {checked: true, value: 'schedule'}}); } catch (e) {}
                        break;
                    }
                    cur = cur.return;
                }
            }"""
        )
        await page.wait_for_timeout(1200)
        for btn_txt in ("Allow", "Cho phép", "Confirm", "Xác nhận", "Erlauben", "Bestätigen"):
            modal_btn = page.locator(f'.TUXModal button:has-text("{btn_txt}"), [role="dialog"] button:has-text("{btn_txt}")')
            if await modal_btn.count() > 0:
                await modal_btn.first.click(force=True)
                await page.wait_for_timeout(1500)
                break

        fiber_ok = await page.evaluate(
            """([ts, tzName]) => {
                const inp = document.querySelector('[data-e2e="schedule_container"] input[value="schedule"], input[type="radio"][value="schedule"]');
                if (!inp) return false;
                const fk = Object.keys(inp).find(k => k.startsWith('__reactFiber'));
                let cur = fk ? inp[fk] : null;
                let applied = false;
                const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Saigon';
                for (let i = 0; i < 16 && cur; i++) {
                    const mp = cur.memoizedProps || {};
                    if (mp.value && typeof mp.value === 'object' && 'isSwitchOn' in mp.value && typeof mp.onChange === 'function') {
                        const effTz = mp.value.timezone || browserTz || tzName;
                        mp.onChange({time: ts, isSwitchOn: true, timezone: effTz});
                        applied = true;
                        break;
                    }
                    cur = cur.return;
                }
                return applied;
            }""",
            [int(rounded_ts), tz_str],
        )
        if fiber_ok:
            await page.wait_for_timeout(800)
            log(f"📅 Đã đặt lịch gốc trên TikTok Studio (React State): {dt.strftime('%Y-%m-%d %H:%M')} ({tz_str})", "info")
            return True

        sched_radio = page.locator('input[type="radio"][name="postSchedule"][value="schedule"], [data-e2e="schedule_container"] input[type="radio"][value="schedule"], input[type="radio"][value="schedule"]').first
        if await sched_radio.count() == 0:
            return False
        if await sched_radio.is_disabled() or (await sched_radio.get_attribute("disabled")) is not None or str(await sched_radio.get_attribute("aria-disabled") or "").lower() == "true":
            return False
        await sched_radio.scroll_into_view_if_needed()
        await sched_radio.click(force=True)
        await page.wait_for_timeout(600)
        sched_inputs = page.locator('[data-e2e="schedule_container"] input.TUXTextInputCore-input, input.TUXTextInputCore-input[readonly]')
        if await sched_inputs.count() == 0:
            try:
                await sched_radio.evaluate("el => { const lb = el.closest('label') || el.parentElement; if (lb) lb.click(); }")
                await page.wait_for_timeout(600)
            except Exception:
                pass

        # Lần đầu tài khoản lên lịch (đặc biệt tài khoản KR), TikTok bật [role=dialog] hỏi
        # "cho phép lưu video trên máy chủ để đăng hẹn giờ?" -> bấm nút chính rồi chọn lại radio Schedule.
        for _wait_dlg in range(6):
            has_pickers = await page.evaluate(
                """() => (
                    document.querySelectorAll('.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger').length >= 2 ||
                    document.querySelectorAll('input.TUXTextInputCore-input[readonly]').length >= 2
                )"""
            )
            if has_pickers:
                break
            accepted_dlg = await page.evaluate(
                """() => {
                    // Chỉ hộp thoại về hẹn giờ/lưu video: nút chính của hộp thoại khác có thể là "Discard".
                    const dlg = [...document.querySelectorAll('[role=dialog]')].find(
                        d => (d.offsetParent !== null || getComputedStyle(d).position === 'fixed')
                            && /schedul|lên lịch|hẹn giờ|planen|geplant|예약|server|máy chủ|서버/i.test(d.innerText || '')
                    );
                    if (!dlg) return false;
                    const btns = [...dlg.querySelectorAll('button')];
                    const main = btns.find(b => /--type-primary|TUXButton--primary/.test(b.className)) || btns[btns.length - 1];
                    if (!main) return false;
                    main.click();
                    return true;
                }"""
            )
            if accepted_dlg:
                log("Đồng ý hộp thoại 'cho phép lưu video để đăng hẹn giờ' của TikTok Studio", "info")
                await page.wait_for_timeout(800)
                try:
                    await sched_radio.evaluate(
                        """el => {
                            if (!el.checked) {
                                const lb = el.closest('label') || el.parentElement;
                                if (lb) lb.click(); else el.click();
                            }
                        }"""
                    )
                except Exception:
                    pass
            await page.wait_for_timeout(500)

        # Bộ chọn MỚI (TikTok Studio 2026-11-11 / Ninesnier v2.0.3): `.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger`
        # Nhận diện ô giờ/ngày không phụ thuộc ngôn ngữ: ô giờ chứa chuỗi `HH:MM`, ô còn lại là ngày.
        has_new_picker = await page.evaluate(
            "() => document.querySelectorAll('.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger').length >= 2"
        )
        if has_new_picker:
            # Chọn NGÀY trước rồi mới chọn GIỜ: nếu đang ở ngày hôm nay mà hẹn giờ sáng ngày mai,
            # chọn giờ trước sẽ gặp các ô giờ đã qua trong hôm nay bị disabled.
            if dt.date() != now_tz.date():
                clicked_date = await page.evaluate(
                    """() => {
                        const els = [...document.querySelectorAll('.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger')];
                        const d = els.find(e => !/\\d{1,2}:\\d{2}/.test(e.textContent || ''));
                        if (!d) return false;
                        d.scrollIntoView({block: 'center'});
                        d.click();
                        return true;
                    }"""
                )
                if clicked_date:
                    await page.wait_for_timeout(650)
                    month_diff = (dt.year * 12 + dt.month) - (now_tz.year * 12 + now_tz.month)
                    while month_diff != 0:
                        moved = await page.evaluate(
                            """(fwd) => {
                                const nav = [...document.querySelectorAll('.DatePicker__header .DatePicker__nav')];
                                const b = fwd ? nav[nav.length - 1] : nav[0];
                                if (!b) return false;
                                b.click();
                                return true;
                            }""",
                            month_diff > 0,
                        )
                        if not moved:
                            break
                        month_diff += -1 if month_diff > 0 else 1
                        await page.wait_for_timeout(380)
                    await page.evaluate(
                        """(dayStr) => {
                            const b = [...document.querySelectorAll('.DatePicker__day')].find(
                                x => x.dataset.outside === 'false' && (x.textContent || '').trim() === dayStr
                            );
                            if (b && b.dataset.disabled !== 'true' && !b.disabled) {
                                b.click();
                            }
                        }""",
                        str(dt.day),
                    )
                    await page.wait_for_timeout(500)
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(300)

            clicked_time = await page.evaluate(
                """() => {
                    const els = [...document.querySelectorAll('.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger')];
                    const t = els.find(e => /\\d{1,2}:\\d{2}/.test(e.textContent || ''));
                    if (!t) return false;
                    t.scrollIntoView({block: 'center'});
                    t.click();
                    return true;
                }"""
            )
            if clicked_time:
                await page.wait_for_timeout(650)
                for col_idx, val_str in ((0, f"{hh:02d}"), (1, f"{mm:02d}")):
                    await page.evaluate(
                        """([idx, v]) => {
                            const col = document.querySelectorAll('.TimePicker__column')[idx];
                            const b = col && [...col.querySelectorAll('button[role=option]')].find(x => (x.textContent || '').trim() === v);
                            if (b && b.dataset.disabled !== 'true') {
                                b.scrollIntoView({block: 'center'});
                                b.click();
                            }
                        }""",
                        [col_idx, val_str],
                    )
                    await page.wait_for_timeout(380)
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(380)

            picked_vals = await page.evaluate(
                """() => {
                    const els = [...document.querySelectorAll('.scheduled-picker [role=combobox], div[role=combobox].Picker__trigger')];
                    const readVal = (el) => el ? ((el.querySelector('.Picker__value') || el).textContent || '').trim() : '';
                    const tEl = els.find(e => /\\d{1,2}:\\d{2}/.test(e.textContent || ''));
                    const dEl = els.find(e => !/\\d{1,2}:\\d{2}/.test(e.textContent || ''));
                    return [readVal(dEl), readVal(tEl)];
                }"""
            )
            log(f"📅 Đã đặt lịch gốc trên TikTok Studio (Picker v2.0.3): {picked_vals[0]} {picked_vals[1]} ({timezone_id})", "info")
            return True

        # Hỗ trợ cả TUX input mới ([data-e2e="schedule_container"] input.TUXTextInputCore-input) và combobox cũ
        if await sched_inputs.count() >= 1:
            if dt.date() != now_tz.date() and await sched_inputs.count() >= 2:
                date_inp = sched_inputs.nth(1)
                await date_inp.scroll_into_view_if_needed()
                await date_inp.click(force=True)
                await page.wait_for_timeout(600)
                await page.evaluate(
                    """(dayStr) => {
                        const spans = Array.from(document.querySelectorAll('.jsx-1793871833.day.valid, [class*="day"][class*="valid"], [class*="Calendar"] span, [role="dialog"] button'));
                        const el = spans.find(e => (e.textContent || '').trim() === dayStr);
                        if (el) { el.click(); }
                    }""",
                    str(dt.day),
                )
                await page.wait_for_timeout(450)
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(300)
            time_inp = sched_inputs.nth(0)
            await time_inp.scroll_into_view_if_needed()
            await time_inp.click(force=True)
            await page.wait_for_timeout(700)
            await page.evaluate(
                """([hStr, mStr]) => {
                    const lefts = Array.from(document.querySelectorAll('.tiktok-timepicker-option-text.tiktok-timepicker-left'));
                    const hEl = lefts.find(e => (e.textContent || '').trim() === hStr);
                    if (hEl) { hEl.scrollIntoView({block: 'center'}); hEl.click(); }
                }""",
                [f"{hh:02d}", f"{mm:02d}"],
            )
            await page.wait_for_timeout(450)
            await page.evaluate(
                """([hStr, mStr]) => {
                    const rights = Array.from(document.querySelectorAll('.tiktok-timepicker-option-text.tiktok-timepicker-right'));
                    const mEl = rights.find(e => (e.textContent || '').trim() === mStr);
                    if (mEl) { mEl.scrollIntoView({block: 'center'}); mEl.click(); }
                }""",
                [f"{hh:02d}", f"{mm:02d}"],
            )
            await page.wait_for_timeout(450)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)
            t_val = await time_inp.input_value()
            d_val = (await sched_inputs.nth(1).input_value()) if await sched_inputs.count() >= 2 else str(dt.date())
            log(f"📅 Đã đặt lịch gốc trên TikTok Studio: {d_val} {t_val} ({timezone_id})", "info")
            return True

        date_trigger = page.locator('div[role="combobox"][aria-label="Select date"]').first
        if dt.date() != now_tz.date() and await date_trigger.count() > 0:
            await date_trigger.click()
            await page.wait_for_timeout(500)
            day_btn = page.locator('[role="dialog"] button, [class*="Calendar"] button, [class*="DatePicker"] span').filter(
                has_text=re.compile(rf"^{dt.day}$")
            ).first
            if await day_btn.count() > 0:
                await day_btn.click(force=True)
                await page.wait_for_timeout(400)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)

        time_trigger = page.locator('div[role="combobox"][aria-label="Select time"]').first
        if await time_trigger.count() == 0:
            return False
        await time_trigger.scroll_into_view_if_needed()
        await time_trigger.click()
        await page.wait_for_timeout(600)

        hr_btn = page.locator(f'button[role="option"][aria-label="Hours {hh:02d}"]').first
        if await hr_btn.count() > 0:
            await hr_btn.scroll_into_view_if_needed()
            await hr_btn.click(force=True)
            await page.wait_for_timeout(350)

        min_btn = page.locator(f'button[role="option"][aria-label="Minutes {mm:02d}"]').first
        if await min_btn.count() > 0:
            await min_btn.scroll_into_view_if_needed()
            await min_btn.click(force=True)
            await page.wait_for_timeout(350)

        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)
        date_txt = ((await date_trigger.inner_text()) if await date_trigger.count() > 0 else "").strip()
        time_txt = (await time_trigger.inner_text()).strip()
        log(f"📅 Đã đặt lịch gốc trên TikTok Studio: {date_txt} {time_txt} ({timezone_id})", "info")
        return True
    except Exception as exc:
        log(f"⚠️ Lỗi khi đặt lịch gốc trên TikTok Studio: {exc}", "warning")
        return False


async def _find_post_button(page):
    """Nút Post của form upload (không phải mục "Posts" trong menu)."""
    for selector in ('button[data-e2e="post_video_button"]', '[data-e2e="post_video_button"] button'):
        handle = await page.query_selector(selector)
        if handle and await handle.is_visible():
            return handle
    for name in POST_BUTTON_NAMES:
        buttons = page.get_by_role("button", name=name, exact=True)
        count = await buttons.count()
        # Nút của form nằm cuối trang: lấy nút khớp đúng tên, hiện, ở dưới cùng.
        for index in range(count - 1, -1, -1):
            candidate = buttons.nth(index)
            if await candidate.is_visible():
                return await candidate.element_handle()
    return None



async def _published_video_url(page, caption: str, log, wait_seconds: int = 25) -> str:
    """Link video vừa đăng, đọc từ trang Posts mà TikTok chuyển tới sau khi đăng.

    Bot kiểm trùng/shadowban cần link video; trước 26/09 task chỉ lưu tiktokstudio/content.
    Chọn dòng có mô tả khớp đầu caption; không khớp dòng nào thì để trống (không đoán).
    """
    want = " ".join((caption or "").split())[:28].lower()
    for _ in range(wait_seconds):
        # Mỗi dòng = khối lớn nhất chỉ chứa link của MỘT video (ảnh bìa + tiêu đề có thể là 2 link cùng video).
        rows = await page.evaluate(r"""() => {
            const id = h => (h.split('?')[0].match(/\/video\/(\d+)/) || [])[1];
            const ids = el => new Set(Array.from(el.querySelectorAll('a[href*="/video/"]')).map(x => id(x.href)));
            return Array.from(document.querySelectorAll('a[href*="/video/"]')).map(a => {
                let box = a;
                for (let i = 0; i < 10 && box.parentElement && ids(box.parentElement).size <= 1; i++) box = box.parentElement;
                return { href: a.href, text: (box.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase() };
            });
        }""")
        for row in rows or []:
            if want and want in row.get("text", ""):
                url = row["href"].split("?")[0]
                log(f"🔗 Link video vừa đăng: {url}", "info")
                return url
        await page.wait_for_timeout(1000)
    log("Chưa đọc được link video từ trang Posts (bot kiểm trùng sẽ bỏ qua video này)", "warning")
    return ""


def parse_cookie_string(cookie_str: str):
    raw = (cookie_str or "").strip()
    if raw.startswith("["):
        try:
            items = json.loads(raw)
            if isinstance(items, list):
                return [
                    {
                        "name": str(c.get("name", "")).strip(),
                        "value": str(c.get("value", "")).strip(),
                        "domain": str(c.get("domain") or ".tiktok.com"),
                        "path": str(c.get("path") or "/"),
                    }
                    for c in items
                    if isinstance(c, dict) and c.get("name") and c.get("value") is not None
                ]
        except Exception:
            pass
    cookies = []
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" in item:
            name, val = item.split("=", 1)
            name = name.strip()
            val = val.strip()
            if name:
                cookies.append({
                    "name": name,
                    "value": val,
                    "domain": ".tiktok.com",
                    "path": "/",
                })
    return cookies

async def publish_tiktok_video(
    channel_id: int,
    video_path: str,
    caption: str,
    hashtags: str = "#fyp #viral #trending",
    db_path: Optional[str] = None,
    log_cb: Optional[Callable[[str, str], None]] = None,
    headless: Optional[bool] = None,
    task_id: Optional[int] = None,
    ai_generated: bool = False,
    dry_run: bool = False,
    screenshot_path: Optional[str] = None,
    use_profile: Optional[bool] = None,
    vpn_override: Optional[str] = None,
    two_col: bool = False,
    native_schedule_ts: Optional[int] = None,
    allow_reupload: bool = False,
) -> Dict[str, Any]:
    """
    Automated Playwright TikTok Studio Publisher.
    Loads cookies from channel in database, navigates to TikTok Studio,
    uploads video file, sets caption, monitors content check, and submits.
    """
    post_was_clicked = False

    def log(msg: str, level: str = "info"):
        if log_cb:
            log_cb(msg, level)
        print(f"[{level.upper()}] {msg}")

    def mark_task(status: str, error: str = "", result_url: str = ""):
        if not task_id or dry_run:
            return
        conn = connect_db(db_path)
        try:
            if status == "SUCCESS":
                conn.execute(
                    """
                    UPDATE upload_tasks
                    SET status='SUCCESS', uploaded_at=?, error_message='', result_url=?
                    WHERE id=?
                    """,
                    (int(time.time()), result_url, task_id),
                )
            else:
                conn.execute(
                    "UPDATE upload_tasks SET status=?, error_message=? WHERE id=?",
                    (status, error[:1000], task_id),
                )
            conn.commit()
        finally:
            conn.close()

    log(f"Khởi động phiên Playwright đăng video cho kênh ID #{channel_id}...", "info")
    
    # 1. Fetch channel cookie & Anti-Duplicate Guard
    if not db_path:
        db_path = str(Path(__file__).resolve().parent / "bkt_channels.db")

    if not dry_run and not allow_reupload:
        # Chốt chặn chống đăng trùng: kiểm tra DB (clicked_post_at / cùng video_path / cùng video ID) và ảnh post_done trên ổ đĩa
        debug_dir = Path(db_path).resolve().parent / "storage" / "publish_debug"
        if task_id and debug_dir.is_dir() and any(debug_dir.glob(f"post_done_{task_id}_{channel_id}_*.png")):
            log(f"⛔ Chặn đăng trùng: Phát hiện ảnh xác nhận post_done cho task #{task_id} (kênh #{channel_id}).", "warning")
            # Không dùng mark_task: nó ghi đè result_url/uploaded_at của task đã SUCCESS.
            conn_dd = connect_db(db_path)
            try:
                conn_dd.execute(
                    "UPDATE upload_tasks SET status='SUCCESS', error_message='' WHERE id=? AND status NOT IN ('SUCCESS','NEEDS_CHECK')",
                    (task_id,),
                )
                conn_dd.commit()
            finally:
                conn_dd.close()
            return {"success": True, "no_retry": True, "dedup_skipped": True}
        conn_chk = connect_db(db_path)
        try:
            ut_cols = {r[1] for r in conn_chk.execute("PRAGMA table_info(upload_tasks)").fetchall()}
            if task_id and "status" in ut_cols:
                clk_sel = "COALESCE(clicked_post_at, 0)" if "clicked_post_at" in ut_cols else "0"
                t_row = conn_chk.execute(
                    f"SELECT status, {clk_sel} FROM upload_tasks WHERE id=?",
                    (task_id,),
                ).fetchone()
                if t_row and (t_row[0] in ("SUCCESS", "NEEDS_CHECK") or int(t_row[1] or 0) > 0):
                    log(f"⛔ Chặn đăng trùng: Task #{task_id} đã ở trạng thái {t_row[0]} (clicked_post_at={t_row[1]}).", "warning")
                    if t_row[0] not in ("SUCCESS", "NEEDS_CHECK"):
                        conn_chk.execute("UPDATE upload_tasks SET status='SUCCESS' WHERE id=?", (task_id,))
                        conn_chk.commit()
                    return {"success": True, "no_retry": True, "dedup_skipped": True}
            vid_stem = Path(video_path).stem
            m_vid = re.search(r"(\d{15,22})", vid_stem)
            vid_token = m_vid.group(1) if m_vid else ""
            if {"channel_id", "video_path", "status"}.issubset(ut_cols):
                clk_cond = "OR COALESCE(clicked_post_at, 0) > 0" if "clicked_post_at" in ut_cols else ""
                clk_col = "COALESCE(clicked_post_at, 0)" if "clicked_post_at" in ut_cols else "0"
                dup_rows = conn_chk.execute(
                    f"""
                    SELECT id, video_path, status, {clk_col}
                    FROM upload_tasks
                    WHERE channel_id=? AND id != COALESCE(?, -1)
                      AND (status IN ('SUCCESS', 'NEEDS_CHECK') {clk_cond})
                    """,
                    (channel_id, task_id),
                ).fetchall()
            else:
                dup_rows = []
            for d_id, d_vp, d_st, d_clk in dup_rows:
                if str(d_vp) == str(video_path) or (vid_token and vid_token in Path(str(d_vp or "")).stem):
                    log(f"⛔ Chặn đăng trùng: Video ({vid_token or Path(video_path).name}) đã được đăng ở task #{d_id} trên kênh #{channel_id}.", "warning")
                    if task_id:
                        conn_chk.execute(
                            "UPDATE upload_tasks SET status='SUCCESS', error_message=? WHERE id=?",
                            (f"Dedup skipped (already posted in task #{d_id})", task_id),
                        )
                        conn_chk.commit()
                    return {"success": True, "no_retry": True, "dedup_skipped": True}
        finally:
            conn_chk.close()
    
    conn = connect_db(db_path)
    try:
        c = conn.cursor()
        if int(channel_id) < 0:
            c.execute(
                "SELECT username, cookie, country, vpn_config, vpn_location, profile_dir, '' "
                "FROM tiktok_staged_accounts WHERE id=?",
                (abs(int(channel_id)),),
            )
        else:
            c.execute(
                "SELECT username, cookie, country, vpn_config, vpn_location, profile_dir, COALESCE(raise_config, '') "
                "FROM channels WHERE id=?",
                (channel_id,),
            )
        row = c.fetchone()
    finally:
        conn.close()

    if not row or not row[1]:
        err = f"Không tìm thấy cookie hợp lệ cho kênh #{channel_id}"
        log(f"❌ {err}", "error")
        mark_task("ERROR", err)
        return {"success": False, "error": err}

    username, stored_cookie, country, vpn_config, vpn_location, profile_dir, raise_cfg_raw = row
    try:
        _rc_pub = json.loads(raise_cfg_raw) if str(raise_cfg_raw or "").strip().startswith("{") else {}
    except Exception:
        _rc_pub = {}
    if not dry_run and str(country or "").strip().upper() == "KR" and not bool(_rc_pub.get("vps_direct_upload")):
        err = f"Kênh KR #{channel_id} được cách ly khỏi VPS — chỉ đăng qua Redroid Xeon"
        log(f"⛔ {err}", "error")
        mark_task("CANCELLED", err)
        return {"success": False, "no_retry": True, "error": err}
    _vpn_cc_ovr = str(_rc_pub.get("vpn_country_override") or "").strip().upper()
    if _vpn_cc_ovr:
        country = _vpn_cc_ovr
    if not profile_dir or not Path(profile_dir).is_dir():
        _def_prof = Path(db_path).resolve().parent / "profiles" / (Path(profile_dir).name if profile_dir else f"channel_{channel_id}")
        _def_prof.mkdir(parents=True, exist_ok=True)
        profile_dir = str(_def_prof)
        if int(channel_id) > 0 and not dry_run:
            try:
                c_p = connect_db(db_path)
                try:
                    c_p.execute("UPDATE channels SET profile_dir=? WHERE id=?", (profile_dir, int(channel_id)))
                    c_p.commit()
                finally:
                    c_p.close()
            except Exception:
                pass
    if vpn_override:
        vpn_config = vpn_override
        short_srv = Path(vpn_override).stem.split(".")[0]
        try:
            from bkt_web import vpn_manager as _vm_ovr
            eff_cc = _vm_ovr.vpn_region_for(country or "", vpn_override) or (country or "ID")
        except Exception:
            eff_cc = country or "ID"
        vpn_location = f"{eff_cc} • {short_srv} (override)"
        country = eff_cc
        if int(channel_id) < 0 and not dry_run:
            try:
                c_pin = connect_db(db_path)
                c_pin.execute(
                    "UPDATE tiktok_staged_accounts SET vpn_config=?, vpn_location=? WHERE id=?",
                    (vpn_config, vpn_location, abs(int(channel_id))),
                )
                c_pin.commit()
                c_pin.close()
            except Exception:
                pass
    cookie_str = SecretStore(Path(db_path).resolve().parent / ".secret.key").decrypt(stored_cookie)
    u_display = username or f"Channel_{channel_id}"
    log(f"Đã nạp Cookie kênh: @{u_display} (Quốc gia: {country})", "info")

    try:
        from bkt_web import profile_session
        configured = (profile_session.get_setting("publish_profile_channels", "all", db_path) or "all").strip()
        enabled_ids = {int(x.strip()) for x in configured.split(",") if x.strip().isdigit()}
        profile_enabled = use_profile if use_profile is not None else (configured.lower() == "all" or channel_id in enabled_ids)
    except Exception:
        profile_session = None
        profile_enabled = False if use_profile is None else bool(use_profile)
    use_profile_path = bool(profile_enabled and profile_dir and profile_session)
    if use_profile_path and task_id and not dry_run:
        conn = connect_db(db_path)
        conn.execute("UPDATE upload_tasks SET publish_mode='profile' WHERE id=?", (task_id,)); conn.commit(); conn.close()
    elif task_id and not dry_run:
        conn = connect_db(db_path)
        conn.execute("UPDATE upload_tasks SET publish_mode='clean' WHERE id=?", (task_id,)); conn.commit(); conn.close()

    if not os.path.exists(video_path):
        err = f"Tệp video không tồn tại tại: {video_path}"
        log(f"❌ {err}", "error")
        mark_task("ERROR", err)
        return {"success": False, "error": err}

    if two_col and not Path(f"{video_path}.2col").is_file():
        log("🎬 Đang ghép 2 cột Trái/Phải (Satisfying GPU VideoToolbox) trước khi đăng...", "info")
        try:
            from bkt_web.routes import media_routes
            rendered_ok = await asyncio.to_thread(media_routes.render_two_side_satisfying_gpu, video_path)
            if rendered_ok:
                log("✅ Đã render GPU 2 cột (two_side Satisfying) thành công!", "info")
        except Exception as e_2col:
            log(f"⚠️ Cảnh báo render 2 cột: {e_2col}", "warning")

    file_size_mb = round(os.path.getsize(video_path) / (1024 * 1024), 2)
    if Path(video_path).suffix.lower() not in {".mp4", ".mov", ".webm"}:
        err = "Định dạng video không được hỗ trợ; hãy dùng MP4, MOV hoặc WebM"
        mark_task("ERROR", err)
        return {"success": False, "error": err}
    if file_size_mb > 4096:
        err = "Video vượt quá giới hạn 4 GB"
        mark_task("ERROR", err)
        return {"success": False, "error": err}
    log(f"Tệp video MP4: {Path(video_path).name} ({file_size_mb} MB)", "info")

    full_caption = f"{caption} {hashtags}".strip()
    # Lọc bỏ tên file thô (VID_2026..., lv_0_...), hashtag YouTube (#shorts) & cụm từ gom đơn thương mại Hàn Quốc (공동구매)
    full_caption = re.sub(r"\b(?:VID|IMG|lv_0|video|clip|render)_[0-9A-Za-z_.-]+\b", "", full_caption, flags=re.I)
    full_caption = re.sub(r"#(?:shorts?|shortvideo|youtubeshorts?|youtube)\b", "", full_caption, flags=re.I)
    full_caption = re.sub(r"\[[^\]]*공구[^\]]*\]|\d*차?\s*공동구매\s*(?:OPEN|오픈)?\s*[!📢]*", "", full_caption, flags=re.I)
    full_caption = " ".join(full_caption.split()).strip()
    if len(re.sub(r"#\S+", "", full_caption).strip()) < 3:
        _cc_cap = (country or "DE").strip().upper()
        _tg_cap = str(_rc_pub.get("topic_group") or "").strip().upper()
        _kr_fb = (
            "오늘의 초간단 집밥 황금레시피 추천 #한국브이로그 #집밥 #간단요리 #레시피 #오늘뭐먹지"
            if _tg_cap in ("", "EAT_KR", "COOKING_KR")
            else "끝까지 보면 놀라는 실제 현장"
        )
        _fb_caps = {
            "KR": _kr_fb,
            "DE": "Was sagt ihr zu dieser Szene im Alltag? #deutschland #alltag #fakten #wissen #viral",
            "GB": "Caught on camera in the UK today #uk #british #dailyuk #caughtoncamera #fyp",
            "FR": "Une scène incroyable filmée aujourd'hui #france #quotidien #incroyable #pourtoi",
            "US": "Wait for the wholesome moment at the end #wholesome #kindness #daily #fyp",
            "VN": "Khoảnh khắc đời thường đáng suy ngẫm #xuhuong #doisong #kienthuc #viral",
        }
        full_caption = f"{_fb_caps.get(_cc_cap, _fb_caps['DE'])} {full_caption}".strip()
    if len(full_caption) > 2200:
        err = f"Caption và hashtag dài {len(full_caption)} ký tự, vượt giới hạn 2200"
        mark_task("ERROR", err)
        return {"success": False, "error": err}

    if not Path(f"{video_path}.photos.json").is_file():
        try:
            _ffprobe_bin = next(
                (p for p in ("/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe") if os.path.isfile(p)),
                "ffprobe",
            )
            probe = subprocess.run(
                [
                    _ffprobe_bin, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,codec_name:format=duration",
                    "-of", "json", video_path,
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=True,
            )
            info = json.loads(probe.stdout)
            stream = (info.get("streams") or [{}])[0]
            duration = float((info.get("format") or {}).get("duration") or 0)
            if not stream.get("width") or not stream.get("height") or duration <= 0:
                raise ValueError("không đọc được kích thước hoặc thời lượng")
            if duration > 600:
                raise ValueError("video dài hơn 10 phút")
            log(
                f"Preflight: {stream.get('width')}×{stream.get('height')}, "
                f"{duration:.1f}s, codec {stream.get('codec_name') or 'unknown'}",
                "info",
            )
        except Exception as exc:
            err = f"Video không vượt qua kiểm tra kỹ thuật: {exc}"
            mark_task("ERROR", err)
            return {"success": False, "error": err}

    # Dấu vết của kênh: lấy đúng cấu hình đã ghi khi dựng profile, thiếu thì suy
    # ra từ quốc gia + điểm thoát VPN như profile_factory vẫn làm. Trước đây ngữ
    # cảnh đăng bài khai cứng User-Agent macOS, locale en-US và không đặt múi
    # giờ: cùng một tài khoản, TikTok thấy máy Đức giờ Berlin lúc duyệt web
    # nhưng lại thấy máy Mac giờ UTC lúc đăng.
    p_cfg = profile_factory.resolve_profile_config(country or "", vpn_location or "")
    if profile_dir:
        try:
            saved_meta = profile_factory.read_profile_meta(Path(profile_dir))
            if saved_meta.get("country") == (country or "").strip().upper():
                for k, v in saved_meta.items():
                    if v not in (None, ""):
                        p_cfg[k] = v
        except Exception:
            pass

    # WireGuard VPN Tunnel Check — bật SAU preflight: các bước kiểm tra file ở trên
    # return sớm, bật trước thì tunnel bị bỏ chạy mỗi lần video lỗi.
    proxy_config = None
    tunnel = None
    started_tunnel = False
    existing_resident = None
    if use_profile_path and profile_dir and profile_session:
        try:
            existing_resident = profile_session.get_resident_session(Path(profile_dir))
        except Exception:
            existing_resident = None

    if existing_resident and int(existing_resident.get("socks_port") or 0) > 0:
        r_socks = int(existing_resident["socks_port"])
        proxy_config = {"server": f"socks5://127.0.0.1:{r_socks}"}
        log(
            f"🟢 Tái sử dụng tiến trình VPN & Chrome ngầm đang chạy của kênh #{channel_id} "
            f"(SOCKS5 :{r_socks} • CDP :{existing_resident.get('cdp_port')} • PID {existing_resident.get('chrome_pid')}) — Giữ phiên xuyên suốt, không login lại!",
            "info",
        )
    elif vpn_config or country:
        try:
            from bkt_web import vpn_manager
            # Chốt chặn chống trùng IP: đảm bảo mỗi tài khoản đăng bài trên 1 Exit IP độc quyền không trùng với kênh khác.
            if hasattr(vpn_manager, "ensure_unique_upload_tunnel"):
                tunnel = await asyncio.to_thread(
                    vpn_manager.ensure_unique_upload_tunnel,
                    channel_id,
                    vpn_config or "",
                    country or "DE",
                    14400,
                    log,
                )
            else:
                # Bản vpn_manager trên VPS chưa có hàm trên → dùng tunnel đã kiểm tra gọi được TikTok.
                tunnel = await asyncio.to_thread(vpn_manager.start_verified_wireguard_proxy, channel_id, vpn_config or "", log=log)
            proxy_config = {"server": f"socks5://127.0.0.1:{tunnel['socks_port']}"}
            started_tunnel = True
            if tunnel.get("vpn_switched") and int(channel_id or 0) > 0 and os.environ.get("TOKMATRIX_AUTO_SOAK_ON_VPN_SWITCH", "0") == "1":
                new_conf = str(tunnel.get("conf_rel_path") or "")
                soak_msg = f"Kênh vừa đổi sang VPN mới ({new_conf}) -> Tự động ngâm VPN 24h trước khi đăng"
                log(f"🛡️ {soak_msg}", "warning")
                try:
                    from bkt_web import account_pacing
                    await asyncio.to_thread(account_pacing.soak_channel_on_vpn, int(channel_id))
                except Exception:
                    pass
                try:
                    vpn_manager.stop_wireguard_proxy(channel_id)
                except Exception:
                    pass
                if task_id:
                    conn = connect_db(db_path)
                    conn.execute(
                        "UPDATE upload_tasks SET status='QUEUED', error_message=?, schedule_time=MAX(schedule_time, ?) WHERE id=?",
                        (soak_msg, int(time.time() + 86400), task_id),
                    )
                    conn.commit()
                    conn.close()
                return {"success": False, "deferred_soak": True, "error": soak_msg}
            log(
                f"🛡️ Kích hoạt WireGuard VPN Độc Quyền: {tunnel.get('location') or vpn_config or country} • Exit IP: {tunnel.get('exit_ip') or 'OK'} (SOCKS5 :{tunnel['socks_port']})",
                "info",
            )
        except Exception as ve:
            err = f"Không thể khởi động VPN độc quyền: {ve}"
            log(f"❌ {err}", "error")
            if started_tunnel:
                try:
                    vpn_manager.stop_wireguard_proxy(channel_id)
                except Exception:
                    pass
            # 1 acc = 1 server cố định: không ERROR, server hoãn lượt rồi thử lại đúng server này
            return {"success": False, "error": err, "deferred_vpn": True}

    def stop_tunnel() -> None:
        if not started_tunnel:
            return
        try:
            from bkt_web import vpn_manager
            vpn_manager.stop_wireguard_proxy(channel_id)
            log("🛡️ Đã tắt tunnel VPN của phiên đăng.", "info")
        except Exception as exc:
            log(f"Cảnh báo: không tắt được tunnel VPN ({exc})", "warning")

    use_headless = resolve_headless(headless)

    # 2. Launch Browser & Context
    async with async_playwright() as p:
        profile_cm = None
        profile_context = None
        browser = None
        page = None
        profile_logged_out = False
        is_resident_session = False
        if use_profile_path:
            try:
                profile_cm = profile_session.acquire(channel_id, owner=f"publish:{task_id or 'manual'}")
                profile_cm.__enter__()
                log("Đường profile: mở/gắn Chrome persistent profile của kênh", "info")
                profile_context, context_info = await profile_session.open_context(p, channel_id, (proxy_config or {}).get("server", "").split(":")[-1] if proxy_config else None, use_headless)
                is_resident_session = bool(context_info.get("resident"))
                log(f"cookie_source={context_info.get('cookie_source')} | resident={is_resident_session}", "info")
            except profile_session.ProfileBusy:
                if profile_cm:
                    try: profile_cm.__exit__(None, None, None)
                    except Exception: pass
                log("Profile đang mở — hoãn 5 phút", "warning")
                stop_tunnel()
                return {"success": False, "deferred": True, "error": "Profile đang mở — hoãn 5 phút"}
            except profile_session.ProfileMissing:
                log("Kênh chưa có profile — dùng đường sạch", "warning")
                use_profile_path = False
                if task_id and not dry_run:
                    conn = connect_db(db_path); conn.execute("UPDATE upload_tasks SET publish_mode='clean' WHERE id=?", (task_id,)); conn.commit(); conn.close()
            except Exception as exc:
                if profile_cm:
                    try: profile_cm.__exit__(None, None, None)
                    except Exception: pass
                err = f"Không mở được Chrome profile của kênh: {exc}"
                log(f"❌ {err}", "error")
                # Ghi ERROR để scheduler thử lại theo lượt như mọi lỗi trước khi bấm Đăng;
                # trả về mà không đổi trạng thái sẽ để task kẹt ở UPLOADING.
                mark_task("ERROR", err)
                stop_tunnel()
                return {"success": False, "error": err}
        try:
            log(
                ("Mở trình duyệt Chromium sạch (không dùng profile) " if not use_profile_path else "")
                + ("(chế độ ẩn)" if use_headless else "(hiện hình trên màn hình ảo)"),
                "info",
            )
            if not use_profile_path:
              gpm_info = {}
              try:
                  from . import browser_engine as _be
                  gpm_info = _be.get_or_create_channel_gpm_profile(int(channel_id))
              except Exception:
                  try:
                      import browser_engine as _be
                      gpm_info = _be.get_or_create_channel_gpm_profile(int(channel_id))
                  except Exception:
                      pass
              gpm_engine = str(gpm_info.get("engine") or "chromium")
              gpm_exe = str(gpm_info.get("executable_path") or "") or (CHROME_EXEC_PATH if os.path.exists(CHROME_EXEC_PATH) else "")
              log(f"Khởi chạy GPM Browser [{gpm_info.get('short_label', 'G-Chromium v157')}] ({gpm_engine})...", "info")
              if gpm_engine == "firefox":
                  browser = await p.firefox.launch(
                      executable_path=gpm_exe if gpm_exe and os.path.exists(gpm_exe) else None,
                      headless=use_headless,
                      firefox_user_prefs={
                          "dom.webdriver.enabled": False,
                          "useAutomationExtension": False,
                      },
                  )
              else:
                  chr_args = [
                      "--disable-blink-features=AutomationControlled",
                      "--no-sandbox",
                      "--disable-infobars",
                  ]
                  if use_headless:
                      chr_args.extend(["--headless=new", "--hide-scrollbars", "--mute-audio"])
                  else:
                      chr_args.append("--start-maximized")
                  browser = await p.chromium.launch(
                      executable_path=gpm_exe if gpm_exe and os.path.exists(gpm_exe) else None,
                      headless=use_headless,
                      args=chr_args + profile_factory.chrome_launch_args(p_cfg),
                  )

            # Không ép User-Agent nữa: để Chrome khai đúng nền tảng nó đang chạy.
            # Khai macOS trong khi navigator.platform là Linux là một mâu thuẫn tự
            # tạo ra, dễ bị phát hiện hơn là cứ để nguyên.
            context_kwargs = {
                "viewport": {"width": 1440, "height": 900},
                "locale": COUNTRY_LOCALES.get((country or "").strip().upper(), "en-US"),
            }
            if p_cfg.get("timezone"):
                context_kwargs["timezone_id"] = p_cfg["timezone"]
            if p_cfg.get("latitude") is not None and p_cfg.get("longitude") is not None:
                context_kwargs["geolocation"] = {
                    "latitude": float(p_cfg["latitude"]),
                    "longitude": float(p_cfg["longitude"]),
                    "accuracy": float(p_cfg.get("accuracy", 60)),
                }
                context_kwargs["permissions"] = ["geolocation"]
            if proxy_config:
                context_kwargs["proxy"] = proxy_config

            log(
                "Dấu vết kênh: múi giờ "
                f"{context_kwargs.get('timezone_id', 'mặc định')}, ngôn ngữ "
                f"{context_kwargs['locale']}, vị trí {p_cfg.get('city') or 'không đặt'}",
                "info",
            )

            context = profile_context if use_profile_path else await browser.new_context(**context_kwargs)

            # Inject cookies
            if not use_profile_path:
                parsed_cookies = parse_cookie_string(cookie_str)
                await context.add_cookies(parsed_cookies)
                log(f"Đã bơm {len(parsed_cookies)} cookies bảo mật vào phiên duyệt.", "info")

            if use_profile_path and context.pages:
                page = context.pages[0]
                for extra_p in list(context.pages[1:]):
                    try:
                        await extra_p.close()
                    except Exception:
                        pass
            else:
                page = await context.new_page()
        except Exception as exc:
            # Lỗi khi mở trình duyệt/context: dọn Chrome, nhả khoá profile và tắt VPN, tránh tunnel chạy mãi
            if browser is not None:
                try: await browser.close()
                except Exception: pass
            elif profile_context is not None:
                try: await profile_context.close()
                except Exception: pass
            if profile_cm:
                try: profile_cm.__exit__(None, None, None)
                except Exception: pass
            stop_tunnel()
            err = f"Lỗi khởi động trình duyệt đăng: {exc}"
            log(f"❌ {err}", "error")
            mark_task("ERROR", err)
            return {"success": False, "error": err}

        sanitized_video_path: Optional[Path] = None
        try:
            log("Điều hướng tới TikTok Studio: tiktokstudio/upload...", "info")
            try:
                await page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=35000)
                await page.wait_for_timeout(3000)
            except Exception as nav_exc:
                if "tiktokstudio" in (page.url or "").lower():
                    log("⚡ Trang TikTok Studio đã commit HTML (bỏ qua script phụ chậm), tiếp tục...", "warning")
                    try:
                        await page.evaluate("() => window.stop()")
                    except Exception:
                        pass
                    await page.wait_for_timeout(2000)
                else:
                    log(f"🔄 Điều hướng lần 1 chậm ({str(nav_exc).splitlines()[0][:90]}) — thử lại chế độ commit...", "warning")
                    try:
                        await page.goto(UPLOAD_URL, wait_until="commit", timeout=30000)
                        await page.wait_for_timeout(4500)
                    except Exception as nav_exc2:
                        try:
                            from bkt_web import vpn_manager as _vm_fo
                            _bad_conf = str((tunnel or {}).get("conf_rel_path") or vpn_config or "")
                            if _bad_conf:
                                _alt_v = await asyncio.to_thread(_vm_fo.failover_regional_vpn, _bad_conf, country or "KR")
                                if _alt_v and _alt_v.get("rel_path"):
                                    log(f"🔄 Đã đánh dấu dead VPN nghẽn ({_bad_conf}) & xoay sang {_alt_v.get('label', _alt_v['rel_path'])} cho lượt sau", "warning")
                        except Exception:
                            pass
                        raise nav_exc2

            curr_url = page.url
            if use_profile_path and await profile_session.is_logged_out(page):
                # Profile giữ phiên thật của kênh: bị đăng xuất thì thử lại cũng vô ích.
                err = "Phiên hết hạn — cần đăng nhập lại (Chrome profile của kênh)"
                log(f"❌ {err}", "error")
                profile_logged_out = True
                profile_session.mark_session(channel_id, "LOGGED_OUT", "publish")
                mark_task("ERROR", err)
                return {"success": False, "error": err, "no_retry": True, "logged_out": True}
            if "login" in curr_url.lower() or "passport" in curr_url.lower():
                err = "Cookie kênh đã hết hạn hoặc cần xác minh đăng nhập (Login/Verify Required)"
                log(f"❌ {err}", "error")
                mark_task("ERROR", err)
                return {"success": False, "error": err}

            log("Đã truy cập thành công TikTok Studio! Tìm ô tải tệp lên...", "info")
            await _dismiss_blocking_modals(page, log)

            retry_err_btn = page.locator('button:has-text("Thử lại"), button:has-text("Try again")').first
            try:
                if await retry_err_btn.count() > 0 and await retry_err_btn.is_visible():
                    log("🔄 Phát hiện lỗi tải tạm thời trên TikTok Studio — bấm 'Thử lại'...", "warning")
                    await retry_err_btn.click(timeout=5000)
                    await page.wait_for_timeout(5000)
                    await _dismiss_blocking_modals(page, log)
            except Exception:
                pass

            photos_sidecar = Path(f"{video_path}.photos.json")
            photo_files: list[str] = []
            photo_title: str = ""
            if photos_sidecar.is_file():
                try:
                    _pmeta = json.loads(photos_sidecar.read_text(encoding="utf-8"))
                    photo_files = [str(Path(p).resolve()) for p in (_pmeta.get("jpg_paths") or []) if Path(p).is_file()]
                    photo_title = str(_pmeta.get("title") or caption or "").strip()[:85]
                except Exception:
                    photo_files = []

            if photo_files and str(country or "").strip().upper() == "VN":
                log(f"🖼️ Chuyển sang tab 'Ảnh' trên TikTok Studio để đăng trực tiếp {len(photo_files)} hình ảnh...", "info")
                try:
                    await page.wait_for_selector('button[role="tab"], [role="tab"]', state="visible", timeout=25000)
                except Exception:
                    pass
                await _dismiss_blocking_modals(page, log)
                tab_loc = page.locator('button[role="tab"]:has-text("Ảnh"), button[role="tab"]:has-text("Photo"), button[role="tab"]:has-text("Photos"), button[role="tab"]:has-text("Hình ảnh")').first
                for _tab_try in range(3):
                    if await tab_loc.count() > 0:
                        await tab_loc.click(timeout=8000, force=True)
                    else:
                        await page.evaluate("""() => {
                            const tabs = Array.from(document.querySelectorAll('button[role="tab"], [role="tab"]'));
                            if (tabs[1]) tabs[1].click();
                        }""")
                    try:
                        await page.wait_for_selector('input[type="file"][accept*="image"], input[type="file"][multiple]', state="attached", timeout=5000)
                        break
                    except Exception:
                        await page.wait_for_timeout(1500)

            # 3. Find file input (safe against hidden <input type="file"> and detached iframes)
            if photo_files and str(country or "").strip().upper() == "VN":
                file_input = await page.query_selector('input[type="file"][accept*="image"], input[type="file"][multiple]')
            else:
                file_input = await _find_file_input(page, log, timeout_ms=35000, reload_on_stall=True)

            if not file_input:
                if use_profile_path and await profile_session.is_logged_out(page):
                    err = "Phiên hết hạn — cần đăng nhập lại (Chrome profile của kênh)"
                    log(f"❌ {err}", "error")
                    profile_logged_out = True
                    profile_session.mark_session(channel_id, "LOGGED_OUT", "publish")
                    mark_task("ERROR", err)
                    return {"success": False, "error": err, "no_retry": True, "logged_out": True}
                err = "Không tìm thấy nút tải tệp trên giao diện TikTok Studio"
                log(f"❌ {err}", "error")
                await _debug_shot(page, db_path, task_id, channel_id, log, 'no_file_input')
                mark_task("ERROR", err)
                return {"success": False, "error": err}

            upload_file = video_path
            if not photo_files:
                try:
                    from bkt_web import video_sanitizer
                    sanitized_video_path = await asyncio.to_thread(
                        video_sanitizer.sanitize_mp4_for_channel, video_path, channel_id
                    )
                    upload_file = str(sanitized_video_path)
                    if Path(upload_file).resolve() != Path(video_path).resolve():
                        log(f"🧹 Đã khử vân tay metadata MP4 → {Path(upload_file).name}", "info")
                except Exception as san_exc:
                    log(f"Cảnh báo: không khử được metadata MP4 ({san_exc}), dùng bản gốc", "warning")

            async def _set_file_via_cdp_or_handle(inp_handle, fpath) -> None:
                files_list = [str(Path(x).resolve()) for x in fpath] if isinstance(fpath, (list, tuple)) else [str(Path(fpath).resolve())]
                if is_resident_session:
                    try:
                        await inp_handle.evaluate("el => el.setAttribute('data-bkt-upload-target', '1')")
                    except Exception:
                        pass
                    cdp = await page.context.new_cdp_session(page)
                    try:
                        await cdp.send("DOM.enable")
                        flat = await cdp.send("DOM.getFlattenedDocument", {"depth": -1, "pierce": True})
                        target_backend_id = None
                        fallback_backend_id = None
                        for nd in flat.get("nodes") or []:
                            if str(nd.get("nodeName") or "").upper() != "INPUT":
                                continue
                            attrs = nd.get("attributes") or []
                            attr_map = {attrs[i]: attrs[i + 1] for i in range(0, len(attrs) - 1, 2)}
                            if attr_map.get("data-bkt-upload-target") == "1":
                                target_backend_id = nd.get("backendNodeId")
                                break
                            if str(attr_map.get("type") or "").lower() == "file":
                                fallback_backend_id = nd.get("backendNodeId")
                        bid = target_backend_id or fallback_backend_id
                        if bid:
                            await cdp.send("DOM.setFileInputFiles", {"backendNodeId": bid, "files": files_list})
                            return
                    finally:
                        try:
                            await cdp.detach()
                        except Exception:
                            pass
                await inp_handle.set_input_files(files_list if len(files_list) > 1 else files_list[0])

            target_payload = photo_files if photo_files else upload_file
            log(f"Đang nạp {len(photo_files)} file ảnh JPG vào input..." if photo_files else "Đang nạp file video MP4 vào input...", "info")
            try:
                await _set_file_via_cdp_or_handle(file_input, target_payload)
            except Exception:
                # DOM hoặc iframe có thể vừa re-render trong lúc sanitize MP4; lấy lại handle mới.
                file_input = await _find_file_input(page, log, timeout_ms=10000, reload_on_stall=False)
                if not file_input:
                    raise
                await _set_file_via_cdp_or_handle(file_input, target_payload)
            log("Đã gửi bộ ảnh JPG. Chờ TikTok xử lý tải lên..." if photo_files else "Đã gửi tệp MP4. Chờ TikTok xử lý tải lên...", "info")

            # Wait for upload progress
            if photo_files and str(country or "").strip().upper() == "VN":
                want_vi = f"Đã tải lên {len(photo_files)} ảnh"
                want_en = f"{len(photo_files)} photos uploaded"
                for _pw in range(45):
                    _btxt = await page.locator("body").inner_text()
                    if want_vi in _btxt or want_en in _btxt:
                        break
                    await page.wait_for_timeout(1000)
                await page.wait_for_timeout(2000)
            else:
                await page.wait_for_timeout(2500)
            await _dismiss_blocking_modals(page, log)
            if photo_files and photo_title:
                try:
                    t_inp = page.locator('input[placeholder*="tiêu đề" i], input[placeholder*="title" i], input[class*="titleInput" i]').first
                    if await t_inp.count() > 0 and await t_inp.is_visible():
                        await t_inp.click()
                        await t_inp.fill(photo_title)
                except Exception:
                    pass
            log("Đang thiết lập Caption & Bộ Hashtags hot trend...", "info")

            # Try locating caption editor
            caption_el = await _find_caption_editor(page, log, timeout_ms=15000)

            try:
                from bkt_web import ninesnier_parity as _np_v203
                _m_cfg = _np_v203.get_studio_music_config(Path(db_path)) if db_path else _np_v203.get_studio_music_config()
                _m_track = _np_v203.pick_studio_music_track(_m_cfg)
                if _m_track and not photo_files:  # bộ ảnh VN đã tự gắn nhạc riêng
                    log(f"🎵 [v2.0.3] Đang gắn nhạc thư viện TikTok Studio: {_m_track.get('title')} — {_m_track.get('author')}...", "info")
                    await _np_v203.apply_music_in_tiktok_studio_page(
                        page,
                        _m_track,
                        music_volume=int(_m_cfg.get("music_volume") or 0),
                        original_volume=int(_m_cfg.get("original_volume") or 0),
                        log_fn=log,
                    )
                    caption_el = await _find_caption_editor(page, log, timeout_ms=10000) or caption_el
            except Exception as _mus_exc:
                log(f"⚠️ Gắn nhạc TikTok Studio (v2.0.3) bỏ qua: {_mus_exc}", "warning")
                # Trình sửa âm thanh có thể còn mở và che caption/nút Đăng.
                try:
                    await page.keyboard.press("Escape")
                    await _dismiss_blocking_modals(page, log)
                except Exception:
                    pass


            if caption_el:
                try:
                    await caption_el.click(timeout=6000)
                except Exception:
                    # Hộp thoại hoặc lớp phủ tiến trình tải 99% có thể chặn hit-test.
                    await _dismiss_blocking_modals(page, log)
                    try:
                        await caption_el.click(timeout=5000, force=True)
                    except Exception:
                        await caption_el.evaluate("el => el.focus()")
                await page.wait_for_timeout(500)
                # TikTok điền sẵn tên file vào mô tả. "Meta+A" chỉ chọn hết trên macOS; VPS là Linux
                # nên trước đây tên file bị giữ lại và caption dính vào sau nó.
                expected = " ".join(full_caption.split())
                e_norm = re.sub(r"[^\w]", "", expected).lower()
                written = ""
                w_norm = ""
                for _cap_try in range(2):
                    for combo in ("ControlOrMeta+A", "Control+A", "Meta+A"):
                        await page.keyboard.press(combo)
                        await page.keyboard.press("Backspace")
                        await page.wait_for_timeout(200)
                        if not ((await caption_el.inner_text()) or "").strip():
                            break
                    await _type_caption(page, full_caption)
                    await page.keyboard.type(" ", delay=25)  # đóng danh sách gợi ý hashtag vừa gõ
                    await page.wait_for_timeout(600)
                    written = " ".join(((await caption_el.inner_text()) or "").split())
                    w_norm = re.sub(r"[^\w]", "", written).lower()
                    if written.startswith(expected[:40]) or (w_norm and (w_norm.startswith(e_norm[:12]) or e_norm[:10] in w_norm)):
                        break
                    await caption_el.click(timeout=5000)
                    await page.wait_for_timeout(400)
                if not written.startswith(expected[:40]) and (not w_norm or (not w_norm.startswith(e_norm[:12]) and e_norm[:10] not in w_norm)):
                    err = "Mô tả trên TikTok không khớp caption đã điền — dừng, không đăng"
                    log(f"❌ {err}: {written[:120]!r}", "error")
                    await _debug_shot(page, db_path, task_id, channel_id, log, "caption_mismatch")
                    mark_task("ERROR", err)
                    return {"success": False, "error": err}
                log(f"Đã điền nội dung caption thành công ({len(full_caption)} ký tự).", "info")
            else:
                log("Cảnh báo: Không thể tự động điền caption vào ô nhập", "warning")

            if photo_files and str(country or "").strip().upper() == "VN":
                try:
                    snd_btn = page.locator('button:has-text("Thêm âm thanh"), button:has-text("Add sound"), button:has-text("음악 추가")').first
                    if await snd_btn.count() > 0:
                        await snd_btn.scroll_into_view_if_needed()
                        await snd_btn.click(force=True)
                        try:
                            await page.wait_for_selector('button.MusicPickerView__addButton, button:has-text("Use"), button:has-text("Dùng")', state="visible", timeout=12000)
                        except Exception:
                            await page.wait_for_timeout(3000)
                        use_btns = page.locator('button.MusicPickerView__addButton, [role="dialog"] button:has-text("Use"), [role="dialog"] button:has-text("Dùng")')
                        u_cnt = await use_btns.count()
                        if u_cnt > 0:
                            pick_idx = (int(task_id or time.time())) % min(u_cnt, 15)
                            await use_btns.nth(pick_idx).scroll_into_view_if_needed()
                            await use_btns.nth(pick_idx).click(force=True)
                            await page.wait_for_timeout(1800)
                            log(f"🎵 Đã tự động gắn nhạc nền thịnh hành (#{pick_idx + 1}/{u_cnt}) cho bộ ảnh.", "info")
                        else:
                            await page.evaluate("""() => {
                                const svgs = Array.from(document.querySelectorAll('[role="dialog"] svg, .TUXModal svg'));
                                if (svgs.length) { const b = svgs[0].closest('button, div[role="button"]') || svgs[0].parentElement; if (b) b.click(); }
                            }""")
                            await page.wait_for_timeout(800)
                except Exception as snd_exc:
                    log(f"⚠️ Không gắn được nhạc nền tự động: {snd_exc}", "warning")

            log("Đang theo dõi tiến trình kiểm duyệt bản quyền âm thanh (Content Check)...", "info")
            await page.wait_for_timeout(2500)

            await _dismiss_blocking_modals(page, log)
            if ai_generated and not should_label_ai(ai_generated):
                log("Không bật nhãn 'AI-generated content' (đã tắt theo cấu hình).", "info")
            ai_generated = should_label_ai(ai_generated)
            if ai_generated:
                await _enable_ai_label(page, log)
            await _dismiss_blocking_modals(page, log)

            if native_schedule_ts and int(native_schedule_ts) > int(time.time()) + 900:
                scheduled_ok = await _set_native_tiktok_schedule(
                    page,
                    int(native_schedule_ts),
                    context_kwargs.get("timezone_id", "Europe/Berlin"),
                    log,
                )
                if not scheduled_ok:
                    if int(native_schedule_ts) > int(time.time()) + 1800:
                        log(
                            "⏳ Kênh chưa mở tính năng hẹn giờ gốc trên TikTok Studio (nút 예약/Schedule đang khoá) — "
                            "chuyển sang Scheduler hệ thống tự đăng đúng giờ hẹn.",
                            "warning",
                        )
                        return {
                            "success": False,
                            "deferred_until_schedule": int(native_schedule_ts),
                            "error": "Chờ tới giờ hẹn trên hệ thống",
                        }
                    log("⚠️ Kênh chưa mở nút Schedule gốc nhưng đã sát giờ hẹn — tiến hành đăng trực tiếp.", "warning")

            # Look for Post / Publish button
            # KHÔNG dùng has-text("Post"): nó khớp cả mục "Posts" ở menu trái — bấm vào đó TikTok
            # hỏi "Are you sure that you want to exit?" và video không bao giờ được đăng (25/09).
            post_btn = await _find_post_button(page)
            if post_btn:
                info = await post_btn.evaluate("b => (b.getAttribute('data-e2e') || '') + ' | ' + (b.innerText || '').trim()")
                log(f"Nút Đăng được chọn: {info}", "info")

            if post_btn:
                ready = False
                for wait_i in range(320):
                    if wait_i > 0 and wait_i % 5 == 0:
                        fresh_btn = await _find_post_button(page)
                        if fresh_btn:
                            post_btn = fresh_btn
                    if wait_i > 0 and wait_i % 10 == 0:
                        await _dismiss_blocking_modals(page, log)
                    try:
                        aria_dis = await post_btn.get_attribute("aria-disabled")
                        if await post_btn.is_enabled() and str(aria_dis or "").lower() != "true":
                            ready = True
                            break
                    except Exception:
                        pass
                    await page.wait_for_timeout(1000)
                if not ready:
                    err = "TikTok chưa hoàn tất xử lý video sau 320 giây"
                    log(f"❌ {err}", "error")
                    await _debug_shot(page, db_path, task_id, channel_id, log, 'not_ready')
                    mark_task("ERROR", err)
                    return {"success": False, "error": err}
                if dry_run:
                    shot = screenshot_path or str(Path(db_path).resolve().parent / "storage" / "publish_dryrun" / f"dryrun_{channel_id}_{int(time.time())}.png")
                    Path(shot).parent.mkdir(parents=True, exist_ok=True)
                    await page.screenshot(path=shot, full_page=True)
                    log(f"🧪 Chạy khô: đã tải video, điền caption{', bật nhãn AI' if ai_generated else ''} — DỪNG trước khi bấm Đăng.", "success")
                    return {"success": True, "dry_run": True, "message": "Chạy khô xong, chưa đăng", "screenshot": shot}
                log("Đã tìm thấy nút Đăng Bài! Tiến hành kích hoạt Đăng...", "info")
                if task_id:
                    # Mốc "đã bấm Đăng": từ đây mọi lỗi đều có thể là video đã lên → không tự thử lại.
                    conn = connect_db(db_path)
                    conn.execute("UPDATE upload_tasks SET clicked_post_at=? WHERE id=?", (int(time.time()), task_id))
                    conn.commit()
                    conn.close()
                post_was_clicked = True
                await _debug_shot(page, db_path, task_id, channel_id, log, "pre_post")
                try:
                    from bkt_web import ninesnier_parity as _np_post
                    if not await _np_post.click_tiktok_studio_post_button_inpage(page):
                        await post_btn.click()
                except Exception:
                    await post_btn.click()
                confirmed = False
                for second in range(1, 31):
                    await page.wait_for_timeout(1000)
                    if second in (1, 2, 4, 6):
                        try:
                            post_now_btn = page.locator('[role="dialog"] button, [data-testid="tux-web-modal"] button, .TUXModal button, button').filter(
                                has_text=re.compile(r"^(Post now|Jetzt posten|Jetzt veröffentlichen|Jetzt planen|Schedule now|Weiter und planen|Đăng ngay|Lên lịch ngay|Tiếp tục và lên lịch|Cho phép|Allow|Publier maintenant|Publicar ahora|今すぐ投稿|지금 게시)$", re.I)
                            ).first
                            if await post_now_btn.count() > 0 and await post_now_btn.is_visible():
                                await post_now_btn.click(timeout=3000)
                                log("Đã bấm nút xác nhận 'Post now / Jetzt veröffentlichen' trong hộp thoại Content Check!", "info")
                        except Exception:
                            pass
                    if second in (3, 8, 15):
                        # Chuỗi ảnh sau khi bấm Đăng: TikTok đăng xong sẽ chuyển sang trang Posts.
                        log(f"Sau khi bấm Đăng {second}s — URL: {page.url}", "info")
                        await _debug_shot(page, db_path, task_id, channel_id, log, f"post_{second:02d}s")
                    if _post_is_confirmed(page.url):
                        confirmed = True
                        break
                    body_text = (await page.locator("body").inner_text()).lower()
                    if _post_is_confirmed(page.url, body_text):
                        confirmed = True
                        break

                await _debug_shot(page, db_path, task_id, channel_id, log, "post_done" if confirmed else "post_timeout")
                if confirmed:
                    log("✅ TikTok đã xác nhận tiếp nhận video.", "success")
                    video_url = await _published_video_url(page, full_caption, log, wait_seconds=6)
                    mark_task("SUCCESS", result_url=video_url or page.url)
                    if video_url and task_id and not dry_run:
                        conn = connect_db(db_path)
                        conn.execute("UPDATE upload_tasks SET published_video_id=? WHERE id=?",
                                     (video_url.rstrip("/").split("/")[-1], task_id))
                        conn.commit()
                        conn.close()
                    return {"success": True, "message": "TikTok đã xác nhận tiếp nhận video!", "result_url": video_url or page.url,
                            "video_url": video_url}

                err = ("Đã bấm Đăng nhưng chưa nhận được xác nhận từ TikTok — video CÓ THỂ đã lên. "
                       "Kiểm tra kênh rồi bấm 'Đã lên' hoặc 'Thử lại'.")
                log(f"⚠️ {err}", "warning")
                mark_task("NEEDS_CHECK", err)
                return {"success": False, "error": err, "clicked": True, "needs_check": True}
            else:
                err = "Không tìm thấy nút Đăng sau khi tải video"
                try:
                    page_text = await page.locator("body").inner_text()
                except Exception:
                    page_text = ""
                # TikTok im lặng bỏ file dài hơn giới hạn của acc (acc mới: "동영상 길이: 1분"): thử lại lần nào cũng vậy.
                over_limit = locals().get("duration", 0) > 60 and bool(ONE_MINUTE_LIMIT.search(page_text))
                if over_limit:
                    err += f" — tài khoản chỉ cho video ≤ 1 phút, video dài {duration:.0f}s (không tự thử lại)"
                log(f"❌ {err}", "error")
                await _debug_shot(page, db_path, task_id, channel_id, log, 'no_post_button')
                mark_task("ERROR", err)
                return {"success": False, "error": err, "no_retry": over_limit}

        except Exception as e:
            err_raw = str(e)
            err_low = err_raw.lower()
            browser_closed = any(
                k in err_low
                for k in (
                    "target page, context or browser has been closed",
                    "browser has been closed",
                    "context or browser has been closed",
                    "targetclosederror",
                    "connection closed",
                )
            )
            if browser_closed:
                profile_logged_out = True  # bỏ qua write_back trên context đã đóng
            err = f"Lỗi trong quá trình đăng bài: {err_raw}"
            if browser_closed and not post_was_clicked:
                log(f"⚠️ Phiên trình duyệt đóng đột ngột trước khi bấm Đăng ({err_raw.splitlines()[0][:90]}) — tự động hoàn lượt & khởi chạy lại.", "warning")
                return {
                    "success": False,
                    "deferred": True,
                    "browser_closed": True,
                    "error": err,
                }
            log(f"❌ {err}", "error")
            if not browser_closed:
                await _debug_shot(page, db_path, task_id, channel_id, log)
            if post_was_clicked:
                # Bất kỳ lỗi nào sau mốc click đều là trạng thái không chắc chắn:
                # video có thể đã lên dù Playwright không đọc được redirect/toast.
                # Tuyệt đối không để scheduler tự xếp lại và đăng trùng.
                uncertain = f"Lỗi sau khi đã bấm Đăng: {err_raw}"
                mark_task("NEEDS_CHECK", uncertain)
                return {
                    "success": False,
                    "error": uncertain,
                    "clicked": True,
                    "needs_check": True,
                }
            mark_task("ERROR", err)
            return {"success": False, "error": err}
        finally:
            if use_profile_path and not profile_logged_out:
                try:
                    if await asyncio.wait_for(profile_session.write_back(channel_id, context), timeout=6.0):
                        profile_session.mark_session(channel_id, "OK", "publish")
                except Exception as exc:
                    log(f"Cảnh báo: không ghi ngược cookie ({exc})", "warning")
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    pass
            elif profile_context is not None and not is_resident_session:
                try:
                    await profile_context.close()
                except Exception:
                    pass
            # Phiên Chrome thường trú phải sống qua các lần đăng (AGENTS.md mục 3); nếu bị đóng đột ngột thì dọn sạch lock.
            if profile_dir and (not is_resident_session or profile_logged_out):
                try:
                    profile_session.stop_resident_session(Path(profile_dir))
                except Exception:
                    pass
            if profile_cm:
                try:
                    profile_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if sanitized_video_path is not None:
                try:
                    from bkt_web import video_sanitizer
                    video_sanitizer.cleanup_sanitized_mp4(sanitized_video_path, video_path)
                except Exception:
                    pass
            log("Đã đóng phiên duyệt và giải phóng toàn bộ tiến trình Chrome an toàn.", "info")
            stop_tunnel()
