import logging

from . import config

config.LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(config.LOG_DIR / "byeboo.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)


def get(name):
    return logging.getLogger(name)
