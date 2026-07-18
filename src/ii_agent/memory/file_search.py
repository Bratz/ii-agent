"""File-based memory search — scan memory/*.md files for keyword matches.

Lightweight alternative to database-backed search.  Reads Markdown files from
a configured memory directory and scores them by keyword overlap.  Integrates
with ``MemorySearchManager`` as an additional search source alongside pgvector
and PostgreSQL FTS.

Matches OpenClaw's approach where memory files live on the filesystem and are
indexed in-memory rather than stored in a database.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Match OpenClaw's 2 MB boundary-safe read limit
MAX_FILE_BYTES = 2 * 1024 * 1024


class MemoryFileSearch:
    """Scan ``memory/*.md`` files for keyword matches.

    Provides two capabilities:
    1. ``search(query)`` — text search across all memory files
    2. ``read_file(filename)`` — read a specific file by name
    """

    def __init__(self, memory_dir: Path):
        self._dir = Path(memory_dir)

    def search(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Text search across all ``*.md`` files in the memory directory.

        Splits query into keywords, scores each file by keyword overlap
        (number of keywords found / total keywords).  Returns results sorted
        by score descending.

        Args:
            query: Search query string.
            max_results: Maximum number of results to return.

        Returns:
            List of result dicts compatible with ``MemorySearchManager``
            merge format (``id``, ``path``, ``snippet``, ``text_score``, etc.).
        """
        if not self._dir.exists():
            return []

        keywords = [w.lower() for w in query.split() if len(w) > 2]
        if not keywords:
            return []

        results: List[Dict[str, Any]] = []

        for filepath in self._dir.glob("*.md"):
            try:
                text = filepath.read_text(encoding="utf-8")[:MAX_FILE_BYTES]
                text_lower = text.lower()

                # Score by keyword overlap
                hits = sum(1 for kw in keywords if kw in text_lower)
                if hits == 0:
                    continue

                score = hits / len(keywords)

                # Extract best matching snippet (first few matching lines)
                lines = text.split("\n")
                snippet_lines: List[str] = []
                for line in lines:
                    if any(kw in line.lower() for kw in keywords):
                        snippet_lines.append(line)
                    if len(snippet_lines) >= 3:
                        break
                snippet = "\n".join(snippet_lines)[:500]

                results.append({
                    "id": f"daily:{filepath.name}",
                    "path": f"memory/{filepath.name}",
                    "start_line": 0,
                    "end_line": 0,
                    "source": "daily_memory",
                    "snippet": snippet,
                    "text_score": score,
                    "timestamp": datetime.fromtimestamp(filepath.stat().st_mtime),
                })
            except (OSError, UnicodeDecodeError) as exc:
                logger.debug("Skipping %s: %s", filepath.name, exc)
                continue

        results.sort(key=lambda r: r["text_score"], reverse=True)
        return results[:max_results]

    def read_file(self, filename: str) -> Optional[str]:
        """Read a specific memory file by name.

        Safety: strips directory components from *filename* to prevent
        path traversal attacks.

        Args:
            filename: Just the filename (e.g. ``2026-03-09.md``).

        Returns:
            File content as string, or ``None`` if not found.
        """
        safe = Path(filename).name  # strip directory components
        filepath = self._dir / safe

        if not filepath.exists():
            return None

        try:
            return filepath.read_text(encoding="utf-8")[:MAX_FILE_BYTES]
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Failed to read %s: %s", safe, exc)
            return None
