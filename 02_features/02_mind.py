#!/usr/bin/env python3
"""Tính MIND (Sebenius et al. 2023, code isebenius/MIND) trên Schaefer 200 cho 1 subject.

Cách dùng (thường gọi qua 02_mind.sh):  python3 02_features/02_mind.py <sub> <surf_dir>
  surf_dir: thư mục có surf/ (symlink tới FreeSurfer của subject) và label/?h.<PARC>.annot (đã chiếu từ fsaverage).
Cài đặt theo bài báo: 5 đặc trưng CT, MC, Vol, SD, SA (surf/?h.thickness, curv, volume, sulc, area);
  filter_vertices=True (bỏ vertex CT/Vol/SA = 0, như Methods bài báo; mặc định của code là False);
  z-score từng đặc trưng trên toàn não; KL đối xứng k-NN (k=1); MIND = 1/(1+KL).
Đầu ra $WORK/features/mind/<sub>.npy: 200×200 float32, thứ tự parcel như features/parcels.tsv (= XCP-D),
  đường chéo NaN. $WORK/features/mind/<sub>_qc.json: số vertex mỗi parcel sau lọc.
"""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

WORK = Path(os.environ.get("WORK", "/home/thupnm/thupnm-wp/adni_work"))
sys.path.insert(0, str(WORK / "tools/MIND"))
from MIND import compute_MIND            # noqa: E402
from get_vertex_df import get_vertex_df  # noqa: E402

PARC = "Schaefer2018_200Parcels_7Networks_order"
FEATURES = ["CT", "MC", "Vol", "SD", "SA"]


def main(sub, surf_dir):
    out = WORK / "features/mind"
    out.mkdir(parents=True, exist_ok=True)
    names = pd.read_csv(WORK / "features/parcels.tsv", sep="\t").name.tolist()
    # tên region trong MIND: "lh_7Networks_LH_Vis_1" → "LH_Vis_1"
    conv = lambda r: r.split("_", 1)[1].replace("7Networks_", "")

    M = compute_MIND(surf_dir, FEATURES, PARC, filter_vertices=True)
    M.index, M.columns = [conv(r) for r in M.index], [conv(r) for r in M.columns]
    if sorted(M.index) != sorted(names):
        raise SystemExit(f"{sub}: region MIND khác 200 parcel: thiếu {set(names) - set(M.index)}")
    A = M.loc[names, names].to_numpy(dtype=np.float32, copy=True)
    np.fill_diagonal(A, np.nan)
    np.save(out / f"{sub}.npy", A)

    # QC: số vertex mỗi parcel sau khi lọc vertex CT/Vol/SA = 0
    v, _, used = get_vertex_df(surf_dir, FEATURES, PARC)
    cmap = dict(zip(FEATURES, used))
    keep = (v[cmap["CT"]] != 0) & (v[cmap["Vol"]] != 0) & (v[cmap["SA"]] != 0)
    counts = v[keep].groupby("Label").size()
    counts.index = [conv(r) for r in counts.index]
    counts = counts[counts.index.isin(names)].reindex(names).fillna(0).astype(int)
    off = A[~np.isnan(A)]
    qc = {"n_vertices_total": int(keep.sum()), "n_vertices_dropped_zero": int((~keep).sum()),
          "min_vertices_parcel": int(counts.min()), "min_parcel": counts.idxmin(),
          "median_vertices_parcel": float(counts.median()),
          "mind_min": float(off.min()), "mind_mean": float(off.mean()), "mind_max": float(off.max()),
          "n_nan_offdiag": int(np.isnan(A).sum() - len(names))}
    json.dump(qc, open(out / f"{sub}_qc.json", "w"), indent=1)
    print(sub, qc)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
