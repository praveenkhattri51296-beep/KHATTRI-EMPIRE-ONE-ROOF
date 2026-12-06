#!/usr/bin/env python3
"""Deterministic, channel-bound caption and SEO packaging.

This is an attention-and-search helper, not a viral predictor. It only reads
its selected channel profile and the source text supplied by that channel's
producer. It performs no network, trend, analytics, rights, or publishing work.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
POLICY_REL = Path("config/viral-caption-seo-policy.json")
NON_CH1_CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")
PROFILE_PATHS = {
    "CH1": Path("config/ch1-caption-seo-profile.json"),
    "CH2": Path("config/ch2-caption-seo-profile.json"),
    "Facebook": Path("config/facebook-caption-seo-profile.json"),
    "CH3": Path("config/ch3-caption-seo-profile.json"),
    "Instagram": Path("config/instagram-caption-seo-profile.json"),
}

WORD_RE = re.compile(r"[^\W_]{2,}(?:[-'’][^\W_]+)*", re.UNICODE)
PHRASE_WORD_RE = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*", re.UNICODE)
HASHTAG_RE = re.compile(r"(?<![\w&])#([\w]+)", re.UNICODE)
SENTENCE_RE = re.compile(r"(?<=[.!?।])\s+")
CTA_LINE_RE = re.compile(
    r"(?im)^\s*(?:save|follow|comment|share|tell us|send|drop|let us|write|answer)\b"
)
STOP_WORDS = frozenset(
    "a about above after again against all also am an and any are as at be because been before "
    "being below between both but by can could did do does doing down during each few for from "
    "further get got had has have having he her here hers herself him himself his how i if in "
    "into is it its itself just me more most my myself no nor not of off on once only or other "
    "our ours ourselves out over own same she should so some such than that the their theirs "
    "them themselves then there these they this those through to too under until up very was "
    "we were what when where which who why with would you your yours yourself yourselves "
    "new fresh every daily today one now much make made using used use video videos post reel "
    "reels short shorts clip clips ai cgi generated disclosed created save follow below "
    "aur hai ka ki ke se ko mein nahi kya ye woh ek mera meri tera teri".split()
)
GENERIC_OPENING_RE = re.compile(
    r"^\s*(?:in this video|today|welcome(?: back| to)?|watch this|check out|"
    r"let['’]s\s+(?:talk|dive|look)|here(?:['’]s|\s+is)\s+(?:what|how|another|a|the)|"
    r"here(?:['’]s|\s+is)\s+what\s+you\s+(?:missed|probably missed)|look closely|"
    r"you\s+(?:need to see|won['’]t believe)|what can you verify about this topic|"
    r"new\s+(?:video|episode|clip|reel)|this\s+(?:video|reel)|aaj\s+hum|chaliye|"
    r"yeh?\s+dekhiye|toh?\s+aaj|namaste|hello\s+dosto)\b",
    re.IGNORECASE,
)


def _read_repo_json(relative_path: Path) -> dict[str, Any] | None:
    """Read a fixed repository config without following symlinks."""
    if relative_path.is_absolute() or ".." in relative_path.parts:
        return None
    root = ROOT.resolve()
    cursor = ROOT
    try:
        for part in relative_path.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _load_profile(channel_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if channel_id not in PROFILE_PATHS:
        raise ValueError(f"unsupported caption/SEO channel: {channel_id}")
    policy = _read_repo_json(POLICY_REL)
    profile = _read_repo_json(PROFILE_PATHS[channel_id])
    if not isinstance(policy, dict) or policy.get("schema") != "VIRAL_CAPTION_SEO_POLICY_V1":
        raise ValueError("caption/SEO policy is missing or invalid")
    if policy.get("supported_channels") != list(NON_CH1_CHANNELS):
        raise ValueError("caption/SEO policy channel scope does not match the four managed channel kits")
    if not isinstance(profile, dict) or profile.get("schema") != "CHANNEL_CAPTION_SEO_PROFILE_V1":
        raise ValueError(f"{channel_id} caption/SEO profile is missing or invalid")
    if profile.get("channel_id") != channel_id:
        raise ValueError(f"{channel_id} caption/SEO profile is bound to another channel")
    if not isinstance(profile.get("profile_id"), str) or not profile["profile_id"].strip():
        raise ValueError(f"{channel_id} caption/SEO profile id is missing")
    if not isinstance(profile.get("seed_keywords"), list) or not profile["seed_keywords"]:
        raise ValueError(f"{channel_id} caption/SEO profile has no seed keywords")
    if not isinstance(profile.get("brand_hashtags"), list):
        raise ValueError(f"{channel_id} caption/SEO profile has invalid brand hashtags")
    return policy, profile


def _collapse(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def _clip(text: str, limit: int) -> tuple[str, bool]:
    text = text.strip()
    if len(text) <= limit:
        return text, False
    if limit <= 1:
        return text[:limit], True
    return text[: limit - 1].rstrip() + "…", True


def _unique(values: Iterable[str], limit: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        clean = _collapse(value)
        if not clean:
            continue
        key = clean.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(clean)
        if len(result) >= limit:
            break
    return result


def _source_terms(text: str) -> list[str]:
    tokens = [
        token
        for token in WORD_RE.findall(text)
        if not any(char.isdigit() for char in token) and token.casefold() not in STOP_WORDS
    ]
    counts = Counter(token.casefold() for token in tokens)
    first_spelling: dict[str, str] = {}
    for token in tokens:
        first_spelling.setdefault(token.casefold(), token)
    return [
        first_spelling[key]
        for key, _count in sorted(counts.items(), key=lambda item: (-item[1], tokens.index(first_spelling[item[0]])))
    ]


def _first_sentence(text: str) -> str:
    clean = _collapse(text)
    if not clean:
        return ""
    return SENTENCE_RE.split(clean, maxsplit=1)[0].strip()


def has_generic_opener(text: Any) -> bool:
    """Return whether a draft starts with a low-information template phrase."""
    return bool(GENERIC_OPENING_RE.match(_collapse(text)))


def is_strong_first_line(text: Any) -> bool:
    """Small deterministic check for a specific, substantive opening line."""
    clean = _collapse(text)
    if not clean or has_generic_opener(clean):
        return False
    meaningful = [word for word in WORD_RE.findall(clean) if word.casefold() not in STOP_WORDS]
    return len(meaningful) >= 3


def build_facebook_post_recommendation(source_copy: Any) -> dict[str, Any]:
    """Suggest a stronger source-only Facebook opening without touching CH2 copy."""
    raw = source_copy if isinstance(source_copy, str) else ""
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    sentences = [part.strip() for part in SENTENCE_RE.split(raw.strip()) if part.strip()]
    hook: str | None = None
    body_sentences = list(sentences)
    generic_removed = False
    hook_origin = ""

    if sentences:
        first = sentences[0]
        if is_strong_first_line(first):
            hook, hook_origin = first, "released_first_sentence"
            body_sentences = sentences[1:]
        elif has_generic_opener(first):
            remainder = GENERIC_OPENING_RE.sub("", first, count=1).lstrip(" ,:;—-!").strip()
            if is_strong_first_line(remainder):
                hook, hook_origin = remainder, "generic_prefix_removed_from_released_copy"
                body_sentences = sentences[1:]
                generic_removed = True
            else:
                candidate = next(
                    (sentence for sentence in sentences[1:] if is_strong_first_line(sentence)),
                    None,
                )
                if candidate:
                    hook, hook_origin = candidate, "later_released_sentence"
                    body_sentences = [sentence for sentence in sentences if sentence != candidate]
                    generic_removed = True
        else:
            candidate = next(
                (sentence for sentence in sentences[1:] if is_strong_first_line(sentence)),
                None,
            )
            if candidate:
                hook, hook_origin = candidate, "later_released_sentence"
                body_sentences = [sentence for sentence in sentences if sentence != candidate]

    recommendation = None
    state = "EDITORIAL_REWRITE_REQUIRED"
    if hook:
        remaining = [sentence for sentence in body_sentences if sentence != hook]
        recommendation = "\n\n".join([hook, " ".join(remaining)] if remaining else [hook])
        state = "READY_FOR_REVIEW"

    return {
        "schema": "FACEBOOK_COPY_RECOMMENDATION_V1",
        "state": state,
        "recommendation_only": True,
        "review_required": True,
        "page_post_text_preserved": True,
        "source_copy_sha256": digest,
        "hook": hook,
        "hook_origin": hook_origin,
        "generic_opener_removed": generic_removed,
        "post_text": recommendation,
    }


def _source_phrases(text: str, *, max_words: int = 4) -> list[str]:
    """Extract short, contiguous phrases actually present in source text."""
    counts: Counter[str] = Counter()
    spellings: dict[str, str] = {}
    first_seen: dict[str, int] = {}
    order = 0
    for sentence in re.split(r"(?<=[.!?।;:])\s+", text):
        words = PHRASE_WORD_RE.findall(sentence)
        for width in range(min(max_words, len(words)), 1, -1):
            for start in range(0, len(words) - width + 1):
                window = words[start : start + width]
                if window[0].casefold() in STOP_WORDS or window[-1].casefold() in STOP_WORDS:
                    continue
                content_words = sum(word.casefold() not in STOP_WORDS for word in window)
                if content_words < 2 or len(window) - content_words > 1:
                    continue
                phrase = " ".join(window)
                if len(phrase) > 48:
                    continue
                key = phrase.casefold()
                counts[key] += 1
                spellings.setdefault(key, phrase)
                first_seen.setdefault(key, order)
                order += 1
    keys = sorted(
        counts,
        key=lambda key: (-counts[key], -len(PHRASE_WORD_RE.findall(spellings[key])), first_seen[key]),
    )
    return [spellings[key] for key in keys]


def _tag_from_phrase(value: str) -> str:
    words = WORD_RE.findall(value)
    if not words:
        return ""
    return "#" + "".join(word[:1].upper() + word[1:] for word in words)


def _source_hashtags(text: str) -> list[str]:
    return ["#" + word for word in HASHTAG_RE.findall(text)]


def _has_cta(text: str, cta: str) -> bool:
    if cta and cta.casefold() in text.casefold():
        return True
    return bool(CTA_LINE_RE.search(text))


def _compose_caption(
    *,
    source_caption: str,
    hook: str,
    body: str,
    cta: str,
    disclosure: str,
    profile: dict[str, Any],
) -> str:
    if source_caption:
        text = source_caption.strip()
        disclosure_marked = bool(
            re.search(
                r"(?<![A-Za-z0-9])(?:disclosed\s+ai|ai[- ](?:generated|assisted|created|disclosure)|"
                r"made with ai|created with ai|ai\s+disclos(?:ure|ed))(?![A-Za-z0-9])",
                text,
                re.IGNORECASE,
            )
        )
        if (
            profile.get("append_disclosure_when_missing") is True
            and disclosure
            and not disclosure_marked
            and disclosure.casefold() not in text.casefold()
        ):
            text += "\n\n" + disclosure
        if profile.get("append_cta_when_missing") is True and cta and not _has_cta(text, cta):
            text += "\n\n" + cta
        return text

    parts: list[str] = []
    if hook:
        parts.append(hook)
    if body and body.casefold() != hook.casefold():
        parts.append(body)
    if disclosure and disclosure.casefold() not in " ".join(parts).casefold():
        parts.append(disclosure)
    if cta:
        parts.append(cta)
    return "\n\n".join(parts)


def _stable_input_digest(
    channel_id: str,
    title: str,
    hook: str,
    body: str,
    caption: str,
    cta: str,
    source_channel: str | None,
    search_context: str | None = None,
) -> str:
    payload = {
        "channel_id": channel_id,
        "title": title,
        "hook": hook,
        "body": body,
        "caption": caption,
        "cta": cta,
        "source_channel": source_channel,
        "search_context": search_context,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_caption_seo(
    channel_id: str,
    *,
    title: str = "",
    hook: str = "",
    body: str = "",
    caption: str = "",
    cta: str = "",
    source_channel: str | None = None,
    search_context: str = "",
    preferred_search_terms: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build a source-grounded packaging bundle for one managed channel.

    `caption` is preserved as source copy except for profile-required AI
    disclosure/CTA additions and the optional hashtag suffix. When it is not
    supplied, the helper assembles a caption from the source hook/body plus
    the selected profile's disclosure and CTA. `search_context`, when set,
    supplies source text for keyword extraction only; it never changes the
    caption. `preferred_search_terms` can prioritize producer-supplied phrases,
    but each must occur in that source text. No facts or trend claims are authored here.
    """
    policy, profile = _load_profile(channel_id)
    allowed_sources = profile.get("allowed_source_channels")
    if not isinstance(allowed_sources, list) or any(not isinstance(item, str) for item in allowed_sources):
        raise ValueError(f"{channel_id} profile source allowlist is invalid")
    if profile.get("require_source_channel") is True and source_channel is None:
        raise ValueError(f"{channel_id} requires an explicit source-channel binding")
    if source_channel is not None and source_channel not in allowed_sources:
        raise ValueError(f"source channel {source_channel} is not allowed for {channel_id}")
    if source_channel is None and allowed_sources:
        raise ValueError(f"{channel_id} requires a source from {allowed_sources}")

    limits = policy.get("limits") if isinstance(policy.get("limits"), dict) else {}
    title_limit = min(int(limits.get("max_title_chars", 100)), 100)
    hook_limit = int(limits.get("max_hook_chars", 120))
    keyword_limit = min(
        int(limits.get("max_search_terms", 25)),
        int(profile.get("max_search_terms", limits.get("max_search_terms", 25))),
    )
    minimum_keyword_count = int(profile.get("min_search_terms", 1))
    policy_hashtag_limit = int(limits.get("max_hashtags", 8))
    caption_limit = min(int(profile.get("max_caption_chars", limits.get("max_caption_chars", 5000))), int(limits.get("max_caption_chars", 5000)))
    hashtag_limit = min(int(profile.get("max_hashtags", policy_hashtag_limit)), policy_hashtag_limit)
    if min(title_limit, hook_limit, keyword_limit, policy_hashtag_limit, caption_limit, hashtag_limit) <= 0:
        raise ValueError("caption/SEO character and list limits must be positive")
    if minimum_keyword_count > keyword_limit:
        raise ValueError("caption/SEO minimum search-term count exceeds the channel maximum")

    source_title = _collapse(title)
    clipped_title, title_truncated = _clip(source_title, title_limit)
    source_hook = _collapse(hook) or _first_sentence(caption) or clipped_title
    if len(source_hook) > hook_limit:
        first_hook_sentence = _first_sentence(source_hook)
        if first_hook_sentence:
            source_hook = first_hook_sentence
    selected_hook, hook_truncated = _clip(source_hook, hook_limit)
    source_body = _collapse(body)
    source_caption = caption.strip() if isinstance(caption, str) else ""
    selected_cta = _collapse(cta) or _collapse(profile.get("default_cta"))
    disclosure = _collapse(profile.get("disclosure_line"))
    final_caption = _compose_caption(
        source_caption=source_caption,
        hook=selected_hook,
        body=source_body,
        cta=selected_cta,
        disclosure=disclosure,
        profile=profile,
    )

    keyword_context = _collapse(search_context)
    search_source = keyword_context or " ".join(
        part for part in (source_title, selected_hook, source_body, source_caption) if part
    )
    topic_terms = _source_terms(search_source)
    source_folded = search_source.casefold()
    seed_keywords = [_collapse(item) for item in profile["seed_keywords"] if isinstance(item, str) and _collapse(item)]
    matched_seeds = [seed for seed in seed_keywords if seed.casefold() in source_folded]
    if preferred_search_terms is None:
        preferred_input: list[str] = []
    elif isinstance(preferred_search_terms, str):
        raise ValueError("preferred search terms must be a list of source-grounded phrases")
    else:
        try:
            preferred_input = list(preferred_search_terms)
        except TypeError as exc:
            raise ValueError("preferred search terms must be a list of source-grounded phrases") from exc
    if any(not isinstance(term, str) for term in preferred_input):
        raise ValueError("preferred search terms must be a list of source-grounded phrases")
    preferred_terms = _unique(preferred_input, keyword_limit)
    if any(term.casefold() not in source_folded for term in preferred_terms):
        raise ValueError("preferred search terms must occur in the supplied source text")
    required_search_terms = profile.get("required_search_terms", [])
    if not isinstance(required_search_terms, list) or any(not isinstance(item, str) for item in required_search_terms):
        raise ValueError(f"{channel_id} profile has invalid required search terms")
    required_search_terms = [_collapse(item) for item in required_search_terms if _collapse(item)]
    if channel_id == "CH1":
        topic_keyword = source_title.split(":", 1)[0].strip()
        search_terms = _unique(
            [
                topic_keyword,
                *required_search_terms,
                *matched_seeds,
                *preferred_terms,
                *_source_phrases(search_source, max_words=3),
                *topic_terms,
                *seed_keywords,
            ],
            keyword_limit,
        )
        primary_keyword = topic_keyword or (topic_terms[0] if topic_terms else seed_keywords[0])
    else:
        search_terms = _unique([*matched_seeds, *preferred_terms, *topic_terms, *seed_keywords[:1]], keyword_limit)
        if matched_seeds:
            primary_keyword = matched_seeds[0]
        elif preferred_terms:
            primary_keyword = preferred_terms[0]
        elif topic_terms:
            primary_keyword = topic_terms[0]
        else:
            primary_keyword = seed_keywords[0]
    if len(search_terms) < minimum_keyword_count:
        raise ValueError(
            f"{channel_id} caption/SEO package needs at least {minimum_keyword_count} source/profile search terms; "
            f"found {len(search_terms)}"
        )

    tag_candidates = [*_source_hashtags(source_caption), *profile["brand_hashtags"]]
    tag_candidates.extend(_tag_from_phrase(term) for term in topic_terms if len(term) >= 3)
    hashtags = _unique(tag_candidates, hashtag_limit)
    if profile.get("append_hashtags_to_caption") is True and hashtags:
        already_present = {tag.casefold() for tag in _source_hashtags(final_caption)}
        missing_tags = [tag for tag in hashtags if tag.casefold() not in already_present]
        if missing_tags:
            final_caption = final_caption.rstrip() + "\n\n" + " ".join(missing_tags)

    final_caption, caption_truncated = _clip(final_caption, caption_limit)
    input_digest = _stable_input_digest(
        channel_id,
        source_title,
        source_hook,
        source_body,
        source_caption,
        selected_cta,
        source_channel,
        keyword_context or None,
    )
    package = {
        "schema": "CAPTION_SEO_PACKAGE_V1",
        "channel_id": channel_id,
        "profile_id": profile["profile_id"],
        "platform": profile.get("platform"),
        "locale": profile.get("locale"),
        "seo_title": clipped_title or None,
        "hook": selected_hook,
        "caption": final_caption,
        "primary_keyword": primary_keyword,
        "search_terms": search_terms,
        "hashtags": hashtags,
        "cta": selected_cta,
        "source_channel": source_channel,
        "source_sha256": input_digest,
        "source_based_terms_only": True,
        "viral_outcome_guaranteed": False,
        "external_trend_data_used": False,
        "analytics_used": False,
        "external_network_calls": 0,
        "publish_authorized": False,
        "review_required": True,
        "truncation": {
            "title": title_truncated,
            "hook": hook_truncated,
            "caption": caption_truncated,
        },
        "truth": "Packaging suggestions only; no virality, factual accuracy, rights clearance, or publish readiness is implied.",
    }
    report = validate_caption_seo_package(package, expected_channel=channel_id)
    if not report["ok"]:
        raise ValueError("generated caption/SEO package failed validation: " + "; ".join(report["failures"]))
    return package


