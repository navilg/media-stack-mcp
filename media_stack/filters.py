from datetime import date


def parse_date_range(
    start_date: str | None,
    end_date: str | None,
) -> tuple[date, date] | str | None:
    """Parse an optional inclusive ISO date range."""
    if start_date is None and end_date is None:
        return None
    if start_date is None or end_date is None:
        return "Error: start_date and end_date must be provided together"
    if not isinstance(start_date, str) or not isinstance(end_date, str):
        return "Error: start_date and end_date must use YYYY-MM-DD format"

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        return "Error: start_date and end_date must use YYYY-MM-DD format"

    if start.isoformat() != start_date or end.isoformat() != end_date:
        return "Error: start_date and end_date must use YYYY-MM-DD format"
    if start > end:
        return "Error: start_date must be on or before end_date"
    return start, end


def normalize_library_filter(filter: object) -> dict[str, bool | str] | str:
    """Validate and normalize the optional Radarr/Sonarr library filter."""
    normalized_filter: dict[str, bool | str] = {}
    if filter is None:
        return normalized_filter
    if not isinstance(filter, dict):
        return "Error: filter must be a JSON object"
    for key, value in filter.items():
        if key not in ("monitored", "has_file", "genre", "certification"):
            return f"Error: unsupported filter key: {key}"
        if key in ("monitored", "has_file"):
            if not isinstance(value, bool):
                return f"Error: filter.{key} must be a boolean"
            normalized_filter[key] = value
        else:
            if not isinstance(value, str) or not value.strip():
                return f"Error: filter.{key} must be a non-empty string"
            normalized_filter[key] = value.strip().lower()
    return normalized_filter
