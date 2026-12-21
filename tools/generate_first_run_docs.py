"""Regenerate only marked sections of the two Windows guides. No network or user data."""
import argparse
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- first-run:begin -->"
END = "<!-- first-run:end -->"


def guides(c, pages):
    yield "member", [
        f"## {c['join']} on Windows", c['group'], c['need'],
        f"### 1. {c['connect']}",
        f"Choose **{c['paste']}**. If needed, choose **{c['file']}** with a Desktop app JSON file or "
        f"**{c['manual']}** with both Client ID and Client secret. Never enter your Gmail password here.",
        c['safety'], "If you don’t have an invitation, choose **I don't have one** and copy this message.",
        "> " + c['request'],
        "Review the group name, Client ID and server. Compare all four blocks of the confirmation code with your admin. "
        "For an invitation with a server, only tick the following box after checking.", "> " + c['check'], c['why'],
        "### 2. Confirm your group server address", c['server'] + " means " + c['helper'],
        "Check the supplied address or enter it. **Check and continue** contacts that server. "
        "**Skip for now** saves only Google setup.", c['skip'],
        "### 3. Sign in to Gmail", c['permission'], "Read the terms and privacy policy. If you agree, tick the box and choose **Sign in with Google**.",
        c['warning'], c['steps'], c['errors']['partial'], c['first'],
        "One group per Windows profile. In **Settings → Group setup**, add a missing address, replace setup or leave before joining another group. "
        "Check your Outbox first. Leaving signs accounts out locally. Keep your original keys and revoke access separately at Google if needed.",
    ]
    admin = ["## Set up for my group on Windows", c['adminIntro'],
             "Open **Set up for my group**. Tick completed tasks as you go. Google labels and links may vary."]
    for n, chapter in enumerate(c['chapters'], 1):
        admin.append(f"### {n}. {chapter['title']}")
        if n == 5:
            admin.extend(["Choose **Test Google sign-in** with your own account.", c['publish'], c['limits']])
        for key, label, text in chapter['items']:
            admin.append(f"[{label}]({pages[key]}). {text}")
        if n == 3:
            admin.extend([c['permission'], "\n".join(f"- `{scope}`" for scope in c['scopes'])])
        if n == 4:
            admin.append(f"Choose **{c['file']}** in QuMail. Confirm the Client ID. {c['errors']['web']}")
    admin.extend(["### Set up your group server", *c['serverSteps'], "### " + c['share'],
                  "Choose **Share** or **Settings → Group setup → Invite your members**. "
                  "Enter an optional group name (up to 40 characters), then **Show invitation code** and **Copy invitation code**.",
                  c['safety'], c['why'], "Call each member to compare the confirmation code in four blocks. "
                  "Tell them which developer email to expect. Hide the code and clear clipboard history.",
                  "Without an invitation, share the Desktop file privately and give members the address separately. "
                  "In a trial, add each tester first. Send the [member guide](../member/README.md)."])
    yield "group-admin", admin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog = json.loads((ROOT / "QuMail/frontend/src/lib/firstRun.en.json").read_text(encoding="utf8"))
    module = ast.parse((ROOT / "QuMail/core/setup_bridge.py").read_text(encoding="utf8"))
    pages = next(ast.literal_eval(node.value) for node in module.body if isinstance(node, ast.Assign)
                 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "GOOGLE_PAGES")
    for folder, blocks in guides(catalog, pages):
        path = ROOT / "docs" / folder / "README.md"
        old = path.read_text(encoding="utf8")
        before, rest = old.split(START)
        _, after = rest.split(END)
        new = before + START + "\n\n" + "\n\n".join(blocks) + "\n\n" + END + after
        if old != new:
            if args.check:
                raise SystemExit(f"Regenerate the {folder} guide.")
            path.write_text(new, encoding="utf8")


if __name__ == "__main__":
    main()
