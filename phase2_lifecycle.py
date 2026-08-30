"""Operational lifecycle script to manage the Phase 2 incident memory store."""

import argparse
import os
import shutil
from pathlib import Path

from phase2.memory import IncidentMemory


def reset_database(persist_dir: str | Path | None = None) -> None:
    """Safely destroy and recreate the Phase 2 memory store."""
    directory = Path(persist_dir or os.getenv("PHASE2_CHROMA_DIR", "chroma_memory_db"))
    if directory.exists():
        print(f"Removing existing memory store at {directory}")
        # Workaround for Windows file locking issues with Chroma
        try:
            shutil.rmtree(directory)
        except PermissionError:
            print(
                "WARNING: Encountered file locking during removal (Windows). Retrying with ignore_errors..."
            )
            shutil.rmtree(directory, ignore_errors=True)

    print("Initializing fresh memory store...")
    # Accessing the collection automatically recreates the directory and the DB
    memory = IncidentMemory(persist_dir=directory)
    print(f"Created collection: {memory.collection.name}")
    print(f"Memory count: {memory.collection.count()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage Phase 2 Memory DB")
    parser.add_argument("--reset", action="store_true", help="Nuke and recreate DB")
    parser.add_argument("--dir", type=str, default=None, help="Chroma DB path")
    args = parser.parse_args()

    if args.reset:
        reset_database(args.dir)
    else:
        memory = IncidentMemory(persist_dir=args.dir)
        print(f"Collection: {memory.collection.name}")
        print(f"Incident Count: {memory.collection.count()}")


if __name__ == "__main__":
    main()
