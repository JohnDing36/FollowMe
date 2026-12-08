import json
import pytest
from followme_local.model_port import DisconnectedModel, ModelSettings, ModelUnavailable


def test_unconfigured_model_does_not_fabricate_answer():
    with pytest.raises(ModelUnavailable):
        ModelSettings.from_mapping({})
    with pytest.raises(ModelUnavailable, match="预设答复"):
        DisconnectedModel().analyze(task_instruction="检查合计", authorized_snapshot_json=())


def test_settings_are_external_and_secret_is_not_in_status_or_repr():
    values = dict(MAAS_BASE_URL="https://example.invalid/openai/v1", MAAS_MODEL="candidate-from-config",
                  MAAS_MODEL_FAST="backup-from-config", MAAS_API_KEY="not-a-real-test-key")
    settings = ModelSettings.from_mapping(values)
    assert settings.model == values["MAAS_MODEL"]
    assert values["MAAS_API_KEY"] not in repr(settings)
    assert values["MAAS_API_KEY"] not in json.dumps(settings.public_status())
    assert not settings.public_status()["verified_call"]


@pytest.mark.parametrize("changes", [dict(MAAS_BASE_URL="http://example.invalid"), dict(MAAS_BASE_URL="https://user:pass@example.invalid"),
    dict(MAAS_TIMEOUT="nan"), dict(MAAS_TIMEOUT="0"), dict(MAAS_MAX_RETRIES="4")])
def test_invalid_model_configuration_rejected(changes):
    values = dict(MAAS_BASE_URL="https://example.invalid/v1", MAAS_MODEL="test", MAAS_API_KEY="test-not-real")
    values.update(changes)
    with pytest.raises(ValueError):
        ModelSettings.from_mapping(values)
