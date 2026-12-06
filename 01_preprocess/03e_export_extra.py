#!/usr/bin/env python3
"""Xuất danh sách ảnh cần tải thêm (gửi khoinguyen), từ kết quả 03d_visit_dx.py. Chỉ đọc metadata.

RID chưa có trong dữ liệu (AD/MCI/CN), có ít nhất 1 lần chụp BOLD + T1 cùng ngày khi chẩn đoán MCI/AD.
Liệt kê MỌI lần chụp BOLD + T1 của các RID này (kể cả lúc CN), mỗi lần 1 dòng:
  use = diagnosis : lần dùng cho phân tích chẩn đoán (1/người). Ưu tiên lần chụp lúc AD (sớm nhất);
                    không có thì lần chụp lúc MCI sớm nhất.
  use = other     : lần khác (tiên lượng, phân tích theo thời gian, độ nhạy).
  why_missing     : later_visit (lần fMRI đầu tiên sau baseline → query visit_month=0 bỏ qua),
                    baseline_cn (baseline là CN), baseline_missed (baseline đã MCI/AD, có fMRI baseline mà vẫn thiếu).
Output: $WORK/exports/extra_scans_<ngày>.csv (+ .xlsx nếu có openpyxl) và README.
"""
import datetime, os
import pandas as pd

W = os.environ.get('WORK', '/home/thupnm/thupnm-wp/adni_work')
T, AUD, OUT = f'{W}/tables', f'{W}/audit', f'{W}/exports'
os.makedirs(OUT, exist_ok=True)
DXMAP = {'1': 'CN', '2': 'MCI', '3': 'AD'}


def latest(prefix):
    return f'{T}/' + sorted(f for f in os.listdir(T) if f.startswith(prefix) and f.endswith('.csv'))[-1]


q = pd.read_csv(latest('MRIQC_'), dtype=str,
                usecols=['image_id', 'ParticipantID', 'VISCODE2', 'StudyDate', 'SeriesTime', 'SeriesType',
                         'MRIProtocolPhase', 'SeriesDescription', 'ScannerManufacturer', 'ScannerModel',
                         'NumberVolumes'])
q = q[q.SeriesType.isin(['T1w', 'BOLD'])].copy()
q['RID'] = q.ParticipantID.str.split('_S_').str[-1].astype(int)

dx = pd.read_csv(latest('DXSUM_'), dtype=str)
dx = dx[dx.DIAGNOSIS.isin(DXMAP) & dx.EXAMDATE.notna()].copy()
dx['RID'] = dx.RID.astype(int)
dx['date'] = pd.to_datetime(dx.EXAMDATE)
dxby = {r: g for r, g in dx.groupby('RID')}


def dx_at(rid, date):
    g = dxby.get(rid)
    if g is None:
        return None, None, None
    gap = (g.date - pd.Timestamp(date)).dt.days
    i = gap.abs().idxmin()
    return (DXMAP[g.DIAGNOSIS[i]], g.VISCODE2[i], int(gap[i])) if abs(gap[i]) <= 180 else (None, None, int(gap[i]))


cand = pd.read_csv(f'{AUD}/extra_candidates.tsv', sep='\t')
rids = set(cand.RID)

t1 = (q[q.SeriesType == 'T1w'].sort_values('SeriesTime')
      .groupby(['RID', 'StudyDate'])
      .agg(t1_image_ids=('image_id', ';'.join), t1_series=('SeriesDescription', lambda s: ' | '.join(s))))
b = q[(q.SeriesType == 'BOLD') & q.RID.isin(rids)].sort_values(['RID', 'StudyDate', 'SeriesTime'])
b = (b.groupby(['RID', 'StudyDate'])
     .agg(PTID=('ParticipantID', 'first'), phase=('MRIProtocolPhase', 'first'), mri_viscode2=('VISCODE2', 'first'),
          bold_image_ids=('image_id', ';'.join), bold_series=('SeriesDescription', lambda s: ' | '.join(s)),
          manufacturer=('ScannerManufacturer', 'first'), model=('ScannerModel', 'first'),
          n_volumes=('NumberVolumes', 'first'))
     .reset_index())
