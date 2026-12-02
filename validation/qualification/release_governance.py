"""REL-GOV-01 (docs/v2.3/W1-DESIGN.md §5; CODE-AUDIT #1): a production publish waits for a human.

The control is a repository setting, not YAML: the `pypi` deployment environment that publish-controller.yml's
`publish` job targets must have exactly ONE Required reviewer, the owner's own account (REVIEWER: its type, id and
login, all pinned), who cannot approve their own run, no rule of a type this guard cannot judge, no administrator
bypass, and its deployments restricted to exactly one policy: branch BRANCH, the protected default branch the controller
runs from (owner ruling "TRUSTED PUBLISH BOUNDARY CORRECTION", 2026-12-01: a tag policy let any tag's own workflow
deploy). This guard reads that setting with GET requests only and fails closed: whatever it must check and cannot read
is a refusal. The controller's `verify` job runs it, and `publish` cannot start unless it passed
(tests/v23/test_v23_publish_controller.py pins the dependency):

    GITHUB_REPOSITORY=<owner>/<repo> GITHUB_TOKEN=<token> python3 -I validation/qualification/release_governance.py

Exit 0 only when `problems()` is empty. It FAILs truthfully until the owner configures `pypi`. The guard is detective,
at dispatch time; the pause itself is GitHub's. It never changes a setting and never approves or rejects a deployment.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

ENV = "pypi"
BRANCH = "master"     # the protected default branch: the only ref whose (reviewed) controller may deploy to `pypi`
API = "https://api.github.com"
#: E4: the ONE required reviewer, the repository owner's account, pinned by type, id AND login (measured 2026-12-02):
#: another user, a team, a second reviewer, or an account that kept only the login or only the id is not it
REVIEWER = {"type": "User", "id": 37945956, "login": "nghinh"}
#: the protection-rule types this guard can judge; a rule of any other type has an effect it cannot verify: refused
RULE_TYPES = ("required_reviewers", "wait_timer", "branch_policy")


def _identity(item) -> dict | None:
    """One `reviewers` item as REVIEWER spells it ({type, id, login}); None when it is not of that shape (an id that is
    not an integer, no `reviewer` object)."""
    who = item.get("reviewer") if isinstance(item, dict) else None
    if not isinstance(who, dict) or type(who.get("id")) is not int:
        return None
    return {"type": item.get("type"), "id": who["id"], "login": who.get("login")}


def problems(env: dict | None, policies: dict | None) -> list[str]:
    """[] iff `pypi` pauses for the owner, who is not the dispatcher, and deploys from BRANCH only: its protection rules
    are a list holding exactly one required_reviewers rule whose reviewers are exactly [REVIEWER] with
    prevent_self_review, and no rule of a type outside RULE_TYPES; can_admins_bypass false; deployments restricted to
    custom policies; and the policies (GET .../deployment-branch-policies, None = unreadable) exactly one: type branch,
    name BRANCH. prevent_self_review stays REQUIRED: whether the owner may approve a run the owner dispatched (OD-SELF)
    is the owner's open decision, not relaxed here."""
    if not isinstance(env, dict):
        return [f"environment {ENV} unreadable (fail closed)"]
    rules = env.get("protection_rules")
    if not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
        return [f"environment {ENV}: protection rules unreadable (fail closed)"]
    out = []
    other = sorted({repr(r.get("type")) for r in rules} - {repr(t) for t in RULE_TYPES})
    if other:
        out.append(f"protection rules of a type this guard cannot judge: {', '.join(other)} (fail closed)")
    review = [r for r in rules if r.get("type") == "required_reviewers"]
    named = [_identity(x) for r in review for x in (r.get("reviewers") or [])]
    if len(review) != 1 or named != [REVIEWER]:
        out.append(f"the required reviewer is not exactly the owner ({REVIEWER['type']} {REVIEWER['login']}, id "
                   f"{REVIEWER['id']}): {len(review)} required_reviewers rule(s) naming {len(named)} reviewer(s) of type "
                   f"{sorted({str((n or {}).get('type')) for n in named})}")
    if len(review) != 1 or review[0].get("prevent_self_review") is not True:
        out.append("prevent_self_review is off: the dispatcher can approve their own publication")
    if env.get("can_admins_bypass") is not False:
        out.append(f"can_admins_bypass is {env.get('can_admins_bypass')!r}, not false: an admin can skip the review")
    policy = env.get("deployment_branch_policy") or {}
    if (policy.get("protected_branches"), policy.get("custom_branch_policies")) != (False, True):
        out.append("deployments are not restricted to custom (selected branch) policies only")
    listed = policies.get("branch_policies") if isinstance(policies, dict) else None
    if not isinstance(listed, list):
        out.append("deployment policies unreadable (fail closed): the branch restriction cannot be read here")
    elif not listed:
        out.append("no deployment policy")
    else:
        bad = [p.get("name") if isinstance(p, dict) else p for p in listed
               if not isinstance(p, dict) or (p.get("type"), p.get("name")) != ("branch", BRANCH)]
        if bad or len(listed) != 1:
            out.append(f"deployment policies are not exactly branch {BRANCH}: {bad or [p.get('name') for p in listed]}")
        if policies.get("total_count") != len(listed):
            out.append(f"deployment policies listed {len(listed)} of {policies.get('total_count')} (fail closed)")
    return out


def report(env: dict | None, policies: dict | None) -> dict:
    found = problems(env, policies)
    env = env if isinstance(env, dict) else {}
    rules = [r for r in env.get("protection_rules") or [] if isinstance(r, dict) and r.get("type") == "required_reviewers"]
    listed = policies.get("branch_policies") if isinstance(policies, dict) else None
    return {"environment": ENV, "verdict": "FAIL" if found else "PASS", "problems": found,
            "reviewers": sum(len(r.get("reviewers") or []) for r in rules),   # a count: no identity in a public log
            "prevent_self_review": [r.get("prevent_self_review") for r in rules],
            "can_admins_bypass": env.get("can_admins_bypass"),
            "policies": [{"name": p.get("name"), "type": p.get("type")} for p in listed or [] if isinstance(p, dict)]}


def _get(url: str, token: str | None) -> dict | None:
    """One GET; None on any failure (the caller fails closed)."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers, method="GET"), timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"unreadable: {url}: {e}", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if repo.count("/") != 1:
        print("GITHUB_REPOSITORY=<owner>/<repo> is required", file=sys.stderr)
        return 2
    token = os.environ.get("GITHUB_TOKEN")
    base = f"{API}/repos/{repo}/environments/{ENV}"
    doc = report(_get(base, token), _get(f"{base}/deployment-branch-policies?per_page=100", token))
    print(json.dumps(doc, indent=1))
    print(f"REL-GOV-01 release governance: {doc['verdict']}")
    return 0 if doc["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
