#!/usr/bin/env python3
"""Ghép ảnh của 1 subject từ một nguồn nữa vào bids/<sub> đã có (gọi từ 01_merge_bids.sh). Chỉ đọc metadata.

Dùng khi cùng RID có ở 2 tarball (vd cn_bids_one + cn_bids_two: cùng buổi chụp, cùng T1, mỗi bản 1 series BOLD).
So sánh theo SeriesNumber trong JSON (+ AcquisitionTime):
  - series đã có trong bids/ → bỏ qua (bản trùng);
  - series mới → hard link vào bids/, rồi đánh lại run-01, run-02… theo SeriesNumber cho mọi ảnh cùng loại
    (cùng tên khi bỏ entity run-). 03b_select.py chọn run tốt nhất như với AD/MCI.
Chạy lại an toàn (series đã có thì bỏ qua). In ra từng thay đổi.

Cách dùng:  python3 01b_merge_runs.py <src>/sub-X <bids>/sub-X
"""
import json, os, re, sys

src, dst = (os.path.abspath(p) for p in sys.argv[1:3])
RUN = re.compile(r'_run-\d+')


def key(rel):  # tên không có run- và đuôi
    return RUN.sub('', rel[:-len('.nii.gz')])


def series(nii):
    j = nii[:-len('.nii.gz')] + '.json'
    d = json.load(open(j)) if os.path.isfile(j) else {}
    return (d.get('SeriesNumber'), d.get('AcquisitionTime'))


def imgs(root):
    out = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith('.nii.gz'):
                rel = os.path.relpath(os.path.join(dp, f), root)
                out.setdefault(key(rel), []).append(rel)
    return out


have = imgs(dst)
for k, rels in sorted(imgs(src).items()):
    old = have.get(k, [])
    old_ser = {series(os.path.join(dst, r)) for r in old}
    new = [r for r in rels if series(os.path.join(src, r)) not in old_ser]
    if not new:
        continue
    # link series mới vào bids/ với tên tạm, rồi đánh số lại cả nhóm
    items = [(series(os.path.join(dst, r)), os.path.join(dst, r)) for r in old]
    for i, r in enumerate(new):
        tmp = os.path.join(dst, f'{k}.__new{i}')
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        os.link(os.path.join(src, r), tmp + '.nii.gz')
        j = os.path.join(src, r[:-len('.nii.gz')] + '.json')
        if os.path.isfile(j):
            os.link(j, tmp + '.json')
        items.append((series(os.path.join(src, r)), tmp + '.nii.gz'))
        print(f'  thêm {r} (series {items[-1][0][0]}) từ {os.path.basename(os.path.dirname(src))}')
    if len(items) == 1:  # loại ảnh này trước đó chưa có → giữ tên gốc
        p = items[0][1]
        for ext in ('.nii.gz', '.json'):
            a = p[:-len('.nii.gz')] + ext
            if os.path.exists(a):
                os.rename(a, os.path.join(dst, new[0][:-len('.nii.gz')] + ext))
        continue
    items.sort(key=lambda x: (int(x[0][0]) if x[0][0] is not None else 10**9, str(x[0][1])))
    d, base = os.path.split(k)
    head, suf = base.rsplit('_', 1)          # vd sub-X_task-rest | bold
    staged = []
    for n, (ser, p) in enumerate(items, 1):  # 2 bước để không đè tên
        stem = p[:-len('.nii.gz')]
        tmp = stem + f'.__mv{n}'
        for ext in ('.nii.gz', '.json'):
            if os.path.exists(stem + ext):
                os.rename(stem + ext, tmp + ext)
        staged.append((ser, tmp, os.path.join(dst, d, f'{head}_run-{n:02d}_{suf}')))
    for ser, tmp, fin in staged:
        for ext in ('.nii.gz', '.json'):
            if os.path.exists(tmp + ext):
                os.rename(tmp + ext, fin + ext)
        print(f'  {os.path.relpath(fin, dst)}  ← series {ser[0]} ({ser[1]})')
