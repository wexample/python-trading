from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from harness import Harness


@pytest.fixture
def make(tmp_path) -> Iterator[Callable[..., Harness]]:
    """Builds the account a test drives, with the options it needs."""
    made: list[Harness] = []

    def build(**options: Any) -> Harness:
        made.append(Harness(tmp_path, **options))
        return made[-1]

    yield build
    for harness in made:
        harness.factory.dispose()


@pytest.fixture
def account(make) -> Harness:
    return make()
