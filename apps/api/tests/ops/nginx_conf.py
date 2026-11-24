import re

from tests.ops.conftest import REPO

NGINX = REPO / "deploy" / "nginx"
TOKEN = re.compile(r'#[^\n]*|"[^"]*"|\'[^\']*\'|[{};]|[^\s{};]+')


def parse(path):
    root, words = [], []
    stack = [root]
    for token in TOKEN.findall(path.read_text(encoding="utf-8")):
        if token[0] == "#":
            continue
        if token == ";":
            stack[-1].append((words, []))
            words = []
        elif token == "{":
            block = (words, [])
            stack[-1].append(block)
            stack.append(block[1])
            words = []
        elif token == "}":
            stack.pop()
        else:
            words.append(token.strip("\"'") if token[0] in "\"'" else token)
    assert len(stack) == 1 and not words, f"{path.name} does not parse"
    return root


def walk(nodes):
    for words, children in nodes:
        yield words, children
        yield from walk(children)


def servers(name):
    return [children for words, children in parse(NGINX / name) if words == ["server"]]
