"""Generate synthetic SAP ECC (pre-load) and S/4 (post-load) extracts with planted defects.

Never use real company data in this repo. Everything here is fake but shaped like
SE16 extracts of LFA1, LFB1, LFBK, EKKO and EKPO.
"""
from __future__ import annotations

import random
from pathlib import Path

import pandas as pd

from dqc.config import load_objects

SEED = 42
PREFIXES = ["PT", "CV", "PT", "", ""]
WORDS = ["Sinar", "Jaya", "Maju", "Bersama", "Abadi", "Mandiri", "Sentosa", "Global",
         "Tan", "Lim", "Harbour", "Lion", "Kencana", "Prima", "Nusantara", "Mega",
         "Cahaya", "Bintang", "Samudra", "Teknik", "Logistik", "Agung", "Makmur", "Raya",
         "Orchid", "Merlion", "Pacific", "Straits", "Borneo", "Andalas", "Garuda", "Mutiara"]
SUFFIXES = {"ID": ["", "Tbk", "Indonesia"], "SG": ["Pte Ltd", "Engineering Pte Ltd"],
            "MY": ["Sdn Bhd"]}
CITIES = {"ID": ["Jakarta", "Surabaya", "Bekasi", "Medan"], "SG": ["Singapore"],
          "MY": ["Kuala Lumpur", "Johor Bahru"]}
BANKS = {"ID": lambda r: str(r.randint(1000, 9999999)),       # numeric, often unpadded
         "SG": lambda r: r.choice(["DBSSSGSG", "OCBCSGSG", "UOVBSGSG"]),
         "MY": lambda r: r.choice(["MBBEMYKL", "CIBBMYKL"])}


def _names(r: random.Random, n: int) -> list[str]:
    """Unique 3-word company cores, so only planted duplicates look alike."""
    cores = set()
    while len(cores) < n:
        cores.add(" ".join(sorted(r.sample(WORDS, 3), key=WORDS.index)))
    return sorted(cores)


def _name(r: random.Random, core: str, country: str) -> str:
    prefix = r.choice(PREFIXES) if country == "ID" else ""
    suffix = r.choice(SUFFIXES[country])
    return " ".join(p for p in [prefix, core, suffix] if p)


def build_pre(n_vendors: int = 300, n_pos: int = 400, seed: int = SEED) -> dict[str, pd.DataFrame]:
    r = random.Random(seed)

    # --- LFA1: supplier general data ---
    lfa1 = []
    cores = _names(r, n_vendors)
    r.shuffle(cores)
    for i in range(n_vendors):
        land = r.choices(["ID", "SG", "MY"], weights=[6, 3, 1])[0]
        lfa1.append({"LIFNR": f"{100000 + i:010d}", "NAME1": _name(r, cores[i], land), "LAND1": land,
                     "ORT01": r.choice(CITIES[land]), "STCD1": str(r.randint(10**14, 10**15 - 1)),
                     "SPRAS": "E"})
    # planted: duplicate suppliers (same tax number, slightly different name)
    for j, src in enumerate(r.sample(lfa1[:200], 8)):
        dup = dict(src, LIFNR=f"{100000 + n_vendors + j:010d}")
        dup["NAME1"] = src["NAME1"].replace("PT ", "PT. ").upper() if "PT " in src["NAME1"] \
            else src["NAME1"] + " "
        lfa1.append(dup)
    for v in r.sample(lfa1, 10):
        v["STCD1"] = ""                                   # missing tax number
    for v, bad in zip(r.sample(lfa1, 3), ["Indonesia", "sg", "XX1"]):
        v["LAND1"] = bad                                  # invalid country
    for v in r.sample(lfa1, 15):
        v["NAME1"] = "  " + v["NAME1"] + "  "             # whitespace noise (normalized away)
    lfa1 = pd.DataFrame(lfa1)

    # --- LFB1: company code extension ---
    lfb1 = []
    for lifnr in lfa1.LIFNR:
        lfb1.append({"LIFNR": lifnr, "BUKRS": "1000", "AKONT": "0021100000",
                     "ZTERM": r.choice(["NT30", "NT45", "NT60"])})
        if r.random() < 0.4:
            lfb1.append({"LIFNR": lifnr, "BUKRS": "2000", "AKONT": "0021100000", "ZTERM": "NT30"})
    for row in r.sample(lfb1, 12):
        row["AKONT"] = ""                                 # missing reconciliation account
    lfb1 = pd.DataFrame(lfb1)

    # --- LFBK: bank details ---
    land_of = dict(zip(lfa1.LIFNR, lfa1.LAND1))
    lfbk = []
    for lifnr in lfa1.LIFNR:
        land = land_of[lifnr] if land_of[lifnr] in BANKS else "ID"
        lfbk.append({"LIFNR": lifnr, "BANKS": land, "BANKL": BANKS[land](r),
                     "BANKN": str(r.randint(10**9, 10**10 - 1))})
    lfbk = pd.DataFrame(lfbk)

    # --- EKKO: open PO headers ---
    in_1000_only = set(lfb1.LIFNR) - set(lfb1[lfb1.BUKRS == "2000"].LIFNR)
    ekko = []
    for i in range(n_pos):
        ext = lfb1.iloc[r.randrange(len(lfb1))]
        d = pd.Timestamp("2023-01-01") + pd.Timedelta(days=r.randint(0, 700))
        bedat = d.strftime("%Y%m%d") if r.random() < 0.7 else d.strftime("%d.%m.%Y")
        ekko.append({"EBELN": str(4500000000 + i), "BUKRS": ext.BUKRS, "LIFNR": ext.LIFNR,
                     "BEDAT": bedat, "WAERS": "IDR" if ext.BUKRS == "1000" else "SGD"})
    for po in r.sample(ekko, 6):                          # vendor not extended to company code
        po["BUKRS"], po["LIFNR"] = "2000", r.choice(sorted(in_1000_only))
    ekko = pd.DataFrame(ekko)

    # --- EKPO: open PO items ---
    materials = {f"MAT-{k:04d}": round(r.uniform(5, 500), 2) for k in range(50)}
    ekpo = []
    for ebeln in ekko.EBELN:
        for item in range(1, r.randint(1, 4) + 1):
            matnr = r.choice(list(materials))
            ekpo.append({"EBELN": ebeln, "EBELP": f"{item * 10:05d}", "MATNR": matnr,
                         "MENGE": str(r.randint(1, 200)),
                         "NETPR": f"{materials[matnr] * r.uniform(0.9, 1.1):.2f}",
                         "WERKS": r.choice(["ID01", "ID02", "SG01"])})
    for it in r.sample(ekpo, 10):
        it["NETPR"] = f"{float(it['NETPR']) * 100:.2f}"   # price typo (x100) -> ML anomaly
    for it in r.sample(ekpo, 4):
        it["NETPR"] = "0.00"                              # zero price
    for k in range(3):                                    # orphan items
        ekpo.append({"EBELN": str(4599999990 + k), "EBELP": "00010", "MATNR": "MAT-0001",
                     "MENGE": "5", "NETPR": "10.00", "WERKS": "ID01"})
    ekpo = pd.DataFrame(ekpo)

    return {"LFA1": lfa1, "LFB1": lfb1, "LFBK": lfbk, "EKKO": ekko, "EKPO": ekpo}


