#!/usr/bin/env python3
"""Check a plugin's router against its router evals. No dependencies.

Usage: route_check.py <plugin-dir> [--cases evals/router/cases.json] [--json]
Reads the routing table in the router skill (skills/<plugin>/SKILL.md, the table under the heading "Routing table":
`| Order | Trigger phrases | Skill | Then |`, phrases separated by `;`, matched as whole words, first matching row wins; a phrase starting with `!` excludes the row when it appears),
routes every case prompt (a case with `file` is also checked against the expected skill's `Domain variants` table
`| Order | Trigger phrases | File |`, and every listed file needs to exist and have a case), and compares with the expected slug (`ask` = no row matches: the router asks its one closed
question). Exit 0 when every case routes as expected, 1 on a mismatch or a missing table, 2 on usage.
"""
import json, re, sys
from pathlib import Path

sys.dont_write_bytecode = True

def parse_table(text, heading="Routing table", raw=False):
    """[(order, [phrases], slug, [then slugs])] from the Routing table section (or another heading, e.g. "Module routes"); None when there is no such section.
    Slugs lose a `plugin:` prefix unless raw=True."""
    m = re.search(r"^#{2,4}[^\n]*" + re.escape(heading) + r"[^\n]*\n(.*?)(?=^#{1,4} |\Z)", text, re.M | re.S | re.I)
    if not m: return None
    rows = []
    for line in m.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not line.lstrip().startswith("|") or re.fullmatch(r"[-: ]+", cells[0]) or cells[0].lower() == "order": continue
        slugs = re.findall(r"`([^`]+)`", cells[2])
        if not slugs: continue
        then = re.findall(r"`([^`]+)`", cells[3]) if len(cells) > 3 else []
        rows.append((cells[0], [p.strip().lower().replace("’", "'") for p in cells[1].split(";") if p.strip()], slugs[0] if raw else slugs[0].split(":")[-1], then if raw else [s.split(":")[-1] for s in then]))
    return rows

def route(rows, prompt):
    """Slug the table picks for the prompt, or 'ask' when no row matches."""
    q = prompt.lower().replace("’", "'")
    has = lambda ph: re.search(r"(?<![\w])" + re.escape(ph) + r"(?![\w])", q)
    for _, phrases, slug, _ in rows:
        if any(has(ph[1:]) for ph in phrases if ph.startswith("!")): continue  # an exclusion phrase cancels the row
        if any(has(ph) for ph in phrases if not ph.startswith("!")): return slug
    return "ask"

def check(root, cases_path=None):
    """(problems, n_cases). Problems are strings."""
    root = Path(root)
    name = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["name"] if (root / ".claude-plugin" / "plugin.json").exists() else root.name
    router = root / "skills" / name / "SKILL.md"
    if not router.exists(): return [f"no router skill skills/{name}/SKILL.md"], 0
    skills = {d.name for d in (root / "skills").iterdir() if d.is_dir()} - {name}
    empty, variants = [], {}  # skill -> rows of its `Domain variants` table
    for s in sorted(skills | {name}):
        f = root / "skills" / s / "SKILL.md"
        v = parse_table(f.read_text(encoding="utf-8-sig"), "Domain variants", raw=True) if f.exists() else None
        if v: variants[s] = v
        elif v is not None: empty.append(f"skill {s}: Domain variants table has no usable rows")
    rows = parse_table(router.read_text(encoding="utf-8-sig"))
    single = not rows and not skills and name in variants  # one skill has nothing to route between
    if not rows and not single: return ["router has no Routing table (`| Order | Trigger phrases | Skill | Then |`)"], 0
    cp = Path(cases_path) if cases_path else root / "evals" / "router" / "cases.json"
    if not cp.exists(): return [f"no router cases at {cp}"], 0
    cases = json.loads(cp.read_text(encoding="utf-8-sig")).get("cases", [])
    bad = empty
    for c in cases:
        got = name if single else route(rows, c["prompt"])
        if got != c["expected"]: bad.append(f"'{c['prompt']}' routed to {got}, expected {c['expected']}")
        if "file" not in c: continue
        if c["expected"] not in variants: bad.append(f"'{c['prompt']}' names a file, but skill {c['expected']} has no Domain variants table"); continue
        picked = route(variants[c["expected"]], c["prompt"])
        if picked != c["file"]: bad.append(f"'{c['prompt']}' picked {picked}, expected {c['file']}")
    for s, v in variants.items():
        for f in sorted({row[2] for row in v}):
            if not (root / "skills" / s / f).is_file(): bad.append(f"skill {s}: listed file {f} does not exist")
            if not any(c["expected"] == s and c.get("file") == f for c in cases): bad.append(f"skill {s}: no router case for {f}")
    for s in sorted(skills):
        n = sum(1 for c in cases if c["expected"] == s)
        if n < 2: bad.append(f"skill {s} has {n} router case(s); at least 2 are required")
    if not single and not any(c["expected"] == "ask" for c in cases): bad.append("no ambiguous case (expected 'ask')")
    return bad, len(cases)

def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    cp = argv[argv.index("--cases") + 1] if "--cases" in argv else None
    if cp: args.remove(cp)
    if len(args) != 1: print(__doc__); return 2
    bad, n = check(args[0], cp)
    if "--json" in argv: print(json.dumps({"cases": n, "problems": bad}, indent=2))
    else:
        print(f"### Scratchpad: Router Check\n**Scope:** {args[0]}, {n} cases\n")
        print("| Result | Detail |\n|---|---|")
        if bad:
            for b in bad: print(f"| FAIL | {b} |")
        else: print(f"| PASS | all {n} prompts route to the expected skill |")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
