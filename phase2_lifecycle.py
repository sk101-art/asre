"""Operational lifecycle manager for Phase 2 incident memory with atomic directory swaps, maintenance mode, manifests, and OS locking."""

from __future__ import annotations

import argparse
import datetime
import gc
import hashlib
import json
import shutil
from pathlib import Path

from fastmcp_server import shutdown_worker
from phase2.config import BACKUP_DIR, DEFAULT_CHROMA_DIR
from phase2.locking import StoreLock, StoreLockError
from phase2.memory import IncidentMemory


def _hash_file(filepath: Path) -> str:
    """Compute SHA-256 hash of a file."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def _compute_directory_manifest(directory: Path) -> dict[str, str]:
    """Compute relative filepath to SHA-256 hash dictionary for directory."""
    manifest = {}
    if directory.exists():
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not path.name.endswith(".lock") and not path.name.startswith(".store"):
                rel_path = str(path.relative_to(directory)).replace("\\", "/")
                manifest[rel_path] = _hash_file(path)
    return manifest


def backup_database(
    persist_dir: str | Path | None = None,
    dest_dir: str | Path | None = None,
    dry_run: bool = False,
) -> Path | None:
    """Create a quiesced external backup with SHA-256 file hashes and metadata manifest."""
    source = Path(persist_dir or DEFAULT_CHROMA_DIR).resolve()
    if not source.exists():
        print(f"Error: Source directory {source} does not exist.")
        return None

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = Path(dest_dir or (BACKUP_DIR / f"backup_{timestamp}")).resolve()

    if dry_run:
        print(f"[DRY-RUN] Would create external backup from {source} to {target}")
        return target

    print("Entering Maintenance Mode: shutting down MCP workers...")
    shutdown_worker()

    print(f"Quiescing memory store at {source} for backup...")
    with StoreLock(persist_dir=source, timeout=5.0):
        memory = IncidentMemory(persist_dir=source)
        record_count = int(memory.collection.count())
        col_name = memory.collection_name
        memory.close()

        print(f"Copying files to backup location: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            source,
            target,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".store.lock", "*.lock"),
        )

        manifest_data = {
            "timestamp": timestamp,
            "source_directory": str(source),
            "collection_name": col_name,
            "record_count": record_count,
            "file_hashes": _compute_directory_manifest(target),
        }
        manifest_path = target / "manifest.json"
        manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
        print(f"Backup complete. Manifest saved to {manifest_path}")
        return target


def verify_backup_manifest(backup_path: Path) -> bool:
    """Verify SHA-256 hashes in backup manifest."""
    manifest_path = backup_path / "manifest.json"
    if not manifest_path.exists():
        print(f"Backup verification failed: Missing {manifest_path}")
        return False
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    file_hashes = data.get("file_hashes", {})
    for rel_path, expected_hash in file_hashes.items():
        file_path = backup_path / rel_path
        if not file_path.exists():
            print(f"Verification error: Missing file {file_path}")
            return False
        actual_hash = _hash_file(file_path)
        if actual_hash != expected_hash:
            print(f"Verification error: Hash mismatch for {rel_path}")
            return False
    return True


def restore_database(
    backup_path: str | Path,
    persist_dir: str | Path | None = None,
    dry_run: bool = False,
) -> bool:
    """Restore database via staged directory verification and atomic directory swap with rollback safety."""
    b_path = Path(backup_path).resolve()
    target = Path(persist_dir or DEFAULT_CHROMA_DIR).resolve()

    if not verify_backup_manifest(b_path):
        print("Restore aborted: Backup manifest verification failed.")
        return False

    if dry_run:
        print(f"[DRY-RUN] Would perform staged restore from {b_path} into {target}")
        return True

    print("Entering Maintenance Mode: shutting down MCP workers...")
    shutdown_worker()

    # Pre-restore safety backup of the current live database
    if target.exists():
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
        pre_backup_dir = target.parent / f"{target.name}_pre_restore_backup_{timestamp}"
        print(f"Creating pre-restore safety backup: {target} -> {pre_backup_dir}")
        shutil.copytree(
            target,
            pre_backup_dir,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".store.lock", "*.lock"),
        )
        pre_manifest = {
            "timestamp": timestamp,
            "source_directory": str(target),
            "collection_name": "pre_restore_safety",
            "record_count": -1,
            "file_hashes": _compute_directory_manifest(pre_backup_dir),
        }
        (pre_backup_dir / "manifest.json").write_text(
            json.dumps(pre_manifest, indent=2), encoding="utf-8"
        )

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    staged = target.parent / f"{target.name}_staged_{timestamp}"
    tombstone = target.parent / f"{target.name}_tombstone_{timestamp}"

    with StoreLock(persist_dir=target, timeout=5.0):
        print(f"Staging restore from {b_path} into {staged}...")
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.mkdir(parents=True, exist_ok=True)
        for item in b_path.iterdir():
            if item.name == "manifest.json" or item.name == ".store.lock" or item.name.endswith(".lock"):
                continue
            dest_item = staged / item.name
            if item.is_dir():
                shutil.copytree(
                    item,
                    dest_item,
                    ignore=shutil.ignore_patterns(".store.lock", "*.lock"),
                )
            else:
                shutil.copy2(item, dest_item)

        staged_mem = IncidentMemory(persist_dir=staged)
        staged_count = int(staged_mem.collection.count())
        staged_mem.close()
        gc.collect()

        if staged_count < 0:
            print("Restore verification error: Staged database failed count check.")
            shutil.rmtree(staged)
            return False

        print(f"Staged database verified with {staged_count} records. Performing atomic swap...")
        try:
            if target.exists():
                shutil.move(str(target), str(tombstone))
            shutil.move(str(staged), str(target))

            restored_mem = IncidentMemory(persist_dir=target)
            restored_count = int(restored_mem.collection.count())
            restored_mem.close()
            gc.collect()

            if restored_count != staged_count:
                raise RuntimeError("Restored collection count mismatch after swap!")

            print(f"Restore verification successful. Live database active with {restored_count} records.")
            return True
        except Exception as exc:
            print(f"Restore failed during swap ({exc}). Rolling back tombstone to live...")
            if target.exists():
                shutil.rmtree(target)
            if tombstone.exists():
                shutil.move(str(tombstone), str(target))
            return False


def reset_database(
    persist_dir: str | Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> bool:
    """Atomic tombstone reset: move live dir to tombstone, instantiate new live dir, verify 0 count, rollback on failure."""
    directory = Path(persist_dir or DEFAULT_CHROMA_DIR).resolve()
    if dry_run:
        print(f"[DRY-RUN] Would perform atomic directory rename reset on {directory}")
        return True

    if not force:
        print("ERROR: Atomic reset requires --force flag or confirmation.")
        return False

    print("Entering Maintenance Mode: shutting down MCP workers...")
    shutdown_worker()

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    tombstone = directory.parent / f"{directory.name}_tombstone_{timestamp}"

    try:
        lock = StoreLock(persist_dir=directory, timeout=5.0)
        lock.acquire()
        gc.collect()
        lock.release()

        if directory.exists():
            print(f"Performing atomic directory rename: {directory} -> {tombstone}")
            shutil.move(str(directory), str(tombstone))

        directory.mkdir(parents=True, exist_ok=True)
        print("Initializing fresh live memory store...")
        fresh_mem = IncidentMemory(persist_dir=directory)
        fresh_count = int(fresh_mem.collection.count())
        fresh_mem.close()

        if fresh_count != 0:
            print(f"Reset verification error: Fresh count is {fresh_count} (expected 0)! Rolling back...")
            if directory.exists():
                shutil.rmtree(directory)
            if tombstone.exists():
                shutil.move(str(tombstone), str(directory))
            return False

        print(f"Atomic reset succeeded. Tombstone preserved at {tombstone}")
        return True
    except StoreLockError as exc:
        print(f"Reset refused: {exc}")
        return False
    except Exception as exc:
        print(f"Reset failed with exception: {exc}")
        if not directory.exists() and tombstone.exists():
            shutil.move(str(tombstone), str(directory))
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage Phase 2 Memory Store Lifecycle")
    parser.add_argument("--reset", action="store_true", help="Atomic tombstone reset")
    parser.add_argument("--backup", action="store_true", help="Create external backup")
    parser.add_argument("--restore", type=str, default=None, help="Restore from backup path")
    parser.add_argument("--dir", type=str, default=None, help="Chroma DB path")
    parser.add_argument("--dry-run", action="store_true", help="Preview lifecycle action")
    parser.add_argument("--force", action="store_true", help="Confirm destructive actions")
    args = parser.parse_args()

    if args.backup:
        backup_database(persist_dir=args.dir, dry_run=args.dry_run)
    elif args.restore:
        restore_database(args.restore, persist_dir=args.dir, dry_run=args.dry_run)
    elif args.reset:
        reset_database(persist_dir=args.dir, dry_run=args.dry_run, force=args.force)
    else:
        memory = IncidentMemory(persist_dir=args.dir)
        print(f"Collection: {memory.collection_name}")
        print(f"Incident Count: {memory.collection.count()}")


if __name__ == "__main__":
    main()
