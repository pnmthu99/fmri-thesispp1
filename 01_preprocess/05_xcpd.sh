#!/usr/bin/env bash
# Bước 6: XCP-D (denoise, censor, lọc, parcellate, FC, ALFF) trên output fMRIPrep. CHẠY TRONG TMUX.
#
# Cách dùng:
#   bash 01_preprocess/05_xcpd.sh sub-6854 ...      # các subject liệt kê
#   bash 01_preprocess/05_xcpd.sh --list file.txt   # danh sách subject
#   bash 01_preprocess/05_xcpd.sh --retry-failed
#   bash 01_preprocess/05_xcpd.sh --alff sub-6854 ...  # chỉ tính (lại) ALFF từ output có sẵn
#   bash 01_preprocess/05_xcpd.sh --follow          # TỰ NỐI TIẾP: cứ subject nào xong fMRIPrep
#                                                   # (logs/fmriprep/<sub>.done) là chạy XCP-D;
#                                                   # dừng khi fMRIPrep hết việc và không còn gì chờ
#   Tùy chỉnh: XCPD_THREADS=4 XCPD_MEM_GB=16 XCPD_JOBS=3 XCPD_MOTION_FILTER=none|notch
#              XCPD_OUT=<thư mục output khác> (dùng khi chạy thử)
#
# Tham số đã chốt (PROJECT_SUMMARY mục 3 và review mục 5), --mode none nên phải khai báo đủ:
#   CIFTI fsLR-91k, atlas 4S256Parcels (dùng index 1–200 = Schaefer-200), 36P, despike,
#   censor FD > 0.5 mm, --min-time 60 (chỉ bỏ run hỏng hẳn), band-pass 0.01–0.08 Hz (cần cho ALFF),
#   không smoothing, output censored (FC tính trên frame thật, không nội suy).
#   ALFF: XCP-D chạy --skip alff (hàm ALFF của XCP-D mất ~11 giờ CPU cho run 973 volume), ALFF tính
#   ngay sau đó bằng 05b_alff.py: cùng công thức, vài giây.
#   KHÔNG loại subject ở bước này (chốt 2026-11-29): xử lý hết, ngưỡng loại (vd ≤ 30% frame bị cắt và
#   ≥ 180 s sạch; sensitivity 240 s / 5 phút) áp ở 02_features từ bảng QC (05c_xcpd_qc.py).
#   <sub>.done ghi censored= và clean_s=; <sub>.excluded chỉ khi XCP-D bỏ run vì còn < 60 s sạch.
# Mỗi container chỉ thấy đúng thư mục fMRIPrep của subject đó (khỏi index cả 500 subject).
set -euo pipefail
SELF=$(readlink -f "$0")
source "$(dirname "$SELF")/../config/paths.sh"

THREADS=${XCPD_THREADS:-4}
MEM_GB=${XCPD_MEM_GB:-16}
JOBS=${XCPD_JOBS:-3}
MFILT=${XCPD_MOTION_FILTER:-none}
FMP=${XCPD_FMP:-$DERIV_DIR/fmriprep}   # XCPD_FMP: thư mục fMRIPrep khác (chỉ để chạy thử)
OUT=${XCPD_OUT:-$DERIV_DIR/xcp_d}
WRK=$WORK_TMP/xcp_d
LOGD=$LOG_DIR/xcp_d
[[ -n ${XCPD_OUT:-} ]] && LOGD=$OUT/_logs     # chạy thử: log riêng, không lẫn với log thật
mkdir -p "$OUT" "$WRK" "$LOGD"

