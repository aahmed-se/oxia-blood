#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
blood pkg fetch
blood check
blood test --timeout 20
blood lint
blood build oxia_blood.main --opt 2 -o oxia-blood
if [[ ${1:-} == test ]]; then
    "${PYTHON:-python3}" -u integration.py
fi
