# RelateDB test server (Bolt only). RelateDB publishes no server image, so this
# one wraps the signed release binary.
#
# The checksums come from the release's SHA256SUMS, whose signature
# (SHA256SUMS.sig) was verified against the `relate-release` key published on
# https://relatedb.ai/docs/get-started/install/. Re-verify when bumping.
ARG RELATE_VERSION=1.4.0

FROM scratch AS bin-amd64
ARG RELATE_VERSION
ADD --chmod=755 --checksum=sha256:7f39bb3a11fe68955ec5ec7ea7783bb2429e8b48dfa0bd55afbf2aefa6ba74ad \
    https://github.com/relatedb/relate/releases/download/v${RELATE_VERSION}/relate-linux-amd64 /relate

FROM scratch AS bin-arm64
ARG RELATE_VERSION
ADD --chmod=755 --checksum=sha256:34c88985c3214e9dfb2ed3fdafb6da5b82f9d352c84ae154ffaf37d332aa6a81 \
    https://github.com/relatedb/relate/releases/download/v${RELATE_VERSION}/relate-linux-arm64 /relate

FROM bin-${TARGETARCH} AS bin

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
COPY --from=bin /relate /usr/local/bin/relate

ENV DO_NOT_TRACK=1 \
    HOME=/tmp
USER 10001:10001
EXPOSE 7687

# In-memory and unauthenticated: for tests only. Publish the port on loopback.
ENTRYPOINT ["/usr/local/bin/relate", "serve"]
CMD ["--database", ":memory:", "--host", "0.0.0.0", "--bolt", "7687", "--auth", "none"]
