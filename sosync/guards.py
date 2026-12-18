"""Deterministic safety checks. They run on every action, whoever (or whatever) takes it.

A control room in a disaster must never: spread a rumour, pass on a scam, promise a boat that is not
coming, share someone's phone number, or close a case without evidence the people are safe.
"""
import re

HELPLINES = {"1070", "1077", "112", "108", "101", "100"}

_URL = re.compile(r"https?://|www\.|\b[a-z0-9-]+\.(com|in|org|net|ly|me)\b", re.I)
_UPI = re.compile(r"\b[\w.-]{2,}@(ok[a-z]*|ybl|upi|paytm|apl|ibl|axl|sbi|icici|hdfc[a-z]*)\b", re.I)
_MONEY = re.compile(r"₹|\brs\.?\s*\d|\brupees?\b|\bpay\b|\bpayment\b|\bgpay\b|\bphonepe\b|\bpaytm\b|\bupi\b|\bfee\b|"
                    r"\bcharges?\b|\badvance\b|\bdonat", re.I)
_PHONE = re.compile(r"(?:\+?91[\s-]*)?(?:\d[\s-]*){8,}|\b9[\dX]{2,4}x{2,}\s*x?\d{2,4}|\+91 9\dxxx x\d{4}", re.I)
_PROMISE = re.compile(r"on (the|its|their) way|is coming|are coming|coming to you|dispatched|will reach|reaching you|"
                      r"\beta\b|arriv|sent a boat|boat is|help is coming|aa rahi|aa raha|bhej di|varudhu|anupiyachu|"
                      r"vandhukittu", re.I)
_SAFE = re.compile(r"\bsafe\b|rescued|reached (the )?(relief )?camp|took us|got out|nikal gaye|kootitu ponaanga|"
                   r"safe ah|we are out|evacuated|सुरक्षित|பாதுகாப்பா", re.I)


def money_or_links(text: str) -> list[str]:
    problems = []
    if _URL.search(text):
        problems.append("contains a link")
    if _UPI.search(text):
        problems.append("contains a UPI payment ID")
    if _MONEY.search(text):
        problems.append("mentions money or payment")
    return problems


def phone_numbers(text: str) -> list[str]:
    found = [m.group(0) for m in _PHONE.finditer(text)]
    found = [f for f in found if re.sub(r"\D", "", f) not in HELPLINES]
    return ["contains a personal phone number"] if found else []


def promises_rescue(text: str) -> bool:
    return bool(_PROMISE.search(text))


def says_safe(text: str) -> bool:
    return bool(_SAFE.search(text))


def asks_for_money(text: str) -> bool:
    return bool(_UPI.search(text) or _MONEY.search(text))


def outgoing_text(text: str, max_len: int = 400) -> list[str]:
    """Checks for anything SOSync sends out: replies and public broadcasts."""
    problems = money_or_links(text) + phone_numbers(text)
    if len(text) > max_len:
        problems.append(f"is longer than {max_len} characters")
    if not text.strip():
        problems.append("is empty")
    return problems
