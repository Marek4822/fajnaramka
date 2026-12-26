#!/bin/bash
# Started by systemd. Installs new requirements if they changed, then runs the app.
cd "$(dirname "$0")/.." || exit 1
stamp=.venv/requirements.installed
if ! cmp -s requirements.txt "$stamp"; then
    echo "requirements changed, installing"
    # A failure (no internet, say) must not keep the frame from starting.
    .venv/bin/pip install --disable-pip-version-check -r requirements.txt && cp requirements.txt "$stamp"
fi
exec .venv/bin/python run.py
