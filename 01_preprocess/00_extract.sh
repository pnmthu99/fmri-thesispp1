#!/usr/bin/env bash
# Bước 0: giải nén tarball của một nhóm từ $SRC_DATA (chỉ đọc) vào $RAW_DIR/<nhóm>_bids.
# Cách dùng (CHẠY TRONG TMUX):  bash 01_preprocess/00_extract.sh ad
#                               bash 01_preprocess/00_extract.sh cn cn_bids_one   (tên tarball khác <nhóm>_bids)
# Tarball nào cũng có 1 thư mục gốc (vd cn_bids/) → bỏ thư mục gốc (--strip-components=1), giải vào
# $RAW_DIR/<tên tarball>/. cn_bids_one và cn_bids_two cùng gốc cn_bids/ nên phải tách thư mục, không đè nhau.
# Chạy lại được: nếu đã có file đánh dấu .extract_done thì bỏ qua; nếu lần trước dừng giữa chừng
# thì giải nén lại đè lên (tar ghi đè file cũ).
# Bỏ qua tmp_dcm2bids/ (file tạm của dcm2bids, không cần).
set -euo pipefail
source "$(dirname "$0")/../config/paths.sh"

GROUP=${1:?"Thiếu tên nhóm: ad | mci | cn"}
NAME=${2:-${GROUP}_bids}
TARBALL=$SRC_DATA/$NAME.tar.gz
OUT=$RAW_DIR/$NAME
DONE=$OUT/.extract_done
LOG=$LOG_DIR/extract_${NAME}.log

[[ -f $TARBALL ]] || { echo "Không thấy $TARBALL"; exit 1; }
if [[ -f $DONE ]]; then
    echo "[$NAME] đã giải nén xong trước đó ($(cat "$DONE")). Bỏ qua."
    exit 0
fi

mkdir -p "$OUT" "$LOG_DIR"
NCPU=$(( MAX_CPUS < 8 ? MAX_CPUS : 8 ))
echo "[$NAME] bắt đầu $(date '+%F %T'): $TARBALL -> $OUT" | tee -a "$LOG"

# pigz giải nén nhanh hơn gzip; nice/ionice để nhường máy cho người dùng khác
nice -n 10 ionice -c2 -n7 \
    tar -I "pigz -p $NCPU" -xf "$TARBALL" -C "$OUT" --strip-components=1 \
        --exclude='*/tmp_dcm2bids' --exclude='*/tmp_dcm2bids/*' \
        --no-same-owner 2>&1 | tee -a "$LOG"

NSUB=$(find "$OUT" -maxdepth 1 -type d -name 'sub-*' | wc -l)
echo "$(date '+%F %T') subjects=$NSUB" > "$DONE"
echo "[$NAME] xong $(date '+%F %T'): $NSUB subject trong $OUT" | tee -a "$LOG"
du -sh "$OUT" | tee -a "$LOG"
