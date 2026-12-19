#!/bin/sh
# Set up the driver test (issue #159) in a throwaway container: CUPS, the ptouch driver,
# and a queue that looks like a USB PT-D600 but writes each job to a file.
# Needs root and the packages cups, cups-client, printer-driver-ptouch, ghostscript.
# NEVER run it on a real system: it replaces the CUPS usb backend.
set -eu
QUEUE="${1:-PT-D600-test}"
OUT="${2:-/var/spool/open-label-capture}"

mkdir -p "$OUT"
chmod 1777 "$OUT"
# A backend gets the job on stdin. Without arguments it lists its devices.
cat > /usr/lib/cups/backend/usb <<BACKEND
#!/bin/sh
if [ \$# -eq 0 ]; then
  echo 'direct usb://Brother/PT-D600?serial=TEST "Brother PT-D600" "Brother PT-D600 (capture)"'
  exit 0
fi
cat > "$OUT/job-\$1.part" && mv "$OUT/job-\$1.part" "$OUT/job-\$1.prn"
BACKEND
chmod 0700 /usr/lib/cups/backend/usb  # 0700: CUPS runs it as root

cupsd
for _ in $(seq 1 30); do lpstat -r >/dev/null 2>&1 && break; sleep 0.5; done
lpadmin -p "$QUEUE" -E -v "usb://Brother/PT-D600?serial=TEST" \
  -m ptouch:0/ppd/ptouch-driver/Brother-PT-P700-ptouch-pt.ppd 2>/dev/null
lpstat -v "$QUEUE"
