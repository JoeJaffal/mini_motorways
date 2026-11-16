"""Sidecar mask cache (ruling R23): cached masks equal legal_mask on real frames of every wave kind in both settings,
stale caches refuse to load (game bytes, version stamp and mask.py hash each on its own), dedup round-trips, and
train_bc samples are identical with and without --mask-cache."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from strokeq import maskcache
from strokeq.actions import N_DRAW
from strokeq.gamefile import read_game
from strokeq.mask import legal_mask
from strokeq.tests.helpers import WORKTREE

GAMES = WORKTREE / "output" / "strokeq" / "games"
# A few real game files of each wave kind the cache serves (read for mask equality only; the held-out file is
# never trained on here).
REAL = {"w1-clean": ("50000", "50801"), "heldout": ("59900",), "w1-weak-hand": ("52200",),
        "w2-clean": ("54500",)}
FRAMES_PER_GAME = 40


def _real(wave: str, stem: str) -> Path:
    path = GAMES / wave / f"{stem}.npz"
    if not path.exists():
        pytest.skip(f"real game file {path} is not here (output/ is not in git)")
    return path


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Caches of the REAL files (one wave folder each, as build lays them out) under a temp root."""
    root = tmp_path_factory.mktemp("maskcache")
    paths = [GAMES / wave / f"{stem}.npz" for wave, stems in REAL.items() for stem in stems]
    paths = [p for p in paths if p.exists()]
    if not paths:
        pytest.skip("no real game files here")
    for p in paths:
        assert maskcache.build_one(str(p), str(root))["status"] == "built"
    return root, paths


@pytest.mark.parametrize("wave,stem", [(w, s) for w, stems in REAL.items() for s in stems])
def test_cached_masks_equal_legal_mask(built, wave, stem):
    root, _ = built
    path = _real(wave, stem)
    gf, gm = maskcache.read_game_and_masks(path, root)
    n = len(gf.frame_step)
    frames = sorted(set(np.linspace(0, n - 1, FRAMES_PER_GAME).astype(int).tolist())
                    | {int(i) for i in np.flatnonzero(gm.idx < 0)[:3]})  # a few offer-pending frames too
    assert (gm.idx >= 0).sum() > 0
    for i in frames:
        frame = gf.frame(i)
        for setting in ("A", "B"):
            got, want = gm.mask(i, frame, setting), legal_mask(frame, setting)
            assert got.dtype == want.dtype == bool and got.shape == want.shape
            assert np.array_equal(got, want), (wave, stem, i, setting)


def test_build_skips_valid_and_dedup_round_trips(built):
    root, paths = built
    path = paths[0]
    row = maskcache.build_one(str(path), str(root))
    assert row["status"] == "skipped"
    gf = read_game(path)
    idx, delta = maskcache.encode_game(gf)
    gm = maskcache.load(root, path, maskcache.hashlib.sha256(path.read_bytes()).hexdigest(), gf)
    assert np.array_equal(gm.idx, idx)
    # Deduplicated: fewer unique blocks than frames, every unique block used, first uses in order.
    used = idx[idx >= 0]
    assert len(delta) < len(idx) and set(used.tolist()) == set(range(len(delta)))
    assert np.array_equal(np.unique(used, return_index=True)[1], np.sort(np.unique(used, return_index=True)[1]))
    # Every frame's decoded draw block is the frame's own draw block (frames that share one included).
    for i in range(0, len(idx), 9):
        frame = gf.frame(i)
        draw = gm.draw(i)
        if idx[i] < 0:
            assert draw is None and int(frame.glob[maskcache._N_OFFERS]) > 0
        else:
            assert np.array_equal(draw, legal_mask(frame, "B")[:N_DRAW])
    dup = [i for i in range(len(idx)) if idx[i] >= 0 and (idx[:i] == idx[i]).any()]
    assert dup, "a real game repeats a draw block"
    for i in dup[:5]:
        assert np.array_equal(gm.draw(i), legal_mask(gf.frame(i), "B")[:N_DRAW])


