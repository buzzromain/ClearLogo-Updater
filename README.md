# Plex ClearLogo Updater Scripts

This fork adds season artwork to the Plex ClearLogo Updater scripts:

- **clearlogo.py**: Interactive artwork updater for movies, entire shows, one season, or all seasons, using image URLs or local files.
- **local-clearlogo.py**: Bulk updater for movie/show logos, with optional season artwork from local files.
- **plex_artwork.py**: Shared targeting, upload, HTTP fallback, locking and metadata verification.

**Season clear logos are experimental and are not officially supported by Plex.** A successful HTTP upload is not proof that Plex clients will display the new logo. See [Plex support and verification](#plex-support-and-verification).

---

## Scripts Overview

### 1. `clearlogo.py` – Interactive Logo Updater

A command-line Python script that allows you to easily update the logo (often called ClearLogo) image or other artwork for TV shows, seasons or movies in your Plex Media Server library by providing an image URL or a local file. It uses the `plexapi` library and an interactive prompt system.

![image](https://github.com/user-attachments/assets/bf2c4051-c6bc-407b-aa5d-0ee3164bfd7c)
![image](https://i.imgur.com/nlSvSGi.jpeg)

#### Features

* Interactive command-line interface.
* Connects to your Plex server securely using URL and token.
* Reads configuration from a simple `config.json` file (keeps your token out of the script).
* Searches for TV shows and Movies by name and optional year from all libraries.
* Partial matches for Shows (e.g., type "Planet" for "Planet Earth").
* Handles cases where multiple shows match the search.
* Requires user confirmation before applying changes.
* Updates `clearLogo` (default), `poster` (`thumb`), `art`, `squareArt` or `banner`.
* Loops automatically after success or failure, allowing updates to multiple shows in one session.
* Basic error handling for connection, search, and upload issues.
* Allows cancellation at various stages (Ctrl+C or pressing Enter at specific prompts).

---

### 2. `local-clearlogo.py` – Bulk Local Logo Updater

A command-line Python script to **bulk update ClearLogo images for all Movies and TV Shows** in your Plex libraries using local image files. This script scans your media folders for `logo.png`, `logo.jpg`, `clearlogo.png`, or `clearlogo.jpg` files and uploads them to Plex for each matching item.

#### Features

* Bulk updates logos for all Movies and TV Shows in all Plex libraries.
* Uses local image files (`logo.png`, `clearlogo.png`, etc.) found in your media folders.
* Interactive mapping of Plex library paths to your local filesystem.
* Supports a dry-run mode to preview changes without uploading.
* Optionally uploads only missing logos, or overwrites all logos.
* Verbose mode for detailed output, or progress bar for concise feedback.
* Option to clear and rebuild the local mapping configuration.
* Reads Plex connection info from `config.json`.
* **Configurable upload delay** between logo uploads to avoid overwhelming your Plex server (see `UPLOAD_DELAY` in the script).

#### Example Usage

```bash
python local-clearlogo.py --verbose --dry-run
python local-clearlogo.py --all
python local-clearlogo.py --search
python local-clearlogo.py --search --max-results 15
```

**Parameters:**
- `-v`, `--verbose` : Enable detailed output.
- `-a`, `--all` : Upload images for all items (overwrite existing logos).
- `-d`, `--dry-run` : Preview what would be changed, but make no changes.
- `-c`, `--clear-mapping` : Clear the current mapping configuration file.
- `-s`, `--search` : Search for titles and upload logos for selected items.  
  Prompts you to search for a specific title, select it from the results, and upload a logo from your local folder. You can select a single item or update all search results at once. Useful for targeted updates without running the default bulk process.
- `-m`, `--max-results` : Maximum number of search results in search mode (default: 30).
- `--include-seasons`: Also scan seasons for clear logos by default; does not replace the existing movie/show logo workflow.
- `--season-artwork {clearLogo,poster,art,squareArt,banner}`: Repeat to choose multiple season artwork types. Implies `--include-seasons`. If specified, only the listed types are scanned for seasons.
- `--skip-specials`: Exclude season 0 (default).
- `--include-specials`: Include season 0.

`--all` and search mode permit overwriting existing artwork, including on seasons. Without either, the script skips artwork already referenced by the target. For example, an existing season poster will normally require `--all` to replace it. Dry-run prints each eligible file and target even without `--verbose`, and makes no artwork or mapping-file changes.

#### Season file conventions

These are **fork-specific conventions**, not Plex local-assets names, except for the explicitly enabled native poster fallback. All names support lowercase `.png`, `.jpg`, and `.jpeg` extensions. The season index is zero-padded (`Season01`, `Season02`, `Season00` for specials).

| Artwork | Season 1 example (aliases in parentheses) |
| --- | --- |
| `clearLogo` | `Season01-clearlogo.png` (`Season01-logo.png`) |
| `poster` | `Season01-poster.jpg` |
| `art` | `Season01-background.jpg` (`Season01-art.jpg`) |
| `squareArt` | `Season01-square.png` (`Season01-squareart.png`) |
| `banner` | `Season01-banner.jpg` |

Only an explicit `--season-artwork poster` enables the native `Season01.jpg`/PNG fallback (or `season-specials-poster` for season 0), if no fork-specific poster is found. Plex may already scan these native files; the script never uploads them when only scanning logos.

The script maps the actual parent directories of the season's episode media files using `local-mapping.json`. It searches those folders first, then `Season XX`, `SeasonXX`, `Season X` (and `Specials` for index 0) beneath the mapped show folder, and finally the show root. The first matching file wins. Movie/show logos still use unprefixed `logo.png`/`clearlogo.png` or JPEG files in their own media folder; these are never reused automatically as season logos.

```text
Example Show/
  logo.png
  Season 01/
    Episode 01.mkv
    Season01-clearlogo.png
    Season01-poster.jpg
    Season01-background.jpg
    Season01-square.png
    Season01-banner.jpg
  Specials/
    Season00-clearlogo.png
```

```bash
# Preview season logos (and original movie/show logos)
python local-clearlogo.py --include-seasons --dry-run

# Preview explicit poster and logo replacements for search results
python local-clearlogo.py --search --dry-run --season-artwork clearLogo --season-artwork poster

# Apply season logo and poster files, including existing artwork
python local-clearlogo.py --all --season-artwork clearLogo --season-artwork poster

# Preview the specials too
python local-clearlogo.py --include-seasons --include-specials --dry-run
```


---

## Requirements

* **Python 3.x:** (Developed with 3.12, should work on recent 3.x versions).
* **`pip`:** Python package installer (usually included with Python).
* **`plexapi>=4.18.3`:** Verified to expose season logo, poster, background and square-art upload and lock methods. Older 4.17.0 lacks square-art upload and working logo locking. Missing methods fall back to HTTP.
* **`defusedxml>=0.7.1`:** Lightweight safe XML parsing for verification responses.

---

## Installation & Setup

1.  **Get the scripts:**
    * Clone this repository:
        ```bash
        git clone -b feat/season-artwork https://github.com/buzzromain/ClearLogo-Updater.git
        cd ClearLogo-Updater
        ```
    * Or, download the scripts together with `plex_artwork.py`, `requirements.txt` and `config.example.json`.

2.  **Install dependencies:**
    * Open your terminal or command prompt in the script's directory.
    * Run:
        ```bash
        python -m pip install -r requirements.txt
        ```

3.  **Create Configuration File:**
    * Copy `config.example.json` to `config.json` in the working directory. `config.json` is ignored by Git: never commit your actual credentials.
        ```json
        {
          "plex_url": "http://YOUR_PLEX_IP_OR_DOMAIN:32400",
          "plex_token": "YOUR_PLEX_TOKEN_HERE"
        }
        ```
    * Replace with your actual Plex URL and token.  
      [How to find your Plex token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/)

---

## Usage

### For `clearlogo.py` (Interactive):

```bash
python clearlogo.py
```
* Search for a show or movie and confirm/select the match.
* For a show, press Enter for the whole show, enter the **season index** (e.g. `1`), or enter `all` for every listed season. Enter `specials` to toggle season 0. Titles can be localized; selection is always by index.
* Choose the artwork type (Enter defaults to `clearLogo`), then enter a direct HTTP(S) image URL or the path to an existing PNG/JPEG file. PNG/JPEG file headers are checked before uploading.
* Review the item type, title, season index, `ratingKey`, artwork and source; confirm the upload. After an accepted request, optionally lock the artwork field. Locking can itself be rejected by PMS, does not prove display, and may prevent future metadata updates.

For example, select season `1`, choose `clearLogo`, and enter a direct image URL or `/path/to/season-logo.png`. To update its poster instead, choose `poster`.

### For `local-clearlogo.py` (Bulk Local):

```bash
python local-clearlogo.py [options]
```
* The first run will prompt you to map your Plex library folders to local folders.
* The script will scan your libraries and upload logos from local files.
* Use `--help` to see all options.

---

## Important Notes

* **`plexapi` Version:** Install the versions in `requirements.txt` (`python -m pip install -r requirements.txt`).
* **Plex Token:** Ensure the token used in `config.json` is valid and has permissions to edit metadata in your Plex library.
* **Image URLs:** For `clearlogo.py`, provide direct URLs to valid image files (e.g., `.png`, `.jpg`). URLs pointing to web pages or unsupported formats will likely cause errors during the upload attempt (`BadRequest` error). The Plex server needs to be able to access and process the image from the URL.
* **Image Files:** For `local-clearlogo.py`, ensure your logo images are named `logo.png`, `logo.jpg`, `clearlogo.png`, or `clearlogo.jpg` and are placed in the correct media folders.

## Plex support and verification

Plex's November 20, 2025 announcement, “Customizing Logos and Square Art for your Personal Media” (PMS 1.43.0+, Plex Web 4.155.0, iOS/Android 2025.30.0 and Roku 8.7.32), officially supports custom logos for movies, shows, collections and playlists, **not seasons or episodes**. Square art is used as mobile background artwork for movies and shows. Plex's [Local Media Assets – TV Shows](https://support.plex.tv/articles/200220717-local-media-assets-tv-shows/) documentation explicitly says there is not a separate local clear logo for seasons. The official show-level `clearlogo.png`, `logo.png`, and numbered variants belong in the show root. Season posters, on the other hand, are officially supported (e.g. `Season01.jpg`, `Season01a.jpg`, `season-specials-poster`).

The [Plex Media Server API](https://developer.plex.tv/pms/) addresses artwork by metadata item `ratingKey`, so the script can attempt season artwork uploads. It uses PlexAPI methods when available (plural routes such as `/clearLogos`), and tries the raw POST routes, first plural when no method is available, then singular (`/clearLogo`, `/poster`, `/thumb`, `/art`, `/squareArt`, `/banner`) after explicit API failures. Banner has no PlexAPI upload method and uses the raw route directly. A season clear logo or square art may be rejected or accepted without being used by the server/client; other season artwork beyond posters is also dependent on PMS and client support. Episodes may still reference the **show's** logo regardless of what the season stores.

Each upload logs real HTTP status and response body (credentials redacted), and reads the target's metadata and available artwork choices before and after the write. For example, it reads `/library/metadata/10799` and `/library/metadata/10799/clearLogos` for a season with that key, never the parent show or an episode. A reference pointing to the parent show is not counted as season artwork. Results:

- `uploaded`: HTTP request accepted and a new target metadata reference or changed selected choice with target metadata evidence was observed. This does **not** verify image pixels or client rendering.
- `accepted_not_visible`: HTTP request accepted, but no target metadata change could be confirmed (including unchanged artwork, choices only, inherited references, and failed verification reads). Inspect the season in Plex and compare before/after; a re-upload of the same image may legitimately be unchanged.
- `failed`: request rejected or a local/transport error occurred. HTTP 400/404/405/406/500/502 may trigger the alternative route; network/TLS errors are distinct from API responses and are not retried automatically because the write outcome can be uncertain. The 406 response can indicate an invalid image; 502 can indicate the server could not fetch the URL. HTTP 401/403 indicate permissions/authentication problems.

### LAN, TLS and image URL troubleshooting

- On a trusted LAN use `http://plex:32400` or `http://<IP>:32400` if the server allows HTTP. HTTP does not encrypt the token or traffic, so don't use it across untrusted networks.
- `https://<IP>:32400` can fail with a certificate hostname mismatch (e.g. `SSL: no alternative certificate subject name matches target ipv4 address`). This occurs before the Plex API accepts or rejects anything. Prefer the valid Plex HTTPS hostname and a trusted certificate. For a trusted private test only, PlexAPI accepts a configured `requests.Session()` with `session.verify = False` passed as `PlexServer(url, token, session=session)`. This disables TLS certificate verification and is insecure; the CLI does not disable verification by default. Raw fallback requests reuse that same session.
- URL uploads are fetched by **Plex Media Server**, which needs outbound HTTPS access to the image host (e.g. `image.tmdb.org`). If Plex returns 502, download the image locally and give its local PNG/JPEG path to the interactive script, or name it using the bulk conventions. No TMDB API key is required. TMDB typically provides show logos rather than separate season logos; a show logo may be used as input for the experimental season upload.

### Tests

```bash
python -m py_compile clearlogo.py local-clearlogo.py plex_artwork.py tests/test_artwork.py
python -m unittest discover -s tests -v
```

The suite starts a simulated loopback HTTP PMS and exercises real PlexAPI calls, raw route fallback, response errors, redaction, locking, season selection, movie/show compatibility and a real CLI dry-run against a temporary media tree. It does not need your token or modify your Plex library. It is not evidence that real Plex supports season clear logos or that clients render them.

## Configuration Notes

- **UPLOAD_DELAY:**  
  The `local-clearlogo.py` script includes an `UPLOAD_DELAY` setting (default: `0.05` seconds) to pause briefly between each logo upload. This helps prevent overwhelming your Plex server with too many requests in a short time.  
  You can adjust this value at the top of the script to increase or decrease the delay as needed for your server's performance.

---

## License

This project is licensed under the MIT License - see the `LICENSE` file for details.

## Contributing

Contributions are welcome! Please feel free to submit a pull request or open an issue if you find bugs or have suggestions for improvements.
