"""Compares two setup files value by value (notes ignored).

    python3 tools/compare_setup.py config/copperline.json config/copperline_generated.json
"""
import json, sys


def flat(d, path=""):
    out = {}
    for k, v in d.items():
        if k.startswith("_"):
            continue
        p = f"{path}.{k}" if path else k
        if isinstance(v, dict):
            out.update(flat(v, p))
        else:
            out[p] = v
    return out


a, b = (flat(json.load(open(f, encoding="utf-8"))) for f in sys.argv[1:3])
same = [k for k in a if k in b and a[k] == b[k]]
empty = [k for k in a if k in b and b[k] is None]
diff = [k for k in a if k in b and b[k] is not None and a[k] != b[k]]
missing = [k for k in a if k not in b]
print(f"{len(same)} same, {len(diff)} different, {len(empty)} left empty (brief doesn't say), {len(missing)} missing\n")
for title, keys, show in (("Different", diff, True), ("Left empty: not in the brief, so ours is a design choice", empty, False), ("Missing", missing, False)):
    if keys:
        print(title + ":")
        for k in keys:
            print(f"- {k}: ours {json.dumps(a[k], ensure_ascii=False)}" + (f" | generated {json.dumps(b[k], ensure_ascii=False)}" if show else ""))
        print()
