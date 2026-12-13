import unicodedata


def safe_spreadsheet_cell(value):
    """Keep institution-supplied CSV data from becoming spreadsheet formulas."""
    rendered = "" if value is None else str(value)
    for character in unicodedata.normalize("NFKC", rendered):
        if character.isspace() or unicodedata.category(character).startswith("C"):
            continue
        return "'" + rendered if character in "=+-@" else rendered
    return rendered
