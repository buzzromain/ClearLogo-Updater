# --- Imports ---
import json
import sys
import os
import time
import argparse

from pathlib import Path, PurePosixPath, PureWindowsPath
from plex_artwork import (ARTWORK, ERRORS, connect_plex, error_message, seasons_for, has_artwork,
                          parse_source, describe_target, warn_experimental, upload_artwork)

# --- Configuration ---
CONFIG_FILE = 'config.json'            # JSON file containing Plex URL and Token
MAPPING_FILE = 'local-mapping.json'    # JSON file containing local folder mappings
UPLOAD_DELAY = 0.05                    # delay in seconds between uploads to avoid overwhelming the server

# --- Functions ---

def load_config():
    """Loads Plex URL and Token from the JSON config file."""
    try:
        with open(CONFIG_FILE, 'r') as f:
            config_data = json.load(f)
        plex_url = config_data.get('plex_url')
        plex_token = config_data.get('plex_token')
        if not plex_url or not plex_token or plex_token.upper().startswith('YOUR_'):
             print(f"[!] Error: Ensure 'plex_url' and 'plex_token' are correctly set in '{CONFIG_FILE}'.")
             return None, None
        return plex_url, plex_token
    except FileNotFoundError:
        print(f"[!] Error: Configuration file '{CONFIG_FILE}' not found.")
        return None, None
    except json.JSONDecodeError:
        print(f"[!] Error: Could not decode JSON from '{CONFIG_FILE}'. Check format.")
        return None, None
    except Exception as e:
        print(f"[!] An unexpected error occurred reading config: {e}")
        return None, None

def parse_args():
    parser = argparse.ArgumentParser(description="Plex ClearLogo Updater")
    parser.add_argument('--verbose', '-v', action='store_true', help='Enable verbose output')
    parser.add_argument('--all', '-a', action='store_true', help='Upload images for all items (overrides existing logos)')
    parser.add_argument('--search', '-s', action='store_true', help='Search for a title and upload a logo (overrides existing logos)')
    parser.add_argument('--dry-run', '-d', action='store_true', help='Dry run (no changes will be made)')
    parser.add_argument('--clear-mapping', '-c', action='store_true', help=f'Clear the current mapping file ({MAPPING_FILE})')
    parser.add_argument('--max-results', '-m', type=int, default=30, help='Maximum number of search results in search mode (default: 30)')
    parser.add_argument('--include-seasons', action='store_true', help='Also process TV seasons (clearLogo by default)')
    parser.add_argument('--season-artwork', action='append', choices=ARTWORK, help='Season artwork type; repeat for multiple types (implies --include-seasons)')
    specials = parser.add_mutually_exclusive_group()
    specials.add_argument('--skip-specials', dest='skip_specials', action='store_true', default=True, help='Exclude season 0 (default)')
    specials.add_argument('--include-specials', dest='skip_specials', action='store_false', help='Include season 0')
    return parser.parse_args()

# Fork-specific names. Only an explicit poster selection enables native Season01.jpg.
SEASON_SUFFIXES = {
    'clearLogo': ('clearlogo', 'logo'),
    'poster': ('poster',),
    'art': ('background', 'art'),
    'squareArt': ('square', 'squareart'),
    'banner': ('banner',),
}


def remote_path(value):
    # Plex and this script may run on different operating systems.
    return PureWindowsPath(value) if '\\' in value or (len(value) > 1 and value[1] == ':') else PurePosixPath(value)


def mapped_folder(folder, location_map):
    for key in sorted(location_map, key=len, reverse=True):
        try:
            relative = folder.relative_to(remote_path(key))
        except ValueError:
            continue
        return Path(location_map[key]).joinpath(*relative.parts)
    return None


def episode_folders(season):
    for episode in season.episodes():
        for media in episode.media:
            for part in media.parts:
                if part.file:
                    yield remote_path(part.file).parent


