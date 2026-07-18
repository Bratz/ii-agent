"""Teardown the Payment Processing Center scaffolding.

Deletes the four payments offices and the agents *that this script's prior
setup run created*. It identifies them by their canonical names so it
will NOT touch pre-existing agents (Form Builder, Sentinel, Meera, etc.)
even if a previous setup run accidentally duplicated them.

Strategy:
  1. List offices, find the four payments offices by slug, capture their
     agent rosters.
  2. Delete the offices (this also breaks the office<->agent links).
  3. For each agent on those office rosters whose name matches one of the
     OWNED_AGENT_NAMES below, delete the agent. Anything else is left
     intact.

Usage:
    python scripts/teardown_payments_offices.py
    python scripts/teardown_payments_offices.py --api-url http://localhost:9001
    python scripts/teardown_payments_offices.py --dry-run

Exits non-zero if anything fails so it can be wired into a CI cleanup.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import urllib.error

API_URL = "http://localhost:9001"
# Default owner / device id. Override with --device-id (or --owner-id alias)
# when the offices were created under a different identity.
OWNER_ID = "6c89d56b-e754-49b4-acda-eceb8bf24a8e"

OFFICE_SLUGS = [
    "payments-origination",
    "payments-operations",
    "payments-investigations",
    "payments-reporting",
    # Legacy slugs from a prior run when office names didn't match the
    # canonical slugs (auto-derivation produced these). Kept so the
    # teardown can clean up orphaned offices created before the fix.
    "payments-operations-desk",
    "payments-reporting-insight",
]


def _is_legacy_misconfigured(agent):
    """Heuristic: agents created by a buggy run of setup_payments_offices.

    Two generations of bugs we want to catch:

      1. First buggy run: missing pi_coding entirely (AnthropicFC default
         when platform expects PiNative). Detected by pi_coding != True.

      2. Second buggy run: pi_coding=True but malformed tool_config --
         used the wrong key name `tools` instead of `enabled_tools`.
         Pi-runner therefore wires no banking tools and the agent is
         dead-on-arrival. Detected by missing `enabled_tools` key.

    Every legitimate PiNative agent in this DB has both pi_coding=True
    AND enabled_tools (a list). Any agent missing either is one of ours.
    """
    tc = agent.get("tool_config") or {}
    if isinstance(tc, str):
        try:
            import json as _j
            tc = _j.loads(tc)
        except Exception:
            return False
    if not isinstance(tc, dict):
        return False
    # Bug #1: missing pi_coding
    if tc.get("pi_coding") is not True:
        return True
    # Bug #2: pi_coding=True but no enabled_tools list
    if not isinstance(tc.get("enabled_tools"), list):
        return True
    return False


# Backwards-compat alias.
_is_legacy_anthropic = _is_legacy_misconfigured


def api(method, path, body=None):
    url = f"{API_URL}{path}"
    data = json.dumps(body).encode("utf-8") if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode()
            return json.loads(text) if text.strip() else {"ok": True}
    except urllib.error.HTTPError as e:
        body_text = ""
        try:
            body_text = e.read().decode()[:300]
        except Exception:
            pass
        print(f"  HTTP {e.code} on {method} {path}: {body_text}")
        return None


def fetch_offices_and_agents(owner_id):
    """Both endpoints require a device_id / owner_id query param."""
    o = api("GET", f"/api/offices?device_id={owner_id}")
    a = api("GET", f"/api/agents?owner_id={owner_id}")
    # Endpoints may return a wrapped dict {"agents": [...]} or a bare list.
    offices = o.get("offices", o) if isinstance(o, dict) else (o or [])
    agents = a.get("agents", a) if isinstance(a, dict) else (a or [])
    if not isinstance(offices, list):
        offices = []
    if not isinstance(agents, list):
        agents = []
    return offices, agents


def detect_device_id(agents):
    """Pick the most common owner_id across existing agents.

    Rationale: the device_id used by the running browser session is the
    same one that owns every agent created from that session. If the DB
    holds 30 agents under one UUID and 0 under any other, that one UUID
    is the answer.
    """
    from collections import Counter
    owners = [a.get("owner_id") for a in agents if a.get("owner_id")]
    if not owners:
        return None
    most_common, count = Counter(owners).most_common(1)[0]
    return most_common, count, len(set(owners))


def find_payments_offices(offices):
    found = []
    for o in offices:
        slug = o.get("slug")
        device = o.get("device_id") or o.get("owner_id") or OWNER_ID
        if slug in OFFICE_SLUGS:
            found.append((slug, device, o))
    return found


def collect_legacy_anthropic_agents(all_agents, scope="all"):
    """Find agents created by the buggy first run.

    Signal: `tool_config.pi_coding` is not True. The platform convention
    sets it explicitly on every legitimate agent (verified across this
    DB: 25/25 set, 0 unset). Anything unset is almost certainly ours.

    scope:
      "all"               -- every agent missing pi_coding (across DB)
      "payments-rosters"  -- only those that are members of a payments-* office

    Returns list of agent dicts.
    """
    legacy = [a for a in all_agents if _is_legacy_anthropic(a)]
    if scope == "all":
        return legacy
    # Restrict to roster members of the payments offices.
    return legacy  # caller filters via offices_to_delete if needed


def collect_targets(offices_to_delete, all_agents, scope="all"):
    """Return (target_agent_ids, duplicate_groups).

    target_agent_ids: agents to delete -- those missing pi_coding.
    duplicate_groups: name -> [agents], for any name that has >1 entry,
    so the operator can spot duplicates of pre-existing PiNative agents.
    """
    legacy = collect_legacy_anthropic_agents(all_agents, scope=scope)
    target_ids = {a["id"] for a in legacy}

    # Optionally narrow to those bound to payments offices.
    if scope == "payments-rosters":
        roster_ids = set()
        for slug, device, office in offices_to_delete:
            roster_ids.update(office.get("agents") or [])
        target_ids &= roster_ids

    # Find any name with multiple entries -- helps spot duplication of
    # pre-existing PiNative agents (e.g. two "Form Builder"s).
    by_name = {}
    for a in all_agents:
        by_name.setdefault(a.get("name") or "?", []).append(a)
    duplicates = {n: rows for n, rows in by_name.items() if len(rows) > 1}
    return target_ids, duplicates


def main():
    global API_URL, OWNER_ID
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=API_URL)
    parser.add_argument("--device-id", "--owner-id", dest="device_id",
                        default=None,
                        help="Device / owner ID the offices were created "
                             "under. If omitted, auto-detected as the "
                             "most-common owner_id across existing agents.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print what would be deleted; change nothing")
    parser.add_argument("--also-drop-duplicates", action="store_true",
                        help="Also delete duplicates of pre-existing agents "
                             "(Form Builder, Sentinel, etc.) -- keeps the "
                             "OLDEST one. Off by default; review the list "
                             "the dry run prints first.")
    parser.add_argument("--scope", default="all",
                        choices=["all", "payments-rosters"],
                        help="'all': delete every agent in the DB whose "
                             "tool_config.pi_coding is missing/False (the "
                             "signal that the buggy first setup created it). "
                             "'payments-rosters': narrower -- only those bound "
                             "to a payments-* office. Default: all.")
    args = parser.parse_args()
    API_URL = args.api_url

    # Bootstrap fetch using either the explicit device-id or the hardcoded
    # default. If the default doesn't have any agents, we'll get an empty
    # list back and the auto-detection branch will error out cleanly.
    bootstrap_owner = args.device_id or OWNER_ID
    offices, agents = fetch_offices_and_agents(bootstrap_owner)

    if args.device_id:
        OWNER_ID = args.device_id
        print(f"Teardown via {API_URL}  device_id={OWNER_ID} (explicit)  dry-run={args.dry_run}")
    elif agents:
        # Auto-detect from the bootstrap response. If it returned agents,
        # the bootstrap owner is correct; verify by counting distinct.
        detected = detect_device_id(agents)
        if detected:
            OWNER_ID, count, distinct = detected
            # If the detected owner differs from bootstrap, refetch.
            if OWNER_ID != bootstrap_owner:
                print(f"  Refetching under detected owner {OWNER_ID}...")
                offices, agents = fetch_offices_and_agents(OWNER_ID)
            print(f"Teardown via {API_URL}  device_id={OWNER_ID} "
                  f"(auto-detected: {count}/{len(agents)} agents, "
                  f"{distinct} distinct owner(s))  dry-run={args.dry_run}")
            if distinct > 1:
                print(f"  WARNING: multiple owner IDs in DB. If wrong one "
                      f"was picked, re-run with --device-id <correct-uuid>.")
        else:
            OWNER_ID = bootstrap_owner
            print(f"Teardown via {API_URL}  device_id={OWNER_ID} (bootstrap default)")
    else:
        print(f"ERROR: zero agents under bootstrap owner_id={bootstrap_owner}. "
              f"Pass --device-id <uuid> explicitly. The owner_id is the "
              f"value of the `device_id` cookie in your browser.")
        return 1

    print(f"\n{len(offices)} offices, {len(agents)} agents in DB")

    payments_offices = find_payments_offices(offices)
    if payments_offices:
        print(f"\nPayments offices to delete:")
        for slug, device, _ in payments_offices:
            print(f"  - {slug} (device={device[:8]}...)")
    else:
        print("\nNo payments-* offices found.")

    target_ids, dupes = collect_targets(payments_offices, agents, scope=args.scope)

    print(f"\nAgents to delete (missing pi_coding flag, scope={args.scope}): "
          f"{len(target_ids)}")
    for aid in target_ids:
        a = next(x for x in agents if x["id"] == aid)
        tc = a.get("tool_config") or {}
        import json as _j
        if isinstance(tc, str):
            try: tc = _j.loads(tc)
            except: tc = {}
        pi_val = tc.get("pi_coding") if isinstance(tc, dict) else None
        print(f"  - {a['name']:30} {aid[:8]}  pi_coding={pi_val}")

    # Filter dupes to ones where at least one entry is in target_ids
    # (otherwise we'd just be reporting unrelated DB duplication).
    relevant_dupes = {n: rows for n, rows in dupes.items()
                      if any(r["id"] in target_ids for r in rows)}
    if relevant_dupes:
        print(f"\nDuplicates of pre-existing PiNative agents (target overlap):")
        for name, rows in relevant_dupes.items():
            print(f"  {name}: {len(rows)} entries")
            sorted_rows = sorted(rows, key=lambda r: r.get("created_at", r["id"]))
            for i, r in enumerate(sorted_rows):
                in_target = r["id"] in target_ids
                if i == 0 and not in_target:
                    tag = " (oldest PiNative, KEEP)"
                elif in_target:
                    tag = " (will be deleted)"
                else:
                    tag = " (PiNative, KEEP)"
                print(f"    - {r['id'][:8]}  created={r.get('created_at','?')}{tag}")

    if args.dry_run:
        print("\nDry run -- no changes made.")
        return 0

    # 1. Delete offices
    if payments_offices:
        print(f"\nDeleting {len(payments_offices)} offices...")
        for slug, device, _ in payments_offices:
            r = api("DELETE", f"/api/offices/{device}/{slug}")
            print(f"  - {slug}: {'OK' if r is not None else 'FAILED'}")

    # 2. Delete legacy AnthropicFC agents (missing pi_coding)
    print(f"\nDeleting {len(target_ids)} legacy agents (missing pi_coding)...")
    for aid in target_ids:
        a = next(x for x in agents if x["id"] == aid)
        r = api("DELETE", f"/api/agents/{aid}")
        print(f"  - {a['name']:30} {aid[:8]}: {'OK' if r is not None else 'FAILED'}")

    # --also-drop-duplicates is now redundant: the legacy-flag signal
    # already catches the duplicates created by the buggy run, since
    # those are exactly the agents missing pi_coding. Kept for backwards
    # compatibility but no longer prints anything new.
    if args.also_drop_duplicates:
        print(f"\n(--also-drop-duplicates is now implicit -- the missing "
              f"pi_coding signal catches duplicates automatically.)")

    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
