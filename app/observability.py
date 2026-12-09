from collections import Counter
from fractions import Fraction

from app import feedback, releases
from app.errors import Conflict

EVENTS = sorted(feedback.EVENTS)
CONTROL_RANGE = "'*[' || char(1) || '-' || char(31) || ']*'"


def _invalid(generation):
    return Conflict("Stored observations failed validation", details={"generation": generation})


def _placeholders(values):
    return ",".join("?" for _ in values)


def _counts(db, generations):
    """One read of the exposure rows: impressions, exposed slots, non-empty queries, bad rows."""
    result = {generation: {"impressions": 0, "exposures": 0, "queries": 0, "invalid": 0}
              for generation in generations}
    rows = db.execute(
        "SELECT generation, COUNT(*) AS impressions, "
        "SUM(CASE WHEN json_valid(ids) AND json_type(ids)='array' "
        "         THEN json_array_length(ids) ELSE 0 END) AS exposures, "
        "SUM(CASE WHEN json_valid(ids) AND json_type(ids)='array' AND json_array_length(ids)>0 "
        "         THEN 1 ELSE 0 END) AS queries, "
        "SUM(CASE WHEN json_valid(ids)=0 OR json_type(ids)<>'array' THEN 1 ELSE 0 END) AS invalid "
        "FROM impressions WHERE generation IN ({}) GROUP BY generation".format(
            _placeholders(generations)), generations).fetchall()
    for row in rows:
        result[row["generation"]] = {"impressions": row["impressions"], "exposures": row["exposures"],
                                     "queries": row["queries"], "invalid": row["invalid"]}
    return result


def _structure_ok(counts, generation):
    return not counts[generation]["invalid"]


def _check_structure(counts, generation):
    if not _structure_ok(counts, generation):
        raise _invalid(generation)


def _events(db, generations):
    """Response records and distinct responding impressions, split by event."""
    records = {generation: Counter() for generation in generations}
    responders = {generation: Counter() for generation in generations}
    rows = db.execute(
        "SELECT i.generation AS generation, r.event AS event, COUNT(*) AS records, "
        "COUNT(DISTINCT r.impression) AS responding "
        "FROM responses r JOIN impressions i ON i.id=r.impression "
        "WHERE i.generation IN ({}) GROUP BY i.generation, r.event".format(
            _placeholders(generations)), generations).fetchall()
    for row in rows:
        records[row["generation"]][row["event"]] = row["records"]
        responders[row["generation"]][row["event"]] = row["responding"]
    return records, responders


def _distinct_items(db, generations):
    result = {generation: 0 for generation in generations}
    rows = db.execute(
        "SELECT im.generation AS generation, COUNT(DISTINCT e.value) AS n "
        "FROM (SELECT generation, ids FROM impressions WHERE generation IN ({}) "
        "      AND json_valid(ids) AND json_type(ids)='array') im, json_each(im.ids) e "
        "GROUP BY im.generation".format(_placeholders(generations)), generations).fetchall()
    for row in rows:
        result[row["generation"]] = row["n"]
    return result


def _validate_items(db, generations):
    row = db.execute(
        "SELECT generation FROM impressions WHERE generation IN ({}) "
        "AND json_valid(ids) AND json_type(ids)='array' AND ("
        "(SELECT COUNT(DISTINCT e.value) FROM json_each(ids) e) <> json_array_length(ids) "
        "OR EXISTS (SELECT 1 FROM json_each(ids) e WHERE e.type<>'text') "
        "OR EXISTS (SELECT 1 FROM json_each(ids) e WHERE e.type='text' AND "
        "(length(trim(e.value))=0 OR length(e.value)>1024 "
        "OR e.value GLOB {})) ) LIMIT 1".format(_placeholders(generations), CONTROL_RANGE),
        generations).fetchone()
    if row is not None:
        raise _invalid(row["generation"])


def _validate_responses(db, generations):
    row = db.execute(
        "SELECT i.generation AS generation FROM responses r "
        "JOIN impressions i ON i.id=r.impression "
        "WHERE i.generation IN ({}) AND (r.event NOT IN ({}) "
        "OR NOT EXISTS (SELECT 1 FROM json_each(i.ids) e WHERE e.value=r.item)) LIMIT 1".format(
            _placeholders(generations), _placeholders(EVENTS)), (*generations, *EVENTS)).fetchone()
    if row is not None:
        raise _invalid(row["generation"])


def _rate(numerator, denominator):
    return Fraction(numerator, denominator) if denominator else None


def _rate_value(value):
    return float(value) if value is not None else None


def _rate_exact(value):
    return str(value) if value is not None else None


