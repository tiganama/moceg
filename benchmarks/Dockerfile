# Benchmark image. The workflow runs it with 2 CPUs, 4 GB RAM and no network,
# so every number reflects a low-spec, offline machine.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 MPLBACKEND=Agg
COPY pyproject.toml README.md LICENSE ./engine/
COPY src ./engine/src
COPY tests ./tests
RUN pip install "./engine[excel,bench]" "ydata-profiling>=4.10" "setuptools<81"
COPY benchmarks ./benchmarks
