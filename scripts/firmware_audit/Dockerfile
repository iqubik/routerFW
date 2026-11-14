# file: scripts/firmware_audit/Dockerfile
FROM ubuntu:24.04 AS python-deps
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get -o Acquire::Retries=2 update \
    && apt-get -o Acquire::Retries=2 install -y --no-install-recommends \
       python3 python3-pip build-essential liblzo2-dev \
    && python3 -m pip install --break-system-packages --no-cache-dir --target=/opt/python \
       ubi_reader==0.8.16 jefferson==0.4.8 \
    && rm -rf /var/lib/apt/lists/*

FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/python PATH=/opt/python/bin:$PATH
RUN for attempt in 1 2 3; do \
      if apt-get -o Acquire::Retries=2 -o APT::Update::Error-Mode=any update; then break; fi; \
      if [ "$attempt" -eq 3 ]; then exit 1; fi; sleep 5; \
    done \
    && apt-get -o Acquire::Retries=2 install -y --no-install-recommends \
       python3 squashfs-tools u-boot-tools kmod binutils ca-certificates \
       cpio e2fsprogs erofs-utils mtd-utils openssl xz-utils zstd liblzo2-2 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python-deps /opt/python /opt/python
COPY *.py /opt/routerfw-audit/
RUN mkdir -p /repo/scripts /repo/profiles /repo/custom_files /repo/custom_patches /repo/src_packages /repo/custom_packages \
    && touch /repo/scripts/validate_build.py
WORKDIR /opt/routerfw-audit
ENTRYPOINT ["python3", "-B", "run_audit.py"]
