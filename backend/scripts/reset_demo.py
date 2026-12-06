"""Empty the database (documents, invoices, jobs, search index) for a clean demo or e2e run.

    docker compose exec api python -m scripts.reset_demo --yes
Stored files in object storage are left alone (re-uploads overwrite them by content hash).
"""
import sys

from sqlalchemy import text

from app.db import engine


def main() -> int:
    if "--yes" not in sys.argv:
        print("This deletes every document, invoice and correction. Re-run with --yes to confirm.")
        return 1
    with engine.begin() as c:
        n = c.execute(text("select count(*) from documents")).scalar()
        c.execute(text("TRUNCATE documents RESTART IDENTITY CASCADE"))
    print(f"removed {n} documents and everything derived from them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
