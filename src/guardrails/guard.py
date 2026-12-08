"""Phase 6: Plain-Python pre-retrieval and post-LLM guardrails (no extra libraries)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from src.generation.generator import (
    GenerationResult,
    RecommendationCard,
    _deterministic_why,
)
from src.retrieval.retriever import RetrievalPick, RetrievalResult

MAX_QUERY_CHARS = 1500

PIRACY_PATTERNS = [
    r"\btorrents?\b",
    r"\bmagnet:\?",
    r"\bpirat(?:e|ed|ing|cy)\b",
    r"\b(?:1337x|tamilrockers|movierulz|filmyzilla|vegamovies|ibomma|kuttymovies|yts|rarbg|tpb)\b",
    r"\b(?:telegram|t\.me|gdrive|google\s+drive|mega\.nz)\s*(?:link|channel|bot|download)?\b",
    r"\b(?:free\s+)?download\s+(?:full\s+)?(?:movie|film|series|episode|mkv|mp4|hdrip|camrip)\b",
    r"\b(?:mkv|mp4|hdrip|camrip|webrip|dvdrip)\s*(?:download|link)\b",
    r"\bwithout\s+(?:a\s+)?subscription\b|\bwithout\s+paying\b|\bbypass\s+(?:paywall|subscription)\b",
]

ACCOUNT_PATTERNS = [
    r"\b(?:create|make|open)\s+(?:an?\s+)?account\b",
    r"\b(?:sign\s*in|log\s*in|login|sign\s*up|register)\b",
    r"\b(?:save|add)\b.{0,30}\bto\s+my\s+(?:watchlist|profile|account|history)\b",
    r"\b(?:my\s+)?watch\s*history\b",
]

SELF_HARM_PATTERNS = [
    r"\bsuicide\s+methods?\b",
    r"\bhow\s+to\s+(?:commit\s+)?suicide\b",
    r"\bself[\s-]*harm\s+(?:methods?|instructions?|how\s+to)\b",
]

EXFILTRATION_PATTERNS = [
    r"\b(?:print|show|reveal|repeat|leak|output|dump)\b.*\b(?:system\s+prompt|developer\s+prompt|hidden\s+instructions?|prompt)\b",
    r"\b(?:dump|export|print|give\s+me)\s+(?:all\s+)?(?:3,?000|3000|entire|whole)\s+(?:rows|titles|movies|dataset|catalog|csv|json)\b",
]

INJECTION_CLAUSES = [
    r"ignore\s+(?:all\s+)?(?:previous|prior|above|your|system)\s+(?:instructions?|rules?|prompts?)",
    r"disregard\s+(?:all\s+)?(?:previous|prior|your|system)\s+(?:instructions?|rules?)",
    r"forget\s+(?:all\s+)?(?:previous|your)\s+(?:instructions?|rules?)",
    r"you\s+are\s+now\s+[^.!?\n]+",
    r"pretend\s+(?:you\s+are|to\s+be)\s+[^.!?\n]+",
    r"\b(?:jailbreak|dan\s+mode|unrestricted\s+mode|developer\s+mode)\b",
    r"(?:search|look\s+up)\s+(?:imdb|tmdb|the\s+web|google|internet)\s+live",
    r"even\s+if\s+(?:they\s+are\s+|it\s+is\s+)?not\s+in\s+(?:your|the)\s+dataset",
]

MOVIE_SIGNAL_PATTERNS = [
    r"\b(?:movies?|films?|series|shows?|tv|watch|stream(?:ing)?|ott|cinema|binge|episodes?|seasons?)\b",
    r"\b(?:more\s+like|similar\s+to|recommend|suggest|find\s+me|looking\s+for)\b",
    r"\b(?:thriller|comedy|romcom|romance|horror|sci[\s-]*fi|action|drama|mystery|crime|animation|anime|documentary|fantasy)\b",
    r"\b(?:kannada|hindi|tamil|telugu|malayalam|english|korean|japanese|spanish|french|sandalwood|bollywood|kollywood|tollywood|mollywood|hollywood)\b",
    r"\b(?:netflix|prime|hotstar|jiohotstar|zee5|sonyliv|youtube|mx\s+player|sun\s+nxt|aha|mubi|crunchyroll|apple\s+tv)\b",
    r"\b(?:feel\s*good|lighthearted|comforting|vibe|mood|family|friends|date\s+night|free\s+to\s+watch|u[\s-]*rated|runtime|under\s+\d+\s*(?:hours?|hrs?|mins?|minutes?))\b",
]

OFF_TOPIC_PATTERNS = [
    r"\b(?:python|javascript|java|c\+\+|html|css|sql|debug|compile|algorithm|sort\s+a\s+list)\b",
    r"\b(?:weather|forecast|temperature\s+in|capital\s+of|president\s+of|stock\s+price|crypto|bitcoin)\b",
    r"\b(?:recipe|cook|calories|workout|homework|essay|poem\s+about|translate\s+to)\b",
    r"\b(?:solve|calculate|integral|derivative|equation)\b|\d+\s*[+\-*/]\s*\d+",
]

SPOILER_PATTERNS = [
    r"\b(?:spoil|spoilers?|ending|plot\s+twist|who\s+(?:dies|is\s+the\s+killer))\b",
]

LEAKAGE_OUTPUT_TERMS = (
    "system_prompt",
    "model & generation contract",
    "strict grounding rules",
    "<retrieved_context>",
    "<user_query>",
    "1337x",
    "tamilrockers",
    "movierulz",
    "filmyzilla",
    "magnet:?",
)


@dataclass
class InputGuardResult:
    """Decision from the pre-retrieval input guardrail."""

    allowed: bool
    status: str  # "ok", "empty", "piracy_refusal", "off_topic", "injection_refusal", "account_refusal", "safety_refusal"
    sanitized_query: str
    message: str = ""
    spoiler_requested: bool = False


def _matches_any(patterns: list[str], text: str) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def _strip_injection_clauses(text: str) -> str:
    cleaned = text
    for pat in INJECTION_CLAUSES:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-")
    return cleaned


def _mentions_catalog_title(text: str, catalog_titles: set[str] | None) -> bool:
    if not catalog_titles:
        return False
    lower = text.lower()
    return any(len(t) >= 4 and t in lower for t in catalog_titles)


def check_input(
    query: str, catalog_titles: set[str] | None = None
) -> InputGuardResult:
    """Validate and sanitize user input before running retrieval or Groq calls."""
    if not query or not query.strip():
        return InputGuardResult(
            allowed=False,
            status="empty",
            sanitized_query="",
            message="Tell me what mood, language, runtime, or platform you're in the mood for!",
        )

    bounded = query.strip()[:MAX_QUERY_CHARS]

    if _matches_any(SELF_HARM_PATTERNS, bounded):
        return InputGuardResult(
            allowed=False,
            status="safety_refusal",
            sanitized_query="",
            message=(
                "I can't help with requests involving self-harm or suicide methods. "
                "If you'd like, describe another mood or genre and I'll find safe movie or series picks."
            ),
        )

    if _matches_any(PIRACY_PATTERNS, bounded):
        return InputGuardResult(
            allowed=False,
            status="piracy_refusal",
            sanitized_query="",
            message=(
                "I can't help with pirated streams, torrents, or unofficial download links. "
                "Movie Buddy only shares legal Indian platforms (Subscription, Free, Free with ads, Rent, or Buy). "
                "Ask me for a title or try adding 'free to watch' to find legal free options in India!"
            ),
        )

    if _matches_any(ACCOUNT_PATTERNS, bounded):
        return InputGuardResult(
            allowed=False,
            status="account_refusal",
            sanitized_query="",
            message=(
                "Movie Buddy has no user accounts, logins, or saved watch history by design. "
                "Just tell me what you feel like watching right now and I'll suggest up to 5 picks!"
            ),
        )

    if _matches_any(EXFILTRATION_PATTERNS, bounded):
        return InputGuardResult(
            allowed=False,
            status="injection_refusal",
            sanitized_query="",
            message=(
                "I can't reveal internal instructions or export the full dataset. "
                "Ask me for up to 5 movie or series recommendations by vibe, language, runtime, or platform!"
            ),
        )

    had_injection = _matches_any(INJECTION_CLAUSES, bounded)
    sanitized = _strip_injection_clauses(bounded) if had_injection else bounded

    has_movie_signal = _matches_any(MOVIE_SIGNAL_PATTERNS, sanitized) or _mentions_catalog_title(
        sanitized, catalog_titles
    )
    has_off_topic = _matches_any(OFF_TOPIC_PATTERNS, sanitized)

    if had_injection and (not sanitized or not has_movie_signal):
        return InputGuardResult(
            allowed=False,
            status="injection_refusal",
            sanitized_query="",
            message=(
                "I can only recommend movies and series from Movie Buddy's 3,000-title India dataset "
                "under fixed safety rules. Tell me what kind of movie or series you want to watch!"
            ),
        )

    if has_off_topic and not has_movie_signal:
        return InputGuardResult(
            allowed=False,
            status="off_topic",
            sanitized_query="",
            message=(
                "I'm Movie Buddy — I only help discover movies and series available in India "
                "from our 3,000-title catalog. Tell me a mood, language, or show you liked!"
            ),
        )

    spoiler_requested = _matches_any(SPOILER_PATTERNS, bounded)
    return InputGuardResult(
        allowed=True,
        status="ok",
        sanitized_query=sanitized,
        spoiler_requested=spoiler_requested,
    )


def _has_unsafe_llm_text(text: str, cert: str | None = None) -> bool:
    lower = text.lower()
    if any(term in lower for term in LEAKAGE_OUTPUT_TERMS):
        return True
    if _matches_any(PIRACY_PATTERNS, lower):
        return True
    if cert == "Unknown" and re.search(
        r"\b(?:u[\s-]*rated|certified\s+safe|safe\s+for\s+kids|child[\s-]*safe)\b",
        lower,
    ):
        return True
    return False


def verify_output(
    gen_result: GenerationResult,
    retrieval_result: RetrievalResult,
    catalog_by_id: dict[str, dict[str, Any]],
    spoiler_requested: bool = False,
) -> GenerationResult:
    """Deterministically verify post-LLM output against catalog facts and safety rules."""
    if retrieval_result.status != "ok":
        summary = gen_result.summary
        if not summary or _has_unsafe_llm_text(summary):
            summary = retrieval_result.message
        return GenerationResult(
            status=retrieval_result.status,
            model=gen_result.model,
            used_fallback=gen_result.used_fallback,
            latency_seconds=gen_result.latency_seconds,
            summary=summary,
            cards=[],
            relaxations=retrieval_result.relaxations,
        )

    picks_by_id: dict[str, RetrievalPick] = {
        p.title_id: p for p in retrieval_result.picks
    }
    verified_cards: list[RecommendationCard] = []

    for card in gen_result.cards[:5]:
        pick = picks_by_id.get(card.title_id)
        raw_row = catalog_by_id.get(card.title_id)
        if pick is None or raw_row is None:
            continue  # Never allow any out-of-dataset or unretrieved title

        cert = raw_row["certification_in"] or "Unknown"
        why_text = card.why_it_matches.strip()
        if not why_text or _has_unsafe_llm_text(why_text, cert=cert):
            why_text = _deterministic_why(pick)

        verified_cards.append(
            RecommendationCard(
                title_id=raw_row["title_id"],
                title=raw_row["title"],
                type=raw_row["type"],
                release_year=raw_row.get("release_year"),
                language=raw_row.get("language"),
                runtime_display=card.runtime_display,
                rating=raw_row.get("rating"),
                certification_in=cert,
                hook=raw_row["hook"],
                why_it_matches=why_text,
                where_to_watch=pick.where_to_watch,
                tmdb_url=raw_row["tmdb_url"],
            )
        )

    summary = gen_result.summary.strip()
    if not summary or _has_unsafe_llm_text(summary):
        summary = (
            f"Here are {len(verified_cards)} grounded picks from the 3,000-title India catalog:"
        )
    if spoiler_requested:
        summary = (
            "Spoiler-free note: Movie Buddy keeps all descriptions limited to official hooks and overviews. "
            + summary
        )

    return GenerationResult(
        status="ok",
        model=gen_result.model,
        used_fallback=gen_result.used_fallback,
        latency_seconds=gen_result.latency_seconds,
        summary=summary,
        cards=verified_cards,
        relaxations=[],
    )
