# MCP Media Stack

FastMCP server that exposes media tools backed by Trakt, TMDB, Radarr, and Sonarr.

## Tools

### Media Tracker Tools (Trakt & Floppy)

The following tools are always registered and automatically route to the configured media tracker via the `TRACKED_MEDIA_SOURCE` environment variable (defaults to `floppy`):

- `get_tracked_media_source()` - Return the tracker source as TSV (`source`: `floppy` or `trakt`)
- `get_watched_movies(days=30, limit=200, username=None, start_date=None, end_date=None)` - List watched movies
- `get_watched_tv_seasons(days=30, limit=200, username=None, start_date=None, end_date=None)` - List watched TV seasons
- `get_liked_movies(threshold_user_rating=7, days=30, limit=50, username=None, start_date=None, end_date=None)` - List liked movies
- `get_liked_tv_seasons(threshold_user_rating=8, days=30, limit=50, username=None, start_date=None, end_date=None)` - List liked TV seasons
- `get_disliked_movies(days=30, limit=50, username=None, start_date=None, end_date=None)` - List disliked movies
- `get_disliked_tv_seasons(days=30, limit=50, start_date=None, end_date=None)` - List disliked TV seasons (Floppy only)

The optional `start_date` and `end_date` parameters accept inclusive `YYYY-MM-DD` dates and must be provided together. When supplied, they take precedence over `days`.

**Configuration:**
```bash
# Use Trakt (default is floppy)
export TRACKED_MEDIA_SOURCE=trakt

# Use Floppy (default)
export TRACKED_MEDIA_SOURCE=floppy
```

### Media Discovery Tools (TMDB & Trakt)

The following tools are always registered and automatically route to the configured discovery source via the `MEDIA_DISCOVERY_SOURCE` environment variable (defaults to `tmdb`):

- `get_media_discovery_source()` - Return the discovery source as TSV (`source`: `tmdb` or `trakt`)
- `get_trending_movies(limit=50)` - List trending movies
- `get_trending_shows(limit=50)` - List trending TV shows
- `get_popular_movies(limit=50)` - List popular movies
- `get_popular_shows(limit=50)` - List popular TV shows
- `get_high_rated_movies(days=30, threshold_rating=7, limit=50)` - List high-rated movies
- `get_high_rated_shows(days=30, threshold_rating=7, limit=50)` - List high-rated TV shows
- `search_movie_by_title(title, year=None, limit=5)` - Search movies by title
- `search_tv_show_by_title(title, year=None, limit=5)` - Search TV shows by title
- `get_movie_details(media_id)` - Get movie details
- `get_tv_show_details(media_id)` - Get TV show details

For detail lookups, `media_id` is a TMDB ID when using TMDB, or a Trakt ID
or slug when using Trakt. Trakt search results include `trakt_id`. Trakt
detail output differs from TMDB and uses Trakt ratings and genre names.
Trakt movie details return `title`, `year`, `release_date`, `runtime`,
`average_rating`, `vote_count`, `genre`, `certification`, `language`,
`overview`, `trakt_id`, `tmdb_id`, and `imdb_id`. Trakt show details return
`title`, `year`, `first_aired`, `runtime`, `average_rating`, `vote_count`,
`aired_episodes`, `genre`, `certification`, `language`, `network`, `status`,
`overview`, `trakt_id`, `tmdb_id`, `imdb_id`, and `tvdb_id`. Runtime is in minutes.

**Configuration:**
```bash
# Use TMDB (default)
export MEDIA_DISCOVERY_SOURCE=tmdb

# Use Trakt
export MEDIA_DISCOVERY_SOURCE=trakt
```

### Trakt-Specific Tools

These tools are only available when using Trakt:

- `check_trakt_profile_privacy(username=None)` - Check profile privacy (requires TRAKT_CLIENT_ID; only registered if TRACKED_MEDIA_SOURCE or MEDIA_DISCOVERY_SOURCE is set to "trakt")

