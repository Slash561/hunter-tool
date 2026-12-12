"""Minimal parser for Valve's KeyValues text format (.vdf / .acf).

Steam uses it for library folders, app manifests and launch options, among other things.
"""

from __future__ import annotations

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def _tokenize_spans(text: str):
    """Yields (token, start, end). A token is "{", "}" or ("str", value)."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == "/" and text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end + 1
        elif c in "{}":
            yield c, i, i + 1
            i += 1
        elif c == '"':
            start = i
            i += 1
            buf = []
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    buf.append(_ESCAPES.get(text[i + 1], text[i + 1]))
                    i += 2
                else:
                    buf.append(text[i])
                    i += 1
            i += 1  # closing "
            yield ("str", "".join(buf)), start, i
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in '{}"':
                i += 1
            yield ("str", text[start:i]), start, i


def _tokenize(text: str):
    for tok, _, _ in _tokenize_spans(text):
        yield tok


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_value(text: str, path: list[str], key: str, value: str) -> str:
    """Sets a value in VDF text and leaves the rest of the file unchanged, character for character.

    path: keys of the nested blocks down to the block that holds the value.
    Case does not matter. If the key is missing in the block, it is inserted at the start.
    """
    want = [p.lower() for p in path]
    stack: list[str] = []  # keys of the blocks that are currently open
    key_tok = None  # last key read (text, start)
    block_open = None  # position of the { of the target block
    for tok, start, end in _tokenize_spans(text):
        if tok == "{":
            stack.append(key_tok[0].lower() if key_tok else "")
            if stack == want:
                block_open = end
            key_tok = None
        elif tok == "}":
            if stack == want:
                break  # end of the target block, key not found
            if stack:
                stack.pop()
            key_tok = None
        elif key_tok is None:
            key_tok = (tok[1], start)
        else:
            if stack == want and key_tok[0].lower() == key.lower():
                return text[:start] + quote(value) + text[end:]
            key_tok = None
    if block_open is None:
        raise KeyError("/".join(path))
    # take the indentation of the line with the {, one level deeper
    line_start = text.rfind("\n", 0, block_open) + 1
    indent = text[line_start:block_open - 1].replace(" ", "") + "\t"
    newline = "\r\n" if "\r\n" in text else "\n"
    return text[:block_open] + f"{newline}{indent}{quote(key)}\t\t{quote(value)}" + text[block_open:]


def parse(text: str) -> dict:
    """Turns VDF text into nested dicts. Duplicate keys: the last one wins."""
    root: dict = {}
    stack = [root]
    key = None
    for tok in _tokenize(text):
        if tok == "{":
            child: dict = {}
            stack[-1][key if key is not None else ""] = child
            stack.append(child)
            key = None
        elif tok == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        else:
            value = tok[1]
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
    return root


def get_ci(d: dict, *path: str):
    """Reads a nested value; the case of the keys does not matter."""
    cur = d
    for part in path:
        if not isinstance(cur, dict):
            return None
        low = part.lower()
        cur = next((v for k, v in cur.items() if k.lower() == low), None)
        if cur is None:
            return None
    return cur
