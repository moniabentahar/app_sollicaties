"""Scoring engine — ranks each JobListing against the candidate's profile."""

import re as _re

from src.models import JobListing, ScoredListing
from src.profile import (
    TARGET_TITLES,
    CORE_SKILLS,
    PREFERRED_LANGUAGES,
    EXCLUDE_KEYWORDS,
    BELGIUM_INDICATORS,
    REMOTE_INDICATORS,
)

# Score weights
_TITLE_MATCH = 3
_TASK_DOMAIN = 2         # marketing role recognised from its tasks, not its title
_BELGIUM = 2
_PREFERRED_LANG = 2
_SKILL_EACH = 1
_SKILL_CAP = 4      # max bonus from skills
_REMOTE = 1
_PENALTY_JUNIOR = -3
_PENALTY_OFFSITE = -2
_SENIOR_TITLE = 2       # manager/head/director level — the candidate's level
_PENALTY_BELOW_LEVEL = -2  # coordinator/medewerker-level roles

TIER_STRONG = "strong"
TIER_CONSIDER = "consider"
TIER_LOW = "low"

_LANG_CODES = {"nl": "dutch", "fr": "french", "en": "english", "de": "german"}
# The same languages as written in Dutch/French vacancy texts.
_LANG_NAMES = {
    "dutch": ("nederlands", "néerlandais", "neerlandais", "nederlandstalig", "néerlandophone"),
    "french": ("frans", "français", "francais", "franstalig", "francophone"),
}

_TIER_THRESHOLDS = {
    TIER_STRONG: 7,
    TIER_CONSIDER: 5,
}

# Marketing / sponsorship / partnership domain. A listing only counts as a real
# match — and can only be tiered strong/consider — if its TITLE contains one of
# these (or one of the CV's target titles). This keeps non-marketing Belgian/
# French roles (payroll "gestionnaire paie", office manager, HR business partner)
# out of the strong list, and pulls the explicitly-wanted sponsorship/partnership
# roles in by giving them the title-match bonus.
_DOMAIN_TITLE_TERMS = frozenset({
    # Core marketing
    "marketing", "marketeer", "brand", "merk", "communicat", "campaign", "campagne",
    "content", "social media", "seo", "search engine", "sea marketing", "digital marketing",
    "growth marketing", "growth manager", "head of growth", "growth lead", "growth hacker",
    "advertising", "advertentie", "media planner", "media buyer",
    "activation", "activatie", "crm", "go-to-market", "demand generation", "chief marketing",
    "influencer", "employer brand", "go to market", "product marketing",
    # Events & sponsoring
    "event manager", "events manager", "event & ", "eventmanager", "event marke", "evenement",
    "sponsor", "sponsoring", "sponsorship",
    # Partnerships (also covered by _is_partner_role)
    "partnership", "partnerships", "partner manager",
    # PR / public relations / community
    "public relations", "pr manager", "pr officer", "pr & ", "persrelaties",
    "woordvoerder", "press officer", "press relations", "community manager",
})

# Titles that match a broad domain term but are not actually marketing/comms work
# (e.g. "content moderator" = trust & safety, not content marketing).
_DOMAIN_EXCLUDE_TERMS = frozenset({
    "moderator", "moderation",
    # HR / recruitment roles that mention marketing, branding or partners
    "recruit", "sourcer", "talent partner", "talent acquisition",
    # IT/product roles where "communications" means telecom tech
    "product owner", "unified communications",
    "administratief", "administrative",
})

# A role whose title has no marketing word (e.g. "Women's Football Officer") can
# still be a marketing/sponsorship job. It counts as domain when its TEXT names
# marketing or sponsoring AND covers at least _TASK_DOMAIN_MIN of these topics.
# Whole-word patterns: as substrings "merk" hit "opmerken" and "event" hit
# "eventueel"/"prevent". Generic words (communicatie, partners) are left out —
# they appear in almost every vacancy. Smaller bonus than a title match.
_TASK_CORE_TOPICS = ("marketing", "sponsor")
_TASK_DOMAIN_TOPICS = {
    "marketing": _re.compile(r"\bmarketing"),
    "sponsor": _re.compile(r"\bsponsor"),
    "brand": _re.compile(r"\b(merk|merken|merkidentiteit|merkbeleving|merkimago|brand|brands|branding)\b"),
    "campaign": _re.compile(r"campagne|campaign"),
    "content": _re.compile(r"\bcontent\b"),
    "fans": _re.compile(r"\b(fans?|fanbeleving|supporters)\b|fan engagement"),
    "events": _re.compile(r"\b(events?|evenementen|evenement|événements?)\b"),
    "pr": _re.compile(r"\b(pr|public relations|persrelaties|woordvoerder)\b"),
}
_TASK_DOMAIN_MIN = 4