def season_folders(show, season, location_map):
    """Try actual episode folders first, then conventional folders and show roots."""
    folders = []
    try:
        for remote in episode_folders(season):
            local = mapped_folder(remote, location_map)
            if local and local.is_dir() and local not in folders:
                folders.append(local)
    except Exception as error:
        print(f"[!] Could not read season episodes: {error_message(error, show._server)}")
    roots = [mapped_folder(remote_path(location), location_map) for location in show.locations]
    names = [f'Season {season.index:02d}', f'Season{season.index:02d}', f'Season {season.index}']
    if season.index == 0:
        names.append('Specials')
    for root in roots:
        if root is not None:
            folders.extend(root / name for name in names)
            folders.append(root)
    return list(dict.fromkeys(folders))


def find_image(folders, prefixes):
    for folder in folders:
        for prefix in prefixes:
            for ext in ('.png', '.jpg', '.jpeg'):
                candidate = folder / f'{prefix}{ext}'
                if candidate.is_file():
                    return candidate
    return None


def process_artwork(item, kind, path, upload_all, dry_run, verbose, stats):
    if path is None:
        if verbose:
            print(f'  [!] No {kind} file found for {item.title}')
        return
    try:
        if not upload_all and has_artwork(item, kind):
            if verbose:
                print(f'  [!] {kind} already exists for {item.title} (ratingKey={item.ratingKey})')
            return
        source = parse_source(str(path))
        stats['matched'] += 1
        if dry_run:
            print('[DRY RUN] Would upload ' + describe_target(item, kind, source))
            warn_experimental(item, kind)
        else:
            result = upload_artwork(item, kind, source)
            stats[result] = stats.get(result, 0) + 1
            time.sleep(UPLOAD_DELAY)
    except Exception as error:
        stats['failed'] = stats.get('failed', 0) + 1
        print(f'  [!] Artwork processing failed: {error_message(error, item._server)}')


def process_item(item, section, location_map, upload_all, dry_run, verbose, stats,
                 season_artwork=(), skip_specials=True):
    """Process the original show/movie logo independently of optional season artwork."""
    try:
        if section.type == 'movie':
            remote = remote_path(item.media[0].parts[0].file).parent
            folders = [mapped_folder(remote, location_map)]
        elif section.type == 'show':
            folders = [mapped_folder(remote_path(location), location_map) for location in item.locations]
        else:
            return stats
        path = find_image([folder for folder in folders if folder is not None], ('logo', 'clearlogo'))
        process_artwork(item, 'clearLogo', path, upload_all, dry_run, verbose, stats)
    except Exception as error:
        stats['failed'] = stats.get('failed', 0) + 1
        print(f'  [!] Item processing failed: {error_message(error, item._server)}')
    if section.type == 'show' and season_artwork:
        try:
            seasons = seasons_for(item, include_specials=not skip_specials)
        except ERRORS as error:
            stats['failed'] = stats.get('failed', 0) + 1
            print(f'  [!] Could not list seasons: {error_message(error, item._server)}')
            return stats
        for season in seasons:
            stats['seasons'] = stats.get('seasons', 0) + 1
            try:
                folders = season_folders(item, season, location_map)
                prefix = f'Season{season.index:02d}'
                for kind in season_artwork:
                    names = [f'{prefix}-{suffix}' for suffix in SEASON_SUFFIXES[kind]]
                    path = find_image(folders, names)
                    if path is None and kind == 'poster':
                        native = [prefix]
                        if season.index == 0:
                            native.append('season-specials-poster')
                        path = find_image(folders, native)
                    process_artwork(season, kind, path, upload_all, dry_run, verbose, stats)
            except ERRORS as error:
                stats['failed'] = stats.get('failed', 0) + 1
                print(f'  [!] Season {season.index} processing failed: {error_message(error, item._server)}')
    return stats


# search mode functions
def search_titles(plex, query, max_results=30):
    """Search for titles in all libraries"""
    results = []
    for section in plex.library.sections():
        if section.type not in ['movie', 'show']:
            continue
        matches = section.search(query)
        for item in matches:
            if len(results) >= max_results:
                print(f"[!] Search result limit of {max_results} reached. Showing first {max_results} matches.")
                return results
            results.append({
                'title': item.title,
                'year': getattr(item, 'year', ''),
                'type': section.type,
                'library': section.title,
                'item': item
            })
    return results

