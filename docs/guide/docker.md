# Docker image

`ghcr.io/tiganama/moceg-analytics` is the [command line](cli.md) in a container: a distroless image
(no shell, no package manager) with Python 3.13, the engine and Excel support, running as a non-root
user (uid 65532). It never needs the network, so run it with `--network=none`.

## Get the image

```bash
docker pull ghcr.io/tiganama/moceg-analytics:latest          # or a version tag, e.g. :0.3.0
```

For a machine with no internet, each release also has the image as a file: `docker load -i moceg-analytics-docker-<v>-amd64.tar.gz`.
To build it yourself: `docker build -t moceg-analytics .` in the repository.

The image runs on Intel/AMD and ARM machines (Apple silicon, AWS Graviton, Raspberry Pi 64-bit).

## Run it

Mount the folder with your file at `/data` (read-only is enough to print the summary):

```bash
docker run --rm --network=none -v "$PWD":/data:ro \
  ghcr.io/tiganama/moceg-analytics analyze /data/invoices.csv
```

The entry point is `python3 -m moceg`, so everything after the image name is the `moceg` command:
`analyze`, `check`, `--version`, `--help`.

### Writing the JSON report

The container's user (uid 65532) must be able to write to the folder. Either run as yourself and
point the spill folder at the mount:

```bash
docker run --rm --network=none --user "$(id -u):$(id -g)" \
  -e MOCEG_TEMP_DIR=/data/.moceg-tmp -v "$PWD":/data \
  ghcr.io/tiganama/moceg-analytics analyze /data/invoices.csv --json /data/invoices.report.json
```

or give uid 65532 a folder of its own (`mkdir out && sudo chown 65532 out`) and mount it as
`/out` next to a read-only `/data`.

## Limit resources

The engine caps DuckDB at half of the RAM it can see. Inside a container that is the host's RAM, so
set the cap to match the container's limit:

```bash
docker run --rm --network=none --cpus=2 --memory=4g -e MOCEG_MEMORY_LIMIT=3GB \
  -v "$PWD":/data:ro ghcr.io/tiganama/moceg-analytics analyze /data/big.parquet
```

Leave about a quarter of the container's memory for Python and the samples. Data beyond the cap
spills to `MOCEG_TEMP_DIR` (`/tmp/moceg` in the image).

## In CI

GitHub Actions, failing the job when a discovered formula has exceptions:

```yaml
- name: Check the extract with Moceg
  run: |
    docker run --rm --network=none -v "$PWD/extract:/data:ro" \
      ghcr.io/tiganama/moceg-analytics:0.3.0 analyze /data/invoices.csv --fail-on-exceptions
```

Pin a version tag in CI so results do not change when a new engine is released.

## Why distroless and no network

An audit tool often runs next to sensitive data. The image has no shell to exploit and no package
manager to install anything, runs as a non-root user, and the engine opens no sockets (DuckDB's
extension auto-download is switched off). `--network=none` makes that a guarantee the container
enforces, not just a promise of the code.
