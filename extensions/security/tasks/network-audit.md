# Network audit task recipe

Author a task of your own (Tasks → New task) that runs `net_scan` and has the
model read the result. Suggested shape:

1. **Run step** — the scan
   - command: `net_scan`
   - arguments: `{"targets": ["192.168.1.0/24"], "ports": "22,80,443"}`
   - timeout: 600 seconds
2. **Agent step** — the triage
   - tools: `fs_read`, `fs_list`, `fs_write`
   - files_read / files_write: `$RUN_DIR`
   - network: `none`
   - instruction: summarise what answered, rank open services by risk, and write
     `report.md` in the run directory.

The task is a standing approval: the exact targets and arguments are fixed when
you save it, and every run is recorded. Only use targets you own or are
authorised to test.