def select_from_results(results, allow_all=False):
    """Prompt user to select a result from the search list.
    If allow_all is True the user may enter 'a' to select/update all results.
    Returns:
      - selected item object
      - 'ALL' string if user chose to operate on all results
      - None if user quits or invalid
    """
    if not results:
        print("[!] No results found.")
        return None
    print("\nSearch Results:")
    for idx, r in enumerate(results, 1):
        print(f"{idx}. {r['title']} ({r['year']}) [{r['type']}] - Library: {r['library']}")
    prompt = f"Select a title (1-{len(results)})"
    if allow_all:
        prompt += " | 'a' to update all results"
    prompt += " | 'q' to quit: "
    while True:
        choice = input(prompt).strip().lower()
        if choice == 'q':
            return None
        if allow_all and choice == 'a':
            return 'ALL'
        if choice.isdigit() and 1 <= int(choice) <= len(results):
            return results[int(choice)-1]['item']
        print("[!] Invalid selection. Try again.")

def main(stats=None):
    """Main execution function with loop, searching across all relevant libraries."""
    args = parse_args()
    verbose = args.verbose
    upload_all = args.all
    search_mode = args.search
    if search_mode:
        upload_all = True  # Always override existing logos in search mode
        verbose = True    # Always verbose in search mode
    dry_run = args.dry_run
    clear_mapping = args.clear_mapping

    if stats is None: # first run
        print("--- Plex Logo Updater (Movies & TV Shows - All Libraries) ---")
        print("\nRunning with options:")
        print(f"  [+] Verbose (-v, --verbose): {verbose}")
        print(f"  [+] Upload all (-a, --all): {upload_all}")
        print(f"  [+] Search mode (-s, --search): {search_mode}")
        print(f"  [+] Dry run (-d, --dry-run): {dry_run}")
        print(f"  [+] Clear mapping (-c, --clear-mapping): {clear_mapping}")
        print(f"  [+] Max results (-m, --max-results): {args.max_results}")

    if clear_mapping and not dry_run:
        if Path(MAPPING_FILE).exists():
            try:
                os.remove(MAPPING_FILE)
                print(f"\n[+] Mapping file '{MAPPING_FILE}' has been deleted.")
            except Exception as e:
                print(f"\n[!] Failed to delete mapping file: {e}")
        else:
            print(f"\n[!] Mapping file '{MAPPING_FILE}' does not exist.")

    plex_url, plex_token = load_config()
    if not plex_url or not plex_token: sys.exit(1)

    plex = connect_plex(plex_url, plex_token)
    if not plex: sys.exit(1)

    try:
        run(plex, args, stats)
    except ERRORS as error:
        print(f"[!] Plex operation failed: {error_message(error, plex)}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nOperation cancelled by user.")


