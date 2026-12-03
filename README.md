
# How to use the scripts:

## **1. What both scripts do**

1. **Read the DOI** and extract the dataset UUID.
2. **Identify the version.** If the DOI is version-independent, retrieve the latest published version.
3. **Retrieve metadata** for the selected version and save it as `metadata.json`.
4. **Read the file information**, including filenames, sizes, download URLs and MD5 checksums.
5. **Download each file in ranges** of no more than 256 MB (256,000,000 bytes).
6. **Reconstruct and verify each file**, comparing its size and MD5 against the API metadata.


## **2. Run the Bash script**

On Linux or WSL:

```
sudo apt install curl jq coreutils

chmod +x 4tu_download_simple.sh

./4tu_download_simple.sh \
  "10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d"
```

## **3. Run the Python script**

With `uv`, you can run the Python script without setting up a project:

```
uv run --with requests python 4tu_download_simple.py \
  "10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d"
```

Or install `requests` normally:

```
python -m pip install requests
python 4tu_download_simple.py
```


## Notes

- This is a local proof of concept: files are downloaded onto the machine running the script, rather than being copied directly into Azure Blob Storage.
- The Python script is designed to demonstrate how to retrieve datasets using the 4TU.ResearchData API, rather than to operate as a fully automated, fault-tolerant service.
- If you are downloading a 10 GB file and the connection fails after downloading 8 GB, the script stops with an error. When you run it again, it starts downloading that file from the beginning. The script cannot resume an interrupted transfer.
- If a network request fails, for example because the server temporarily returns an HTTP 503 error, the script raises an exception and stops.
- File ranges are downloaded sequentially not simultaneously. 
- The script avoids downloading completed files again, because it checks their size and MD5 before starting. What it does not support is resuming a file that was only partially downloaded.