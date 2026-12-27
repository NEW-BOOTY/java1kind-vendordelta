#!/usr/bin/env bash
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
# No-Docker first-class run path (Docker is optional and not required).
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/engine:${PYTHONPATH:-}"
python3 -m vendordelta.cli load-registry
exec python3 -m vendordelta.cli serve
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
