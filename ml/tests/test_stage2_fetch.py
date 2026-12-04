"""Reading tar members from the middle of a tar.zst stream, and the download cap."""

import io
import tarfile

import numpy as np
import pytest
import zstandard

from training import fetch, zstd_seek


class LocalArchive(zstd_seek.RemoteArchive):
    """RemoteArchive over bytes in memory (no network)."""

    def __init__(self, data: bytes):
        super().__init__(url="memory://")
        self.data = data

    def open(self):
        self.size = len(self.data)
        fhd = self.data[4]
        assert not fhd & 0x20, "test stream must carry a window descriptor"
        self.window_descriptor = self.data[5]
        exp, mant = self.window_descriptor >> 3, self.window_descriptor & 7
        base = 1 << (10 + exp)
        self.window_size = base + (base // 8) * mant
        return self

    def get(self, start, length):
        out = self.data[start:start + length]
        self.bytes_downloaded += len(out)
        return out


def _members(n=20, seed=0, part_bytes=200_000):
    """Members larger than the 512 KiB zstd window by default, like the dataset's
    2.4 MB rasters, so a header cannot copy bytes from the previous header."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        part = rng.integers(0, 256, part_bytes, dtype=np.uint8).tobytes()
        # Repeats give back-references inside the zstd window, like real rasters.
        out.append((f"val/A/T_{i:05d}_A.tif", part * 3 + part[: int(rng.integers(1, 5000))]))
    return out


def _tar_zst(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    params = zstandard.ZstdCompressionParameters.from_level(3, window_log=19, write_content_size=False)
    out = io.BytesIO()
    cctx = zstandard.ZstdCompressor(compression_params=params)
    with cctx.stream_writer(out, closefd=False) as w:
        raw = buf.getvalue()
        for i in range(0, len(raw), 1 << 16):  # streamed, as the dataset's archives were
            w.write(raw[i:i + (1 << 16)])
    return out.getvalue()


def test_members_from_the_middle_are_byte_identical():
    members = _members()
    data = _tar_zst(members)
    arc = LocalArchive(data).open()
    assert arc.window_size == 1 << 19
    start, length = len(data) // 3, len(data) // 3
    got = zstd_seek.read_members(arc, start, length)
    assert len(got) >= 3
    truth = dict(members)
    names = [n for n, _, _ in got]
    assert names == sorted(names) and len(set(names)) == len(names)
    for name, body, off in got:
        assert body == truth[name], name
        assert start <= off < start + length
    # Nothing from the start of the stream is needed, and only the window was read.
    assert arc.bytes_downloaded == length
    first = int(names[0].split("_")[1])
    assert first > 0


def test_never_returns_wrong_bytes():
    # Small members: each tar header is encoded as a copy of the previous one, so
    # every header traces back to data before the window. Whatever is returned
    # must still be exact (here: nothing can be trusted).
    members = _members(40, seed=3, part_bytes=20_000)
    data = _tar_zst(members)
    truth = dict(members)
    for frac in (0.2, 0.45, 0.7):
        arc = LocalArchive(data).open()
        for name, body, _ in zstd_seek.read_members(arc, int(len(data) * frac), len(data) // 4):
            assert body == truth[name], name


def test_members_from_the_start():
    members = _members(8)
    arc = LocalArchive(_tar_zst(members)).open()
    got = zstd_seek.read_members(arc, 0, arc.size)
    assert [n for n, _, _ in got][:2] == [members[0][0], members[1][0]]
    assert all(body == dict(members)[n] for n, body, _ in got)


def test_no_block_chain_in_random_bytes():
    rng = np.random.default_rng(1)
    with pytest.raises(Exception):
        zstd_seek.block_chain(rng.integers(0, 256, 300_000, dtype=np.uint8).tobytes())


def test_download_cap(tmp_path):
    b = fetch.Budget(tmp_path, cap_gb=0.001)  # 1 MB
    b.add(600_000, "val")
    b.check(300_000)
    with pytest.raises(fetch.BudgetExceeded):
        b.check(500_000)
    # The count survives a restart.
    assert fetch.Budget(tmp_path, cap_gb=0.001).used == 600_000


def test_id_bins_cover_the_range():
    meta = [{"sample_id": f"UA_FOREST_CHANGE_TRAIN_{i:05d}_2017-2020", "split": "train"} for i in range(0, 1000)]
    spec = fetch.id_bins(meta, "train", 10)
    bins = [fetch.bin_of(i, spec) for i in range(1000)]
    assert bins[0] == 0 and bins[-1] == 9
    assert all(np.bincount(bins) == 100)


def test_unknown_repeat_offsets_never_give_trusted_wrong_bytes():
    # Built so that a match coded with a repeat offset set before the window decodes
    # to plausible bytes from a zero run (found by review): with only two decodings
    # that start with the same default repeat offsets, such bytes were trusted.
    rng = np.random.default_rng(7)
    p = 600
    members = []
    for i in range(8):
        v = rng.integers(0, 256, p, dtype=np.uint8).tobytes()
        u = rng.integers(0, 256, p - 64, dtype=np.uint8).tobytes()
        body = (u + bytes(64) + u + rng.integers(0, 256, 20_000, dtype=np.uint8).tobytes()
                + bytes(100) + v * 20 + bytes(100) + rng.integers(0, 256, 600_000, dtype=np.uint8).tobytes())
        members.append((f"val/A/T_{i:05d}_A.tif", body))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    params = zstandard.ZstdCompressionParameters.from_level(6, window_log=19, write_content_size=False)
    data = zstandard.ZstdCompressor(compression_params=params).compress(buf.getvalue())
    truth = dict(members)
    found = 0
    for start in range(5000, len(data) - 2_500_000, 37_000):
        arc = LocalArchive(data).open()
        try:
            got = zstd_seek.read_members(arc, start, 2_500_000)
        except Exception:
            continue
        for name, body, _ in got:
            assert body == truth[name], (start, name)
            found += 1
    assert found > 0
