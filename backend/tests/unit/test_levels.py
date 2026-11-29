from app.analysis.levels import parse

FFMPEG_OUTPUT = """
[silencedetect @ 0x1] silence_start: 0
[silencedetect @ 0x1] silence_end: 0.71 | silence_duration: 0.71
[silencedetect @ 0x1] silence_start: 12.5
[silencedetect @ 0x1] silence_end: 13.1 | silence_duration: 0.6
[silencedetect @ 0x1] silence_start: 88.6
[Parsed_astats_0 @ 0x2] Overall
[Parsed_astats_0 @ 0x2] Peak level dB: -4.66
[Parsed_astats_0 @ 0x2] RMS level dB: -20.00
[Parsed_astats_0 @ 0x2] RMS peak dB: -12.1
[Parsed_astats_0 @ 0x2] RMS trough dB: -77.88
[silencedetect @ 0x1] silence_end: 91.04 | silence_duration: 2.44
"""


def test_levels_and_room_tone_are_read_from_ffmpeg() -> None:
    levels = parse(FFMPEG_OUTPUT, duration_s=91.04)

    assert levels.peak_db == -4.66
    assert levels.rms_db == -20.0
    assert levels.noise_floor_db == -77.88
    assert levels.head_silence_s == 0.71
    assert levels.tail_silence_s == 2.44


def test_no_room_tone_and_digital_silence() -> None:
    output = FFMPEG_OUTPUT.replace("silence_start: 0\n", "silence_start: 3\n").replace(
        "RMS trough dB: -77.88", "RMS trough dB: -inf"
    )
    output = output.replace("silence_end: 91.04", "silence_end: 89.0")

    levels = parse(output, duration_s=91.04)

    assert levels.head_silence_s == 0.0
    assert levels.tail_silence_s == 0.0
    assert levels.noise_floor_db == -120.0


def test_a_silent_file_is_all_head() -> None:
    output = "silence_start: 0\nOverall\nPeak level dB: -inf\nRMS level dB: -inf\nRMS trough dB: -inf\n"

    levels = parse(output, duration_s=5.0)

    assert levels.head_silence_s == 5.0
    assert levels.tail_silence_s == 0.0
