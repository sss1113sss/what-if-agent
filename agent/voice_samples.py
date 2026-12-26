"""One-off: the same passage in several voices, so the owner can pick by ear."""
import asyncio
import os
import sys

import edge_tts

TEXT = ("In the winter of 1405, the most feared man on Earth set out to conquer China. "
        "He was nearly seventy. He had already taken Delhi. Three years earlier he had crushed the Ottoman army "
        "at Ankara and captured its sultan. And now around two hundred thousand soldiers were marching east behind him, "
        "through snow so deep that rivers froze solid. The army never arrived. "
        "On the eighteenth of February, in the town of Otrar, the conqueror died. "
        "So today we ask: what if he hadn't?")

VOICES = [
    ("1-guy", "en-US-GuyNeural", "+0%"),
    ("2-andrew", "en-US-AndrewMultilingualNeural", "+0%"),
    ("3-brian", "en-US-BrianMultilingualNeural", "+0%"),
    ("4-ryan-british", "en-GB-RyanNeural", "+0%"),
    ("5-thomas-british", "en-GB-ThomasNeural", "+0%"),
    ("6-christopher", "en-US-ChristopherNeural", "-3%"),
]


async def one(name, voice, rate, out):
    await edge_tts.Communicate(TEXT, voice, rate=rate).save(os.path.join(out, name + ".mp3"))


def main(out):
    os.makedirs(out, exist_ok=True)
    for name, voice, rate in VOICES:
        for attempt in range(3):
            try:
                asyncio.run(one(name, voice, rate, out))
                print("ok", name)
                break
            except Exception as e:
                print("retry", name, repr(e)[:120])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "voices")
