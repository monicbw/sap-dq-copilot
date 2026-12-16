"""Dummy retail / F&B article-migration data in the S/4 migration-template layout.

One CSV per table (article_mara.csv, article_marc.csv, ...) holding BOTH stages, like the
data-lake tables: stage_load = preload (ECC extract) | postload (S/4 extract).

  pre-load  ECC conventions: 18-digit zero-padded article numbers, internal UoM (ST, KAR),
            language E, dates YYYYMMDD, floats '12.500', retired type ZMER
  post-load S/4 conventions: ISO UoM (PCE, CT), language EN, ISO timestamps, ZMER -> ZSFG with a
            new '9' + number article number (old number kept in old_product_number),
            valuation prices loaded as 0 (cutover decision)

Planted defects are written to _defects.json so every check can be scored (dqc.evaluate).
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from itertools import product as cartesian
from pathlib import Path

import pandas as pd

from dqc.config import load_objects
from dqc.normalize import is_uom_field, norm_number

SEED = 7
PLANTS = ["P101", "P102", "P103", "P104", "P105"]
SALES_ORGS = ["SO10", "SO20"]
CHANNEL = "10"
BRANDS = ["Nusa", "Prima", "Sentosa", "Harbour", "Andalas", "Mutiara", "Garuda", "Borneo"]
GROUPS = {  # group: product type, base word, flavours, sizes, base price (IDR), shelf life (days)
    "BEV-COF": ("ZFIN", "Coffee", ["Latte", "Americano", "Mocha", "Cappuccino", "Caramel Macchiato",
                                   "Hazelnut Latte", "Espresso", "Vanilla Latte"], ["250ML", "350ML", "500ML", "1L"], 18000, 180),
    "BEV-TEA": ("ZFIN", "Tea", ["Jasmine", "Thai", "Matcha", "Lemon", "Peach", "Lychee", "Earl Grey", "Oolong"],
                ["250ML", "350ML", "500ML", "1L"], 12000, 180),
    "BEV-JUI": ("ZFIN", "Juice", ["Orange", "Mango", "Guava", "Apple", "Avocado", "Soursop", "Strawberry", "Melon"],
                ["250ML", "350ML", "500ML", "1L"], 15000, 180),
    "SNK-CHP": ("ZMER", "Chips", ["Original", "Cheese", "Seaweed", "Barbecue", "Balado", "Sour Cream", "Salted Egg",
                                  "Spicy"], ["60G", "120G", "250G"], 9000, 270),
    "SNK-BIS": ("ZMER", "Biscuit", ["Butter", "Chocolate", "Coconut", "Cheese Cream", "Oat", "Ginger", "Peanut",
                                    "Strawberry Cream"], ["100G", "200G", "400G"], 12000, 360),
    "RAW-DAI": ("ZRAW", "Milk", ["Fresh", "UHT", "Oat", "Almond", "Soy", "Full Cream", "Low Fat", "Skim"],
                ["1L", "5L"], 20000, 120),
    "RAW-SYR": ("ZRAW", "Syrup", ["Caramel", "Vanilla", "Hazelnut", "Brown Sugar", "Pandan", "Gula Aren", "Lychee",
                                  "Mint"], ["750ML", "1L"], 45000, 365),
    "PAK-CUP": ("ZPAK", "", ["Paper Cup", "Plastic Cup", "Dome Lid", "Flat Lid", "Straw", "Cup Sleeve",
                             "Cup Carrier", "Paper Bag"], ["8OZ", "12OZ", "16OZ", "22OZ"], 700, 0),
}
VAL_CLASS = {"ZFIN": "7920", "ZMER": "3100", "ZRAW": "3000", "ZPAK": "3050"}
MRP_TYPE = {"ZFIN": "PD", "ZMER": "ND", "ZRAW": "VB", "ZPAK": "VB"}
ECC_UOM = {"PCE": "ST", "CT": "KAR"}
LANGUAGE_FIELDS = {"language", "language_key"}
NUMBER_FIELDS = {"product_number"}
CUTOVER = date(2027, 2, 1)


class Builder:
    def __init__(self, n_articles: int, seed: int = SEED):
        self.r = random.Random(seed)
        self.n = n_articles
        self.gtin_seq = 0
        self.s4 = {}            # article number -> S/4 number
        self.articles = []
        self.t = {k: [] for k in ("AR01", "AR02", "AR03", "AR04", "AR05", "AR06", "AR07", "AR08", "AR09",
                                  "AR10", "AR11", "AR12")}
        self.manifest = []

    # ---------- helpers ----------
    def gtin(self) -> str:
        self.gtin_seq += 1
        body = f"899{self.gtin_seq:09d}"
        total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
        return body + str((10 - total % 10) % 10)

    def day(self, start: date, span: int) -> date:
        return start + timedelta(days=self.r.randint(0, span))

    @staticmethod
    def weight_kg(size: str) -> float:
        num = float("".join(ch for ch in size if ch.isdigit()))
        unit = size.lstrip("0123456789")
        return {"ML": num / 1000 * 1.03, "L": num * 1.03, "G": num / 1000, "OZ": 0.012 * num / 8}[unit]

    # ---------- clean master data ----------
    def add_article(self, num: int, group: str, brand: str, flavour: str, size: str, desc: str | None = None):
        ptype, base, _, sizes, price, shelf = GROUPS[group]
        a = {"num": num, "group": group, "ptype": ptype, "brand": brand, "size": size,
             "desc": desc or " ".join(p for p in (brand, flavour, base, size) if p),
             "size_idx": sizes.index(size), "price": price, "shelf": shelf,
             "plants": sorted(self.r.sample(PLANTS, 3)), "zmer": ptype == "ZMER"}
        self.s4[num] = f"9{num}" if a["zmer"] else str(num)
        self.articles.append(a)
        net = round(self.weight_kg(size), 3)
        gross = round(net * 1.08, 3)
        halal = group != "PAK-CUP"
        sni = group in ("BEV-JUI", "RAW-DAI")
        gtin_base, gtin_ct = self.gtin(), self.gtin()
        ct_qty = {"ZPAK": 50, "ZRAW": 6}.get(ptype, 24)
        self.t["AR01"].append({
            "product_number": num, "product_type": ptype, "product_group": group, "industry_sector": "F",
            "description": a["desc"], "language_key": "EN", "base_unit_of_measure_iso_format": "PCE",
            "gtin": gtin_base, "gtin_category": "HE", "division": "10", "brand": brand,
            "valid_from": self.day(date(2021, 1, 1), 1200), "net_weight": net, "gross_weight": gross,
            "unit_of_weight_iso_format": "KGM", "order_unit_of_measure_iso_format": "PCE",
            "sales_unit_of_measure_iso_format": "PCE", "delivery_unit_of_measure_iso_format": "PCE",
            "valuation_class": VAL_CLASS[ptype], "purchasing_group": "P01", "tax_classification": "1",
            "loading_group": "0001", "transportation_group": "0001", "abc_indicator": "B",
            "country_region_of_origin": "ID", "total_shelf_life": float(shelf),
            "minimum_remaining_shelf_life": float(shelf // 3), "batch_management_required_ind": "X" if shelf else "",
            "halal_certificate_no": f"ID{self.r.randint(10**9, 10**10 - 1)}" if halal else "",
            "halal_certificate_valid_to": self.day(date(2027, 6, 1), 900) if halal else None,
            "sni_number": "SNI 3719:2014" if sni else "",
            "sni_valid_to": self.day(date(2027, 9, 1), 900) if sni else None})
        for uom, qty, gt, w in (("PCE", 1, gtin_base, gross), ("CT", ct_qty, gtin_ct, round(gross * ct_qty * 1.05, 3))):
            self.t["AR04"].append({"product_number": num, "alternative_unit_of_measure_iso_format": uom,
                                   "denominator_for_conversion_to_base_unit": 1.0,
                                   "numerator_for_conversion_to_base_unit": float(qty), "gtin": gt,
                                   "gtin_category": "HE", "gross_weight": w, "unit_of_weight_iso_format": "KGM"})
            self.t["AR05"].append({"product_number": num, "alternative_unit_of_measure_iso_format": uom,
                                   "gtin": gt, "gtin_category": "HE"})
        self.t["AR06"].append({"product_number": num, "unit_of_measure_iso_format": "PCE", "language": "EN",
                               "text_id": "01", "sequence": 1.0, "text": a["desc"]})
        self.t["AR07"].append({"product_number": num, "country_region": "ID", "tax_category_1": "MWST",
                               "tax_classification_1": "1"})
        self.t["AR12"].append({"product_number": num, "requirement_segment": "", "year": "2026",
                               "season": self.r.choice(["S1", "S2"]), "collection": "C01"})
        mrp = MRP_TYPE[ptype]
        price = price * [1, 1.4, 1.9, 2.6][a["size_idx"]]
        for plant in a["plants"]:
            self.t["AR02"].append({
                "product_number": num, "plant": plant, "mrp_type": mrp, "mrp_controller": "001",
                "availability_check": "02", "profit_center": f"PC{plant[1:]}", "controlling_area": "1000",
                "purchasing_group": "P01", "procurement_type": "E" if ptype == "ZFIN" else "F",
                "reorder_point": float(self.r.randint(50, 500)) if mrp == "VB" else 0.0,
                "safety_stock": float(self.r.randint(10, 100)), "minimum_lot_size": float(self.r.randint(10, 50)),
                "maximum_lot_size": float(self.r.randint(500, 2000)), "lot_sizing_procedure": "EX",
                "planned_delivery_time": float(self.r.randint(1, 14)), "unit_of_issue_iso_format": "PCE",
                "batch_management_required_ind": "X" if shelf else "", "loading_group": "0001",
                "abc_indicator": "B", "base_quantity": 1.0})
            for sloc in ["S001"] + (["S002"] if self.r.random() < 0.5 else []):
                self.t["AR03"].append({"product_number": num, "plant": plant, "storage_location": sloc,
                                       "storage_bin": ""})
            self.t["AR11"].append({
                "product_number": num, "valuation_area": plant, "valuation_type": "",
                "price_control": "S" if ptype == "ZFIN" else "V", "valuation_class": VAL_CLASS[ptype],
                "inventory_price_moving_average": round(price * self.r.uniform(0.9, 1.1), 2),
                "inventory_price_standard_price": round(price * self.r.uniform(0.9, 1.1), 2),
                "price_unit_peinh": 1.0, "price_unit_bwpei": 1.0, "currency_for_lot_size_ind_cost": "IDR",
                "indicator_accounting": "X"})
            if mrp == "PD":
                self.t["AR10"].append({"product_number": num, "plant": plant, "forecast_model": "D",
                                       "hist_periods": 12.0, "forecast_periods": 3.0, "periods_per_season": 12.0,
                                       "alpha_factor": 0.2, "beta_factor": 0.1, "gamma_factor": 0.3,
                                       "delta_factor": 0.3})
        for so in SALES_ORGS:
            self.t["AR08"].append({
                "product_number": num, "sales_organization": so, "distribution_channel": CHANNEL,
                "sales_unit_iso_format": "PCE", "delivery_plant": a["plants"][0], "item_category_group": "NORM",
                "account_assignment_group": "01", "product_pricing_group": "01",
                "product_hierarchy": group.replace("-", "") + "0001", "minimum_order_quantity_in_base_uo_m": 1.0,
                "sales_period_start_date_vdvzl": date(2025, 1, 1), "sales_period_end_date_vdbzl": date(2099, 12, 31)})
            for plant in a["plants"][:2]:
                self.t["AR09"].append({
                    "product_number": num, "sales_organization": so, "distribution_channel": CHANNEL, "plant": plant,
                    "discount_allowed": "X", "valid_from_date_for_product_status": date(2025, 1, 1),
                    "sales_period_start_date": date(2025, 1, 1), "sales_period_end_date": date(2099, 12, 31)})

    def build_clean(self):
        combos = [(g, b, f, s) for g, (_, _, fl, sz, _, _) in GROUPS.items() for b, f, s in cartesian(BRANDS, fl, sz)]
        self.r.shuffle(combos)
        for i, (g, b, f, s) in enumerate(combos[: self.n]):
            self.add_article(10_000_001 + i, g, b, f, s)

    # ---------- defect planting ----------
    def key(self, code: str, row: dict, key_fields: list[str]) -> str:
        out = []
        for f in key_fields:
            v = row.get(f, "")
            if f in NUMBER_FIELDS:
                v = self.s4[v]
            elif isinstance(v, float):
                v = norm_number(str(v))
            out.append("" if v is None else str(v))
        return "/".join(out)

    def plant(self, issue: str, code: str, row: dict, field: str = ""):
        self.manifest.append({"issue": issue, "object": code, "record_key": self.key(code, row, KEYS[code]),
                              "field": field})

    def rows(self, code: str, num: int) -> list[dict]:
        return [x for x in self.t[code] if x["product_number"] == num]

    def plant_source_defects(self):
        """Data problems that exist in ECC (pre-load) and are carried into S/4 unchanged."""
        r, pool = self.r, [a for a in self.articles]
        r.shuffle(pool)

        def take(pred=lambda a: True):
            for i, a in enumerate(pool):
                if pred(a):
                    return pool.pop(i)
            raise RuntimeError("Not enough articles to plant defects; increase --articles")

        mara = lambda a: self.rows("AR01", a["num"])[0]
        self.keep = {take(lambda a: not a["zmer"])["num"] for _ in range(3)}  # dropped from post later
        self.zmer_unconverted = [take(lambda a: a["zmer"])["num"] for _ in range(2)]
        self.post_pool = pool  # reserve the remaining pool for post defects too

        for _ in range(3):
            m = mara(take()); m["description"] = ""; self.plant("missing_description", "AR01", m)
        for _ in range(3):
            m = mara(take(lambda a: a["shelf"] > 0)); m["gross_weight"] = round(m["net_weight"] * 0.8, 3)
            self.plant("gross_below_net", "AR01", m)
        for _ in range(2):
            m = mara(take()); m["base_unit_of_measure_iso_format"] = "XX"; self.plant("invalid_base_uom", "AR01", m)
        for _ in range(2):
            m = mara(take()); m["deletion_date"] = date(2026, 5, 1); self.plant("flagged_for_deletion", "AR01", m)
        for _ in range(3):
            m = mara(take(lambda a: a["group"] != "PAK-CUP")); m["halal_certificate_valid_to"] = date(2026, 10, 31)
            self.plant("halal_expired", "AR01", m)
        for _ in range(2):
            m = mara(take(lambda a: a["group"] in ("BEV-JUI", "RAW-DAI"))); m["sni_valid_to"] = date(2026, 12, 31)
            self.plant("sni_expired", "AR01", m)
        for _ in range(2):
            m = mara(take(lambda a: a["shelf"] > 0)); m["minimum_remaining_shelf_life"] = m["total_shelf_life"] + 30
            self.plant("shelf_life_inconsistent", "AR01", m)
        for _ in range(2):
            m = mara(take(lambda a: a["shelf"] > 0)); m["batch_management_required_ind"] = ""
            self.plant("batch_mgmt_missing", "AR01", m)

        marc = lambda a, pred=lambda x: True: next(x for x in self.rows("AR02", a["num"]) if pred(x))
        for k in range(2):  # MARC for an article that does not exist
            fake = 99_000_001 + k
            self.s4[fake] = str(fake)
            row = dict(self.t["AR02"][0], product_number=fake, plant="P101")
            self.t["AR02"].append(row); self.plant("marc_orphan", "AR02", row)
        for _ in range(4):
            x = marc(take()); x["profit_center"] = ""; self.plant("missing_profit_center", "AR02", x)
        for _ in range(3):
            x = marc(take()); x["minimum_lot_size"] = x["maximum_lot_size"] + 100
            self.plant("lot_size_inconsistent", "AR02", x)
        for _ in range(3):
            x = marc(take(lambda a: MRP_TYPE[a["ptype"]] == "VB")); x["reorder_point"] = 0.0
            self.plant("reorder_point_missing", "AR02", x)
        for _ in range(2):
            x = marc(take()); x["procurement_type"] = "Z"; self.plant("invalid_procurement_type", "AR02", x)

        for _ in range(2):
            a = take(); row = dict(self.rows("AR03", a["num"])[0], plant="P199", storage_location="S001")
            self.t["AR03"].append(row); self.plant("mard_orphan", "AR03", row)

        mbew = lambda a: self.rows("AR11", a["num"])[0]
        for _ in range(2):
            a = take(); row = dict(mbew(a), valuation_area="P199")
            self.t["AR11"].append(row); self.plant("mbew_orphan", "AR11", row)
        for _ in range(2):
            x = mbew(take()); x["price_control"] = "X"; self.plant("invalid_price_control", "AR11", x)
        for _ in range(2):
            x = mbew(take()); x["price_unit_peinh"] = 0.0; self.plant("invalid_price_unit", "AR11", x)
        for _ in range(2):
            x = mbew(take()); x["valuation_class"] = ""; self.plant("missing_valuation_class", "AR11", x)

        ct = lambda a, code="AR04": next(x for x in self.rows(code, a["num"])
                                        if x["alternative_unit_of_measure_iso_format"] == "CT")
        for _ in range(2):
            x = ct(take()); x["numerator_for_conversion_to_base_unit"] = 0.0
            self.plant("invalid_uom_conversion", "AR04", x)
        for _ in range(2):
            a = take(); x = self.rows("AR04", a["num"])[0]; x["numerator_for_conversion_to_base_unit"] = 2.0
            self.plant("base_uom_conversion", "AR04", x)
            self.plant("uom_weight_outlier", "AR04", x)  # wrong factor also halves the weight per unit

        for _ in range(3):
            a = take(); x, y = ct(a, "AR05"), ct(a, "AR04")
            bad = x["gtin"][:-1] + str((int(x["gtin"][-1]) + 1) % 10)
            x["gtin"] = y["gtin"] = bad; self.plant("invalid_gtin", "AR05", x)
        for _ in range(2):
            a, b = take(), take(); xa, xb = ct(a, "AR05"), ct(b, "AR05")
            xb["gtin"] = ct(b, "AR04")["gtin"] = xa["gtin"]
            self.plant("duplicate_gtin", "AR05", xa); self.plant("duplicate_gtin", "AR05", xb)
        for _ in range(2):
            a = take(); row = {"product_number": a["num"], "alternative_unit_of_measure_iso_format": "PK",
                               "gtin": self.gtin(), "gtin_category": "HE"}
            self.t["AR05"].append(row); self.plant("mean_uom_missing", "AR05", row)

        for _ in range(2):
            x = self.rows("AR06", take()["num"])[0]; x["text"] = ""; self.plant("missing_text", "AR06", x)
        for _ in range(2):
            x = self.rows("AR06", take()["num"])[0]; x["text"] = (x["text"] + " Limited Edition Promo Bundle Pack")
            self.plant("text_too_long", "AR06", x)
        for _ in range(3):
            x = self.rows("AR07", take()["num"])[0]; x["tax_classification_1"] = ""
            self.plant("missing_tax_classification", "AR07", x)

        for _ in range(2):
            a = take(); x = self.rows("AR08", a["num"])[0]
            x["delivery_plant"] = next(p for p in PLANTS if p not in a["plants"])
            self.plant("delivery_plant_not_extended", "AR08", x)
        for _ in range(2):
            x = self.rows("AR08", take()["num"])[0]; x["sales_period_start_date_vdvzl"] = date(2099, 12, 31)
            x["sales_period_end_date_vdbzl"] = date(2025, 1, 1); self.plant("sales_period_inconsistent", "AR08", x)
        for _ in range(2):
            a = take(); row = dict(self.rows("AR09", a["num"])[0], sales_organization="SO30")
            self.t["AR09"].append(row); self.plant("wlk2_without_mvke", "AR09", row)
        for _ in range(2):
            x = self.rows("AR09", take()["num"])[0]; x["sales_period_start_date"] = date(2099, 12, 31)
            x["sales_period_end_date"] = date(2025, 1, 1); self.plant("wlk2_period_inconsistent", "AR09", x)
        for _ in range(2):
            x = self.rows("AR10", take(lambda a: a["ptype"] == "ZFIN")["num"])[0]; x["alpha_factor"] = 1.5
            self.plant("invalid_forecast_parameter", "AR10", x)
        for _ in range(2):
            x = self.rows("AR12", take()["num"])[0]; x["year"] = "26"; self.plant("invalid_season_year", "AR12", x)

        # ML: valuation price typos (x100), UoM weight typos (x1000), planning outliers, duplicate articles
        for _ in range(5):
            x = mbew(take()); x["inventory_price_moving_average"] = round(x["inventory_price_moving_average"] * 100, 2)
            self.plant("valuation_price_outlier", "AR11", x)
        for _ in range(4):
            x = ct(take()); x["gross_weight"] = round(x["gross_weight"] * 1000, 3)
            self.plant("uom_weight_outlier", "AR04", x)
        for _ in range(5):
            x = marc(take(lambda a: MRP_TYPE[a["ptype"]] == "VB")); x["reorder_point"] *= 1000
            self.plant("planning_parameter_outlier", "AR02", x)
        nxt = max(self.s4) + 1
        for k in range(5):
            a = take(lambda a: a["size"].endswith(("ML", "G")) and not a["size"].endswith("KG"))
            variant = a["desc"].upper().replace(a["size"], a["size"][:-2] + " " + a["size"][-2:]
                                                if a["size"].endswith("ML") else a["size"][:-1] + " G")
            _, _, flavours, *_ = GROUPS[a["group"]]
            self.add_article(nxt + k, a["group"], a["brand"], flavours[0], a["size"], desc=variant)
            pair = "|".join(sorted([self.s4[a["num"]], self.s4[nxt + k]]))
            self.manifest.append({"issue": "duplicate_article", "object": "AR01", "record_key": pair, "field": ""})

    # ---------- rendering ----------
    def render(self, code: str, columns: dict, stage: str) -> pd.DataFrame:
        cols = [c for c in columns if c not in META]
        df = pd.DataFrame(self.t[code]).reindex(columns=cols)
        for c in cols:
            t = columns[c].upper()
            s = df[c]
            if c in NUMBER_FIELDS:
                df[c] = s.map(lambda n: f"{int(n):018d}" if stage == "pre" else self.s4[int(n)])
            elif t.startswith("TIMESTAMP"):
                df[c] = s.map(lambda d: "" if not isinstance(d, date) else
                              d.strftime("%Y%m%d") if stage == "pre" else d.strftime("%Y-%m-%d 00:00:00 UTC"))
            elif t.startswith("FLOAT"):
                df[c] = s.map(lambda x: "" if x is None or x != x else f"{x:.3f}" if stage == "pre" else str(x))
            else:
                df[c] = s.map(lambda v: "" if v is None or v != v else str(v))
                if is_uom_field(c) and stage == "pre":
                    df[c] = df[c].replace(ECC_UOM)
                if c in LANGUAGE_FIELDS and stage == "pre":
                    df[c] = df[c].replace({"EN": "E"})
        if code == "AR01" and stage == "post":
            df["product_type"] = df["product_type"].replace({"ZMER": "ZSFG"})
            df["old_product_number"] = [str(int(n)) for n in pd.DataFrame(self.t[code])["product_number"]]
        if code == "AR11" and stage == "post":  # cutover decision: prices loaded as 0, set later by SCE / stock
            df["inventory_price_moving_average"] = "0"
            df["inventory_price_standard_price"] = "0"
        return df

    def plant_post_defects(self, post: dict[str, pd.DataFrame], pre_keys: dict[str, list[str]]):
        """Migration defects: things that went wrong between the ECC extract and S/4."""
        r = self.r
        dropped = {self.s4[n] for n in self.keep}
        for code, df in post.items():
            gone = df["product_number"].isin(dropped)
            for k in pre_keys[code]:
                if k.split("/")[0] in dropped:
                    self.manifest.append({"issue": "missing_in_post", "object": code, "record_key": k, "field": ""})
            post[code] = df[~gone].reset_index(drop=True)

        clean = {self.s4[a["num"]] for a in self.post_pool}  # articles without source defects
        used: set[str] = set()

        def pick(code, n):
            df = post[code]
            ok = df.index[df["product_number"].isin(clean - used)]
            idx = r.sample(list(ok), n)
            used.update(df.loc[idx, "product_number"])
            return idx

        mard = post["AR03"]
        idx = pick("AR03", 3)
        for i in idx:
            self.manifest.append({"issue": "missing_in_post", "object": "AR03",
                                  "record_key": "/".join(mard.loc[i, KEYS["AR03"]]), "field": ""})
        post["AR03"] = mard.drop(index=idx).reset_index(drop=True)

        for code, field, change in (("AR02", "profit_center", lambda v: "PC999"),
                                    ("AR08", "product_hierarchy", lambda v: v[:4]),
                                    ("AR01", "description", lambda v: v[:15])):
            df = post[code]
            for i in pick(code, 3):
                df.loc[i, field] = change(df.loc[i, field])
                self.manifest.append({"issue": "value_mismatch", "object": code,
                                      "record_key": "/".join(df.loc[i, KEYS[code]]), "field": field})
        mara = post["AR01"]
        for n in self.zmer_unconverted:
            mara.loc[mara["product_number"] == self.s4[n], "product_type"] = "ZMER"
            self.manifest += [{"issue": "retired_product_type", "object": "AR01", "record_key": self.s4[n], "field": ""},
                              {"issue": "value_mismatch", "object": "AR01", "record_key": self.s4[n],
                               "field": "product_type"}]
        marc = post["AR02"]
        extra = []
        for i in pick("AR02", 2):
            row = marc.loc[i].copy()
            have = set(marc.loc[marc["product_number"] == row["product_number"], "plant"])
            row["plant"] = next(p for p in PLANTS if p not in have)
            extra.append(row)
            self.manifest.append({"issue": "extra_in_post", "object": "AR02",
                                  "record_key": f"{row['product_number']}/{row['plant']}", "field": ""})
        post["AR02"] = pd.concat([marc, pd.DataFrame(extra)], ignore_index=True)


META = ("stage_load", "source", "upload_at")
KEYS: dict[str, list[str]] = {}


def main(out_dir: str = "data/retail_fnb", n_articles: int = 1500, seed: int = SEED) -> dict:
    cfg = load_objects("retail_fnb")
    objects = cfg["objects"]
    KEYS.update({code: obj["key"] for code, obj in objects.items()})
    b = Builder(n_articles, seed)
    b.build_clean()
    b.plant_source_defects()

    pre = {code: b.render(code, obj["columns"], "pre") for code, obj in objects.items()}
    post = {code: b.render(code, obj["columns"], "post") for code, obj in objects.items()}
    pre_keys = {code: [b.key(code, row, obj["key"]) for row in b.t[code]] for code, obj in objects.items()}
    b.plant_post_defects(post, pre_keys)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for code, obj in objects.items():
        frames = [pre[code].assign(stage_load="preload", source="ECC", upload_at="2026-11-20 08:00:00"),
                  post[code].assign(stage_load="postload", source="S4", upload_at="2026-11-27 08:00:00")]
        pd.concat(frames, ignore_index=True).reindex(columns=list(obj["columns"])).to_csv(
            out / f"{obj['table']}.csv", index=False)
    (out / "_defects.json").write_text(json.dumps(b.manifest, indent=1), encoding="utf-8")
    counts = pd.Series([m["issue"] for m in b.manifest]).value_counts()
    print(f"{len(b.articles)} articles, {len(objects)} tables, {len(b.manifest)} planted defects -> {out}")
    return {"manifest": b.manifest, "counts": counts}


if __name__ == "__main__":
    main()
