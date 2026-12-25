"""Client đọc mã OTP từ email cho `account_vault` (tách gọn từ facebook_reg_engine cũ):
- MailForSpamClient (`@mailforspam.com`)
- FivePhutMailClient (`@5phut.online`, tự host trên VPS)
- MicrosoftImapOAuth2Client (Hotmail/Outlook qua dongvanfb OAuth2 API + fallback IMAP4_SSL XOAUTH2)
"""
from __future__ import annotations

import asyncio
import base64
import html as _html
import os
import random
import re
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

import httpx

DONGVAN_CODE_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
    "Content-Type": "application/json",
    "Origin": "https://dongvanfb.net",
    "Priority": "u=1, i",
    "Referer": "https://dongvanfb.net/",
    "Sec-Ch-Ua": '"Google Chrome";v="155", "Chromium";v="155", "Not(A:Brand";v="24"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"macOS"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
}

DONGVAN_ALL_TYPES = "all,facebook,instagram,twitter,apple,tiktok,amazon,lazada,shopee,kakaotalk,telegram"


class MailForSpamClient:
    """Client cho https://mailforspam.com (REST API: https://api.mailforspam.com)."""

    API_BASE = "https://api.mailforspam.com"
    DOMAIN = "mailforspam.com"
    PROVIDER = "MailForSpam"

    def __init__(self, prefix: str = ""):
        self.prefix = prefix.strip()

    async def get_new_mail(self, fullname: str = "") -> Dict[str, Any]:
        slug = re.sub(r"[^a-z0-9]", "", (fullname or self.prefix or "creator").lower())[:12] or "creator"
        email = f"{slug}{random.randint(10000, 99999)}@{self.DOMAIN}"
        return {"success": True, "email": email, "password": "", "provider": self.PROVIDER}

    async def try_get_otp(self, mail_data: Dict[str, Any], max_attempts: int = 15, delay_sec: int = 4) -> Dict[str, Any]:
        email = (mail_data.get("email") or "").strip().lower()
        if not email:
            return {"success": False, "message": f"Thiếu địa chỉ email @{self.DOMAIN}"}
        if "@" not in email:
            email = f"{email}@{self.DOMAIN}"
        enc_email = urllib.parse.quote(email, safe="")
        headers = {
            "Accept": "application/json",
            "Origin": f"https://{self.DOMAIN}",
            "Referer": f"https://{self.DOMAIN}/",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        }
        async with httpx.AsyncClient(headers=headers, timeout=15.0, follow_redirects=True) as client:
            for attempt in range(max_attempts):
                try:
                    r = await client.get(
                        f"{self.API_BASE}/api/mailboxes/{enc_email}/emails",
                        params={"page": 1, "page_size": 10, "sort_by": "date", "sort_order": "desc"},
                    )
                    if r.status_code == 200:
                        data = r.json()
                        emails = data.get("emails") if isinstance(data, dict) else []
                        for item in (emails or []):
                            if not isinstance(item, dict):
                                continue
                            subj = str(item.get("subject") or "")
                            msg_id = str(item.get("id") or "")
                            m_subj = re.search(r"(?<!\d)(\d{5,8})(?!\d)", subj)
                            if m_subj and not (len(m_subj.group(1)) == 4 and m_subj.group(1).startswith("202")):
                                return {"success": True, "otp": m_subj.group(1), "attempt": attempt + 1, "subject": subj}
                            if msg_id:
                                rd = await client.get(f"{self.API_BASE}/api/mailboxes/{enc_email}/emails/{urllib.parse.quote(msg_id, safe='')}")
                                if rd.status_code == 200:
                                    d_obj = rd.json()
                                    raw_txt = str(d_obj.get("body_text") or d_obj.get("body_html") or "")
                                    compact = re.sub(r"\s+", "", raw_txt)
                                    if len(compact) >= 24 and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", compact):
                                        try:
                                            raw_txt = base64.b64decode(compact).decode("utf-8", errors="ignore")
                                        except Exception:
                                            pass
                                    clean_txt = _html.unescape(re.sub(r"<[^>]+>", " ", raw_txt))
                                    for cand in re.findall(r"(?<!\d)(\d{5,8})(?!\d)", f"{subj} {clean_txt}"):
                                        if not (len(cand) == 4 and cand.startswith("202")):
                                            return {"success": True, "otp": cand, "attempt": attempt + 1, "subject": subj}
                except Exception:
                    pass
                await asyncio.sleep(delay_sec)
        return {"success": False, "message": f"Không nhận được mã OTP trên {email} sau {max_attempts} lần kiểm tra"}


