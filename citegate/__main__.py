"""Run the API: python -m citegate"""

import os

import uvicorn

from citegate.api.app import HOST, PORT, create_app
from citegate.config import Settings


def main() -> None:
    settings = Settings()
    if settings.deployed:
        # Inside the container only: Cloud Run sends traffic to $PORT on any interface.
        uvicorn.run(create_app(settings), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
    else:
        uvicorn.run(create_app(settings), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
