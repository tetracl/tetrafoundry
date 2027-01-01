"""Acceptance test for loading the plugin in Hermes (M3 A11)."""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="pending M3.T2")
@pytest.mark.milestone
def test_m3_plugin_loads_in_hermes() -> None:
    """A11: Hermes discovers the plugin and registers its tools and commands.

    T2 fills in the body together with the plugin's manifest: it needs an installed Hermes
    and runs its plugin discovery with a temporary HERMES_HOME.
    """
    pytest.fail("the plugin does not exist yet")
