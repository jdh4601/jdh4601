from __future__ import annotations

import json
from pathlib import Path

from scripts.update_tokens import (
    format_tokens,
    merge_ledger,
    render_block,
    replace_block,
    scan_claude,
    scan_codex,
)


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def claude_row(msg_id: str, req_id: str, ts: str, tokens: int) -> dict:
    return {
        "type": "assistant",
        "timestamp": ts,
        "requestId": req_id,
        "message": {
            "id": msg_id,
            "usage": {
                "input_tokens": tokens,
                "output_tokens": tokens,
                "cache_creation_input_tokens": tokens,
                "cache_read_input_tokens": tokens,
            },
        },
    }


def test_scan_claude_sums_usage_per_day_and_dedupes(tmp_path: Path) -> None:
    write_jsonl(
        tmp_path / "proj" / "a.jsonl",
        [
            claude_row("m1", "r1", "2026-12-01T10:00:00Z", 1),
            claude_row("m1", "r1", "2026-12-01T10:00:01Z", 1),
            claude_row("m2", "r2", "2026-12-02T10:00:00Z", 10),
            {"type": "user", "timestamp": "2026-12-02T10:00:00Z"},
        ],
    )
    (tmp_path / "proj" / "broken.jsonl").write_text("not json\n")

    assert scan_claude(tmp_path) == {"2026-12-01": 4, "2026-12-02": 40}


def codex_event(ts: str, total: int) -> dict:
    return {
        "timestamp": ts,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {"total_token_usage": {"total_tokens": total}},
        },
    }


def test_scan_codex_takes_last_cumulative_total_per_session(tmp_path: Path) -> None:
    write_jsonl(
        tmp_path / "2026" / "12" / "01" / "s1.jsonl",
        [
            codex_event("2026-12-01T10:00:00Z", 100),
            codex_event("2026-12-01T11:00:00Z", 250),
            {"timestamp": "2026-12-01T11:00:00Z", "payload": {"info": None}},
        ],
    )
    write_jsonl(
        tmp_path / "2026" / "12" / "02" / "s2.jsonl",
        [codex_event("2026-12-02T10:00:00Z", 50)],
    )

    assert scan_codex(tmp_path) == {"2026-12-01": 250, "2026-12-02": 50}


def test_scan_codex_reads_zstd_compressed_sessions(tmp_path: Path) -> None:
    from compression import zstd

    raw = json.dumps(codex_event("2026-09-01T10:00:00Z", 70)).encode() + b"\n"
    path = tmp_path / "2026" / "09" / "01" / "old.jsonl.zst"
    path.parent.mkdir(parents=True)
    path.write_bytes(zstd.compress(raw))

    assert scan_codex(tmp_path) == {"2026-09-01": 70}


def test_merge_ledger_keeps_old_days_and_never_shrinks() -> None:
    ledger = {"claude": {"2026-10-01": 500, "2026-12-01": 100}}
    fresh = {"claude": {"2026-12-01": 80, "2026-12-02": 30}, "codex": {"2026-12-02": 7}}

    merged = merge_ledger(ledger, fresh)

    assert merged == {
        "claude": {"2026-10-01": 500, "2026-12-01": 100, "2026-12-02": 30},
        "codex": {"2026-12-02": 7},
    }
    assert ledger == {"claude": {"2026-10-01": 500, "2026-12-01": 100}}


def test_format_tokens_uses_readable_units() -> None:
    assert format_tokens(950) == "950"
    assert format_tokens(12_300) == "12.3K"
    assert format_tokens(4_560_000) == "4.56M"
    assert format_tokens(1_234_000_000) == "1.23B"


def test_render_block_lists_sources_total_and_date() -> None:
    ledger = {"claude": {"2026-12-01": 2_000_000}, "codex": {"2026-12-01": 500_000}}

    block = render_block(ledger, today="2026-12-05")

    assert "Claude Code" in block
    assert "2.00M" in block
    assert "Codex CLI" in block
    assert "500.0K" in block
    assert "2.50M" in block
    assert "2026-12-05" in block


def test_replace_block_swaps_only_marked_section() -> None:
    readme = "head\n<!-- TOKENS:START -->\nold\n<!-- TOKENS:END -->\ntail\n"

    result = replace_block(readme, "new")

    assert result == "head\n<!-- TOKENS:START -->\nnew\n<!-- TOKENS:END -->\ntail\n"
