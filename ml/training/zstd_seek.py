"""Read members of a remote tar.zst archive from the middle, without the bytes before them.

A zstd frame is a chain of blocks, each with a 3-byte header (last-block flag,
type, size <= 128 KiB). Given a window of compressed bytes fetched with an HTTP
range request:
1. find the block chain: the first offset from which consecutive block headers
   are valid and run to the end of the window (a random offset fails within a
   few headers);
2. decode from the first block that does not depend on entropy tables of earlier,
   unseen blocks, inside a synthetic frame header with the archive's window size
   and a zero-filled dictionary standing in for the unseen history;
3. decode the window twice more: once a few blocks later with a different
   stand-in history, once from that later block with yet another history and
   other initial repeat offsets (a zstd-format dictionary); a byte that depends
   on anything unseen (data before the window, the repeat offsets) differs
   between the decodings, and wrong bytes can travel far through chained
   back-references, so only bytes on which all three agree are trusted;
4. find tar headers (checksum-verified) in the decoded bytes and cut out the
   members that lie completely inside and consist only of trusted bytes.
`training.fetch` still checks every image against the per-file statistics in the
dataset's metadata.csv.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import requests
import urllib3
import zstandard

from pipeline.errors import PipelineError

log = logging.getLogger(__name__)

MAGIC = b"\x28\xb5\x2f\xfd"
MAX_BLOCK = 128 * 1024
TAR_BLOCK = 512


@dataclass
class RemoteArchive:
    url: str
    retries: int = 30
    size: int = 0
    window_descriptor: int = 0
    window_size: int = 0
    bytes_downloaded: int = 0  # every byte received, failed reads included
    chunk: int = 1 << 20
    workers: int = 8
    read_timeout: float = 4.0
    _session: requests.Session = field(default_factory=requests.Session, repr=False)
    _local: threading.local = field(default_factory=threading.local, repr=False)
    _count_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def open(self) -> "RemoteArchive":
        r = self._session.head(self.url, allow_redirects=True, timeout=(30, 120))
        r.raise_for_status()
        self.size = int(r.headers["content-length"])
        head = self.get(0, 32)
        if head[:4] != MAGIC:
            raise PipelineError(f"{self.url} is not a zstd stream")
        fhd = head[4]
        if fhd & 0x20 or fhd & 0x03:  # single segment (no window descriptor) or dictionary id
            raise PipelineError(f"{self.url}: unsupported zstd frame header 0x{fhd:02x}")
        self.window_descriptor = head[5]
        exp, mant = self.window_descriptor >> 3, self.window_descriptor & 7
        base = 1 << (10 + exp)
        self.window_size = base + (base // 8) * mant
        return self

    def _get_one(self, url: str, start: int, end: int) -> bytes:
        """One range request; a stalled connection (no bytes for `read_timeout` s) is
        dropped and retried, which on a congested CDN link is far faster than waiting."""
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = self._local.session = requests.Session()
        for attempt in range(self.retries):
            try:
                with sess.get(url, headers={"Range": f"bytes={start}-{end}"}, stream=True,
                              timeout=(10, self.read_timeout)) as r:
                    if r.status_code in (401, 403, 410):  # signed CDN link expired
                        url = self._resolve()
                        raise requests.HTTPError(f"HTTP {r.status_code}, link refreshed")
                    if r.status_code != 206:  # never read a full-file reply into memory
                        raise requests.HTTPError(f"range request answered with HTTP {r.status_code}")
                    want, buf = end - start + 1, bytearray()
                    try:
                        while len(buf) < want:
                            piece = r.raw.read(min(1 << 16, want - len(buf)), decode_content=True)
                            if not piece:
                                break
                            buf += piece
                    finally:  # bytes of a failed or short read count against the cap too
                        with self._count_lock:
                            self.bytes_downloaded += len(buf)
                    data = bytes(buf)
                if len(data) != end - start + 1:
                    raise requests.HTTPError(f"short read {len(data)} of {end - start + 1} bytes")
                return data
            except (requests.RequestException, urllib3.exceptions.HTTPError, OSError) as exc:
                wait = min(30, 0.5 * 2 ** attempt)
                log.debug("range %d-%d failed (%s), retry in %.1fs", start, end, exc, wait)
                time.sleep(wait)
        raise PipelineError(f"range {start}-{end} of {self.url} failed {self.retries} times")

    def _resolve(self) -> str:
        r = self._session.head(self.url, allow_redirects=True, timeout=(30, 60))
        r.raise_for_status()
        return r.url

    def get(self, start: int, length: int) -> bytes:
        """Bytes [start, start+length) in parallel chunks; at most `length` bytes in memory."""
        from concurrent.futures import ThreadPoolExecutor

        end = min(self.size or start + length, start + length)
        url = self._resolve()
        parts = [(a, min(a + self.chunk, end) - 1) for a in range(start, end, self.chunk)]
        with ThreadPoolExecutor(self.workers) as ex:
            data = b"".join(ex.map(lambda p: self._get_one(url, *p), parts))
        return data


def block_chain(buf: bytes, scan: int = MAX_BLOCK + 3, min_blocks: int = 8) -> list[tuple[int, int, int]]:
    """[(offset, block type, bytes after the header)] of the first chain of valid block
    headers that runs to the end of buf (or to a last-block flag)."""
    n = len(buf)
    for start in range(min(scan, n - 3)):
        pos, chain = start, []
        ok = True
        while pos + 3 <= n:
            h = int.from_bytes(buf[pos:pos + 3], "little")
            btype, bsize = (h >> 1) & 3, h >> 3
            if btype == 3 or bsize > MAX_BLOCK:
                ok = False
                break
            body = 1 if btype == 1 else bsize
            chain.append((pos, btype, body))
            pos += 3 + body
            if h & 1:  # last block of the frame
                break
        if ok and len(chain) >= min_blocks:
            return chain
    raise PipelineError("no zstd block chain found in the window")


def _fill(window_size: int, seed: int) -> bytes:
    """Stand-in for the unseen history: zeros, or bytes 1..255 that are never 0."""
    if seed == 0:
        return b"\0" * window_size
    import numpy as np

    return np.random.default_rng(seed).integers(1, 256, window_size, dtype=np.uint8).tobytes()


_DICT_HEADER: bytes | None = None


def _window(size: int) -> tuple[int, int]:
    """Smallest window descriptor (exponent only) whose window holds `size` bytes, and that window."""
    exp = max(0, (size - 1).bit_length() - 10)
    if exp > 21:  # window log 31: zstd's limit
        raise PipelineError(f"a window of {size} bytes is too large to decode")
    return exp << 3, 1 << (10 + exp)


def _dict_header() -> bytes:
    """Magic, id and entropy tables of a valid zstd-format dictionary, up to (not
    including) its three repeat offsets. A zstd-format dictionary is the only way to
    start a frame with repeat offsets other than (1, 4, 8); its tables are never used,
    because decoding starts only at blocks that carry their own tables."""
    global _DICT_HEADER
    if _DICT_HEADER is None:
        import struct

        import numpy as np

        rng = np.random.default_rng(0)
        words = [bytes(rng.integers(97, 123, int(rng.integers(3, 9)), dtype=np.uint8)) for _ in range(300)]
        samples = [b" ".join(words[j] for j in rng.integers(0, 300, 200)) for _ in range(2000)]
        raw = zstandard.train_dictionary(16384, samples).as_bytes()
        default = struct.pack("<3I", 1, 4, 8)  # ZDICT writes the default repeat offsets
        if raw.count(default) != 1:
            raise PipelineError("could not locate the repeat offsets in the helper dictionary")
        _DICT_HEADER = raw[:raw.index(default)]
    return _DICT_HEADER


def _history(window_size: int, seed: int, reps: tuple[int, int, int] | None) -> zstandard.ZstdCompressionDict:
    fill = _fill(window_size, seed)
    if reps is None:  # raw content: repeat offsets start at (1, 4, 8)
        return zstandard.ZstdCompressionDict(fill, dict_type=zstandard.DICT_TYPE_RAWCONTENT)
    import struct

    return zstandard.ZstdCompressionDict(_dict_header() + struct.pack("<3I", *reps) + fill,
                                         dict_type=zstandard.DICT_TYPE_FULLDICT)


def _decode_from(buf: bytes, blocks: list[tuple[int, int, int]], first: int, window_descriptor: int,
                 window_size: int, seed: int, reps: tuple[int, int, int] | None = None
                 ) -> tuple[bytes, list[int]] | None:
    """Decode blocks[first:] after a synthetic frame header. Returns (output, output
    length before each decoded block and after the last), or None if the start fails."""
    header = MAGIC + bytes([0x00, window_descriptor])
    out, cum = bytearray(), [0]
    try:
        d = zstandard.ZstdDecompressor(dict_data=_history(window_size, seed, reps),
                                       max_window_size=max(window_size, 1 << 20)).decompressobj()
        for j, (pos, _, body) in enumerate(blocks[first:]):
            piece = buf[pos:pos + 3 + body]
            out += d.decompress(header + piece if j == 0 else piece)
            cum.append(len(out))
    except zstandard.ZstdError:
        if len(cum) < 8:
            return None  # this start needs entropy tables of earlier blocks
        log.debug("decode stopped after %d blocks", len(cum) - 1)
    return bytes(out), cum


def decode_window(buf: bytes, chain: list[tuple[int, int, int]], window_descriptor: int, window_size: int,
                  gap: int = 4):
    """Decode a window three times and keep only what all decodings agree on.

    Two things before the window are unknown: the history (earlier output) and the
    three repeat offsets. A starts at the first block that decodes, with a zero
    history; B starts at least `gap` blocks later with a random, never-zero history;
    both start with the default repeat offsets. C starts where B starts, with another
    random, never-zero history longer than the window plus all of C's output, and
    with repeat offsets just short of that length: whenever C uses an initial repeat
    offset, it copies from that random history, never from its own output (a first
    version with fixed offsets of 200-400 KB was fooled once its output passed them).
    A byte copied from before the window is 0 in A and never 0 in B, so they differ.
    A byte that depends on the unknown repeat offsets is copied from random history
    in C, so it differs from B even when A and B run in lockstep (no sequences
    between their starts) on constant data; a chance match of a whole copy (at least
    3 bytes) has probability below 255**-3. Wrong bytes copied again stay different.
    A byte equal in A, B and C is therefore the true byte, up to that chance.
    Returns (B's output, B's per-block output offsets, index of B's first block,
    complete blocks, boolean array: the byte is trusted).
    """
    import numpy as np

    complete = [b for b in chain if b[0] + 3 + b[2] <= len(buf)]
    a = next(((i, r) for i in range(min(len(complete), 16))
              if (r := _decode_from(buf, complete, i, window_descriptor, window_size, 0))), None)
    if a is None:
        raise PipelineError("could not start decoding in the window")
    ia, (out_a, cum_a) = a
    b = next(((i, r) for i in range(ia + gap, min(len(complete), ia + gap + 16))
              if (r := _decode_from(buf, complete, i, window_descriptor, window_size, 1))), None)
    if b is None:
        raise PipelineError("could not start a second, independent decoding in the window")
    ib, (out_b, cum_b) = b
    if ib - ia >= len(cum_a):
        raise PipelineError("the first decoding stopped before the second one started")
    # C's output has B's length (block output sizes do not depend on the history).
    wd_c, ws_c = _window(window_size + len(out_b) + 3)
    c = _decode_from(buf, complete, ib, wd_c, ws_c, 2, (ws_c, ws_c - 1, ws_c - 2))
    if c is None:
        raise PipelineError("the third decoding could not start where the second did")
    out_c, _ = c
    shift = cum_a[ib - ia]
    n = max(0, min(len(out_b), len(out_a) - shift, len(out_c)))
    vb = np.frombuffer(out_b, np.uint8, n)
    agree = np.zeros(len(out_b), bool)
    agree[:n] = (vb == np.frombuffer(out_a, np.uint8, n, offset=shift)) & (vb == np.frombuffer(out_c, np.uint8, n))
    return out_b, cum_b, ib, complete, agree


def _tar_header(h: bytes) -> tuple[str, int, bytes] | None:
    if len(h) < TAR_BLOCK or h[257:262] != b"ustar":
        return None
    try:
        chk = int(h[148:156].split(b"\0")[0].strip() or b"0", 8)
        size = int(h[124:136].split(b"\0")[0].strip() or b"0", 8)
    except ValueError:
        return None
    if chk != sum(h[:148]) + 8 * 32 + sum(h[156:TAR_BLOCK]):
        return None
    prefix = h[345:500].split(b"\0")[0].decode("utf-8", "replace")
    name = h[:100].split(b"\0")[0].decode("utf-8", "replace")
    return (f"{prefix}/{name}" if prefix else name), size, h[156:157]


def tar_members(data: bytes, ok=None) -> list[tuple[str, bytes, int]]:
    """(name, bytes, offset of the header) of regular files lying completely in data.
    With `ok` (boolean per byte), a member is kept only if all its bytes are ok."""
    import numpy as np

    bad = None if ok is None else np.concatenate([[0], np.cumsum(~ok)])
    out = []
    pos = data.find(b"ustar", 257)
    while pos != -1:
        p = pos - 257
        h = _tar_header(data[p:p + TAR_BLOCK])
        if h:
            name, size, typeflag = h
            end = p + TAR_BLOCK + size
            if end <= len(data) and typeflag in (b"0", b"\0") and (bad is None or bad[end] == bad[p]):
                out.append((name, data[p + TAR_BLOCK:end], p))
        pos = data.find(b"ustar", pos + 1)
    return out


def read_members(arc: RemoteArchive, start: int, length: int) -> list[tuple[str, bytes, int]]:
    """Members lying completely inside compressed bytes [start, start+length), each with
    the compressed offset of the block holding its tar header (to locate later windows)."""
    import bisect

    buf = arc.get(start, length)
    if start == 0:  # the real frame header: decode exactly, nothing is unseen
        data = zstandard.ZstdDecompressor(max_window_size=max(arc.window_size, 1 << 20)).decompressobj().decompress(buf)
        ratio = len(buf) / max(1, len(data))
        return [(n, b, int(off * ratio)) for n, b, off in tar_members(data)]
    data, cum, first, blocks, agree = decode_window(buf, block_chain(buf), arc.window_descriptor, arc.window_size)
    out = []
    for name, body, off in tar_members(data, agree):
        j = bisect.bisect_right(cum, off) - 1
        out.append((name, body, start + blocks[first + j][0]))
    return out
