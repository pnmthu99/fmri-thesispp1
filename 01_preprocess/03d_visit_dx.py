#!/usr/bin/env python3
"""Lần khám + chẩn đoán của ảnh đã chọn, và danh sách subject AD/MCI có thể tải thêm. Chỉ đọc metadata.

1. Gán lần khám cho T1 + BOLD đã chọn (manifest): JSON đã ẩn danh (không có ngày), nên khớp với bảng QC MRI
   của Mayo (MRIQC_*.csv) theo RID + SeriesNumber (Philips ADNI4: JSON 1401 = bảng 14) + giờ chụp
   (BOLD lệch < 120 s; T1 < 900 s vì JSON ghi giờ bắt đầu thu, sớm hơn SeriesTime ~5 phút).
2. Chẩn đoán tại lần chụp BOLD: dòng DXSUM cùng RID có EXAMDATE gần ngày chụp nhất (≤ 180 ngày).
   DIAGNOSIS 1=CN, 2=MCI, 3=Dementia. MRI screening (sc/scmri) thường chụp trước khám baseline vài tuần.
3. CN (chưa giải nén): kiểm tra theo RID — các lần chụp BOLD+T1 trong bảng Mayo và chẩn đoán từng lần.
4. Ứng viên tải thêm: RID chưa có trong dữ liệu (AD/MCI/CN), có BOLD + T1 cùng ngày, chẩn đoán gần nhất
   MCI/Dementia. Mỗi RID lấy lần chụp sớm nhất có chẩn đoán đó.

Cách dùng:  python3 01_preprocess/03d_visit_dx.py [file danh sách subject CN, mỗi dòng sub-XXXX]
Output: $WORK/audit/visit_match.tsv, dx_check.tsv, cn_dx_check.tsv, extra_candidates.tsv
"""
import json, os, sys
import pandas as pd

W = os.environ.get('WORK', '/home/thupnm/thupnm-wp/adni_work')
T, AUD = f'{W}/tables', f'{W}/audit'
DXMAP = {'1': 'CN', '2': 'MCI', '3': 'AD'}
MAXGAP = 180


def latest(prefix):
    fs = sorted(f for f in os.listdir(T) if f.startswith(prefix) and f.endswith('.csv'))
    return f'{T}/{fs[-1]}'


def secs(t):
    try:
        h, m, s = str(t).split(':')[:3]
        return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        return None


# ---------- bảng ----------
q = pd.read_csv(latest('MRIQC_'), dtype=str,
                usecols=['image_id', 'ParticipantID', 'VISCODE2', 'StudyDate', 'SeriesTime', 'SeriesNumber',
                         'SeriesType', 'MRIProtocolPhase', 'SeriesDescription'])
q = q[q.SeriesType.isin(['T1w', 'BOLD'])].copy()
q['RID'] = q.ParticipantID.str.split('_S_').str[-1].astype(int)
q['sec'] = q.SeriesTime.map(secs)
byrid = {r: g for r, g in q.groupby('RID')}

dx = pd.read_csv(latest('DXSUM_'), dtype=str)
dx = dx[dx.DIAGNOSIS.isin(DXMAP) & dx.EXAMDATE.notna()].copy()
dx['RID'] = dx.RID.astype(int)
dx['date'] = pd.to_datetime(dx.EXAMDATE)
dx['dx'] = dx.DIAGNOSIS.map(DXMAP)
dxby = {r: g for r, g in dx.groupby('RID')}


def dx_at(rid, date):
    g = dxby.get(rid)
    if g is None or pd.isna(date):
        return None, None, None
    gap = (g.date - pd.Timestamp(date)).dt.days
    i = gap.abs().idxmin()
    if abs(gap[i]) > MAXGAP:
        return None, None, int(gap[i])
    return g.dx[i], g.VISCODE2[i], int(gap[i])


