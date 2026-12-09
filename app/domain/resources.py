from dataclasses import dataclass
import re


def integer(value, label, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{label}数值无效")
    return value


def token(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", value):
        raise ValueError(f"{label}格式无效")
    return value


@dataclass(frozen=True)
class Shape:
    model: str
    compiler: str
    nodes: int
    memory: int
    begin: int
    duration: int

    @classmethod
    def parse(cls, query):
        return cls(token(query.get("model"), "模型族"), token(query.get("compiler"), "编译器版本"),
                   integer(query.get("nodes"), "并行节点", 1, 32), integer(query.get("memory"), "显存", 1, 512),
                   integer(query.get("earliest"), "开始分钟", 0, 10080), integer(query.get("minutes"), "租期", 1, 480))


def first_gap(earliest, length, start, end, collisions):
    minute = max(start, earliest)
    for begin, finish in sorted(collisions):
        if finish <= minute:
            continue
        if begin >= minute + length:
            break
        minute = max(minute, finish)
    return minute if minute + length <= end else None


def offer(row, shape, reservations, policy):
    if row.get("visible") is not True or shape.model not in row["models"]:
        return None
    if integer(row["memory"], "单卡显存", 1, 512) < shape.memory or integer(row["nodes"], "拓扑节点", 1, 32) < shape.nodes:
        return None
    portable = row["compiler"] != shape.compiler
    if portable and row["compiler"] not in policy["migration"].get(shape.compiler, []):
        return None
    overhead = shape.nodes * policy["migration_minutes"] if portable else 0
    span = shape.duration + overhead
    start = integer(row["start"], "资源起点", 0, 10080)
    end = integer(row["end"], "资源终点", start + 1, 10080)
    minute = first_gap(shape.begin, span, start, end, reservations)
    return None if minute is None else (overhead, minute, span)
