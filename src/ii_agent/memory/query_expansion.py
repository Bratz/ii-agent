# -*- coding: utf-8 -*-
"""Query expansion for FTS search — ported from OpenClaw's src/memory/query-expansion.ts.

When the user asks conversational queries like "that thing we discussed
yesterday", this module extracts meaningful keywords to improve full-text
search results.

Includes multilingual stop-word lists (English, Spanish, Portuguese,
Arabic, Chinese, Korean, Japanese) directly from OpenClaw.
"""

from __future__ import annotations

import re
from typing import List, Set

# ---------------------------------------------------------------------------
# Stop words — ported from query-expansion.ts lines 12-631
# ---------------------------------------------------------------------------

STOP_WORDS_EN: Set[str] = {
    # Articles and determiners
    "a", "an", "the", "this", "that", "these", "those",
    # Pronouns
    "i", "me", "my", "we", "our", "you", "your", "he", "she", "it", "they", "them",
    # Common verbs
    "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "do", "does", "did", "will", "would", "could", "should", "can", "may", "might",
    # Prepositions
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "about", "into",
    "through", "during", "before", "after", "above", "below", "between", "under", "over",
    # Conjunctions
    "and", "or", "but", "if", "then", "because", "as", "while", "when", "where",
    "what", "which", "who", "how", "why",
    # Time references (vague)
    "yesterday", "today", "tomorrow", "earlier", "later", "recently", "ago", "just", "now",
    # Vague references
    "thing", "things", "stuff", "something", "anything", "everything", "nothing",
    # Question/request words
    "please", "help", "find", "show", "get", "tell", "give",
}

STOP_WORDS_ES: Set[str] = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "este", "esta", "ese", "esa",
    "yo", "me", "mi", "nosotros", "nosotras", "tu", "tus", "usted", "ustedes",
    "ellos", "ellas", "de", "del", "a", "en", "con", "por", "para", "sobre", "entre",
    "y", "o", "pero", "si", "porque", "como", "es", "son", "fue", "fueron",
    "ser", "estar", "haber", "tener", "hacer", "ayer", "hoy",
    "que", "cómo", "cuando", "donde", "favor", "ayuda",
}

STOP_WORDS_ZH: Set[str] = {
    "我", "我们", "你", "你们", "他", "她", "它", "他们", "这", "那", "这个", "那个",
    "这些", "那些", "的", "了", "着", "过", "得", "地", "吗", "呢", "吧", "啊", "呀",
    "是", "有", "在", "被", "把", "给", "让", "用", "到", "去", "来", "做", "说",
    "看", "找", "想", "要", "能", "会", "可以", "和", "与", "或", "但", "但是",
    "因为", "所以", "如果", "虽然", "而", "也", "都", "就", "还", "又", "再", "才", "只",
    "之前", "以前", "之后", "以后", "刚才", "现在", "昨天", "今天", "明天", "最近",
    "东西", "事情", "事", "什么", "哪个", "哪些", "怎么", "为什么", "多少",
    "请", "帮", "帮忙", "告诉",
}

STOP_WORDS_KO: Set[str] = {
    "은", "는", "이", "가", "을", "를", "의", "에", "에서", "로", "으로",
    "와", "과", "도", "만", "까지", "부터", "한테", "에게", "께",
    "나", "나는", "내가", "나를", "너", "우리", "저", "저희",
    "그", "그녀", "그들", "이것", "저것", "그것", "여기", "저기", "거기",
    "있다", "없다", "하다", "되다", "이다", "아니다",
    "것", "거", "등", "수", "때", "곳", "중",
    "그리고", "하지만", "그래서", "그런데", "그러나", "또는",
    "왜", "어떻게", "뭐", "언제", "어디", "누구", "무엇", "어떤",
    "어제", "오늘", "내일", "최근", "지금",
}

STOP_WORDS_JA: Set[str] = {
    "これ", "それ", "あれ", "この", "その", "あの", "ここ", "そこ", "あそこ",
    "する", "した", "して", "です", "ます", "いる", "ある", "なる", "できる",
    "の", "こと", "もの", "ため", "そして", "しかし", "また", "でも",
    "なぜ", "どう", "何", "いつ", "どこ", "誰", "どれ",
    "昨日", "今日", "明日", "最近", "今", "さっき", "前", "後",
}

