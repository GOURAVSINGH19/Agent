from pathlib import Path

POLICY_FOLDER = Path(__file__).with_name("stores")


def split_policy(text: str) -> list[tuple[str, str]]:
    """Return a (heading, content) pair for each `## ` part of a policy file."""
    parts = []
    for part in ("\n" + text).split("\n## ")[1:]:
        heading, _, content = part.partition("\n")
        parts.append((heading.strip(), content.strip()))
    return parts
