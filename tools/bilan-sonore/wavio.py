"""Lecture des WAV du bilan, en-tête « extensible » compris.

flac -d écrit un WAV 24 bits avec l'en-tête WAVE_FORMAT_EXTENSIBLE (étiquette 0xFFFE) : le module wave de Python ne
le lit qu'à partir de la version 3.12. Quand les échantillons sont des entiers PCM, l'étiquette est lue comme celle
d'un WAV PCM ordinaire, sans toucher au fichier. Python 3 seul, sans module à installer.
"""
import io, struct, wave


def _pcm_tag_at(path):
    """Position de l'étiquette de format à lire comme PCM (1), ou None si elle n'est pas à changer."""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return None
        while True:
            ch = f.read(8)
            if len(ch) < 8:
                return None
            cid, size = ch[:4], struct.unpack("<I", ch[4:])[0]
            if cid == b"fmt ":
                at = f.tell()
                fmt = f.read(size)
                tag = struct.unpack("<H", fmt[:2])[0]
                # extensible : sous-format (GUID) à l'octet 24, ses deux premiers octets donnent le format réel
                if tag == 0xFFFE and len(fmt) >= 26 and struct.unpack("<H", fmt[24:26])[0] == 1:
                    return at
                return None
            f.seek(size + (size & 1), 1)


class _PcmTag(io.RawIOBase):
    def __init__(self, path, at):
        self.f, self.at = open(path, "rb"), at

    def readable(self):
        return True

    def seekable(self):
        return True

    def read(self, n=-1):
        p = self.f.tell()
        b = self.f.read(n)
        if self.at is not None and p <= self.at + 1 and self.at < p + len(b):
            b = bytearray(b)
            for i, v in ((self.at, 1), (self.at + 1, 0)):
                if p <= i < p + len(b):
                    b[i - p] = v
            b = bytes(b)
        return b

    def seek(self, off, whence=0):
        return self.f.seek(off, whence)

    def tell(self):
        return self.f.tell()

    def close(self):
        self.f.close()
        super().close()


class _Read(wave.Wave_read):
    def __init__(self, path):
        self._raw = _PcmTag(path, _pcm_tag_at(path))
        try:
            super().__init__(self._raw)
        except Exception:
            self._raw.close()
            raise

    def close(self):
        try:
            super().close()
        finally:
            self._raw.close()


def open_wav(path):
    """Comme wave.open(path, "rb"), en-tête extensible PCM compris ; s'emploie aussi avec « with »."""
    return _Read(path)
