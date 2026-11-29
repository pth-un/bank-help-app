"""uvicorn entry point: uvicorn bank_saathi.main:app --port 3000"""
from .api import create_app

app = create_app()
