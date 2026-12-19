from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

from media_stack.config import get_floppy_config
from media_stack.filters import parse_date_range
from media_stack.formatting import to_tsv
from media_stack.logging_util import log_tool_call


@log_tool_call
def get_floppy_watched_movies(
    days: int = 30,
    limit: int = 200,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """List completed Floppy movie history from `days` or an inclusive date range as TSV."""
    return _get_floppy_watched_history(
        days, limit, "movie", "movies", start_date, end_date
    )


@log_tool_call
def get_floppy_watched_tv_seasons(
    days: int = 30,
    limit: int = 200,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """Group completed TV episodes by season, optionally within an inclusive date range."""
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if date_range is None and days <= 0:
        return "Error: days must be greater than 0"
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config
    now_utc = datetime.now(timezone.utc)
    start = (
        date_range[0].isoformat()
        if date_range
        else (now_utc - timedelta(days=days)).date().isoformat()
    )
    end = date_range[1].isoformat() if date_range else now_utc.date().isoformat()
    params = {
        "flat": "1",
        "media_type": "tv",
        "start_date": start,
        "end_date": end,
        "limit": 200,
        "offset": 0,
    }
    groups: dict[tuple[str, str, int], dict] = {}
    watched: dict[tuple[str, str, int], set[int]] = {}
    latest_dates: dict[tuple[str, str, int], datetime] = {}

    try:
        while True:
            response = requests.get(
                f"{floppy_url}/api/v1/history/",
                params=params,
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            entries = payload["results"]
            total = payload["pagination"]["total"]
            if not isinstance(entries, list) or type(total) is not int or total < 0:
                return "Error: Invalid response from Floppy"
            if not entries and params["offset"] < total:
                return "Error: Invalid response from Floppy"
            for entry in entries:
                status = entry.get("status")
                if not (
                    status == 3
                    or isinstance(status, str) and status.strip().casefold() == "completed"
                ):
                    continue
                item = entry["item"]
                if entry.get("media_type", item.get("media_type")) != "episode":
                    continue
                source, media_id = item["source"], item["media_id"]
                title = entry["show"]["title"]
                season = entry.get("season_number", item.get("season_number"))
                episode = entry.get("episode_number", item.get("episode_number"))
                played_at = entry["played_at_local"]
                if (
                    not isinstance(source, str) or not source.strip()
                    or not isinstance(media_id, str) or not media_id.strip()
                    or not isinstance(title, str) or not title.strip()
                    or type(season) is not int or season < 0
                    or type(episode) is not int or episode < 1
                    or not isinstance(played_at, str)
                ):
                    return "Error: Invalid response from Floppy"
                date = datetime.fromisoformat(played_at.replace("Z", "+00:00"))
                if date.tzinfo is None:
                    return "Error: Invalid response from Floppy"
                key = (source, media_id, season)
                if key not in groups:
                    groups[key] = {
                        "title": title,
                        "season_number": season,
                        "watched_episode_count": 0,
                        "total_episode_count": 0,
                        "latest_watched_at": played_at,
                    }
                    watched[key] = set()
                    latest_dates[key] = date
                watched[key].add(episode)
                groups[key]["watched_episode_count"] = len(watched[key])
                if date > latest_dates[key]:
                    latest_dates[key] = date
                    groups[key]["latest_watched_at"] = played_at
            params["offset"] += len(entries)
            if not entries or params["offset"] >= total:
                break

        rows = []
        for key in sorted(groups, key=lambda key: latest_dates[key], reverse=True)[:limit]:
            source, media_id, season = key
            response = requests.get(
                f"{floppy_url}/api/v1/media/tv/{quote(source, safe='')}/{quote(media_id, safe='')}/{season}/",
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            total_episodes = response.json()["max_progress"]
            if type(total_episodes) is not int or total_episodes < 0:
                return "Error: Invalid response from Floppy"
            groups[key]["total_episode_count"] = total_episodes
            rows.append(groups[key])
    except requests.RequestException as exc:
        return f"Error: Failed to fetch watched TV seasons from Floppy: {exc}"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "Error: Invalid response from Floppy"

    return to_tsv(rows)


def _get_floppy_watched_history(
    days: int,
    limit: int,
    media_type: str,
    label: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if date_range is None and days <= 0:
        return "Error: days must be greater than 0"
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config

    now_utc = datetime.now(timezone.utc)
    start = (
        date_range[0].isoformat()
        if date_range
        else (now_utc - timedelta(days=days)).date().isoformat()
    )
    end = date_range[1].isoformat() if date_range else now_utc.date().isoformat()
    params = {
        "flat": "1",
        "media_type": media_type,
        "start_date": start,
        "end_date": end,
        "limit": limit,
        "offset": 0,
    }

    try:
        response = requests.get(
            f"{floppy_url}/api/v1/history/",
            params=params,
            headers={"X-API-Key": api_key},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        watched_items: list[dict] = []
        for entry in payload["results"]:
            status = entry.get("status")
            if not (
                status == 3
                or isinstance(status, str) and status.strip().casefold() == "completed"
            ):
                continue
            item = entry.get("item") or entry.get("media") or {}
            details = item.get("details") or {}
            watched_items.append(
                {
                    "watched_at": entry.get("played_at_local"),
                    "title": entry.get("display_title") or entry.get("title") or item.get("title"),
                    "year": item.get("year") or details.get("year"),
                    "user_rating": entry.get("score"),
                    "genre": entry.get("genres") or item.get("genres") or details.get("genres"),
                    "play_count": entry.get("play_count"),
                }
            )
    except requests.RequestException as exc:
        return f"Error: Failed to fetch watched {label} from Floppy: {exc}"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "Error: Invalid response from Floppy"

    return to_tsv(watched_items)


@log_tool_call
def get_floppy_liked_movies(
        threshold_user_rating: int = 7,
        days: int = 30,
        limit: int = 50,
        start_date: str | None = None,
        end_date: str | None = None,
) -> str:
    """List recent Floppy movies rated >= `threshold_user_rating` as TSV; errors as strings."""
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config

    now_utc = datetime.now(timezone.utc)
    params = {
        "completed_date_from": (
            date_range[0].isoformat()
            if date_range
            else (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
        ),
        "completed_date_to": (
            date_range[1].isoformat() if date_range else now_utc.strftime("%Y-%m-%d")
        ),
        "status": "3",
        "rating": "rated",
        "sort": "end_date",
        "direction": "desc",
        "limit": 200,
        "offset": 0,
    }
    movies: list[dict] = []

    try:
        while len(movies) < limit:
            response = requests.get(
                f"{floppy_url}/api/v1/media/movie/",
                params=params,
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            entries = payload["results"]
            for entry in entries:
                score = entry.get("score")
                if not isinstance(score, (int, float)) or score < threshold_user_rating:
                    continue
                item = entry.get("item") or {}
                movies.append(
                    {
                        "title": item.get("title"),
                        "year": item.get("release_datetime", "")[:4],
                        "runtime": item.get("runtime"),
                        "imdb_rating": item.get("imdb_rating"),
                        "provider_rating": item.get("provider_rating"),
                        "user_rating": score,
                        "genres": item.get("genres"),
                        "completed_date": entry.get("end_date"),
                        "certification": item.get("provider_certification"),
                        "language": (item.get("languages") or [""])[0],
                        "overview": item.get("synopsis"),
                    }
                )
                if len(movies) == limit:
                    break
            params["offset"] += len(entries)
            if not entries or params["offset"] >= payload["pagination"]["total"]:
                break
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return f"Error: Failed to fetch latest completed movies from Floppy: {exc}"

    return to_tsv(movies)


@log_tool_call
def get_floppy_liked_tv_seasons(
        threshold_user_rating: int = 8,
        days: int = 30,
        limit: int = 50,
        start_date: str | None = None,
        end_date: str | None = None,
) -> str:
    """List recent Floppy TV seasons rated >= `threshold_user_rating` as TSV; errors as strings."""
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config

    now_utc = datetime.now(timezone.utc)
    params = {
        "completed_date_from": (
            date_range[0].isoformat()
            if date_range
            else (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
        ),
        "completed_date_to": (
            date_range[1].isoformat() if date_range else now_utc.strftime("%Y-%m-%d")
        ),
        "status": "3",
        "rating": "rated",
        "sort": "end_date",
        "direction": "desc",
        "limit": 200,
        "offset": 0,
    }
    seasons: list[dict] = []

    try:
        while len(seasons) < limit:
            response = requests.get(
                f"{floppy_url}/api/v1/media/season/",
                params=params,
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            entries = payload["results"]
            for entry in entries:
                score = entry.get("score")
                if not isinstance(score, (int, float)) or score < threshold_user_rating:
                    continue
                item = entry.get("item") or {}
                seasons.append(
                    {
                        "title": item.get("title"),
                        "season_number": entry.get("season_number"),
                        "year": item.get("release_datetime", "")[:4],
                        "imdb_rating": item.get("imdb_rating"),
                        "provider_rating": item.get("provider_rating"),
                        "user_rating": score,
                        "genres": item.get("genres"),
                        "completed_date": entry.get("end_date"),
                        "certification": item.get("provider_certification"),
                        "language": (item.get("languages") or [""])[0],
                        "overview": item.get("synopsis"),
                    }
                )
                if len(seasons) == limit:
                    break
            params["offset"] += len(entries)
            if not entries or params["offset"] >= payload["pagination"]["total"]:
                break
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return f"Error: Failed to fetch latest completed TV seasons from Floppy: {exc}"

    return to_tsv(seasons)


@log_tool_call
def get_floppy_disliked_movies(
        threshold_user_rating: int = 6,
        days: int = 30,
        limit: int = 50,
        start_date: str | None = None,
        end_date: str | None = None,
) -> str:
    """List recent Floppy movies rated < `threshold_user_rating` as TSV; errors as strings."""
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config

    now_utc = datetime.now(timezone.utc)
    params = {
        "completed_date_from": (
            date_range[0].isoformat()
            if date_range
            else (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
        ),
        "completed_date_to": (
            date_range[1].isoformat() if date_range else now_utc.strftime("%Y-%m-%d")
        ),
        "status": "3",
        "rating": "rated",
        "sort": "end_date",
        "direction": "desc",
        "limit": 200,
        "offset": 0,
    }
    movies: list[dict] = []

    try:
        while len(movies) < limit:
            response = requests.get(
                f"{floppy_url}/api/v1/media/movie/",
                params=params,
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            entries = payload["results"]
            for entry in entries:
                score = entry.get("score")
                if not isinstance(score, (int, float)) or score >= threshold_user_rating:
                    continue
                item = entry.get("item") or {}
                movies.append(
                    {
                        "title": item.get("title"),
                        "year": item.get("release_datetime", "")[:4],
                        "runtime": item.get("runtime"),
                        "imdb_rating": item.get("imdb_rating"),
                        "provider_rating": item.get("provider_rating"),
                        "user_rating": score,
                        "genres": item.get("genres"),
                        "completed_date": entry.get("end_date"),
                        "certification": item.get("provider_certification"),
                        "language": (item.get("languages") or [""])[0],
                        "overview": item.get("synopsis"),
                    }
                )
                if len(movies) == limit:
                    break
            params["offset"] += len(entries)
            if not entries or params["offset"] >= payload["pagination"]["total"]:
                break
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return f"Error: Failed to fetch latest completed movies from Floppy: {exc}"

    return to_tsv(movies)


@log_tool_call
def get_floppy_disliked_tv_seasons(
        threshold_user_rating: int = 7,
        days: int = 30,
        limit: int = 50,
        start_date: str | None = None,
        end_date: str | None = None,
) -> str:
    """List recent Floppy TV seasons rated < `threshold_user_rating` as TSV; errors as strings."""
    date_range = parse_date_range(start_date, end_date)
    if isinstance(date_range, str):
        return date_range
    if limit <= 0 or limit > 1000:
        return "Error: limit must be between 1 and 1000"

    config = get_floppy_config()
    if isinstance(config, str):
        return config
    floppy_url, api_key = config

    now_utc = datetime.now(timezone.utc)
    params = {
        "completed_date_from": (
            date_range[0].isoformat()
            if date_range
            else (now_utc - timedelta(days=days)).strftime("%Y-%m-%d")
        ),
        "completed_date_to": (
            date_range[1].isoformat() if date_range else now_utc.strftime("%Y-%m-%d")
        ),
        "status": "3",
        "rating": "rated",
        "sort": "end_date",
        "direction": "desc",
        "limit": 200,
        "offset": 0,
    }
    seasons: list[dict] = []

    try:
        while len(seasons) < limit:
            response = requests.get(
                f"{floppy_url}/api/v1/media/season/",
                params=params,
                headers={"X-API-Key": api_key},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            entries = payload["results"]
            for entry in entries:
                score = entry.get("score")
                if not isinstance(score, (int, float)) or score >= threshold_user_rating:
                    continue
                item = entry.get("item") or {}
                seasons.append(
                    {
                        "title": item.get("title"),
                        "season_number": entry.get("season_number"),
                        "year": item.get("release_datetime", "")[:4],
                        "imdb_rating": item.get("imdb_rating"),
                        "provider_rating": item.get("provider_rating"),
                        "user_rating": score,
                        "genres": item.get("genres"),
                        "completed_date": entry.get("end_date"),
                        "certification": item.get("provider_certification"),
                        "language": (item.get("languages") or [""])[0],
                        "overview": item.get("synopsis"),
                    }
                )
                if len(seasons) == limit:
                    break
            params["offset"] += len(entries)
            if not entries or params["offset"] >= payload["pagination"]["total"]:
                break
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return f"Error: Failed to fetch latest completed TV seasons from Floppy: {exc}"

    return to_tsv(seasons)


