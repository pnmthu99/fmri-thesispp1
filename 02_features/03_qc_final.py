#!/usr/bin/env python3
"""Bảng QC cuối: mỗi subject một dòng, gom mọi tiêu chí loại; KHÔNG xóa subject nào. Chỉ đọc metadata/bảng/output đã có.

Chạy lại bất cứ lúc nào (subject chưa xử lý xong để trống = pending). Cần chạy trước:
  01_preprocess/03d_visit_dx.py  (ngày chụp + chẩn đoán lúc chụp → audit/visit_match.tsv, dx_check.tsv)
  01_preprocess/05c_xcpd_qc.py   (motion → qc/xcpd_qc.tsv)
  02_features/01_fc_alff.py      (parcel thiếu → features/fc_alff_index.tsv)

Nguồn:
  selection/manifest.tsv            trạng thái chọn ảnh (MRIQC, BOLD ≥ 4.5 phút), lớp protocol
  selection/excluded_review.tsv     subject loại sau đối chiếu lần khám (6 MCI, chốt 2026-12-09)
  audit/dx_check.tsv                ngày chụp BOLD, chẩn đoán DXSUM gần nhất (≤ 180 ngày)
  audit/visit_match.tsv + MRIQC_*.csv   phase ADNI của BOLD (MRIProtocolPhase)
  tables/PTDEMOG_*.csv              giới (PTGENDER 1=M 2=F), năm/tháng sinh (PTDOB MM/YYYY), học vấn
  freesurfer/<sub>/stats/aseg.stats Euler = 2 − 2·SurfaceHoles mỗi bán cầu (bề mặt orig.nofix, trước sửa topology)
  derivatives/fmriprep/<sub>.html   phương pháp SDC
  features/mind/<sub>_qc.json       MIND xong, số vertex ít nhất trong 1 parcel
  qc/euler_exclude.tsv (tùy chọn)   participant_id, reason: subject loại vì bề mặt hỏng SAU KHI xem bằng mắt

Quy tắc (PROJECT_SUMMARY mục QC):
  base_ok   = đã chọn ở 03b, không nằm trong excluded_review, nhãn nhóm == chẩn đoán lúc chụp (≤ 180 ngày)
  motion_ok = ≤ 30% frame bị cắt (FD > 0.5) và ≥ 180 s sạch  (pass_main của 05c)
  coverage_ok = 0 parcel coverage ≤ 0.5 (trong 200)
  euler_review = Euler TB 2 bán cầu có robust z < −3 trong lớp protocol (median/MAD) → CHỈ để xem bằng mắt,
                 tạm tính, chốt khi đủ CN; loại thật chỉ qua qc/euler_exclude.tsv
  pass_fmri = base_ok & motion_ok & coverage_ok          pass_smri = base_ok & MIND xong & không euler_exclude
  pass_all  = pass_fmri & pass_smri
  exclusion_reason = lý do đầu tiên theo thứ tự trên (cho flowchart); 'pending' nếu chưa xử lý xong.
Output: $WORK/qc/qc_final.tsv + tóm tắt theo nhóm.
"""
import glob, json, os, re
import numpy as np
import pandas as pd

W = os.environ.get('WORK', '/home/thupnm/thupnm-wp/adni_work')
T, SEL, AUD, QC = f'{W}/tables', f'{W}/selection', f'{W}/audit', f'{W}/qc'
FS, FP, FEAT, LOG = f'{W}/freesurfer', f'{W}/derivatives/fmriprep', f'{W}/features', f'{W}/logs'
EULER_Z = -3.0


def latest(prefix):
    return sorted(glob.glob(f'{T}/{prefix}*.csv'))[-1]


def tsv(path, **kw):
    return pd.read_csv(path, sep='\t', **kw) if os.path.isfile(path) else None


# ---------- khung: mọi subject trong manifest ----------
man = pd.read_csv(f'{SEL}/manifest.tsv', sep='\t')
grp = pd.read_csv(f'{T}/group_labels.tsv', sep='\t').set_index('participant_id').group
df = pd.DataFrame({'participant_id': man.participant_id,
                   'group': man.participant_id.map(grp),
                   'rid': man.participant_id.str.split('-').str[1].astype(int),
                   'selection_status': man.status, 'selection_reason': man.reason.fillna(''),
                   'protocol': man.bold_cls})

# ---------- lần khám, chẩn đoán lúc chụp, phase ----------
dx = pd.read_csv(f'{AUD}/dx_check.tsv', sep='\t').rename(columns={'sub': 'participant_id'})
df = df.merge(dx[['participant_id', 'bold_date', 't1_same_day', 'dx_at_scan', 'dx_viscode2', 'dx_gap_days']],
              on='participant_id', how='left')
