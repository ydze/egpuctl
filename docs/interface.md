# Interface between the programs

The two programs share a command line, exit codes, JSON lines on stdout and the state files in /run/egpuctl: the lock record and the clock record.

**Calling the helper**

- The interface is 1. The command line changed before any tray used the old one, and everything since only adds: the commands `clock` and `link --unlock`, the clock record, the member `clock` and the state `unlocked` of status's JSON, `"action":"unlock"` in the lock record, which a record without it still reads as before, and new result codes. Nothing that was there changed.

**What the tray reads without root:** the state file, the clock record, a few world-readable sysfs files (whether the GPU is there, its current link speed and width, whether the driver is loaded), and nvidia-smi. Reading the lock registers needs root, so the full `status` stays a terminal command, or a password-protected "Full status" in the tray.

**Versioning:** `egpuctl version` prints `egpuctl 1.0.0-dev (interface 1)`, and `version --json` reports the same two values: `{"v":1,"event":"result","ok":true,"code":"done","text":"egpuctl 1.0.0-dev (interface 1)","version":"1.0.0-dev","interface":1}`. The tray checks the interface number at start and refuses to run the helper on a mismatch. Both programs ship in one package, so a mismatch can only happen mid-update.