b = b.join(t1, on=['RID', 'StudyDate'], how='inner')            # chỉ lần có T1 cùng ngày
b[['dx', 'dx_viscode2', 'dx_gap_days']] = [dx_at(r, d) for r, d in zip(b.RID, b.StudyDate)]

# lần dùng cho chẩn đoán: AD sớm nhất, không có thì MCI sớm nhất
b['use'] = 'other'
for rid, g in b.groupby('RID'):
    for lab in ('AD', 'MCI'):
        h = g[g.dx == lab]
        if len(h):
            b.loc[h.index[0], 'use'] = 'diagnosis'
            break

# vì sao chưa có
bl = dx[dx.VISCODE2.isin(['bl', 'sc'])].sort_values('date').drop_duplicates('RID').set_index('RID')
first = b.sort_values('StudyDate').drop_duplicates('RID').set_index('RID')
why = {}
for rid in rids:
    bdx = DXMAP.get(bl.DIAGNOSIS.get(rid)) if rid in bl.index else None
    at_bl = str(first.mri_viscode2.get(rid)) in ('sc', 'scmri', 'bl', 'init')
    why[rid] = 'later_visit' if not at_bl else ('baseline_cn' if bdx == 'CN' else 'baseline_missed')
b['why_missing'] = b.RID.map(why)
b['fcmri_name'] = b.bold_series.str.contains('fcMRI', case=False)

cols = ['RID', 'PTID', 'phase', 'StudyDate', 'mri_viscode2', 'dx', 'dx_viscode2', 'dx_gap_days', 'use',
        'why_missing', 'bold_image_ids', 'bold_series', 'fcmri_name', 't1_image_ids', 't1_series',
        'manufacturer', 'model', 'n_volumes']
b = b.rename(columns={'StudyDate': 'scan_date'})
cols[cols.index('StudyDate')] = 'scan_date'
b = b[cols].sort_values(['RID', 'scan_date'])
stamp = datetime.date.today().strftime('%Y%m%d')
csv = f'{OUT}/extra_scans_{stamp}.csv'
b.to_csv(csv, index=False)
# tách theo chẩn đoán lúc chụp (để tải theo nhóm như các tarball trước)
for lab, name in [('AD', 'ad'), ('MCI', 'mci'), ('CN', 'cn'), (None, 'unknown_dx')]:
    part = b[b.dx.isna()] if lab is None else b[b.dx == lab]
    part.to_csv(f'{OUT}/extra_scans_{stamp}_{name}.csv', index=False)
    print(f'  {name}: {len(part)} lần chụp, {part.RID.nunique()} RID, use=diagnosis {int((part.use == "diagnosis").sum())}')

d = b[b.use == 'diagnosis']
print(f'{b.RID.nunique()} RID, {len(b)} lần chụp (BOLD+T1 cùng ngày); dùng cho chẩn đoán: {len(d)}')
print('Lần chẩn đoán theo nhóm:', d.dx.value_counts().to_dict())
print('Lý do chưa có (theo RID):', d.why_missing.value_counts().to_dict())
print('Tên series kiểu fcMRI (lần chẩn đoán):', int(d.fcmri_name.sum()))
print('Mọi lần chụp theo chẩn đoán:', b.dx.fillna('không có').value_counts().to_dict())
try:
    with pd.ExcelWriter(csv.replace('.csv', '.xlsx')) as x:
        b.to_excel(x, sheet_name='all_scans', index=False)
        d.to_excel(x, sheet_name='diagnosis_only', index=False)
    print('→', csv.replace('.csv', '.xlsx'))
except Exception as e:
    print('(không ghi được xlsx:', e, ')')
print('→', csv)

