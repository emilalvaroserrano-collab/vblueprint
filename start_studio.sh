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
exec python3 studio.py "$@"
