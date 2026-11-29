"""Starting list of plugin repos.

Our own list only: nothing is read from any other plugin site. Every plugin repo comes from
our own GitHub search (state/found_repos.json) or from overrides.json add_repos.
This file is kept so older code that calls seeds.refresh() still works; it always returns [].
"""


def refresh(log=print):
    log("seeds: none (every plugin comes from our own GitHub search)")
    return []


def load():
    return []
