#!/bin/bash
# Nối hàng đợi fMRIPrep mới vào sau hàng đợi đang chạy, không để slot trống và không vượt tổng số job.
#
# Cách dùng:  bash 01_preprocess/04b_fill_queue.sh <danh sách mới> <danh sách đang chạy>
#   vd: bash 01_preprocess/04b_fill_queue.sh $WORK/selection/subjects_fmriprep_new.txt $WORK/selection/subjects_fmriprep.txt
# - Chờ tới khi danh sách đang chạy không còn subject chờ (mọi subject đã .done/.failed hoặc đang có container).
# - Sau đó mỗi khi tổng container fmriprep_* < N thì nhận 1 subject mới (04_fmriprep.sh --one).
#   N đọc lại mỗi vòng từ $LOG_DIR/fmriprep/_max_jobs (mặc định 8): đổi số job = ghi số mới vào file đó.
#   (Hàng đợi cũ vẫn do xargs của nó quản lý; khi nó hết việc, slot trống được lấp bằng subject mới.)
# - 10 phút sau khi nhận subject đầu tiên: nếu `05_xcpd.sh --follow` đã dừng thì mở lại ở tmux adni:xcpd3.
set -u
SELF_DIR=$(cd "$(dirname "$0")" && pwd)
source "$SELF_DIR/../config/paths.sh"
NEW=$1 OLD=$2
LOGD=$LOG_DIR/fmriprep
MAXF=$LOGD/_max_jobs
[[ -f $MAXF ]] || echo 8 > "$MAXF"

running() { docker ps --format '{{.Names}}' | grep -c '^fmriprep_'; }
is_running() { docker ps --format '{{.Names}}' | grep -qx "fmriprep_$1"; }
old_pending() {
    local n=0 s
    while read -r s; do
        [[ -z $s || -f $LOGD/$s.done || -f $LOGD/$s.failed ]] && continue
        is_running "$s" && continue
        n=$((n + 1))
    done < "$OLD"
    echo $n
}

echo "$(date '+%F %T') chờ hàng đợi cũ hết subject chờ ($OLD)"
while (( $(old_pending) > 0 )); do sleep 60; done
echo "$(date '+%F %T') hàng đợi cũ đã nhận hết subject; bắt đầu lấp slot bằng $NEW"

guard_started=0
while read -r s; do
    [[ -z $s || -f $LOGD/$s.done ]] && continue
    while (( $(running) >= $(cat "$MAXF") )); do sleep 30; done
    bash "$SELF_DIR/04_fmriprep.sh" --one "$s" &
    sleep 30   # chờ container lên trước khi đếm lại
    if (( guard_started == 0 )); then
        guard_started=1
        ( sleep 600
          if ! pgrep -f '05_xcpd.sh --follow' >/dev/null; then
              tmux new-window -d -t adni -n xcpd3 "cd $SELF_DIR/.. && XCPD_JOBS=2 bash 01_preprocess/05_xcpd.sh --follow 2>&1 | tee -a $LOG_DIR/xcp_d/_queue.log; exec bash"
              echo "$(date '+%F %T') XCP-D --follow đã dừng → mở lại ở adni:xcpd3"
          fi ) &
    fi
done < "$NEW"
wait
echo "$(date '+%F %T') hết hàng đợi: done=$(ls "$LOGD"/*.done | wc -l), failed=$(ls "$LOGD"/*.failed 2>/dev/null | wc -l)"
