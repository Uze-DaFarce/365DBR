#!/usr/bin/env python3
"""Dump the vault, restore it into si_restore_drill, check the speaker snapshot, then remove both.

Uses pg_dump custom format through the running Postgres 16 container.
The scratch database and the dump file are removed on success and on failure.
Does not restart the vault.

Usage, from the monorepo root:
  python3 db/scripts/verify_pg_backup_restore.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))
sys.path.insert(0, str(ROOT / "db" / "scripts"))

from load_speaker_tsv import (  # noqa: E402
    BASIS_ORDER,
    EXPECTED_ROWS,
    SHA_PATH,
    TSV_PATH,
    _basis_counts,
    read_locked_snapshot,
    run_verify,
)
from query.connection import connection_params, get_connection  # noqa: E402

CONTAINER = "mt-sinai-365dbr-postgres"
SCRATCH = "si_restore_drill"
# Custom-format archives must be seekable. pg_restore reads a file inside the
# container, copied from temp/, then the container copy is removed.
CONTAINER_DUMP = "/tmp/si_restore_drill.dump"


def _docker_pg(args: list[str], settings: dict, *, stdout_path: Path | None = None) -> None:
    """Run pg_dump or pg_restore inside the vault container.

    PGPASSWORD is taken from the db/.env resolution in connection_params and
    passed by environment, not on the command line. TCP inside the container
    is 5432 even when the host port differs.
    """
    env = os.environ.copy()
    env["PGPASSWORD"] = settings["password"]
    env["PGUSER"] = settings["user"]
    cmd = [
        "docker",
        "exec",
        "-e",
        "PGPASSWORD",
        "-e",
        "PGUSER",
        CONTAINER,
        *args,
    ]
    if stdout_path is None:
        proc = subprocess.run(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
    else:
        with stdout_path.open("wb") as stdout_fh:
            proc = subprocess.run(
                cmd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stdout_fh,
                stderr=subprocess.PIPE,
            )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"{args[0]} failed ({proc.returncode}): {err}")


def _dump(settings: dict, dump_path: Path) -> None:
    _docker_pg(
        [
            "pg_dump",
            "-h",
            "127.0.0.1",
            "-p",
            "5432",
            "-d",
            settings["dbname"],
            "-Fc",
            "--no-owner",
            "--no-acl",
        ],
        settings,
        stdout_path=dump_path,
    )


def _copy_dump_into_container(dump_path: Path) -> None:
    proc = subprocess.run(
        ["docker", "cp", str(dump_path), f"{CONTAINER}:{CONTAINER_DUMP}"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"docker cp failed ({proc.returncode}): {err}")


def _remove_container_dump() -> None:
    subprocess.run(
        ["docker", "exec", CONTAINER, "rm", "-f", CONTAINER_DUMP],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _restore(settings: dict, dump_path: Path) -> None:
    _copy_dump_into_container(dump_path)
    _docker_pg(
        [
            "pg_restore",
            "-h",
            "127.0.0.1",
            "-p",
            "5432",
            "-d",
            SCRATCH,
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            CONTAINER_DUMP,
        ],
        settings,
    )


def _admin():
    conn = get_connection("postgres")
    conn.autocommit = True
    return conn


def _drop_scratch(admin) -> None:
    admin.execute(
        """
        SELECT pg_terminate_backend(pid)
        FROM pg_stat_activity
        WHERE datname = %s
          AND pid <> pg_backend_pid()
        """,
        (SCRATCH,),
    )
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(SCRATCH)))


def _scratch_exists(admin) -> bool:
    row = admin.execute("SELECT 1 AS n FROM pg_database WHERE datname = %s", (SCRATCH,)).fetchone()
    return row is not None


def _snapshot_stats(dbname: str, sha: str) -> tuple[int, dict[str, int], str]:
    conn = get_connection(dbname)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*)::int AS n,
                    COUNT(DISTINCT tsv_sha256)::int AS sha_n,
                    MIN(tsv_sha256) AS sha,
                    COUNT(*) FILTER (WHERE tsv_sha256 IS DISTINCT FROM %s)::int AS sha_bad
                FROM tier1_speaker_attributions
                """,
                (sha,),
            )
            got = cur.fetchone()
            assert got is not None
            counts = _basis_counts(cur)
    finally:
        conn.close()
    if got["n"] != EXPECTED_ROWS or got["sha_n"] != 1 or got["sha"] != sha or got["sha_bad"] != 0:
        raise SystemExit(
            f"{dbname} snapshot mismatch: rows={got['n']} sha_n={got['sha_n']} sha_bad={got['sha_bad']}"
        )
    return got["n"], counts, got["sha"]


