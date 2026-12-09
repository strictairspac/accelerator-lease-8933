from collections import defaultdict

from .resources import Shape, offer


def evaluate(query, records, policy, context):
    task = Shape.parse(query)
    reserved = defaultdict(list)
    for row in records:
        if row.get("kind") == "lease" and row.get("active") is True:
            reserved[row["pool"]].append((row["start"], row["end"]))
    ranks, bad_rows = [], 0
    for row in records:
        if row.get("kind") != "pool":
            continue
        try:
            offered = offer(row, task, reserved[row["id"]], policy)
            if offered is None:
                continue
            overhead, minute, span = offered
            item = {"id": row["id"], "compiler": row["compiler"], "migration_minutes": overhead,
                    "compute_start": minute + overhead, "reserve_start": minute, "reserve_end": minute + span,
                    "topology": row["topology"], "pool_version": row["version"]}
            ranks.append((minute + overhead, overhead, row["id"], item))
        except (KeyError, ValueError, TypeError):
            bad_rows += 1
    ranks.sort(key=lambda row: row[:-1])
    return {"items": [row[-1] for row in ranks[:policy["limit"]]], "quarantined": bad_rows}
