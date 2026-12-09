#!/usr/bin/env python3
"""Gom FC, ALFF, ReHo, coverage từ output XCP-D (atlas 4S256Parcels, chỉ lấy 200 parcel Schaefer).

Cách dùng:  python3 02_features/01_fc_alff.py
Chạy lại được: mỗi lần quét mọi subject có logs/xcp_d/<sub>.done, ghi lại FC subject mới, dựng lại bảng.

Đầu vào ($WORK/derivatives/xcp_d/<sub>/func/):
  *_atlas-4S256Parcels_stat-pearsoncorrelation_relmat.tsv  FC = Pearson trên timeseries parcel (frame giữ lại
                                                           sau censor, đã denoise 36P + lọc 0.01–0.08 Hz)
  *_atlas-4S256Parcels_stat-alff_desc-lomb_bold.tsv          ALFF (01_preprocess/05b_alff.py)
  *_atlas-4S256Parcels_stat-reho_bold.tsv                    ReHo (XCP-D)
  *_atlas-4S256Parcels_stat-coverage_bold.tsv                coverage; parcel ≤ 0.5 → NaN trong FC/ALFF/ReHo
Đầu ra ($WORK/features/):
  fc/<sub>.npy        200×200 float32, Pearson r (CHƯA Fisher z; đường chéo = NaN; parcel thiếu = NaN)
  alff.tsv, reho.tsv, coverage.tsv   mỗi subject 1 dòng × 200 parcel
  fc_alff_index.tsv   subject, n_frames, n_missing_parcels, missing_parcels
  parcels.tsv         index 1–200, tên parcel (thứ tự Schaefer 200, 7 networks)
"""
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

WORK = Path(os.environ.get("WORK", "/home/thupnm/thupnm-wp/adni_work"))
XCPD = WORK / "derivatives/xcp_d"
OUT = WORK / "features"
N = 200
MIN_COVERAGE = 0.5


def one_file(sub, pattern):
    f = sorted(glob.glob(str(XCPD / sub / "func" / pattern)))
    if len(f) != 1:
        raise FileNotFoundError(f"{sub}: {len(f)} file khớp {pattern}")
    return f[0]


def main():
    (OUT / "fc").mkdir(parents=True, exist_ok=True)
    subs = sorted(Path(p).stem for p in glob.glob(str(WORK / "logs/xcp_d/sub-*.done")))
    names = None
    rows, alff, reho, cov = [], {}, {}, {}
    for sub in subs:
        try:
            c = pd.read_csv(one_file(sub, "*atlas-4S256Parcels_stat-coverage_bold.tsv"), sep="\t").iloc[0]
            a = pd.read_csv(one_file(sub, "*atlas-4S256Parcels_stat-alff_desc-lomb_bold.tsv"), sep="\t").iloc[0]
            r = pd.read_csv(one_file(sub, "*atlas-4S256Parcels_stat-reho_bold.tsv"), sep="\t").iloc[0]
        except FileNotFoundError as e:
            print("BỎ QUA", e)
            continue
        if names is None:
            names = list(c.index[:N])
        assert list(c.index[:N]) == names and list(a.index[:N]) == names and list(r.index[:N]) == names, sub
        missing = [n for n in names if not c[n] > MIN_COVERAGE]
        cov[sub], alff[sub], reho[sub] = c[names], a[names], r[names]

        fc_path = OUT / "fc" / f"{sub}.npy"
        relmat = one_file(sub, "*atlas-4S256Parcels_stat-pearsoncorrelation_relmat.tsv")
        if not fc_path.exists() or fc_path.stat().st_mtime < os.path.getmtime(relmat):
            R = pd.read_csv(relmat, sep="\t", index_col=0)
            assert list(R.index[:N]) == names and list(R.columns[:N]) == names, sub
            fc = R.iloc[:N, :N].to_numpy(dtype=np.float32)
            np.fill_diagonal(fc, np.nan)
            # kiểm tra: parcel coverage thấp phải NaN trong FC, parcel còn lại không NaN
            nan_par = np.isnan(fc).sum(0) >= N - 1
            assert set(np.array(names)[nan_par]) == set(missing), f"{sub}: NaN FC khác coverage"
            np.save(fc_path, fc)
        meta = json.load(open(one_file(sub, "*atlas-4S256Parcels_stat-alff_desc-lomb_bold.json")))
        rows.append({"participant_id": sub, "n_frames": meta.get("NFramesKept"),
                     "n_missing_parcels": len(missing), "missing_parcels": ",".join(missing)})

    pd.DataFrame({"index": range(1, N + 1), "name": names}).to_csv(OUT / "parcels.tsv", sep="\t", index=False)
    for nm, d in (("alff", alff), ("reho", reho), ("coverage", cov)):
        pd.DataFrame(d).T.rename_axis("participant_id").to_csv(OUT / f"{nm}.tsv", sep="\t", float_format="%.6g")
    idx = pd.DataFrame(rows)
    idx.to_csv(OUT / "fc_alff_index.tsv", sep="\t", index=False)
    print(f"{len(idx)} subject; đủ 200 parcel: {(idx.n_missing_parcels == 0).sum()}; "
          f"thiếu ≥1: {(idx.n_missing_parcels > 0).sum()} → {OUT}")


if __name__ == "__main__":
    main()
