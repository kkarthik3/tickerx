"""ASGI entry point for uvicorn / gunicorn: ``uvicorn app.asgi:app``."""
from app.main import create_app

app = create_app()
