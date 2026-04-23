#!/bin/sh
set -e

python -m flask --app app db upgrade

exec gunicorn --config gunicorn.conf.py "app:create_app()"