def _summarize(generation, counts, events, responders, distinct):
    queries = counts[generation]["queries"]
    impressions = counts[generation]["impressions"]
    rates = {event: _rate(responders[generation][event], queries) for event in EVENTS}
    empty = _rate(impressions - queries, impressions) if impressions else None
    public = {
        "generation": generation,
        "impressions": impressions,
        "events": dict(events[generation]),
        "exposures": counts[generation]["exposures"],
        "nonempty_impressions": queries,
        "distinct_exposed_items": distinct[generation],
        "event_impression_rates": {event: _rate_value(rate) for event, rate in rates.items()},
        "empty_result_rate": _rate_value(empty),
    }
    exact = {"event_impression_rates": rates, "empty_result_rate": empty}
    return public, exact


def _collect(db, generations, validate=False):
    counts = _counts(db, generations)
    for generation in generations:
        _check_structure(counts, generation)
    if validate:
        _validate_items(db, generations)
        _validate_responses(db, generations)
    events, responders = _events(db, generations)
    distinct = _distinct_items(db, generations)
    return {generation: _summarize(generation, counts, events, responders, distinct)
            for generation in generations}


def _delta(current, previous, exact_current, exact_previous):
    new_rates, old_rates = exact_current["event_impression_rates"], exact_previous["event_impression_rates"]
    return {
        "impressions": current["impressions"] - previous["impressions"],
        "exposures": current["exposures"] - previous["exposures"],
        "events": {event: current["events"].get(event, 0) - previous["events"].get(event, 0)
                   for event in EVENTS},
        # Subtract the exact rates before rounding; a one-receipt gap must not collapse to a tie.
        "event_impression_rates": {
            event: (round(float(new_rates[event] - old_rates[event]), 12)
                    if new_rates[event] is not None and old_rates[event] is not None else None)
            for event in EVENTS},
    }


def measurements(db, generation):
    release = releases.get_release(db, generation)
    parent = release["parent"]
    generations = tuple(sorted({generation, parent} - {None}))
    collected = _collect(db, generations, validate=True)
    current, exact_current = collected[generation]
    if parent is None:
        return {**current, "previous": None, "delta": None}
    previous, exact_previous = collected[parent]
    return {**current, "previous": previous, "delta": _delta(current, previous, exact_current, exact_previous)}


def _completed(db, generations):
    """Completion receipts only: total records plus distinct completing impressions."""
    records = Counter()
    responders = Counter()
    rows = db.execute(
        "SELECT i.generation AS generation, COUNT(*) AS records, "
        "COUNT(DISTINCT r.impression) AS responding "
        "FROM responses r JOIN impressions i ON i.id=r.impression "
        "WHERE i.generation IN ({}) AND r.event='completed' "
        "GROUP BY i.generation".format(_placeholders(generations)), generations).fetchall()
    for row in rows:
        records[row["generation"]] = row["records"]
        responders[row["generation"]] = row["responding"]
    return records, responders


def _side(generation, revision, counts, records, responders):
    queries = counts[generation]["queries"]
    rate = _rate(responders[generation], queries)
    return {
        "generation": generation,
        "revision": revision,
        "queries": queries,
        "completed": responders[generation],
        "receipts": records[generation],
        "completion_rate": _rate_value(rate),
        "completion_rate_exact": _rate_exact(rate),
    }


def handover(db, new_generation, old_generation, settled_ms=0):
    """Compare two generations on completion rate against one consistent snapshot.

    Both sides come from the caller's single transaction, so the receipt counts, the rates and the
    leading side all describe the same instant.
    """
    if new_generation == old_generation:
        raise Conflict("Choose two distinct generations to compare")
    new_release = releases.get_release(db, new_generation)
    old_release = releases.get_release(db, old_generation)
    generations = (new_generation, old_generation)
    counts = _counts(db, generations)
    for generation in generations:
        _check_structure(counts, generation)
    records, responders = _completed(db, generations)
    new_rate = _rate(responders[new_generation], counts[new_generation]["queries"])
    old_rate = _rate(responders[old_generation], counts[old_generation]["queries"])
    if new_rate is None and old_rate is None:
        leader = "tie"
    elif old_rate is None:
        leader = "new"
    elif new_rate is None:
        leader = "old"
    elif new_rate > old_rate:
        leader = "new"
    elif old_rate > new_rate:
        leader = "old"
    else:
        leader = "tie"
    difference = None if new_rate is None or old_rate is None else new_rate - old_rate
    return {
        "settled_ms": settled_ms,
        "new": _side(new_generation, new_release["revision"], counts, records, responders),
        "old": _side(old_generation, old_release["revision"], counts, records, responders),
        "difference": _rate_value(difference),
        "difference_exact": _rate_exact(difference),
        "leader": leader,
    }
