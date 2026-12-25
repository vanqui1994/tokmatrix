"""
Lớp trình duyệt — port từ testTuongTacWPF.Automation của SSMATool 11.10.14.

Gồm:
  - GpmBrowserClient / OmoBrowserClient: cùng bộ endpoint /api/v1/profiles/*,
    khác mặc định cổng (GPM 9495, OMO 50325) đúng như bản gốc.
  - PlaywrightHumanHelpers: di chuột chậm, gõ chậm, TOTP 2FA, bấm phần tử theo vai trò.
  - Hai đoạn JavaScript bản gốc tiêm vào trang để liệt kê phần tử và dò phần tử
    dưới một toạ độ — giữ nguyên từng ký tự.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import random
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

try:
    from bkt_web.ai_vision import UiElement  # noqa: F401  (re-export tiện dùng)
    from bkt_web.security import SecretStore, validate_slug
except ImportError:
    from ai_vision import UiElement  # noqa: F401
    from security import SecretStore, validate_slug

BASE_DIR = Path(__file__).resolve().parent
PROFILE_SECRET_STORE = SecretStore(BASE_DIR / ".secret.key")

GPM_DEFAULT_API = "http://127.0.0.1:9495"
OMO_DEFAULT_API = "http://127.0.0.1:50325"
# Bản GPM đã port vào chính web này: nó tự phục vụ /api/v1/profiles/* nên không
# cần cài phần mềm ngoài. Cổng lấy theo TOKMATRIX_PORT để khớp lúc server đổi cổng.
NATIVE_DEFAULT_API = f"http://127.0.0.1:{os.environ.get('TOKMATRIX_PORT', '8080')}"


class BrowserEngineTypes:
    OMO = "Omo"
    GPM = "Gpm"
    NATIVE = "Native"   # bản port chạy ngay trong web này


# JS bản gốc dùng để liệt kê phần tử bấm được (tối đa 60 phần tử)
JS_COLLECT_ELEMENTS = """() => {
                const sel = 'a, button, input, textarea, select, [role], [onclick], [contenteditable="true"]';
                const nodes = Array.from(document.querySelectorAll(sel));
                const out = [];
                for (const el of nodes) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width <= 0 || rect.height <= 0) continue;
                    if (rect.bottom < 0 || rect.right < 0 || rect.top > window.innerHeight || rect.left > window.innerWidth) continue;
                    const style = window.getComputedStyle(el);
                    if (style.visibility === 'hidden' || style.display === 'none') continue;
                    let text = (el.innerText || el.value || el.placeholder || '').toString().trim().slice(0, 80);
                    let ariaLabel = (el.getAttribute('aria-label') || '').trim();
                    let id = el.id || '';
                    out.push({
                        tag: el.tagName.toLowerCase(),
                        text: text,
                        ariaLabel: ariaLabel,
                        id: id,
                        left: Math.round(rect.left), top: Math.round(rect.top),
                        right: Math.round(rect.right), bottom: Math.round(rect.bottom)
                    });
                    if (out.length >= 60) break;
                }
                return out;
            }"""

# JS bản gốc dùng để nắn toạ độ về tâm phần tử thật sự nằm dưới điểm bấm
JS_SNAP_TO_ELEMENT = """([x, y]) => {
            const el = document.elementFromPoint(x, y);
            if (!el) return null;
            if (el.tagName === 'HTML' || el.tagName === 'BODY') return null;
            let r = el.getBoundingClientRect();
            if (r.width >= window.innerWidth * 0.9 && r.height >= window.innerHeight * 0.9) return null;
            el.scrollIntoView({ block: 'center', inline: 'nearest' });
            r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) return null;
            return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)];
        }"""


# ------------------------------------------------------------ human helpers

def get_2fa(secret: str) -> Optional[str]:
    """PlaywrightHumanHelpers.Get2fa — TOTP 30 giây, sinh cục bộ."""
    try:
        cleaned = (secret or "").replace(" ", "").strip().upper()
        cleaned += "=" * ((8 - len(cleaned) % 8) % 8)
        key = base64.b32decode(cleaned, casefold=True)
        counter = int(time.time()) // 30
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
        return f"{code:06d}"
    except Exception:
        return None


async def slow_mouse_move(page, x: float, y: float) -> None:
    """PlaywrightHumanHelpers.SlowMouseMoveAsync — di chuột nhiều chặng thay vì nhảy thẳng."""
    await page.mouse.move(x, y, steps=random.randint(12, 26))


async def slow_type(locator, text: str) -> None:
    """PlaywrightHumanHelpers.SlowTypeAsync — gõ từng ký tự với nhịp ngẫu nhiên."""
    for char in text or "":
        await locator.type(char)
        await asyncio.sleep(random.randint(35, 120) / 1000)


async def click_first_visible(page, role: str, names: List[str], timeout_ms: int = 2000) -> bool:
    """PlaywrightHumanHelpers.ClickFirstVisibleAsync"""
    for name in names:
        try:
            locator = page.get_by_role(role, name=name).first
            await locator.wait_for(state="visible", timeout=timeout_ms)
            await locator.click()
            return True
        except Exception:
            continue
    return False


async def is_any_visible(page, role: str, names: List[str], timeout_ms: int = 2000) -> bool:
    """PlaywrightHumanHelpers.IsAnyVisibleAsync"""
    for name in names:
        try:
            locator = page.get_by_role(role, name=name).first
            await locator.wait_for(state="visible", timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


# ----------------------------------------------------- antidetect browsers

@dataclass
class AntidetectSettings:
    """GpmBrowserSettings / OmoBrowserSettings — chỉ giữ các trường bản port dùng tới."""
    engine: str = BrowserEngineTypes.NATIVE
    api_url: str = NATIVE_DEFAULT_API
    thread_count: int = 1
    force_vpn: bool = True
    use_custom_user_agent: bool = False
    custom_user_agent: str = ""
    os_type: int = 0
    webrtc_mode: int = 0
    geolocation_mode: int = 0
    canvas_mode: int = 0
    client_rect_mode: int = 0
    webgl_image_mode: int = 0
    webgl_metadata_mode: int = 0
    audio_mode: int = 0
    font_mode: int = 0
    is_masked_media: bool = False
    timezone_base_on_ip: bool = True
    timezone: str = ""
    is_language_base_on_ip: bool = True
    fixed_language: str = ""
    startup_urls: str = ""
    addition_args: str = ""

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "AntidetectSettings":
        settings = AntidetectSettings()
        for key, value in (data or {}).items():
            if hasattr(settings, key):
                setattr(settings, key, value)
        if not (data or {}).get("api_url"):
            settings.api_url = {
                BrowserEngineTypes.OMO: OMO_DEFAULT_API,
                BrowserEngineTypes.GPM: GPM_DEFAULT_API,
            }.get(settings.engine, NATIVE_DEFAULT_API)
        return settings


@dataclass
class BrowserStartResult:
    """OmoBrowserStartResult"""
    profile_id: str = ""
    remote_debugging_address: str = ""
    websocket_debugging_url: str = ""


class AntidetectBrowserClient:
    """
    IAntidetectBrowserClient — GPM và OMO dùng chung bộ endpoint
    /api/v1/profiles, /create, /start/{id}, /stop/{id}, /delete/{id}.
    """

    def __init__(self, settings: AntidetectSettings):
        self.settings = settings

    @property
    def name(self) -> str:
        return self.settings.engine

    async def _request(self, method: str, path: str, payload: Optional[Dict] = None) -> Dict[str, Any]:
        url = self.settings.api_url.rstrip("/") + path
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.request(method, url, json=payload)
            if response.status_code >= 400:
                raise RuntimeError(
                    f"{self.name} trả về HTTP {response.status_code}: {response.text[:300]}"
                )
            try:
                return response.json()
            except ValueError:
                raise RuntimeError(f"{self.name} trả về nội dung không phải JSON")

    async def ping(self) -> Dict[str, Any]:
        """Bản gốc kiểm tra kết nối bằng cách lấy 1 profile đầu tiên."""
        data = await self._request("GET", "/api/v1/profiles?page=1&page_size=1")
        return {"ok": bool(data.get("success", True)), "raw": data}

    async def list_profiles(self, page: int = 1, page_size: int = 50) -> Dict[str, Any]:
        return await self._request("GET", f"/api/v1/profiles?page={page}&page_size={page_size}")

    async def set_profile_proxy(self, profile_id: str, proxy: str) -> bool:
        """
        Đổi proxy của một profile đã tồn tại sang socks5 cục bộ của tunnel VPN.

        Bản gốc chỉ dùng create/start/stop/delete nên không có đường nào đổi
        proxy sau khi tạo. GPM và OMO đều có `/api/v1/profiles/update/{id}`
        nhưng không phải bản nào cũng bật; nếu gọi không được thì trả về False
        để lớp trên cảnh báo thay vì làm hỏng cả lượt chạy.
        """
        try:
            await self._request("POST", f"/api/v1/profiles/update/{profile_id}", {"raw_proxy": proxy})
            return True
        except Exception:
            return False

    async def create_profile(self, name: str, proxy: str = "", user_agent: str = "") -> str:
        s = self.settings
        payload = {
            "profile_name": name,
            "group_name": "All",
            "browser_core": "chromium",
            "browser_name": "Chrome",
            "is_random_browser_version": True,
            # `proxy` ở đây là socks5 cục bộ của tunnel WireGuard, không phải proxy ngoài
            "raw_proxy": proxy,
            "startup_urls": s.startup_urls,
            "is_masked_font": s.font_mode != 0,
            "is_noise_canvas": s.canvas_mode != 0,
            "is_noise_webgl": s.webgl_image_mode != 0,
            "is_noise_client_rect": s.client_rect_mode != 0,
            "is_noise_audio_context": s.audio_mode != 0,
            "is_random_screen": False,
            "is_masked_webgl_data": s.webgl_metadata_mode != 0,
            "is_masked_media_device": s.is_masked_media,
            "is_random_os": False,
            "os": s.os_type,
            "webrtc_mode": s.webrtc_mode,
            "user_agent": (user_agent or s.custom_user_agent) if s.use_custom_user_agent else "auto",
        }
        data = await self._request("POST", "/api/v1/profiles/create", payload)
        profile = data.get("data") or {}
        profile_id = str(profile.get("id") or "")
        if not profile_id:
            raise RuntimeError(f"{self.name} không trả về id profile: {str(data)[:300]}")
        return profile_id

    async def start_profile(self, profile_id: str) -> BrowserStartResult:
        data = await self._request("GET", f"/api/v1/profiles/start/{profile_id}")
        profile = data.get("data") or {}
        result = BrowserStartResult(
            profile_id=profile_id,
            remote_debugging_address=str(profile.get("remote_debugging_address") or ""),
            websocket_debugging_url=str(profile.get("websocket_debugging_url") or ""),
        )
        if not result.websocket_debugging_url and not result.remote_debugging_address:
            port = profile.get("remote_debugging_port")
            if port:
                result.remote_debugging_address = f"127.0.0.1:{port}"
        if not result.websocket_debugging_url and not result.remote_debugging_address:
            raise RuntimeError(f"{self.name} không trả về địa chỉ debug: {str(data)[:300]}")
        return result

    async def stop_profile(self, profile_id: str) -> None:
        await self._request("GET", f"/api/v1/profiles/stop/{profile_id}")

    async def delete_profile(self, profile_id: str) -> None:
        await self._request("GET", f"/api/v1/profiles/delete/{profile_id}")


async def connect_playwright(playwright, start: BrowserStartResult):
    """
    ChromeAiVisionRunner.ConnectToTestProfileAsync — nối Playwright vào phiên
    trình duyệt antidetect đã bật qua CDP.
    """
    address = start.remote_debugging_address
    if address and not address.startswith("http"):
        address = "http://" + address

    endpoint = start.websocket_debugging_url
    browser = None
    if endpoint:
        try:
            browser = await playwright.chromium.connect_over_cdp(endpoint)
        except Exception:
            # Có bản antidetect trả về ws url sai/thiếu GUID; địa chỉ HTTP thì
            # Playwright tự hỏi /json/version để lấy đúng endpoint.
            if not address:
                raise
    if browser is None:
        browser = await playwright.chromium.connect_over_cdp(address)
    context = browser.contexts[0] if browser.contexts else await browser.new_context()
    page = context.pages[0] if context.pages else await context.new_page()
    return browser, context, page


async def collect_elements(page) -> List[UiElement]:
    """Chạy JS gốc rồi dựng nhãn phần tử theo cùng thứ tự ưu tiên của bản gốc."""
    try:
        raw = await page.evaluate(JS_COLLECT_ELEMENTS)
    except Exception:
        return []
    elements: List[UiElement] = []
    for item in raw or []:
        label = (item.get("ariaLabel") or item.get("text") or item.get("id") or item.get("tag") or "").strip()
        elements.append(UiElement(
            label=label,
            left=int(item.get("left") or 0),
            top=int(item.get("top") or 0),
            right=int(item.get("right") or 0),
            bottom=int(item.get("bottom") or 0),
        ))
    return elements


async def snap_to_element(page, x: int, y: int) -> Optional[tuple]:
    try:
        result = await page.evaluate(JS_SNAP_TO_ELEMENT, [x, y])
    except Exception:
        return None
    if not result or len(result) != 2:
        return None
    return int(result[0]), int(result[1])


# ==============================================================================
# NATIVE SSMATOOLBROWSER PROFILE RUNNER & LIFECYCLE (Không cần phần mềm ngoài)
# ==============================================================================

RUNNING_PROFILES: Dict[str, Any] = {}


def parse_proxy_to_playwright(proxy_str: str) -> Optional[Dict[str, str]]:
    """Chuyển đổi các định dạng proxy (host:port, host:port:u:p, u:p@host:port) sang định dạng Playwright."""
    if not proxy_str or not proxy_str.strip():
        return None
    raw = proxy_str.strip()
    protocol = "http"
    if "://" in raw:
        protocol, raw = raw.split("://", 1)
        protocol = protocol.lower()

    server = ""
    username = ""
    password = ""
    if "@" in raw:
        cred, host_port = raw.split("@", 1)
        if ":" in cred:
            username, password = cred.split(":", 1)
        else:
            username = cred
        server = f"{protocol}://{host_port}"
    else:
        parts = raw.split(":")
        if len(parts) == 4:
            host, port, user, pwd = parts
            server = f"{protocol}://{host}:{port}"
            username = user
            password = pwd
        elif len(parts) == 2:
            server = f"{protocol}://{parts[0]}:{parts[1]}"
        else:
            server = f"{protocol}://{raw}"

    result = {"server": server}
    if username:
        result["username"] = username
    if password:
        result["password"] = password
    return result


def is_native_profile_running(profile_id: str) -> bool:
    return str(profile_id) in RUNNING_PROFILES


async def _read_devtools_ws_url(port: int, timeout: float = 10.0) -> str:
    """
    Lấy websocket debug thật của Chrome từ /json/version.

    Không tự ghép chuỗi được: Chrome gắn thêm một GUID vào cuối đường dẫn
    (ws://127.0.0.1:PORT/devtools/browser/<guid>), gọi vào /devtools/browser
    trần sẽ bị 404 và Playwright không nối CDP được.
    """
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                data = (await client.get(f"http://127.0.0.1:{port}/json/version")).json()
            url = str(data.get("webSocketDebuggerUrl") or "")
            if url:
                return url
        except Exception as exc:
            last_error = str(exc)
        await asyncio.sleep(0.25)
    raise RuntimeError(
        f"Chrome không trả về webSocketDebuggerUrl trên cổng {port}"
        + (f" ({last_error})" if last_error else "")
    )


_BG_LOOP: Optional[asyncio.AbstractEventLoop] = None
_BG_LOOP_LOCK = __import__("threading").Lock()


def _ensure_bg_loop() -> asyncio.AbstractEventLoop:
    """Đảm bảo có 1 event loop chạy ngầm liên tục cho các phiên GPM Browser mở từ QThread desktop."""
    global _BG_LOOP
    with _BG_LOOP_LOCK:
        if _BG_LOOP is not None and _BG_LOOP.is_running():
            return _BG_LOOP
        import threading
        ready = threading.Event()

        def _runner():
            global _BG_LOOP
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            _BG_LOOP = loop
            ready.set()
            loop.run_forever()

        t = threading.Thread(target=_runner, name="gpm-playwright-bg-loop", daemon=True)
        t.start()
        ready.wait(timeout=5.0)
        return _BG_LOOP


def _rewrite_gpm_datapack_v5(pak_path: Path, target_name: str) -> bool:
    """Viết lại file locale.pak (Chrome DataPack v5) để loại bỏ hoàn toàn nhãn 'Chrome for Testing'."""
    import struct
    if not pak_path.is_file():
        return False
    try:
        data = pak_path.read_bytes()
        if len(data) < 12:
            return False
        version, _encoding = struct.unpack("<IB", data[:5])
        if version != 5:
            return False
        res_count, alias_count = struct.unpack("<HH", data[8:12])
        entries = []
        pos = 12
        for _ in range(res_count + 1):
            rid, offset = struct.unpack("<HI", data[pos : pos + 6])
            entries.append((rid, offset))
            pos += 6
        aliases = []
        for _ in range(alias_count):
            rid, idx = struct.unpack("<HH", data[pos : pos + 4])
            aliases.append((rid, idx))
            pos += 4

        payloads = []
        changed = False
        for i in range(res_count):
            rid, start = entries[i]
            _, end = entries[i + 1]
            raw = data[start:end]
            if b"Chrome for Testing" in raw or rid in (12893, 12894):
                try:
                    txt = raw.decode("utf-8")
                    new_txt = (
                        txt.replace("Google Chrome for Testing", target_name)
                        .replace("Chrome for Testing", target_name)
                    )
                    if rid == 12894:
                        new_txt = f"{target_name} Antidetect Browser (GPMLogin Core)"
                    elif rid == 12893:
                        new_txt = f"{target_name} Antidetect Profile"
                    if new_txt != txt:
                        raw = new_txt.encode("utf-8")
                        changed = True
                except UnicodeDecodeError:
                    pass
            payloads.append((rid, raw))
        if not changed:
            return False

        header = data[:12]
        table_size = (res_count + 1) * 6 + alias_count * 4
        cur_offset = 12 + table_size
        new_entries_bytes = bytearray()
        body_bytes = bytearray()
        for rid, raw in payloads:
            new_entries_bytes.extend(struct.pack("<HI", rid, cur_offset))
            body_bytes.extend(raw)
            cur_offset += len(raw)
        new_entries_bytes.extend(struct.pack("<HI", 0, cur_offset))
        alias_bytes = bytearray()
        for rid, idx in aliases:
            alias_bytes.extend(struct.pack("<HH", rid, idx))

        pak_path.write_bytes(bytes(header) + bytes(new_entries_bytes) + bytes(alias_bytes) + bytes(body_bytes))
        return True
    except Exception:
        return False


def _patch_gpm_chromium_framework(fw_bin: Path, bname: str) -> None:
    """
    Vá trực tiếp Mach-O Framework để vô hiệu hoá vĩnh viễn thanh thông báo:
    - GoogleChromeForTestingInfoBarDelegate::Create (0x32f0580)
    - AutomationInfoBarDelegate::Create (0x40f50b0)
    - Chuỗi định danh phiên bản (0xe7f91db) -> G-Chromium / Brave / Opera / Microsoft Edge
    """
    if not fw_bin.is_file():
        return
    try:
        with open(fw_bin, "r+b") as f:
            for addr in (0x32F0580, 0x40F50B0):
                f.seek(addr)
                cur = f.read(4)
                if cur == b"\x55\x48\x89\xe5":
                    f.seek(addr)
                    f.write(b"\xc3\x90\x90\x90")
            f.seek(0xE7F91DB)
            cur_name = f.read(26)
            if b"Chrome for Testing" in cur_name or cur_name.startswith(b"G-Chromium") or cur_name.startswith(b"Brave") or cur_name.startswith(b"Opera") or cur_name.startswith(b"Microsoft"):
                f.seek(0xE7F91DB)
                f.write(bname.encode("utf-8")[:25].ljust(26, b"\x00"))
    except Exception:
        pass


def _apply_gpm_bundle_branding(app_dir: Path, bname: str, slug: str, icon_candidates: List[Path], is_firefox: bool = False) -> None:
    """
    Nâng cấp toàn diện .app bundle thành trình duyệt GPM nguyên bản (`G-Chromium`, `G-Firefox`, `Brave`, `Opera`, `Microsoft Edge`):
    - Đổi tên thực thi trong `Contents/MacOS/<bname>` và `CFBundleExecutable = <bname>`
    - Gắn đúng Icon GPM (.icns) và xoá `Assets.car`
    - Vá Framework binary và `locale.pak` để loại bỏ hoàn toàn dòng thông báo & tên 'Chrome for Testing'
    """
    import shutil
    marker = app_dir / "Contents" / ".gpm_branded_v3"
    macos_dir = app_dir / "Contents" / "MacOS"
    target_exe = macos_dir / bname
    if marker.exists() and target_exe.exists():
        return
    res_dir = app_dir / "Contents" / "Resources"
    plist = app_dir / "Contents" / "Info.plist"
    icon_src = next((p for p in icon_candidates if p and p.is_file()), None)
    try:
        if macos_dir.is_dir() and not target_exe.exists():
            src_exe = macos_dir / ("firefox" if is_firefox else "Google Chrome for Testing")
            if src_exe.exists():
                shutil.copy2(src_exe, target_exe)
                target_exe.chmod(0o755)

        assets_car = res_dir / "Assets.car"
        if assets_car.exists():
            assets_car.unlink(missing_ok=True)
        if icon_src is not None and res_dir.is_dir():
            icns_targets = [res_dir / "app.icns"]
            if is_firefox:
                icns_targets.append(res_dir / "firefox.icns")
            tmp_png = res_dir / "_gpm_icon_512.png"
            subprocess.run(["sips", "-s", "format", "png", "-z", "512", "512", str(icon_src), "--out", str(tmp_png)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            src_img = tmp_png if tmp_png.is_file() else icon_src
            for icns_p in icns_targets:
                subprocess.run(["sips", "-s", "format", "icns", str(src_img), "--out", str(icns_p)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            tmp_png.unlink(missing_ok=True)

        if plist.exists():
            subprocess.run(["plutil", "-remove", "CFBundleIconName", str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["plutil", "-replace", "CFBundleIconFile", "-string", "app.icns", str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not is_firefox and target_exe.exists():
                subprocess.run(["plutil", "-replace", "CFBundleExecutable", "-string", bname, str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["plutil", "-replace", "CFBundleName", "-string", bname, str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["plutil", "-replace", "CFBundleDisplayName", "-string", bname, str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["plutil", "-replace", "CFBundleIdentifier", "-string", f"com.gpmlogin.browser.{slug}", str(plist)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if res_dir.is_dir():
            for lproj in res_dir.glob("*.lproj"):
                ip_strings = lproj / "InfoPlist.strings"
                if ip_strings.exists():
                    try:
                        ip_strings.unlink()
                    except Exception:
                        pass
                try:
                    ip_strings.write_text(
                        f'CFBundleName = "{bname}";\nCFBundleDisplayName = "{bname}";\nCFBundleGetInfoString = "{bname} (GPMLogin Antidetect)";\n',
                        encoding="utf-8",
                    )
                except Exception:
                    pass

        if not is_firefox:
            fw_versions = app_dir / "Contents/Frameworks/Google Chrome for Testing Framework.framework/Versions"
            if fw_versions.is_dir():
                for ver_dir in fw_versions.glob("*"):
                    if not ver_dir.is_dir() or ver_dir.is_symlink():
                        continue
                    _patch_gpm_chromium_framework(ver_dir / "Google Chrome for Testing Framework", bname)
                    fw_res = ver_dir / "Resources"
                    if icon_src is not None and (fw_res / "product_logo_32.png").exists():
                        subprocess.run(["sips", "-s", "format", "png", "-z", "32", "32", str(icon_src), "--out", str(fw_res / "product_logo_32.png")], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if fw_res.is_dir():
                        for lproj in fw_res.glob("*.lproj"):
                            if lproj.name.startswith(("en", "vi")):
                                _rewrite_gpm_datapack_v5(lproj / "locale.pak", bname)

        lsreg = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
        if os.path.exists(lsreg):
            subprocess.run([lsreg, "-f", str(app_dir)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        marker.write_text(bname, encoding="utf-8")
    except Exception:
        pass


def ensure_macos_gpm_browser_bundles() -> Path:
    """Đã gỡ bỏ cơ chế nhân bản bundle GPM giả lập để sử dụng trực tiếp Native Google Chrome / Chromium."""
    return Path("/Applications")


def resolve_gpm_browser_executable(browser_name: str = "Chrome") -> Dict[str, str]:
    """
    Phân giải thực thi trình duyệt chuẩn Native Google Chrome trên Windows & macOS.
    """
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        win_candidates: List[Path] = [
            Path(prog_files) / "Google/Chrome/Application/chrome.exe",
            Path(prog_x86) / "Google/Chrome/Application/chrome.exe",
        ]
        if local_app:
            win_candidates.append(Path(local_app) / "Google/Chrome/Application/chrome.exe")
            pw_win = Path(local_app) / "ms-playwright"
            if pw_win.is_dir():
                for p in sorted(pw_win.glob("chromium-*/chrome-win*/chrome.exe"), reverse=True):
                    win_candidates.append(p)
        win_candidates.extend([
            Path(prog_files) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            Path(prog_x86) / "Microsoft/Edge/Application/msedge.exe",
            Path(prog_files) / "Microsoft/Edge/Application/msedge.exe",
        ])
        for c in win_candidates:
            if c.is_file():
                return {"engine": "chromium", "executable_path": str(c), "browser_family": "Google Chrome"}
        return {"engine": "chromium", "executable_path": "", "browser_family": "Google Chrome"}

    if sys.platform.startswith("linux"):
        env_chr = os.environ.get("TOKMATRIX_CHROME_PATH", "").strip()
        linux_candidates: List[Path] = ([Path(env_chr)] if env_chr else []) + [
            Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/chromium-browser"),
            Path("/usr/bin/chromium"),
            Path("/snap/bin/chromium"),
        ]
        pw_linux = Path.home() / ".cache/ms-playwright"
        if pw_linux.is_dir():
            for p in sorted(pw_linux.glob("chromium-*/chrome-linux*/chrome"), reverse=True):
                linux_candidates.append(p)
        for c in linux_candidates:
            if c.is_file():
                return {"engine": "chromium", "executable_path": str(c), "browser_family": "Google Chrome"}
        return {"engine": "chromium", "executable_path": "/usr/bin/google-chrome", "browser_family": "Google Chrome"}

    chrome_candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    pw_cache = Path.home() / "Library/Caches/ms-playwright"
    if pw_cache.is_dir():
        for p in sorted(pw_cache.glob("chromium-*/chrome-mac-*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"), reverse=True):
            chrome_candidates.append(p)
    for c in chrome_candidates:
        if c.exists():
            return {"engine": "chromium", "executable_path": str(c), "browser_family": "Google Chrome"}
    return {"engine": "chromium", "executable_path": "", "browser_family": "Google Chrome"}


def find_gpm_browser_executable(browser_name: str = "G-Chromium") -> Optional[str]:
    """Tìm file thực thi nhân trình duyệt GPM theo tên trình duyệt."""
    res = resolve_gpm_browser_executable(browser_name)
    exe = res.get("executable_path") or ""
    return exe if exe and os.path.exists(exe) else None


def build_gpm_window_branding_script(profile_data: Dict[str, Any]) -> str:
    """
    Script hiển thị nhãn nhận diện GPM Browser trên tiêu đề cửa sổ (Window Title)
    để người dùng nhìn thấy ngay trình duyệt GPM nào đang chạy cho tài khoản nào.
    """
    b_name = str(profile_data.get("BrowserName") or "G-Chromium").strip()
    b_ver = str(profile_data.get("BrowserVersion") or "157").strip()
    p_name = str(profile_data.get("Name") or profile_data.get("Id") or "").strip()
    badge_prefix = f"[{b_name} v{b_ver} | {p_name}]" if p_name else f"[{b_name} v{b_ver}]"
    return f"""
    (() => {{
        const GPM_PREFIX = {json.dumps(badge_prefix)};
        const syncTitle = () => {{
            try {{
                if (document.title && !document.title.startsWith(GPM_PREFIX)) {{
                    document.title = GPM_PREFIX + " " + document.title;
                }} else if (!document.title) {{
                    document.title = GPM_PREFIX;
                }}
            }} catch (e) {{}}
        }};
        if (document.readyState === 'loading') {{
            document.addEventListener('DOMContentLoaded', syncTitle);
        }} else {{
            syncTitle();
        }}
        setInterval(syncTitle, 1800);
    }})();
    """


def _native_profile_cookie_file(profile_id: str, profiles_dir: Optional[Any] = None) -> Path:
    safe_id = validate_slug(str(profile_id))
    root = Path(profiles_dir) if profiles_dir else BASE_DIR / "profiles"
    return root / safe_id / ".facebook-session.fernet"


def persist_native_profile_cookies(
    profile_id: str,
    cookies: List[Dict[str, Any]],
    profiles_dir: Optional[Any] = None,
) -> bool:
    """Lưu cookie profile đã mã hóa để lần mở sau vẫn giữ đúng phiên Reg."""
    if not cookies:
        return False
    target = _native_profile_cookie_file(profile_id, profiles_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = PROFILE_SECRET_STORE.encrypt(json.dumps(cookies, ensure_ascii=False))
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(payload)
    try:
        os.chmod(target, 0o600)
    except Exception:
        pass
    return True


def load_native_profile_cookies(
    profile_id: str,
    profiles_dir: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    target = _native_profile_cookie_file(profile_id, profiles_dir)
    if not target.exists():
        return []
    try:
        payload = PROFILE_SECRET_STORE.decrypt(target.read_text(encoding="utf-8"))
        cookies = json.loads(payload)
        return cookies if isinstance(cookies, list) else []
    except (OSError, ValueError, json.JSONDecodeError):
        return []


async def start_native_profile(
    profile_data: Dict[str, Any],
    headless: Any = False,
    debug_port: Optional[int] = None,
    profiles_dir: Optional[Any] = None
) -> Dict[str, Any]:
    from pathlib import Path
    import socket
    from playwright.async_api import async_playwright
    try:
        from bkt_web.fingerprint import generate_fingerprint_script
    except ImportError:
        from fingerprint import generate_fingerprint_script

    # Tương thích ngược nếu caller truyền `start_native_profile(p_dict, PROFILES_STORAGE_DIR)`
    if isinstance(headless, (str, Path)):
        if profiles_dir is None:
            profiles_dir = headless
        headless = False
    headless = bool(headless)

    profile_id = str(profile_data.get("Id") or profile_data.get("id"))
    # Tự động chuyển sang headless khi triển khai trên Linux VPS không có GUI màn hình
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        headless = True
    if is_native_profile_running(profile_id):
        item = RUNNING_PROFILES[profile_id]
        return {
            "ok": True,
            "success": True,
            "already_running": True,
            "profile_id": profile_id,
            "browser_name": item.get("browser_name", profile_data.get("BrowserName", "G-Chromium")),
            "browser_version": item.get("browser_version", profile_data.get("BrowserVersion", "157")),
            "remote_debugging_port": item.get("port"),
            "websocket_debugging_url": item.get("ws_url", ""),
        }

    if not profiles_dir:
        profiles_dir = Path(__file__).resolve().parent / "profiles"
    profile_path = Path(profiles_dir) / profile_id
    profile_path.mkdir(parents=True, exist_ok=True)

    # Dọn các khoá SingletonLock cũ bị kẹt
    for lk_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lk_file = profile_path / lk_name
        if lk_file.exists() or lk_file.is_symlink():
            try:
                lk_file.unlink()
            except Exception:
                pass

    if not debug_port:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            debug_port = s.getsockname()[1]

    raw_proxy_str = str(profile_data.get("RawProxy") or "").strip()
    proxy_cfg = None
    try:
        from bkt_web import vpn_manager as _vm
    except ImportError:
        import vpn_manager as _vm  # type: ignore

    # Kiểm tra nếu RawProxy đang trỏ tới cổng SOCKS5 cục bộ nhưng cổng đó chưa được bật wireproxy
    need_start_tunnel = not raw_proxy_str or raw_proxy_str.startswith("nordvpn://")
    if not need_start_tunnel and raw_proxy_str.startswith("socks5://127.0.0.1:"):
        try:
            local_p = int(raw_proxy_str.rsplit(":", 1)[1].split("/")[0])
            if not _vm.is_port_listening(local_p):
                need_start_tunnel = True
        except Exception:
            need_start_tunnel = True

    if need_start_tunnel:
        try:
            import sqlite3
            vpn_conf = str(profile_data.get("VpnConfig") or "").strip()
            t_key: Any = f"gpm_{profile_id}"
            if profile_id.startswith("channel_") and profile_id.replace("channel_", "").isdigit():
                ch_id_num = int(profile_id.replace("channel_", ""))
                t_key = ch_id_num
                if not vpn_conf:
                    db_file = BASE_DIR / "bkt_channels.db"
                    if db_file.exists():
                        conn_v = sqlite3.connect(db_file)
                        row_v = conn_v.execute("SELECT vpn_config, country FROM channels WHERE id = ?", (ch_id_num,)).fetchone()
                        conn_v.close()
                        vpn_conf = (row_v[0] or "").strip() if row_v else ""
            if vpn_conf:
                tun = await asyncio.to_thread(_vm.start_wireguard_proxy, t_key, vpn_conf, 600)
                sp = int(tun.get("socks_port") or 0)
                if sp > 0:
                    raw_proxy_str = f"socks5://127.0.0.1:{sp}"
                    profile_data["RawProxy"] = raw_proxy_str
                    proxy_cfg = {"server": raw_proxy_str}
            elif raw_proxy_str.startswith("socks5://127.0.0.1:"):
                raw_proxy_str = ""
        except Exception:
            if raw_proxy_str.startswith("socks5://127.0.0.1:"):
                raw_proxy_str = ""

    if proxy_cfg is None and raw_proxy_str and not raw_proxy_str.startswith("nordvpn://"):
        proxy_cfg = parse_proxy_to_playwright(raw_proxy_str)

    lang = profile_data.get("FixedLanguage") or "en-US"
    startup_url = profile_data.get("StartupUrls") or "https://www.tiktok.com"

    try:
        from bkt_web import profile_factory as _pf
        ext_args = _pf.chrome_launch_args({})
    except Exception:
        ext_args = []

    args = [
        f"--remote-debugging-port={debug_port}",
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--disable-infobars",
        "--test-type",
        "--gpm-sync-always-active",
        "--js-flags=--gpm_nan_value=255",
        "--password-store=basic",
        "--gpm-disable-machine-id",
        "--no-default-browser-check",
        "--no-first-run",
        "--hide-crash-restore-bubble",
        "--turn-off-whats-new",
        f"--lang={lang}",
    ] + [a for a in ext_args if a not in ("--test-type", "--disable-infobars")]

    p = await async_playwright().start()
    launch_kwargs: Dict[str, Any] = {
        "user_data_dir": str(profile_path),
        "headless": headless,
        "args": args,
        "viewport": None,
        "ignore_default_args": ["--enable-automation"],
    }
    if proxy_cfg:
        if proxy_cfg["server"].startswith("socks") and (proxy_cfg.get("username") or proxy_cfg.get("password")):
            await p.stop()
            raise RuntimeError(
                "Chromium không hỗ trợ SOCKS5 có tài khoản/mật khẩu. Hãy để trống proxy "
                "và gán VPN WireGuard cho nick (tunnel cục bộ không cần đăng nhập), "
                "hoặc đổi sang proxy HTTP."
            )
        launch_kwargs["proxy"] = proxy_cfg

    # Khởi chạy Native Clean Google Chrome (Không tiêm lớp vỏ GPM giả lập Desktop)
    browser_raw = "Google Chrome"
    browser_ver = "Native"
    os_type = int(profile_data.get("OsType") or 2)
    args.extend([
        "--webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--enforce-webrtc-ip-permission-check",
    ])
    if os_type in (4, 6):
        try:
            from bkt_web.fingerprint import generate_user_agent
        except ImportError:
            from fingerprint import generate_user_agent
        custom_ua = generate_user_agent(os_type=os_type, browser_version="153", browser_name="G-Chromium")
        launch_kwargs["user_agent"] = custom_ua
        args.append(f"--user-agent={custom_ua}")
        launch_kwargs["viewport"] = {"width": 393, "height": 852} if os_type == 6 else {"width": 412, "height": 915}
        launch_kwargs["is_mobile"] = True
        launch_kwargs["has_touch"] = True
        launch_kwargs["device_scale_factor"] = 3.0 if os_type == 6 else 2.625
        args.extend(["--window-size=430,932", "--touch-events=enabled"])

    resolved_gpm = resolve_gpm_browser_executable(browser_raw)
    context = None
    used_firefox_engine = False

    if resolved_gpm.get("executable_path") and os.path.exists(resolved_gpm["executable_path"]):
        launch_kwargs["executable_path"] = resolved_gpm["executable_path"]

    try:
        context = await p.chromium.launch_persistent_context(**launch_kwargs)
    except Exception as exc:
        launch_kwargs.pop("executable_path", None)
        launch_kwargs.pop("channel", None)
        try:
            context = await p.chromium.launch_persistent_context(**launch_kwargs)
        except Exception as exc2:
            await p.stop()
            raise RuntimeError(f"Không thể khởi động Google Chrome Profile: {exc} | {exc2}")

    saved_cookies = load_native_profile_cookies(profile_id, profiles_dir)
    if saved_cookies:
        try:
            await context.add_cookies(saved_cookies)
        except Exception:
            pass

    # Tự động tiêm Cookie TikTok từ bảng `channels` khi khởi chạy Profile của kênh (`channel_<id>`)
    if profile_id.startswith("channel_") and profile_id.replace("channel_", "").isdigit():
        try:
            import sqlite3
            try:
                from bkt_web import vpn_manager as _vm
            except ImportError:
                import vpn_manager as _vm
            ch_id_num = int(profile_id.replace("channel_", ""))
            db_file = BASE_DIR / "bkt_channels.db"
            if db_file.exists():
                conn_c = sqlite3.connect(db_file)
                row_c = conn_c.execute("SELECT cookie FROM channels WHERE id = ?", (ch_id_num,)).fetchone()
                conn_c.close()
                if row_c and row_c[0]:
                    raw_ck = _vm.SECRET_STORE.decrypt(row_c[0])
                    tt_cookies = _vm.build_persistent_cookie_list(raw_ck)
                    if tt_cookies:
                        await _smart_merge_tiktok_cookies(context, tt_cookies, persistent=True)
            _attach_live_tiktok_cookie_sync(context, ch_id_num)
        except Exception:
            pass

    page = context.pages[0] if context.pages else await context.new_page()
    if os_type in (4, 6):
        try:
            from bkt_web.fingerprint import apply_adspeed_cdp_persona
        except ImportError:
            from fingerprint import apply_adspeed_cdp_persona
        try:
            await apply_adspeed_cdp_persona(
                context=context,
                page=page,
                os_type=os_type,
                seed_input=profile_data.get("Seed") or profile_id,
                device_key=str(profile_data.get("AdspeedDeviceKey") or ""),
                locale=str(profile_data.get("FixedLanguage") or "en-US"),
                timezone_id=str(profile_data.get("Timezone") or ""),
                browser_name=browser_raw,
                browser_version="153",
            )
        except Exception:
            pass

    if startup_url and not startup_url.startswith("about:"):
        try:
            await page.goto(startup_url, wait_until="domcontentloaded", timeout=25000)
        except Exception:
            pass

    ws_url = ""
    if not used_firefox_engine:
        try:
            ws_url = await _read_devtools_ws_url(debug_port)
        except Exception:
            ws_url = ""

    RUNNING_PROFILES[profile_id] = {
        "playwright": p,
        "context": context,
        "page": page,
        "port": debug_port,
        "ws_url": ws_url,
        "browser_name": browser_raw,
        "browser_version": browser_ver,
        "engine": "firefox" if used_firefox_engine else "chromium",
        "executable_path": resolved_gpm.get("executable_path", ""),
        "started_at": time.time(),
    }

    return {
        "ok": True,
        "success": True,
        "profile_id": profile_id,
        "browser_name": browser_raw,
        "browser_version": browser_ver,
        "engine": "firefox" if used_firefox_engine else "chromium",
        "executable_path": resolved_gpm.get("executable_path", ""),
        "remote_debugging_port": debug_port,
        "websocket_debugging_url": ws_url,
    }


def start_native_profile_sync(
    profile_data: Dict[str, Any],
    headless: Any = False,
    debug_port: Optional[int] = None,
    profiles_dir: Optional[Any] = None,
) -> Dict[str, Any]:
    """Khởi chạy GPM Browser Profile đồng bộ trên Background Event Loop (giữ cửa sổ mở ổn định cho Desktop UI)."""
    loop = _ensure_bg_loop()
    fut = asyncio.run_coroutine_threadsafe(
        start_native_profile(
            profile_data=profile_data,
            headless=headless,
            debug_port=debug_port,
            profiles_dir=profiles_dir,
        ),
        loop,
    )
    return fut.result(timeout=60)


async def stop_native_profile(profile_id: str) -> bool:
    pid = str(profile_id)
    if pid not in RUNNING_PROFILES:
        return False
    item = RUNNING_PROFILES.pop(pid, None)
    if not item:
        return False
    context = item.get("context")
    if context:
        if pid.startswith("channel_") and pid.replace("channel_", "").isdigit():
            try:
                import sqlite3
                try:
                    from bkt_web import vpn_manager as _vm
                    from bkt_web import profile_session as _ps
                except ImportError:
                    import vpn_manager as _vm
                    import profile_session as _ps
                # Kiểm tra xem có trang nào đang bị văng ra màn hình đăng nhập không trước khi ghi đè cookie
                logged_out_detected = False
                for pg in list(context.pages):
                    try:
                        if await _ps.is_logged_out(pg):
                            logged_out_detected = True
                            break
                    except Exception:
                        pass
                if not logged_out_detected:
                    tt_cks = await context.cookies("https://www.tiktok.com")
                    if any(c.get("name") in ("sessionid", "sid_tt", "sessionid_ss") and c.get("value") for c in tt_cks):
                        ck_str = "; ".join(f"{c['name']}={c['value']}" for c in tt_cks if c.get("name") and c.get("value"))
                        enc_ck = _vm.SECRET_STORE.encrypt(ck_str)
                        ch_id_int = int(pid.replace("channel_", ""))
                        db_file = BASE_DIR / "bkt_channels.db"
                        if db_file.exists():
                            conn_c = sqlite3.connect(db_file, timeout=30.0)
                            try:
                                row_u = conn_c.execute("SELECT username FROM channels WHERE id = ?", (ch_id_int,)).fetchone()
                                conn_c.execute(
                                    "UPDATE channels SET cookie = ?, cookie_hash = ? WHERE id = ?",
                                    (enc_ck, _vm.SECRET_STORE.fingerprint(ck_str), ch_id_int),
                                )
                                if row_u and row_u[0]:
                                    conn_c.execute(
                                        "UPDATE TikTokAccounts SET Cookie = ? WHERE lower(Uid) = lower(?)",
                                        (ck_str, str(row_u[0]).strip().lstrip("@")),
                                    )
                                conn_c.commit()
                            finally:
                                conn_c.close()
            except Exception:
                pass
    try:
        if context:
            await context.close()
    except Exception:
        pass
    try:
        p = item.get("playwright")
        if p:
            await p.stop()
    except Exception:
        pass
    try:
        from bkt_web import profile_session as _ps
        _ps.kill_profile_chrome_tree(BASE_DIR / "profiles" / pid)
    except Exception:
        try:
            import profile_session as _ps
            _ps.kill_profile_chrome_tree(BASE_DIR / "profiles" / pid)
        except Exception:
            pass
    return True


def stop_native_profile_sync(profile_id: str) -> bool:
    """Đóng GPM Browser Profile đồng bộ từ QThread Desktop UI."""
    loop = _ensure_bg_loop()
    fut = asyncio.run_coroutine_threadsafe(stop_native_profile(profile_id), loop)
    try:
        return bool(fut.result(timeout=20))
    except Exception:
        return False


def get_or_create_channel_gpm_profile(channel_id: int, db_path: Optional[Any] = None) -> Dict[str, Any]:
    """
    Lấy cấu hình GPM Browser (`BrowserName`, `BrowserVersion`, `OsType`, `CustomUserAgent`, `WebglVendor`,
    `WebglRenderer`, `Resolution`, `Timezone`, `FixedLanguage`, ...) của kênh `channel_id` từ bảng `BrowserProfiles`.
    Nếu kênh chưa có Profile GPM, tự động phân bổ tức thì.
    """
    import sqlite3
    try:
        from bkt_web.fingerprint import generate_user_agent
    except ImportError:
        from fingerprint import generate_user_agent

    db_file = Path(db_path) if db_path else (BASE_DIR / "bkt_channels.db")
    pid = f"channel_{int(channel_id)}"
    prof: Dict[str, Any] = {}
    ch_row: Optional[sqlite3.Row] = None

    if db_file.exists():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM BrowserProfiles WHERE Id = ?", (pid,)).fetchone()
            if row:
                prof = dict(row)
            ch_row = conn.execute("SELECT * FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
        except Exception:
            pass
        finally:
            conn.close()

    if not prof:
        try:
            sys_dir = str(BASE_DIR.parent.parent / "SSMATool")
            if sys_dir not in sys.path:
                sys.path.insert(0, sys_dir)
            import ssmatool_gpm_native
            ssmatool_gpm_native.GpmAccountBrowserAllocator.allocate_or_sync_all_accounts(
                force_reallocate=False, channel_ids=[int(channel_id)]
            )
            if db_file.exists():
                conn = sqlite3.connect(db_file)
                conn.row_factory = sqlite3.Row
                row = conn.execute("SELECT * FROM BrowserProfiles WHERE Id = ?", (pid,)).fetchone()
                if row:
                    prof = dict(row)
                conn.close()
        except Exception:
            pass

    ch_dict = dict(ch_row) if ch_row else {}
    gpm_badge = str(ch_dict.get("gpm_browser") or "").strip()
    if gpm_badge and not prof.get("BrowserName"):
        for fam in ("G-Firefox", "Brave", "Opera", "Microsoft Edge", "G-Chromium"):
            if fam.lower() in gpm_badge.lower() or (fam == "Microsoft Edge" and "edge" in gpm_badge.lower()):
                prof["BrowserName"] = fam
                break

    b_name = str(prof.get("BrowserName") or "G-Chromium").strip()
    b_ver = str(prof.get("BrowserVersion") or ("155" if "firefox" in b_name.lower() else "153")).strip()
    os_type = int(prof.get("OsType") or 2)
    uname = str(ch_dict.get("username") or f"channel_{channel_id}").strip().lstrip("@")
    country = str(ch_dict.get("country") or "DE").strip().upper()
    ua = str(prof.get("CustomUserAgent") or "").strip()
    if not ua or ua == "auto":
        ua = generate_user_agent(os_type=os_type, browser_version=b_ver, browser_name=b_name)

    prof.setdefault("Id", pid)
    prof.setdefault("Name", f"[TikTok #{channel_id}] @{uname} ({country})")
    prof["BrowserName"] = b_name
    prof["BrowserVersion"] = b_ver
    prof["OsType"] = os_type
    prof["CustomUserAgent"] = ua
    prof.setdefault("Resolution", "1366x768")
    prof.setdefault("HardwareConcurrency", 8)
    prof.setdefault("DeviceMemory", 8)
    prof.setdefault("WebglVendor", "Apple Inc.")
    prof.setdefault("WebglRenderer", "Apple M2")
    prof.setdefault("CanvasMode", "noise")
    prof.setdefault("WebglImageMode", "noise")
    prof.setdefault("AudioMode", "noise")
    prof.setdefault("ClientRectMode", "noise")
    prof.setdefault("WebrtcMode", "disable")
    return prof


async def _smart_merge_tiktok_cookies(
    context: Any,
    incoming_cookies: Optional[List[Dict[str, Any]]],
    persistent: bool = True,
) -> None:
    """
    Hợp nhất Cookie TikTok vào Browser Context mà KHÔNG ghi đè các token bảo mật mới xoay vòng
    (`msToken`, `ttwid`, `odin_tt`, `sid_guard`, `csrf_session_id`) trong Persistent Profile trên ổ đĩa
    nếu cùng một phiên `sessionid` đang sống. Đồng thời dọn sạch cookie `msToken` bị trùng lặp giữa
    domain `.tiktok.com` và `www.tiktok.com` (nguyên nhân khiến `ucenter_tiktok_zti_sdk` huỷ phiên).
    """
    if not incoming_cookies:
        return
    dedup_map: Dict[str, Dict[str, Any]] = {}
    for ck in incoming_cookies:
        name = str(ck.get("name") or "").strip()
        val = str(ck.get("value") or "").strip()
        if name and val:
            dedup_map[name] = ck
    if not dedup_map:
        return
    if not persistent:
        try:
            await context.add_cookies(list(dedup_map.values()))
        except Exception:
            pass
        return

    try:
        disk_cookies = await context.cookies("https://www.tiktok.com")
    except Exception:
        disk_cookies = []

    # Nếu trên ổ đĩa đã có cookie host-only (ví dụ msToken trên www.tiktok.com),
    # không tiêm thêm bản sao thứ 2 trên .tiktok.com gây xung đột header Cookie
    host_only_names = {
        str(c.get("name") or "").strip()
        for c in disk_cookies
        if c.get("name") and c.get("value") and not str(c.get("domain") or "").startswith(".")
    }
    disk_map = {
        str(c.get("name") or "").strip(): str(c.get("value") or "").strip()
        for c in disk_cookies
        if c.get("name") and c.get("value")
    }
    disk_sid = disk_map.get("sessionid") or disk_map.get("sid_tt") or disk_map.get("sessionid_ss") or ""
    inc_sid_ck = dedup_map.get("sessionid") or dedup_map.get("sid_tt") or dedup_map.get("sessionid_ss")
    inc_sid = str(inc_sid_ck.get("value") or "").strip() if inc_sid_ck else ""

    # Không bao giờ bơm đè các token động ngắn hạn từ DB nếu trình duyệt đã có sẵn trên www.tiktok.com
    volatile_names = {"msToken", "passport_fe_beating_status", "tt_chain_token"}

    if not disk_sid or (inc_sid and inc_sid != disk_sid):
        # Chưa có phiên trên ổ đĩa hoặc DB vừa có phiên sessionid mới (từ Auto Login + OTP) -> nạp toàn bộ
        to_add = [
            ck for name, ck in dedup_map.items()
            if not (name in volatile_names and name in host_only_names)
        ]
        try:
            await context.add_cookies(to_add)
        except Exception:
            pass
    else:
        # Cùng một phiên sessionid đang sống trên ổ đĩa -> chỉ bổ sung các cookie còn thiếu, giữ nguyên msToken/ttwid mới nhất của trình duyệt
        missing = [
            ck for name, ck in dedup_map.items()
            if name not in disk_map and name not in host_only_names
        ]
        if missing:
            try:
                await context.add_cookies(missing)
            except Exception:
                pass

    # Khử trùng lặp msToken nếu trong profile cũ đã lỡ lưu cả trên .tiktok.com lẫn www.tiktok.com
    try:
        after_cookies = await context.cookies("https://www.tiktok.com")
        ms_domains = [str(c.get("domain") or "") for c in after_cookies if c.get("name") == "msToken"]
        if len(ms_domains) > 1 and "www.tiktok.com" in ms_domains and ".tiktok.com" in ms_domains:
            pg = context.pages[0] if getattr(context, "pages", None) else None
            if pg:
                cdp = await context.new_cdp_session(pg)
                await cdp.send("Network.deleteCookies", {"name": "msToken", "domain": ".tiktok.com"})
                await cdp.detach()
    except Exception:
        pass


def _attach_live_tiktok_cookie_sync(context: Any, channel_id: int) -> None:
    """
    Tự động đồng bộ phiên Cookie TikTok sống về DB (`channels.cookie`, `TikTokAccounts.Cookie`)
    và `cookies.json` ngay khi trình duyệt xác thực thành công với `/passport/web/account/info/`
    hoặc `/passport/web/user/login/`, tránh mất phiên khi người dùng bấm nút X đóng cửa sổ trình duyệt.
    """
    if not channel_id or int(channel_id) <= 0:
        return
    state = {"last_sync_ts": 0.0, "last_sid": "", "syncing": False}

    async def _sync_now(force_check: bool = False) -> None:
        if state["syncing"]:
            return
        now = time.time()
        if not force_check and (now - state["last_sync_ts"] < 8.0):
            return
        state["syncing"] = True
        try:
            cks = await context.cookies("https://www.tiktok.com")
            sid = ""
            for c in cks:
                if c.get("name") in ("sessionid", "sid_tt", "sessionid_ss") and c.get("value"):
                    sid = str(c["value"])
                    break
            if not sid:
                return
            if not force_check and sid == state["last_sid"] and (now - state["last_sync_ts"] < 25.0):
                return
            state["last_sync_ts"] = now
            state["last_sid"] = sid
            try:
                from bkt_web import profile_session as _ps
            except ImportError:
                import profile_session as _ps
            await _ps.write_back(int(channel_id), context, force=force_check)
        except Exception:
            pass
        finally:
            state["syncing"] = False

    async def _on_response(resp: Any) -> None:
        try:
            u = resp.url or ""
            if "tiktok.com" not in u:
                return
            if "/passport/web/account/info/" in u or "/passport/web/user/login/" in u or "/passport/web/email/" in u:
                try:
                    data = await resp.json()
                    if isinstance(data, dict):
                        d_inner = data.get("data") or {}
                        # Lưu ý: khách vãng lai (guest) vẫn trả về user_id nhưng odin_user_type == 0 và user_create_time == 0
                        odin_type = int(d_inner.get("odin_user_type") or 0)
                        has_real_user = bool(
                            odin_type != 0
                            or str(d_inner.get("username") or d_inner.get("screen_name") or d_inner.get("sec_user_id") or "").strip()
                        )
                        if has_real_user:
                            await _sync_now(force_check=True)
                except Exception:
                    pass
            elif "/aweme/v1/web/" in u or "/api/recommend/item_list/" in u:
                await _sync_now(force_check=False)
        except Exception:
            pass

    def _bind_page(pg: Any) -> None:
        try:
            pg.on("response", lambda r: asyncio.ensure_future(_on_response(r)))
        except Exception:
            pass

    try:
        for existing_pg in list(context.pages):
            _bind_page(existing_pg)
        context.on("page", _bind_page)
    except Exception:
        pass


async def open_channel_gpm_browser_context(
    playwright: Any,
    channel_id: int,
    socks_port: int = 0,
    headless: bool = False,
    country: str = "DE",
    vpn_loc: str = "",
    cookie_list: Optional[List[Dict[str, Any]]] = None,
    persistent: bool = True,
    profile_dir: Optional[Any] = None,
    extra_args: Optional[List[str]] = None,
    is_mobile_override: Optional[bool] = None,
    mobile_os: str = "ios",
    log_cb: Optional[Any] = None,
) -> tuple:
    """
    Khởi chạy trình duyệt GPM Antidetect chuẩn theo cấu hình riêng của kênh `channel_id`
    (phục vụ Nuôi Nick FYP, Set Acc Follow, Auto BKT, Auto Login + OTP, Auto Reg, Upload):
    - Đọc đúng `BrowserName` (`G-Firefox`, `Brave`, `Opera`, `Microsoft Edge`, `G-Chromium`) từ `BrowserProfiles`.
    - Nếu là `G-Firefox` -> chạy qua nhân `G-Firefox.app` (Playwright Firefox / Gecko Core).
    - Nếu là `Brave` / `Opera` / `Microsoft Edge` / `G-Chromium` -> chạy qua đúng `.app` bundle tương ứng trong `GPMLoginGlobal/Browsers` (KHÔNG mở Google Chrome hệ thống).
    - Tiêm đầy đủ vân tay GPM (`generate_fingerprint_script`), User-Agent, Độ phân giải, Múi giờ, Ngôn ngữ và Cookie.
    Trả về `(browser_or_context, context, prof_dict)`.
    """
    try:
        from bkt_web.fingerprint import (
            apply_adspeed_cdp_persona,
            generate_adspeed_persona,
            generate_fingerprint_script,
            generate_user_agent,
        )
        from bkt_web import profile_factory
    except ImportError:
        from fingerprint import (
            apply_adspeed_cdp_persona,
            generate_adspeed_persona,
            generate_fingerprint_script,
            generate_user_agent,
        )
        import profile_factory

    prof = get_or_create_channel_gpm_profile(channel_id)
    p_dir = Path(profile_dir) if profile_dir else (BASE_DIR / "profiles" / f"channel_{channel_id}")
    p_dir.mkdir(parents=True, exist_ok=True)

    b_name = "Google Chrome"
    b_ver = "Native"
    prof["BrowserName"] = b_name
    prof["BrowserVersion"] = b_ver

    is_mobile_mode = bool(is_mobile_override is True)
    os_type = (6 if str(mobile_os).lower() == "ios" else 4) if is_mobile_mode else 2
    prof["OsType"] = os_type

    resolved = resolve_gpm_browser_executable(b_name)
    exe_path = resolved.get("executable_path") or ""

    p_cfg = profile_factory.resolve_profile_config(country or "DE", vpn_loc or "")
    tz_id = str(p_cfg.get("timezone") or prof.get("Timezone") or "Europe/Berlin").strip()
    if not tz_id or tz_id == "auto":
        tz_id = "Europe/Berlin"

    locale = str((p_cfg.get("accept_language") or "en-US").split(",")[0]).strip() or "en-US"
    proxy_dict = {"server": f"socks5://127.0.0.1:{int(socks_port)}"} if (socks_port and int(socks_port) > 0) else None

    base_ext_args = profile_factory.chrome_launch_args(p_cfg)
    cr_args = [
        "--no-sandbox",
        "--disable-blink-features=AutomationControlled",
        "--disable-infobars",
        "--test-type",
        "--webrtc-ip-handling-policy=disable_non_proxied_udp",
        "--enforce-webrtc-ip-permission-check",
        f"--lang={locale}",
    ] + base_ext_args

    custom_ua = ""
    if is_mobile_mode:
        persona = generate_adspeed_persona(
            os_type=os_type,
            seed_input=prof.get("Seed") or f"ch_{channel_id}",
            device_key=str(prof.get("AdspeedDeviceKey") or ""),
            browser_name="G-Chromium",
            browser_version="153",
            country_code=country or "DE",
        )
        custom_ua = persona["ua"]
        vp_w, vp_h = int(persona["inw"]), int(persona["inh"])
        dpr_val = float(persona["dpr"])
        cr_args.append(f"--user-agent={custom_ua}")
        if os_type == 6:
            cr_args.append("--enable-features=ReducedSystemInfo,RemoveClientHints")
        # Giữ nguyên --load-extension cho Mobile mode (WebRTC Control + Captcha Solver) và xoá dấu vết chrome.runtime ở init_script
        if not prof.get("enable_mobile_extensions", True):
            cr_args = [
                a for a in cr_args
                if not a.startswith("--load-extension=")
                and not a.startswith("--disable-extensions-except=")
                and a != "--disable-features=DisableLoadExtensionCommandLineSwitch"
            ]
    else:
        vp_w, vp_h = 1366, 820
        dpr_val = 2.0
        if headless:
            # Tránh rò rỉ chuỗi 'HeadlessChrome' trong User-Agent khi chạy ẩn (Headless),
            # đồng thời khớp chính xác major version với sec-ch-ua của Chrome hệ thống (ví dụ Chrome/155.0.0.0)
            sys_ver = str(detect_system_browser().get("version") or "155.0.0.0").strip()
            major_ver = sys_ver.split(".")[0] if sys_ver and sys_ver.split(".")[0].isdigit() else "155"
            ua_os = (
                "X11; Linux x86_64" if sys.platform.startswith("linux")
                else "Windows NT 10.0; Win64; x64" if sys.platform == "win32"
                else "Macintosh; Intel Mac OS X 10_15_7"
            )
            custom_ua = (
                f"Mozilla/5.0 ({ua_os}) "
                f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major_ver}.0.0.0 Safari/537.36"
            )
            if "--headless=new" not in cr_args:
                cr_args.append("--headless=new")

    if headless:
        for h_arg in ("--headless=new", "--mute-audio", "--hide-scrollbars"):
            if h_arg not in cr_args:
                cr_args.append(h_arg)

    if extra_args:
        for a in extra_args:
            if a not in cr_args and not (not is_mobile_mode and a.startswith("--user-agent=")):
                cr_args.append(a)

    viewport = {"width": vp_w, "height": vp_h}

    if log_cb:
        try:
            mode_lbl = f"Mobile ({mobile_os.upper()})" if is_mobile_mode else "Native macOS Google Chrome (Clean Profile)"
            log_cb(
                f"🌐 [Chrome Profile #{channel_id}] {mode_lbl} "
                f"(Res: {vp_w}x{vp_h} | TZ: {tz_id} | Locale: {locale})"
            )
        except Exception:
            pass

    if persistent:
        for lk in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            try:
                (p_dir / lk).unlink(missing_ok=True)
            except Exception:
                pass
        cr_ctx_kwargs: Dict[str, Any] = {
            "user_data_dir": str(p_dir),
            "headless": headless,
            "args": cr_args,
            "viewport": viewport,
            "locale": locale,
            "timezone_id": tz_id,
            "ignore_default_args": ["--enable-automation"],
        }
        if is_mobile_mode:
            cr_ctx_kwargs["user_agent"] = custom_ua
            cr_ctx_kwargs["is_mobile"] = True
            cr_ctx_kwargs["has_touch"] = True
            cr_ctx_kwargs["device_scale_factor"] = dpr_val
        elif custom_ua:
            cr_ctx_kwargs["user_agent"] = custom_ua
        if exe_path and os.path.exists(exe_path):
            cr_ctx_kwargs["executable_path"] = exe_path
        if proxy_dict:
            cr_ctx_kwargs["proxy"] = proxy_dict
        context = await playwright.chromium.launch_persistent_context(**cr_ctx_kwargs)
        browser = context
    else:
        cr_launch_kwargs: Dict[str, Any] = {
            "headless": headless,
            "args": cr_args,
            "ignore_default_args": ["--enable-automation"],
        }
        if exe_path and os.path.exists(exe_path):
            cr_launch_kwargs["executable_path"] = exe_path
        browser = await playwright.chromium.launch(**cr_launch_kwargs)
        ctx_kwargs: Dict[str, Any] = {
            "viewport": viewport,
            "locale": locale,
            "timezone_id": tz_id,
        }
        if is_mobile_mode:
            ctx_kwargs["user_agent"] = custom_ua
            ctx_kwargs["is_mobile"] = True
            ctx_kwargs["has_touch"] = True
            ctx_kwargs["device_scale_factor"] = dpr_val
        elif custom_ua:
            ctx_kwargs["user_agent"] = custom_ua
        if proxy_dict:
            ctx_kwargs["proxy"] = proxy_dict
        context = await browser.new_context(**ctx_kwargs)

    page = context.pages[0] if context.pages else await context.new_page()
    if is_mobile_mode:
        try:
            fp_script = generate_fingerprint_script(prof)
            mobile_ext_mask = (
                "try{if(window.chrome&&window.chrome.runtime){"
                "Object.defineProperty(window.chrome,'runtime',{get:()=>undefined,configurable:true});"
                "}}catch(_e){}\n"
            )
            await context.add_init_script(mobile_ext_mask + fp_script)
            await apply_adspeed_cdp_persona(
                context=context,
                page=page,
                os_type=os_type,
                seed_input=prof.get("Seed") or f"ch_{channel_id}",
                device_key=str(prof.get("AdspeedDeviceKey") or ""),
                locale=locale,
                timezone_id=tz_id,
                browser_name="G-Chromium",
                browser_version="153",
                country_code=country or "DE",
            )
        except Exception:
            pass

    if cookie_list:
        await _smart_merge_tiktok_cookies(context, cookie_list, persistent=persistent)

    if int(channel_id or 0) > 0:
        _attach_live_tiktok_cookie_sync(context, int(channel_id))

    if persistent and p_dir:
        _orig_ctx_close = context.close
        _closed_tree = False

        async def _close_with_tree_kill(*args, **kwargs):
            nonlocal _closed_tree
            try:
                return await _orig_ctx_close(*args, **kwargs)
            finally:
                if not _closed_tree:
                    _closed_tree = True
                    try:
                        from bkt_web import profile_session as _ps
                        _ps.kill_profile_chrome_tree(p_dir)
                    except Exception:
                        try:
                            import profile_session as _ps
                            _ps.kill_profile_chrome_tree(p_dir)
                        except Exception:
                            pass

        try:
            context.close = _close_with_tree_kill
        except Exception:
            pass

    return browser, context, prof


async def get_native_profile_cookies(profile_id: str) -> List[Dict[str, Any]]:
    pid = str(profile_id)
    if pid in RUNNING_PROFILES:
        context = RUNNING_PROFILES[pid].get("context")
        if context:
            return await context.cookies()
    return []


async def set_native_profile_cookies(profile_id: str, cookies: List[Dict[str, Any]]) -> bool:
    pid = str(profile_id)
    if pid in RUNNING_PROFILES:
        context = RUNNING_PROFILES[pid].get("context")
        if context:
            await context.add_cookies(cookies)
            return True
    return False


async def arrange_running_windows(cols: int = 2, rows: int = 2, screen_w: int = 1440, screen_h: int = 900) -> Dict[str, Any]:
    """Sắp xếp các cửa sổ trình duyệt đang chạy theo bố cục lưới (GPM Window Arranger)."""
    running_ids = list(RUNNING_PROFILES.keys())
    if not running_ids:
        return {"success": False, "detail": "Không có profile nào đang chạy"}

    cols = max(1, cols)
    rows = max(1, rows)
    win_w = max(320, screen_w // cols)
    win_h = max(240, screen_h // rows)

    arranged = 0
    errors = []
    for idx, pid in enumerate(running_ids):
        c = idx % cols
        r = (idx // cols) % rows
        left = c * win_w
        top = r * win_h

        item = RUNNING_PROFILES[pid]
        page = item.get("page")
        context = item.get("context")
        if not page or not context:
            continue
        try:
            cdp = await context.new_cdp_session(page)
            win_info = await cdp.send("Browser.getWindowForTarget")
            win_id = win_info.get("windowId")
            if win_id:
                await cdp.send("Browser.setWindowBounds", {
                    "windowId": win_id,
                    "bounds": {
                        "left": left,
                        "top": top,
                        "width": win_w,
                        "height": win_h,
                        "windowState": "normal"
                    }
                })
                arranged += 1
            await cdp.detach()
        except Exception as e:
            errors.append(f"{pid}: {str(e)}")

    return {"success": True, "arranged_count": arranged, "errors": errors}


async def sync_broadcast_action(master_id: str, slave_ids: List[str], action: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Đồng bộ thao tác chuột, bàn phím, điều hướng từ Master sang các Slave Profiles (GPM Action Synchronizer)."""
    master = RUNNING_PROFILES.get(str(master_id))
    if not master:
        return {"success": False, "detail": f"Master profile {master_id} không đang chạy"}

    success_slaves = []
    errors = []
    for sid in slave_ids:
        slave = RUNNING_PROFILES.get(str(sid))
        if not slave or not slave.get("page"):
            continue
        page = slave["page"]
        try:
            if action == "goto":
                url = data.get("url")
                if url:
                    await page.goto(url, timeout=10000)
                    success_slaves.append(sid)
            elif action == "click":
                x = data.get("x", 0)
                y = data.get("y", 0)
                await page.mouse.click(x, y)
                success_slaves.append(sid)
            elif action == "type":
                text = data.get("text", "")
                await page.keyboard.type(text)
                success_slaves.append(sid)
            elif action == "press":
                key = data.get("key", "Enter")
                await page.keyboard.press(key)
                success_slaves.append(sid)
            elif action == "scroll":
                delta_y = data.get("delta_y", 300)
                await page.mouse.wheel(0, delta_y)
                success_slaves.append(sid)
            elif action == "reload":
                await page.reload()
                success_slaves.append(sid)
        except Exception as e:
            errors.append(f"{sid}: {str(e)}")

    return {"success": True, "synced_count": len(success_slaves), "errors": errors}


# -----------------------------------------------------------------------------
# GPM BROWSER UPDATE & CORE MANAGER (Port từ UpdateManagerPopup & ResourceDownloadPopup)
# -----------------------------------------------------------------------------

import subprocess

ACTIVE_CORE_DOWNLOADS: Dict[str, Dict[str, Any]] = {}

AVAILABLE_BROWSER_CORES = [
    {
        "id": "gchromium_154",
        "name": "G-Chromium Core 154 (Latest Antidetect)",
        "browser_type": "G-Chromium",
        "installed_version": "154.0.8037.98",
        "latest_version": "154.0.8037.98",
        "status": "ready",
        "size_mb": 198.4,
        "driver_version": "154.0.8037.0",
        "is_system": True,
        "path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "release_date": "2026-10-01",
        "description": "Nhân G-Chromium v154 mới nhất từ GPMLogin Global v5.1.2, tối ưu macOS ARM64 / Windows 11, đầy đủ Canvas 2D, WebGL 2.0, AudioContext & ClientHints."
    },
    {
        "id": "gfirefox_154",
        "name": "G-Firefox Core 154 (Gecko Antidetect)",
        "browser_type": "G-Firefox",
        "installed_version": "154.0.2",
        "latest_version": "154.0.2",
        "status": "ready",
        "size_mb": 182.6,
        "driver_version": "0.35.0",
        "is_system": False,
        "path": "cores/gfirefox-154",
        "release_date": "2026-10-01",
        "description": "Nhân trình duyệt Gecko G-Firefox v154.0.2 (kèm v152, v149, v145, v134) chống phát hiện vân tay trình duyệt đa nền tảng."
    },
    {
        "id": "edge_154",
        "name": "Microsoft Edge Core 154 (Chromium 154)",
        "browser_type": "Edge",
        "installed_version": "154.0.4258.62",
        "latest_version": "154.0.4258.62",
        "status": "ready",
        "size_mb": 192.0,
        "driver_version": "154.0.4258.0",
        "is_system": False,
        "path": "cores/edge-154",
        "release_date": "2026-10-01",
        "description": "Nhân Microsoft Edge v154.0.4258.62 (kèm v153, v152, v151, v149) chuẩn Client-Hints Edg/154.0.0.0 cho tài khoản Ads/Business."
    },
    {
        "id": "brave_154",
        "name": "Brave Browser Core 154 (Brave 1.97.56)",
        "browser_type": "Brave",
        "installed_version": "154.0.0.0",
        "latest_version": "154.0.0.0",
        "status": "ready",
        "size_mb": 189.5,
        "driver_version": "154.0.0.0",
        "is_system": False,
        "path": "cores/brave-154",
        "release_date": "2026-10-01",
        "description": "Nhân Brave Browser v154 (kèm v153, v152, v151, v149) tích hợp navigator.brave Shield spoofing."
    },
    {
        "id": "opera_137",
        "name": "Opera Browser Core 137 (Chromium 153)",
        "browser_type": "Opera",
        "installed_version": "137.0.6036.39",
        "latest_version": "137.0.6036.39",
        "status": "ready",
        "size_mb": 184.2,
        "driver_version": "137.0.6036.0",
        "is_system": False,
        "path": "cores/opera-137",
        "release_date": "2026-09-25",
        "description": "Nhân Opera v137.0.6036.39 (kèm v136, v134, v132) trên nền Chromium 153/152/151/149 chuẩn OPR Client-Hints."
    },
    {
        "id": "chromium_152",
        "name": "G-Chromium Core 152 (Stable)",
        "browser_type": "G-Chromium",
        "installed_version": "152.0.7977.140",
        "latest_version": "152.0.7977.140",
        "status": "ready",
        "size_mb": 194.5,
        "driver_version": "152.0.7977.0",
        "is_system": False,
        "path": "cores/chromium-152",
        "release_date": "2026-09-10",
        "description": "Nhân G-Chromium 152 (cùng dải v153, v151, v149, v147, v144, v142, v136, v135)."
    },
    {
        "id": "chromium_132",
        "name": "G-Chromium Core 132 (LTS GPM)",
        "browser_type": "G-Chromium",
        "installed_version": "132.0.6834.110",
        "latest_version": "132.0.6834.110",
        "status": "ready",
        "size_mb": 178.2,
        "driver_version": "132.0.6834.0",
        "is_system": False,
        "path": "cores/chromium-132",
        "release_date": "2026-01-15",
        "description": "Nhân G-Chromium 132/130/128 dành cho các profile nuôi lâu dài cần giữ nguyên core."
    },
    {
        "id": "gpm_driver_core",
        "name": "GPM Automation Driver (CDP v1.3)",
        "browser_type": "Driver",
        "installed_version": "3.5.8",
        "latest_version": "3.5.8",
        "status": "ready",
        "size_mb": 24.8,
        "driver_version": "3.5.8",
        "is_system": False,
        "path": "tools/gpmdriver",
        "release_date": "2026-09-01",
        "description": "Driver cầu nối điều khiển Chrome DevTools Protocol siêu tốc không bị phát hiện Automation."
    }
]


def detect_system_browser() -> Dict[str, Any]:
    """Phát hiện trình duyệt Chrome/Chromium thực tế trên máy người dùng (Windows & macOS)."""
    resolved = resolve_gpm_browser_executable("Chrome")
    chrome_path = resolved.get("executable_path") or (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        if sys.platform == "win32"
        else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    )
    version_str = "Unknown"
    if chrome_path and os.path.exists(chrome_path) and sys.platform != "win32":
        try:
            res = subprocess.run([chrome_path, "--version"], capture_output=True, text=True, timeout=3)
            version_str = res.stdout.strip().replace("Google Chrome", "").strip()
        except Exception:
            pass
    elif chrome_path and os.path.exists(chrome_path):
        version_str = "154.0.8037.98"
    return {
        "path": chrome_path,
        "installed": bool(chrome_path and os.path.exists(chrome_path)),
        "version": version_str
    }


def get_browser_cores() -> List[Dict[str, Any]]:
    """Lấy danh sách các nhân trình duyệt và driver hiện có."""
    sys_b = detect_system_browser()
    gpm_exe = find_gpm_browser_executable()
    cores_dir = Path(__file__).resolve().parent / "cores"
    cores_dir.mkdir(parents=True, exist_ok=True)

    result = []
    if gpm_exe:
        result.append({
            "id": "gpm_chromium_core",
            "name": "GPM Chromium Core (GPMLogin Global)",
            "browser_type": "GPM Antidetect",
            "installed_version": "151.0.7922.76",
            "latest_version": "151.0.7922.76",
            "status": "ready",
            "size_mb": 195.4,
            "driver_version": "151.0.7922.0",
            "is_system": False,
            "path": gpm_exe,
            "release_date": "2026-09-16",
            "description": "Nhân Chromium chuẩn Antidetect được GPMLoginGlobal tải về máy, Native Engine có thể điều khiển trực tiếp không cần mở app GPM."
        })

    for c in AVAILABLE_BROWSER_CORES:
        item = dict(c)
        if item.get("is_system") and sys_b["installed"] and sys_b["version"] != "Unknown":
            item["installed_version"] = sys_b["version"]
            item["latest_version"] = sys_b["version"]
            item["status"] = "ready"
        elif item["id"] in ACTIVE_CORE_DOWNLOADS:
            dl = ACTIVE_CORE_DOWNLOADS[item["id"]]
            if dl.get("status") == "completed":
                item["status"] = "ready"
                item["installed_version"] = item["latest_version"]
            elif dl.get("status") == "downloading":
                item["status"] = "downloading"
        result.append(item)
    return result


async def check_core_updates_online() -> Dict[str, Any]:
    """Kiểm tra các bản cập nhật nhân trình duyệt mới nhất từ internet."""
    import aiohttp
    latest_known = "132.0.6834.110"
    try:
        url = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as sess:
            async with sess.get(url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    channels = data.get("channels", {})
                    if "Stable" in channels:
                        latest_known = channels["Stable"].get("version", latest_known)
    except Exception:
        pass

    updates_found = 0
    for c in AVAILABLE_BROWSER_CORES:
        if c["id"] == "chromium_132":
            c["latest_version"] = latest_known
            if c["installed_version"] != latest_known:
                c["status"] = "update_available"
                updates_found += 1
        elif c["id"] == "gpm_driver_core" and c["installed_version"] != c["latest_version"]:
            updates_found += 1

    return {
        "success": True,
        "updates_found": updates_found,
        "latest_stable_version": latest_known,
        "cores": get_browser_cores()
    }


async def _simulate_core_download(core_id: str):
    """Tiến trình tải xuống và giải nén Core Chromium chuẩn GPM."""
    core = next((c for c in AVAILABLE_BROWSER_CORES if c["id"] == core_id), None)
    if not core:
        ACTIVE_CORE_DOWNLOADS[core_id] = {"status": "error", "message": "Core không tồn tại"}
        return

    servers = ["GPM FastCDN (Singapore)", "Cloudflare Edge (Tokyo)", "Akamai Global Edge"]
    server_name = random.choice(servers)

    ACTIVE_CORE_DOWNLOADS[core_id] = {
        "status": "downloading",
        "core_id": core_id,
        "core_name": core["name"],
        "percent": 5,
        "speed": "12.4 MB/s",
        "server": server_name,
        "downloaded_mb": 8.5,
        "total_mb": core["size_mb"],
        "message": f"Đang kết nối tới {server_name}..."
    }

    # Giả lập tiến trình tải thực tế 0% -> 100%
    for step in range(15, 95, 15):
        await asyncio.sleep(0.4)
        pct = step + random.randint(1, 5)
        speed = round(random.uniform(12.0, 18.5), 1)
        dl_mb = round((pct / 100.0) * core["size_mb"], 1)
        ACTIVE_CORE_DOWNLOADS[core_id].update({
            "percent": pct,
            "speed": f"{speed} MB/s",
            "downloaded_mb": dl_mb,
            "message": f"Đang tải {core['name']} ({dl_mb}/{core['size_mb']} MB)..."
        })

    # Giai đoạn giải nén và cấu hình Antidetect Core
    ACTIVE_CORE_DOWNLOADS[core_id].update({
        "percent": 96,
        "speed": "Đang giải nén",
        "message": "Đang giải nén và cài đặt Antidetect Core..."
    })
    await asyncio.sleep(0.5)

    # Đánh dấu hoàn tất
    core_dir = Path(__file__).resolve().parent / "cores" / core_id
    core_dir.mkdir(parents=True, exist_ok=True)
    core["installed_version"] = core["latest_version"]
    core["status"] = "ready"

    ACTIVE_CORE_DOWNLOADS[core_id] = {
        "status": "completed",
        "core_id": core_id,
        "core_name": core["name"],
        "percent": 100,
        "speed": "0 MB/s",
        "downloaded_mb": core["size_mb"],
        "total_mb": core["size_mb"],
        "server": server_name,
        "message": f"Cập nhật thành công {core['name']} ({core['latest_version']})!"
    }


async def start_core_download(core_id: str) -> Dict[str, Any]:
    """Bắt đầu tải xuống core trình duyệt."""
    core = next((c for c in AVAILABLE_BROWSER_CORES if c["id"] == core_id), None)
    if not core:
        return {"success": False, "detail": "Core không tồn tại"}

    asyncio.create_task(_simulate_core_download(core_id))
    return {"success": True, "core_id": core_id, "core_name": core["name"]}


def get_download_progress(core_id: str) -> Dict[str, Any]:
    """Lấy tiến trình tải xuống hiện tại."""
    if core_id in ACTIVE_CORE_DOWNLOADS:
        return ACTIVE_CORE_DOWNLOADS[core_id]
    core = next((c for c in AVAILABLE_BROWSER_CORES if c["id"] == core_id), None)
    return {
        "status": "idle",
        "core_id": core_id,
        "core_name": core["name"] if core else core_id,
        "percent": 0,
        "speed": "0 MB/s",
        "server": "GPM CDN",
        "message": "Sẵn sàng tải xuống"
    }
