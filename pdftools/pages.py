import re

_PART = re.compile(r"^(\d*)\s*(-?)\s*(\d*)$")


class PageRangeError(ValueError):
    pass


def parse_groups(spec, total):
    """Parse "1-3, 5, 8-" into one list of 0-based page indexes per comma-separated part.

    Open ends ("-4", "8-") run to the first/last page and "5-2" counts backwards.
    """
    groups = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        m = _PART.match(part)
        if not m or not (m.group(1) or m.group(3)):
            raise PageRangeError(f"“{part}” is not a page or page range")
        first, dash, last = m.groups()
        start = int(first) if first else 1
        end = int(last) if last else (total if dash else start)
        for n in (start, end):
            if not 1 <= n <= total:
                raise PageRangeError(f"Page {n} is out of range: the document has {total} page{'s' if total != 1 else ''}")
        step = 1 if end >= start else -1
        groups.append(list(range(start - 1, end - 1 + step, step)))
    return groups


def parse_pages(spec, total, empty_means_all=True):
    """Flatten parse_groups, keeping order and duplicates. An empty spec selects every page."""
    pages = [p for group in parse_groups(spec, total) for p in group]
    if not pages:
        if empty_means_all:
            return list(range(total))
        raise PageRangeError("Enter at least one page, for example 1-3, 5")
    return pages
