"""Parse pasted handles, TikTok profile URLs, and CSV exports into targets."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse

from .config import (
    DEFAULT_NICHE,
    MAX_NICHE_LENGTH,
    PRIORITY_MAX,
    PRIORITY_MIN,
    TIKTOK_PROFILE_TEMPLATE,
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{2,24}$")
AT_HANDLE_RE = re.compile(r"(?<![\w.])@([A-Za-z0-9._]{2,24})")
DOMAIN_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?[^/\s]+\.[^/\s]+", re.I)

_HEADER_ALIASES = {
    "username": {
        "username",
        "user",
        "user_name",
        "handle",
        "account",
        "tiktok",
        "tiktok_username",
        "name",
    },
    "profile_url": {
        "profile_url",
        "url",
        "profile",
        "profile_link",
        "link",
        "tiktok_url",
    },
    "niche_tag": {"niche", "niche_tag", "tag", "category"},
    "priority": {"priority", "score", "rank"},
}


@dataclass(frozen=True, slots=True)
class Target:
    username: str
    profile_url: str
    niche_tag: str = DEFAULT_NICHE
    priority: int = 0


@dataclass(frozen=True, slots=True)
class ParseIssue:
    line_number: int
    raw: str
    reason: str


@dataclass(slots=True)
class ParsedTargets:
    targets: list[Target] = field(default_factory=list)
    duplicates: list[ParseIssue] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)


def _canonical_username(value: str) -> str | None:
    candidate = value.strip().lstrip("@").strip()
    if USERNAME_RE.fullmatch(candidate):
        return candidate
    return None


def extract_username(value: str) -> str | None:
    """Extract a TikTok username from an @handle, bare name, or profile URL."""

    raw = (value or "").strip()
    if not raw:
        return None

    lowered = raw.lower()
    looks_like_url = (
        "://" in raw
        or "tiktok.com" in lowered
        or ("/" in raw and bool(DOMAIN_URL_RE.match(raw)))
    )
    if looks_like_url:
        candidate_url = raw if "://" in raw else f"https://{raw}"
        parsed = urlparse(candidate_url)
        host = (parsed.netloc or "").lower().split(":")[0]
        if host == "tiktok.com" or host.endswith(".tiktok.com"):
            for segment in parsed.path.split("/"):
                segment = unquote(segment).strip()
                if segment.startswith("@"):
                    return _canonical_username(segment[1:])
        # Some copied links omit the scheme and parse as a path. Be permissive
        # only when the text itself clearly contains a TikTok @handle.
        if "tiktok.com" in lowered:
            match = AT_HANDLE_RE.search(raw)
            if match:
                return _canonical_username(match.group(1))
        return None

    match = AT_HANDLE_RE.search(raw)
    if match:
        return _canonical_username(match.group(1))
    return _canonical_username(raw)


def build_profile_url(username: str) -> str:
    return TIKTOK_PROFILE_TEMPLATE.format(username=username)


def clean_niche(value: str | None, default: str = DEFAULT_NICHE) -> str:
    niche = re.sub(r"\s+", " ", (value or "").strip())
    niche = niche[:MAX_NICHE_LENGTH].strip().lower()
    fallback = re.sub(r"\s+", " ", (default or DEFAULT_NICHE).strip())
    return niche or fallback[:MAX_NICHE_LENGTH].strip().lower() or DEFAULT_NICHE


def parse_priority(value: str | int | None, default: int = 0) -> int:
    if value is None or str(value).strip() == "":
        priority = default
    else:
        try:
            priority = int(float(str(value).strip()))
        except (TypeError, ValueError):
            priority = default
    return max(PRIORITY_MIN, min(PRIORITY_MAX, priority))


def _header_key(value: str) -> str:
    return re.sub(r"[\s-]+", "_", value.strip().lower())


def _detect_header(row: list[str]) -> dict[str, int] | None:
    mapping: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = _header_key(cell)
        for field_name, aliases in _HEADER_ALIASES.items():
            if key in aliases and field_name not in mapping:
                mapping[field_name] = index
    if "username" in mapping or "profile_url" in mapping:
        return mapping
    return None


def _row_value(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def parse_targets(
    text: str,
    *,
    default_niche: str = DEFAULT_NICHE,
    default_priority: int = 0,
) -> ParsedTargets:
    """Parse a paste/CSV string.

    Supported formats:
    - one bare handle or TikTok URL per line;
    - ``username, niche, priority`` per line;
    - CSV with headers such as ``username,profile_url,niche_tag,priority``.
    """

    result = ParsedTargets()
    if not text or not text.strip():
        return result

    cleaned_lines: list[str] = []
    for line in text.replace("\ufeff", "").splitlines():
        if line.strip().startswith("#"):
            cleaned_lines.append("")
        else:
            cleaned_lines.append(line)
    cleaned_text = "\n".join(cleaned_lines)
    reader = csv.reader(io.StringIO(cleaned_text))
    rows: list[tuple[int, list[str]]] = []
    try:
        for line_number, row in enumerate(reader, start=1):
            if not any(cell.strip() for cell in row):
                continue
            rows.append((line_number, row))
    except csv.Error as exc:
        result.issues.append(ParseIssue(0, "", f"Could not read CSV: {exc}"))
        return result

    if not rows:
        return result

    header_map = _detect_header(rows[0][1])
    start_index = 1 if header_map else 0
    seen: dict[str, Target] = {}
    fallback_niche = clean_niche(default_niche)
    fallback_priority = parse_priority(default_priority)

    for line_number, row in rows[start_index:]:
        raw = ", ".join(cell.strip() for cell in row if cell.strip())
        if header_map:
            username_raw = _row_value(row, header_map.get("username"))
            url_raw = _row_value(row, header_map.get("profile_url"))
            niche_raw = _row_value(row, header_map.get("niche_tag"))
            priority_raw = _row_value(row, header_map.get("priority"))
        else:
            username_raw = _row_value(row, 0)
            url_raw = ""
            niche_raw = _row_value(row, 1)
            priority_raw = _row_value(row, 2)
            # A two-column row with a URL in the first cell is still a target.
            if extract_username(username_raw) is None and url_raw:
                username_raw, url_raw = url_raw, username_raw

        username = extract_username(username_raw) or extract_username(url_raw)
        if not username:
            result.issues.append(
                ParseIssue(line_number, raw, "No valid TikTok username found.")
            )
            continue

        target = Target(
            username=username,
            profile_url=build_profile_url(username),
            niche_tag=clean_niche(niche_raw, fallback_niche),
            priority=parse_priority(priority_raw, fallback_priority),
        )
        key = username.lower()
        if key in seen:
            result.duplicates.append(
                ParseIssue(line_number, raw, f"Duplicate of @{seen[key].username}.")
            )
            continue
        seen[key] = target
        result.targets.append(target)

    return result


def merge_parsed_sources(parsed_sources: list[ParsedTargets]) -> ParsedTargets:
    """Merge independently parsed sources without ever re-reading their headers.

    Each source is parsed on its own so a CSV header in a second source can never
    become a target. Cross-source duplicates are kept as informational issues.
    """

    merged = ParsedTargets()
    seen: dict[str, str] = {}
    for parsed in parsed_sources:
        merged.duplicates.extend(parsed.duplicates)
        merged.issues.extend(parsed.issues)
        for target in parsed.targets:
            key = target.username.casefold()
            if key in seen:
                merged.duplicates.append(
                    ParseIssue(
                        line_number=0,
                        raw=target.username,
                        reason=f"Duplicate of @{seen[key]} across import sources.",
                    )
                )
                continue
            seen[key] = target.username
            merged.targets.append(target)
    return merged


def csv_template() -> str:
    return (
        "username,profile_url,niche_tag,priority\n"
        "example_creator,https://www.tiktok.com/@example_creator,booktok,60\n"
        "another_creator,https://www.tiktok.com/@another_creator,fitnesstok,40\n"
    )