one() {
    local sub=$1 log=$LOGD/$1.log
    [[ -f $LOGD/$sub.done || -f $LOGD/$sub.excluded ]] && return 0
    # đang chạy ở hàng đợi khác (vd --follow và --list song song) thì bỏ qua, tránh trùng container
    [[ -n $(docker ps -q -f "name=^xcpd_${sub}\$") ]] && { echo "$sub đang chạy ở nơi khác, bỏ qua"; return 0; }
    [[ -d $FMP/$sub ]] || { echo "Chưa có output fMRIPrep cho $sub"; return 1; }
    rm -f "$LOGD/$sub.failed"
    mkdir -p "$WRK/$sub"
    local src; src=$(fmp_source "$sub")

    local mf=(--motion-filter-type "$MFILT")
    # notch cho nhịp thở người lớn (12–18 lần/phút), theo ví dụ trong tài liệu XCP-D / Fair et al. 2020
    [[ $MFILT == notch ]] && mf+=(--band-stop-min 12 --band-stop-max 18 --motion-filter-order 4)

    echo "$(date '+%F %T') BẮT ĐẦU $sub" | tee -a "$LOGD/_progress.log"
    if docker run --rm --name "xcpd_$sub" \
        -u "$(id -u):$(id -g)" -e HOME=/tmp -e TEMPLATEFLOW_HOME=/templateflow \
        --cpus "$THREADS" --memory "${MEM_GB}g" \
        -v "$FMP/dataset_description.json":/fmriprep/dataset_description.json:ro \
        -v "$src":/fmriprep/$sub:ro \
        -v "$OUT":/out -v "$WRK/$sub":/work \
        -v "$FS_LICENSE":/license.txt:ro -v "$WORK/templateflow":/templateflow \
        "$IMG_XCPD" /fmriprep /out participant \
        --participant-label "${sub#sub-}" \
        --mode none --input-type fmriprep --file-format cifti --output-layout bids \
        --atlases 4S256Parcels --min-coverage 0.5 \
        -p 36P --despike y --smoothing 0 \
        --dummy-scans auto \
        -f 0.5 --censor-between 0 --min-time "$MIN_TIME" --output-type censored \
        --lower-bpf 0.01 --upper-bpf 0.08 --bpf-order 2 \
        --skip alff \
        "${mf[@]}" \
        --combine-runs n --output-run-wise-correlations y --warp-surfaces-native2std n \
        --linc-qc y --abcc-qc n \
        --fs-license-file /license.txt \
        --nprocs "$THREADS" --omp-nthreads "$THREADS" --mem-mb "$(( MEM_GB * 1000 - 1000 ))" \
        --resource-monitor --notrack -w /work \
        >"$log" 2>&1 && alff "$sub" >>"$log" 2>&1; then
        rm -rf "${WRK:?}/$sub"
        check_censored "$sub"
        drop_volume "$sub"
    elif grep -q 'No runs survived high-motion outlier scrubbing' "$log"; then
        # không phải lỗi: còn < MIN_TIME s sạch, XCP-D không xử lý được → ghi .excluded
        grep -o 'survive high-motion outlier scrubbing ([0-9.]*)' "$log" | head -1 > "$LOGD/$sub.excluded"
        rm -rf "${WRK:?}/$sub"
        echo "$(date '+%F %T') LOẠI    $sub  (< $MIN_TIME s sạch sau censor)" | tee -a "$LOGD/_progress.log"
    else
        touch "$LOGD/$sub.failed"
        echo "$(date '+%F %T') LỖI     $sub  (xem $log)" | tee -a "$LOGD/_progress.log"
    fi
}

MIN_TIME=${XCPD_MIN_TIME:-60}   # giây; chỉ để bỏ run hỏng hẳn, ngưỡng thật áp ở 02_features

