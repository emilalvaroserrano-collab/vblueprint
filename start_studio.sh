#!/bin/sh
cd "$(dirname "$0")"
if [ -x /opt/homebrew/opt/ffmpeg-full/bin/ffmpeg ]; then export PATH=/opt/homebrew/opt/ffmpeg-full/bin:$PATH; fi
if [ -r /etc/ssl/cert.pem ]; then export SSL_CERT_FILE=/etc/ssl/cert.pem; fi
if [ -r "$HOME/.config/framecraft/openrouter.key" ]; then
  OPENROUTER_API_KEY=$(cat "$HOME/.config/framecraft/openrouter.key")
  export OPENROUTER_API_KEY
fi
if [ -r "$HOME/.config/framecraft/allowed-hosts" ]; then
  export FRAMECRAFT_ALLOWED_HOSTS="$(cat "$HOME/.config/framecraft/allowed-hosts")"
fi
if [ -r "$HOME/.config/framecraft/allowed-origins" ]; then
  export FRAMECRAFT_ALLOWED_ORIGINS="$(cat "$HOME/.config/framecraft/allowed-origins")"
fi
if [ -r "$HOME/.config/framecraft/ergo-dir" ]; then
  export FRAMECRAFT_ERGO_DIR="$(cat "$HOME/.config/framecraft/ergo-dir")"
fi
if [ -r "$HOME/.config/framecraft/opencode-base-url" ]; then
  export OPENCODE_BASE_URL="$(cat "$HOME/.config/framecraft/opencode-base-url")"
fi
if [ -r "$HOME/.config/framecraft/opencode.password" ]; then
  export OPENCODE_SERVER_PASSWORD="$(cat "$HOME/.config/framecraft/opencode.password")"
fi
if [ -r "$HOME/.config/framecraft/default-provider" ]; then
  export AI_PROVIDER="$(cat "$HOME/.config/framecraft/default-provider")"
fi
export OPENCODE_USERNAME="${OPENCODE_USERNAME:-opencode}"
if [ -x ./scripts/init-settings-db.sh ]; then
  ./scripts/init-settings-db.sh >/dev/null 2>&1 || echo "Settings DB unavailable; studio continues without persistence" >&2
fi
exec python3 studio.py "$@"
