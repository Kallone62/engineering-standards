"""Which files are a screen, and which are a job's own."""
# What the user sees whatever the label says. A script may be either, so only the label speaks for it.
SCREEN_FILES = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte", ".astro")


def belongs(name, own):
    """Whether a file is one of a job's own, or lies in a folder of its own; the job's names come in casefolded."""
    return name.casefold() in own or any(name.casefold().startswith(item) for item in own if item.endswith("/"))
