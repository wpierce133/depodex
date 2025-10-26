
import hashlib
import os
import zipfile
from collections import defaultdict
from glob import glob
from pathlib import Path
from typing import List, Optional, Union
from zoneinfo import ZoneInfo


from ddexsync.config import Config


PathLike = Union[Path, str]
HOUSTON_TIMEZONE = ZoneInfo("America/Chicago")


def unzip_and_delete(zip_file_path: PathLike, extract_to: PathLike):
    """
        Unzip a ZIP archive into the specified directory and then delete
        the original ZIP file.

        Parameters:
        zip_file_path (str): The path to the ZIP file.
        extract_to (str): The directory to extract the contents
            of the ZIP file into.
    """
    # Ensure the extract_to directory exists
    if not os.path.exists(extract_to):
        os.makedirs(extract_to)

    print(f"Extracting {zip_file_path}")
    # Extract the ZIP file
    with zipfile.ZipFile(zip_file_path, 'r') as zip_ref:
        zip_ref.extractall(extract_to)

    print(f"Removing original zip file, {zip_file_path}")
    # Delete the original ZIP file
    os.remove(zip_file_path)


def recurse_unzip_delete(base_path: PathLike):
    """Glob all .zip files recursively, unzip to directory, and delete zip."""

    zip_files = glob(os.path.join(base_path, '**', '*.zip'), recursive=True)
    for zip_file in zip_files:
        extract_dir = os.path.dirname(zip_file)
        unzip_and_delete(zip_file, extract_dir)


def remove_empty_dirs(path: str):
    """
    Recursively remove all empty directories starting at the given path.

    Parameters:
        path (str): The root directory from which to remove empty directories.
    """
    # Traverse the directory tree from the bottom up
    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        # If a directory has no subdirectories and no files, it's empty.
        if not dirnames and not filenames:
            try:
                os.rmdir(dirpath)
                print(f"Removed empty directory: {dirpath}")
            except OSError as e:
                # This could happen if the directory got removed meanwhile
                # or due to permission issues.
                print(f"Could not remove {dirpath}: {e}")


def chunk_reader(fobj, chunk_size=1024):
    """Generator that reads a file in chunks of bytes."""
    while True:
        chunk = fobj.read(chunk_size)
        if not chunk:
            return
        yield chunk


def get_hash(filename: PathLike, first_chunk_only=False,
             hash_algo=hashlib.sha1):
    """Compute the hash of a file.
    If first_chunk_only is True, only hash the first 1024 bytes."""
    hashobj = hash_algo()
    with open(filename, "rb") as f:
        if first_chunk_only:
            hashobj.update(f.read(1024))
        else:
            for chunk in chunk_reader(f):
                hashobj.update(chunk)
    return hashobj.digest()


def build_hash_index(files: List[PathLike]) -> dict:
    """
    Build an index of files by their full hash.
    Used for quick duplicate checks.
    Returns a dictionary: {full_hash: file_path}
    """
    # Optional optimization: Group by size and partial hash first to reduce
    # hashing overhead.
    print("BUILDING HASH INDEX...")
    files_by_size = defaultdict(list)
    for f in files:
        if not os.path.isfile(f):
            continue
        try:
            size = os.path.getsize(f)
            files_by_size[size].append(f)
        except OSError:
            continue

    print("FILTERING BY SMALL HASH...")
    files_by_small_hash = defaultdict(list)
    # Compute partial hashes (optional step)
    for size, grouped_files in files_by_size.items():
        if len(grouped_files) == 1:
            # Only one file of this size, skip partial hashing
            # We could directly go to full hash if desired.
            small_hash = get_hash(grouped_files[0], first_chunk_only=True)
            files_by_small_hash[(size, small_hash)].append(grouped_files[0])
        else:
            # Multiple files share the same size
            for gf in grouped_files:
                try:
                    small_hash = get_hash(gf, first_chunk_only=True)
                    files_by_small_hash[(size, small_hash)].append(gf)
                except OSError:
                    continue

    print("FILTERING BY FULL HASH...")
    files_by_full_hash = {}
    for key, flist in files_by_small_hash.items():
        if len(flist) == 1:
            # Only one file with this partial hash
            # Compute full hash and add directly
            try:
                f = flist[0]
                full_hash = get_hash(f, first_chunk_only=False)
                files_by_full_hash[full_hash] = f
            except OSError:
                continue
        else:
            # Multiple files have the same partial hash, need full hash
            # to differentiate
            for f in flist:
                try:
                    full_hash = get_hash(f, first_chunk_only=False)
                    # If there's already a fi    print(new_path.exists())le
                    # with the same hash, that's a
                    # duplicate in old_files, but for our purposes, we just
                    # need to know that old_files have these hashes.
                    # We'll store only one arbitrarily since we only need to
                    # identify duplicates.
                    if full_hash not in files_by_full_hash:
                        files_by_full_hash[full_hash] = f
                except OSError:
                    continue

    return files_by_full_hash


