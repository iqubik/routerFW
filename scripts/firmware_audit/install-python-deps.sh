#!/bin/sh
# На обычном CI amd64 хватает готовых колёс. На других платформах
# сохраняем прежний путь сборки Python-зависимостей из исходников.
set -eu
set -- 'ubi_reader==0.8.16' 'jefferson==0.4.8'
apt-get -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update
apt-get -o Acquire::Retries=2 install -y --no-install-recommends \
    python3 python3-pip ca-certificates
wheelhouse=$(mktemp -d)
trap 'rm -rf -- "$wheelhouse"' EXIT

if python3 -m pip download --no-cache-dir --only-binary=:all: \
        --dest "$wheelhouse" "$@"; then
    echo '[ROOTFS] Installing Python dependencies from wheels.'
    python3 -m pip install --break-system-packages --no-cache-dir \
        --no-index --find-links "$wheelhouse" --target=/opt/python "$@"
else
    echo '[ROOTFS] Wheel download failed; using the standard source-capable installation.' >&2
    apt-get -o Acquire::Retries=2 install -y --no-install-recommends \
        build-essential liblzo2-dev
    python3 -m pip install --break-system-packages --no-cache-dir \
        --target=/opt/python "$@"
fi