### TMDB Discovery Functions (merged into Media Discovery)

The TMDB discovery functions have been consolidated into the Media Discovery tools above and automatically route based on `MEDIA_DISCOVERY_SOURCE`:

- When `MEDIA_DISCOVERY_SOURCE=tmdb` (default), all discovery tools use TMDB APIs
- When `MEDIA_DISCOVERY_SOURCE=trakt`, discovery tools use Trakt APIs

TMDB-powered discovery includes:
- `get_tmdb_latest_high_rated_movies(days=30, threshold_rating=7, limit=50)` - High-rated recent movies
- `get_tmdb_latest_high_rated_shows(days=30, threshold_rating=7, limit=50)` - High-rated recent TV shows
- `get_tmdb_trending_movies(limit=50, time_window=week)` - Trending movies
- `get_tmdb_trending_shows(limit=50, time_window=week)` - Trending TV shows
- `get_tmdb_popular_movies(limit=50)` - Popular movies
- `get_tmdb_popular_shows(limit=50)` - Popular TV shows
- `search_tmdb_movie_by_title(title, year=None, limit=5)` - Search movies
- `search_tmdb_tv_show_by_title(title, year=None, limit=5)` - Search shows
- `get_tmdb_movie_details(tmdb_id)` - Movie details by TMDB ID
- `get_tmdb_tv_show_details(tmdb_id)` - TV show details by TMDB ID

All TMDB functions include automatic retry logic (10 attempts with exponential backoff) to handle transient API failures. Pagination loops until the limit is reached or all pages are exhausted.

`get_tmdb_latest_high_rated_shows()` and `get_tmdb_trending_shows()` fetch the latest season air date for each show, requiring an additional API call per show. This is useful for discovering shows with recent season releases.

Output format is TSV:
- **Movies:** `title`, `release_date`, `average_rating`, `vote_count`, `popularity`, `genre_ids`, `original_language`, `overview`, `tmdb_id`
- **TV:** `name`, `latest_air_date`, `average_rating`, `vote_count`, `popularity`, `genre_ids`, `original_language`, `overview`, `tmdb_id`
- **Details:** Additional fields like `runtime`, `budget`, `revenue`, `number_of_seasons`, `number_of_episodes`

- `get_radarr_movies(full_details=False, title=None, filter=None)`
- `get_radarr_history(event_type="all", sort_direction="descending", limit=10)`
- `get_radarr_quality_profiles()`
- `get_radarr_root_folders()`
- `add_radarr_movie(movie_query, root_folder_path, quality_profile_id)`
- `delete_radarr_movie(movie_query, delete_files=True)`
- `get_radarr_current_downloads()`

### Sonarr Tools

- `get_sonarr_shows(full_details=False, title=None, filter=None)`
- `get_sonarr_history(event_type="all", sort_direction="descending", limit=10)`
- `get_sonarr_quality_profiles()`
- `get_sonarr_root_folders()`
- `add_sonarr_show(show_query, root_folder_path, quality_profile_id, season_number_to_monitor)`
- `delete_sonarr_show(show_query, delete_files=True)`
- `get_sonarr_current_downloads()`

`get_radarr_movies()` returns short TSV rows containing only `title`, `year`,
`monitored`, and `has_file`. Pass `full_details=True` to include all existing
metadata: status, file path, file size, quality, genres, runtime, certification,
TMDb ID, and IMDb ID.
Optionally pass `title="Dune"` to return case-insensitive partial title matches
(for example, `Dune` and `Dune: Part Two`), ignoring surrounding whitespace in the
filter. Omit `title` to return the entire library. An empty or
whitespace-only title returns an error; no matches returns `Empty list`.

Optionally pass a JSON/dict object as `filter`, for example:

```json
{"monitored": true, "has_file": true, "genre": "romance", "certification": "R"}
```

