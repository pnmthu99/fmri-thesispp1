#!/usr/bin/env bash
# Xem nhanh tiến độ toàn dự án, không cần vào tmux.
# Cách dùng:  bash ~/thupnm-wp/fmri-thesispp1/status.sh
source "$(dirname "$(readlink -f "$0")")/config/paths.sh"

echo "===== $(date '+%F %T') ====="
echo "--- tmux (phiên adni) ---"
if tmux has-session -t adni 2>/dev/null; then
    tmux list-windows -t adni -F '  cửa sổ #{window_index}: #{window_name}  (lệnh đang chạy: #{pane_current_command})'
else
    echo "  Không có phiên adni"
fi

echo "--- Giải nén ---"
for g in ad mci cn; do
    if   [[ -f $RAW_DIR/${g}_bids/.extract_done ]]; then echo "  $g: xong ($(cat "$RAW_DIR/${g}_bids/.extract_done"))"
    elif [[ -d $RAW_DIR/${g}_bids ]];               then echo "  $g: ĐANG chạy, đã có $(du -sh "$RAW_DIR/${g}_bids" | cut -f1)"
    else                                                 echo "  $g: chưa"; fi
done

echo "--- BIDS gộp ---"
if [[ -f $TABLES_DIR/group_labels.tsv ]]; then
    tail -n +2 "$TABLES_DIR/group_labels.tsv" | cut -f2 | sort | uniq -c | sed 's/^/  /'
fi
echo "  tổng: $(ls -d "$BIDS_DIR"/sub-* 2>/dev/null | wc -l) subject (đã chọn cho fMRIPrep: $(grep -c . "$WORK/selection/subjects_fmriprep.txt" 2>/dev/null))"

NB=$(ls -d "$BIDS_DIR"/sub-* 2>/dev/null | wc -l)
SEL=$WORK/selection/subjects_fmriprep.txt                  # subject đã chọn ở 03b (509)
NS=$( [[ -f $SEL ]] && grep -c . "$SEL" || echo "$NB")
for step in mriqc fmriprep xcp_d; do
    L=$LOG_DIR/$step
    [[ -d $L ]] || continue
    case $step in
        mriqc) tot=$NB; cname=mriqc_ ;;        # MRIQC chạy trên toàn bộ BIDS
        fmriprep) tot=$NS; cname=fmriprep_ ;;  # fMRIPrep/XCP-D chỉ chạy subject đã chọn
        xcp_d) tot=$NS; cname=xcpd_ ;;
    esac
    ex=$(ls "$L"/*.excluded 2>/dev/null | wc -l)
    echo "--- $step ---"
    echo "  xong: $(ls "$L"/*.done 2>/dev/null | wc -l) / $tot   lỗi: $(ls "$L"/*.failed 2>/dev/null | wc -l)$( ((ex)) && echo "   loại (<60 s sạch): $ex")   đang chạy: $(docker ps --format '{{.Names}}' 2>/dev/null | grep -c "^$cname")"
    [[ -f $L/_progress.log ]] && tail -3 "$L/_progress.log" | sed 's/^/  /'
    if [[ $step == xcp_d ]] && ! pgrep -u "$(id -u)" -f "05_xcpd.sh --follow" >/dev/null; then
        nf=$(ls "$LOG_DIR"/fmriprep/*.done 2>/dev/null | wc -l)
        nx=$(ls "$L"/*.{done,excluded} 2>/dev/null | wc -l)
        (( nf > nx )) && echo "  !! CẢNH BÁO: vòng XCP-D --follow KHÔNG chạy, $((nf - nx)) subject xong fMRIPrep đang chờ XCP-D"
    fi
done

echo "--- Máy ---"
echo "  load: $(cut -d' ' -f1-3 /proc/loadavg) / $(nproc) core   RAM trống: $(free -g | awk '/Mem/{print $7}') GB   đĩa trống: $(df -h "$WORK" | awk 'NR==2{print $4}')"
echo "  container đang chạy: $(docker ps -q 2>/dev/null | wc -l)"
