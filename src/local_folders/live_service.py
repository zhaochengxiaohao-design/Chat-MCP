"""Reload local permissions on every call, including already-open host sessions."""
import json
from pathlib import Path

from .manager import read_private
from .reader import Denied, Service


class LiveService:
    def __init__(self, config):
        self.config = Path(config)

    def call(self, name, arguments):
        before = read_private(self.config)
        data = json.loads(before)
        if data.get("enabled", True) is not True:
            raise Denied("Reading is paused. Resume it in the local folder settings app.")
        result = Service(self.config, data=data).call(name, arguments)
        # A revocation during a slow search must discard its result as well.
        if read_private(self.config) != before:
            raise Denied("Folder permissions changed during this request. Retry with the current settings.")
        return result
