"""Project metadata — the single place to edit when publishing a release."""

APP_NAME = "字幕工坊"
APP_NAME_EN = "SubtitleStudio"
VERSION = "1.1.3"
GITHUB = "https://github.com/hjcsammy/SubtitleStudio"
LICENSE = "MIT"


def as_dict() -> dict:
    return {
        "name": APP_NAME,
        "name_en": APP_NAME_EN,
        "version": VERSION,
        "github": GITHUB,
        "license": LICENSE,
    }
