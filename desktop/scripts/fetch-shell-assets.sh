#!/usr/bin/env bash
# Baixa os SVGs da shell (sidebar/topbar) exportados do Figma (node 2:75).
set -euo pipefail
P=https://www.figma.com/api/mcp/asset/d4eb5bde-d4db-4597-9d8e-aa128b948db3
cd "$(dirname "$0")/../src/assets/icons"
for p in 3857dc4b25c7950d:brand-memory fb527d45cb5a26c6:nav-connect e05a13cd09463f8f:nav-overview \
  4164c57e85404b8d:nav-games 2a7fe8f204bd5539:nav-conflicts 64fa17d12562488d:nav-pc-sync \
  98e2cdafd034a0d1:nav-steam-srm e3c3e7b273b19663:nav-integrations 81d22b718f666215:nav-storage \
  d97b2034340a2d83:nav-settings b65d9ae7774f3029:theme-dark 8edf51c85f3ef0c6:status-shield \
  d38bb04085fd3265:activity-trace; do
  curl -sSfL -o "${p#*:}.svg" "$P/${p%%:*}.svg"
done
ls -la
