# ruff: noqa: E501 (the sample texts are long lines)
"""Calibrates the re-recorded take matcher (app/analysis/voice.py) on synthetic narration.

Reads four different texts with espeak-ng, then makes new takes of the first one: in a noisy
room (pink noise and mains hum), faster, slower, higher and lower in pitch, by another voice, and
a lightly reworded version. Prints the similarity of every same-text pair and every
different-text pair. Needs espeak-ng and ffmpeg (with rubberband); not part of the test suite.

    python scripts/calibrate_takes.py

Results on 2026-11-29: same text 0.37 to 0.85, different texts 0.04 at most. A pitch shift that
also moves the formants (a "chipmunk" effect, not a natural voice) drops to 0.1 and is missed.
Real takes by one narrator scored lower than these (0.26 to 0.57 for the same text, 0.01 at most
for different texts; see scripts/explain_takes.py), so RETAKE_THRESHOLD is 0.15.
"""

import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.analysis.voice import compare, features_for

T = {
    "a": "The harbour was quiet when Mara reached the end of the long pier. Fishing boats rocked against their ropes, and the gulls had given up their quarrel for the night. She opened the letter her grandfather had left her and read it again under the single lamp. It spoke of a lighthouse on the northern cape, of a key hidden beneath the third stair, and of a promise he had never been able to keep. Mara folded the paper carefully. Tomorrow she would take the morning ferry, whatever her brother said about storms. The sea had kept its secrets for forty years, and she did not intend to let it keep them for one more winter. Behind her, a door creaked open in the harbour master's office, and a tall figure stepped out into the rain.",
    "b": "Professor Okafor began every lecture the same way, by writing a single number on the board and refusing to explain it. On the first morning it was seven. The students argued about it in the corridor for an hour. Some said it was the number of chapters in the course book, others the number of exams, and one young man insisted it was the professor's lucky number from a childhood game. By the end of the term the board had held twelve numbers, and nobody had guessed the pattern. On the final day the professor wiped the board clean, turned to the class, and said that the numbers had never mattered. What mattered was that for twelve weeks they had all arrived early, curious, and ready to think. Then she picked up her bag and left the room without another word.",
    "c": "The market opened at dawn, long before the city woke. Traders unloaded crates of oranges, peppers and bright green limes, and the smell of fresh bread drifted from the bakery on the corner. Old Farid set up his table of brass lamps exactly as he had for thirty years, polishing each one with a cloth his wife had sewn. Tourists rarely bought anything, but they always stopped to look, and Farid liked to tell them stories about where each lamp had come from. One was from a palace in the south, he would say, and another had belonged to a sailor who crossed the ocean nine times. Nobody knew whether the stories were true. It did not matter. By noon the lamps were shining, the stories had been told, and Farid was content.",
    "d": "Engineers had warned for years that the old bridge could not carry the weight of modern traffic. Every report ended with the same recommendation, and every report was filed away. Then one spring the river rose higher than anyone could remember. Water pressed against the stone pillars for three days and nights. On the fourth morning a crack appeared, thin as a hair, running from the second arch to the riverbank. The mayor closed the bridge within the hour. For six months the town was divided in two, and families who had crossed the river every day for generations had to drive forty minutes to the next crossing. When the new bridge finally opened, the whole town walked across it together, and the old engineers were invited to cut the ribbon.",
    "a2": "The harbour was quiet when Mara reached the end of the long pier. Fishing boats rocked against their ropes, and the gulls had given up their quarrel for the night. She opened the letter her grandfather had left her and read it twice under the single lamp. It spoke of an old lighthouse on the northern cape, of a key hidden under the third step, and of a promise he had never managed to keep. Mara folded the letter slowly. In the morning she would take the early ferry, no matter what her brother said about the weather. The sea had kept its secrets for forty years, and she would not let it keep them another winter. Behind her, a door opened in the harbour master's office, and a tall figure walked out into the rain.",
}

NOISE = (
    "anoisesrc=color=pink:amplitude=0.06:sample_rate=22050[n];"
    "sine=frequency=50:sample_rate=22050,volume=0.05[h];"
    "[s][n][h]amix=inputs=3:duration=first:normalize=0"
)


def say(folder: Path, name: str, text: str, voice: str = "en", speed: int = 160, pitch: int = 50) -> Path:
    wav = folder / f"{name}.wav"
    subprocess.run(
        ["espeak-ng", "-v", voice, "-s", str(speed), "-p", str(pitch), "-w", str(wav), text], check=True
    )
    return wav


def mp3(wav: Path, name: str, before_noise: str | None = None) -> Path:
    out = wav.with_name(f"{name}.mp3")
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(wav)]
    if before_noise is not None:
        cmd += ["-filter_complex", f"[0:a]aresample=22050{before_noise}[s];{NOISE}"]
    subprocess.run([*cmd, "-ar", "44100", "-b:a", "192k", str(out)], check=True)
    return out


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        plain = {key: mp3(say(folder, key, text), key) for key, text in T.items()}
        a = folder / "a.wav"
        same = {
            "noisy room": mp3(a, "noisy", ""),
            "faster": mp3(say(folder, "fast", T["a"], speed=195), "fast"),
            "slower": mp3(say(folder, "slow", T["a"], speed=135), "slow"),
            "higher voice": mp3(say(folder, "high", T["a"], pitch=80), "high"),
            "lower voice": mp3(say(folder, "low", T["a"], pitch=25), "low"),
            "another voice": mp3(say(folder, "v2", T["a"], voice="en-us", pitch=40), "v2"),
            "noisy, faster, higher": mp3(a, "nfh", ",rubberband=pitch=1.2:tempo=1.15:formant=preserved"),
            "reworded": plain["a2"],
        }
        base = features_for(plain["a"])
        print("Same text, read again:")
        for label, path in same.items():
            match = compare(base, features_for(path))
            print(f"  {label:24} {match.similarity:.3f}" if match else f"  {label:24} not compared")
        print("Different texts:")
        others = [k for k in T if k not in ("a", "a2")]
        for x, y in product(["a", "a2"], others):
            match = compare(features_for(plain[x]), features_for(plain[y]))
            print(f"  {x} vs {y:20} {match.similarity:.3f}" if match else f"  {x} vs {y:20} not compared")


if __name__ == "__main__":
    main()