vm = pd.read_csv(f'{AUD}/visit_match.tsv', sep='\t', dtype=str)
vm = vm[vm.kind == 'bold'].set_index('sub').image_id.dropna().str.split(';').str[0]
mq = pd.read_csv(latest('MRIQC_'), dtype=str, usecols=['image_id', 'MRIProtocolPhase']).drop_duplicates('image_id')
df['phase'] = df.participant_id.map(vm).map(mq.set_index('image_id').MRIProtocolPhase)

rev = tsv(f'{SEL}/excluded_review.tsv')
df['review_exclude'] = df.participant_id.map(rev.set_index('participant_id').reason) if rev is not None else np.nan

# ---------- tuổi, giới, học vấn ----------
dm = pd.read_csv(latest('PTDEMOG_'), dtype=str, usecols=['RID', 'PTGENDER', 'PTDOB', 'PTEDUCAT'])
dm['RID'] = dm.RID.astype(int)


def first_valid(s):
    s = s.dropna()
    s = s[~s.isin(['-4', '-1', ''])]
    return s.mode().iloc[0] if len(s) else np.nan


dm = dm.groupby('RID').agg(first_valid)
df['sex'] = df.rid.map(dm.PTGENDER).map({'1': 'M', '2': 'F'})
dob = pd.to_datetime('15/' + df.rid.map(dm.PTDOB), format='%d/%m/%Y', errors='coerce')
df['age'] = ((pd.to_datetime(df.bold_date) - dob).dt.days / 365.25).round(2)
df['education_y'] = pd.to_numeric(df.rid.map(dm.PTEDUCAT), errors='coerce')

# ---------- motion (05c) ----------
xq = pd.read_csv(f'{QC}/xcpd_qc.tsv', sep='\t', na_values='n/a').drop(columns=['group', 'protocol'])
xq = xq.rename(columns={'status': 'xcpd_status', 'pass_main': 'motion_ok'})
df = df.merge(xq, on='participant_id', how='left')

# ---------- parcel thiếu (01_fc_alff) ----------
fi = pd.read_csv(f'{FEAT}/fc_alff_index.tsv', sep='\t')
df = df.merge(fi[['participant_id', 'n_missing_parcels', 'missing_parcels']], on='participant_id', how='left')


# ---------- fMRIPrep: trạng thái, SDC; FreeSurfer: Euler ----------
def fmriprep_status(s):
    for k in ['done', 'failed', 'excluded']:
        if os.path.isfile(f'{LOG}/fmriprep/{s}.{k}'):
            return k
    return 'pending'


def sdc(s):
    h = f'{FP}/{s}.html'
    if not os.path.isfile(h):
        return np.nan
    m = re.search(r'Susceptibility distortion correction:\s*([^<]*)', open(h, errors='ignore').read())
    return ('none' if m.group(1).strip() == 'None' else m.group(1).strip()) if m else np.nan  # 'None' bị pandas đọc thành NaN


def euler(s):
    f = f'{FS}/{s}/stats/aseg.stats'
    if not os.path.isfile(f):
        return np.nan, np.nan
    h = {k: int(v) for k, v in re.findall(r'# Measure (lh|rh)SurfaceHoles, \w+, [^,]*, (\d+)', open(f).read())}
    return tuple(2 - 2 * h[k] if k in h else np.nan for k in ['lh', 'rh'])


df['fmriprep_status'] = df.participant_id.map(fmriprep_status)
df['sdc'] = df.participant_id.map(sdc)
eu = df.participant_id.map(euler)
df['euler_lh'], df['euler_rh'] = eu.str[0], eu.str[1]
df['euler_mean'] = (df.euler_lh + df.euler_rh) / 2


def robust_z(x):
    med = x.median()
    mad = 1.4826 * (x - med).abs().median()
    return (x - med) / mad if mad > 0 else x * 0


ok = df.euler_mean.notna() & (df.selection_status == 'selected')
df.loc[ok, 'euler_z_protocol'] = df[ok].groupby('protocol').euler_mean.transform(robust_z).round(2)
df['euler_review'] = (df.euler_z_protocol < EULER_Z).where(df.euler_z_protocol.notna()).astype('boolean')
ex = tsv(f'{QC}/euler_exclude.tsv')
df['euler_exclude'] = df.participant_id.isin(ex.participant_id) if ex is not None else False


# ---------- MIND ----------
def mind(s):
    f = f'{FEAT}/mind/{s}_qc.json'
    if not (os.path.isfile(f) and os.path.isfile(f'{FEAT}/mind/{s}.npy')):
        return np.nan
    return json.load(open(f)).get('min_vertices_parcel', np.nan)


df['mind_min_vertices'] = df.participant_id.map(mind)
df['mind_done'] = df.mind_min_vertices.notna()