def main() -> None:
    if not SCRATCH.replace("_", "").isalnum():
        raise SystemExit("Scratch database name is not a plain identifier")
    settings = connection_params()
    dump_path = ROOT / "temp" / f"si_vault_pg_dump_{os.getpid()}.dump"
    dump_path.parent.mkdir(parents=True, exist_ok=True)
    admin = None
    created = False
    error: BaseException | None = None
    dump_bytes = 0
    sha = ""
    tsv_counts: dict[str, int] = {}
    try:
        run_verify()
        sha, _rows, tsv_counts = read_locked_snapshot()
        if SHA_PATH.read_text(encoding="utf-8").strip().split()[0] != sha:
            raise SystemExit("Manifest sha256 changed while the drill was reading it")
        if not TSV_PATH.is_file():
            raise SystemExit("speaker-names.tsv is missing")

        _dump(settings, dump_path)
        dump_bytes = dump_path.stat().st_size
        if dump_bytes <= 0:
            raise SystemExit("pg_dump wrote an empty file")

        admin = _admin()
        if _scratch_exists(admin):
            _drop_scratch(admin)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(SCRATCH)))
        created = True
        # Leave schema public in place. pg_dump creates pg_trgm in public
        # before any CREATE SCHEMA statement, and a fresh database already has it.
        _restore(settings, dump_path)
        source_n, source_counts, source_sha = _snapshot_stats(settings["dbname"], sha)
        restore_n, restore_counts, restore_sha = _snapshot_stats(SCRATCH, sha)
        if (source_n, source_counts, source_sha) != (restore_n, restore_counts, restore_sha):
            raise SystemExit("Restored snapshot does not match the vault snapshot")
        if restore_counts != tsv_counts or restore_n != EXPECTED_ROWS or restore_sha != sha:
            raise SystemExit("Restored snapshot does not match the locked TSV")
    except SystemExit as exc:
        error = exc
    finally:
        cleanup_error = None
        try:
            if admin is None:
                admin = _admin()
            if created or _scratch_exists(admin):
                _drop_scratch(admin)
            still_there = _scratch_exists(admin)
        except Exception as exc:  # noqa: BLE001 — cleanup must run, then the drill fails closed
            cleanup_error = exc
            still_there = True
        finally_dump_gone = False
        try:
            if dump_path.exists():
                dump_path.unlink()
            finally_dump_gone = not dump_path.exists()
        except OSError as exc:
            cleanup_error = cleanup_error or exc
        if admin is not None:
            admin.close()
        _remove_container_dump()

    if error is not None or cleanup_error is not None or still_there or not finally_dump_gone:
        detail = error or cleanup_error or "scratch database or dump file was left behind"
        raise SystemExit(f"BACKUP DRILL FAILED: {detail}")

    counts = " ".join(f"{basis}={tsv_counts[basis]}" for basis in BASIS_ORDER)
    print(
        f"OK | ROWS={EXPECTED_ROWS} | SHA256={sha} | {counts} | "
        f"DUMP_BYTES={dump_bytes} | SCRATCH_DROPPED=yes | DUMP_DELETED=yes"
    )


if __name__ == "__main__":
    main()
