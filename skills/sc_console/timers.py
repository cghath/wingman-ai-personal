"""Understands spoken timer orders without the AI. No Wingman imports.

"Set a timer for ten minutes", "refinery timer for 2 hours", "20 minute timer
called scan", "cancel the refinery timer", "cancel all timers".
"""

import re

MAX_SECONDS = 24 * 3600
_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}
_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "a": 1, "an": 1,
}  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
         "ninety": 90}  # fmt: skip
_NUMBER = (
    r"(?:\d+(?:\.\d+)?|(?:" + "|".join(_TENS) + r")(?:[\s-](?:one|two|three|four|five|six|seven|eight|nine))?|"
    + "|".join(sorted(_ONES, key=len, reverse=True)) + r")"
)
_UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)"
_PART = rf"(?:{_NUMBER}[\s-]+(?:and\s+a\s+half\s+)?{_UNIT}(?:\s+and\s+a\s+half)?|half\s+an?\s+{_UNIT})"
_DURATION = rf"(?P<duration>{_PART}(?:(?:\s*,?\s+and\s+|\s*,\s*|\s+){_PART})*)"
_NAME = r"(?P<name>[a-z0-9][a-z0-9 '-]{0,30}?)"
_START = r"^(?:(?:hey\s+)?computer[,.!\s]+)?(?:please\s+)?"
_END = r"\s*(?:please)?[.!?]*$"
_SET = [
    # set a timer for 10 minutes [called refinery]
    rf"{_START}(?:set|start|add|create|make|give\s+me|i\s+need)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?timer\s+"
    rf"(?:for\s+|of\s+)?{_DURATION}(?:\s+(?:called|named|for|labell?ed|on)\s+(?:the\s+)?{_NAME})?{_END}",
    # set a refinery timer for 2 hours / refinery timer for 2 hours
    rf"{_START}(?:(?:set|start|add|create|make)\s+)?(?:a\s+|an\s+|the\s+)?{_NAME}\s+timer\s+(?:for\s+|of\s+)?{_DURATION}{_END}",
    # [set a] 20 minute timer [called scan] / timer 5 minutes
    rf"{_START}(?:(?:set|start|add|create|make)\s+)?(?:a\s+|an\s+)?{_DURATION}\s+timer"
    rf"(?:\s+(?:called|named|for|labell?ed|on)\s+(?:the\s+)?{_NAME})?{_END}",
    rf"{_START}timer\s+(?:for\s+)?{_DURATION}{_END}",
]
_SET = [re.compile(pattern, re.IGNORECASE) for pattern in _SET]
_CANCEL = re.compile(
    rf"{_START}(?:cancel|stop|clear|remove|delete|end)\s+(?:the\s+|my\s+)?(?:(?P<all>all)\s+(?:the\s+|my\s+)?)?"
    rf"(?:{_NAME}\s+)?timers?{_END}",
    re.IGNORECASE,
)
_NOT_NAMES = {"a", "an", "the", "new", "my", "set", "start"}


def _number(text: str) -> float:
    text = text.lower().strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    total = 0
    for word in re.split(r"[\s-]+", text):
        total += _TENS.get(word, _ONES.get(word, 0))
    return float(total)


def duration_seconds(text: str) -> int:
    """'an hour and a half' -> 5400, '2 hours 30 minutes' -> 9000."""
    total = 0.0
    part = re.compile(
        rf"(?:(?P<half_only>half\s+an?)|(?P<number>{_NUMBER}))[\s-]+(?P<pre>and\s+a\s+half\s+)?"
        rf"(?P<unit>{_UNIT})(?P<post>\s+and\s+a\s+half)?",
        re.IGNORECASE,
    )
    for match in part.finditer(text):
        unit = _UNITS[re.sub(r"s$", "", match.group("unit").lower())]
        amount = 0.5 if match.group("half_only") else _number(match.group("number"))
        if match.group("pre") or match.group("post"):
            amount += 0.5
        total += amount * unit
    return int(round(total))


def _clean_name(name: str | None) -> str:
    name = " ".join((name or "").lower().split()).strip(" '-")
    return "" if name in _NOT_NAMES else name


def parse_set(transcript: str) -> tuple[int, str] | None:
    """(seconds, name) for an order to start a timer; name may be ''."""
    text = " ".join(str(transcript).split())
    for pattern in _SET:
        match = pattern.match(text)
        if match:
            seconds = duration_seconds(match.group("duration"))
            if 0 < seconds <= MAX_SECONDS:
                return seconds, _clean_name(match.groupdict().get("name"))
            return None
    return None


def parse_cancel(transcript: str) -> str | None:
    """The timer to cancel: its name, '' for the only or newest one, '*' for
    all. None when the sentence is not a cancel order."""
    match = _CANCEL.match(" ".join(str(transcript).split()))
    if not match:
        return None
    if match.group("all"):
        return "*"
    return _clean_name(match.group("name"))


def spoken_duration(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    parts = [
        f"{amount} {unit}{'' if amount == 1 else 's'}"
        for amount, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second"))
        if amount
    ]
    return " ".join(parts) or "0 seconds"
