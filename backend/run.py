import sys

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        loop="app.core.loop:new_event_loop",
        reload="--reload" in sys.argv,
    )
