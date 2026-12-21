"""SQLite import history & fast content fingerprinting for duplicate protection."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import default_data_dir

_CHUNK_SIZE = 65536  # 64 KiB
_FULL_QUICK_LIMIT = 262144  # 256 KiB


def compute_quick_hash(path: Path, size: int | None = None) -> str:
    """Compute a fast deterministic fingerprint from file size + head/mid/tail chunks.

    For files <= 256 KiB, hashes the entire file. For larger files (e.g. RAW/video),
    samples head, middle, and tail 64 KiB blocks plus the exact byte size.
    """
    file_size = size if size is not None else path.stat().st_size
    hasher = hashlib.blake2b(digest_size=20)
    hasher.update(file_size.to_bytes(8, "little", signed=False))

    with path.open("rb") as fh:
        if file_size <= _FULL_QUICK_LIMIT:
            while chunk := fh.read(_CHUNK_SIZE):
                hasher.update(chunk)
        else:
            hasher.update(fh.read(_CHUNK_SIZE))
            mid_offset = max(0, (file_size // 2) - (_CHUNK_SIZE // 2))
            fh.seek(mid_offset)
            hasher.update(fh.read(_CHUNK_SIZE))
            tail_offset = max(0, file_size - _CHUNK_SIZE)
            fh.seek(tail_offset)
            hasher.update(fh.read(_CHUNK_SIZE))

    return hasher.hexdigest()


class HistoryDB:
    """Thread-safe SQLite store of previously imported media files."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (default_data_dir() / "history.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS imported_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    quick_hash TEXT NOT NULL,
                    full_hash TEXT DEFAULT '',
                    file_size INTEGER NOT NULL,
                    orig_name TEXT NOT NULL,
                    taken_at TEXT DEFAULT '',
                    dest_path TEXT NOT NULL,
                    imported_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_quick_hash ON imported_files(quick_hash, file_size)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_full_hash ON imported_files(full_hash)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_name_size ON imported_files(orig_name, file_size)"
            )
            self._conn.commit()

    def find_duplicate(
        self,
        *,
        file_size: int,
        quick_hash: str = "",
        full_hash: str = "",
        orig_name: str = "",
        taken_at: str = "",
    ) -> str | None:
        """Return previous destination path if file matches import history, else None."""
        with self._lock:
            if full_hash:
                row = self._conn.execute(
                    "SELECT dest_path FROM imported_files WHERE full_hash = ? ORDER BY id DESC LIMIT 1",
                    (full_hash,),
                ).fetchone()
                if row:
                    return str(row[0])

            if quick_hash:
                row = self._conn.execute(
                    "SELECT dest_path FROM imported_files "
                    "WHERE quick_hash = ? AND file_size = ? ORDER BY id DESC LIMIT 1",
                    (quick_hash, file_size),
                ).fetchone()
                if row:
                    return str(row[0])

            # Fallback for remote PTP/gphoto2 items where reading bytes before download is skipped
            if not quick_hash and orig_name and taken_at:
                row = self._conn.execute(
                    "SELECT dest_path FROM imported_files "
                    "WHERE orig_name = ? AND file_size = ? AND taken_at = ? ORDER BY id DESC LIMIT 1",
                    (orig_name, file_size, taken_at),
                ).fetchone()
                if row:
                    return str(row[0])

        return None

    def _delete_matching_rows(
        self,
        *,
        quick_hash: str,
        full_hash: str,
        file_size: int,
        orig_name: str,
        taken_at: str,
    ) -> None:
        clauses: list[str] = []
        params: list[object] = []
        if full_hash:
            clauses.append("full_hash = ?")
            params.append(full_hash)
        if quick_hash:
            clauses.append("(quick_hash = ? AND file_size = ?)")
            params.extend((quick_hash, file_size))
        if orig_name and taken_at:
            if not quick_hash:
                clauses.append("(orig_name = ? AND file_size = ? AND taken_at = ?)")
                params.extend((orig_name, file_size, taken_at))
            else:
                clauses.append("(quick_hash = '' AND orig_name = ? AND file_size = ? AND taken_at = ?)")
                params.extend((orig_name, file_size, taken_at))
        if not clauses:
            return
        self._conn.execute(
            f"DELETE FROM imported_files WHERE {' OR '.join(clauses)}",
            tuple(params),
        )

    def _insert_row(
        self,
        *,
        quick_hash: str,
        full_hash: str,
        file_size: int,
        orig_name: str,
        taken_at: str,
        dest_path: str,
        imported_at: str,
    ) -> None:
        self._delete_matching_rows(
            quick_hash=quick_hash,
            full_hash=full_hash,
            file_size=file_size,
            orig_name=orig_name,
            taken_at=taken_at,
        )
        self._conn.execute(
            """
            INSERT INTO imported_files
                (quick_hash, full_hash, file_size, orig_name, taken_at, dest_path, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (quick_hash, full_hash, file_size, orig_name, taken_at, dest_path, imported_at),
        )

    def record_import(
        self,
        *,
        quick_hash: str,
        full_hash: str,
        file_size: int,
        orig_name: str,
        taken_at: str,
        dest_path: str,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._insert_row(
                quick_hash=quick_hash,
                full_hash=full_hash,
                file_size=file_size,
                orig_name=orig_name,
                taken_at=taken_at,
                dest_path=dest_path,
                imported_at=now,
            )
            self._conn.commit()

    def record_imports_batch(self, rows: list[tuple[str, str, int, str, str, str]]) -> None:
        """Replace any matching rows and insert new records in one transaction."""
        if not rows:
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            for quick_hash, full_hash, file_size, orig_name, taken_at, dest_path in rows:
                self._insert_row(
                    quick_hash=quick_hash,
                    full_hash=full_hash,
                    file_size=file_size,
                    orig_name=orig_name,
                    taken_at=taken_at,
                    dest_path=dest_path,
                    imported_at=now,
                )
            self._conn.commit()

    def delete_import(
        self,
        *,
        quick_hash: str,
        full_hash: str = "",
        file_size: int,
        orig_name: str,
        taken_at: str,
    ) -> int:
        """Delete matching rows for one file and return number of deleted rows."""
        with self._lock:
            before = self._conn.total_changes
            self._delete_matching_rows(
                quick_hash=quick_hash,
                full_hash=full_hash,
                file_size=file_size,
                orig_name=orig_name,
                taken_at=taken_at,
            )
            deleted = self._conn.total_changes - before
            self._conn.commit()
            return deleted

    def delete_imports_batch(self, rows: list[tuple[str, str, int, str, str]]) -> int:
        """Delete matching rows for multiple (quick_hash, full_hash, file_size, orig_name, taken_at)."""
        if not rows:
            return 0
        with self._lock:
            before = self._conn.total_changes
            for quick_hash, full_hash, file_size, orig_name, taken_at in rows:
                self._delete_matching_rows(
                    quick_hash=quick_hash,
                    full_hash=full_hash,
                    file_size=file_size,
                    orig_name=orig_name,
                    taken_at=taken_at,
                )
            deleted = self._conn.total_changes - before
            self._conn.commit()
            return deleted

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM imported_files").fetchone()
            return int(row[0]) if row else 0

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM imported_files")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
