from bot import MAX_INPUT_BYTES, MAX_OUTPUT_BYTES
from encoder import MAX_INPUT_BYTES as ENCODER_INPUT_LIMIT
from encoder import MAX_OUTPUT_BYTES as ENCODER_OUTPUT_LIMIT


def test_all_anymp3_processing_paths_use_2000_mib_limits():
    expected = 2000 * 1024 * 1024
    assert MAX_INPUT_BYTES == expected
    assert MAX_OUTPUT_BYTES == expected
    assert ENCODER_INPUT_LIMIT == expected
    assert ENCODER_OUTPUT_LIMIT == expected