def _is_task_domain_text(text: str) -> bool:
    found = {name for name, pattern in _TASK_DOMAIN_TOPICS.items() if pattern.search(text)}
    return bool(found & set(_TASK_CORE_TOPICS)) and len(found) >= _TASK_DOMAIN_MIN


# Belgian postcode at the start of a location ("3740 Bilzen", "B-2000 Antwerpen"),
# so small towns count as Belgium too. Dutch postcodes ("1012 AB ...") excluded.
_BE_POSTCODE = _re.compile(r"^\s*(?:b-?\s?)?[1-9]\d{3}\s+(?![a-z]{2}\b)[a-zà-ÿ]", _re.I)

# Freelance/interim assignments (the candidate is also self-employed): labelled
# so they stand out in the list; no score effect.
_FREELANCE_TITLE_TERMS = frozenset({"freelance", "freelancer", "interim", "zelfstandige", "ad interim"})
_FREELANCE_SOURCES = frozenset({"freelancebe", "mindsandmore"})

# Seniority, judged on the TITLE. The candidate has 15+ years and leads teams,
# so manager/head/director roles rank above specialist- and coordinator-level ones.
_SENIOR_TITLE_TERMS = frozenset({
    "manager", "head", "director", "directeur", "directrice", "direction", "lead",
    "vp", "vice president", "svp", "chief", "cmo", "hoofd", "diensthoofd",
    "verantwoordelijke", "responsable",
})
_BELOW_LEVEL_TITLE_TERMS = frozenset({
    "coordinator", "coördinator", "coordinatrice", "medewerker", "stafmedewerker",
    "creator", "writer",
})

# Support-level titles: too junior for a senior candidate. Checked on the TITLE
# only — a senior posting may mention "assistant" in its description.
_JUNIOR_TITLE_TERMS = frozenset({"assistant", "assistent", "assistante", "assistente", "jr"})

# Junior signals checked in the DESCRIPTION. Only unambiguous phrases: full
# vacancy texts are long, and words like "stage" ("at any stage of the
# recruitment process"), "student" or "graduate" appear in senior postings too.
# The full EXCLUDE_KEYWORDS list is checked on the title and level only.
_JUNIOR_DESCRIPTION_TERMS = frozenset({
    "entry level", "entry-level", "0-2 years", "0-3 years", "1-2 years", "1-3 years",
    "internship", "stagiaire", "stagaire", "offre de stage",
})

# Non-marketing and junior roles are capped at this score (below the consider
# threshold) so they always rank — and display — as low, on any client.
_NON_DOMAIN_SCORE_CAP = 3


def _norm(text: str) -> str:
    return text.lower().strip()


def _is_partner_role(title: str) -> bool:
    """True for partnership/partner/alliance roles the candidate wants — but not
    'HR business partner', which is a people-ops role, not a partnerships one.
    Catches every variant (partner manager, partnership(s), partner relationship,
    channel/strategic partner, alliance) without listing each one."""
    t = title.lower()
    # "business partner" = HR; "Partner, <practice>" = a consulting-firm partner.
    if "business partner" in t or _re.match(r"\s*partner\s*[,\-–]", t):
        return False
    return "partner" in t or "alliance" in t


def _has(haystack: str, needles: frozenset[str]) -> bool:
    return any(needle in haystack for needle in needles)




def _has_word(haystack: str, needles: frozenset[str]) -> bool:
    """Whole-word match — avoids 'intern' hitting 'interne'/'internal', etc."""
    return any(_re.search(r"\b" + _re.escape(n) + r"\b", haystack) for n in needles)