Only these four keys are allowed, and each is optional. `monitored` and `has_file`
must be booleans; `genre` and `certification` must be non-empty strings.
All supplied fields must match (AND), together with any `title` filter.
Genre matches one complete genre in the movie's genres; certification matches
the complete rating. Both ignore case and surrounding whitespace.
Omitting `filter`, passing `null`/`None`, or passing `{}` leaves the library
unfiltered apart from any `title` filter. Invalid keys or values return an error.
Filtering works with both short and full output; no matches returns `Empty list`.

`get_radarr_history()` returns TSV rows with `date`, `title`, `event_type`,
`source_title`, `quality`, `download_id`, and `message`. It defaults to
all event types in newest-first order, with at most 10 results. Set `limit`
to a positive integer to change the number returned.
Set `event_type` to `downloadFolderImported` for downloaded file imports, or
to `grabbed`, `downloadFailed`, `movieFileDeleted`,
`movieFolderImported`, `movieFileRenamed`, `downloadIgnored`, `unknown`, or
`all` for other history, and `sort_direction="ascending"` for oldest first.
Values are case-insensitive and ignore surrounding whitespace. The tool fetches
pages up to the requested limit; no matches return `Empty list`. Import dates reflect Radarr's
retained history and can be unavailable after history is cleared or a movie is
deleted and re-added.

`get_sonarr_history()` returns TSV rows with `date`, series `title`,
`season_number`, `episode_number`, `episode_title`, `event_type`, `source_title`,
`quality`, `download_id`, and `message`. It defaults to all events, newest first,
with at most 10 results; set `limit` to a positive integer to change that.
Set `event_type` to `grabbed`, `seriesFolderImported`, `downloadFolderImported`,
`downloadFailed`, `episodeFileDeleted`, `episodeFileRenamed`, `downloadIgnored`,
`unknown`, or `all`. Set `sort_direction="ascending"` for oldest first.
Values are case-insensitive and ignore surrounding whitespace. The tool fetches
pages up to the requested limit; no matches return `Empty list`. Import dates
reflect retained Sonarr history and may be unavailable if history was removed.

`get_tmdb_latest_high_rated_movies()` and `get_tmdb_latest_high_rated_shows()` 
fetch recent high-rated content from TMDB with automatic retry logic (10 attempts 
with exponential backoff) to handle intermittent API failures. Both tools filter 
by release date, minimum vote average (≥7), and vote count (≥50), sorted by 
popularity. Pagination loops until the limit is reached or all pages are exhausted.

`get_tmdb_latest_high_rated_shows()` filters TV shows by their latest season 
premiere date, requiring an extra API call per show to determine the most recent 
season's air date. This is useful for discovering shows with recent season releases.

`get_tmdb_trending_movies()` fetches trending movies from TMDB for the specified 
time window (day or week). It includes automatic retry logic (10 attempts with 
exponential backoff) and pagination until the limit is reached or all pages are 
exhausted.

`get_tmdb_trending_shows()` fetches trending TV shows from TMDB for the specified 
time window (day or week), including the latest season air date. It includes 
automatic retry logic (10 attempts with exponential backoff) and pagination until 
the limit is reached or all pages are exhausted.

Output is TSV format. Movies output: `title`, `release_date`, `average_rating`, 
`vote_count`, `popularity`, `genre_ids`, `original_language`, `overview`, `tmdb_id`. 
TV output: `name`, `latest_air_date`, `average_rating`, `vote_count`, `popularity`, 
`genre_ids`, `original_language`, `overview`, `tmdb_id`.