def _rewrite_key(path: Path, **change) -> None:
    with np.load(path) as z:
        arrays = {k: z[k] for k in z.files}
    key = json.loads(arrays["key"].tobytes().decode("utf-8"))
    key.update(change)
    arrays["key"] = np.frombuffer(json.dumps(key).encode("utf-8"), dtype=np.uint8)
    with open(path, "wb") as f:
        np.savez_compressed(f, **arrays)


@pytest.fixture
def one(built, tmp_path):
    """A copy of one real game file and its cache under tmp_path (wave folder w), so they can be tampered with."""
    root, paths = built
    src = paths[0]
    game = tmp_path / "games" / "w" / src.name
    game.parent.mkdir(parents=True)
    shutil.copy(src, game)
    cache = tmp_path / "cache"
    (cache / "w").mkdir(parents=True)
    shutil.copy(maskcache.cache_path(root, src), maskcache.cache_path(cache, game))
    assert maskcache.check(cache, game) is None
    maskcache.read_game_and_masks(game, cache)
    return game, cache


def test_stale_game_bytes_refused(one):
    game, cache = one
    with open(game, "ab") as f:  # other bytes, same content as far as np.load is concerned
        f.write(b"\0")
    assert "game_sha256" in maskcache.check(cache, game)
    with pytest.raises(maskcache.StaleCache, match="game_sha256"):
        maskcache.read_game_and_masks(game, cache)


def test_stale_version_stamp_refused(one):
    """The cache's game_version alone differs (the game's bytes, and so its sha256, are unchanged)."""
    game, cache = one
    _rewrite_key(maskcache.cache_path(cache, game), game_version="sq1-v0")
    assert "game_version" in maskcache.check(cache, game) and "game_sha256" not in maskcache.check(cache, game)
    with pytest.raises(maskcache.StaleCache, match="game_version"):
        maskcache.read_game_and_masks(game, cache)


def test_version_stamp_is_the_game_files_own(one, monkeypatch):
    """The key holds the game file's meta["version"]: a game read with another stamp (sha unchanged) is refused."""
    game, cache = one
    real_read = maskcache.read_game

    def other_stamp(src):
        gf = real_read(src)
        gf.meta["version"] = "sq1-v9"
        return gf
    monkeypatch.setattr(maskcache, "read_game", other_stamp)
    with pytest.raises(maskcache.StaleCache, match="game_version"):
        maskcache.read_game_and_masks(game, cache)


def test_stale_mask_hash_refused(one, monkeypatch, tmp_path):
    game, cache = one
    edited = tmp_path / "mask.py"
    edited.write_bytes(maskcache.MASK_PY.read_bytes() + b"\n# edited\n")
    monkeypatch.setattr(maskcache, "MASK_PY", edited)
    assert "mask_hash" in maskcache.check(cache, game)
    with pytest.raises(maskcache.StaleCache, match="mask_hash"):
        maskcache.read_game_and_masks(game, cache)


def test_mask_hash_ignores_line_endings(monkeypatch, tmp_path):
    lf = maskcache.MASK_PY.read_bytes().replace(b"\r\n", b"\n")
    crlf = tmp_path / "crlf.py"
    crlf.write_bytes(lf.replace(b"\n", b"\r\n"))
    want = maskcache.mask_hash()
    monkeypatch.setattr(maskcache, "MASK_PY", crlf)
    assert maskcache.mask_hash() == want


def test_missing_and_format_refused(one):
    game, cache = one
    _rewrite_key(maskcache.cache_path(cache, game), format=maskcache.FORMAT + 1)
    with pytest.raises(maskcache.StaleCache, match="format"):
        maskcache.read_game_and_masks(game, cache)
    maskcache.cache_path(cache, game).unlink()
    assert "no mask cache" in maskcache.check(cache, game)
    with pytest.raises(maskcache.StaleCache, match="no mask cache"):
        maskcache.read_game_and_masks(game, cache)


