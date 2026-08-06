import pytest

from noverlib.compat import Feature, HostInfo, SdkVersion
from noverlib.errors import SdkError


def test_sdk_versions_compare_as_numbers_not_strings() -> None:
    assert SdkVersion.parse("1.4.10") > SdkVersion.parse("1.4.9.9")
    assert str(SdkVersion.parse("1.4.5")) == "1.4.5.0"


def test_old_sdk_rejects_new_feature_during_load_check() -> None:
    host = HostInfo(True, SdkVersion.parse("1.4.4.3"))

    with pytest.raises(SdkError) as error:
        host.need(Feature.ACCOUNT_CLIENT)

    assert error.value.code == "SDK_ERROR"
    assert error.value.details["required"] == "1.4.5.0"