def build_post(pre: dict[str, pd.DataFrame], cfg: dict, seed: int = SEED) -> dict[str, pd.DataFrame]:
    """Simulate the S/4 load: correct format conversion plus a few real migration defects."""
    from dqc.normalize import normalize

    r = random.Random(seed + 1)
    post = {t: normalize(df.copy(), cfg) for t, df in pre.items()}
    post["LFA1"]["SPRAS"] = "EN"                          # S/4 shows 2-char language (equivalent)

    # migration defects
    post["LFA1"] = post["LFA1"].drop(r.sample(range(len(post["LFA1"])), 5))          # not loaded
    idx = r.sample(list(post["LFA1"].index), 4)
    post["LFA1"].loc[idx, "NAME1"] = post["LFA1"].loc[idx, "NAME1"].str[:12]          # truncated
    idx = r.sample(list(post["LFA1"].index), 3)
    post["LFA1"].loc[idx, "ORT01"] = "Unknown"                                          # wrong city
    post["EKPO"] = post["EKPO"].drop(r.sample(range(len(post["EKPO"])), 3))
    idx = r.sample(list(post["EKPO"].index), 2)
    post["EKPO"].loc[idx, "NETPR"] = (post["EKPO"].loc[idx, "NETPR"].astype(float) + 0.01).map("{:.2f}".format)
    extra = post["EKKO"].iloc[[0]].assign(EBELN="4580000001")                           # extra row
    post["EKKO"] = pd.concat([post["EKKO"], extra], ignore_index=True)

    # S/4 extracts come with Fiori labels
    return {t: df.rename(columns=cfg["fiori_labels"]) for t, df in post.items()}


def main(out_dir: str = "data/demo") -> None:
    cfg = load_objects()
    pre = build_pre()
    post = build_post(pre, cfg)
    by_table = {o["table"]: (code, o["name"]) for code, o in cfg["objects"].items()}
    for side, tables in (("pre", pre), ("post", post)):
        folder = Path(out_dir) / side
        folder.mkdir(parents=True, exist_ok=True)
        for table, df in tables.items():
            code, name = by_table[table]
            df.to_csv(folder / f"{code}_{name}_{side}.csv", index=False)
    print(f"Synthetic data written to {out_dir}/pre and {out_dir}/post")


if __name__ == "__main__":
    main()
