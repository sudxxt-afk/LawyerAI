# -*- coding: utf-8 -*-
"""Generate one JSON file per template into research/templates/ and validate."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gen_part1
import gen_part2
import gen_part3

OUT = gen_part1.OUT
ALLOWED_TYPES = {"text", "date", "sum", "inn", "email", "phone", "textarea", "select", "checkbox"}

all_templates = gen_part1.TEMPLATES + gen_part2.TEMPLATES + gen_part3.TEMPLATES

slugs = [t["slug"] for t in all_templates]
assert len(slugs) == len(set(slugs)), "duplicate slugs: %s" % [s for s in slugs if slugs.count(s) > 1]

BASE14 = {"services", "contractor", "supply", "sale", "rent-premises", "rent-equipment",
          "nda", "agency", "loan-org", "employment", "gph", "rent-flat",
          "loan-individual", "claim-seller"}
assert not (set(slugs) & BASE14), "collision with base slugs: %s" % (set(slugs) & BASE14)

problems = []
for t in all_templates:
    for k in ("slug", "title", "category", "version", "legal_basis", "fields", "clauses"):
        if k not in t:
            problems.append("%s: missing key %s" % (t.get("slug"), k))
    keys = [f["key"] for f in t["fields"]]
    assert len(keys) == len(set(keys)), "%s: duplicate field keys" % t["slug"]
    for f in t["fields"]:
        if f["type"] not in ALLOWED_TYPES:
            problems.append("%s: bad field type %r for %s" % (t["slug"], f["type"], f["key"]))
        for rk in ("key", "label", "type", "required"):
            if rk not in f:
                problems.append("%s: field %s missing %s" % (t["slug"], f.get("key"), rk))
    cids = [c["id"] for c in t["clauses"]]
    assert len(cids) == len(set(cids)), "%s: duplicate clause ids" % t["slug"]
    for c in t["clauses"]:
        if "id" not in c or "title" not in c or "text" not in c or not c["text"].strip():
            problems.append("%s: bad clause %s" % (t["slug"], c.get("id")))
        # every {variable} in clause text must be a declared field key
        for var in re.findall(r"\{([a-z0-9_]+)\}", c["text"]):
            if var not in keys:
                problems.append("%s: clause %s uses undeclared variable {%s}" % (t["slug"], c["id"], var))
    for b in t["legal_basis"]:
        if "act" not in b or "article" not in b or not str(b["article"]).strip():
            problems.append("%s: bad legal_basis entry %r" % (t["slug"], b))
    if len(t["fields"]) < 5:
        problems.append("%s: too few fields (%d)" % (t["slug"], len(t["fields"])))
    if len(t["clauses"]) < 5:
        problems.append("%s: too few clauses (%d)" % (t["slug"], len(t["clauses"])))

if problems:
    print("PROBLEMS (%d):" % len(problems))
    for p in problems:
        print(" -", p)
    sys.exit(1)

os.makedirs(OUT, exist_ok=True)
for t in all_templates:
    path = os.path.join(OUT, t["slug"] + ".json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(t, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

# re-validate every file with json.tool semantics (parse + round-trip)
for t in all_templates:
    path = os.path.join(OUT, t["slug"] + ".json")
    with open(path, encoding="utf-8") as fh:
        json.load(fh)

from collections import Counter
print("OK: %d templates written to %s" % (len(all_templates), OUT))
print("by category:", dict(Counter(t["category"] for t in all_templates)))
print("total fields:", sum(len(t["fields"]) for t in all_templates),
      "| total clauses:", sum(len(t["clauses"]) for t in all_templates))
