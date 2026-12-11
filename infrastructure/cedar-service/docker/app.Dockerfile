# syntax=docker/dockerfile:1
FROM rust:1.89-bookworm AS builder

WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src

RUN --mount=type=cache,target=/usr/local/cargo/registry,sharing=locked \
    --mount=type=cache,target=/build/target,sharing=locked \
    cargo build --release --locked --jobs 2 \
    && install -D /build/target/release/k6-cedar-service /out/k6-cedar-service

FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --no-create-home cedar

WORKDIR /app
COPY --from=builder /out/k6-cedar-service /usr/local/bin/k6-cedar-service

ENV CEDAR_BIND_ADDR=0.0.0.0:8182 \
    CEDAR_SCHEMA_PATH=/policies/schema.cedarschema \
    CEDAR_POLICIES_PATH=/policies/policies.cedar \
    CEDAR_DATA_PATH=/data/data.json

USER cedar
EXPOSE 8182

HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=10 \
    CMD curl -fsS http://127.0.0.1:8182/health >/dev/null || exit 1

ENTRYPOINT ["/usr/local/bin/k6-cedar-service"]
