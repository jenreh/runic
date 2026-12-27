# RelateDB test server (Bolt only). RelateDB publishes no server image, so this
# one wraps the signed release binary.
#
# The checksums come from the release's SHA256SUMS, whose signature
# (SHA256SUMS.sig) was verified against the `relate-release` key published on
# https://relatedb.ai/docs/get-started/install/. Re-verify when bumping.
ARG RELATE_VERSION=1.7.0

FROM scratch AS bin-amd64
ARG RELATE_VERSION
ADD --chmod=755 --checksum=sha256:9568b11f59f7755b77d0d4cb631d221cddedec65c47a3e3d287fa5d2dd5ca1e1 \
    https://github.com/relatedb/relate/releases/download/v${RELATE_VERSION}/relate-linux-amd64 /relate

FROM scratch AS bin-arm64
ARG RELATE_VERSION
ADD --chmod=755 --checksum=sha256:92b8f4236cc878a214eee591e9c483e9b78ca74d15d32ebbe9e27c11af8c7024 \
    https://github.com/relatedb/relate/releases/download/v${RELATE_VERSION}/relate-linux-arm64 /relate

FROM bin-${TARGETARCH} AS bin

FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747
COPY --from=bin /relate /usr/local/bin/relate

ENV DO_NOT_TRACK=1 \
    HOME=/tmp
USER 10001:10001
EXPOSE 7687

# In-memory and unauthenticated: for tests only. Publish the port on loopback.
ENTRYPOINT ["/usr/local/bin/relate", "serve"]
CMD ["--database", ":memory:", "--host", "0.0.0.0", "--bolt", "7687", "--auth", "none"]
