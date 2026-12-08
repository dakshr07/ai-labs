"""Deterministic (no-LLM) natural language query and filter parser for Movie Buddy."""

from __future__ import annotations

from dataclasses import dataclass, field
import re


LANGUAGE_ALIASES: dict[str, str] = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "kannada": "Kannada",
    "kanada": "Kannada",
    "sandalwood": "Kannada",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "korean": "Korean",
    "kdrama": "Korean",
    "k-drama": "Korean",
    "japanese": "Japanese",
    "anime": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

PLATFORM_ALIASES: list[tuple[str, str]] = [
    (r"\bnetflix\b|\bnetflx\b", "Netflix"),
    (r"\bprime\s*video\s*add\s*on\b", "Prime Video add on"),
    (r"\bamazon\s*\(?\s*rent\s*or\s*buy\s*\)?\b", "Amazon (rent or buy)"),
    (r"\bamazon\s*prime(?:\s*video)?\b|\bprime\s*video\b|\bprime\b", "Amazon Prime Video"),
    (r"\bjio\s*hotstar\b|\bhotstar\b|\bdisney\+?\s*hotstar\b", "JioHotstar"),
    (r"\bzee\s*5\b", "ZEE5"),
    (r"\bsony\s*liv\b", "SonyLIV"),
    (r"\bmx\s*player\b", "MX Player"),
    (r"\byoutube\b|\byt\b", "YouTube"),
    (r"\bsun\s*nxt\b", "Sun NXT"),
    (r"\bapple\s*tv\s*add\s*on\b", "Apple TV add on"),
    (r"\bapple\s*tv\+?\b", "Apple TV"),
    (r"\bvi\s*movies(?:\s*and\s*tv)?\b", "Vi Movies and TV"),
    (r"\blionsgate(?:\s*play)?\b", "Lionsgate Play"),
    (r"\bmanorama\s*max\b", "ManoramaMAX"),
    (r"\bcrunchyroll\b", "Crunchyroll"),
    (r"\baha\b", "aha"),
    (r"\bmubi\b", "MUBI"),
    (r"\bshemaroo(?:\s*me)?\b", "ShemarooMe"),
    (r"\bhungama(?:\s*play)?\b", "Hungama Play"),
    (r"\bgoogle\s*play(?:\s*movies)?\b", "Google Play Movies"),
]

GENRE_ALIASES: list[tuple[str, str]] = [
    (r"\bthrillers?\b", "Thriller"),
    (r"\bcomed(?:y|ies)\b|\bromcom\b", "Comedy"),
    (r"\bromanc(?:e|es)\b|\bromantic\b|\bromcom\b", "Romance"),
    (r"\bhorror\b|\bscary\b", "Horror"),
    (r"\bsci[\s-]*fi\b|\bscience\s+fiction\b", "Science Fiction"),
    (r"\bmyster(?:y|ies)\b", "Mystery"),
    (r"\baction\b", "Action"),
    (r"\badventure\b", "Adventure"),
    (r"\bcrime\b", "Crime"),
    (r"\bdramas?\b", "Drama"),
    (r"\banimat(?:ed|ion)\b|\banime\b", "Animation"),
    (r"\bfantasy\b", "Fantasy"),
    (r"\bdocumentar(?:y|ies)\b", "Documentary"),
]

CONTENT_EXCLUSIONS: list[tuple[str, str]] = [
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?gore\b", "Gore"),
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?violence\b", "Violence"),
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?drugs?\b", "Drugs"),
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?(?:sexual\s+content|nudity|sex)\b", "Sexual content"),
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?(?:suicide|self[\s-]*harm)\b", "Suicide or self harm"),
    (r"\b(?:no|without|avoid|skip)\s+(?:any\s+)?(?:adults?\s*only|a[\s-]*rated)\b", "Adults only (A)"),
]

ERA_MAP: dict[str, str] = {
    "30s": "1930s", "1930s": "1930s",
    "40s": "1940s", "1940s": "1940s",
    "50s": "1950s", "1950s": "1950s",
    "60s": "1960s", "1960s": "1960s",
    "70s": "1970s", "1970s": "1970s",
    "80s": "1980s", "1980s": "1980s",
    "90s": "1990s", "1990s": "1990s",
    "2000s": "2000s",
    "2010s": "2010s",
    "2020s": "2020s",
}