class FivePhutMailClient(MailForSpamClient):
    """Temp-mail tự host (API clone mailforspam) trên cùng VPS."""

    API_BASE = os.getenv("TEMPMAIL_API", "http://127.0.0.1:8025")
    DOMAIN = "5phut.online"
    PROVIDER = "5phutMail"


class MicrosoftImapOAuth2Client:
    """Đọc mã OTP từ Hotmail/Outlook qua dongvanfb fast API + fallback IMAP4_SSL XOAUTH2."""

    def __init__(
        self,
        email: str,
        refresh_token: str,
        client_id: str = "9e5f94bc-e8a4-4e73-b8be-63364c29d753",
        pass_mail: str = "",
        on_token_refresh: Optional[Callable[[str, str], None]] = None,
    ):
        self.email = email.strip()
        self.refresh_token = refresh_token.strip()
        self.client_id = client_id.strip() or "9e5f94bc-e8a4-4e73-b8be-63364c29d753"
        self.pass_mail = pass_mail.strip()
        self.on_token_refresh = on_token_refresh
        self._cached_access_token = ""
        self._token_expires_at = 0.0

    async def get_access_token(self) -> Optional[str]:
        now = time.time()
        if self._cached_access_token and now < self._token_expires_at:
            return self._cached_access_token

        token_url = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
        data = {
            "client_id": self.client_id,
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                res = await client.post(token_url, data=data)
                if res.status_code == 200:
                    data_obj = res.json()
                    new_rf = data_obj.get("refresh_token")
                    if new_rf and new_rf != self.refresh_token:
                        self.refresh_token = new_rf
                        if self.on_token_refresh:
                            try:
                                self.on_token_refresh(self.email, new_rf)
                            except Exception:
                                pass
                    acc_token = data_obj.get("access_token")
                    if acc_token:
                        self._cached_access_token = acc_token
                        self._token_expires_at = now + int(data_obj.get("expires_in", 3500)) - 60
                        return acc_token
            except Exception:
                pass
        return None

    def _sync_read_imap(self, access_token: str) -> List[Dict[str, Any]]:
        import email as _email
        import email.utils
        import imaplib
        from email.header import decode_header

        def decode_mime(val):
            if not val:
                return ""
            try:
                res = []
                for text, enc in decode_header(val):
                    res.append(text.decode(enc or "utf-8", errors="ignore") if isinstance(text, bytes) else str(text))
                return "".join(res)
            except Exception:
                return str(val)

        messages: List[Dict[str, Any]] = []
        try:
            auth_str = f"user={self.email}\x01auth=Bearer {access_token}\x01\x01"
            mail = imaplib.IMAP4_SSL("outlook.office365.com", 993, timeout=12)
            mail.authenticate("XOAUTH2", lambda _: auth_str.encode("utf-8"))
            for folder in ("INBOX", "Junk"):
                try:
                    mail.select(folder)
                    _, data = mail.search(None, "ALL")
                    if data and data[0]:
                        for msg_id in reversed(data[0].split()[-10:]):
                            try:
                                _, mdata = mail.fetch(msg_id, "(RFC822)")
                                if mdata and mdata[0] and len(mdata[0]) > 1:
                                    msg = _email.message_from_bytes(mdata[0][1])
                                    subj = decode_mime(msg.get("Subject", ""))
                                    frm = decode_mime(msg.get("From", ""))
                                    msg_ts = 0
                                    if msg.get("Date"):
                                        try:
                                            msg_ts = int(email.utils.parsedate_to_datetime(msg.get("Date")).timestamp())
                                        except Exception:
                                            pass
                                    body = ""
                                    if msg.is_multipart():
                                        for part in msg.walk():
                                            if part.get_content_type() in ("text/plain", "text/html"):
                                                pl = part.get_payload(decode=True)
                                                if pl:
                                                    body += pl.decode("utf-8", errors="ignore")
                                    else:
                                        pl = msg.get_payload(decode=True)
                                        if pl:
                                            body = pl.decode("utf-8", errors="ignore")
                                    messages.append({
                                        "id": msg_id.decode(),
                                        "from": frm,
                                        "subject": subj,
                                        "body": body[:800],
                                        "timestamp": msg_ts,
                                    })
                            except Exception:
                                pass
                except Exception:
                    pass
            try:
                mail.close()
                mail.logout()
            except Exception:
                pass
        except Exception:
            pass
        return messages

    async def try_get_otp_fast_api(
        self,
        filter_type: str = "tiktok",
        prev_code: str = "",
        prev_date: str = "",
    ) -> Optional[Dict[str, Any]]:
        if not self.refresh_token or not self.client_id:
            return None
        req_type = filter_type if filter_type in ("facebook", "tiktok", "instagram", "apple", "telegram") else DONGVAN_ALL_TYPES
        payload = {
            "email": self.email,
            "pass": self.pass_mail,
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
            "type": req_type,
        }
        try:
            async with httpx.AsyncClient(headers=DONGVAN_CODE_HEADERS, timeout=15.0) as client:
                res = await client.post("https://tools.dongvanfb.net/api/get_code_oauth2", json=payload)
                if res.status_code == 200:
                    data = res.json()
                    if data.get("status") and data.get("code"):
                        cur_date = str(data.get("date") or "").strip()
                        m = re.search(r"\b\d{5,8}\b", str(data.get("code")).strip())
                        if m:
                            otp_val = m.group(0)
                            if not (prev_code and otp_val == prev_code and (not cur_date or cur_date == prev_date)):
                                return {
                                    "success": True,
                                    "otp": otp_val,
                                    "subject": data.get("content", ""),
                                    "from": data.get("from", ""),
                                    "date": cur_date,
                                    "method": "dongvan_get_code_oauth2",
                                }

                msg_res = await client.post(
                    "https://tools.dongvanfb.net/api/get_messages_oauth2",
                    json={"email": self.email, "pass": self.pass_mail, "refresh_token": self.refresh_token, "client_id": self.client_id},
                )
                if msg_res.status_code == 200:
                    mdata = msg_res.json()
                    messages = mdata.get("messages") or mdata.get("data") or mdata.get("list_data") or []
                    if isinstance(messages, list):
                        for msg_item in messages[:10]:
                            if not isinstance(msg_item, dict):
                                continue
                            from_field = msg_item.get("from")
                            if isinstance(from_field, list) and from_field:
                                m_from = str(from_field[0].get("address") or from_field[0].get("name") or "")
                            elif isinstance(from_field, dict):
                                m_from = str(from_field.get("address") or from_field.get("name") or "")
                            else:
                                m_from = str(from_field or msg_item.get("sender") or "")
                            m_subj = str(msg_item.get("subject") or "")
                            m_body = str(msg_item.get("message") or msg_item.get("body") or msg_item.get("content") or msg_item.get("snippet") or "")
                            m_date = str(msg_item.get("date") or "")
                            header_comb = f"{m_from} {m_subj}".lower()
                            if filter_type == "tiktok" and not any(k in header_comb for k in ("tiktok", "bytedance")):
                                continue
                            clean_body = re.sub(r"<[^>]+>", " ", m_body)
                            m_otp = re.search(r"(?:code\s+is\s+|mã\s+là\s+|mã:\s*|xác nhận:\s*)(\d{5,8})\b", f"{m_subj} {clean_body}", re.IGNORECASE)
                            if not m_otp:
                                m_otp = re.search(r"\b(\d{5,8})\b", m_subj)
                            if m_otp:
                                otp_val = m_otp.group(1)
                                if prev_code and otp_val == prev_code and (not m_date or m_date == prev_date):
                                    continue
                                return {
                                    "success": True,
                                    "otp": otp_val,
                                    "subject": m_subj,
                                    "from": m_from,
                                    "date": m_date,
                                    "method": "dongvan_get_messages_oauth2",
                                }
        except Exception:
            pass
        return None
