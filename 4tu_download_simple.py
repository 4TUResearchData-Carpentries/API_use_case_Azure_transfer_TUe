"""Download a published 4TU.ResearchData dataset in HTTP ranges of at most 256 MB.

This example demonstrates how a client can:
1. Start from a version-specific or version-independent 4TU dataset DOI.
2. Retrieve the selected published version's metadata through the 4TU API.
3. Read the file inventory, including download URLs, sizes and MD5 checksums.
4. Download each file in sequential HTTP byte ranges, without loading it all into RAM.
5. Verify the complete file against its expected size and MD5 checksum.

The files are downloaded to the machine running this script. This is a local
proof of concept, not an Azure Blob Storage server-side copy implementation.

Requirements:
    python -m pip install requests

Example:
    python 4tu_download_commented.py 10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d

Optionally specify a destination directory:
    python 4tu_download_commented.py 10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d ./archive
"""

import hashlib  # Calculate MD5 checksums for downloaded files.
import json     # Save the API's JSON metadata as a local file.
import re       # Check DOI and file-metadata formats.
import sys      # Read the DOI and optional output directory from the command line.
from pathlib import Path  # Work with paths and files across operating systems.

import requests  # Send HTTP requests to the 4TU API and download URLs.

# Public 4TU.ResearchData endpoint for article (dataset) information.
API = "https://data.4tu.nl/v2/articles"

# Maximum number of bytes requested in a single HTTP Range request.
# 256 MB here means decimal megabytes: 256,000,000 bytes (not 256 MiB).
CHUNK_SIZE = 256_000_000

# Default DOI to use if no DOI is supplied on the command line.
DOI_EXAMPLE = "10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d"


def get_json(url):
    """Request a public JSON endpoint and return its parsed Python data.

    Raises an HTTP error for unsuccessful responses (for example 404 or 500).
    """
    response = requests.get(url, timeout=60)
    response.raise_for_status()  # Stop rather than processing an error page.
    return response.json()        # Convert the JSON body into Python objects.


def md5_of_file(path):
    """Calculate the MD5 checksum of a local file using small memory buffers.

    MD5 is used here to compare downloaded bytes with the checksum published
    by 4TU; it is not intended for cryptographic authentication.
    """
    md5 = hashlib.md5()

    # Open the file as raw bytes. Read 1 MiB at a time, regardless of file size.
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            md5.update(block)

    # Return the checksum as a 32-character hexadecimal string.
    return md5.hexdigest()


def download_file(file_info, folder):
    """Download one file with HTTP Range requests and verify the result."""

    # Read the information provided for this file in the dataset's API metadata.
    name = file_info["name"]                 # Original filename.
    size = file_info["size"]                 # Expected total size in bytes.
    expected_md5 = file_info["computed_md5"] # MD5 calculated by 4TU.
    url = file_info["download_url"]          # Public URL for this file's bytes.
    file_id = file_info["uuid"]               # Unique identifier for this file.

    # Make sure the file is downloadable and has enough reliable information
    # to reconstruct it safely and check its integrity. Also reject unsafe
    # filenames, such as a path that could escape the intended output folder.
    if (file_info.get("is_link_only") or file_info.get("is_incomplete")
            or not isinstance(size, int) or size < 0
            or not isinstance(expected_md5, str)
            or not re.fullmatch(r"[a-fA-F0-9]{32}", expected_md5)
            or not isinstance(url, str) or not url.startswith("https://")
            or not isinstance(name, str) or Path(name).name != name
            or name in ("", ".", "..")
            or not isinstance(file_id, str)
            or not re.fullmatch(r"[a-fA-F0-9-]{36}", file_id)):
        raise ValueError(f"Incomplete or unsafe file metadata: {name}")

    # Give each file its own directory, named by UUID. This avoids collisions
    # if two files in a dataset happen to have the same original filename.
    file_folder = folder / "files" / file_id
    file_folder.mkdir(parents=True, exist_ok=True)
    destination = file_folder / name
    partial = file_folder / (name + ".part")

    # If the completed file is already present and passes both integrity
    # checks, there is no need to download it again.
    if (destination.exists() and destination.stat().st_size == size
            and md5_of_file(destination) == expected_md5.lower()):
        print(f"Already verified: {name}")
        return

    print(f"Downloading: {name} ({size} bytes; MD5: {expected_md5})")

    # Write into a temporary .part file so a failed or incomplete download is
    # not mistaken for a verified final file. 'wb' starts the download anew.
    with partial.open("wb") as output:
        start = 0  # First byte to request (byte offsets begin at zero).

        # Keep requesting consecutive sections until all expected bytes have
        # been downloaded. Each request covers no more than CHUNK_SIZE bytes.
        while start < size:
            end = min(start + CHUNK_SIZE, size) - 1

            # HTTP byte ranges are inclusive: bytes=0-9 requests 10 bytes.
            # The last request may be smaller than CHUNK_SIZE.
            headers = {"Range": f"bytes={start}-{end}"}

            # stream=True means requests yields small blocks as they arrive;
            # it does not first load the entire range into Python's memory.
            with requests.get(url, headers=headers, stream=True, timeout=120) as response:
                response.raise_for_status()

                # The server must confirm it returned exactly this range of
                # the expected file. A '200 OK' full-file response is NOT
                # sufficient when a partial range was requested.
                expected_range = f"bytes {start}-{end}/{size}"
                if (response.status_code != 206
                        or response.headers.get("Content-Range") != expected_range):
                    raise ValueError(f"Wrong range response for {name}")

                # Write this range to the end of the .part file, 1 MiB at a
                # time, while counting how many bytes have been received.
                received = 0
                for block in response.iter_content(chunk_size=1024 * 1024):
                    output.write(block)
                    received += len(block)

                # Ensure that the actual response body has the expected
                # number of bytes, not just the correct response headers.
                if received != end - start + 1:
                    raise ValueError(f"Wrong number of bytes for {name}")

            # The next range starts immediately after the previous range.
            start = end + 1
            print(f"  Downloaded {start} of {size} bytes")

    # Verify the finished file against the expected metadata. The complete
    # file must have both the correct size and the correct MD5 checksum.
    if partial.stat().st_size != size or md5_of_file(partial) != expected_md5.lower():
        raise ValueError(f"Size or MD5 mismatch: {name}")

    # Rename only after the integrity checks have passed.
    partial.replace(destination)
    print(f"  Verified MD5: {expected_md5}")


