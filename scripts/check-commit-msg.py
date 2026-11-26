#!/usr/bin/env python3
"""commit-msg-Hook: prüft das Format <gitmoji> <type>(<scope>): <Betreff>.

Erlaubt sind nur die Emoji/Typ-Paare aus CLAUDE.md ("Commit-Nachrichten") - die, die in den
anderen Repos tatsächlich verwendet werden. KI-Attribution ist überall in der Nachricht verboten.

Beispiele:
    ✨ feat(group): Layout pro Buch berücksichtigen
    📝 docs: README ergänzen

Aufruf durch pre-commit mit dem Pfad zur Commit-Nachricht als Argument.
"""

import re
import sys

# Vergleich ohne Variation Selector U+FE0F, damit "♻" und "♻️" gleich behandelt werden.
ALLOWED_PAIRS = {
    ("✨", "feat"),
    ("🐛", "fix"),
    ("📝", "docs"),
    ("🔧", "chore"),
    ("⬆", "chore"),
    ("♻", "refactor"),
    ("✅", "test"),
    ("💄", "style"),
    ("🔒", "fix"),
    ("🔥", "chore"),
    ("🗑", "chore"),
    ("🚚", "chore"),
    ("🙈", "chore"),
    ("⚡", "perf"),
    ("👷", "ci"),
}

MAX_HEADER_LENGTH = 72

# Von Git erzeugte Nachrichten, die nicht geprüft werden.
GIT_GENERATED = re.compile(r"^(Merge |Revert \"|fixup! |squash! |amend! )")

HEADER = re.compile(
    r"^(?P<emoji>\S+) "
    r"(?P<type>[a-z]+)"
    r"(?:\((?P<scope>[^)]*)\))?"
    r"(?P<breaking>!)?"
    r": (?P<subject>.*)$"
)

SCOPE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

AI_ATTRIBUTION = re.compile(
    r"co-authored-by:\s*claude|claude-session:|claude\.ai/code|generated with \[?claude", re.IGNORECASE
)

EXAMPLE = "✨ feat(group): Layout pro Buch berücksichtigen"


def message_lines(text: str) -> list[str]:
    """Commit-Nachricht ohne Kommentarzeilen und ohne alles unterhalb der Scissors-Linie."""
    lines = []
    for line in text.splitlines():
        if line.startswith("# ------------------------ >8 ------------------------"):
            break
        if line.startswith("#"):
            continue
        lines.append(line.rstrip())
    while lines and not lines[0]:
        lines.pop(0)
    return lines


def _allowed() -> str:
    return ", ".join(f"{emoji} {type_}" for emoji, type_ in sorted(ALLOWED_PAIRS, key=lambda p: p[1]))


def check(text: str) -> list[str]:
    lines = message_lines(text)
    if not lines:
        return ["Die Commit-Nachricht ist leer."]

    errors = []
    if any(AI_ATTRIBUTION.search(line) for line in lines):
        errors.append("Keine KI/Claude-Attribution (Co-Authored-By, Claude-Session, claude.ai-Link).")

    header = lines[0]
    if GIT_GENERATED.match(header):
        return errors

    match = HEADER.match(header)
    if not match:
        return errors + [f"Erste Zeile hat nicht das Format '<gitmoji> <type>(<scope>): <Betreff>', z. B. '{EXAMPLE}'."]

    pair = (match["emoji"].replace("️", ""), match["type"])
    if pair not in ALLOWED_PAIRS:
        errors.append(f"'{match['emoji']} {match['type']}' ist nicht erlaubt. Erlaubt: {_allowed()}.")
    if match["scope"] is not None and not SCOPE.match(match["scope"]):
        errors.append(f"Scope '{match['scope']}' muss aus Kleinbuchstaben, Ziffern und '-' bestehen.")

    subject = match["subject"]
    if not subject.strip():
        errors.append("Der Betreff fehlt.")
    elif subject != subject.strip():
        errors.append("Der Betreff darf nicht mit Leerzeichen beginnen oder enden.")
    elif subject.endswith("."):
        errors.append("Der Betreff endet nicht mit einem Punkt.")

    if len(header) > MAX_HEADER_LENGTH:
        errors.append(f"Die erste Zeile ist {len(header)} Zeichen lang (maximal {MAX_HEADER_LENGTH}).")
    if len(lines) > 1 and lines[1]:
        errors.append("Zwischen erster Zeile und Body muss eine Leerzeile stehen.")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Aufruf: check-commit-msg.py <Datei mit Commit-Nachricht>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        errors = check(f.read())
    if errors:
        print("Commit-Nachricht entspricht nicht den Regeln (siehe CLAUDE.md):", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
