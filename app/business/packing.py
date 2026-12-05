"""Box math: which boxes an order needs. Pure functions, no database.

Items and boxes are measured in millimetres and grams. The result is an estimate a person
checks at the packing table, so it favours simple, predictable rules:

* A package holding one product uses an exact grid count (the best of the 6 orientations),
  so "24 per box" is what really fits when the units are stacked neatly.
* A package mixing products may use at most FILL of the box volume, and every unit must
  fit in the box in some orientation.
* The weight limit of the box always applies.

Boxes are filled largest-first and each filled package is then moved to the cheapest box
that still holds its contents.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations

FILL = 0.8  # share of a box's volume mixed contents may use


@dataclass(frozen=True)
class Item:
    product_id: int
    name: str
    dims: tuple[float, float, float]
    weight_g: float


@dataclass(frozen=True)
class Box:
    id: int
    name: str
    dims: tuple[float, float, float]
    max_weight_g: float = 20000
    box_weight_g: float = 0
    cost: float = 0

    @property
    def volume(self) -> float:
        return self.dims[0] * self.dims[1] * self.dims[2]


@dataclass
class Package:
    box: Box
    contents: dict[int, int] = field(default_factory=dict)  # product_id -> qty

    def as_dict(self, items: dict[int, Item]) -> dict:
        weight = self.box.box_weight_g + sum(items[p].weight_g * q for p, q in self.contents.items())
        vol = sum(_vol(items[p].dims) * q for p, q in self.contents.items())
        return {
            "box_id": self.box.id,
            "box_name": self.box.name,
            "contents": [{"product_id": p, "name": items[p].name, "qty": q} for p, q in self.contents.items()],
            "units": sum(self.contents.values()),
            "weight_g": round(weight),
            "fill_pct": round(100 * vol / self.box.volume) if self.box.volume else 0,
            "cost": self.box.cost,
        }


def _vol(d) -> float:
    return d[0] * d[1] * d[2]


def grid_count(box: tuple[float, float, float], item: tuple[float, float, float]) -> int:
    """How many identical items fit in a box stacked in a grid (best orientation)."""
    if min(item) <= 0:
        return 0
    best = 0
    for o in set(permutations(item)):
        n = 1
        for b, i in zip(box, o):
            n *= int(b // i)
        best = max(best, n)
    return best


def fits_one(box: tuple[float, float, float], item: tuple[float, float, float]) -> bool:
    return grid_count(box, item) >= 1


def can_hold(box: Box, contents: dict[int, int], items: dict[int, Item]) -> bool:
    if not contents:
        return True
    weight = box.box_weight_g + sum(items[p].weight_g * q for p, q in contents.items())
    if weight > box.max_weight_g:
        return False
    if len(contents) == 1:
        (p, q), = contents.items()
        return grid_count(box.dims, items[p].dims) >= q
    if not all(fits_one(box.dims, items[p].dims) for p in contents):
        return False
    return sum(_vol(items[p].dims) * q for p, q in contents.items()) <= box.volume * FILL


def plan(lines: list[tuple[Item, int]], boxes: list[Box]) -> dict:
    """Split an order into packages.

    Returns {"packages": [...], "problems": [...], "boxes_needed": {box_name: n}, "weight_g": total}.
    problems lists products that are missing measurements or fit in no box; those units
    are left out of the packages.
    """
    items = {it.product_id: it for it, _ in lines}
    problems: list[dict] = []
    todo: dict[int, int] = {}
    for it, qty in lines:
        if qty <= 0:
            continue
        if min(it.dims) <= 0:
            problems.append({"product_id": it.product_id, "name": it.name, "reason": "no_size"})
        elif not any(fits_one(b.dims, it.dims) and b.box_weight_g + it.weight_g <= b.max_weight_g for b in boxes):
            problems.append({"product_id": it.product_id, "name": it.name, "reason": "too_big"})
        else:
            todo[it.product_id] = todo.get(it.product_id, 0) + qty

    by_size = sorted(boxes, key=lambda b: (-b.volume, b.cost))
    by_cost = sorted(boxes, key=lambda b: (b.cost, b.volume))
    packages: list[Package] = []
    while todo:
        # Everything left fits in one box: take the cheapest such box.
        box = next((b for b in by_cost if can_hold(b, todo, items)), None)
        if box:
            packages.append(Package(box, dict(todo)))
            break
        # Otherwise fill the largest box that takes the biggest remaining item, biggest items first.
        order = sorted(todo, key=lambda p: -_vol(items[p].dims))
        box = next(b for b in by_size if fits_one(b.dims, items[order[0]].dims)
                   and b.box_weight_g + items[order[0]].weight_g <= b.max_weight_g)
        pkg: dict[int, int] = {}
        for p in order:
            lo, hi = 0, todo[p]
            while lo < hi:  # most units of p that still fit next to what is packed
                mid = (lo + hi + 1) // 2
                if can_hold(box, {**pkg, p: pkg.get(p, 0) + mid}, items):
                    lo = mid
                else:
                    hi = mid - 1
            if lo:
                pkg[p] = pkg.get(p, 0) + lo
        if not pkg:  # cannot happen: the first item fits on its own
            break
        for p, q in pkg.items():
            todo[p] -= q
            if not todo[p]:
                del todo[p]
        cheaper = next((b for b in by_cost if can_hold(b, pkg, items)), box)
        packages.append(Package(cheaper, pkg))

    out = [p.as_dict(items) for p in packages]
    needed: dict[str, int] = {}
    for p in out:
        needed[p["box_name"]] = needed.get(p["box_name"], 0) + 1
    return {
        "packages": out,
        "problems": problems,
        "boxes_needed": needed,
        "weight_g": sum(p["weight_g"] for p in out),
        "cost": round(sum(p["cost"] for p in out), 2),
    }
