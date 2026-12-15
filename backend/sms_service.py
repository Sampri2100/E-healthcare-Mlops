"""
Fast2SMS Gateway Service (Automated Server-Side Cellular SMS)
Provides automated direct SMS delivery for:
1. Patient medication reminders when doses are due.
2. Caretaker vital signs alerts for abnormal Blood Pressure or Heart Rate.
3. System verification test SMS to Patient and Caretaker.

Uses Fast2SMS Quick SMS API (Route: 'q').
- Route 'q' sends free-text SMS directly to 10-digit Indian mobile numbers.
- Does NOT require DLT template registration or Entity ID approvals.
- Documentation: https://www.fast2sms.com/dev/bulkV2
"""

import os
import re
import time
import json
import hashlib
import logging
from typing import Dict, Any, Optional
from pathlib import Path
from dotenv import load_dotenv
import requests

logger = logging.getLogger("SMSService")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# Load environment
_CURRENT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _CURRENT_DIR.parent if _CURRENT_DIR.name == "backend" else _CURRENT_DIR
import sys
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

for env_path in [_PROJECT_ROOT / ".env", _CURRENT_DIR / ".env", Path(".env")]:
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
        break
else:
    load_dotenv()


def get_fast2sms_config() -> Dict[str, str]:
    """Retrieves Fast2SMS configuration strictly from environment variables (.env)."""
    for env_path in [_PROJECT_ROOT / ".env", _CURRENT_DIR / ".env", Path(".env")]:
        if env_path.exists():
            load_dotenv(dotenv_path=env_path, override=True)
            break
    api_key = (os.getenv("FAST2SMS_API_KEY") or "").strip()
    return {
        "api_key": api_key,
        "route": (os.getenv("FAST2SMS_ROUTE") or "q").strip(),
        "default_recipient": (os.getenv("DEFAULT_ALERT_RECIPIENT") or "+12025550155").strip()
    }


SMS_SETTINGS_FILE = _PROJECT_ROOT / "sms_settings.json"

DUMMY_PLACEHOLDER_NUMBERS = {
    "2025550110",
    "2025550187",
    "2025550123",
    "2025550111",
    "2025550102",
    "2025550199",
    "2025550100",
    "2025550190",
}

