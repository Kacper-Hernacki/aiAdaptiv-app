"""HTTP routes. Each module exposes `router`; `aiadaptiv.app.create_app` includes
them without a prefix, so each route declares its full path.

`templates` is the shared Jinja2 environment for `src/aiadaptiv/templates/`.
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)
