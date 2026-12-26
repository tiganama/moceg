# Moceg Analytics CLI, distroless image.
#   docker build -t moceg-analytics .
#   docker run --rm --network=none -v "$PWD":/data:ro moceg-analytics analyze /data/file.csv
#   docker run --rm --network=none -v "$PWD":/data moceg-analytics analyze /data/file.csv --json /data/report.json
# No shell, no package manager, runs as a non-root user, never needs the network.

FROM python:3.13-slim-trixie AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --target /opt/moceg ".[excel]" \
 && find /opt/moceg -name "__pycache__" -prune -exec rm -rf {} + \
 && rm -rf /opt/moceg/bin \
 && python -c "import sys; sys.path.insert(0, '/opt/moceg'); import moceg, duckdb; print('ok', moceg.__version__)"
RUN mkdir -p /data /tmp/moceg

# distroless python3 (Debian 13) ships Python 3.13, matching the build stage.
FROM gcr.io/distroless/python3-debian13:nonroot
COPY --from=build /opt/moceg /opt/moceg
COPY --from=build --chown=65532:65532 /tmp/moceg /tmp/moceg
ENV PYTHONPATH=/opt/moceg PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MOCEG_TEMP_DIR=/tmp/moceg
WORKDIR /data
USER 65532:65532
ENTRYPOINT ["python3", "-m", "moceg"]
CMD ["--help"]