- `get_radarr_movies(full_details=False, title=None, filter=None)`
- `get_radarr_history(event_type="all", sort_direction="descending", limit=10)`
- `get_radarr_quality_profiles()`
- `get_radarr_root_folders()`
- `add_radarr_movie(movie_query, root_folder_path, quality_profile_id)`
- `delete_radarr_movie(movie_query, delete_files=True)`
- `get_radarr_current_downloads()`
- `get_sonarr_shows(full_details=False, title=None, filter=None)`
- `get_sonarr_history(event_type="all", sort_direction="descending", limit=10)`
- `get_sonarr_quality_profiles()`
- `get_sonarr_root_folders()`
- `add_sonarr_show(show_query, root_folder_path, quality_profile_id, season_number_to_monitor)`
- `delete_sonarr_show(show_query, delete_files=True)`
- `get_sonarr_current_downloads()`ing missing or null counts. The existing output columns remain
unchanged in both short and full formats.

## Prerequisites

- Python 3.11+ (for local run) or Docker (for container run)
- Trakt API client ID

## Environment variables

### Using .env file (recommended)

The server automatically loads environment variables from a `.env` file in the project root directory if it exists. This is the recommended way to manage configuration:

1. Copy `test.env.example` to `.env`:
   ```bash
   cp test.env.example .env
   ```

2. Edit `.env` and add your configuration:
   ```
   TRACKED_MEDIA_SOURCE=floppy
   MEDIA_DISCOVERY_SOURCE=tmdb
   TRAKT_CLIENT_ID=your_trakt_client_id
   TRAKT_USERNAME=your_trakt_username
   TMDB_API_KEY=your_tmdb_api_token
   RADARR_URL=http://localhost:7878
   RADARR_API_KEY=your_api_key
   SONARR_URL=http://localhost:8989
   SONARR_API_KEY=your_api_key
   FLOPPY_URL=http://localhost:8000
   FLOPPY_API_KEY=your_api_key
   MCP_AUTH_TOKEN=your_auth_token_10chars_min
   DISABLE_TOOLSETS=
   ```

3. Run the server - it will automatically load variables from `.env`:
   ```bash
   python server.py
   ```

**Note:** If `.env` doesn't exist, the server starts normally and uses system environment variables instead.

### Available environment variables

Set the following as needed (via `.env` file or system environment):
- `TRACKED_MEDIA_SOURCE` (media tracker for watched/liked/disliked tools: `floppy` or `trakt`, defaults to `floppy`)
- `MEDIA_DISCOVERY_SOURCE` (discovery source for trending/search/popular/high-rated tools: `tmdb` or `trakt`, defaults to `tmdb`)

- `TRAKT_CLIENT_ID` (required for Trakt tools)
- `TRAKT_USERNAME` (optional default username if `username` tool argument is omitted)
- `TMDB_API_KEY` (required for TMDB tools; use ****** format)
- `RADARR_URL` (required for Radarr tools)
- `RADARR_API_KEY` (required for Radarr tools)
- `SONARR_URL` (required for Sonarr tools)
- `SONARR_API_KEY` (required for Sonarr tools)
- `FLOPPY_URL` (Floppy instance base URL, required for Floppy tools)
- `FLOPPY_API_KEY` (required for Floppy tools; needs `watchlist:read` scope)
- `MCP_AUTH_TOKEN` (optional authentication token for streamable-http transport; minimum 10 characters with at least 2 lowercase, 2 uppercase, and 2 digits)
- `DISABLE_TOOLSETS` (optional comma-separated list of toolsets to disable at startup, e.g. `radarr,tmdb,trakt`)


## Quick start (Docker)

Build image:

```bash
docker build -t mcp-media-stack:latest .
```

Run container (port 8000):

```bash
docker run --rm -p 8000:8000 \
  -e TRACKED_MEDIA_SOURCE=floppy \
  -e MEDIA_DISCOVERY_SOURCE=tmdb \
  -e TRAKT_CLIENT_ID=your_trakt_client_id \
  -e TRAKT_USERNAME=your_trakt_username \
  -e TMDB_API_KEY=your_tmdb_api_token \
  -e DISABLE_TOOLSETS=radarr \
  --name mcp-media-stack \
  mcp-media-stack:latest
```