@dataclass
class ParsedQuery:
    """Structured constraints and vibe text extracted deterministically."""

    raw_query: str
    vibe_query: str
    media_type: str | None = None
    languages: list[str] = field(default_factory=list)
    eras: list[str] = field(default_factory=list)
    min_year: int | None = None
    max_year: int | None = None
    min_runtime_min: int | None = None
    max_runtime_min: int | None = None
    max_seasons: int | None = None
    length_buckets: list[str] = field(default_factory=list)
    platform_groups: list[str] = field(default_factory=list)
    free_only: bool = False
    certifications: list[str] = field(default_factory=list)
    intensities: list[str] = field(default_factory=list)
    watch_with: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    exclude_content_notes: list[str] = field(default_factory=list)
    more_like_title: str | None = None

    def active_filters(self) -> list[str]:
        """List human-readable active filter keys for diagnostics and relaxation."""
        active: list[str] = []
        if self.media_type:
            active.append("media_type")
        if self.languages:
            active.append("languages")
        if self.eras:
            active.append("eras")
        if self.min_year is not None or self.max_year is not None:
            active.append("year_range")
        if self.min_runtime_min is not None or self.max_runtime_min is not None:
            active.append("runtime")
        if self.max_seasons is not None:
            active.append("max_seasons")
        if self.length_buckets:
            active.append("length_buckets")
        if self.platform_groups:
            active.append("platform_groups")
        if self.free_only:
            active.append("free_only")
        if self.certifications:
            active.append("certifications")
        if self.intensities:
            active.append("intensities")
        if self.watch_with:
            active.append("watch_with")
        if self.genres:
            active.append("genres")
        if self.exclude_content_notes:
            active.append("exclude_content_notes")
        return active


def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _extract_more_like_title(text: str) -> str | None:
    patterns = [
        r"(?:more\s+like|similar\s+to|(?:movies|series|shows|films)\s+like)\s+[\"']?([^\"',;?!\n]+?)[\"']?(?:\s*(?:,|;|\bbut\b|\bin\b|\bon\b|\bwith\b|\bunder\b|\bfree\b)|$)",
    ]
    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if match:
            candidate = match.group(1).strip(" .?!\"'")
            if candidate:
                return candidate
    return None


def _parse_runtime_bounds(lower: str) -> tuple[int | None, int | None, list[str], int | None]:
    min_rt: int | None = None
    max_rt: int | None = None
    buckets: list[str] = []
    max_seasons: int | None = None

    # Upper bound in hours (e.g., "under 2 hours", "less than 1.5 hrs", "< 2 hours")
    for m in re.finditer(
        r"(?:under|less\s+than|below|within|max|<=?)\s*(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b",
        lower,
    ):
        mins = int(round(float(m.group(1)) * 60))
        max_rt = mins if max_rt is None else min(max_rt, mins)

    # Upper bound in minutes (e.g., "under 90 minutes", "< 120 mins")
    for m in re.finditer(
        r"(?:under|less\s+than|below|within|max|<=?)\s*(\d+)\s*(?:minutes?|mins?|m)\b",
        lower,
    ):
        mins = int(m.group(1))
        max_rt = mins if max_rt is None else min(max_rt, mins)

    # Lower bound in hours / minutes (e.g., "over 2.5 hours", "at least 120 mins")
    for m in re.finditer(
        r"(?:over|more\s+than|above|at\s+least|>=?)\s*(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b",
        lower,
    ):
        mins = int(round(float(m.group(1)) * 60))
        min_rt = mins if min_rt is None else max(min_rt, mins)

    for m in re.finditer(
        r"(?:over|more\s+than|above|at\s+least|>=?)\s*(\d+)\s*(?:minutes?|mins?|m)\b",
        lower,
    ):
        mins = int(m.group(1))
        min_rt = mins if min_rt is None else max(min_rt, mins)

    # Standalone "3-hour movie" / "2 hour film"
    if min_rt is None and max_rt is None:
        m = re.search(r"\b(\d+(?:\.\d+)?)[\s-]*(?:hour|hr)\s+(?:movie|film)\b", lower)
        if m:
            target = int(round(float(m.group(1)) * 60))
            min_rt = max(30, target - 20)
            max_rt = target + 20

    if re.search(r"\bshort\s+episodes?\b", lower):
        buckets.append("Short episodes (under 30 min)")

    m_seasons = re.search(r"\b(?:under|max|only)?\s*(\d+)\s*seasons?\b|\bmini[\s-]*series\b", lower)
    if m_seasons:
        max_seasons = int(m_seasons.group(1)) if m_seasons.group(1) else 1

    return min_rt, max_rt, buckets, max_seasons


