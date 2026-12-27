# The lock test's cases

The cases of the `lock` test (`docs/testing/lock.md`) that lock, without `--plan`.

- The reference; GEN 3, where the lock doesn't take; a link below GEN; ASPM and L1 substates on; the lock in place; `power/control` on, missing, odd or a folder; power states other than D0; `--force` on a root port.
- A link that keeps training: its two warnings, after 8.4 s of waits, timed.
- Registers that can't be read: a GPU function that doesn't answer or has no PCI Express capability, or the port's or the GPU's Link Control 2.
- Writes that fail: the config file of the GPU's audio function or of the GPU on a read-only mount, and the port's from the sync on.
- The link going down at the sync (`gpu-lost-after-retrain`).
- H1 at the sync: the GPU coming back, or moving below another port, and the port turning into an upstream port.
- R3: SIGINT and SIGTERM at the sync, held until the lock is done; SIGHUP ignored as under nohup; Ctrl+C before the lock, which ends egpuctl at once with nothing written but the run lock.
    - These runs start with those signals at their defaults, whatever the tests were started with.
- Step 4: the reference, the driver loaded; nvidia not loading, with modprobe's message; nvidia_uvm not loading, two lines of modprobe's as one warning; modprobe failing with the modules loaded.
    - The driver changing Link Control 2, with power states other than D0; the driver turning ASPM on again, with L1 PM Substates; the GPU's Link Control 2 unreadable after the load; the link above GEN after it; the port's link going down as the driver loads (`gpu-lost-after-load`).
- H1 once the driver is loaded: the GPU not answering, the GPU coming back, the port turning into an upstream port.
- R3 while the driver loads: Ctrl+C from modprobe, held until the checks of step 4 are done; Ctrl+C in step 5, which ends egpuctl at once, the driver loaded and no record written.
- Step 5: persistence mode failing; neither udevadm nor nvidia-smi installed.
- H7: a run while another egpuctl holds the lock, `busy`; a plan while it does, which runs as usual; `link --lock`, `system --prepare` and `system --restore` started from the fake udevadm while a run goes on, each `busy`.
- The lock record: umask 077 and `/run/egpuctl` closed to others, both made right; the record a link, replaced; a folder where it goes, a warning and the run's own result.
    - `/run/egpuctl` a link and the run lock's file a link or a folder, which stop the run right after the preflight; a record that a run stopping in its checks leaves as it was; status reading back a run's record, which applies, and a second run leaving it.
- The closing text, on a terminal (a pty), and never in the journal.
- R4: the config files copied at each sync, which show the lock written and the retrain not yet at the first, and the second right before nvidia's modprobe.
- R2 for a run as for a plan.