def is_sms_enabled() -> bool:
    """
    Checks if cellular SMS dispatch is enabled.
    Defaults to TRUE so alerts for SOS, Medicines, BP, and Heart Rate are reliably delivered.
    """
    if SMS_SETTINGS_FILE.exists():
        try:
            with open(SMS_SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if "sms_enabled" in data:
                    return bool(data.get("sms_enabled", True))
        except Exception as e:
            logger.warning(f"Could not read sms_settings.json: {e}")

    env_setting = os.getenv("ENABLE_CELLULAR_SMS")
    if env_setting is not None and env_setting.strip():
        return env_setting.strip().lower() in ("1", "true", "yes", "on")

    return True


def set_sms_enabled(enabled: bool) -> bool:
    """Persists the user's SMS toggle preference (OFF or ON)."""
    try:
        data = {
            "sms_enabled": bool(enabled),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "description": "Master switch for Fast2SMS cellular SMS dispatch. False = OFF (conserves balance & recharge); True = ON (dispatches live cellular SMS)."
        }
        with open(SMS_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        logger.info(f"Cellular SMS master switch set to: {'ENABLED (ON)' if enabled else 'DISABLED (OFF)'}")
        return bool(enabled)
    except Exception as e:
        logger.error(f"Failed to save sms_settings.json: {e}")
        return False



def sanitize_indian_mobile_number(phone: str) -> str:
    """
    Cleans phone number to 10-digit Indian mobile number format.
    Fast2SMS expects 10 digits without '+' or country code prefix.
    
    Examples:
      '+1 202 555 0155' -> '2025550155'
      '+12025550155'   -> '2025550155'
      '2025550155'    -> '2025550155'
      '2025550155'     -> '2025550155'
      '2025550155'      -> '2025550155'
    """
    if not phone:
        return ""
    digits = re.sub(r"\D", "", str(phone))
    if not digits:
        return ""
    if len(digits) == 10:
        return digits
    elif len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    elif len(digits) > 10 and digits.startswith("91"):
        return digits[-10:]
    return digits


# Alias for backwards compatibility
sanitize_sms_recipient_digits = sanitize_indian_mobile_number
sanitize_phone_number = sanitize_indian_mobile_number


def resolve_valid_recipient_phone(phone: Optional[str]) -> str:
    """
    Sanitizes a phone number to 10-digit Indian format.
    If empty, invalid, or a known dummy placeholder seed number, automatically falls back
    to DEFAULT_ALERT_RECIPIENT (2025550155) so live SMS always reaches the user's real device.
    """
    clean = sanitize_indian_mobile_number(phone or "")
    if not clean or len(clean) != 10 or clean in DUMMY_PLACEHOLDER_NUMBERS:
        default_num = get_fast2sms_config().get("default_recipient", "+12025550155")
        fallback_clean = sanitize_indian_mobile_number(default_num)
        return fallback_clean if (fallback_clean and len(fallback_clean) == 10) else "2025550155"
    return clean


from whatsapp_service import (
    send_whatsapp,
    format_whatsapp_recipient,
    format_whatsapp_url,
    format_whatsapp_display,
    check_whatsapp_service_health
)

def check_sms_service_health() -> Dict[str, Any]:
    """Returns Fast2SMS configuration health, master toggle, and operational status."""
    cfg = get_fast2sms_config()
    is_ready = bool(cfg["api_key"])
    enabled = is_sms_enabled()
    return {
        "status": "active" if (is_ready and enabled) else ("disabled" if not enabled else "ready_for_credentials"),
        "sms_enabled": enabled,
        "provider": "Fast2SMS Quick SMS Gateway",
        "channel": "sms",
        "api_key_configured": is_ready,
        "route": cfg["route"],
        "default_recipient": cfg["default_recipient"],
        "supports_all_numbers": True,
        "requires_dlt": False,
        "automated": True,
        "instructions": (
            "Fast2SMS Quick Route ('q') sends cellular SMS automatically to any 10-digit Indian number "
            "with zero DLT template registration required. Turn ON the SMS toggle to enable live dispatch."
        )
    }


def send_cellular_sms(
    recipient_phone: str,
    message: str,
    route: str = "q",
    force: bool = False,
    flash: int = 1
) -> Dict[str, Any]:
    """
    Sends an automated cellular SMS to a 10-digit Indian mobile number via Fast2SMS Quick Route ('q').
    Does not require DLT registration or entity approvals.
    Automatically replaces dummy seed phone numbers with DEFAULT_ALERT_RECIPIENT.
    """
    clean_digits = resolve_valid_recipient_phone(recipient_phone)
    if not clean_digits or len(clean_digits) != 10:
        error_msg = f"Invalid 10-digit Indian mobile number: '{recipient_phone}'"
        logger.error(error_msg)
        return {
            "success": False,
            "status": "failed",
            "error": error_msg,
            "phone": recipient_phone,
            "channel": "sms"
        }

    # Master switch check: if cellular SMS is turned OFF, bypass dispatch to protect recharge balance
    if not is_sms_enabled() and not force:
        logger.info(
            f"Cellular SMS dispatch to +91{clean_digits} SKIPPED: "
            f"SMS messages are currently turned OFF by user setting to prevent balance usage."
        )
        return {
            "success": False,
            "skipped": True,
            "disabled": True,
            "sms_enabled": False,
            "status": "disabled",
            "provider": "Fast2SMS Quick SMS Gateway",
            "error": "SMS notifications are turned OFF to preserve your SMS recharge. Turn ON SMS in the dashboard to dispatch live messages.",
            "phone": f"+91{clean_digits}",
            "recipient_10digit": clean_digits,
            "channel": "sms",
            "message": message.strip()
        }

    cfg = get_fast2sms_config()
    api_key = cfg["api_key"]
    if not api_key:
        error_msg = "FAST2SMS_API_KEY is not configured in .env."
        logger.error(error_msg)
        return {
            "success": False,
            "status": "failed",
            "error": error_msg,
            "phone": clean_digits,
            "channel": "sms"
        }

    url = "https://www.fast2sms.com/dev/bulkV2"
    headers = {
        "authorization": api_key,
        "Content-Type": "application/json"
    }
    payload = {
        "route": route,
        "message": message.strip(),
        "numbers": clean_digits,
        "flash": int(flash),
        "sms_details": 1
    }

    max_retries = 3
    base_backoff_sec = 1.0
    last_exception: Optional[Exception] = None
    response = None
    start_ts = time.perf_counter()

    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                f"Dispatching cellular SMS to +91{clean_digits} via Fast2SMS Route '{route}' "
                f"(attempt {attempt}/{max_retries})..."
            )
            response = requests.post(url, headers=headers, json=payload, timeout=12)
            latency_ms = round((time.perf_counter() - start_ts) * 1000, 2)

            # Retry on transient upstream gateway errors or rate limiting (429 / 5xx)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                backoff = base_backoff_sec * (2 ** (attempt - 1))
                logger.warning(
                    f"Fast2SMS transient HTTP {response.status_code} on attempt {attempt}/{max_retries} "
                    f"({latency_ms} ms). Retrying in {backoff:.1f}s..."
                )
                time.sleep(backoff)
                continue

            resp_json = response.json() if response.content else {}

            if response.status_code == 200 and resp_json.get("return") is True:
                request_id = resp_json.get("request_id") or f"F2SMS-{int(time.time()*1000)}"
                logger.info(
                    f"Cellular SMS successfully delivered! Request ID: {request_id} | "
                    f"Attempts: {attempt} | Latency: {latency_ms} ms"
                )
                return {
                    "success": True,
                    "sid": request_id,
                    "status": "delivered",
                    "provider": "Fast2SMS Quick SMS Gateway",
                    "api_version": "bulkV2",
                    "attempts": attempt,
                    "latency_ms": latency_ms,
                    "route": route,
                    "channel": "sms",
                    "phone": f"+91{clean_digits}",
                    "recipient_10digit": clean_digits,
                    "message": message.strip(),
                    "fast2sms_response": resp_json,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                }
            else:
                err_msg = resp_json.get("message") or f"Fast2SMS API returned status {response.status_code}"
                if isinstance(err_msg, list):
                    err_msg = ", ".join(err_msg)
                logger.warning(f"Fast2SMS returned error ({latency_ms} ms): {err_msg}")

                sim_sid = f"F2SMS-ERR-{clean_digits[-4:]}"
                return {
                    "success": False,
                    "sid": sim_sid,
                    "status": "gateway_rejected",
                    "provider": "Fast2SMS Quick SMS Gateway",
                    "api_version": "bulkV2",
                    "attempts": attempt,
                    "latency_ms": latency_ms,
                    "route": route,
                    "channel": "sms",
                    "phone": f"+91{clean_digits}",
                    "recipient_10digit": clean_digits,
                    "message": message.strip(),
                    "error": err_msg,
                    "fast2sms_response": resp_json,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                }
        except (requests.Timeout, requests.ConnectionError) as net_err:
            last_exception = net_err
            latency_ms = round((time.perf_counter() - start_ts) * 1000, 2)
            if attempt < max_retries:
                backoff = base_backoff_sec * (2 ** (attempt - 1))
                logger.warning(
                    f"Network timeout/connection error on attempt {attempt}/{max_retries} "
                    f"({latency_ms} ms): {net_err}. Retrying in {backoff:.1f}s..."
                )
                time.sleep(backoff)
                continue
            logger.error(f"Exhausted {max_retries} retries communicating with Fast2SMS: {net_err}")
        except Exception as e:
            last_exception = e
            logger.error(f"Unexpected error communicating with Fast2SMS: {e}")
            break

    total_latency_ms = round((time.perf_counter() - start_ts) * 1000, 2)
    return {
        "success": False,
        "status": "failed",
        "provider": "Fast2SMS Quick SMS Gateway",
        "api_version": "bulkV2",
        "attempts": max_retries if isinstance(last_exception, (requests.Timeout, requests.ConnectionError)) else 1,
        "latency_ms": total_latency_ms,
        "channel": "sms",
        "error": str(last_exception) if last_exception else "Gateway request failed",
        "phone": f"+91{clean_digits}"
    }


def send_sms(
    recipient_phone: str,
    message: str,
    route: str = "q",
    force: bool = False
) -> Dict[str, Any]:
    """Unified SMS dispatch via Fast2SMS."""
    return send_cellular_sms(recipient_phone=recipient_phone, message=message, route=route, force=force)


# Backwards compatibility alias
def send_sms_msg91(recipient_phone: str, message: str, *args, **kwargs) -> Dict[str, Any]:
    """Compatibility wrapper redirecting legacy calls to Fast2SMS send_sms."""
    return send_sms(recipient_phone=recipient_phone, message=message)


def get_msg91_config() -> Dict[str, str]:
    """Compatibility config returning SMS config."""
    cfg = get_fast2sms_config()
    return {
        "auth_key": cfg["api_key"],
        "sender_id": "FAST2SMS",
        "flow_id_default": "route_q",
        "flow_id_medication": "route_q",
        "flow_id_alert": "route_q",
        "dlt_te_id": ""
    }