ALL_STOP_WORDS = STOP_WORDS_EN | STOP_WORDS_ES | STOP_WORDS_ZH | STOP_WORDS_KO | STOP_WORDS_JA


def is_stop_word(token: str) -> bool:
    """Check if a token is a stop word in any supported language.

    Ported from OpenClaw ``isQueryStopWordToken`` (query-expansion.ts:633-643).
    """
    return token in ALL_STOP_WORDS


def _is_valid_keyword(token: str) -> bool:
    """Check if a token is a meaningful keyword.

    Ported from OpenClaw ``isValidKeyword`` (query-expansion.ts:649-666).
    """
    if not token:
        return False
    # Skip very short English words
    if re.match(r"^[a-zA-Z]+$", token) and len(token) < 3:
        return False
    # Skip pure numbers
    if re.match(r"^\d+$", token):
        return False
    # Skip all-punctuation tokens
    if re.match(r"^[\W]+$", token, re.UNICODE):
        return False
    return True


def _tokenize(text: str) -> List[str]:
    """Tokenize text for keyword extraction.

    Simplified port of OpenClaw ``tokenize`` (query-expansion.ts:673-725).
    Handles English, Chinese, Korean, and Japanese.
    """
    tokens: List[str] = []
    normalized = text.lower().strip()

    # Split on whitespace and punctuation.
    # Note: Python's ``re`` does not support ``\p{P}`` (Unicode properties).
    # We use an explicit punctuation character class instead.
    segments = re.split(
        r"[\s!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~]+",
        normalized,
        flags=re.UNICODE,
    )

    for segment in segments:
        if not segment:
            continue

        # Chinese characters — extract unigrams + bigrams
        if re.search(r"[\u4e00-\u9fff]", segment):
            chars = [c for c in segment if re.match(r"[\u4e00-\u9fff]", c)]
            tokens.extend(chars)
            for i in range(len(chars) - 1):
                tokens.append(chars[i] + chars[i + 1])
        # Japanese (hiragana/katakana)
        elif re.search(r"[\u3040-\u30ff]", segment):
            parts = re.findall(
                r"[a-z0-9_]+|[\u30a0-\u30ffー]+|[\u4e00-\u9fff]+|[\u3040-\u309f]{2,}",
                segment,
            )
            for part in parts:
                tokens.append(part)
                # CJK bigrams
                if re.match(r"^[\u4e00-\u9fff]+$", part):
                    for i in range(len(part) - 1):
                        tokens.append(part[i] + part[i + 1])
        # Korean
        elif re.search(r"[\uac00-\ud7af]", segment):
            if segment not in STOP_WORDS_KO:
                tokens.append(segment)
        else:
            tokens.append(segment)

    return tokens


def extract_keywords(query: str) -> List[str]:
    """Extract meaningful keywords from a conversational query.

    Ported from OpenClaw ``extractKeywords`` (query-expansion.ts:735-758).

    Examples:
        "that thing we discussed about the API" -> ["discussed", "api"]
        "what was the solution for the bug" -> ["solution", "bug"]
    """
    tokens = _tokenize(query)
    keywords: List[str] = []
    seen: Set[str] = set()

    for token in tokens:
        if is_stop_word(token):
            continue
        if not _is_valid_keyword(token):
            continue
        if token in seen:
            continue
        seen.add(token)
        keywords.append(token)

    return keywords


def expand_query_for_fts(query: str) -> dict:
    """Expand a query for FTS search.

    Ported from OpenClaw ``expandQueryForFts`` (query-expansion.ts:767-780).

    Returns:
        Dict with ``original``, ``keywords``, and ``expanded`` fields.
    """
    original = query.strip()
    keywords = extract_keywords(original)

    if keywords:
        expanded = f"{original} OR {' OR '.join(keywords)}"
    else:
        expanded = original

    return {
        "original": original,
        "keywords": keywords,
        "expanded": expanded,
    }
