"""Run the API: python -m citegate"""

import uvicorn

from citegate.api.app import HOST, PORT, create_app
from citegate.config import Settings


def main() -> None:
    uvicorn.run(create_app(Settings()), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