def run(plex, args, stats):
    verbose = args.verbose or args.search
    upload_all = args.all or args.search
    search_mode = args.search
    dry_run = args.dry_run
    clear_mapping = args.clear_mapping
    season_artwork = tuple(dict.fromkeys(args.season_artwork or (["clearLogo"] if args.include_seasons else [])))

    if Path(MAPPING_FILE).exists() and not clear_mapping:
        with open(MAPPING_FILE, 'r', encoding='utf-8') as f:
            location_map = json.load(f)
        print(f"\n[+] Loaded mappings from {MAPPING_FILE}")
    else:
        location_map = {}

        print("\nEnter the local folder path corresponding to each Plex library location:")

        for section in plex.library.sections():
            if section.type not in ['movie', 'show']:
                continue

            for plex_location in section.locations:
                if plex_location in location_map:
                    continue

                print(f"\n🗀  Plex location: {plex_location}")
                user_input = input("→ Local folder path: ").strip()
                local_path = Path(user_input)

                if not local_path.exists() or not local_path.is_dir():
                    print("[!] Invalid folder. Skipping this location.")
                    continue

                location_map[plex_location] = str(local_path)

        # A dry run must not change the local mapping either.
        if not dry_run:
            with open(MAPPING_FILE, 'w', encoding='utf-8') as f:
                json.dump(location_map, f, indent=2)
            print(f"\n[+] Saved mappings to {MAPPING_FILE}")

    # === PROCESS ITEMS ===
    if stats is None:
        stats = {"total": 0, "seasons": 0, "matched": 0, "uploaded": 0, "accepted_not_visible": 0, "failed": 0}
    displaySummary = False # will be set True at end of single or bulk mode

    # sort the mapping by key length (descending) to match longer paths first
    location_map = dict(sorted(location_map.items(), key=lambda item: len(item[0]), reverse=True))

    if search_mode:
        # === SEARCH MODE ===
        query = input("\nEnter the title to search for: ").strip()
        results = search_titles(plex, query, max_results=args.max_results)
        if not results:
            print("[!] No results found for that query.")
        elif len(results) == 1:
            selected_item = results[0]['item']
            selected_section = next(s for s in plex.library.sections() if s.type == results[0]['type'] and s.title == results[0]['library'])
            stats["total"] += 1
            print(f"\nSelected: {selected_item.title} ({getattr(selected_item, 'year', '')})")
            stats = process_item(selected_item, selected_section, location_map, upload_all, dry_run, verbose, stats, season_artwork, args.skip_specials)
        else:
            choice = select_from_results(results, allow_all=True)
            if choice == 'ALL':
                # process all search results
                for r in results:
                    selected_item = r['item']
                    try:
                        selected_section = next(s for s in plex.library.sections() if s.type == r['type'] and s.title == r['library'])
                    except StopIteration:
                        if verbose:
                            print(f"[!] Could not find library section for: {r['title']} ({r['library']})")
                        continue
                    stats["total"] += 1
                    print(f"\nSelected: {selected_item.title} ({getattr(selected_item, 'year', '')})")
                    stats = process_item(selected_item, selected_section, location_map, upload_all, dry_run, verbose, stats, season_artwork, args.skip_specials)
            elif choice is None:
                print("[!] No item selected.")
            else:
                # single selection returned
                selected_item = choice
                selected_section = None
                for r in results:
                    if r['item'] == selected_item:
                        selected_section = next(s for s in plex.library.sections() if s.type == r['type'] and s.title == r['library'])
                        break
                stats["total"] += 1
                if selected_item and selected_section:
                    print(f"\nSelected: {selected_item.title} ({getattr(selected_item, 'year', '')})")
                    stats = process_item(selected_item, selected_section, location_map, upload_all, dry_run, verbose, stats, season_artwork, args.skip_specials)
                else:
                    print("[!] No item selected.")

        # Prompt if the user wants to update another logo
        again = input("\nDo you want to update another artwork? (y/n): ").strip().lower()
        if again == "y":
            main(stats)  # Pass stats to next call
        else:
            displaySummary = True

    else:
        # === BULK MODE ===
        print("\nStarting logo upload process...\n")

        for section in plex.library.sections():
            if section.type not in ['movie', 'show']:
                continue

            print(f"🗀  Processing library: {section.title} ({section.type})")
            items = section.all()  # Fetch all items once per section

            num_items = len(items)
            for idx, item in enumerate(items, 1):
                if not verbose:
                    print(f"\r  Progress: {idx}/{num_items} items", end='', flush=True)
                stats["total"] += 1
                stats = process_item(item, section, location_map, upload_all, dry_run, verbose, stats, season_artwork, args.skip_specials)
            if not verbose:
                print()  # Newline after progress for this library
        displaySummary = True

    # === SUMMARY ===
    if displaySummary:
        print("\n=== SUMMARY ===")
        print("Total items scanned:".ljust(30, ' ') + f"{stats['total']}")
        print(f"Seasons scanned: {stats['seasons']}")
        print(f"Matched artwork files: {stats['matched']}")
        print(f"uploaded: {stats['uploaded']} (metadata change observed, not client visibility)")
        print(f"accepted_not_visible: {stats['accepted_not_visible']}")
        print(f"failed: {stats['failed']}")
        if dry_run:
            print('[DRY RUN] No changes made')
        print("\n--- Script Finished ---")

# --- Script Entry Point ---
if __name__ == "__main__":
    main()
