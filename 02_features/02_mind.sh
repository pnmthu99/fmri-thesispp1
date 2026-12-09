#!/bin/bash
# MIND trên Schaefer 200 cho các subject đã xong fMRIPrep (FreeSurfer).
#
# Cách dùng:
#   bash 02_features/02_mind.sh sub-XXXX [sub-YYYY ...]   # subject cụ thể
#   bash 02_features/02_mind.sh --all                     # mọi subject có logs/fmriprep/<sub>.done
#   bash 02_features/02_mind.sh --follow                  # lặp 30 phút/lần (kèm 01_fc_alff.py), dừng khi fMRIPrep hết việc
# Số job song song: MIND_JOBS (mặc định 2; mỗi job 1 core).
# Các bước mỗi subject:
#   1. Thư mục làm việc $WORK/features/mind_work/<sub>/: surf -> symlink $WORK/freesurfer/<sub>/surf (chỉ đọc),
#      label/?h.<PARC>.annot chiếu từ fsaverage bằng mri_surf2surf (FreeSurfer 7.3.2 trong image fMRIPrep).
#      Không ghi gì vào $WORK/freesurfer.
#   2. 02_mind.py: compute_MIND (isebenius/MIND, $WORK/tools/MIND) → $WORK/features/mind/<sub>.npy
# Trạng thái: $LOG_DIR/mind/<sub>.done|.failed, log <sub>.log; có .done thì bỏ qua.
set -u
SELF=$(readlink -f "$0")
ROOT=$(dirname "$(dirname "$SELF")")
source "$ROOT/config/paths.sh"
PARC=Schaefer2018_200Parcels_7Networks_order
ATLAS=$WORK/atlases/schaefer_fsaverage
MW=$WORK/features/mind_work
LOGD=$LOG_DIR/mind
JOBS=${MIND_JOBS:-2}
mkdir -p "$MW" "$LOGD"

one() {
    local sub=$1 log=$LOGD/$1.log d=$MW/$1
    [[ -f $LOGD/$sub.done ]] && return 0
    rm -f "$LOGD/$sub.failed"
    (
        set -e
        mkdir -p "$d/label"
        ln -sfn "$WORK/freesurfer/$sub/surf" "$d/surf"
        for h in lh rh; do
            [[ -s $d/label/$h.$PARC.annot ]] && continue
            docker run --rm -u "$(id -u):$(id -g)" --cpus 1 \
                -v "$WORK/freesurfer":/subjects:ro -v "$ATLAS":/atlas:ro -v "$d/label":/out \
                -v "$FS_LICENSE":/opt/freesurfer/license.txt:ro -e SUBJECTS_DIR=/subjects \
                --entrypoint mri_surf2surf "$IMG_FMRIPREP" \
                --srcsubject fsaverage --trgsubject "$sub" --hemi $h \
                --sval-annot /atlas/$h.$PARC.annot --tval /out/$h.$PARC.annot
        done
        OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 "$ROOT/02_features/02_mind.py" "$sub" "$d"
    ) >"$log" 2>&1
    if [[ $? -eq 0 && -f $WORK/features/mind/$sub.npy ]]; then
        date '+%F %T' > "$LOGD/$sub.done"
        echo "$(date '+%F %T') XONG    $sub" | tee -a "$LOGD/_progress.log"
    else
        touch "$LOGD/$sub.failed"
        echo "$(date '+%F %T') LỖI     $sub  (xem $log)" | tee -a "$LOGD/_progress.log"
    fi
}

todo() {  # subject đã xong fMRIPrep mà chưa có MIND
    for f in "$LOG_DIR"/fmriprep/sub-*.done; do
        s=$(basename "$f" .done)
        [[ -f $LOGD/$s.done || -f $LOGD/$s.failed ]] || echo "$s"
    done
}

case "${1:-}" in
    --one)    one "$2"; exit 0 ;;
    --all)    todo | xargs -r -P "$JOBS" -I{} bash "$SELF" --one {} ;;
    --follow)
        while true; do
            python3 "$ROOT/02_features/01_fc_alff.py" | tail -1   # gom FC/ALFF subject XCP-D mới xong
            todo | xargs -r -P "$JOBS" -I{} bash "$SELF" --one {}
            if ! docker ps --format '{{.Names}}' | grep -q '^fmriprep_' && [[ -z $(todo) ]]; then
                echo "$(date '+%F %T') fMRIPrep hết việc, dừng --follow"; break
            fi
            sleep 1800
        done ;;
    "")       echo "Cần chỉ rõ subject, --all hoặc --follow."; exit 1 ;;
    *)        for s in "$@"; do one "$s"; done ;;
esac
