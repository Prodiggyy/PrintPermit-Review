FROM node:22-bookworm-slim AS runtime
WORKDIR /opt/chain
COPY cloud/package*.json ./
RUN npm ci --omit=optional --ignore-scripts --no-audit --no-fund

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl procps tini libstdc++6 libgcc-s1 libssl3 && rm -rf /var/lib/apt/lists/*
COPY --from=runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=runtime /opt/chain /opt/chain
RUN mkdir -p /opt/ckb /opt/fiber && \
    curl -fsSL --retry 4 https://github.com/nervosnetwork/ckb/releases/download/v0.208.0/ckb_v0.208.0_x86_64-unknown-linux-gnu-portable.tar.gz -o /tmp/ckb.gz && \
    echo "24cefaa62c26ed2210dcff70f92c2372e86a9fa03a6985911c709d9cb9758985  /tmp/ckb.gz" | sha256sum -c - && \
    tar xzf /tmp/ckb.gz -C /opt/ckb --strip-components=1 ckb_v0.208.0_x86_64-unknown-linux-gnu-portable/ckb && \
    curl -fsSL --retry 4 https://github.com/nervosnetwork/fiber/releases/download/v0.9.0/fnn_v0.9.0-x86_64-linux-portable.tar.gz -o /tmp/fnn.gz && \
    echo "4085453de9a3f7ca0f0aeb7db9e34c0af4d34feb84566be554a5c70557cecbea  /tmp/fnn.gz" | sha256sum -c - && \
    tar xzf /tmp/fnn.gz -C /opt/fiber fnn config/testnet/config.yml && \
    chmod 755 /opt/fiber/fnn /opt/ckb/ckb && /opt/ckb/ckb --version && /opt/fiber/fnn --version && rm /tmp/ckb.gz /tmp/fnn.gz
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --no-cache-dir --only-binary :all: -r requirements.txt botocore==1.40.60
COPY tools/isolate_offckb.py tools/
RUN python tools/isolate_offckb.py /opt/chain/node_modules/@offckb/cli && \
    sed -i 's/cache_size = 268435456/cache_size = 16777216/;s/log_to_file = true/log_to_file = false/;s/info,ckb-script=debug/warn/' /opt/chain/node_modules/@offckb/cli/ckb/devnet/ckb.toml && \
    node /opt/chain/node_modules/@offckb/cli/build/printpermit.js node --help >/dev/null && \
    useradd -u 10001 -d /data -m -s /usr/sbin/nologin shop
COPY app.py ledger.py collection.py fiber.py ./
COPY templates/ ./templates/
COPY static/ ./static/
COPY fixtures/ ./fixtures/
COPY media/ ./media/
COPY cloud/*.py ./cloud/
ENV HOME=/data XDG_DATA_HOME=/data/network XDG_CONFIG_HOME=/data/config XDG_STATE_HOME=/data/logs XDG_CACHE_HOME=/tmp/cache PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NODE_OPTIONS=--max-old-space-size=112 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=1 TOKIO_WORKER_THREADS=1
USER 10001
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini","--","python","cloud/launch.py"]