# ---------- Phần 2: lần chụp AD khác của AD ĐANG CÓ (chốt 2026-12-06: lấy hết, tăng mẫu AD) ----------
# Người đã có trong bộ hiện tại (dx_check.tsv: dx_at_scan = AD), các lần chụp BOLD + T1 khác ngày với lần
# đang dùng mà chẩn đoán lúc chụp vẫn là AD. Dùng với chia fold theo RID, trọng số 1/số lần chụp,
# tập test 1 lần/người. months_from_selected để sau này giới hạn (vd ≤ 14 tháng) khi làm độ nhạy.
chk = pd.read_csv(f'{AUD}/dx_check.tsv', sep='\t')
cur = chk[chk.dx_at_scan == 'AD'][['rid', 'sub', 'bold_date']]
r = q[(q.SeriesType == 'BOLD') & q.RID.isin(cur.rid)].sort_values(['RID', 'StudyDate', 'SeriesTime'])
r = (r.groupby(['RID', 'StudyDate'])
     .agg(PTID=('ParticipantID', 'first'), phase=('MRIProtocolPhase', 'first'), mri_viscode2=('VISCODE2', 'first'),
          bold_image_ids=('image_id', ';'.join), bold_series=('SeriesDescription', lambda s: ' | '.join(s)),
          manufacturer=('ScannerManufacturer', 'first'), model=('ScannerModel', 'first'),
          n_volumes=('NumberVolumes', 'first'))
     .reset_index().join(t1, on=['RID', 'StudyDate'], how='inner'))
r[['dx', 'dx_viscode2', 'dx_gap_days']] = [dx_at(a, s) for a, s in zip(r.RID, r.StudyDate)]
r = r.merge(cur.rename(columns={'rid': 'RID', 'sub': 'bids_subject', 'bold_date': 'selected_scan_date'}), on='RID')
r = r[(r.dx == 'AD') & (r.StudyDate != r.selected_scan_date)].copy()
r['months_from_selected'] = ((pd.to_datetime(r.StudyDate) - pd.to_datetime(r.selected_scan_date)).dt.days / 30.44).round(1)
r = r.rename(columns={'StudyDate': 'scan_date'})
r = r[['RID', 'PTID', 'bids_subject', 'phase', 'scan_date', 'mri_viscode2', 'selected_scan_date', 'months_from_selected',
       'dx', 'dx_viscode2', 'dx_gap_days', 'bold_image_ids', 'bold_series', 't1_image_ids', 't1_series',
       'manufacturer', 'model', 'n_volumes']].sort_values(['RID', 'scan_date'])
f2 = f'{OUT}/extra_scans_{stamp}_ad_existing_followup.csv'
r.to_csv(f2, index=False)
print(f'\nAD đang có, lần chụp AD khác: {len(r)} lần, {r.RID.nunique()} người; '
      f'trung vị {r.months_from_selected.median()} tháng; ≤ 14 tháng: {int((r.months_from_selected <= 14).sum())}')
print('→', f2)

# ---------- Gộp AD: người mới + lần khác của AD đang có (1 file để tải 1 lần) ----------
a_new = b[b.dx == 'AD'].assign(source='new_subject')
a_old = r.assign(source='existing_followup', use='other')
allad = pd.concat([a_new, a_old], ignore_index=True)
front = ['source', 'RID', 'PTID', 'bids_subject', 'phase', 'scan_date', 'mri_viscode2', 'use', 'why_missing',
         'selected_scan_date', 'months_from_selected']
allad = allad[front + [c for c in allad.columns if c not in front]].sort_values(['source', 'RID', 'scan_date'])
f3 = f'{OUT}/extra_scans_{stamp}_ad_all.csv'
allad.to_csv(f3, index=False)
print(f'AD gộp: {len(allad)} lần chụp, {allad.RID.nunique()} người '
      f'({allad.source.value_counts().to_dict()}) → {f3}')
