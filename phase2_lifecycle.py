"""Operational lifecycle manager for Phase 2 incident memory with atomic tombstone resets, manifests, and OS locking."""

from __future__ import annotations

import argparse
import datetime
import gc
import hashlib
import json
import shutil
from pathlib import Path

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
            if path.is_file() and not path.name.endswith(".lock"):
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

    print(f"Quiescing memory store at {source} for backup...")
    with StoreLock(timeout=2.0):
        memory = IncidentMemory(persist_dir=source)
        record_count = int(memory.collection.count())
        col_name = memory.collection_name
        memory._collection = None
        gc.collect()

        print(f"Copying files to backup location: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target, dirs_exist_ok=True)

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
    """Restore database from backup after auto-creating a safety backup of current state."""
    b_path = Path(backup_path).resolve()
    target = Path(persist_dir or DEFAULT_CHROMA_DIR).resolve()

    if not verify_backup_manifest(b_path):
        print("Restore aborted: Backup manifest verification failed.")
        return False

    if dry_run:
        print(f"[DRY-RUN] Would restore {b_path} into {target}")
        return True

    print(f"Creating pre-restore safety backup of current state at {target}...")
    if target.exists():
        safety_backup = backup_database(persist_dir=target)
        print(f"Pre-restore safety backup created: {safety_backup}")

    with StoreLock(timeout=2.0):
        print(f"Restoring database from {b_path} into {target}...")
        gc.collect()
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        target.parent.mkdir(parents=True, exist_ok=True)

        for item in b_path.iterdir():
            if item.name == "manifest.json":
                continue
            dest_item = target / item.name
            if item.is_dir():
                shutil.copytree(item, dest_item)
            else:
                shutil.copy2(item, dest_item)

        restored_mem = IncidentMemory(persist_dir=target)
        count = restored_mem.collection.count()
        print(f"Restore verification successful. Restored {count} records.")
        return True


def reset_database(
    persist_dir: str | Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> bool:
    """Atomic tombstone reset: copy live DB to tombstone, purge collection, verify 0 count, retain tombstone."""
    directory = Path(persist_dir or DEFAULT_CHROMA_DIR).resolve()
    if dry_run:
        print(f"[DRY-RUN] Would perform atomic tombstone reset on {directory}")
        return True

    if not force:
        print("ERROR: Atomic reset requires --force flag or confirmation.")
        return False

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    tombstone = directory.parent / f"{directory.name}_tombstone_{timestamp}"

    try:
        with StoreLock(timeout=2.0):
            if directory.exists():
                print(f"Preserving tombstone of live store at {tombstone}")
                shutil.copytree(directory, tombstone, dirs_exist_ok=True)

            # Purge memory collection
            mem = IncidentMemory(persist_dir=directory)
            col_name = mem.collection_name
            import chromadb

            client = chromadb.PersistentClient(path=str(directory))
            try:
                client.delete_collection(col_name)
            except Exception:
                pass

            mem._collection = None
            gc.collect()

            print("Initializing fresh live memory store...")
            fresh_mem = IncidentMemory(persist_dir=directory)
            fresh_count = int(fresh_mem.collection.count())

            if fresh_count != 0:
                print("Reset verification error: Fresh collection count is not 0!")
                return False

            print(f"Atomic reset succeeded. Tombstone retained at {tombstone}")
            return True
    except StoreLockError as exc:
        print(f"Reset refused: {exc}")
        return False
    except Exception as exc:
        print(f"Reset failed with exception: {exc}")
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
