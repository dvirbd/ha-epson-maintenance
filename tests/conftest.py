"""Synthetic fixtures only; never connect to an actual printer in CI."""

import sys

import pytest


@pytest.fixture(autouse=True)
def custom_integrations(request):
    if sys.platform != "win32":
        request.getfixturevalue("enable_custom_integrations")
    yield
