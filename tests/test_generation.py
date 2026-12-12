"""Тесты генератора: перенос старых файлов в pending."""

from __future__ import annotations

import os
import time
from datetime import date, timedelta
from pathlib import Path

from generate_sales import move_stale_files


def test_move_stale_files(tmp_path: Path) -> None:
    """Вчерашний csv уезжает в pending и не блокирует новый день."""
    incoming = tmp_path / "incoming"
    pending = tmp_path / "pending"
    incoming.mkdir()

    old_file = incoming / "1_1.csv"
    old_file.write_text("doc_id\n", encoding="utf-8")

    # Ставим дату изменения два дня назад.
    old_time = time.time() - 2 * 24 * 60 * 60
    os.utime(old_file, (old_time, old_time))

    moved = move_stale_files(incoming, pending, date.today())

    assert moved == 1
    assert not old_file.exists()

    expected_day = (date.today() - timedelta(days=2)).isoformat()
    assert (pending / expected_day / "1_1.csv").exists()
