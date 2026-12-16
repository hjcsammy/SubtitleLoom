"""Project metadata — the single place to edit when publishing a release."""

APP_NAME = "SubtitleLoom"
APP_NAME_EN = "SubtitleLoom"
VERSION = "1.3.0"
GITHUB = "https://github.com/hjcsammy/SubtitleLoom"
LICENSE = "MIT"


def as_dict() -> dict:
    return {
        "name": APP_NAME,
        "name_en": APP_NAME_EN,
        "version": VERSION,
        "github": GITHUB,
        "license": LICENSE,
    }
