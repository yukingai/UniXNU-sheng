echo "===== snapshot $(date) ====="
sw_vers; uname -a
sysctl hw.memsize hw.ncpu vm.swapusage vm.compressor_mode 2>/dev/null
sysctl vm.page_free_count vm.page_speculative_count vm.page_purgeable_count 2>/dev/null
vm_stat
memory_pressure -Q 2>/dev/null | tail -3
echo "--- swap files"; ls -la /System/Volumes/VM 2>&1 | head
echo "--- disks"; df -h / /System/Volumes/Data /System/Volumes/VM 2>&1
echo "--- top memory"; ps -axo pid,rss,vsz,%cpu,%mem,state,comm -m | head -40
echo "--- top cpu"; ps -axo pid,%cpu,rss,state,time,comm -r | head -30
echo "--- uninterruptible (U) and stopped"; ps -axo pid,state,wchan,comm | awk '$2 ~ /U/' | head -30
echo "--- diagnostic reports"; ls -lt /Library/Logs/DiagnosticReports ~/Library/Logs/DiagnosticReports 2>&1 | head -40
echo "--- recent kernel messages (no sudo, may be empty)"; log show --last 3m --predicate 'process == "kernel"' --style compact 2>/dev/null | tail -60
echo "===== monitor every 5 s (Ctrl+C to stop) ====="
while :; do
  echo "--- $(date +%T) up $(sysctl -n kern.boottime | awk '{print $4}' | tr -d ,)"
  vm_stat | awk '/free|active|inactive|wired|compressor|Swapins|Swapouts|Pageouts|throttled/'
  sysctl -n vm.swapusage
  ps -axo pid,%cpu,rss,state,comm -r | head -9
  ps -axo pid,state,comm | awk '$2 ~ /U/' | head -5
  sleep 5
done
