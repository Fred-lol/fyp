"""Audit and safely normalize valid user phone records.

Run without arguments for a read-only report. Pass ``--apply`` to canonicalize
valid numbers. Invalid values are left unchanged for manual review. Collision
groups are reported before updates; canonicalizing them changes formatting
only and does not merge accounts or alter the underlying number. Phone values
are never printed or written to an audit file.
"""

import argparse
from collections import defaultdict
from pathlib import Path
import sys

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from database.db import db_session
from services.phone_service import normalize_malaysian_phone


def _analyze(rows):
    groups = defaultdict(list)
    invalid = []
    for row in rows:
        canonical = normalize_malaysian_phone(row["phone_number"])
        if canonical is None:
            invalid.append(row["user_id"])
        else:
            groups[canonical].append(row)
    collisions = [group for group in groups.values() if len(group) > 1]
    safe_updates = [
        row
        for group in groups.values()
        if len(group) == 1
        for row in group
        if row["phone_number"] != normalize_malaysian_phone(row["phone_number"])
    ]
    return invalid, collisions, safe_updates


def run(apply=False):
    with db_session() as conn:
        lock_clause = " FOR UPDATE" if apply else ""
        rows = conn.execute(
            f"SELECT user_id, phone_number FROM users ORDER BY user_id{lock_clause}"
        ).fetchall()
        invalid, collisions, safe_updates = _analyze(rows)
        print(f"Accounts inspected: {len(rows)}")
        print(f"Invalid phone records (user IDs): {invalid}")
        print("Normalization collisions (user IDs): " + repr([sorted(row["user_id"] for row in group) for group in collisions]))
        print(f"Valid records ready to normalize: {len(safe_updates)}")

        if not apply:
            print("Read-only audit; no records changed. Use --apply to normalize valid records.")
            return

        updated_ids = []
        for row in safe_updates:
            canonical = normalize_malaysian_phone(row["phone_number"])
            updated = conn.execute(
                "UPDATE users SET phone_number=?, updated_at=CURRENT_TIMESTAMP WHERE user_id=? AND phone_number=?",
                (canonical, row["user_id"], row["phone_number"]),
            )
            if updated.rowcount != 1:
                raise RuntimeError("A phone record changed during normalization; transaction rolled back.")
            updated_ids.append(row["user_id"])
        print(f"Canonical phone records updated (user IDs): {updated_ids}")
        print("Invalid records were preserved unchanged; duplicate accounts were not merged or removed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="apply canonical formatting to valid numbers")
    run(apply=parser.parse_args().apply)