def parse_query(query: str) -> ParsedQuery:
    """Parse natural-language user query into deterministic filters and vibe text."""
    raw = query.strip()
    lower = raw.lower()

    # 1. Format (Movie vs Series)
    has_movie = bool(re.search(r"\b(?:movies?|films?)\b", lower))
    has_series = bool(re.search(r"\b(?:series|shows?|tv\s*shows?|k[\s-]*dramas?|mini[\s-]*series)\b", lower))
    media_type: str | None = None
    if has_movie and not has_series:
        media_type = "Movie"
    elif has_series and not has_movie:
        media_type = "Series"

    # 2. Languages / Industries
    languages: list[str] = []
    for token, lang in LANGUAGE_ALIASES.items():
        if re.search(rf"\b{re.escape(token)}\b", lower):
            languages.append(lang)
    languages = _dedup_preserve(languages)

    # 3. Eras & Release Years
    eras: list[str] = []
    for token, era_val in ERA_MAP.items():
        if re.search(rf"\b{re.escape(token)}\b", lower):
            eras.append(era_val)
    eras = _dedup_preserve(eras)

    min_year: int | None = None
    max_year: int | None = None
    m_after = re.search(r"\b(?:after|since|from)\s+(19\d{2}|20\d{2})\b", lower)
    if m_after:
        min_year = int(m_after.group(1))
    m_before = re.search(r"\b(?:before|until|pre[\s-]*)(19\d{2}|20\d{2})\b", lower)
    if m_before:
        max_year = int(m_before.group(1))
    if min_year is None and max_year is None and not eras:
        m_exact = re.search(r"\b(?:in|year)\s+(19\d{2}|20\d{2})\b", lower)
        if m_exact:
            y = int(m_exact.group(1))
            min_year, max_year = y, y
    if re.search(r"\brecent\b|\blatest\b|\bnew\s+releases?\b", lower) and not eras and min_year is None:
        eras.append("2020s")

    # 4. Runtime / Length / Seasons
    min_rt, max_rt, length_buckets, max_seasons = _parse_runtime_bounds(lower)

    # 5. Platforms (canonical platform_group)
    platform_groups: list[str] = []
    for pat, pg in PLATFORM_ALIASES:
        if re.search(pat, lower):
            platform_groups.append(pg)
    platform_groups = _dedup_preserve(platform_groups)

    # 6. Free to watch (exclude false positives like "worry free" or "free from")
    free_only = bool(
        re.search(
            r"\bfree\s+to\s+watch\b|\bfree\s+with\s+ads\b|\bwatch\s+(?:it\s+)?(?:for\s+)?free\b|\bfor\s+free\b|\bfree\s+(?:movies?|films?|series|shows?)\b|(?:^|,\s*)free(?:\s*,|$)",
            lower,
        )
    )

    # 7. Certification (strict U / kids safety; never infer Unknown as safe)
    certifications: list[str] = []
    if re.search(r"\bu[\s-]*rated\b|\bonly\s+u\b|\bkids?\s+safe\b|\bfor\s+kids\b|\bchildren\b", lower):
        certifications.append("U")

    # 8. Intensity
    intensities: list[str] = []
    if re.search(r"\bnot\s+(?:too\s+)?heavy\b|\bno\s+heavy\b", lower):
        intensities.extend(["Light", "Medium"])
    else:
        if re.search(r"\blight\b|\blighthearted\b|\bchill\b|\bcomforting\b|\beasy\s+watch\b", lower):
            intensities.append("Light")
        if re.search(r"\bheavy\b|\bintense\b|\bgritty\b|\bbrutal\b", lower):
            intensities.append("Heavy")
    intensities = _dedup_preserve(intensities)

    # 9. Watch with
    watch_with: list[str] = []
    if re.search(r"\bfamily\b|\bparents\b", lower):
        watch_with.append("Family")
    if re.search(r"\bfriends\b|\bbuddies\b|\bgang\b", lower):
        watch_with.append("Friends")
    if re.search(r"\bdate(?:\s+night)?\b|\bpartner\b|\bgirlfriend\b|\bboyfriend\b|\bwife\b|\bhusband\b", lower):
        watch_with.append("Date")
    if re.search(r"\balone\b|\bsolo\b|\bby\s+myself\b", lower):
        watch_with.append("Alone")
    watch_with = _dedup_preserve(watch_with)

    # 10. Genres
    genres: list[str] = []
    for pat, genre in GENRE_ALIASES:
        if re.search(pat, lower):
            genres.append(genre)
    genres = _dedup_preserve(genres)

    # 11. Content note exclusions
    exclusions: list[str] = []
    for pat, note in CONTENT_EXCLUSIONS:
        if re.search(pat, lower):
            exclusions.append(note)
    if "Family" in watch_with and "Adults only (A)" not in exclusions:
        exclusions.append("Adults only (A)")
    exclusions = _dedup_preserve(exclusions)

    # 12. More-like seed title
    more_like_title = _extract_more_like_title(raw)

    return ParsedQuery(
        raw_query=raw,
        vibe_query=raw,
        media_type=media_type,
        languages=languages,
        eras=eras,
        min_year=min_year,
        max_year=max_year,
        min_runtime_min=min_rt,
        max_runtime_min=max_rt,
        max_seasons=max_seasons,
        length_buckets=length_buckets,
        platform_groups=platform_groups,
        free_only=free_only,
        certifications=certifications,
        intensities=intensities,
        watch_with=watch_with,
        genres=genres,
        exclude_content_notes=exclusions,
        more_like_title=more_like_title,
    )
