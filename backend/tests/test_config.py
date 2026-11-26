import pytest
from pydantic import ValidationError

from davicash.core.config import Settings


def test_execution_mode_only_paper():
    assert Settings(execution_mode="paper").execution_mode == "paper"
    with pytest.raises(ValidationError):
        Settings(execution_mode="live")


def test_oanda_live_rejected():
    with pytest.raises(ValidationError):
        Settings(oanda_environment="live")
    assert Settings().oanda_environment == "practice"
