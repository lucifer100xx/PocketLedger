"""Vercel Python function entrypoint: all routes handled by server.Handler."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import Handler


class handler(Handler):
    pass
