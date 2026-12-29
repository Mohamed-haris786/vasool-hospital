"""Small dependency-free helpers shared across the app."""

from __future__ import annotations

import re
from datetime import date, time
from decimal import Decimal, InvalidOperation

WEEKDAY_NAMES = {
    0: 'Monday',
    1: 'Tuesday',
    2: 'Wednesday',
    3: 'Thursday',
    4: 'Friday',
    5: 'Saturday',
    6: 'Sunday',
}

WEEKDAY_SHORT = {
    0: 'Mon',
    1: 'Tue',
    2: 'Wed',
    3: 'Thu',
    4: 'Fri',
    5: 'Sat',
    6: 'Sun',
}

_NON_DIGIT_RE = re.compile(r'\D')
_SLOT_RE = re.compile(r'^(\d{1,2}):(\d{2})(?::\d{2})?$')
_ISO_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def format_time(value: time) -> str:
    """Return a friendly 12-hour label, e.g. 09:00 -> '9:00 AM'."""
    return value.strftime('%I:%M %p').lstrip('0')


def format_time_24(value: time) -> str:
    """Return the 24-hour form value used by slot inputs, e.g. '09:00'."""
    return value.strftime('%H:%M')


def format_inr(amount) -> str:
    """Format a rupee amount with Indian digit grouping, e.g. 1000 -> '₹1,000'."""
    try:
        value = Decimal(amount).quantize(Decimal('1'))
    except (InvalidOperation, TypeError, ValueError):
        return '₹0'
    negative = value < 0
    digits = str(abs(int(value)))
    if len(digits) > 3:
        last_three = digits[-3:]
        rest = digits[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        digits = ','.join(groups + [last_three])
    return f"{'-' if negative else ''}₹{digits}"


def parse_iso_date(raw) -> date | None:
    """Parse a strict YYYY-MM-DD string, returning None when empty or invalid."""
    if not raw:
        return None
    value = str(raw).strip()
    # date.fromisoformat() also accepts compact forms such as 20261228;
    # only the dashed YYYY-MM-DD format is valid for this application.
    if not _ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def normalize_slot_value(raw) -> str:
    """Normalise 'HH:MM' / 'HH:MM:SS' input to 'HH:MM'; return '' when invalid."""
    if raw is None:
        return ''
    match = _SLOT_RE.match(str(raw).strip())
    if not match:
        return ''
    hour, minute = int(match.group(1)), int(match.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f'{hour:02d}:{minute:02d}'
    return ''


def parse_slot_time(raw) -> time | None:
    """Parse a slot string into a datetime.time, or None when invalid."""
    value = normalize_slot_value(raw)
    if not value:
        return None
    hour, minute = (int(part) for part in value.split(':'))
    return time(hour, minute)


def normalize_indian_mobile(raw) -> str | None:
    """Return a clean 10-digit Indian mobile number, accepting +91 / 0 prefixes."""
    digits = _NON_DIGIT_RE.sub('', str(raw or ''))
    if len(digits) == 12 and digits.startswith('91'):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith('0'):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in '6789':
        return digits
    return None


def format_phone(phone) -> str:
    """Format a stored 10-digit number as '+91 98765 43210'."""
    digits = _NON_DIGIT_RE.sub('', str(phone or ''))
    if len(digits) == 10:
        return f'+91 {digits[:5]} {digits[5:]}'
    return str(phone or '')
