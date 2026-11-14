#!/bin/bash
set -euo pipefail

mkdir -p files/etc/routerfw-acceptance
printf '%s\n' 'routerFW acceptance hook v1' > files/etc/routerfw-acceptance/hook-marker