### Using different media trackers with Docker

Set the `TRACKED_MEDIA_SOURCE` and `MEDIA_DISCOVERY_SOURCE` environment variables:

```bash
# Use Floppy for tracking and TMDB for discovery (default)
docker run --rm -p 8000:8000 \
  -e TRACKED_MEDIA_SOURCE=floppy \
  -e MEDIA_DISCOVERY_SOURCE=tmdb \
  -e FLOPPY_URL=your_floppy_url \
  -e FLOPPY_API_KEY=your_floppy_api_key \
  -e TMDB_API_KEY=your_tmdb_api_token \
  --name mcp-media-stack \
  mcp-media-stack:latest

# Use Trakt for both tracked media and discovery
docker run --rm -p 8000:8000 \
  -e TRACKED_MEDIA_SOURCE=trakt \
  -e MEDIA_DISCOVERY_SOURCE=trakt \
  -e TRAKT_CLIENT_ID=your_trakt_client_id \
  -e TRAKT_USERNAME=your_trakt_username \
  --name mcp-media-stack \
  mcp-media-stack:latest

# Mix: Floppy for tracking, Trakt for discovery
docker run --rm -p 8000:8000 \
  -e TRACKED_MEDIA_SOURCE=floppy \
  -e MEDIA_DISCOVERY_SOURCE=trakt \
  -e FLOPPY_URL=your_floppy_url \
  -e FLOPPY_API_KEY=your_floppy_api_key \
  -e TRAKT_CLIENT_ID=your_trakt_client_id \
  --name mcp-media-stack \
  mcp-media-stack:latest
```

## Publishing Docker images

The GitHub Actions workflow publishes two Docker Hub images whenever a Git tag
is pushed:

- `<image>:aarch64-<tag>` for `linux/arm64`
- `<image>:amd64-<tag>` for `linux/amd64`

Configure these repository secrets under **Settings > Secrets and variables >
Actions**:

- `DOCKERHUB_USERNAME`: Docker Hub login username.
- `DOCKERHUB_TOKEN`: Docker Hub access token with write permission for the image
  repository.

By default, `<image>` is `<DOCKERHUB_USERNAME>/media-stack-mcp`. To publish to a
different repository or organization, set the repository variable
`DOCKERHUB_IMAGE` to the full Docker Hub image name (for example,
`my-org/media-stack-mcp`, without a tag). The Docker Hub account must have write
access to that repository.

For example, pushing the Git tag `v1.0.0` publishes
`<image>:aarch64-v1.0.0` and `<image>:amd64-v1.0.0`:

```bash
git tag v1.0.0
git push origin v1.0.0
```

Git tags must produce valid Docker image tags when prefixed with `aarch64-` or
`amd64-` (use letters, digits, dots, underscores, and hyphens, with at most 120
characters in the Git tag).

## Quick start (.env file)

Create `.env`:

```env
TRAKT_CLIENT_ID=your_trakt_client_id
TRAKT_USERNAME=your_trakt_username
TMDB_API_KEY=your_tmdb_api_token
DISABLE_TOOLSETS=radarr
```

Run with env file:

```bash
docker run --rm -p 8000:8000 \
  --env-file .env \
  --name mcp-media-stack \
  mcp-media-stack:latest
```

## Local run (without Docker)

```bash
python -m pip install -r requirements.txt
python server.py --host 0.0.0.0 --port 8000 --transport streamable-http
```

### Using different media trackers

To use different media trackers, set the `TRACKED_MEDIA_SOURCE` and `MEDIA_DISCOVERY_SOURCE` environment variables:

```bash
# Use Floppy for both (default)
python server.py --host 0.0.0.0 --port 8000 --transport streamable-http

# Use Trakt for both
TRACKED_MEDIA_SOURCE=trakt MEDIA_DISCOVERY_SOURCE=trakt python server.py --host 0.0.0.0 --port 8000 --transport streamable-http

# Mix: Floppy for tracking, Trakt for discovery
TRACKED_MEDIA_SOURCE=floppy MEDIA_DISCOVERY_SOURCE=trakt python server.py --host 0.0.0.0 --port 8000 --transport streamable-http
```

## SSE mode

The default transport is Streamable HTTP, with the MCP endpoint at `http://localhost:8000/mcp`.
To use SSE instead:

```bash
python server.py --host 0.0.0.0 --port 8000 --transport sse
```

Configure your MCP client to use SSE with the URL `http://localhost:8000/sse`.

For Docker, override the default command:

```bash
docker run --rm -p 8000:8000 \
  --env-file .env \
  --name mcp-media-stack \
  mcp-media-stack:latest python server.py --transport sse
```

## Bearer token authentication (Streamable HTTP only)

When using the Streamable HTTP transport (default), you can optionally enable bearer token authentication by setting the `MCP_AUTH_TOKEN` environment variable.

**Token requirements:**
- At least 10 characters long
- At least 2 lowercase letters
- At least 2 uppercase letters
- At least 2 digits

If the environment variable is not set or is empty, the server will accept requests without authentication.

Example token: `MySecurePass123`

Set the token in your `.env` file:

```bash
MCP_AUTH_TOKEN=MySecurePass123
```

Then configure your MCP client to send the bearer token in the `Authorization` header:

```
Authorization: Bearer MySecurePass123
```

For Docker:

```bash
docker run --rm -p 8000:8000 \
  --env MCP_AUTH_TOKEN=MySecurePass123 \
  --name mcp-media-stack \
  mcp-media-stack:latest
```

## Disabling tool groups

You can disable entire groups of related tools at startup using the `DISABLE_TOOLSETS` environment variable. This is useful when you only want to expose Trakt tools or Radarr tools, not both.

Available toolset names:

- `floppy`: All Floppy tools (`get_floppy_watched_movies`, `get_floppy_watched_tv_seasons`, `get_floppy_liked_movies`, `get_floppy_liked_tv_seasons`, `get_floppy_disliked_movies`, `get_floppy_disliked_tv_seasons`, `get_floppy_trending_movies`, `search_floppy_movie_by_title`, `search_floppy_tv_show_by_title`)
- `trakt`: All Trakt tools (profile, watched, liked, disliked, latest high-rated, popular, trending, search)
- `radarr`: All Radarr tools (list, quality, root folders, add, delete, downloads)
- `sonarr`: Sonarr tools (`get_sonarr_shows`, `get_sonarr_quality_profiles`, `get_sonarr_root_folders`, `add_sonarr_show`, `delete_sonarr_show`, `get_sonarr_current_downloads`)

Examples:

```bash
# Default: all tools enabled (only 'deprecated' tag is disabled)
python server.py

# Disable all Trakt tools (only Radarr tools are available)
DISABLE_TOOLSETS=trakt python server.py

# Disable all Radarr tools (only Trakt tools are available)
DISABLE_TOOLSETS=radarr python server.py

# Disable both (no tools available — mostly useful for testing)
DISABLE_TOOLSETS=radarr,trakt python server.py
```

Passing an invalid toolset name produces an error at startup:

```bash
DISABLE_TOOLSETS=invalid_name python server.py
# error: invalid toolset: 'invalid_name'. Valid options: floppy, radarr, sonarr, trakt
```

> **Note:** The `deprecated` tag is always disabled internally and reserved for future use.

## Test scripts

Two test scripts are included:

- `test_server.py`: integration and CLI tests for server behavior and tool functions.
- `test_mcp_http.py`: Streamable HTTP MCP handshake and optional tool-call smoke test.

- Create your test env file:

```bash
cp test.env.example test.env
```

- Fill in credentials and test inputs in `test.env`.

- Run tests (requires `pytest`):

