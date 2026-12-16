"""Load pre-load (ECC) and post-load (S/4) data for every enabled object.

source.type:
  folders       demo: data/<dataset>/pre/<CODE>_*.csv and post/<CODE>_*.csv, SAP technical headers
  stage_column  one file per table (<table>.csv / .parquet) holding both stages, split by a column
  bigquery      planned: same split, read with SQL from the data-lake tables
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from dqc.normalize import normalize
from dqc.reconcile import load_side


def _read(path_stem: Path) -> pd.DataFrame | None:
    for ext, reader in ((".parquet", pd.read_parquet),
                        (".csv", lambda p: pd.read_csv(p, dtype=str, keep_default_na=False))):
        p = path_stem.with_suffix(ext)
        if p.exists():
            return reader(p).astype(str)
    return None


def _apply_transforms(pre: dict, post: dict, cfg: dict) -> None:
    """Expected ECC -> S/4 conversions, applied to pre-load so they don't show as mismatches."""
    for code, obj in cfg["objects"].items():
        for field, mapping in obj.get("value_map", {}).items():
            if code in pre and field in pre[code]:
                pre[code][field] = pre[code][field].replace(mapping)
    km = cfg.get("key_map")
    if km and km["object"] in post:
        src = post[km["object"]]
        pairs = src[src[km["from"]] != ""][[km["from"], km["to"]]].drop_duplicates(km["from"])
        mapping = dict(zip(pairs[km["from"]], pairs[km["to"]]))
        for df in pre.values():
            for f in km["apply_to"]:
                if f in df:
                    df[f] = df[f].map(lambda v: mapping.get(v, v))


def load(cfg: dict, data_dir: Path) -> tuple[dict, dict, list[dict]]:
    """Return (pre, post, warnings); pre/post are {object code: normalized DataFrame}."""
    src = cfg.get("source", {"type": "folders"})
    warnings: list[dict] = []
    if src["type"] == "folders":
        return load_side(data_dir / "pre", cfg), load_side(data_dir / "post", cfg), warnings
    if src["type"] != "stage_column":
        raise NotImplementedError(f"Source type '{src['type']}' is not available yet")

    pre, post = {}, {}
    meta = set(cfg.get("meta_columns", []))
    for code, obj in cfg["objects"].items():
        df = _read(data_dir / obj["table"])
        if df is None:
            warnings.append({"object": code, "warning": f"No file for table {obj['table']}; object skipped."})
            continue
        stage = df[src["stage_column"]].str.strip().str.lower()
        keep = [c for c in df.columns if c not in meta]
        for target, value in ((pre, src["pre_value"]), (post, src["post_value"])):
            part = df.loc[stage == value.lower(), keep].reset_index(drop=True)
            target[code] = normalize(part, cfg, obj.get("columns"))
        for side, frames in (("pre", pre), ("post", post)):
            if frames[code].empty:
                warnings.append({"object": code, "warning": f"No {side}-load rows in {obj['table']}."})
    _apply_transforms(pre, post, cfg)
    return pre, post, warnings
