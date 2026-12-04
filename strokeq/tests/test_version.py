"""Version compatibility (ruling R35): game files of the versions in GAMEFILE_VERSIONS load (sq1-v3 files under
sq1-v4); any other game-file version is refused. Models and run configs of an older version in
LEGACY_MODEL_VERSIONS load only with allow_legacy, and resuming a run of another version is a code change."""
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq import play, train_bc
from strokeq.check_equivalent import load_recording
from strokeq.encode import CHANNELS, GLOBALS_IN
from strokeq.gamefile import read_game
from strokeq.model import StrokeNet, encoder_hash, load_model
from strokeq.version import GAMEFILE_VERSIONS, LEGACY_MODEL_VERSIONS, STROKEQ_VERSION

ARCH = {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 8}


def test_version_lists():
    assert STROKEQ_VERSION == "sq1-v5"
    assert GAMEFILE_VERSIONS == {"sq1-v3", "sq1-v4", "sq1-v5"} and STROKEQ_VERSION in GAMEFILE_VERSIONS
    assert LEGACY_MODEL_VERSIONS == {"sq1-v3", "sq1-v4"} and STROKEQ_VERSION not in LEGACY_MODEL_VERSIONS


def _game_file(path, version, seed=50000):
    """A game file with no decisions and an empty recording: enough for every loader's version check."""
    meta = {"version": version, "seed": seed, "kind": "clean"}
    empty = {f"{k}_{s}": np.zeros((0, 3) if k == "decisions" else 0, np.int32)
             for k in ("decisions", "intended", "perturbed", "burst_id", "accepted") for s in ("A", "B")}
    np.savez(path, meta=np.frombuffer(json.dumps(meta).encode(), np.uint8), frame_step=np.zeros(0, np.int32),
             recording=np.frombuffer(json.dumps({"seed": seed, "actions": []}).encode(), np.uint8), **empty)
    return path


@pytest.mark.parametrize("version", ["sq1-v3", "sq1-v4", "sq1-v5"])
def test_listed_game_file_versions_load(tmp_path, version):
    path = _game_file(tmp_path / "50000.npz", version)
    assert read_game(path).meta["version"] == version
    (ref,) = train_bc.index_games([path], "B")
    assert ref.seed == 50000 and ref.n == 0
    load_recording.cache_clear()
    assert load_recording(str(path))[0] == 50000


@pytest.mark.parametrize("version", ["sq1-v2", "sq1-v6", None])
def test_other_game_file_versions_refused(tmp_path, version):
    path = _game_file(tmp_path / "50000.npz", version)
    with pytest.raises(ValueError, match="game file version"):
        read_game(path)
    with pytest.raises(ValueError, match="game file version"):
        train_bc.index_games([path], "B")
    load_recording.cache_clear()
    with pytest.raises(ValueError, match="game file version"):
        load_recording(str(path))


def _model_folder(folder, version):
    folder.mkdir(parents=True)
    torch.save({"version": version, "arch": ARCH, "state_dict": StrokeNet(**ARCH).state_dict(),
                "encoder_hash": encoder_hash()}, folder / "model.pt")
    (folder / "config.json").write_text(json.dumps({"version": version, "args": {"setting": "B", "flood": 1},
                                                    "arch": ARCH, "encoder_hash": encoder_hash()}))
    return folder / "model.pt"


def test_sq1_v3_model_needs_allow_legacy(tmp_path, capsys):
    """A sq1-v3 model (model.pt and config.json) is refused without allow_legacy and loads with it, with a warning
    that names the version; the encoder hash is still checked."""
    model = _model_folder(tmp_path / "v3", "sq1-v3")
    with pytest.raises(ValueError, match="allow-legacy"):
        load_model(model)
    with pytest.raises(ValueError, match="allow-legacy"):
        play.model_settings(model)
    capsys.readouterr()
    assert not load_model(model, allow_legacy=True).training
    assert "'sq1-v3' model" in capsys.readouterr().err
    assert play.model_settings(model, allow_legacy=True)["setting"] == "B"
    assert "'sq1-v3' model" in capsys.readouterr().err
    saved = torch.load(model, weights_only=True)
    torch.save({**saved, "encoder_hash": "0" * 64}, model)
    with pytest.raises(ValueError, match="encoder_hash"):
        load_model(model, allow_legacy=True)
    assert play.main(["--model", str(model), "--seeds", "60500", "--run", "t", "--out", str(tmp_path)]) == 2


@pytest.mark.parametrize("version", ["sq1-v2", "sq1-v9"])
def test_unlisted_model_version_refused_even_with_allow_legacy(tmp_path, version):
    model = _model_folder(tmp_path / version, version)
    for allow in (False, True):
        with pytest.raises(ValueError, match="model version"):
            load_model(model, allow_legacy=allow)
        with pytest.raises(ValueError, match="model version"):
            play.model_settings(model, allow_legacy=allow)


def test_legacy_model_loads_with_flag(tmp_path, capsys):
    """sq1-v5 (Plan 2 Task 6): a sq1-v4 model such as t13-main loads only with allow_legacy=True, with a warning
    that names its version."""
    model = _model_folder(tmp_path / "v4", "sq1-v4")
    with pytest.raises(ValueError, match="allow-legacy"):
        load_model(model)
    with pytest.raises(ValueError, match="allow-legacy"):
        play.model_settings(model)
    capsys.readouterr()
    assert not load_model(model, allow_legacy=True).training
    assert "'sq1-v4' model" in capsys.readouterr().err


def test_current_model_version_loads(tmp_path, capsys):
    model = _model_folder(tmp_path / "current", STROKEQ_VERSION)
    assert not load_model(model).training and play.model_settings(model)["flood"] is True
    assert "warning" not in capsys.readouterr().err


def test_resume_of_an_older_version_run_is_a_code_change():
    """Same git HEAD and encoder hash, but the run is sq1-v3: resuming it under sq1-v4 is a code change."""
    head, enc = "a" * 40, "e" * 64
    run = {"version": "sq1-v3", "git": head, "encoder_hash": enc, "resumes": []}
    (problem,) = train_bc.resume_code_problems(run, head, False, enc)
    assert "'sq1-v3'" in problem and STROKEQ_VERSION in problem
    assert train_bc.resume_code_problems({**run, "version": STROKEQ_VERSION}, head, False, enc) == []
