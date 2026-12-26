## Moceg Analytics {{VERSION}}

The Moceg engine, Python SDK and command-line tool. Runs fully offline: no AI models, no internet, no GPU.

| You have | Download | Then |
| --- | --- | --- |
| Python 3.10+ | **moceg_analytics-{{VERSION}}-py3-none-any.whl** | `pip install moceg_analytics-{{VERSION}}-py3-none-any.whl` then `moceg analyze file.csv` |
| Windows, no Python | **moceg-{{VERSION}}-windows-x64.exe** | rename to `moceg.exe` if you like, then `moceg.exe analyze file.csv` in a terminal |
| Linux, no Python | **moceg-{{VERSION}}-linux-x86_64** | `chmod +x moceg-{{VERSION}}-linux-x86_64 && ./moceg-{{VERSION}}-linux-x86_64 analyze file.csv` |
| Mac with Apple silicon, no Python | **moceg-{{VERSION}}-macos-arm64** | `chmod +x moceg-{{VERSION}}-macos-arm64 && ./moceg-{{VERSION}}-macos-arm64 analyze file.csv` |
| Docker | `docker pull {{IMAGE}}:{{VERSION}}` (or **moceg-analytics-docker-{{VERSION}}-amd64.tar.gz** with `docker load -i`) | `docker run --rm --network=none -v "$PWD":/data {{IMAGE}}:{{VERSION}} analyze /data/file.csv` |

Full instructions: https://github.com/{{REPO}}#install

The binaries are not code-signed yet, so Windows SmartScreen may warn on first run ("More info" → "Run anyway"),
and macOS blocks them until you run `xattr -d com.apple.quarantine <file>`. `SHA256SUMS` lets you check a download.

What changed: https://github.com/{{REPO}}/blob/main/CHANGELOG.md
