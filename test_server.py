import argparse
import asyncio
import socket
import tempfile
import time
import traceback
import subprocess
import sys
from unittest.mock import Mock, patch
from requests import RequestException
from dotenv import load_dotenv
import os

from fastmcp import Client
from fastmcp.client.transports import SSETransport

import server


GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
RESET = "\033[0m"
PASS_ICON = "✓"
FAIL_ICON = "✗"


def _run_test_case(test_func) -> tuple[bool, str | None, str | None]:
    """Run one test case and capture failures without stopping the full run."""
    try:
        test_func()
        return True, None, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}", traceback.format_exc().strip()


def _parse_tsv(tsv_str: str) -> list[dict]:
    """Parse a TSV string into a list of dicts."""
    if not tsv_str or not tsv_str.strip():
        return []
    lines = tsv_str.strip().split("\n")
    headers = lines[0].split("\t")
    records = []
    for line in lines[1:]:
        if not line.strip():
            continue
        values = line.split("\t")
        record = {}
        for i, header in enumerate(headers):
            record[header] = values[i] if i < len(values) else ""
        records.append(record)
    return records


def _set_env(overrides: dict[str, str | None]) -> dict[str, str | None]:
    """Temporarily set/unset env vars and return previous values for restore."""
    previous: dict[str, str | None] = {}
    for key, value in overrides.items():
        previous[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    return previous


def _restore_env(previous: dict[str, str | None]) -> None:
    """Restore env vars previously captured by _set_env."""
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value




# ---------------------------------------------------------------------------
# Toolset / tag parsing tests (no network required)
# ---------------------------------------------------------------------------


def test_media_source_tools():
    async def check_tools():
        mcp = server._create_mcp(use_auth=False)
        server._register_tools(mcp)
        async with Client(mcp) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            for name in ("get_tracked_media_source", "get_media_discovery_source"):
                assert name in tools
                assert not tools[name].inputSchema.get("properties")

            async def check_sources(tracker, discovery):
                assert (await client.call_tool("get_tracked_media_source", {})).data == tracker
                assert (await client.call_tool("get_media_discovery_source", {})).data == discovery

            await check_sources("source\nfloppy", "source\ntmdb")
            with patch.dict(os.environ, {"TRACKED_MEDIA_SOURCE": "TRAKT", "MEDIA_DISCOVERY_SOURCE": "TRAKT"}):
                await check_sources("source\ntrakt", "source\ntrakt")
            with patch.dict(os.environ, {"TRACKED_MEDIA_SOURCE": "bad", "MEDIA_DISCOVERY_SOURCE": "bad"}):
                await check_sources(
                    "Error: Invalid TRACKED_MEDIA_SOURCE: bad. Must be 'floppy' or 'trakt'.",
                    "Error: Invalid MEDIA_DISCOVERY_SOURCE: bad. Must be 'tmdb' or 'trakt'.",
                )

    with patch.dict(os.environ, {}, clear=True):
        asyncio.run(check_tools())


def test_valid_toolsets():
    """Valid toolset names pass validation."""
    assert server._parse_toolsets("") == ""
    assert server._parse_toolsets("floppy") == "floppy"
    assert server._parse_toolsets("trakt") == "trakt"
    assert server._parse_toolsets("radarr") == "radarr"
    assert server._parse_toolsets("sonarr") == "sonarr"
    assert server._parse_toolsets("trakt,radarr") == "trakt,radarr"
    assert server._parse_toolsets("trakt,sonarr") == "trakt,sonarr"
    assert server._parse_toolsets("radarr,trakt") == "radarr,trakt"


def test_parse_toolsets_handles_whitespace():
    """Whitespace around toolset names is tolerated."""
    assert server._parse_toolsets("  trakt  ") == "  trakt  "
    assert server._parse_toolsets(" trakt , radarr ") == " trakt , radarr "


def test_parse_toolsets_invalid():
    """Unknown toolset names raise ArgumentTypeError."""
    try:
        server._parse_toolsets("invalid_toolset")
        assert False, "Expected argparse.ArgumentTypeError for invalid toolset"
    except argparse.ArgumentTypeError as exc:
        assert "invalid toolset: 'invalid_toolset'" in str(exc)

    try:
        server._parse_toolsets("trakt,bogus")
        assert False, "Expected argparse.ArgumentTypeError for invalid toolset in list"
    except argparse.ArgumentTypeError as exc:
        assert "invalid toolset: 'bogus'" in str(exc)


def test_compute_tags_to_disable_default():
    """Default (empty string) results in only 'deprecated'."""
    tags = server._compute_tags_to_disable("")
    assert tags == {"deprecated"}


def test_compute_tags_to_disable_with_trakt():
    """Disabling 'trakt' adds it to the deprecated tag."""
    tags = server._compute_tags_to_disable("trakt")
    assert tags == {"deprecated", "trakt"}


def test_compute_tags_to_disable_with_radarr():
    """Disabling 'radarr' adds it to the deprecated tag."""
    tags = server._compute_tags_to_disable("radarr")
    assert tags == {"deprecated", "radarr"}


def test_compute_tags_to_disable_with_sonarr():
    """Disabling 'sonarr' adds it to the deprecated tag."""
    tags = server._compute_tags_to_disable("sonarr")
    assert tags == {"deprecated", "sonarr"}


def test_compute_tags_to_disable_both():
    """Disabling both toolsets includes all three tags."""
    tags = server._compute_tags_to_disable("trakt,radarr")
    assert tags == {"deprecated", "trakt", "radarr"}


def test_compute_tags_to_disable_handles_whitespace():
    """Whitespace in the CSV argument is stripped."""
    tags = server._compute_tags_to_disable("  trakt , radarr  ")
    assert tags == {"deprecated", "trakt", "radarr"}


def test_compute_tags_to_disable_returns_fresh_set():
    """Each call returns a new set, no aliasing."""
    tags1 = server._compute_tags_to_disable("trakt")
    tags2 = server._compute_tags_to_disable("radarr")
    assert tags1 != tags2


# ---------------------------------------------------------------------------
# CLI integration tests (subprocess)
# ---------------------------------------------------------------------------


def test_server_help_does_not_mention_disable_toolsets_flag():
    """The --help output should not reference the removed --disable-toolsets flag."""
    result = subprocess.run(
        [sys.executable, "server.py", "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert "--disable-toolsets" not in result.stdout
    assert "sse" in result.stdout
    assert "default: streamable-http" in result.stdout


def test_server_sse_transport():
    """The CLI serves a real MCP session over SSE without backend credentials."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    async def check_session():
        async with Client(SSETransport(f"http://127.0.0.1:{port}/sse"), timeout=5) as client:
            assert await client.ping()
            tools = await client.list_tools()
            assert any(tool.name == "get_floppy_popular_movies" for tool in tools)

    env = os.environ.copy()
    env.pop("DISABLE_TOOLSETS", None)
    with tempfile.TemporaryFile(mode="w+") as logs:
        process = subprocess.Popen(
            [sys.executable, "server.py", "--transport", "sse", "--host", "127.0.0.1", "--port", str(port)],
            stdout=logs,
            stderr=logs,
            env=env,
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None or time.monotonic() >= deadline:
                    logs.seek(0)
                    raise AssertionError(f"SSE server failed to start: {logs.read()}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            asyncio.run(check_session())
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_server_with_invalid_disable_toolsets_env_fails():
    """Passing an invalid DISABLE_TOOLSETS value should exit with an error."""
    env = os.environ.copy()
    env["DISABLE_TOOLSETS"] = "bogus"
    result = subprocess.run(
        [sys.executable, "server.py"],
        capture_output=True,
        text=True,
        timeout=10,
        env=env,
    )
    assert result.returncode != 0
    assert "invalid toolset" in result.stderr


# ---------------------------------------------------------------------------
# Existing integration tests (unchanged, below)
# ---------------------------------------------------------------------------


def test_check_trakt_profile_privacy():
    print(f"\nTesting Trakt profile privacy for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result = server.check_trakt_profile_privacy(test_username)
    assert isinstance(result, str)
    assert "visibility is public" in result
    print(f"User '{test_username}' has a public profile")


def test_get_trakt_public_watched_movies():
    print(f"\nTesting Trakt public watched movies for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result_tsv = server.get_trakt_public_watched_movies(test_username)
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} watched movies for user '{test_username}'")
    print("Sample movie:", records[0])


def test_get_trakt_public_watched_shows():
    print(f"\nTesting Trakt public watched shows for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result_tsv = server.get_trakt_public_watched_shows(test_username)
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} watched shows for user '{test_username}'")
    print("Sample show:", records[0])

def test_get_trakt_public_watched_shows_validation_errors():
    print("\nTesting Trakt public watched shows validation")

    previous = _set_env({"TRAKT_CLIENT_ID": None})
    try:
        result = server.get_trakt_public_watched_shows("test-user")
        assert result == "Error: TRAKT_CLIENT_ID is not set"
    finally:
        _restore_env(previous)

    previous = _set_env({"TRAKT_CLIENT_ID": "test-client-id"})
    try:
        result = server.get_trakt_public_watched_shows("   ")
        assert result == "Error: username must not be empty"
    finally:
        _restore_env(previous)

    previous = _set_env({"TRAKT_CLIENT_ID": "test-client-id"})
    try:
        result = server.get_trakt_public_watched_shows("test-user", days=0)
        assert result == "Error: days must be greater than 0"
    finally:
        _restore_env(previous)


def test_get_trakt_public_liked_movies():
    print(f"\nTesting Trakt public liked movies for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result_tsv = server.get_trakt_public_liked_movies(test_username)
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} liked movies for user '{test_username}'")
    print("Sample movie:", records[0])
    assert all(int(record["user_rating"]) >= 7 for record in records)


def test_get_trakt_public_liked_shows():
    print(f"\nTesting Trakt public liked shows for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result_tsv = server.get_trakt_public_liked_shows(test_username)
    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"

    records = _parse_tsv(result_tsv)
    if not records:
        print(f"No liked shows found for user '{test_username}'")
        return

    print(f"Retrieved {len(records)} liked shows for user '{test_username}'")
    print("Sample show:", records[0])
    assert "liked_consideration" in records[0]


def test_get_trakt_public_disliked_movies():
    print(f"\nTesting Trakt public disliked movies for user '{os.getenv('TEST_TRAKT_USERNAME')}'")
    test_username = os.getenv("TEST_TRAKT_USERNAME")
    result_tsv = server.get_trakt_public_disliked_movies(test_username)
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} disliked movies for user '{test_username}'")
    print("Sample movie:", records[0])
    assert all(int(record["user_rating"]) <= 5 for record in records)


def test_get_floppy_latest_high_rated_movies_validation_errors():
    assert server.get_floppy_latest_high_rated_movies(days=0) == "Error: days must be greater than 0"
    assert server.get_floppy_latest_high_rated_movies(threshold_rating=-1) == "Error: threshold_rating must be between 0 and 10"
    assert server.get_floppy_latest_high_rated_movies(threshold_rating=11) == "Error: threshold_rating must be between 0 and 10"
    assert server.get_floppy_latest_high_rated_movies(limit=0) == "Error: limit must be greater than 0"

    previous = _set_env({"FLOPPY_URL": None, "FLOPPY_API_KEY": None})
    try:
        assert server.get_floppy_latest_high_rated_movies() == "Error: FLOPPY_URL is not set"
        os.environ["FLOPPY_URL"] = "http://localhost:8000"
        assert server.get_floppy_latest_high_rated_movies() == "Error: FLOPPY_API_KEY is not set"
    finally:
        _restore_env(previous)


def test_get_floppy_popular_movies_validation_errors():
    assert server.get_floppy_popular_movies(limit=0) == "Error: limit must be between 1 and 1000"
    assert server.get_floppy_popular_movies(limit=1001) == "Error: limit must be between 1 and 1000"

    previous = _set_env({"FLOPPY_URL": None, "FLOPPY_API_KEY": None})
    try:
        assert server.get_floppy_popular_movies() == "Error: FLOPPY_URL is not set"
        os.environ["FLOPPY_URL"] = "http://localhost:8000"
        assert server.get_floppy_popular_movies() == "Error: FLOPPY_API_KEY is not set"
    finally:
        _restore_env(previous)


def test_get_floppy_watched_movies_validation_errors():
    assert server.get_floppy_watched_movies(days=0) == "Error: days must be greater than 0"
    assert server.get_floppy_watched_movies(days=-1) == "Error: days must be greater than 0"
    assert server.get_floppy_watched_movies(limit=0) == "Error: limit must be between 1 and 1000"
    assert server.get_floppy_watched_movies(limit=1001) == "Error: limit must be between 1 and 1000"

    previous = _set_env({"FLOPPY_URL": None, "FLOPPY_API_KEY": None})
    try:
        assert server.get_floppy_watched_movies() == "Error: FLOPPY_URL is not set"
        os.environ["FLOPPY_URL"] = "http://localhost:8000"
        assert server.get_floppy_watched_movies() == "Error: FLOPPY_API_KEY is not set"
    finally:
        _restore_env(previous)


def test_get_floppy_watched_tv_seasons_validation_errors():
    with patch("media_stack.floppy.requests.get") as get:
        for days in (0, -1):
            assert server.get_floppy_watched_tv_seasons(days=days) == "Error: days must be greater than 0"
        for limit in (0, -1, 201):
            assert server.get_floppy_watched_tv_seasons(limit=limit) == "Error: limit must be between 1 and 1000"
        with patch.dict(os.environ, {"FLOPPY_URL": "", "FLOPPY_API_KEY": ""}):
            assert server.get_floppy_watched_tv_seasons() == "Error: FLOPPY_URL is not set"
            os.environ["FLOPPY_URL"] = "http://localhost:8000"
            assert server.get_floppy_watched_tv_seasons() == "Error: FLOPPY_API_KEY is not set"
        get.assert_not_called()


def test_get_floppy_watched_history():
    """Movie history retains date, status, and TSV behavior."""
    from datetime import datetime, timezone

    now = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)
    entries = [
        {
            "status": 3,
            "played_at_local": "2026-10-29T20:00:00",
            "display_title": "Dark - Season 1",
            "score": 8,
            "genres": ["Drama", "Mystery"],
            "play_count": 2,
            "item": {"title": "Season 1", "year": 2017},
        },
        {"status": 2, "display_title": "In progress"},
        {
            "status": " Completed ",
            "title": "Dark - Season 2",
            "media": {"details": {"year": 2019, "genres": ["Drama"]}},
        },
        {"status": "watching"},
        {"item": {}},
        {"status": 3, "item": {"title": "Season 3", "genres": ["Mystery"]}},
    ]
    for tool, media_type in (
        (server.get_floppy_watched_movies, "movie"),
    ):
        with (
            patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
            patch("media_stack.floppy.requests.get") as get,
            patch("media_stack.floppy.datetime") as clock,
        ):
            clock.now.return_value = now
            get.return_value.json.return_value = {"results": entries}
            result = tool(days=7, limit=10)
            assert result == (
                "watched_at\ttitle\tyear\tuser_rating\tgenre\tplay_count\n"
                "2026-10-29T20:00:00\tDark - Season 1\t2017\t8\tDrama,Mystery\t2\n"
                "\tDark - Season 2\t2019\t\tDrama\t\n"
                "\tSeason 3\t\t\tMystery\t"
            )
            get.assert_called_once_with(
                "http://floppy/api/v1/history/",
                params={
                    "flat": "1", "media_type": media_type,
                    "start_date": "2026-10-23", "end_date": "2026-10-30",
                    "limit": 10, "offset": 0,
                },
                headers={"X-API-Key": "test"},
                timeout=20,
            )
            get.return_value.raise_for_status.assert_called_once_with()
            get.return_value.json.return_value = {"results": []}
            assert tool() == "Empty list"
            assert get.call_args.kwargs["params"]["limit"] == 200
            assert get.call_args.kwargs["params"]["start_date"] == "2026-09-30"
            get.return_value.json.return_value = {"results": [{"status": "watching"}]}
            assert tool(limit=1) == "Empty list"
            assert get.call_args.kwargs["params"]["limit"] == 1


def test_media_tracker_date_ranges():
    from media_stack import floppy, trakt

    start_date = "2026-10-01"
    end_date = "2026-10-15"
    floppy_tools = (
        (floppy.get_floppy_watched_movies, "start_date"),
        (floppy.get_floppy_watched_tv_seasons, "start_date"),
        (floppy.get_floppy_liked_movies, "completed_date_from"),
        (floppy.get_floppy_liked_tv_seasons, "completed_date_from"),
        (floppy.get_floppy_disliked_movies, "completed_date_from"),
        (floppy.get_floppy_disliked_tv_seasons, "completed_date_from"),
    )
    with (
        patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
        patch("media_stack.floppy.requests.get") as get,
    ):
        get.return_value.json.return_value = {
            "results": [],
            "pagination": {"total": 0},
        }
        for tool, start_key in floppy_tools:
            assert tool(start_date=start_date, end_date=end_date) == "Empty list"
            params = get.call_args.kwargs["params"]
            end_key = "end_date" if start_key == "start_date" else "completed_date_to"
            assert params[start_key] == start_date
            assert params[end_key] == end_date
        assert floppy.get_floppy_watched_movies(
            days=0, start_date=start_date, end_date=end_date
        ) == "Empty list"

    assert floppy.get_floppy_watched_movies(start_date=start_date) == (
        "Error: start_date and end_date must be provided together"
    )
    assert floppy.get_floppy_watched_movies(
        start_date="2026-10-16", end_date="2026-10-15"
    ) == "Error: start_date must be on or before end_date"

    with (
        patch.dict(os.environ, {"TRAKT_CLIENT_ID": "test-client"}),
        patch("media_stack.trakt.requests.get") as get,
    ):
        get.return_value.raise_for_status.return_value = None
        get.return_value.json.return_value = [
            {
                "rated_at": "2026-10-08T12:00:00Z",
                "rating": 9,
                "movie": {"title": "In range"},
            },
            {
                "rated_at": "2026-10-16T00:00:00Z",
                "rating": 8,
                "movie": {"title": "Out of range"},
            },
        ]
        result = trakt.get_trakt_public_liked_movies(
            username="test-user",
            start_date=start_date,
            end_date=end_date,
        )
        assert "In range" in result
        assert "Out of range" not in result
        assert get.call_args.kwargs["params"]["limit"] == "1000"

        get.return_value.json.return_value = []
        assert trakt.get_trakt_public_watched_movies(
            username="test-user",
            days=0,
            start_date=start_date,
            end_date=end_date,
        ) == "Empty list"
        assert get.call_args.kwargs["params"]["start_at"] == "2026-10-01T00:00:00Z"
        assert get.call_args.kwargs["params"]["end_at"] == "2026-10-15T23:59:59.999999Z"

    async def check_tool_schemas():
        mcp = server._create_mcp(use_auth=False)
        server._register_tools(mcp)
        async with Client(mcp) as client:
            tools = await client.list_tools()
            names = {
                "get_watched_movies",
                "get_watched_tv_seasons",
                "get_liked_movies",
                "get_liked_tv_seasons",
                "get_disliked_movies",
                "get_disliked_tv_seasons",
            }
            for name in names:
                tool = next(tool for tool in tools if tool.name == name)
                properties = tool.inputSchema.get("properties") or {}
                assert properties["start_date"].get("default") is None
                assert properties["end_date"].get("default") is None
                assert "start_date" not in tool.inputSchema.get("required", [])
                assert "end_date" not in tool.inputSchema.get("required", [])

    asyncio.run(check_tool_schemas())


def _floppy_episode(show_id="288673", title="Carrie", season=1, episode=8,
                    played_at="2026-10-29T18:58:00Z"):
    return {
        "media_type": "episode",
        "item": {
            "media_type": "episode", "source": "tmdb", "media_id": show_id,
            "title": "Episode title", "season_number": season, "episode_number": episode,
        },
        "show": {"id": 4707, "title": title},
        "display_title": "Episode title",
        "season_number": season,
        "episode_number": episode,
        "status": "Completed",
        "played_at_local": played_at,
    }


def test_get_floppy_watched_tv_seasons_grouping():
    """The supplied TV history shape produces two season summaries, not episode titles."""
    from datetime import datetime, timezone

    entries = [
        _floppy_episode(episode=episode, played_at=f"2026-10-{21 + episode:02d}T18:58:00Z")
        for episode in range(8, 0, -1)
    ] + [
        _floppy_episode("249755", "Dupahiya", 2, episode, "2026-10-10T20:03:40Z")
        for episode in range(8, 0, -1)
    ]
    with (
        patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
        patch("media_stack.floppy.requests.get") as get,
        patch("media_stack.floppy.datetime", wraps=datetime) as clock,
    ):
        history_params = []

        def capture_request(url, **kwargs):
            if url.endswith("/history/"):
                history_params.append(dict(kwargs["params"]))
            return get.return_value

        clock.now.return_value = datetime(2026, 10, 31, tzinfo=timezone.utc)
        get.side_effect = capture_request
        get.return_value.json.side_effect = [
            {"results": entries, "pagination": {"total": 16}},
            {"max_progress": 8}, {"max_progress": 10},
        ]
        assert server.get_floppy_watched_tv_seasons() == (
            "title\tseason_number\twatched_episode_count\ttotal_episode_count\tlatest_watched_at\n"
            "Carrie\t1\t8\t8\t2026-10-29T18:58:00Z\n"
            "Dupahiya\t2\t8\t10\t2026-10-10T20:03:40Z"
        )
        assert get.call_args_list[0].args == ("http://floppy/api/v1/history/",)
        assert history_params == [{
            "flat": "1", "media_type": "tv", "start_date": "2026-10-01",
            "end_date": "2026-10-31", "limit": 200, "offset": 0,
        }]
        assert get.call_args_list[1].args == ("http://floppy/api/v1/media/tv/tmdb/288673/1/",)
        assert get.call_args_list[2].args == ("http://floppy/api/v1/media/tv/tmdb/249755/2/",)
        for call in get.call_args_list:
            assert call.kwargs["headers"] == {"X-API-Key": "test"}
            assert call.kwargs["timeout"] == 20


def test_get_floppy_watched_tv_seasons_pagination():
    """Count distinct episodes across pages and order timestamps by instant, then cap seasons."""
    in_progress = _floppy_episode(episode=3)
    in_progress["status"] = "Watching"
    other_type = _floppy_episode(episode=4)
    other_type["media_type"] = "movie"
    pages = [
        [
            _floppy_episode(episode=8, played_at="2026-10-29T18:58:00Z"),
            _floppy_episode("other", "Carrie", 1, 1, "2026-10-28T18:58:00Z"),
            _floppy_episode(season=0, episode=1, played_at="2026-10-27T18:58:00Z"),
            in_progress, other_type,
        ],
        [
            _floppy_episode(episode=8, played_at="2026-10-29T20:58:00+02:00"),
            _floppy_episode(episode=7, played_at="2026-10-29T14:00:00-05:00"),
        ],
    ]
    for limit, expected_rows in (
        (1, ["Carrie\t1\t2\t8\t2026-10-29T14:00:00-05:00"]),
        (3, [
            "Carrie\t1\t2\t8\t2026-10-29T14:00:00-05:00",
            "Carrie\t1\t1\t8\t2026-10-28T18:58:00Z",
            "Carrie\t0\t1\t8\t2026-10-27T18:58:00Z",
        ]),
    ):
        offsets = []

        def history_or_details(url, **kwargs):
            if url.endswith("/history/"):
                offsets.append(kwargs["params"]["offset"])
                get.return_value.json.return_value = {
                    "results": pages[len(offsets) - 1], "pagination": {"total": 7},
                }
            else:
                get.return_value.json.return_value = {"max_progress": 8}
            return get.return_value

        with (
            patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
            patch("media_stack.floppy.requests.get") as get,
        ):
            get.side_effect = history_or_details
            result = server.get_floppy_watched_tv_seasons(limit=limit)
            assert result.splitlines()[1:] == expected_rows
            assert offsets == [0, 5]
            assert get.call_count == 2 + limit


def test_get_floppy_watched_tv_seasons_empty_and_invalid():
    missing_season = _floppy_episode()
    missing_season.pop("season_number")
    missing_season["item"].pop("season_number")
    missing_show = _floppy_episode()
    missing_show.pop("show")
    invalid_date = _floppy_episode(played_at="not-a-date")
    naive_date = _floppy_episode(played_at="2026-10-29T18:58:00")
    invalid_episode = _floppy_episode(episode=True)
    for entries, expected in (
        ([], "Empty list"),
        ([{"status": "Watching"}], "Empty list"),
        ([missing_season], "Error: Invalid response from Floppy"),
        ([missing_show], "Error: Invalid response from Floppy"),
        ([invalid_date], "Error: Invalid response from Floppy"),
        ([naive_date], "Error: Invalid response from Floppy"),
        ([invalid_episode], "Error: Invalid response from Floppy"),
    ):
        with (
            patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
            patch("media_stack.floppy.requests.get") as get,
        ):
            get.return_value.json.return_value = {
                "results": entries, "pagination": {"total": len(entries)},
            }
            assert server.get_floppy_watched_tv_seasons() == expected
            get.assert_called_once()


def test_get_floppy_watched_tv_seasons_details_errors():
    for details in ({}, {"max_progress": None}, {"max_progress": -1}, {"max_progress": True}):
        with (
            patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
            patch("media_stack.floppy.requests.get") as get,
        ):
            get.return_value.json.side_effect = [
                {"results": [_floppy_episode()], "pagination": {"total": 1}}, details,
            ]
            assert server.get_floppy_watched_tv_seasons() == "Error: Invalid response from Floppy"
    with (
        patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
        patch("media_stack.floppy.requests.get") as get,
    ):
        get.return_value.json.return_value = {
            "results": [_floppy_episode()], "pagination": {"total": 1},
        }
        get.return_value.raise_for_status.side_effect = [None, RequestException("Unavailable")]
        assert server.get_floppy_watched_tv_seasons() == (
            "Error: Failed to fetch watched TV seasons from Floppy: Unavailable"
        )


def test_get_floppy_watched_history_errors():
    for tool, label in (
        (server.get_floppy_watched_movies, "movies"),
        (server.get_floppy_watched_tv_seasons, "TV seasons"),
    ):
        with (
            patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
            patch("media_stack.floppy.requests.get") as get,
        ):
            get.side_effect = RequestException("Unavailable")
            assert tool() == f"Error: Failed to fetch watched {label} from Floppy: Unavailable"
            get.side_effect = None
            get.return_value.raise_for_status.side_effect = RequestException("Forbidden")
            assert tool() == f"Error: Failed to fetch watched {label} from Floppy: Forbidden"
            get.return_value.raise_for_status.side_effect = None
            for payload in ({}, {"results": None}, {"results": [None]}, {"results": [{"status": 3, "item": ["invalid"]}]}):
                get.return_value.json.return_value = payload
                assert tool() == "Error: Invalid response from Floppy"
            get.return_value.json.side_effect = ValueError("Invalid JSON")
            assert tool() == "Error: Invalid response from Floppy"


def test_get_floppy_watched_tv_seasons_tool_schema():
    async def check_schema():
        async with Client(server.mcp) as client:
            tools = await client.list_tools()
            tool = next(tool for tool in tools if tool.name == "get_floppy_watched_tv_seasons")
            assert "floppy" in tool.meta["fastmcp"]["tags"]
            assert tool.inputSchema["properties"]["days"] == {"default": 30, "type": "integer"}
            assert tool.inputSchema["properties"]["limit"] == {"default": 200, "type": "integer"}
            assert not tool.inputSchema.get("required")
            with (
                patch("media_stack.floppy.get_floppy_config", return_value=("http://floppy", "test")),
                patch("media_stack.floppy.requests.get") as get,
            ):
                get.return_value.json.return_value = {"results": [], "pagination": {"total": 0}}
                result = await client.call_tool("get_floppy_watched_tv_seasons", {})
                assert not result.is_error
                assert result.content[0].text == "Empty list"
                assert get.call_args.kwargs["params"]["media_type"] == "tv"

    asyncio.run(check_schema())


def test_get_floppy_latest_high_rated_movies():
    from datetime import datetime, timedelta, timezone
    from unittest import SkipTest

    load_dotenv("test.env")
    if not os.getenv("FLOPPY_URL") or not os.getenv("FLOPPY_API_KEY"):
        raise SkipTest("Set FLOPPY_URL and FLOPPY_API_KEY for the Floppy integration test")

    result_tsv = server.get_floppy_latest_high_rated_movies()
    assert not result_tsv.startswith("Error:"), result_tsv
    if result_tsv == "Empty list":
        return
    records = _parse_tsv(result_tsv)
    assert 0 < len(records) <= 50
    now_utc = datetime.now(timezone.utc)
    start_date = (now_utc - timedelta(days=30)).date()
    completed_dates = []
    for record in records:
        assert float(record["user_rating"]) >= 7
        completed_date = datetime.fromisoformat(record["completed_date"].replace("Z", "+00:00"))
        assert start_date <= completed_date.date() <= now_utc.date()
        completed_dates.append(completed_date)
    assert completed_dates == sorted(completed_dates, reverse=True)


def test_get_trakt_latest_high_rated_movies():
    print(f"\nTesting Trakt latest high-rated movies")
    result_tsv = server.get_trakt_latest_high_rated_movies()
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} latest high-rated movies from Trakt")
    print("Sample movie:", records[0])
    assert all(float(record["average_rating"]) >= 7 for record in records)


def test_get_trakt_latest_high_rated_shows():
    print("\nTesting Trakt latest high-rated shows")

    result_tsv = server.get_trakt_latest_high_rated_shows(days=7, threshold_rating=7.5, limit=10)

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} latest high-rated shows from Trakt")
    print("Sample show:", records[0])
    assert all(float(record["average_rating"]) >= 7.5 for record in records)


def test_get_trakt_popular_movies():
    print(f"\nTesting Trakt popular movies")
    result_tsv = server.get_trakt_popular_movies()
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} popular movies from Trakt")
    print("Sample movie:", records[0])


def test_get_trakt_trending_movies():
    print("\nTesting Trakt trending movies")

    result_tsv = server.get_trakt_trending_movies()
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    assert len(records) <= 20
    print(f"Retrieved {len(records)} trending movies from Trakt")
    print("Sample movie:", records[0])


def test_get_trakt_trending_shows():
    print("\nTesting Trakt trending shows")

    result_tsv = server.get_trakt_trending_shows()
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    assert len(records) <= 20
    print(f"Retrieved {len(records)} trending shows from Trakt")
    print("Sample show:", records[0])


def test_get_trakt_popular_shows():
    print("\nTesting Trakt popular shows")

    result_tsv = server.get_trakt_popular_shows(limit=10)

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} popular shows from Trakt")
    print("Sample show:", records[0])


def test_search_trakt_movie_by_title():
    print("\nTesting Trakt movie title search")

    result_tsv = server.search_trakt_movie_by_title("Avatar")
    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} movies matching 'Avatar' from Trakt")
    print("Sample movie:", records[0])


def test_search_trakt_show_by_title():
    print("\nTesting Trakt show title search")

    result_tsv = server.search_trakt_show_by_title("Dark")

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"

    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} shows matching 'Dark' from Trakt")
    print("Sample show:", records[0])


def test_trakt_media_details():
    movie = {
        "title": "Example", "year": 2024, "released": "2024-01-02", "runtime": 120,
        "rating": 7.456, "votes": 42, "genres": ["drama", "comedy"],
        "overview": "A movie", "ids": {"trakt": 12, "tmdb": 34, "imdb": "tt123"},
    }
    show = {
        "title": "Example Show", "year": 2023, "first_aired": "2023-01-01T00:00:00.000Z",
        "runtime": 45, "rating": 8.123, "votes": 99, "aired_episodes": 10,
        "genres": ["drama"], "network": "Example Network", "status": "returning series",
        "overview": "A show", "ids": {"trakt": 56, "tmdb": 78, "tvdb": 90},
    }
    with (
        patch.dict(os.environ, {"MEDIA_DISCOVERY_SOURCE": "trakt", "TRAKT_CLIENT_ID": "test"}),
        patch("media_stack.trakt.requests.get") as get,
    ):
        get.return_value.json.return_value = movie
        result = _parse_tsv(server.get_movie_details(" 12 "))
        assert result == [{
            "title": "Example", "year": "2024", "release_date": "2024-01-02",
            "runtime": "120", "average_rating": "7.46", "vote_count": "42",
            "genre": "drama,comedy", "certification": "", "language": "",
            "overview": "A movie", "trakt_id": "12", "tmdb_id": "34", "imdb_id": "tt123",
        }]
        get.assert_called_once_with(
            "https://api.trakt.tv/movies/12", params={"extended": "full"},
            headers={"Content-Type": "application/json", "trakt-api-version": "2", "trakt-api-key": "test"},
            timeout=20,
        )
        get.reset_mock()
        get.return_value.json.return_value = show
        result = _parse_tsv(server.get_tv_show_details("56"))
        assert result == [{
            "title": "Example Show", "year": "2023",
            "first_aired": "2023-01-01T00:00:00.000Z", "runtime": "45",
            "average_rating": "8.12", "vote_count": "99", "aired_episodes": "10",
            "genre": "drama", "certification": "", "language": "",
            "network": "Example Network", "status": "returning series",
            "overview": "A show", "trakt_id": "56", "tmdb_id": "78", "imdb_id": "",
            "tvdb_id": "90",
        }]
        get.assert_called_once_with(
            "https://api.trakt.tv/shows/56", params={"extended": "full"},
            headers={"Content-Type": "application/json", "trakt-api-version": "2", "trakt-api-key": "test"},
            timeout=20,
        )


def test_trakt_media_details_errors():
    with (
        patch.dict(os.environ, {"MEDIA_DISCOVERY_SOURCE": "trakt", "TRAKT_CLIENT_ID": "test"}),
        patch("media_stack.trakt.requests.get") as get,
    ):
        for tool in (server.get_movie_details, server.get_tv_show_details):
            assert tool("  ") == "Error: media_id must not be empty"
            assert tool("..") == "Error: invalid media_id"
            get.assert_not_called()
            get.side_effect = RequestException("network error")
            assert tool("12").startswith("Error: Failed to fetch")
            get.side_effect = None
            get.return_value.json.side_effect = ValueError("invalid JSON")
            assert tool("12").startswith("Error: Failed to fetch")
            get.return_value.json.side_effect = None
            get.return_value.json.return_value = []
            assert tool("12").startswith("Error:")
            get.reset_mock()

    with patch.dict(os.environ, {"MEDIA_DISCOVERY_SOURCE": "trakt"}, clear=True):
        assert server.get_movie_details("12") == "Error: TRAKT_CLIENT_ID is not set"


def test_trakt_media_details_slug_and_missing_fields():
    with (
        patch.dict(os.environ, {"MEDIA_DISCOVERY_SOURCE": "trakt", "TRAKT_CLIENT_ID": "test"}),
        patch("media_stack.trakt.requests.get") as get,
    ):
        get.return_value.json.return_value = {"title": "Example", "rating": None, "ids": None}
        record = _parse_tsv(server.get_movie_details("example-2024"))[0]
        assert record["title"] == "Example"
        assert record["average_rating"] == ""
        assert record["trakt_id"] == ""
        assert get.call_args.args[0] == "https://api.trakt.tv/movies/example-2024"


def test_tmdb_media_details_routing():
    with (
        patch.dict(os.environ, {"MEDIA_DISCOVERY_SOURCE": "tmdb"}),
        patch("media_stack.media_discovery._tmdb_movie_details", return_value="movie") as movie,
        patch("media_stack.media_discovery._tmdb_tv_show_details", return_value="show") as show,
    ):
        assert server.get_movie_details("123") == "movie"
        assert server.get_tv_show_details("456") == "show"
        movie.assert_called_once_with(tmdb_id="123")
        show.assert_called_once_with(tmdb_id="456")
    
def test_get_radarr_history():
    response = {"totalRecords": 2, "records": [{
            "date": "2025-03-01T12:00:00Z", "eventType": "downloadFolderImported",
            "movie": {"title": "Dune"}, "sourceTitle": "Dune.1080p",
            "quality": {"quality": {"name": "Bluray-1080p"}}, "downloadId": "abc",
        }, {
            "date": "2024-01-01T12:00:00Z", "eventType": "downloadFolderImported",
            "movie": {"title": "Dune"},
        }]}

    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = response
        assert server.get_radarr_history() == (
            "date\ttitle\tevent_type\tsource_title\tquality\tdownload_id\tmessage\n"
            "2025-03-01T12:00:00Z\tDune\tdownloadFolderImported\tDune.1080p\t"
            "Bluray-1080p\tabc\t\n"
            "2024-01-01T12:00:00Z\tDune\tdownloadFolderImported\t\t\t\t"
        )
        get.assert_called_once_with(
            "http://radarr/api/v3/history",
            params={"page": 1, "pageSize": 10, "sortKey": "date",
                    "sortDirection": "descending", "includeMovie": "true"},
            headers={"X-Api-Key": "test"}, timeout=20,
        )
        get.return_value.json.return_value = {
            "totalRecords": 12, "records": [{"date": str(i)} for i in range(12)],
        }
        assert len(_parse_tsv(server.get_radarr_history())) == 10
        assert len(_parse_tsv(server.get_radarr_history(limit=1))) == 1
        assert get.call_args.kwargs["params"]["pageSize"] == 1


def test_get_radarr_history_pagination():
    calls = []

    def respond(url, **kwargs):
        calls.append(dict(kwargs["params"]))
        count = 1000 if len(calls) == 1 else 1
        return Mock(json=Mock(return_value={
            "totalRecords": 1002, "records": [{"date": "2024-01-01"}] * count,
        }))

    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get", side_effect=respond),
    ):
        assert len(_parse_tsv(server.get_radarr_history(limit=1001))) == 1001
        assert [params["page"] for params in calls] == [1, 2]
        assert all(params["pageSize"] == 1000 for params in calls)


def test_get_radarr_history_filters_and_errors():
    cases = {
        "unknown": 0, "grabbed": 1, "downloadFolderImported": 3,
        "downloadFailed": 4, "movieFileDeleted": 6, "movieFolderImported": 7,
        "movieFileRenamed": 8, "downloadIgnored": 9,
    }
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = {"totalRecords": 0, "records": []}
        for event_type, event_id in cases.items():
            assert server.get_radarr_history(f" {event_type.upper()} ", " Ascending ") == "Empty list"
            params = get.call_args.kwargs["params"]
            assert params["eventType"] == event_id
            assert params["sortDirection"] == "ascending"
        assert server.get_radarr_history("all") == "Empty list"
        assert "eventType" not in get.call_args.kwargs["params"]
        get.reset_mock()
        assert server.get_radarr_history("invalid").startswith("Error:")
        assert server.get_radarr_history(sort_direction="invalid").startswith("Error:")
        for limit in (0, -1, True, 1.5, "10"):
            assert server.get_radarr_history(limit=limit) == "Error: limit must be a positive integer"
        get.assert_not_called()

        get.side_effect = RequestException("unavailable")
        assert server.get_radarr_history() == "Error: Failed to fetch history from Radarr: unavailable"
        get.side_effect = None
        get.return_value.json.return_value = {"totalRecords": 1, "records": []}
        assert server.get_radarr_history() == "Error: Invalid history response from Radarr"


def test_get_radarr_history_mcp():
    async def check_tool():
        mcp = server._create_mcp(use_auth=False)
        server._register_tools(mcp)
        async with Client(mcp) as client:
            tool = next(tool for tool in await client.list_tools() if tool.name == "get_radarr_history")
            assert tool.inputSchema["properties"]["event_type"]["default"] == "all"
            assert tool.inputSchema["properties"]["sort_direction"]["default"] == "descending"
            assert tool.inputSchema["properties"]["limit"]["default"] == 10
            result = await client.call_tool(
                "get_radarr_history",
                {"event_type": "downloadFailed", "sort_direction": "ascending", "limit": 5},
            )
            assert result.data == (
                "date\ttitle\tevent_type\tsource_title\tquality\tdownload_id\tmessage\n"
                "2024-01-01T00:00:00Z\tDune\tdownloadFailed\t\t\t\tDisk full"
            )

    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = {"totalRecords": 1, "records": [{
            "date": "2024-01-01T00:00:00Z", "movie": {"title": "Dune"},
            "eventType": "downloadFailed", "data": {"message": "Disk full"},
        }]}
        asyncio.run(check_tool())
        assert get.call_args.kwargs["params"]["eventType"] == 4
        assert get.call_args.kwargs["params"]["sortDirection"] == "ascending"
        assert get.call_args.kwargs["params"]["pageSize"] == 5


def test_get_radarr_movies_output_formats():
    """Short output is the default; full output preserves all metadata."""
    movies = [
        {
            "title": "Zulu",
            "year": 2020,
            "monitored": True,
            "status": "released",
            "hasFile": True,
            "movieFile": {
                "path": "/movies/Zulu.mkv",
                "size": 1572864,
                "quality": {"quality": {"name": "Bluray-1080p"}},
            },
            "genres": ["Drama", "Action"],
            "runtime": 120,
            "certification": "PG-13",
            "tmdbId": 123,
            "imdbId": "tt123",
        },
        {"title": "Alpha", "year": 2021, "monitored": False, "hasFile": False},
    ]
    short_output = (
        "title\tyear\tmonitored\thas_file\n"
        "Alpha\t2021\tFalse\tFalse\n"
        "Zulu\t2020\tTrue\tTrue"
    )
    full_output = (
        "title\tyear\tmonitored\tstatus\thas_file\tfile_path\tfile_size_mb\t"
        "quality\tgenres\truntime\tcertification\ttmdb_id\timdb_id\n"
        + "\t".join(["Alpha", "2021", "False", "", "False"] + [""] * 8)
        + "\n"
        + "\t".join([
            "Zulu", "2020", "True", "released", "True", "/movies/Zulu.mkv",
            "1.5", "Bluray-1080p", "Drama,Action", "120 min", "PG-13", "123", "tt123",
        ])
    )
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = movies
        assert server.get_radarr_movies() == short_output
        assert server.get_radarr_movies(full_details=False) == short_output
        assert server.get_radarr_movies(full_details=True) == full_output
        get.assert_called_with(
            "http://radarr/api/v3/movie", headers={"X-Api-Key": "test"}, timeout=20
        )
        assert get.return_value.raise_for_status.call_count == 3


def test_get_radarr_movies_empty_formats():
    """An empty library retains the existing response in both formats."""
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = []
        assert server.get_radarr_movies() == "Empty list"
        assert server.get_radarr_movies(full_details=True) == "Empty list"


def test_get_radarr_movies_tool_schema():
    """MCP clients can optionally request full details, title, and object filters."""
    async def check_schema():
        async with Client(server.mcp) as client:
            tools = await client.list_tools()
            tool = next(tool for tool in tools if tool.name == "get_radarr_movies")
            parameter = tool.inputSchema["properties"]["full_details"]
            assert parameter["type"] == "boolean"
            assert parameter["default"] is False
            assert "full_details" not in tool.inputSchema.get("required", [])
            title_parameter = tool.inputSchema["properties"]["title"]
            assert {"type": "string"} in title_parameter["anyOf"]
            assert title_parameter["default"] is None
            assert "title" not in tool.inputSchema.get("required", [])
            filter_parameter = tool.inputSchema["properties"]["filter"]
            assert any(item.get("type") == "object" for item in filter_parameter["anyOf"])
            assert {"type": "null"} in filter_parameter["anyOf"]
            assert filter_parameter["default"] is None
            assert "filter" not in tool.inputSchema.get("required", [])

    asyncio.run(check_schema())


def test_get_radarr_movies_title_filter():
    """Partial title matching works in both formats and preserves all versions."""
    movies = [
        {"title": "Dune", "year": 2021},
        {"title": "Dune: Part Two", "year": 2024},
        {"title": " DUNE ", "year": 1984},
        {"title": "The Dune Story", "year": 2025},
        {"title": "Arrival", "year": 2016},
        {"year": 2000},
        {"title": None},
    ]
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = movies
        for full_details in (False, True):
            records = _parse_tsv(
                server.get_radarr_movies(full_details=full_details, title="  dUnE  ")
            )
            assert len(records) == 4
            assert {record["year"] for record in records} == {"1984", "2021", "2024", "2025"}
            assert all("dune" in record["title"].lower() for record in records)
            assert ("status" in records[0]) is full_details
            assert server.get_radarr_movies(
                full_details=full_details, title="Missing"
            ) == "Empty list"
        assert len(server.get_radarr_movies().split("\n")) - 1 == len(movies)
        assert server.get_radarr_movies(title=None) == server.get_radarr_movies()


def test_get_radarr_movies_title_validation():
    """Blank title filters fail explicitly without making backend requests."""
    with patch("media_stack.radarr.requests.get") as get:
        for title in ("", "   "):
            assert server.get_radarr_movies(title=title) == "Error: title must not be empty"
        get.assert_not_called()


def test_get_radarr_movies_filter():
    """Each optional field filters raw metadata in both output formats."""
    movies = [
        {"title": "Zulu", "monitored": True, "hasFile": True,
         "genres": ["Drama", "Romance"], "certification": "R"},
        {"title": "Alpha", "monitored": False, "hasFile": False,
         "genres": ["Romance"], "certification": "PG-13"},
        {"title": "Beta", "monitored": True, "hasFile": False,
         "genres": ["Drama"], "certification": "R"},
        {"title": "Gamma", "monitored": False, "hasFile": True,
         "genres": ["Romantic Comedy"], "certification": "PG"},
        {"title": "Missing"},
        {"title": "Null", "genres": None, "certification": None},
    ]
    cases = [
        (None, ["Alpha", "Beta", "Gamma", "Missing", "Null", "Zulu"]),
        ({}, ["Alpha", "Beta", "Gamma", "Missing", "Null", "Zulu"]),
        ({"monitored": True}, ["Beta", "Zulu"]),
        ({"monitored": False}, ["Alpha", "Gamma"]),
        ({"has_file": True}, ["Gamma", "Zulu"]),
        ({"has_file": False}, ["Alpha", "Beta"]),
        ({"genre": "  rOmAnCe  "}, ["Alpha", "Zulu"]),
        ({"genre": "roman"}, []),
        ({"certification": " r "}, ["Beta", "Zulu"]),
        ({"certification": "PG"}, ["Gamma"]),
        ({"monitored": False, "has_file": False}, ["Alpha"]),
        ({"monitored": True, "has_file": True, "genre": "romance",
          "certification": "R"}, ["Zulu"]),
        ({"genre": "romance", "certification": "PG"}, []),
    ]
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = movies
        for full_details in (False, True):
            for movie_filter, expected in cases:
                records = _parse_tsv(server.get_radarr_movies(
                    full_details=full_details, filter=movie_filter,
                ))
                assert [record["title"] for record in records] == expected
                if records:
                    assert ("status" in records[0]) is full_details
            assert server.get_radarr_movies(
                full_details=full_details, title="alpha", filter={"monitored": True}
            ) == "Empty list"
            records = _parse_tsv(server.get_radarr_movies(
                full_details=full_details, title=" zUL ", filter={"genre": "romance"}
            ))
            assert [record["title"] for record in records] == ["Zulu"]


def test_get_radarr_movies_filter_validation():
    """Invalid filter shapes, keys, and values fail before accessing Radarr."""
    cases = [
        ([], "Error: filter must be a JSON object"),
        ('{"monitored": true}', "Error: filter must be a JSON object"),
        ({"year": 2020}, "Error: unsupported filter key: year"),
        ({"hasFile": True}, "Error: unsupported filter key: hasFile"),
        ({"monitored": True, "unknown": True}, "Error: unsupported filter key: unknown"),
    ]
    for key in ("monitored", "has_file"):
        for value in ("true", "false", 0, 1, None, [], {}):
            cases.append(({key: value}, f"Error: filter.{key} must be a boolean"))
    for key in ("genre", "certification"):
        for value in ("", "   ", True, 1, None, [], {}):
            cases.append(({key: value}, f"Error: filter.{key} must be a non-empty string"))
    with (
        patch("media_stack.radarr.get_radarr_config") as config,
        patch("media_stack.radarr.requests.get") as get,
    ):
        for movie_filter, expected in cases:
            assert server.get_radarr_movies(filter=movie_filter) == expected
        config.assert_not_called()
        get.assert_not_called()


def test_get_radarr_movies_filter_mcp():
    """JSON objects reach filtering and validation through the registered tool."""
    async def check_filter():
        async with Client(server.mcp) as client:
            result = await client.call_tool("get_radarr_movies", {
                "filter": {"monitored": True, "has_file": True,
                           "genre": "romance", "certification": "R"},
            })
            assert result.data == "title\tyear\tmonitored\thas_file\nZulu\t\tTrue\tTrue"
            for movie_filter, expected in [
                ({"unknown": True}, "Error: unsupported filter key: unknown"),
                ({"monitored": "true"}, "Error: filter.monitored must be a boolean"),
                ({"has_file": 1}, "Error: filter.has_file must be a boolean"),
            ]:
                result = await client.call_tool("get_radarr_movies", {"filter": movie_filter})
                assert result.data == expected

    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
    ):
        get.return_value.json.return_value = [
            {"title": "Zulu", "monitored": True, "hasFile": True,
             "genres": ["Romance"], "certification": "R"},
            {"title": "Alpha", "monitored": False},
        ]
        asyncio.run(check_filter())
        assert get.call_count == 1


def test_delete_radarr_movie_excludes_import_lists():
    """Deleting a movie excludes it from import lists regardless of file removal."""
    for kwargs, delete_files in [({}, True), ({"delete_files": True}, True), ({"delete_files": False}, False)]:
        with (
            patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
            patch("media_stack.radarr.requests.get") as get,
            patch("media_stack.radarr.requests.delete") as delete,
        ):
            get.return_value.json.return_value = [{"id": 42, "title": "Dune"}]
            result = server.delete_radarr_movie("  Dune  ", **kwargs)
            assert result == f"Deleted Radarr movie 'Dune' (delete_files={delete_files})"
            get.assert_called_once_with(
                "http://radarr/api/v3/movie/lookup",
                params={"term": "Dune"},
                headers={"X-Api-Key": "test"},
                timeout=20,
            )
            delete.assert_called_once_with(
                "http://radarr/api/v3/movie/42",
                params={"deleteFiles": str(delete_files).lower(), "addImportExclusion": "true"},
                headers={"X-Api-Key": "test"},
                timeout=20,
            )
            delete.return_value.raise_for_status.assert_called_once_with()


def test_delete_radarr_movie_request_failure():
    """A failed deletion must not report success."""
    with (
        patch("media_stack.radarr.get_radarr_config", return_value=("http://radarr", "test")),
        patch("media_stack.radarr.requests.get") as get,
        patch("media_stack.radarr.requests.delete") as delete,
    ):
        get.return_value.json.return_value = [{"id": 42, "title": "Dune"}]
        delete.return_value.raise_for_status.side_effect = RequestException("Deletion failed")
        assert server.delete_radarr_movie("Dune") == (
            "Error: Failed to delete movie from Radarr: Deletion failed"
        )


def test_get_radarr_movies():
    print("\nTesting Radarr movies list")
    result_tsv = server.get_radarr_movies()
    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0, "Expected at least one movie in Radarr"
    print(f"Retrieved {len(records)} movies from Radarr")
    print("Sample movie:", records[0])
    assert list(records[0]) == ["title", "year", "monitored", "has_file"]


def test_get_radarr_quality_profiles():
    print("\nTesting Radarr quality profiles list")

    result_tsv = server.get_radarr_quality_profiles()

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} quality profiles from Radarr")
    print("Sample quality profile:", records[0])
    assert "id" in records[0]
    assert "name" in records[0]


def test_get_radarr_root_folders():
    print("\nTesting Radarr root folders list")

    result_tsv = server.get_radarr_root_folders()

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} root folders from Radarr")
    print("Sample root folder:", records[0])
    assert "id" in records[0]
    assert "path" in records[0]


def test_get_sonarr_history():
    response = {"totalRecords": 2, "records": [{
        "date": "2025-03-01T12:00:00Z", "eventType": "downloadFolderImported",
        "series": {"title": "Dark"},
        "episode": {"seasonNumber": 1, "episodeNumber": 2, "title": "Lies"},
        "sourceTitle": "Dark.S01E02", "quality": {"quality": {"name": "HDTV-1080p"}},
        "downloadId": "abc",
    }, {
        "date": "2024-01-01T12:00:00Z", "eventType": "downloadFailed",
        "series": {"title": "Dark"}, "data": {"Message": "Disk full"},
    }]}
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = response
        assert server.get_sonarr_history() == (
            "date\ttitle\tseason_number\tepisode_number\tepisode_title\tevent_type\t"
            "source_title\tquality\tdownload_id\tmessage\n"
            "2025-03-01T12:00:00Z\tDark\t1\t2\tLies\tdownloadFolderImported\t"
            "Dark.S01E02\tHDTV-1080p\tabc\t\n"
            "2024-01-01T12:00:00Z\tDark\t\t\t\tdownloadFailed\t\t\t\tDisk full"
        )
        get.assert_called_once_with(
            "http://sonarr/api/v3/history",
            params={"page": 1, "pageSize": 10, "sortKey": "date",
                    "sortDirection": "descending", "includeSeries": "true",
                    "includeEpisode": "true"},
            headers={"X-Api-Key": "test"}, timeout=20,
        )
        get.return_value.json.return_value = {
            "totalRecords": 12, "records": [{"date": str(i)} for i in range(12)],
        }
        assert len(_parse_tsv(server.get_sonarr_history())) == 10
        assert len(_parse_tsv(server.get_sonarr_history(limit=1))) == 1
        assert get.call_args.kwargs["params"]["pageSize"] == 1


def test_get_sonarr_history_pagination():
    calls = []

    def respond(url, **kwargs):
        calls.append(dict(kwargs["params"]))
        count = 1000 if len(calls) == 1 else 1
        return Mock(json=Mock(return_value={
            "totalRecords": 1002, "records": [{"date": "2024-01-01"}] * count,
        }))

    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get", side_effect=respond),
    ):
        assert len(_parse_tsv(server.get_sonarr_history(limit=1001))) == 1001
        assert [params["page"] for params in calls] == [1, 2]
        assert all(params["pageSize"] == 1000 for params in calls)


def test_get_sonarr_history_filters_and_errors():
    cases = {
        "unknown": 0, "grabbed": 1, "seriesFolderImported": 2,
        "downloadFolderImported": 3, "downloadFailed": 4,
        "episodeFileDeleted": 5, "episodeFileRenamed": 6, "downloadIgnored": 7,
    }
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = {"totalRecords": 0, "records": []}
        for event_type, event_id in cases.items():
            assert server.get_sonarr_history(f" {event_type.upper()} ", " Ascending ") == "Empty list"
            assert get.call_args.kwargs["params"]["eventType"] == event_id
            assert get.call_args.kwargs["params"]["sortDirection"] == "ascending"
        get.reset_mock()
        assert server.get_sonarr_history("invalid") == "Error: unsupported Sonarr history event_type"
        assert server.get_sonarr_history(sort_direction="invalid").startswith("Error:")
        for limit in (0, -1, True, 1.5, "10"):
            assert server.get_sonarr_history(limit=limit) == "Error: limit must be a positive integer"
        get.assert_not_called()

        get.side_effect = RequestException("unavailable")
        assert server.get_sonarr_history() == "Error: Failed to fetch history from Sonarr: unavailable"
        get.side_effect = None
        get.return_value.json.return_value = {"totalRecords": 1, "records": []}
        assert server.get_sonarr_history() == "Error: Invalid history response from Sonarr"


def test_get_sonarr_history_mcp():
    async def check_tool():
        mcp = server._create_mcp(use_auth=False)
        server._register_tools(mcp)
        async with Client(mcp) as client:
            tool = next(tool for tool in await client.list_tools() if tool.name == "get_sonarr_history")
            assert tool.inputSchema["properties"]["event_type"]["default"] == "all"
            assert tool.inputSchema["properties"]["sort_direction"]["default"] == "descending"
            assert tool.inputSchema["properties"]["limit"]["default"] == 10
            result = await client.call_tool(
                "get_sonarr_history",
                {"event_type": "episodeFileDeleted", "sort_direction": "ascending", "limit": 5},
            )
            assert result.data == (
                "date\ttitle\tseason_number\tepisode_number\tepisode_title\tevent_type\t"
                "source_title\tquality\tdownload_id\tmessage\n"
                "2024-01-01T00:00:00Z\tDark\t1\t2\tLies\tepisodeFileDeleted\t\t\t\t"
            )

    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = {"totalRecords": 1, "records": [{
            "date": "2024-01-01T00:00:00Z", "series": {"title": "Dark"},
            "episode": {"seasonNumber": 1, "episodeNumber": 2, "title": "Lies"},
            "eventType": "episodeFileDeleted",
        }]}
        asyncio.run(check_tool())
        assert get.call_args.kwargs["params"]["eventType"] == 5
        assert get.call_args.kwargs["params"]["sortDirection"] == "ascending"
        assert get.call_args.kwargs["params"]["pageSize"] == 5


def test_get_sonarr_validation_errors():
    print("\nTesting Sonarr validation")

    previous = _set_env({"SONARR_URL": None, "SONARR_API_KEY": None})
    try:
        result = server.get_sonarr_shows()
        assert result == "Error: SONARR_URL is not set"
    finally:
        _restore_env(previous)

    previous = _set_env({"SONARR_URL": "http://localhost:8989", "SONARR_API_KEY": None})
    try:
        result = server.get_sonarr_shows()
        assert result == "Error: SONARR_API_KEY is not set"
    finally:
        _restore_env(previous)

def test_get_sonarr_shows_output_formats():
    """Short output is the default; full output preserves all series metadata."""
    shows = [
        {
            "title": "Zulu", "year": 2020, "monitored": True, "status": "continuing",
            "path": "/tv/Zulu", "seasons": [{"seasonNumber": 1}, {"seasonNumber": 2}],
            "statistics": {
                "episodeFileCount": 5, "totalEpisodeCount": 10, "sizeOnDisk": 1610612736,
            },
            "genres": ["Drama", "Mystery"], "runtime": 45, "network": "Example",
            "certification": "TV-14", "originalLanguage": {"name": "English"},
            "tvdbId": 123, "imdbId": "tt123",
        },
        {"title": "Alpha", "year": 2021, "monitored": False},
    ]
    short_output = (
        "title\tyear\tmonitored\tepisode_file_count\n"
        "Alpha\t2021\tFalse\t\nZulu\t2020\tTrue\t5"
    )
    full_output = (
        "title\tyear\tmonitored\tstatus\tpath\tseason_count\tepisode_file_count\t"
        "total_episode_count\tsize_on_disk_gb\tgenres\truntime\tnetwork\t"
        "certification\tlanguage\ttvdb_id\timdb_id\n"
        + "\t".join(["Alpha", "2021", "False", "", "", "0"] + [""] * 10)
        + "\n"
        + "\t".join([
            "Zulu", "2020", "True", "continuing", "/tv/Zulu", "2", "5", "10",
            "1.5", "Drama,Mystery", "45 min", "Example", "TV-14", "English", "123", "tt123",
        ])
    )
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = shows
        assert server.get_sonarr_shows() == short_output
        assert server.get_sonarr_shows(full_details=False) == short_output
        assert server.get_sonarr_shows(full_details=True) == full_output
        get.assert_called_with(
            "http://sonarr/api/v3/series", headers={"X-Api-Key": "test"}, timeout=20
        )
        assert get.return_value.raise_for_status.call_count == 3


def test_get_sonarr_shows_title_filter():
    """Partial title filtering works in both formats, including missing titles."""
    shows = [
        {"title": "Dark", "year": 2017},
        {"title": "Dark Matter", "year": 2024},
        {"title": "The Dark Crystal", "year": 2019},
        {"title": "Arrival", "year": 2016},
        {"year": 2000},
        {"title": None},
    ]
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = shows
        for full_details in (False, True):
            records = _parse_tsv(
                server.get_sonarr_shows(full_details=full_details, title="  dArK  ")
            )
            assert [record["title"] for record in records] == [
                "Dark", "Dark Matter", "The Dark Crystal",
            ]
            assert ("status" in records[0]) is full_details
            assert server.get_sonarr_shows(
                full_details=full_details, title="Missing"
            ) == "Empty list"
        assert len(server.get_sonarr_shows().split("\n")) - 1 == len(shows)
        assert server.get_sonarr_shows(title=None) == server.get_sonarr_shows()
        get.return_value.json.return_value = []
        assert server.get_sonarr_shows() == "Empty list"
        assert server.get_sonarr_shows(full_details=True) == "Empty list"


def test_get_sonarr_shows_title_validation():
    """Blank title filters fail explicitly without making backend requests."""
    with patch("media_stack.sonarr.requests.get") as get:
        for title in ("", "   "):
            assert server.get_sonarr_shows(title=title) == "Error: title must not be empty"
        get.assert_not_called()


def test_get_sonarr_shows_tool_schema():
    """MCP clients can request full details, title, and an optional object filter."""
    async def check_schema():
        async with Client(server.mcp) as client:
            tools = await client.list_tools()
            tool = next(tool for tool in tools if tool.name == "get_sonarr_shows")
            parameter = tool.inputSchema["properties"]["full_details"]
            assert parameter["type"] == "boolean"
            assert parameter["default"] is False
            assert "full_details" not in tool.inputSchema.get("required", [])
            title_parameter = tool.inputSchema["properties"]["title"]
            assert {"type": "string"} in title_parameter["anyOf"]
            assert title_parameter["default"] is None
            assert "title" not in tool.inputSchema.get("required", [])
            filter_parameter = tool.inputSchema["properties"]["filter"]
            assert any(item.get("type") == "object" for item in filter_parameter["anyOf"])
            assert {"type": "null"} in filter_parameter["anyOf"]
            assert filter_parameter["default"] is None
            assert "filter" not in tool.inputSchema.get("required", [])

    asyncio.run(check_schema())


def test_get_sonarr_shows_filter():
    """Each field filters raw series metadata without changing either output format."""
    shows = [
        {"title": "Zulu", "monitored": True, "statistics": {"episodeFileCount": 5},
         "genres": ["Mystery", "Drama"], "certification": "TV-MA"},
        {"title": "Alpha", "monitored": False, "statistics": {"episodeFileCount": 0},
         "genres": ["Drama"], "certification": "TV-14"},
        {"title": "Beta", "monitored": True, "statistics": {"episodeFileCount": 0},
         "genres": ["Comedy"], "certification": "TV-MA"},
        {"title": "Gamma", "monitored": False, "statistics": {"episodeFileCount": 1},
         "genres": ["Dramatic Comedy"], "certification": "TV-G"},
        {"title": "Missing"},
        {"title": "Null", "statistics": {"episodeFileCount": None},
         "genres": None, "certification": None},
    ]
    cases = [
        (None, ["Alpha", "Beta", "Gamma", "Missing", "Null", "Zulu"]),
        ({}, ["Alpha", "Beta", "Gamma", "Missing", "Null", "Zulu"]),
        ({"monitored": True}, ["Beta", "Zulu"]),
        ({"monitored": False}, ["Alpha", "Gamma"]),
        ({"has_file": True}, ["Gamma", "Zulu"]),
        ({"has_file": False}, ["Alpha", "Beta", "Missing", "Null"]),
        ({"genre": "  dRaMa  "}, ["Alpha", "Zulu"]),
        ({"genre": "dram"}, []),
        ({"certification": " tv-ma "}, ["Beta", "Zulu"]),
        ({"certification": "TV"}, []),
        ({"monitored": False, "has_file": False}, ["Alpha"]),
        ({"monitored": True, "has_file": True, "genre": "drama",
          "certification": "TV-MA"}, ["Zulu"]),
        ({"genre": "drama", "certification": "TV-G"}, []),
    ]
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = shows
        for full_details in (False, True):
            for show_filter, expected in cases:
                records = _parse_tsv(server.get_sonarr_shows(
                    full_details=full_details, filter=show_filter,
                ))
                assert [record["title"] for record in records] == expected
                if records:
                    assert ("status" in records[0]) is full_details
                    assert "has_file" not in records[0]
                    assert "episode_file_count" in records[0]
            assert server.get_sonarr_shows(
                full_details=full_details, title="alpha", filter={"monitored": True}
            ) == "Empty list"
            records = _parse_tsv(server.get_sonarr_shows(
                full_details=full_details, title=" zUL ", filter={"genre": "drama"}
            ))
            assert [record["title"] for record in records] == ["Zulu"]
            get.return_value.json.return_value = []
            assert server.get_sonarr_shows(
                full_details=full_details, filter={"has_file": False}
            ) == "Empty list"
            get.return_value.json.return_value = shows


def test_get_sonarr_shows_filter_validation():
    """Invalid filter objects fail before accessing configuration or Sonarr."""
    cases = [
        ([], "Error: filter must be a JSON object"),
        ('{"monitored": true}', "Error: filter must be a JSON object"),
        ({"year": 2020}, "Error: unsupported filter key: year"),
        ({"episode_file_count": 1}, "Error: unsupported filter key: episode_file_count"),
        ({"monitored": True, "unknown": True}, "Error: unsupported filter key: unknown"),
    ]
    for key in ("monitored", "has_file"):
        for value in ("true", "false", 0, 1, None, [], {}):
            cases.append(({key: value}, f"Error: filter.{key} must be a boolean"))
    for key in ("genre", "certification"):
        for value in ("", "   ", True, 1, None, [], {}):
            cases.append(({key: value}, f"Error: filter.{key} must be a non-empty string"))
    with (
        patch("media_stack.sonarr.get_sonarr_config") as config,
        patch("media_stack.sonarr.requests.get") as get,
    ):
        for show_filter, expected in cases:
            assert server.get_sonarr_shows(filter=show_filter) == expected
        config.assert_not_called()
        get.assert_not_called()


def test_get_sonarr_shows_filter_mcp():
    """The registered tool accepts JSON object filters and rejects invalid fields."""
    async def check_filter():
        async with Client(server.mcp) as client:
            result = await client.call_tool("get_sonarr_shows", {
                "filter": {"monitored": True, "has_file": True,
                           "genre": "drama", "certification": "TV-MA"},
            })
            assert result.data == "title\tyear\tmonitored\tepisode_file_count\nZulu\t\tTrue\t5"
            for show_filter, expected in [
                ({"unknown": True}, "Error: unsupported filter key: unknown"),
                ({"monitored": "true"}, "Error: filter.monitored must be a boolean"),
                ({"has_file": 1}, "Error: filter.has_file must be a boolean"),
            ]:
                result = await client.call_tool("get_sonarr_shows", {"filter": show_filter})
                assert result.data == expected

    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
    ):
        get.return_value.json.return_value = [
            {"title": "Zulu", "monitored": True, "statistics": {"episodeFileCount": 5},
             "genres": ["Drama"], "certification": "TV-MA"},
            {"title": "Alpha", "monitored": False},
        ]
        asyncio.run(check_filter())
        assert get.call_count == 1


def test_get_sonarr_shows():
    print("\nTesting Sonarr shows list")
    result_tsv = server.get_sonarr_shows()
    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0, "Expected at least one show in Sonarr"
    print(f"Retrieved {len(records)} shows from Sonarr")
    print("Sample show:", records[0])
    assert list(records[0]) == ["title", "year", "monitored", "episode_file_count"]


def test_get_sonarr_quality_profiles():
    print("\nTesting Sonarr quality profiles list")

    result_tsv = server.get_sonarr_quality_profiles()

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} quality profiles from Sonarr")
    print("Sample quality profile:", records[0])
    assert "id" in records[0]
    assert "name" in records[0]


def test_get_sonarr_root_folders():
    print("\nTesting Sonarr root folders list")

    result_tsv = server.get_sonarr_root_folders()

    assert not result_tsv.startswith("Error:"), f"Tool returned an error: {result_tsv}"
    records = _parse_tsv(result_tsv)
    assert len(records) > 0
    print(f"Retrieved {len(records)} root folders from Sonarr")
    print("Sample root folder:", records[0])
    assert "id" in records[0]
    assert "path" in records[0]


def test_add_sonarr_show_validation_errors():
    print("\nTesting Sonarr add show validation")

    previous = _set_env({"SONARR_URL": None, "SONARR_API_KEY": None})
    try:
        result = server.add_sonarr_show("Dark", "/tv", 1, 1)
        assert result == "Error: SONARR_URL is not set"
    finally:
        _restore_env(previous)

    previous = _set_env({"SONARR_URL": "http://localhost:8989", "SONARR_API_KEY": "test"})
    try:
        result = server.add_sonarr_show("   ", "/tv", 1, 1)
        assert result == "Error: show_query must not be empty"

        result = server.add_sonarr_show("Dark", "   ", 1, 1)
        assert result == "Error: root_folder_path must not be empty"

        result = server.add_sonarr_show("Dark", "/tv", 1, -1)
        assert result == "Error: season_number_to_monitor must be greater than or equal to 0"
    finally:
        _restore_env(previous)


def test_delete_sonarr_show_excludes_import_lists():
    """Deleting a show excludes it from import lists regardless of file removal."""
    for kwargs, delete_files in [({}, True), ({"delete_files": True}, True), ({"delete_files": False}, False)]:
        with (
            patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
            patch("media_stack.sonarr.requests.get") as get,
            patch("media_stack.sonarr.requests.delete") as delete,
        ):
            get.return_value.json.return_value = [{"id": 42, "title": "Dark"}]
            result = server.delete_sonarr_show("  Dark  ", **kwargs)
            assert result == f"Deleted Sonarr show 'Dark' (delete_files={delete_files})"
            get.assert_called_once_with(
                "http://sonarr/api/v3/series/lookup",
                params={"term": "Dark"},
                headers={"X-Api-Key": "test"},
                timeout=20,
            )
            delete.assert_called_once_with(
                "http://sonarr/api/v3/series/42",
                params={"deleteFiles": str(delete_files).lower(), "addImportListExclusion": "true"},
                headers={"X-Api-Key": "test"},
                timeout=20,
            )
            delete.return_value.raise_for_status.assert_called_once_with()


def test_delete_sonarr_show_request_failure():
    """A failed deletion must not report success."""
    with (
        patch("media_stack.sonarr.get_sonarr_config", return_value=("http://sonarr", "test")),
        patch("media_stack.sonarr.requests.get") as get,
        patch("media_stack.sonarr.requests.delete") as delete,
    ):
        get.return_value.json.return_value = [{"id": 42, "title": "Dark"}]
        delete.return_value.raise_for_status.side_effect = RequestException("Deletion failed")
        assert server.delete_sonarr_show("Dark") == (
            "Error: Failed to delete show from Sonarr: Deletion failed"
        )


def test_delete_sonarr_show_validation_errors():
    print("\nTesting Sonarr delete show validation")

    previous = _set_env({"SONARR_URL": None, "SONARR_API_KEY": None})
    try:
        result = server.delete_sonarr_show("Dark")
        assert result == "Error: SONARR_URL is not set"
    finally:
        _restore_env(previous)

    previous = _set_env({"SONARR_URL": "http://localhost:8989", "SONARR_API_KEY": "test"})
    try:
        result = server.delete_sonarr_show("   ")
        assert result == "Error: show_query must not be empty"
    finally:
        _restore_env(previous)


if __name__ == "__main__":
    load_dotenv("test.env")
    tests = [
        test_media_source_tools,
        test_valid_toolsets,
        test_get_floppy_latest_high_rated_movies_validation_errors,
        test_get_floppy_popular_movies_validation_errors,
        test_get_floppy_watched_movies_validation_errors,
        test_get_floppy_watched_tv_seasons_validation_errors,
        test_get_floppy_watched_tv_seasons_grouping,
        test_get_floppy_watched_tv_seasons_pagination,
        test_get_floppy_watched_tv_seasons_empty_and_invalid,
        test_get_floppy_watched_tv_seasons_details_errors,
        test_get_floppy_watched_history,
        test_get_floppy_watched_history_errors,
        test_media_tracker_date_ranges,
        test_get_floppy_watched_tv_seasons_tool_schema,
        test_parse_toolsets_handles_whitespace,
        test_parse_toolsets_invalid,
        test_compute_tags_to_disable_default,
        test_compute_tags_to_disable_with_trakt,
        test_compute_tags_to_disable_with_radarr,
        test_compute_tags_to_disable_with_sonarr,
        test_compute_tags_to_disable_both,
        test_compute_tags_to_disable_handles_whitespace,
        test_compute_tags_to_disable_returns_fresh_set,
        test_check_trakt_profile_privacy,
        test_get_trakt_public_watched_movies,
        test_get_trakt_public_liked_movies,
        test_get_trakt_public_liked_shows,
        test_get_trakt_public_disliked_movies,
        test_get_trakt_latest_high_rated_movies,
        test_get_trakt_latest_high_rated_shows,
        test_get_trakt_popular_movies,
        test_get_trakt_trending_movies,
        test_get_trakt_trending_shows,
        test_get_trakt_popular_shows,
        test_search_trakt_movie_by_title,
        test_search_trakt_show_by_title,
        test_trakt_media_details,
        test_trakt_media_details_errors,
        test_trakt_media_details_slug_and_missing_fields,
        test_tmdb_media_details_routing,
        test_get_radarr_movies,
        test_get_radarr_history,
        test_get_radarr_history_pagination,
        test_get_radarr_history_filters_and_errors,
        test_get_radarr_history_mcp,
        test_get_radarr_movies_output_formats,
        test_get_radarr_movies_empty_formats,
        test_get_radarr_movies_tool_schema,
        test_get_radarr_movies_title_filter,
        test_get_radarr_movies_title_validation,
        test_get_radarr_movies_filter,
        test_get_radarr_movies_filter_validation,
        test_get_radarr_movies_filter_mcp,
        test_get_radarr_quality_profiles,
        test_get_radarr_root_folders,
        test_delete_radarr_movie_excludes_import_lists,
        test_delete_radarr_movie_request_failure,
        test_get_sonarr_validation_errors,
        test_get_sonarr_history,
        test_get_sonarr_history_pagination,
        test_get_sonarr_history_filters_and_errors,
        test_get_sonarr_history_mcp,
        test_get_sonarr_shows,
        test_get_sonarr_shows_output_formats,
        test_get_sonarr_shows_title_filter,
        test_get_sonarr_shows_title_validation,
        test_get_sonarr_shows_tool_schema,
        test_get_sonarr_shows_filter,
        test_get_sonarr_shows_filter_validation,
        test_get_sonarr_shows_filter_mcp,
        test_get_sonarr_quality_profiles,
        test_get_sonarr_root_folders,
        test_add_sonarr_show_validation_errors,
        test_delete_sonarr_show_validation_errors,
        test_delete_sonarr_show_excludes_import_lists,
        test_delete_sonarr_show_request_failure,
        test_get_trakt_public_watched_shows,
        test_get_trakt_public_watched_shows_validation_errors,
    ]

    if os.getenv("FLOPPY_URL") and os.getenv("FLOPPY_API_KEY"):
        tests.append(test_get_floppy_latest_high_rated_movies)

    passed = 0
    failed = 0

    print(f"{YELLOW}Running {len(tests)} test cases...{RESET}")
    for test_func in tests:
        ok, error, tb_text = _run_test_case(test_func)
        if ok:
            passed += 1
            print(f"{GREEN}{PASS_ICON} PASS{RESET} {test_func.__name__}")
        else:
            failed += 1
            print(f"{RED}{FAIL_ICON} FAIL{RESET} {test_func.__name__}")
            print(f"{RED}  -> {error}{RESET}")
            if tb_text:
                print(f"{RED}{tb_text}{RESET}")

    print("\n" + "=" * 60)
    print(f"Summary: passed={passed}, failed={failed}, total={len(tests)}")
    if failed == 0:
        print(f"{GREEN}All test cases passed.{RESET}")
    else:
        print(f"{RED}Some test cases failed. See logs above.{RESET}")