def test_build_rebuilds_stale_and_verify(one):
    game, cache = one
    _rewrite_key(maskcache.cache_path(cache, game), mask_hash="0" * 64)
    summary = maskcache.build([game.parent], cache, workers=1, log=lambda s: None)
    assert summary["built"] == 1 and not summary["failed"] and not list((cache / "w").glob("*.tmp"))
    assert maskcache.check(cache, game) is None
    rep = maskcache.verify([game.parent], cache, sample=30)
    assert rep["valid"] == 1 and rep["frames_checked"] == 30 and rep["mismatches"] == 0
    maskcache.cache_path(cache, game).unlink()
    assert maskcache.main(["verify", "--games", str(game.parent), "--cache", str(cache), "--sample", "5"]) == 1


def test_full_mask_needs_a_draw_block(built):
    root, paths = built
    gf = read_game(paths[0])
    i = next(i for i in range(len(gf.frame_step)) if int(gf.frame(i).glob[maskcache._N_OFFERS]) == 0)
    with pytest.raises(ValueError):
        maskcache.full_mask(gf.frame(i), None, "B")
    with pytest.raises(ValueError):
        maskcache.full_mask(gf.frame(i), np.zeros(N_DRAW, dtype=bool), "C")


# --- train_bc ---------------------------------------------------------------------------------------------------

torch = pytest.importorskip("torch")
from strokeq import train_bc  # noqa: E402


def _samples(path, setting, cache):
    game = train_bc._Game(str(path), setting, cache)
    return [train_bc.make_sample(game, k, setting, True) for k in range(len(game.gf.intended[setting]))]


def _same(a, b):
    assert a.keys() - {"mask_cached"} == b.keys() - {"mask_cached"}
    for key in a.keys() - {"mask_cached"}:
        x, y = a[key], b[key]
        if isinstance(x, np.ndarray):
            assert x.dtype == y.dtype and x.shape == y.shape and np.array_equal(x, y), key
        else:
            assert x == y, key


@pytest.mark.parametrize("setting", ["A", "B"])
def test_make_sample_identical_with_cache(built, setting):
    root, paths = built
    path = next(p for p in paths if p.parent.name == "w1-clean")
    plain, cached = _samples(path, setting, None), _samples(path, setting, str(root))
    assert len(plain) == len(cached)
    for (s, why), (t, why2) in zip(plain, cached):
        assert why == why2 and (s is None) == (t is None)
        if s is not None:
            assert s["mask_cached"] is False and t["mask_cached"] is True
            _same(s, t)


def test_decision_stream_identical_with_cache(built):
    """The loader's batches (2 workers, the train stream's shuffling) are the same with and without the cache."""
    root, paths = built
    files = [p for p in paths if p.parent.name == "w1-clean"]
    items = train_bc.select(train_bc.index_games(files, "B"))
    a = iter(train_bc.make_loader(items, "B", True, 16, 2, seed=3, train=True))
    b = iter(train_bc.make_loader(items, "B", True, 16, 2, seed=3, train=True, mask_cache=str(root)))
    for _ in range(4):
        x, y = next(a), next(b)
        assert x["mask_cached"] == 0 and y["mask_cached"] == 16
        for key in ("planes", "glob", "mask", "target", "burst", "intended", "hazard", "hazard_w", "bc_weight"):
            assert torch.equal(x[key], y[key]), key
    del a, b


def test_train_bc_refuses_missing_cache(built, tmp_path):
    root, paths = built
    files = [str(p) for p in paths if p.parent.name == "w1-clean"]
    argv = ["--games", *files, "--setting", "B", "--out", str(tmp_path / "m"), "--steps", "1", "--batch", "4",
            "--device", "cpu", "--workers", "0"]
    with pytest.raises(SystemExit, match="no valid mask cache"):
        train_bc.main(argv + ["--mask-cache", str(tmp_path / "empty")])
    assert not (tmp_path / "m").exists()