def score_listing(listing: JobListing) -> ScoredListing:
    score = 0
    flags: list[str] = []

    # Single normalised blob for keyword checks
    blob = _norm(
        f"{listing.title} {listing.company} {listing.location} "
        f"{listing.experience_level} {listing.description_summary} "
        f"{' '.join(listing.skills)} {' '.join(listing.languages)}"
    )

    # --- Exclusions (applied first so they can't be cancelled out) ---
    title_level = _norm(f"{listing.title} {listing.experience_level}")
    is_junior = (
        _has_word(title_level, EXCLUDE_KEYWORDS)
        or _has_word(_norm(listing.title), _JUNIOR_TITLE_TERMS)
        or _has_word(_norm(listing.description_summary), _JUNIOR_DESCRIPTION_TERMS)
    )
    if is_junior:
        score += _PENALTY_JUNIOR
        flags.append("[!] junior/entry-level")

    # --- Title / domain match (marketing, sponsorship, partnership) ---
    title_norm = _norm(listing.title)
    if listing.source_site in _FREELANCE_SOURCES or _has_word(title_norm, _FREELANCE_TITLE_TERMS):
        flags.append("[i] freelance/interim")
    is_domain = (
        _has(title_norm, TARGET_TITLES)
        or _has(title_norm, _DOMAIN_TITLE_TERMS)
        or _is_partner_role(title_norm)
        or _has_word(title_norm, frozenset({"cmo"}))
    ) and not _has(title_norm, _DOMAIN_EXCLUDE_TERMS)
    is_task_domain = (
        not is_domain
        and not _has(title_norm, _DOMAIN_EXCLUDE_TERMS)
        and not _has_word(title_norm, frozenset({"sales"}))  # sales roles mention marketing a lot
        and _is_task_domain_text(_norm(listing.description_summary))
    )
    if is_task_domain:
        score += _TASK_DOMAIN
        flags.append("[+] marketing in takenpakket")
    if is_domain:
        score += _TITLE_MATCH
        flags.append("[+] title match")
        # Suffix match too, for Dutch compounds like "communicatiemanager".
        if _has_word(title_norm, _SENIOR_TITLE_TERMS) or _re.search(r"(manager|directeur|verantwoordelijke)\b", title_norm):
            score += _SENIOR_TITLE
            flags.append("[+] senior level")
        elif _has_word(title_norm, _BELOW_LEVEL_TITLE_TERMS):
            score += _PENALTY_BELOW_LEVEL
            flags.append("[!] below level")

    # --- Geography ---
    # Whole words: as substrings "gent" hit "agent"/"urgent" and "mons" hit "demonstrate".
    is_belgium = _has_word(blob, BELGIUM_INDICATORS) or bool(_BE_POSTCODE.match(listing.location or ""))
    is_remote = _has(blob, REMOTE_INDICATORS) or listing.remote in ("remote", "hybrid")

    if is_belgium:
        score += _BELGIUM
        flags.append("[+] Belgium")
    elif not is_remote:
        score += _PENALTY_OFFSITE
        flags.append("[!] outside Belgium / not remote")

    if is_remote:
        score += _REMOTE
        flags.append("[+] remote/hybrid")

    # --- Language fit (Dutch or French native) ---
    # Expand short codes ("NL", "FR") — only as whole language entries, never as
    # substrings of the description.
    langs = [_LANG_CODES.get(_norm(la), la) for la in listing.languages]
    lang_blob = _norm(" ".join(langs) + " " + listing.description_summary)
    lang_names = frozenset(n for la in PREFERRED_LANGUAGES for n in _LANG_NAMES.get(la, ()))
    if _has(lang_blob, PREFERRED_LANGUAGES) or _has_word(lang_blob, lang_names):
        score += _PREFERRED_LANG
        flags.append("[+] Dutch/French required")

    # --- Skill overlap ---
    matched = sum(1 for skill in CORE_SKILLS if skill in blob)
    capped = min(matched, _SKILL_CAP)
    if capped:
        score += capped * _SKILL_EACH
        flags.append(f"[+] {capped} skill(s) matched")

    # --- Domain cap --- a non-marketing role (payroll, office manager, HR) is
    # irrelevant to this candidate, so it must never read as a match. We cap its
    # *score* below the consider threshold too — not just its tier — so even a
    # score-only client (an older frontend that recomputes the badge from score)
    # still shows it as low without any redeploy.
    if not (is_domain or is_task_domain):
        score = min(score, _NON_DOMAIN_SCORE_CAP)
    # Junior/assistant roles are likewise never a match for a senior candidate.
    if is_junior:
        score = min(score, _NON_DOMAIN_SCORE_CAP)

    # --- Tier --- only marketing/sponsorship/partnership roles can be strong or
    # consider; everything else is low no matter how high the raw score was.
    if is_junior:
        tier = TIER_LOW
    elif (is_domain or is_task_domain) and score >= _TIER_THRESHOLDS[TIER_STRONG]:
        tier = TIER_STRONG
    elif (is_domain or is_task_domain) and score >= _TIER_THRESHOLDS[TIER_CONSIDER]:
        tier = TIER_CONSIDER
    else:
        tier = TIER_LOW

    return ScoredListing(listing=listing, score=score, flags=flags, tier=tier)


def filter_and_score(listings: list[JobListing]) -> list[ScoredListing]:
    """Score every listing and return them sorted highest first."""
    return sorted(
        (score_listing(l) for l in listings),
        key=lambda s: s.score,
        reverse=True,
    )
