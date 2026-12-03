import sys

import uvicorn

from app.core.config import get_settings
from app.core.logging import configure_logging

if __name__ == "__main__":
    configure_logging(get_settings().log_level)
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        loop="app.core.loop:new_event_loop",
        reload="--reload" in sys.argv,
        log_config=None,  # JSON logs, configured above
    )
