"""The hash of an MP3's audio alone, with its tags left out.

An MP3 file is its audio frames plus optional tags: an ID3v2 block at the start (title,
artist, cover art), and an APEv2 and/or ID3v1 block at the end. Editing a tag in iTunes or a
tag editor changes those bytes and nothing else, so a hash of the whole file calls the result
new content. Hashing only the bytes between the tags means a re-tagged copy is still found as
an exact duplicate.

AudioDigest works on a stream, the way the file is saved: it skips the ID3v2 block as it
arrives and holds back the last TAIL_HOLD bytes until the end, where the trailing tags are.
"""

import hashlib
import struct

ID3V2_HEADER = 10
ID3V1_SIZE = 128
APE_FOOTER = 32
# Trailing tags larger than this (an APE tag with cover art) are hashed as if they were audio:
# the file is then only an exact duplicate of a copy with the same tag, as before.
TAIL_HOLD = 256 * 1024


def id3v2_size(head: bytes) -> int:
    """Bytes taken by an ID3v2 tag at the start of `head` (at least 10 bytes), or 0."""
    if len(head) < ID3V2_HEADER or head[:3] != b"ID3" or head[3] == 0xFF or head[4] == 0xFF:
        return 0
    size_bytes = head[6:10]
    if any(byte & 0x80 for byte in size_bytes):  # not a synchsafe integer: not a real tag
        return 0
    size = (size_bytes[0] << 21) | (size_bytes[1] << 14) | (size_bytes[2] << 7) | size_bytes[3]
    has_footer = bool(head[5] & 0x10)
    return ID3V2_HEADER + size + (ID3V2_HEADER if has_footer else 0)


def trailing_tags_size(tail: bytes) -> int:
    """Bytes at the end of `tail` taken by an ID3v1 tag and/or an APEv2 tag, in either order."""
    end = len(tail)
    for _ in range(2):
        if end >= ID3V1_SIZE and tail[end - ID3V1_SIZE : end - ID3V1_SIZE + 3] == b"TAG":
            end -= ID3V1_SIZE
            continue
        if end >= APE_FOOTER and tail[end - APE_FOOTER : end - APE_FOOTER + 8] == b"APETAGEX":
            size, _items, flags = struct.unpack_from("<III", tail, end - APE_FOOTER + 12)
            total = size + (APE_FOOTER if flags & 0x80000000 else 0)  # size excludes the header
            if 0 < total <= end:
                end -= total
                continue
        break
    return len(tail) - end


class AudioDigest:
    """SHA-256 of the audio frames only. Feed it the file in order with update()."""

    def __init__(self) -> None:
        self._hash = hashlib.sha256()
        self._head = b""  # start of the file, until it is known whether a tag is there
        self._skip = 0  # bytes of the current ID3v2 tag still to drop
        self._in_tags = True  # still at the start, where ID3v2 tags (one or more) are
        self._tail = bytearray()

    def update(self, data: bytes) -> None:
        while data:
            if self._skip:
                dropped = min(self._skip, len(data))
                data = data[dropped:]
                self._skip -= dropped
                continue
            if self._in_tags:
                self._head += data
                if len(self._head) < ID3V2_HEADER:
                    return
                data, self._head = self._head, b""
                self._skip = id3v2_size(data)
                # A file can carry several ID3v2 tags in a row (a tool adding its own in front).
                self._in_tags = self._skip > 0
                continue
            self._tail += data
            data = b""
        if len(self._tail) > TAIL_HOLD:
            cut = len(self._tail) - TAIL_HOLD
            self._hash.update(self._tail[:cut])
            del self._tail[:cut]

    def hexdigest(self) -> str:
        if self._in_tags:  # ended within 10 bytes of the start or of a tag: the rest is "audio"
            self._tail += self._head
            self._head = b""
        tail = bytes(self._tail)
        self._hash.update(tail[: len(tail) - trailing_tags_size(tail)])
        self._tail.clear()
        return self._hash.hexdigest()


def audio_sha256(data: bytes) -> str:
    digest = AudioDigest()
    digest.update(data)
    return digest.hexdigest()
