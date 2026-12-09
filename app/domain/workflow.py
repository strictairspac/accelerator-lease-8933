from .engine import evaluate
from .resources import integer, token


def apply(command, payload, records, policy, context):
    index = {row["id"]: row for row in records}
    if command == "release_compute":
        existing = index.get(payload.get("receipt"))
        if not existing or existing.get("kind") != "lease" or not existing["active"]:
            raise ValueError("不存在有效算力机时回执")
        return {"changes": [{**existing, "active": False}], "response": {"receipt": existing["id"], "active": False}}
    if command != "book_compute":
        raise ValueError("未知算力调度操作")
    key = token(payload.get("receipt"), "预约回执")
    if key in index:
        raise ValueError("预约回执不能复用")
    target = index.get(payload.get("pool"))
    request = payload.get("job")
    if not target or target.get("kind") != "pool" or not isinstance(request, dict):
        raise ValueError("预约需指定资源池和完整的批作业需求")
    version = integer(payload.get("version"), "资源池版本", 1, 10000000)
    if version != target["version"]:
        raise ValueError("资源池版本已变化")
    top = evaluate(request, [target, *(row for row in records if row.get("kind") == "lease")], policy, context)["items"]
    expected = integer(payload.get("expected_start"), "预计开机分钟", 0, 10080)
    if not top or top[0]["reserve_start"] != expected:
        raise ValueError("所选算力时窗已经变化")
    offer = top[0]
    receipt = {"id": key, "kind": "lease", "pool": target["id"], "active": True,
               "start": expected, "end": offer["reserve_end"], "compiler": offer["compiler"], "source_version": version}
    return {"changes": [{**target, "version": version + 1}, receipt], "response": receipt}