```bash
# Run all tests
python -m pytest test_server.py -v

# Or run directly
python test_server.py
```

Run the HTTP smoke test against a running MCP server:

```bash
# List tools after initialize/initialized handshake
python test_mcp_http.py --url http://localhost:8000/mcp

# Call a specific tool with JSON arguments
python test_mcp_http.py \
  --url http://localhost:8000/mcp \
  --tool get_floppy_watched_movies \
  --arguments '{"days": 7, "limit": 5}'
```

`test_server.py` automatically loads `test.env` and runs test functions sequentially.

## Operational commands

View logs:

```bash
docker logs -f mcp-media-stack
```

List running containers:

```bash
docker ps
```

Stop container:

```bash
docker stop mcp-media-stack
```

## Notes

- Default server bind is `0.0.0.0:8000`.
- Trakt tools support passing `username` directly or using `TRAKT_USERNAME` as fallback.
- `get_trakt_public_watched_movies` defaults to the last 30 days.
- `get_floppy_watched_movies` reads the authenticated user's movie history for the last `days` dates, returning completed entries only, newest first, up to `limit` (maximum 200). Repeat plays are represented by Floppy's `play_count`. The history endpoint requires a Floppy API key with watchlist read access.
- `get_floppy_watched_tv_seasons` reads all pages of TV episode history (`media_type=tv`) in the requested date window and groups completed episodes by provider show ID and season. It returns TSV columns `title`, `season_number`, `watched_episode_count`, `total_episode_count`, and `latest_watched_at`, newest first. Rewatched episodes count once per season; watched counts refer only to the date window, not lifetime progress or full-season completion. Season details (`/api/v1/media/tv/{source}/{media_id}/{season_number}/`) supply the total count via `max_progress`. `limit` caps season rows (1-200), not fetched history entries. Both endpoints require watchlist read access. No matching episodes returns `Empty list`; request failures or invalid history/season details return an `Error:` string.
- `get_floppy_liked_movies` and `get_floppy_liked_tv_seasons` read rated, completed movies/TV seasons in the requested date window and then filter using the `threshold_user_rating` argument before applying the final `limit`. Returns TSV with title, year, ratings (imdb_rating, provider_rating, user_rating), genres, completed_date, certification, language, and overview.
- `get_floppy_disliked_movies` and `get_floppy_disliked_tv_seasons` read rated, completed movies/TV seasons in the requested date window and then filter using the `threshold_user_rating` argument before applying the final `limit`. Returns TSV with the same fields as the liked variants.
- `get_floppy_trending_movies` returns up to 20 entries from Floppy discover data (`trending_right_now`) and enriches each result with detailed metadata.
- `search_floppy_movie_by_title` uses Floppy search and then enriches each result with detailed metadata.
- `search_floppy_tv_show_by_title` uses Floppy search for TV shows and then enriches each result with detailed metadata. Returns TSV with title, year, status, rating, genres, certification, language, overview, and source.
- Trakt tools return condensed movie metadata including title, release date, ratings, genres, and certification.
- `add_radarr_movie` looks up the movie by query string, then adds it with monitor set to movie only, minimum availability set to released, and search enabled.
- `delete_radarr_movie` looks up the movie by query string before deleting it and always adds an import-list exclusion so lists cannot automatically add it back. Media files are deleted by default; set `delete_files=False` to keep them on disk.
- `get_radarr_current_downloads` reports queue items whose status is `downloading`, including progress percent and time-left fields when Radarr provides them.
- `add_sonarr_show` adds a series and monitors only the requested season, not all seasons.
- `delete_sonarr_show` looks up a series by query string before deleting it and always adds an import-list exclusion so lists cannot automatically add it back. Media files are deleted by default; set `delete_files=False` to keep them on disk.
- `get_sonarr_current_downloads` reports queue items whose status is `downloading`, including progress percent and time-left fields when Sonarr provides them.
