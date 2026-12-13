"""WSGI entry point for production servers:   gunicorn backend.wsgi:app      (see gunicorn.conf.py)"""
from .app import create_app

app = create_app()
