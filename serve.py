"""Production server that also works on Windows (gunicorn does not):   python -m backend.serve"""
import os
from waitress import serve
from .wsgi import app

if __name__ == "__main__":
    serve(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "4173")),
          threads=int(os.environ.get("THREADS", "8")))