def find_new_docs(new_path: PathLike,
                  ext_filter: Optional[List[str]] = ['.pdf', '.txt', '.ptx']):
    if not new_path.exists():
        raise ValueError(f"New path does not exist, {new_path}")

    # Step 1: Extract any zip files within new_path
    while True:
        zip_files = glob(os.path.join(new_path, '**', '*.zip'), recursive=True)
        if len(zip_files) == 0:
            break
        for zip_file in zip_files:
            extract_dir = os.path.dirname(zip_file)
            unzip_and_delete(zip_file, extract_dir)

    # Step 2: Gather files
    new_files = glob(os.path.join(new_path, '**', '*'), recursive=True)
    old_files = glob(os.path.join(Config.BASE_PATH(), "**", "*"),
                     recursive=True)

    # Remove any that are actually in new_path from old_files to avoid
    # comparing them with themselves
    old_files = [f for f in old_files
                 if f not in new_files and os.path.isfile(f)]
    new_files = [f for f in new_files if os.path.isfile(f)]

    if isinstance(ext_filter, list):
        ext_filter = set([x.lower() for x in ext_filter])
        remove_files = [f for f in new_files
                        if Path(f).suffix.lower() not in ext_filter]
        print(f"REMOVE FILES: {remove_files}")

    # Step 3: Build an index of old_files by their hash
    old_files_hash_index = build_hash_index(old_files)

    # Step 4: Check each new file against old_files hashes
    # To speed this up, we'll do a similar approach:
    # We can either do a direct full hash comparison for each new file,
    # or repeat the size -> partial hash -> full hash strategy. For simplicity,
    # do direct full hash:
    for nf in new_files:
        try:
            # If performance is a concern, you can first do a size check and
            # partial hash check. But here, we’ll go straight to full hash:
            nf_hash = get_hash(nf, first_chunk_only=False)
            if nf_hash in old_files_hash_index:
                # This file matches an existing file in old_files, so remove it
                print(f"Removing duplicate path, {nf}")
                os.remove(nf)
        except OSError:
            # File might not be accessible, skip
            continue

    # After this step completes, the new_path directory should
    # contain only files that did not match any existing file
    # in old_files. Move the new files to the existing provided_main
    new_files = glob(os.path.join(NEW_DOCS, '**', '*'), recursive=True)
    for f in new_files:
        f = Path(f)
        rel_path = f.relative_to(NEW_DOCS)
        new_path = PROVIDED_MAIN.joinpath(rel_path)
        new_path.parent.mkdir(parents=True, exist_ok=True)
        npath = f.rename(new_path)
        print(f"Moving: {f} to {npath}")


def parse_gitignore(gitignore_path: PathLike):
    """
    Parse a .gitignore file into a set of ignored patterns.

    Args:
        gitignore_path (str): Path to the .gitignore file.

    Returns:
        set: A set of ignored patterns.
    """
    ignored = set()
    if os.path.exists(gitignore_path):
        with open(gitignore_path, "r") as f:
            for line in f:
                # Ignore comments and empty lines
                line = line.strip()
                if line and not line.startswith("#"):
                    ignored.add(line)
    return ignored


def is_ignored(path, ignored_patterns):
    """
    Check if a path matches any of the ignored patterns.

    Args:
        path (str): Path to check.
        ignored_patterns (set): A set of ignored patterns.

    Returns:
        bool: True if the path is ignored, False otherwise.
    """
    for pattern in ignored_patterns:
        if Path(path).match(pattern):
            return True
    return False


def list_paths_as_yaml(root_path: PathLike,
                       indent: int = 0,
                       ignored_patterns: List[str] = None):
    """
        Recursively path hierarchy from the root path in a YAML-like format.

        Args:
            root_path (str): The root directory to list paths from.
            indent (int): The current level indentation.
    """
    if not os.path.exists(root_path):
        raise ValueError(f"Path {root_path} does not exist")

    git_ignore_path = Path(__file__
                           ).parent.parent.parent.joinpath(".gitignore")

    if ignored_patterns is None:
        ignored_patterns = parse_gitignore(git_ignore_path)

    # Print the current directory if not ignored
    if not is_ignored(root_path, ignored_patterns):
        print("  " * indent + f"- {os.path.basename(root_path)}/")

        # List all entries in the current directory
        try:
            entries = os.listdir(root_path)
        except PermissionError:
            print("  " * (indent + 1) + "# [Permission Denied]")
            return

        for entry in sorted(entries):  # Sort entries for consistent output
            full_path = os.path.join(root_path, entry)
            if not is_ignored(full_path, ignored_patterns):
                if os.path.isdir(full_path):
                    # Recursive call for directories
                    list_paths_as_yaml(
                        full_path, indent + 1, ignored_patterns
                    )
                else:
                    # Print files
                    print("  " * (indent + 1) + f"- {entry}")


if __name__ == "__main__":

    PROVIDED_MAIN = Config.BASE_PATH().joinpath("provided_main")
    NEW_DOCS = PROVIDED_MAIN.joinpath("new_docs")

    list_paths_as_yaml(Path(__file__).parent.parent)