def validate_caption_seo_package(
    package: Any,
    *,
    expected_channel: str,
    expected_caption: str | None = None,
) -> dict[str, Any]:
    failures: list[str] = []
    if not isinstance(package, dict):
        return {"ok": False, "failures": ["caption_seo package is not an object"]}
    if expected_channel not in PROFILE_PATHS:
        return {"ok": False, "failures": [f"unsupported expected channel: {expected_channel}"]}
    try:
        policy, profile = _load_profile(expected_channel)
    except ValueError as exc:
        return {"ok": False, "failures": [str(exc)]}
    if package.get("schema") != "CAPTION_SEO_PACKAGE_V1":
        failures.append("caption_seo schema is invalid")
    if package.get("channel_id") != expected_channel:
        failures.append("caption_seo package is bound to another channel")
    if package.get("profile_id") != profile.get("profile_id"):
        failures.append("caption_seo profile id does not match the channel's own profile")
    if package.get("viral_outcome_guaranteed") is not False:
        failures.append("caption_seo must not guarantee a viral outcome")
    if package.get("external_trend_data_used") is not False or package.get("analytics_used") is not False:
        failures.append("caption_seo must not claim live trend or analytics inputs")
    if package.get("external_network_calls") != 0 or package.get("publish_authorized") is not False:
        failures.append("caption_seo must remain offline and non-publishing")
    if package.get("source_based_terms_only") is not True or package.get("review_required") is not True:
        failures.append("caption_seo must stay source-grounded and require review")
    if not isinstance(package.get("source_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", package["source_sha256"]):
        failures.append("caption_seo source digest is missing or malformed")
    caption_value = package.get("caption")
    if not isinstance(caption_value, str) or not caption_value.strip():
        failures.append("caption_seo caption is missing")
    else:
        max_caption = min(int(profile.get("max_caption_chars", 5000)), int(policy["limits"]["max_caption_chars"]))
        if len(caption_value) > max_caption:
            failures.append("caption_seo caption exceeds its channel limit")
        if expected_caption is not None and caption_value != expected_caption:
            failures.append("caption_seo caption does not match the channel asset copy")
    search_terms = package.get("search_terms")
    if not isinstance(search_terms, list) or not search_terms:
        failures.append("caption_seo search terms are missing")
    else:
        maximum = min(int(policy["limits"].get("max_search_terms", 25)), int(profile.get("max_search_terms", 25)))
        minimum = int(profile.get("min_search_terms", 1))
        if len(search_terms) < minimum:
            failures.append(f"caption_seo has fewer than the channel minimum of {minimum} search terms")
        if len(search_terms) > maximum:
            failures.append("caption_seo search terms exceed the channel limit")
        if any(not isinstance(term, str) or not term.strip() for term in search_terms):
            failures.append("caption_seo contains an empty or malformed search term")
        elif len({term.casefold() for term in search_terms}) != len(search_terms):
            failures.append("caption_seo search terms contain duplicates")
    if not isinstance(package.get("hashtags"), list):
        failures.append("caption_seo hashtags are invalid")
    else:
        maximum = min(int(profile.get("max_hashtags", 8)), int(policy["limits"]["max_hashtags"]))
        if len(package["hashtags"]) > maximum:
            failures.append("caption_seo hashtags exceed the profile limit")
        if any(not isinstance(tag, str) or not tag.startswith("#") for tag in package["hashtags"]):
            failures.append("caption_seo contains a malformed hashtag")
    source_channel = package.get("source_channel")
    allowed = profile.get("allowed_source_channels")
    if profile.get("require_source_channel") is True and source_channel is None:
        failures.append("caption_seo source-channel binding is missing")
    if source_channel is not None and (not isinstance(allowed, list) or source_channel not in allowed):
        failures.append("caption_seo source-channel binding is not allowed for this profile")
    if source_channel is None and isinstance(allowed, list) and allowed:
        failures.append("caption_seo requires an allowed source-channel binding")
    return {"ok": not failures, "failures": failures}


if __name__ == "__main__":
    print(json.dumps({
        "schema": "CAPTION_SEO_FRAMEWORK_STATUS_V1",
        "supported_channels": list(PROFILE_PATHS),
        "external_network_calls": 0,
        "publishing_performed": False,
    }, indent=2))