# ---------- 1. lần khám của ảnh đã chọn ----------
man = pd.read_csv(f'{W}/selection/manifest.tsv', sep='\t')
grp = pd.read_csv(f'{T}/group_labels.tsv', sep='\t').set_index('participant_id')['group']
rows = []
for _, m in man[man.status == 'selected'].iterrows():
    sub, rid = m.participant_id, int(m.participant_id.split('-')[1])
    for kind, stype, tol in [('T1w', 'T1w', 900), ('bold', 'BOLD', 120)]:
        f = m[kind]
        if not isinstance(f, str):
            continue
        js = json.load(open(f'{W}/bids/' + f.replace('.nii.gz', '.json')))
        sn, at = js.get('SeriesNumber'), secs(js.get('AcquisitionTime'))
        g = byrid.get(rid)
        c = pd.DataFrame()
        if g is not None and sn is not None:
            c = g[(g.SeriesType == stype) & g.SeriesNumber.isin({str(sn), str(sn // 100)})]
            if at is not None:
                c = c[(c.sec - at).abs() < tol]
            c = c.drop_duplicates(['VISCODE2', 'StudyDate'])
        rows.append(dict(sub=sub, rid=rid, group=grp.get(sub), kind=kind, series=sn,
                         dates=';'.join(sorted(c.StudyDate)) if len(c) else '',
                         viscode2=';'.join(sorted(c.VISCODE2.fillna('?'))) if len(c) else '',
                         image_id=';'.join(c.image_id) if len(c) else ''))
vm = pd.DataFrame(rows)
vm.to_csv(f'{AUD}/visit_match.tsv', sep='\t', index=False)

# ngày chụp BOLD: nếu nhiều ứng viên, lấy ngày trùng với T1
out = []
for sub, g in vm.groupby('sub'):
    b = g[g.kind == 'bold'].iloc[0]
    t = g[g.kind == 'T1w']
    bd = set(filter(None, b.dates.split(';')))
    td = set(filter(None, t.iloc[0].dates.split(';'))) if len(t) else set()
    both = bd & td
    date = sorted(both or bd)[0] if (both or bd) else None
    d, v, gap = dx_at(b.rid, date)
    out.append(dict(sub=sub, rid=b.rid, group=b.group, bold_date=date, t1_same_day=bool(both),
                    dx_at_scan=d, dx_viscode2=v, dx_gap_days=gap))
chk = pd.DataFrame(out)
chk['label_ok'] = chk.group.str.upper().replace({'AD': 'AD', 'MCI': 'MCI'}) == chk.dx_at_scan
chk.to_csv(f'{AUD}/dx_check.tsv', sep='\t', index=False)
print('=== AD/MCI: nhãn so với chẩn đoán DXSUM gần ngày chụp BOLD nhất (≤ 180 ngày)')
print(pd.crosstab(chk.group, chk.dx_at_scan.fillna('không có DX ≤180 ngày')).to_string())
print('T1 cùng ngày BOLD:', int(chk.t1_same_day.sum()), '/', len(chk))

# ---------- 3. CN theo RID ----------
have = set(chk.rid)
if len(sys.argv) > 1:
    cn = [int(s.strip().split('-')[1]) for s in open(sys.argv[1]) if s.strip()]
    bv = q[q.SeriesType == 'BOLD'].drop_duplicates(['RID', 'StudyDate'])
    t1d = set(zip(q[q.SeriesType == 'T1w'].RID, q[q.SeriesType == 'T1w'].StudyDate))
    rr = []
    for rid in cn:
        v = bv[bv.RID == rid]
        v = v[[(rid, s) in t1d for s in v.StudyDate]].sort_values('StudyDate')
        dxs = [dx_at(rid, s)[0] for s in v.StudyDate]
        first = dxs[0] if dxs else None
        rr.append(dict(rid=rid, n_fmri_visits=len(v), first_date=v.StudyDate.iloc[0] if len(v) else None,
                       dx_first=first, dx_all=';'.join(str(x) for x in dxs),
                       any_cn=('CN' in dxs)))
    cnc = pd.DataFrame(rr)
    cnc.to_csv(f'{AUD}/cn_dx_check.tsv', sep='\t', index=False)
    print(f'\n=== CN ({len(cn)} RID, chưa giải nén nên kiểm tra theo RID)')
    print('Chẩn đoán ở lần chụp BOLD+T1 sớm nhất:', cnc.dx_first.fillna('không có').value_counts().to_dict())
    print('Có ít nhất 1 lần chụp mà chẩn đoán là CN:', int(cnc.any_cn.sum()), '/', len(cnc))
    have |= set(cn)

# ---------- 4. ứng viên tải thêm ----------
b = q[q.SeriesType == 'BOLD'].drop_duplicates(['RID', 'StudyDate'])
t1 = q[q.SeriesType == 'T1w'].groupby(['RID', 'StudyDate']).image_id.apply(';'.join)
b = b[[k in t1.index for k in zip(b.RID, b.StudyDate)]].copy()
b = b[~b.RID.isin(have)]
res = b.apply(lambda r: dx_at(r.RID, r.StudyDate), axis=1, result_type='expand')
b[['dx', 'dx_viscode2', 'dx_gap_days']] = res
b['t1_image_ids'] = [t1[k] for k in zip(b.RID, b.StudyDate)]
cand = (b[b.dx.isin(['MCI', 'AD'])].sort_values(['RID', 'StudyDate'])
        .drop_duplicates('RID')
        .rename(columns={'ParticipantID': 'PTID', 'image_id': 'bold_image_id', 'StudyDate': 'scan_date',
                         'MRIProtocolPhase': 'phase', 'VISCODE2': 'mri_viscode2'})
        [['RID', 'PTID', 'phase', 'scan_date', 'mri_viscode2', 'dx', 'dx_viscode2', 'dx_gap_days',
          'bold_image_id', 't1_image_ids', 'SeriesDescription']])
cand.to_csv(f'{AUD}/extra_candidates.tsv', sep='\t', index=False)
allnew = b.drop_duplicates('RID')
print(f'\n=== RID chưa có, có BOLD+T1 cùng ngày: {b.RID.nunique()}')
print('Chẩn đoán ở lần chụp sớm nhất:', allnew.dx.fillna('không có DX ≤180 ngày').value_counts().to_dict())
print(f'Ứng viên (có ít nhất 1 lần chụp lúc MCI/AD): {len(cand)}')
print(pd.crosstab(cand.phase, cand.dx).to_string())
print('→', f'{AUD}/extra_candidates.tsv')
