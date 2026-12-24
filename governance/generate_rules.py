#!/usr/bin/env python3
"""dbt manifest (which column carries which tag) + policies.yml (what a tag means)
   -> build/rules.json    access rules of Trino (file-based access control)
   -> build/groups.txt    who is in which group
   -> build/context.json  descriptions and business context for the MCP server

Trino applies the FIRST rule that matches and never combines two. So there is one group per
COMBINATION of roles that a user really has, and the policies are combined here, with AND.
Any doubt is an error: no file is written, and Trino keeps the previous rules.
"""
import json
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG, OWNER = "lake", "dbt"
STAGING = "_staging"          # a schema with this suffix is never published


def load():
    with open(os.path.join(ROOT, "governance", "policies.yml"), encoding="utf-8") as f:
        gov = yaml.safe_load(f)
    with open(os.path.join(ROOT, "dbt", "target", "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    models = {k: n for k, n in manifest["nodes"].items()
              if n["resource_type"] == "model"}
    return gov, {k: m for k, m in models.items() if not m["schema"].endswith(STAGING)}, models


def tags_of(item):
    return set(item.get("tags") or []) | set((item.get("config") or {}).get("tags") or [])


def columns_with(model, tag):
    return [c["name"] for c in model["columns"].values() if tag in tags_of(c)]


def published_above(model, models, everything):
    """The published views a model reads, directly or through unpublished models."""
    for parent in model["depends_on"]["nodes"]:
        if parent in models:
            yield models[parent]
        elif parent in everything:
            yield from published_above(everything[parent], models, everything)


def check(gov, models, everything):
    """A tag upstream does not protect the views above it, so it has to be declared
    again on each: a missing declaration must stop the build."""
    errors = []
    known = set(gov["tags"])
    for m in models.values():
        if not m["config"]["contract"]["enforced"]:
            errors.append(f"{m['name']}: no enforced contract, an undeclared column would not be hidden")
        used = tags_of(m).union(*[tags_of(c) for c in m["columns"].values()])
        for tag in sorted(t for t in used - known if t.startswith(("class_", "scope_"))):
            errors.append(f"{m['name']}: unknown tag {tag}")
        for parent in published_above(m, models, everything):
            for c in parent["columns"].values():
                mine = m["columns"].get(c["name"])
                missing = (tags_of(c) & known) - (tags_of(mine) if mine else set())
                if mine and missing:
                    errors.append(f"{m['name']}.{c['name']}: {', '.join(sorted(missing))} is on "
                                  f"{parent['name']}.{c['name']} but not here")
    for name, p in gov["policies"].items():
        for tag in {p.get("mask"), p.get("deny"), p.get("filter_on"),
                    *re.findall(r"{(\w+)}", p.get("clear_when", "") + p.get("keep_when", ""))} - {None}:
            if tag not in known:
                errors.append(f"policy {name}: unknown tag {tag}")
        for role in p.get("roles", []) + p.get("except", []):
            if role not in gov["roles"]:
                errors.append(f"policy {name}: unknown role {role}")
        if ("roles" in p) == ("except" in p):
            errors.append(f"policy {name}: exactly one of `roles` and `except`")
    for user, roles in gov["users"].items():
        errors += [f"user {user}: unknown role {r}" for r in roles if r not in gov["roles"]]
    return errors


def applies(policy, roles):
    return bool(roles & set(policy["roles"])) if "roles" in policy else not roles & set(policy["except"])


def fill(condition, model, policy):
    """{scope_x} -> the column that carries the tag. None, or two, is an error."""
    def one(match):
        found = columns_with(model, match[1])
        if len(found) != 1:
            raise SystemExit(f"{model['name']}: policy {policy} needs exactly one column tagged "
                             f"{match[1]}, found {found or 'none'}")
        return found[0]
    return re.sub(r"{(\w+)}", one, condition)


def rule(gov, model, roles):
    """The rule of one view for one combination of roles."""
    target = {"catalog": CATALOG, "schema": model["schema"], "table": re.escape(model["alias"])}
    policies = [(n, p) for n, p in gov["policies"].items() if applies(p, roles)]
    if (not any(model["schema"] in gov["roles"][r]["schemas"] for r in roles)
            or any(p.get("deny") in tags_of(model) for _, p in policies)):
        return {**target, "privileges": []}
    result, masks, filters = {**target, "privileges": ["SELECT"]}, {}, []
    for name, p in policies:
        if "mask" in p:
            for column in columns_with(model, p["mask"]):
                masks.setdefault(column, []).append(fill(p.get("clear_when", "false"), model, name))
        if "filter_on" in p and columns_with(model, p["filter_on"]):
            filters.append(fill(p["keep_when"], model, name))
    as_owner = {"user": OWNER}   # the mapping tables are read with the owner's rights, not the caller's
    if filters:
        result["filter"] = " AND ".join(f"({f})" for f in filters)
        result["filter_environment"] = as_owner
    if masks:
        result["columns"] = [
            {"name": column, "mask": f"CASE WHEN {' AND '.join(f'({c})' for c in conditions)} THEN {column} END",
             "mask_environment": as_owner} for column, conditions in masks.items()]
    return result


def group(roles):
    return "roles_" + "__".join(sorted(roles))


def rules(gov, models):
    combinations = {group(r): set(r) for r in gov["users"].values()}
    everything = ["SELECT", "INSERT", "DELETE", "UPDATE", "OWNERSHIP", "GRANT_SELECT"]
    return {
        "catalogs": [{"user": OWNER, "allow": "all"},
                     {"group": "roles_.*", "catalog": f"({CATALOG}|system)", "allow": "read-only"}],
        "schemas": [{"user": OWNER, "owner": True}, {"owner": False}],
        "tables": [{"user": OWNER, "privileges": everything}]
        # the metadata tables the MCP server reads; Trino filters their rows per user
        + [{"group": "roles_.*", "catalog": "system", "schema": "(jdbc|metadata)",
            "table": "(columns|tables|schemas|catalogs|table_comments)", "privileges": ["SELECT"]}]
        + [{"group": g, **rule(gov, m, r)} for g, r in sorted(combinations.items())
           for m in sorted(models.values(), key=lambda m: (m["schema"], m["name"]))]
        + [{"privileges": []}],
        # nobody reads the SQL of somebody else, and no table function (they bypass the rules)
        "queries": [{"user": OWNER, "allow": ["execute", "kill", "view"]}, {"allow": ["execute"]}],
        "functions": [{"user": OWNER, "privileges": ["EXECUTE", "GRANT_EXECUTE", "OWNERSHIP"]}, {"privileges": []}],
        "impersonation": [{"original_user": ".*", "new_user": ".*", "allow": False}],
    }


def context(models):
    tables = []
    for m in models.values():
        extra = ((m.get("config") or {}).get("meta") or {}).get("ai_context") or {}
        tables.append({"catalog": CATALOG, "schema": m["schema"], "table": m["alias"],
                       "description": m["description"],
                       "properties": {k: {"value": v, "set": "ai_context"} for k, v in extra.items()},
                       "columns": {c["name"]: {"description": c["description"]} for c in m["columns"].values()}})
    return {"version": 1, "catalogs": [CATALOG], "tables": tables, "terms": {}}


def main():
    gov, models, everything = load()
    errors = check(gov, models, everything)
    if errors:
        sys.exit("No rule written:\n  - " + "\n  - ".join(errors))
    groups = {}
    for user, roles in gov["users"].items():
        groups.setdefault(group(roles), []).append(user)
    out = {"rules.json": json.dumps(rules(gov, models), indent=1),
           "groups.txt": "".join(f"{g}:{','.join(u)}\n" for g, u in groups.items()),
           "context.json": json.dumps(context(models), indent=1)}
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    for name, text in out.items():
        path = os.path.join(ROOT, "build", name)
        with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
        os.replace(path + ".part", path)      # Trino re-reads the file: never let it see half of it
    print(f"{len(models)} views, {len(groups)} combinations of roles -> build/rules.json")


if __name__ == "__main__":
    main()