check_censored() {  # sau XCP-D: ghi .done kèm tỷ lệ frame bị cắt và số giây sạch (không loại ở đây)
    local o j frac clean
    o=$(ls "$OUT/$1"/func/*_outliers.tsv | head -1)
    # cột 'denoising' = 1 là frame bị cắt; tỷ lệ trên số volume sau dummy scan
    frac=$(awk -F'\t' 'NR==1{for(i=1;i<=NF;i++) if($i=="denoising") c=i; next} {n++; k+=($c>0)} END{printf "%.3f", k/n}' "$o")
    j=$(ls "$OUT/$1"/func/*_stat-alff_desc-lomb_bold.json | head -1)
    clean=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(round(d['NFramesKept']*d['RepetitionTime'],1))" "$j")
    echo "$(date '+%F %T') censored=$frac clean_s=$clean" > "$LOGD/$1.done"
    echo "$(date '+%F %T') XONG    $1  (censored $frac, sạch $clean s)" | tee -a "$LOGD/_progress.log"
}

# ---- Ảnh BOLD thể tích MNI (…_space-MNI152NLin6Asym_res-2_desc-preproc_bold.nii.gz, ~1.2 GB/subject) ----
# XCP-D chạy CIFTI không đọc dữ liệu file này, chỉ cần nó TỒN TẠI để chọn không gian thể tích cho báo cáo
# (xcp_d/utils/bids.py::_select_cifti_volspace). Đã kiểm 2026-12-02 trên sub-10663: thay bằng boldref
# cho ra 28/28 file y hệt từng bit. Vì vậy (chốt 2026-12-02, do quota 500 GB):
#   - XCP-D xong (.done) → xóa file này (giữ .json, boldref, mask, xfm để fMRIPrep chạy lại phần BOLD
#     ~1 giờ/subject nếu sau này cần phân tích thể tích). XCPD_KEEP_VOLUME=1 để giữ.
#   - Chạy lại XCP-D khi file đã xóa → dựng bản sao hard link trong $WRK/<sub>/fmp, đặt boldref vào tên
#     đó; derivatives/fmriprep không bao giờ chứa file giả.
VOL_GLOB='func/*_space-MNI152NLin6Asym_res-2_desc-preproc_bold.nii.gz'

fmp_source() {  # in ra thư mục fMRIPrep của subject để mount vào XCP-D
    local sub=$1 d=$FMP/$1 f
    compgen -G "$d/$VOL_GLOB" >/dev/null && { echo "$d"; return; }
    local sh=$WRK/$sub/fmp; rm -rf "$sh"; cp -al "$d" "$sh"
    for f in "$sh"/func/*_space-MNI152NLin6Asym_res-2_boldref.nii.gz; do
        ln "$f" "${f%_boldref.nii.gz}_desc-preproc_bold.nii.gz"
    done
    echo "$sh"
}

drop_volume() {
    [[ -n ${XCPD_OUT:-} || -n ${XCPD_KEEP_VOLUME:-} ]] && return 0
    [[ -f $LOGD/$1.done ]] || return 0
    local f n=0
    for f in "$FMP/$1"/$VOL_GLOB; do [[ -f $f ]] && { n=$((n + $(stat -c %s "$f"))); rm -f "$f"; }; done
    (( n )) && echo "$(date '+%F %T') xóa BOLD thể tích MNI $1 ($((n / 1000000)) MB)" >> "$LOGD/_dropped_volume.log"
    return 0
}

alff() {  # ALFF từ output đã denoise + censor của XCP-D (01_preprocess/05b_alff.py), vài giây/subject
    docker run --rm --name "alff_$1" -u "$(id -u):$(id -g)" -e HOME=/tmp --cpus "$THREADS" \
        -v "$(dirname "$SELF")":/code:ro -v "$OUT":/out --entrypoint python \
        "$IMG_XCPD" /code/05b_alff.py /out "$1"
}

pending() {  # $@ = subjects → in ra subject chưa có done/failed/excluded
    for s in "$@"; do
        [[ -f $LOGD/$s.done || -f $LOGD/$s.failed || -f $LOGD/$s.excluded ]] || echo "$s"
    done
}

run_queue() {  # $@ = subjects
    local todo; mapfile -t todo < <(pending "$@")
    [[ ${#todo[@]} -eq 0 ]] && return 0
    echo "XCP-D: ${#todo[@]} subject, $JOBS song song × $THREADS core, ${MEM_GB} GB, motion filter=$MFILT. Log: $LOGD"
    printf "%s\n" "${todo[@]}" | xargs -P "$JOBS" -I{} bash "$SELF" --one {}
}

fmriprep_done() { ls "$LOG_DIR"/fmriprep/*.done 2>/dev/null | xargs -rn1 basename | sed 's/\.done$//'; }

case "${1:-}" in
    --one)          one "$2"; exit 0 ;;
    --alff)         shift; for s in "$@"; do alff "$s"; done; exit 0 ;;   # chỉ tính lại ALFF
    --drop-volume)  # xóa BOLD thể tích MNI của mọi subject đã xong XCP-D
                    for f in "$LOGD"/*.done; do drop_volume "$(basename "$f" .done)"; done
                    echo "Đã xóa: $(wc -l < "$LOGD/_dropped_volume.log" 2>/dev/null || echo 0) subject (log: $LOGD/_dropped_volume.log)"; exit 0 ;;
    --list)         mapfile -t SUBS < <(grep -v '^\s*$' "$2"); run_queue "${SUBS[@]}" ;;
    --retry-failed) mapfile -t SUBS < <(ls "$LOGD"/*.failed 2>/dev/null | xargs -rn1 basename | sed 's/\.failed$//')
                    rm -f "$LOGD"/*.failed; run_queue "${SUBS[@]}" ;;
    --follow)
        # Không chờ cả đợt: cứ có chỗ trống (< JOBS job) là nhận ngay subject vừa xong fMRIPrep.
        declare -A started=()
        while true; do
            mapfile -t TODO < <(pending $(fmriprep_done))
            for s in "${TODO[@]}"; do
                [[ -n ${started[$s]:-} ]] && continue
                while (( $(jobs -rp | wc -l) >= JOBS )); do sleep 30; done
                started[$s]=1
                bash "$SELF" --one "$s" &
            done
            if ! docker ps --format '{{.Names}}' | grep -q '^fmriprep_'; then
                mapfile -t TODO < <(pending $(fmriprep_done))
                left=0; for s in "${TODO[@]}"; do [[ -n ${started[$s]:-} ]] || left=1; done
                if (( left == 0 )); then
                    wait
                    echo "$(date '+%F %T') fMRIPrep hết việc, dừng --follow"; break
                fi
                continue
            fi
            sleep 300
        done ;;
    "")             echo "Cần chỉ rõ subject, --list, --retry-failed, --alff hoặc --follow."; exit 1 ;;
    *)              run_queue "$@" ;;
esac
echo "XCP-D: done=$(ls "$LOGD"/*.done 2>/dev/null | wc -l), excluded=$(ls "$LOGD"/*.excluded 2>/dev/null | wc -l), failed=$(ls "$LOGD"/*.failed 2>/dev/null | wc -l)"
