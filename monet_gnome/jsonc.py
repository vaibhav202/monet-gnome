"""Comment-preserving edits for JSONC settings files (Zed, VS Code, ...).

Settings editors such as VS Code and Zed read JSON with // and /* */ comments
and trailing commas.  These helpers parse that dialect for validation and
change individual top-level properties without reformatting the rest of the
file or dropping comments and unknown settings.
"""

from __future__ import annotations

import json
from typing import Any


def _tokens(text: str) -> list[tuple[str, int, int]]:
    tokens: list[tuple[str, int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if text.startswith("\ufeff", index):
            index += 1
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index + 2)
            index = length if newline < 0 else newline + 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("unterminated block comment")
            index = end + 2
            continue
        if char == '"':
            end = index + 1
            while end < length:
                if text[end] == "\\":
                    end += 2
                    continue
                if text[end] == '"':
                    end += 1
                    break
                end += 1
            else:
                raise ValueError("unterminated string")
            tokens.append(("string", index, end))
            index = end
            continue
        if char in "{}[]:,":
            tokens.append((char, index, index + 1))
            index += 1
            continue
        end = index
        while end < length and text[end] not in " \t\r\n{}[]:,\"":
            if text.startswith("//", end) or text.startswith("/*", end):
                break
            end += 1
        if end == index:
            raise ValueError(f"unexpected character {char!r}")
        tokens.append(("literal", index, end))
        index = end
    return tokens


def parse_jsonc(text: str) -> Any:
    """Parse JSON with comments and trailing commas (used for validation)."""
    tokens = _tokens(text)
    if not tokens:
        return None
    parts: list[str] = []
    for position, (kind, start, end) in enumerate(tokens):
        if kind == ",":
            following = position + 1
            if following < len(tokens) and tokens[following][0] in "}]":
                continue
        parts.append(text[start:end])
    return json.loads(" ".join(parts))


def _skip_value(tokens: list[tuple[str, int, int]], index: int) -> int:
    kind = tokens[index][0]
    if kind not in "{[":
        return index
    depth = 0
    while index < len(tokens):
        token_kind = tokens[index][0]
        if token_kind in "{[":
            depth += 1
        elif token_kind in "}]":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise ValueError("unterminated value")


def _find_property(
    text: str, tokens: list[tuple[str, int, int]], key: str
) -> tuple[int, int, int, int] | None:
    """Find a top-level property.

    Returns (key token index, value start, value end, value end token index).
    """
    depth = 0
    index = 0
    while index < len(tokens):
        kind, start, end = tokens[index]
        if kind in "{[":
            depth += 1
            index += 1
            continue
        if kind in "}]":
            depth -= 1
            index += 1
            continue
        if kind == "string" and depth == 1:
            if index + 1 < len(tokens) and tokens[index + 1][0] == ":":
                try:
                    name = json.loads(text[start:end])
                except json.JSONDecodeError:
                    name = None
                if name == key:
                    if index + 2 >= len(tokens):
                        raise ValueError(f"missing value for {key!r}")
                    value_index = index + 2
                    value_end_index = _skip_value(tokens, value_index)
                    return (
                        index,
                        tokens[value_index][1],
                        tokens[value_end_index][2],
                        value_end_index,
                    )
        index += 1
    return None


def _indentation(text: str, tokens: list[tuple[str, int, int]], root_close: int) -> str:
    """Pick a property indent matching the existing file (default two spaces)."""
    line_start = text.rfind("\n", 0, tokens[root_close][1]) + 1
    root_prefix = text[line_start : tokens[root_close][1]]
    root_indent = root_prefix if root_prefix.strip() == "" else ""
    for index, (kind, start, _end) in enumerate(tokens[:root_close]):
        if kind == "string" and index > 0:
            property_line_start = text.rfind("\n", 0, start) + 1
            prefix = text[property_line_start:start]
            if prefix.strip() == "" and len(prefix) > len(root_indent):
                return prefix
    return root_indent + "  "


def set_property(text: str, key: str, value: Any) -> str:
    """Set a top-level property, preserving comments and other formatting."""
    tokens = _tokens(text)
    serialized = json.dumps(value, ensure_ascii=False)
    if not tokens:
        return json.dumps({key: value}, indent=2, ensure_ascii=False) + "\n"
    if tokens[0][0] != "{":
        raise ValueError("top-level JSON value must be an object")
    property_tokens = _find_property(text, tokens, key)
    if property_tokens is not None:
        _, value_start, value_end, _ = property_tokens
        return text[:value_start] + serialized + text[value_end:]
    depth = 0
    root_close = None
    for index, (kind, _start, _end) in enumerate(tokens):
        if kind in "{[":
            depth += 1
        elif kind in "}]":
            if depth == 1 and kind == "}":
                root_close = index
                break
            depth -= 1
    if root_close is None:
        raise ValueError("unterminated top-level object")
    close_start = tokens[root_close][1]
    previous = tokens[root_close - 1][0] if root_close > 0 else "{"
    prefix = text[:close_start].rstrip()
    comma = "" if previous in ("{", ",") else ","
    indent = _indentation(text, tokens, root_close)
    insertion = f"{comma}\n{indent}{json.dumps(key)}: {serialized}\n"
    return prefix + insertion + text[close_start:]


def remove_property(text: str, key: str) -> tuple[str, bool]:
    """Remove a top-level property and its adjacent comma; report if found."""
    tokens = _tokens(text)
    if not tokens or tokens[0][0] != "{":
        return text, False
    property_tokens = _find_property(text, tokens, key)
    if property_tokens is None:
        return text, False
    key_index, _value_start, value_end, value_end_index = property_tokens
    key_start = tokens[key_index][1]
    following = value_end_index + 1
    if following < len(tokens) and tokens[following][0] == ",":
        property_end = tokens[following][2]
    else:
        property_end = value_end

    line_start = text.rfind("\n", 0, key_start) + 1
    line_end = text.find("\n", property_end)
    standalone = text[line_start:key_start].strip() == ""
    after = (
        text[property_end:]
        if line_end < 0
        else text[property_end:line_end]
    )
    if standalone and after.strip() == "":
        start = line_start
        end = line_end + 1 if line_end >= 0 else len(text)
    else:
        start = key_start
        end = property_end
    return text[:start] + text[end:], True


__all__ = ["parse_jsonc", "remove_property", "set_property"]
