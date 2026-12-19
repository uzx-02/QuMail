"""Fail closed on scanner errors and advisories outside the reviewed dependency locks."""
import json
from pathlib import Path
import subprocess
import sys

APP = "QuMail_App/package-lock.json"
RUST = "QuMail/native/unified_crypto/Cargo.lock"
# See docs/security/SCAN_REPORT.md. Each exception expires on a version change.
EXCEPTIONS = {
    (APP, "css-what", "6.2.2"): {
        "GHSA-2xp8-p559-r942",  # Bundled icons do not parse sender CSS.
        "GHSA-4x64-245j-54h4",  # No incoming selectors serialized to styles.
        "GHSA-9j36-46c5-8qff",  # No sender-controlled selector trees.
    },
    (APP, "minimatch", "10.2.6"): {
        "GHSA-c859-jr93-m5j4",  # Expo fingerprints local project paths only.
        "GHSA-g3hv-75wg-m249",  # Build globs do not come from messages.
    },
    (RUST, "crypto-bigint", "0.5.5"): {
        "RUSTSEC-2026-0387",  # Generated secret keys use different curves.
    },
    (RUST, "rsa", "0.9.10"): {
        "RUSTSEC-2023-0071",  # The packet profile excludes RSA decryption.
        "GHSA-c38w-74pg-36hr",  # OSV alias for the same RSA report.
    },
}


def npm_findings(report, lock):
    packages = json.loads(Path(lock).read_text(encoding="utf-8"))["packages"]
    issues = report["vulnerabilities"]
    if report["metadata"]["vulnerabilities"]["total"] != len(issues):
        raise ValueError("Incomplete npm report")
    for name, issue in issues.items():
        if not issue["via"] or not issue["nodes"]:
            raise ValueError("Missing npm advisory details")
        for via in issue["via"]:
            if isinstance(via, str):
                # npm repeats an affected dependency under its parent packages.
                if via not in issues:
                    raise ValueError("Missing npm dependency")
                continue
            for node in issue["nodes"]:
                yield lock, name, packages[node]["version"], via["url"].split("/")[-1]


def findings(tool, report, lock):
    if tool == "npm":
        yield from npm_findings(report, lock)
    elif tool == "cargo":
        entries = report["vulnerabilities"]
        if entries["count"] != len(entries["list"]):
            raise ValueError("Incomplete Cargo report")
        for item in entries["list"]:
            pkg = item["package"]
            yield lock, pkg["name"], pkg["version"], item["advisory"]["id"]
    else:
        for result in report["results"]:
            source = Path(result["source"]["path"]).resolve().relative_to(Path.cwd())
            for item in result["packages"]:
                pkg = item["package"]
                for vuln in item["vulnerabilities"]:
                    yield source.as_posix(), pkg["name"], pkg["version"], vuln["id"]


def check(tool, args):
    run = subprocess.run(args, stdout=subprocess.PIPE)
    if run.returncode not in (0, 1):
        raise SystemExit(run.returncode)
    report = json.loads(run.stdout)
    if report.get("error") or report.get("errors"):
        raise ValueError("Scanner returned errors")
    lock = None
    if tool == "npm":
        lock = args[args.index("--prefix") + 1] + "/package-lock.json"
    elif tool == "cargo":
        lock = args[args.index("--file") + 1]
    rows = list(findings(tool, report, lock))
    if run.returncode and not rows:
        raise ValueError("Scanner failed without advisory details")
    blocked = False
    for path, name, version, advisory in rows:
        known = advisory in EXCEPTIONS.get((path, name, version), ())
        print("Reviewed" if known else "BLOCKED", path, name, version, advisory)
        blocked |= not known
    return int(blocked)


if __name__ == "__main__":
    sys.exit(check(sys.argv[1], sys.argv[2:]))
