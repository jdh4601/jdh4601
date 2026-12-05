"""Tally local Claude Code / Codex CLI token usage into the profile README.

Claude Code deletes session logs after ~30 days, so daily totals are kept in
data/tokens.json and merged on each run; a day already recorded never shrinks.
"""

from __future__ import annotations

import argparse
import json
import io
import sys
from collections.abc import Iterator
from compression import zstd
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = REPO_ROOT / "data" / "tokens.json"
README_PATH = REPO_ROOT / "README.md"
CLAUDE_LOG_DIR = Path.home() / ".claude" / "projects"
CODEX_LOG_DIR = Path.home() / ".codex" / "sessions"

START_MARKER = "<!-- TOKENS:START -->"
END_MARKER = "<!-- TOKENS:END -->"
SOURCE_LABELS = {"claude": "Claude Code", "codex": "Codex CLI"}
CLAUDE_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)

Ledger = dict[str, dict[str, int]]


def open_text(path: Path) -> io.TextIOBase:
    if path.suffix == ".zst":
        return io.TextIOWrapper(zstd.open(path), encoding="utf-8", errors="replace")
    return path.open(encoding="utf-8", errors="replace")


def iter_json_lines(path: Path) -> Iterator[dict]:
    with open_text(path) as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield row


def scan_claude(log_dir: Path) -> dict[str, int]:
    """Sum Claude Code tokens per UTC day, counting each API response once."""
    seen: set[tuple[str, str]] = set()
    daily: dict[str, int] = {}
    for path in sorted(log_dir.rglob("*.jsonl")):
        for row in iter_json_lines(path):
            message = row.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if not isinstance(usage, dict) or "timestamp" not in row:
                continue
            key = (str(message.get("id")), str(row.get("requestId")))
            if key in seen:
                continue
            seen.add(key)
            tokens = sum(int(usage.get(field) or 0) for field in CLAUDE_USAGE_FIELDS)
            day = row["timestamp"][:10]
            daily[day] = daily.get(day, 0) + tokens
    return daily


def last_codex_total(path: Path) -> tuple[str, int] | None:
    last: tuple[str, int] | None = None
    for row in iter_json_lines(path):
        payload = row.get("payload")
        info = payload.get("info") if isinstance(payload, dict) else None
        if not isinstance(info, dict) or payload.get("type") != "token_count":
            continue
        total = info.get("total_token_usage", {}).get("total_tokens")
        if isinstance(total, int):
            last = (row.get("timestamp", "")[:10], total)
    return last


def scan_codex(log_dir: Path) -> dict[str, int]:
    """Codex logs a running total per session; the last one is the session's."""
    daily: dict[str, int] = {}
    paths = [*log_dir.rglob("*.jsonl"), *log_dir.rglob("*.jsonl.zst")]
    for path in sorted(paths):
        result = last_codex_total(path)
        if result is None:
            continue
        day, total = result
        daily[day] = daily.get(day, 0) + total
    return daily


def merge_ledger(ledger: Ledger, fresh: Ledger) -> Ledger:
    merged = {source: dict(days) for source, days in ledger.items()}
    for source, days in fresh.items():
        current = merged.setdefault(source, {})
        for day, tokens in days.items():
            current[day] = max(current.get(day, 0), tokens)
    return merged


def format_tokens(count: int) -> str:
    for threshold, suffix, digits in ((1e9, "B", 2), (1e6, "M", 2), (1e3, "K", 1)):
        if count >= threshold:
            return f"{count / threshold:.{digits}f}{suffix}"
    return str(count)


def render_block(ledger: Ledger, today: str) -> str:
    totals = {source: sum(days.values()) for source, days in ledger.items()}
    first_day = min((d for days in ledger.values() for d in days), default=today)
    lines = ["<pre>"]
    for source, label in SOURCE_LABELS.items():
        lines.append(f"  {label:<14}{format_tokens(totals.get(source, 0)):>10} tokens")
    lines.append(f"  {'-' * 31}")
    lines.append(f"  {'total':<14}{format_tokens(sum(totals.values())):>10} tokens")
    lines.append("")
    lines.append(f"  since {first_day} · updated {today} · cache tokens included")
    lines.append("</pre>")
    return "\n".join(lines)


def replace_block(readme: str, block: str) -> str:
    start = readme.index(START_MARKER) + len(START_MARKER)
    end = readme.index(END_MARKER)
    return f"{readme[:start]}\n{block}\n{readme[end:]}"


def load_ledger(path: Path) -> Ledger:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print, don't write")
    args = parser.parse_args()

    fresh = {"claude": scan_claude(CLAUDE_LOG_DIR), "codex": scan_codex(CODEX_LOG_DIR)}
    ledger = merge_ledger(load_ledger(LEDGER_PATH), fresh)
    block = render_block(ledger, today=date.today().isoformat())
    if args.dry_run:
        print(block)
        return 0

    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    LEDGER_PATH.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    README_PATH.write_text(replace_block(README_PATH.read_text(), block))
    return 0


if __name__ == "__main__":
    sys.exit(main())