# ---------- cờ tổng hợp ----------
sel = df.selection_status == 'selected'
dx_ok = df.dx_at_scan.notna() & (df.dx_at_scan == df.group.str.upper())
df['dx_ok'] = dx_ok
df['base_ok'] = sel & df.review_exclude.isna() & dx_ok
df['covars_ok'] = df.age.notna() & df.sex.notna() & df.protocol.notna()
fmri_known = df.xcpd_status.isin(['done', 'excluded_lt_min_time', 'failed'])
df['coverage_ok'] = (df.n_missing_parcels == 0).where(df.n_missing_parcels.notna())
mot = df.motion_ok.astype('float')


def b(x):
    return pd.Series(x, index=df.index).astype('boolean')


pf = df.base_ok & (mot == 1) & (df.n_missing_parcels == 0)
df['pass_fmri'] = b(pf).where(fmri_known | ~df.base_ok, pd.NA)
df.loc[~df.base_ok, 'pass_fmri'] = False
ps = df.base_ok & df.mind_done & ~df.euler_exclude
df['pass_smri'] = b(ps).where(df.mind_done | ~df.base_ok | (df.fmriprep_status == 'failed'), pd.NA)
df.loc[~df.base_ok, 'pass_smri'] = False
df['pass_all'] = df.pass_fmri & df.pass_smri


def reason(r):
    if r.selection_status != 'selected':
        return 'selection: ' + r.selection_reason
    if pd.notna(r.review_exclude):
        return 'review_excluded'  # chi tiết ở cột review_exclude
    if not r.dx_ok:
        return 'dx_mismatch' if pd.notna(r.dx_at_scan) else 'no_dx_within_180d'
    if r.fmriprep_status == 'failed':
        return 'fmriprep_failed'
    out = []
    if r.xcpd_status in ('done', 'excluded_lt_min_time') and mot[r.name] != 1:
        out.append('motion')
    if r.xcpd_status == 'failed':
        out.append('xcpd_failed')
    if pd.notna(r.n_missing_parcels) and r.n_missing_parcels > 0:
        out.append(f'missing_parcels({int(r.n_missing_parcels)})')
    if r.euler_exclude:
        out.append('euler')
    if out:
        return ';'.join(out)
    return 'pending' if pd.isna(r.pass_all) else ''


df['exclusion_reason'] = df.apply(reason, axis=1)

cols = ['participant_id', 'group', 'rid', 'phase', 'protocol', 'manufacturer', 'tr', 'stc_applied', 'sdc',
        'bold_date', 't1_same_day', 'dx_at_scan', 'dx_viscode2', 'dx_gap_days', 'age', 'sex', 'education_y',
        'selection_status', 'selection_reason', 'review_exclude', 'fmriprep_status', 'xcpd_status',
        'n_volumes', 'n_retained', 'frac_censored', 'clean_s', 'mean_fd', 'mean_fd_post_censoring',
        'fd_dvars_corr_final', 'pass_240s', 'pass_5min', 'n_missing_parcels', 'missing_parcels',
        'euler_lh', 'euler_rh', 'euler_mean', 'euler_z_protocol', 'euler_review', 'euler_exclude',
        'mind_done', 'mind_min_vertices',
        'dx_ok', 'base_ok', 'covars_ok', 'motion_ok', 'coverage_ok', 'pass_fmri', 'pass_smri', 'pass_all',
        'exclusion_reason']
os.makedirs(QC, exist_ok=True)
df[cols].to_csv(f'{QC}/qc_final.tsv', sep='\t', index=False, na_rep='n/a')

# ---------- tóm tắt ----------
print(f'{len(df)} subject trong manifest → {QC}/qc_final.tsv')
for g in ['cn', 'mci', 'ad']:
    d = df[df.group == g]
    s = d[d.selection_status == 'selected']
    print(f'\n[{g.upper()}] manifest {len(d)} | chọn {len(s)} | base_ok {int(s.base_ok.sum())} | '
          f'fMRIPrep xong {int((s.fmriprep_status == "done").sum())} | pending {int((s.exclusion_reason == "pending").sum())}')
    for c in ['pass_fmri', 'pass_smri', 'pass_all']:
        v = s[c]
        print(f'  {c}: đạt {int((v == True).sum())}, không đạt {int((v == False).sum())}, chờ {int(v.isna().sum())}')
    r = s.exclusion_reason[~s.exclusion_reason.isin(['', 'pending'])].str.replace(r'\(\d+\)', '', regex=True)
    if len(r):
        print('  lý do không đạt:', r.str.split(';').explode().value_counts().to_dict())
    print(f'  covars thiếu: {int((~s.covars_ok).sum())} | euler_review (z < {EULER_Z}): {int(s.euler_review.fillna(False).sum())}')
fl = df[df.euler_review.fillna(False)].sort_values('euler_z_protocol')
if len(fl):
    print('\nEuler cần xem bằng mắt (tạm tính):')
    print(fl[['participant_id', 'group', 'protocol', 'euler_lh', 'euler_rh', 'euler_z_protocol']].to_string(index=False))