def main(doi, output_folder="4tu_downloads"):
    """Select a published dataset version, save metadata, download all files."""

    # Accept both the bare DOI and a standard https://doi.org/ link.
    doi = doi.removeprefix("https://doi.org/")

    # This example handles 4TU's UUID-style dataset DOIs, optionally
    # followed by a version suffix such as '.v2'. It does not resolve other
    # DOI formats through DataCite.
    match = re.fullmatch(r"10\.4121/([a-fA-F0-9-]{36})(?:\.v([0-9]+))?", doi)
    if not match:
        raise ValueError("Expected a UUID-style 4TU DOI, optionally ending in .vN")

    dataset_id, version = match.groups()

    # Step 1: If the user gave an unversioned DOI, fetch the published
    # versions and select the highest version number at transfer time.
    # This 'pins' the selection before downloading any files.
    if version is None:
        versions = get_json(f"{API}/{dataset_id}/versions")
        version = str(max(item["version"] for item in versions))

    # Step 2: Retrieve metadata for exactly the selected version.
    # The response is expected to contain a list of files for that version.
    metadata = get_json(f"{API}/{dataset_id}/versions/{version}")

    # Check that the API returned the dataset and version we intended.
    expected_doi = f"10.4121/{dataset_id}.v{version}"
    if (metadata.get("uuid", "").lower() != dataset_id.lower()
            or metadata.get("doi", "").lower() != expected_doi.lower()
            or not isinstance(metadata.get("files"), list)):
        raise ValueError("Unexpected dataset or version in API metadata")

    # Step 3: Keep each version in its own directory to avoid mixing data
    # from different published versions of the same dataset.
    folder = Path(output_folder) / dataset_id / f"v{version}"
    folder.mkdir(parents=True, exist_ok=True)

    # Preserve the API's JSON metadata alongside the downloaded files for
    # provenance: we can later inspect the DOI, licence, version and checksums.
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print(f"Dataset: {dataset_id} | Version: {version}")
    print(f"Title: {metadata['title']}")
    print(f"Files found: {len(metadata['files'])}")

    # Step 4: Download each file sequentially using the range-based function.
    # If a file fails validation, the script stops with an error.
    for file_info in metadata["files"]:
        download_file(file_info, folder)

    print(f"All files verified. Dataset and metadata saved to: {folder}")


# Execute the script when run directly (but not when imported as a module).
if __name__ == "__main__":
    # Use the first command-line argument as the DOI, or fall back to the
    # example DOI. A second argument can override the output directory.
    doi = sys.argv[1] if len(sys.argv) > 1 else DOI_EXAMPLE
    output_folder = sys.argv[2] if len(sys.argv) > 2 else "4tu_downloads"
    main(doi, output_folder)
