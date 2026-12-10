"""Bảng QC sau XCP-D cho mọi subject → $WORK/qc/xcpd_qc.tsv (dùng ở 02_features để áp ngưỡng loại).

Cách dùng:  python3 01_preprocess/05c_xcpd_qc.py   (chạy lại bất cứ lúc nào, đọc output hiện có)
Cột: participant_id, group, protocol (bold_cls từ selection/manifest.tsv), manufacturer, tr, stc_applied
  (BOLD có SliceTiming), status (done / excluded_lt_min_time / failed / pending), n_volumes (sau dummy),
  n_retained, frac_censored, clean_s, mean_fd, mean_fd_post_censoring, fd_dvars_corr_final,
  pass_main (≤ 30% và ≥ 180 s), pass_240s, pass_5min.
Ngưỡng chỉ để tham khảo nhanh; 02_features tự áp lại.
"""
import csv, glob, json, os

W = '/home/thupnm/thupnm-wp/adni_work'
X, L = f'{W}/derivatives/xcp_d', f'{W}/logs/xcp_d'
# đợt AD/MCI + đợt CN (03b có freeze ghi danh sách mới vào subjects_fmriprep_new.txt)
subs = list(dict.fromkeys(l.strip() for f in ['subjects_fmriprep.txt', 'subjects_fmriprep_new.txt']
                          if os.path.isfile(f'{W}/selection/{f}') for l in open(f'{W}/selection/{f}') if l.strip()))
grp = {r['participant_id']: r['group'] for r in csv.DictReader(open(f'{W}/tables/group_labels.tsv'), delimiter='\t')}
man = {r['participant_id']: r for r in csv.DictReader(open(f'{W}/selection/manifest.tsv'), delimiter='\t')}

rows = []
for s in subs:
    m = man.get(s, {})
    bj = f"{W}/bids/{m.get('bold', '').replace('.nii.gz', '.json')}"
    d = json.load(open(bj)) if os.path.isfile(bj) else {}
    r = dict(participant_id=s, group=grp.get(s, ''), protocol=m.get('bold_cls', ''), manufacturer=d.get('Manufacturer', ''),
             tr=d.get('RepetitionTime', ''), stc_applied=int('SliceTiming' in d))
    if os.path.isfile(f'{L}/{s}.done'): r['status'] = 'done'
    elif os.path.isfile(f'{L}/{s}.excluded'): r['status'] = 'excluded_lt_min_time'
    elif os.path.isfile(f'{L}/{s}.failed'): r['status'] = 'failed'
    else: r['status'] = 'pending'
    q = glob.glob(f'{X}/{s}/func/*_desc-linc_qc.tsv')
    if r['status'] == 'done' and q:
        qc = next(csv.DictReader(open(q[0]), delimiter='\t'))
        ret, cen = int(qc['num_retained_volumes']), int(qc['num_censored_volumes'])
        tr = float(r['tr'])
        r.update(n_volumes=ret + cen, n_retained=ret, frac_censored=round(cen / (ret + cen), 4),
                 clean_s=round(ret * tr, 1), mean_fd=round(float(qc['mean_fd']), 4),
                 mean_fd_post_censoring=round(float(qc['mean_fd_post_censoring']), 4),
                 fd_dvars_corr_final=round(float(qc['fd_dvars_correlation_final']), 3))
        r['pass_main'] = int(r['frac_censored'] <= 0.30 and r['clean_s'] >= 180)
        r['pass_240s'] = int(r['frac_censored'] <= 0.30 and r['clean_s'] >= 240)
        r['pass_5min'] = int(r['frac_censored'] <= 0.30 and r['clean_s'] >= 300)
    elif r['status'] == 'excluded_lt_min_time':
        r.update(pass_main=0, pass_240s=0, pass_5min=0)
    rows.append(r)

cols = ['participant_id', 'group', 'protocol', 'manufacturer', 'tr', 'stc_applied', 'status', 'n_volumes', 'n_retained',
        'frac_censored', 'clean_s', 'mean_fd', 'mean_fd_post_censoring', 'fd_dvars_corr_final', 'pass_main', 'pass_240s', 'pass_5min']
os.makedirs(f'{W}/qc', exist_ok=True)
with open(f'{W}/qc/xcpd_qc.tsv', 'w', newline='') as f:
    w = csv.DictWriter(f, cols, delimiter='\t', restval='n/a'); w.writeheader(); w.writerows(rows)

done = [r for r in rows if r['status'] in ('done', 'excluded_lt_min_time')]
print(f"{len(subs)} subject: " + ', '.join(f"{k}={sum(r['status'] == k for r in rows)}" for k in ['done', 'excluded_lt_min_time', 'failed', 'pending']))
for g in ['cn', 'mci', 'ad']:
    dg = [r for r in done if r['group'] == g]
    print(f"  {g}: đã xử lý {len(dg)}; đạt chính (≤30%, ≥180 s) {sum(r['pass_main'] for r in dg)}, "
          f"≥240 s {sum(r['pass_240s'] for r in dg)}, ≥5 phút {sum(r['pass_5min'] for r in dg)}")
print(f'→ {W}/qc/xcpd_qc.tsv')
