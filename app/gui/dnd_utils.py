"""
Parses tkinterdnd2's <<Drop>> event.data string into a list of file
paths. Paths containing spaces arrive wrapped in curly braces
(e.g. "{C:/Users/me/My Photos/pic.jpg} C:/Users/me/pic2.jpg"); plain
paths are space-separated. Pure string logic, no Tk dependency, so it
can be unit-tested directly.
"""


def parse_dnd_paths(data: str) -> list[str]:
    paths: list[str] = []
    current = ""
    in_brace = False

    for ch in data:
        if ch == "{":
            in_brace = True
            current = ""
        elif ch == "}":
            in_brace = False
            paths.append(current)
            current = ""
        elif ch == " " and not in_brace:
            if current:
                paths.append(current)
                current = ""
        else:
            current += ch

    if current:
        paths.append(current)

    return paths
