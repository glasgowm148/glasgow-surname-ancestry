"""Sensitivity check for 'Five Glasgow Families in Ulster', 12 December 2026.

Uses only *informative partitions* from the public surname-project comparison.
No individual results, identifiers, repeat values or assumed pedigree are inputs.
L Lisnagaver, I John of Ohio, J James of Kilwaughter, K Robert of Kilwaughter,
M Robert (1749), W William (c.1655), T James J, H Henry (1774). See the study
ydna-and-newberry-2026-12-12.md for line definitions and non-genetic limits.

Add a leaf by subdividing every edge in turn. Removing the last leaf and
suppressing its degree-two neighbour uniquely reverses that operation.
For each informative partition, score both possible states at internal nodes
by dynamic programming. Missing tips cost zero in either state.
"""
from collections import Counter


def diagrams(names):
    if len(names) == 3:
        yield [(0, name) for name in names]
        return
    node = len(names) - 3
    for previous in diagrams(names[:-1]):
        for i, (a, b) in enumerate(previous):
            yield previous[:i] + previous[i + 1:] + [(a, node), (node, b), (node, names[-1])]


def bipartition(side, all_names):
    return min(("".join(sorted(s)) for s in (side, all_names - side)),
               key=lambda label: (len(label), label))


def score(edges, names):
    graph = {k: [] for k in names | set(range(len(names) - 2))}
    for a, b in edges:
        graph[a].append(b)
        graph[b].append(a)
    # Ordered repeats decompose into one binary character per repeat boundary.
    # At CDY the whole-marker model gives K its own singleton state. Pruning K
    # removes a constant one change. DYS576 gives two singleton states in the
    # whole-marker model. All other discarded columns also have constant cost.
    characters = (
        ("HJK", ""),   # DYS607 and ordered CDY
        ("HJ", "K"),   # whole-marker CDY (constant omitted)
        ("LW", ""),    # ordered DYS576
        ("LT", "IJ"),  # DYS714, above the shorter panels
    )
    splits = set()

    def visit(node, parent):
        if isinstance(node, str):
            return {node}, [
                (0, 0) if node in missing else
                (100, 0) if node in side else (0, 100)
                for side, missing in characters
            ]
        descendants = set()
        costs = [(0, 0)] * len(characters)
        for child in graph[node]:
            if child == parent:
                continue
            tips, pairs = visit(child, node)
            descendants.update(tips)
            costs = [
                (x + min(a, b + 1), y + min(b, a + 1))
                for (x, y), (a, b) in zip(costs, pairs)
            ]
        if parent is not None:
            splits.add(bipartition(descendants, names))
        return descendants, costs

    tips, costs = visit(0, None)  # arbitrary scoring node, not an ancestor
    assert tips == names and len(splits) == len(names) - 3
    return frozenset(splits), tuple(map(min, costs))


def evaluate(order):
    names = set(order)
    patterns = dict(score(edges, names) for edges in diagrams(order))
    assert len(patterns) == {7: 945, 8: 10395}[len(names)]
    print(order, len(patterns), "unique unrooted trees")
    for model in ("steps", "whole"):
        for omit in ("neither", "607", "CDY", "both"):
            totals = {}
            for parts, (a, b, c, d) in patterns.items():
                cost = d + (c if model == "steps" else 0)
                if omit not in ("607", "both"):
                    cost += a
                if omit not in ("CDY", "both"):
                    cost += a if model == "steps" else b
                totals[parts] = cost
            best = min(totals.values())
            winners = [p for p, cost in totals.items() if cost == best]
            common = sorted(set.intersection(*(set(p) for p in winners)))
            print(model, "omit", omit, len(winners), "tied. Shared sides", common)
            if omit == "neither":
                sides = ["IJKL", "IJKLT", "JKT", "JT", "LT", "IL", "LW"]
                if "H" in names:
                    sides.extend(["HJKT", "HIJKT", "HIJKLT", "HI", "HJK", "HIJK"])
                for side in sides:
                    key = bipartition(set(side), names)
                    costs = Counter(v - best for p, v in totals.items() if key in p)
                    print(" ", side, "among tied", costs[0], "extra changes", min(costs))


if __name__ == "__main__":
    evaluate("LIJKMWT")
    evaluate("LIJKMWTH")
